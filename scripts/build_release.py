#!/usr/bin/env python3
"""Build the one production wheel from an exact committed Git tree.

The builder never consumes ignored or untracked workspace output.  It archives
the requested commit into a temporary directory, validates the checked-in API
contract, builds the React application there, writes deterministic provenance,
builds the wheel, and smoke-tests that wheel in a fresh virtual environment.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import runpy
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
import urllib.request
import zipfile
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_CHUNK_GZIP_LIMIT = 160 * 1024


class BuildError(RuntimeError):
    """A release gate failed."""


def _run(
    command: Sequence[str | Path],
    *,
    cwd: Path,
    env: Mapping[str, str] | None = None,
    capture: bool = False,
) -> str:
    printable = " ".join(str(part) for part in command)
    print(f"+ {printable}", flush=True)
    completed = subprocess.run(
        [str(part) for part in command],
        cwd=cwd,
        env=dict(env) if env is not None else None,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if capture else None,
        check=False,
    )
    if completed.returncode != 0:
        output = (completed.stdout or "").strip()
        detail = f"\n{output}" if output else ""
        raise BuildError(f"command failed ({completed.returncode}): {printable}{detail}")
    return (completed.stdout or "").strip()


def _require_tool(name: str) -> str:
    resolved = shutil.which(name)
    if resolved is None:
        raise BuildError(f"required build tool is unavailable: {name}")
    return resolved


def _git_value(repo: Path, *arguments: str) -> str:
    return _run(("git", *arguments), cwd=repo, capture=True)


def _extract_git_archive(repo: Path, sha: str, destination: Path) -> None:
    archive = destination.parent / "source.tar"
    _run(("git", "archive", "--format=tar", f"--output={archive}", sha), cwd=repo)
    destination.mkdir(parents=True)
    with tarfile.open(archive, mode="r:") as handle:
        for member in handle.getmembers():
            member_path = Path(member.name)
            if member_path.is_absolute() or ".." in member_path.parts:
                raise BuildError(f"unsafe path in local git archive: {member.name}")
            if not member.isfile() and not member.isdir():
                raise BuildError(
                    f"unsupported link or special file in local git archive: "
                    f"{member.name}"
                )
        handle.extractall(destination, filter="data")
    archive.unlink()


def changed_python_paths(repo: Path, sha: str) -> tuple[str, ...]:
    """Return Python paths changed from the release commit's first parent.

    A root commit establishes the public repository's coverage baseline, so it
    has no changed-module comparison. The repository-wide coverage floor still
    runs before this narrower gate.
    """

    parents = _git_value(repo, "show", "-s", "--format=%P", sha).split()
    if not parents:
        return ()

    output = _git_value(
        repo,
        "diff",
        "--name-only",
        "--diff-filter=ACMR",
        parents[0],
        sha,
        "--",
        "src/opentrainer",
    )
    return tuple(
        path
        for path in output.splitlines()
        if path.startswith("src/opentrainer/") and path.endswith(".py")
    )


def project_version(source: Path) -> str:
    with (source / "pyproject.toml").open("rb") as handle:
        value = tomllib.load(handle)["project"]["version"]
    if not isinstance(value, str) or not value:
        raise BuildError("pyproject.toml project.version must be a non-empty string")
    return value


def schema_head(source: Path) -> int:
    versions = []
    for migration in (source / "src/opentrainer/db/migrations").glob("*.sql"):
        prefix = migration.name.split("_", 1)[0]
        if prefix.isdigit():
            versions.append(int(prefix))
    if not versions:
        raise BuildError("no SQL migrations found while determining schema head")
    return max(versions)


def algorithm_versions(source: Path) -> dict[str, str]:
    namespace = runpy.run_path(
        str(source / "src/opentrainer/analysis/constants.py"),
        run_name="_opentrainer_release_constants",
    )
    value = namespace.get("ALGORITHM_VERSIONS")
    if not isinstance(value, dict) or any(
        not isinstance(key, str) or not isinstance(item, str)
        for key, item in value.items()
    ):
        raise BuildError("ALGORITHM_VERSIONS must be a string-to-string mapping")
    return dict(sorted(value.items()))


def tree_hash(root: Path) -> str:
    """Hash relative paths and bytes for a deterministic directory fingerprint."""

    digest = hashlib.sha256()
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        relative = path.relative_to(root).as_posix().encode()
        content = path.read_bytes()
        digest.update(len(relative).to_bytes(8, "big"))
        digest.update(relative)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


def enforce_frontend_chunk_budget(
    root: Path,
    *,
    limit: int = FRONTEND_CHUNK_GZIP_LIMIT,
) -> dict[str, int]:
    """Reject any JavaScript chunk larger than the production gzip budget."""

    chunks = sorted(path for path in root.rglob("*.js") if path.is_file())
    if not chunks:
        raise BuildError(f"frontend build contains no JavaScript chunks: {root}")
    sizes = {
        path.relative_to(root).as_posix(): len(gzip.compress(path.read_bytes(), mtime=0))
        for path in chunks
    }
    oversized = {name: size for name, size in sizes.items() if size > limit}
    if oversized:
        details = ", ".join(f"{name}={size} bytes" for name, size in oversized.items())
        raise BuildError(
            f"frontend gzip chunk budget exceeded ({limit} bytes): {details}"
        )
    largest_name, largest_size = max(sizes.items(), key=lambda item: item[1])
    print(
        f"frontend gzip budget passed: {largest_name}={largest_size} bytes "
        f"(limit {limit})"
    )
    return sizes


def wheel_content_hash(wheel: Path) -> str:
    """Hash unpacked wheel names and bytes, deliberately ignoring ZIP metadata."""

    digest = hashlib.sha256()
    with zipfile.ZipFile(wheel) as archive:
        names = sorted(name for name in archive.namelist() if not name.endswith("/"))
        for name in names:
            candidate = Path(name)
            if candidate.is_absolute() or ".." in candidate.parts:
                raise BuildError(f"unsafe path in wheel: {name}")
            encoded = name.encode()
            content = archive.read(name)
            digest.update(len(encoded).to_bytes(8, "big"))
            digest.update(encoded)
            digest.update(len(content).to_bytes(8, "big"))
            digest.update(content)
    return digest.hexdigest()


def _tool_version(command: Sequence[str | Path], *, cwd: Path) -> str:
    return _run(command, cwd=cwd, capture=True).splitlines()[0]


def _write_build_manifest(
    source: Path,
    *,
    version: str,
    sha: str,
    commit_epoch: int,
    build_id: str,
    frontend_hash: str,
    python: Path,
) -> dict[str, Any]:
    value: dict[str, Any] = {
        "package_version": version,
        "git_sha": sha,
        "build_id": build_id,
        "build_time_utc": datetime.fromtimestamp(commit_epoch, UTC)
        .isoformat()
        .replace("+00:00", "Z"),
        "frontend_tree_hash": frontend_hash,
        "schema_head": schema_head(source),
        "algorithm_versions": algorithm_versions(source),
        "toolchain": {
            "python": _tool_version((python, "--version"), cwd=source),
            "node": _tool_version(("node", "--version"), cwd=source),
            "npm": _tool_version(("npm", "--version"), cwd=source),
            "uv": _tool_version(("uv", "--version"), cwd=source),
        },
    }
    destination = source / "src/opentrainer/build_manifest.json"
    destination.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return value


def _find_wheel(directory: Path) -> Path:
    wheels = sorted(directory.glob("opentrainer-*.whl"))
    if len(wheels) != 1:
        raise BuildError(f"expected exactly one opentrainer wheel, found {len(wheels)}")
    return wheels[0]


def _validate_wheel(wheel: Path, manifest: Mapping[str, Any]) -> None:
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
        required = {
            "opentrainer/build_manifest.json",
            "opentrainer/web_dist/index.html",
        }
        missing = required - names
        if missing:
            raise BuildError(f"wheel is missing packaged release files: {sorted(missing)}")
        packaged = json.loads(archive.read("opentrainer/build_manifest.json"))
    if packaged != manifest:
        raise BuildError("packaged build manifest differs from the generated manifest")


def _reserve_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def _smoke_installed_wheel(
    root: Path,
    wheel: Path,
    *,
    expected_build_id: str,
    expected_version: str,
) -> None:
    venv = root / "wheel-smoke"
    _run(("uv", "venv", "--python", "3.12", str(venv)), cwd=root)
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    cli = venv / ("Scripts/opentrainer.exe" if os.name == "nt" else "bin/opentrainer")
    _run(("uv", "pip", "install", "--python", python, wheel), cwd=root)
    reported_version = _run((cli, "--version"), cwd=root, capture=True)
    expected_cli_version = (
        f"opentrainer {expected_version} build={expected_build_id}"
    )
    if reported_version != expected_cli_version:
        raise BuildError(
            "installed CLI version differs from the release manifest: "
            f"{reported_version}"
        )

    data = root / "smoke-data"
    config = root / "smoke-config.toml"
    db = data / "tracker.db"
    config.write_text(
        "\n".join(
            (
                "[paths]",
                f'data_dir = "{data.as_posix()}"',
                f'db_path = "{db.as_posix()}"',
                f'raw_dir = "{(data / "raw").as_posix()}"',
                f'log_dir = "{(data / "logs").as_posix()}"',
                "",
                "[garmin]",
                'email = "release-smoke@example.com"',
                "",
                "[sync]",
                'backfill_since = "2026-01-01"',
                "daily_overlap_days = 1",
                "",
                "[fit]",
                "mount_candidates = []",
                "",
            )
        ),
        encoding="utf-8",
    )
    _run(
        (
            python,
            "-c",
            "from pathlib import Path; "
            "from opentrainer.db.migrate import apply_migrations, required_schema_version; "
            f"db=Path({str(db)!r}); assert apply_migrations(db) == required_schema_version()",
        ),
        cwd=root,
    )

    port = _reserve_port()
    log_path = root / "api-smoke.log"
    environment = {
        **os.environ,
        "OPENTRAINER_CONFIG": str(config),
        "PYTHONHASHSEED": "0",
        "TZ": "UTC",
    }
    with log_path.open("w", encoding="utf-8") as log:
        process = subprocess.Popen(
            (
                str(python),
                "-m",
                "uvicorn",
                "opentrainer.api.app:create_app",
                "--factory",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ),
            cwd=root,
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
            text=True,
        )
        try:
            base = f"http://127.0.0.1:{port}"
            last_error: Exception | None = None
            for _ in range(120):
                if process.poll() is not None:
                    break
                try:
                    with urllib.request.urlopen(f"{base}/", timeout=1) as response:
                        body = response.read()
                        if response.status != 200 or b'id="root"' not in body:
                            raise BuildError("packaged SPA smoke returned unexpected content")
                    with urllib.request.urlopen(
                        f"{base}/api/v1/health", timeout=1
                    ) as response:
                        health = json.load(response)
                        if response.status != 200 or health.get("frontend_build") is not True:
                            raise BuildError("packaged health smoke did not see the frontend")
                    with urllib.request.urlopen(f"{base}/api/v1/meta", timeout=1) as response:
                        meta = json.load(response)
                        if meta.get("build", {}).get("build_id") != expected_build_id:
                            raise BuildError("runtime /meta build ID differs from the wheel")
                        if meta.get("app_version") != expected_version:
                            raise BuildError("runtime /meta version differs from the wheel")
                    return
                except (OSError, ValueError, BuildError) as exc:
                    last_error = exc
                    time.sleep(0.25)
            detail = log_path.read_text(encoding="utf-8", errors="replace")[-4000:]
            raise BuildError(f"installed SPA/API smoke failed: {last_error}\n{detail}")
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def build_once(
    repo: Path,
    sha: str,
    commit_epoch: int,
    root: Path,
    *,
    quality_gates: bool,
    smoke: bool,
    changed_paths: Sequence[str] = (),
) -> tuple[Path, dict[str, Any]]:
    source = root / "source"
    artifact_dir = root / "dist"
    artifact_dir.mkdir(parents=True)
    _extract_git_archive(repo, sha, source)

    version = project_version(source)
    build_id = f"{version}-{sha[:12]}"
    environment = {
        **os.environ,
        "LANG": "C",
        "LC_ALL": "C",
        "PYTHONHASHSEED": "0",
        "SOURCE_DATE_EPOCH": str(commit_epoch),
        "TZ": "UTC",
        "VITE_BUILD_ID": build_id,
    }
    web = source / "web"

    _run(("npm", "ci"), cwd=web, env=environment)
    _run(
        (
            "uv",
            "sync",
            "--python",
            "3.12",
            "--locked",
            "--extra",
            "dev",
        ),
        cwd=source,
        env=environment,
    )
    build_python = source / ".venv/bin/python"
    openapi_environment = {
        **environment,
        "OPENAPI_PYTHON": str(build_python),
        "PYTHONPATH": str(source / "src"),
    }
    _run(("npm", "run", "check:openapi"), cwd=web, env=openapi_environment)
    if quality_gates:
        _run(
            (build_python, "scripts/audit_python_dependencies.py"),
            cwd=source,
            env=environment,
        )
        _run(("npm", "run", "audit:security"), cwd=web, env=environment)
        _run(("npm", "run", "lint"), cwd=web, env=environment)
        _run(("npm", "run", "typecheck"), cwd=web, env=environment)
        utc_environment = {**environment, "TZ": "UTC"}
        taipei_environment = {**environment, "TZ": "Asia/Taipei"}
        _run(("npm", "run", "test:coverage"), cwd=web, env=utc_environment)
        _run(("npm", "run", "test"), cwd=web, env=taipei_environment)
        _run(
            (build_python, "scripts/check_docs.py"),
            cwd=source,
            env=environment,
        )
        _run(
            (build_python, "scripts/check_types.py"),
            cwd=source,
            env=environment,
        )
        _run(
            (build_python, "-m", "ruff", "check", "src", "tests", "scripts"),
            cwd=source,
            env=environment,
        )
        _run(
            (
                build_python,
                "-m",
                "pytest",
                "--cov=src/opentrainer",
                "--cov-report=term-missing",
                "--cov-report=json:coverage.json",
            ),
            cwd=source,
            env=environment,
        )
        changed_paths_file = root / "changed-python-paths.txt"
        changed_paths_file.write_text(
            "".join(f"{path}\n" for path in changed_paths),
            encoding="utf-8",
        )
        _run(
            (
                build_python,
                "scripts/check_changed_coverage.py",
                "--coverage-json",
                source / "coverage.json",
                "--paths-file",
                changed_paths_file,
            ),
            cwd=source,
            env=environment,
        )
    _run(("npm", "run", "build"), cwd=web, env=environment)
    enforce_frontend_chunk_budget(web / "dist")
    _run(("npm", "run", "test:build-scripts"), cwd=web, env=environment)

    package_web = source / "src/opentrainer/web_dist"
    _run(
        (
            "node",
            "scripts/copy-web-dist.mjs",
            "--destination",
            package_web,
        ),
        cwd=web,
        env=environment,
    )
    frontend_hash = tree_hash(package_web)
    manifest = _write_build_manifest(
        source,
        version=version,
        sha=sha,
        commit_epoch=commit_epoch,
        build_id=build_id,
        frontend_hash=frontend_hash,
        python=build_python,
    )
    _run(("uv", "build", "--wheel", "--out-dir", artifact_dir), cwd=source, env=environment)
    wheel = _find_wheel(artifact_dir)
    _validate_wheel(wheel, manifest)
    if smoke:
        _smoke_installed_wheel(
            root,
            wheel,
            expected_build_id=build_id,
            expected_version=version,
        )
    return wheel, manifest


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default="HEAD", help="Committed Git ref to archive")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=PROJECT_ROOT / "dist",
        help="Destination for the verified wheel and release manifest",
    )
    parser.add_argument(
        "--work-root",
        type=Path,
        help="Parent for isolated build directories (default: system temporary directory)",
    )
    parser.add_argument(
        "--reproducibility-check",
        action="store_true",
        help="Build the same commit again in a distinct directory and compare unpacked hashes",
    )
    parser.add_argument(
        "--skip-quality-gates",
        action="store_true",
        help="Skip security/lint/type/test/docs gates (never used for CI or production installs)",
    )
    parser.add_argument(
        "--skip-smoke",
        action="store_true",
        help="Skip fresh-venv SPA/API smoke (intended only for focused local debugging)",
    )
    parser.add_argument("--keep-work", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    repo = PROJECT_ROOT
    for tool in ("git", "node", "npm", "uv"):
        _require_tool(tool)
    sha = _git_value(repo, "rev-parse", "--verify", f"{arguments.ref}^{{commit}}")
    commit_epoch = int(_git_value(repo, "show", "-s", "--format=%ct", sha))
    release_changed_paths = changed_python_paths(repo, sha)
    _run(
        (
            sys.executable,
            PROJECT_ROOT / "scripts/check_public_history.py",
            "--root",
            repo,
            "--ref",
            sha,
        ),
        cwd=repo,
    )
    _run(
        (
            sys.executable,
            PROJECT_ROOT / "scripts/check_repo_privacy.py",
            "--root",
            repo,
            "--history",
            sha,
        ),
        cwd=repo,
    )

    work_parent = arguments.work_root
    if work_parent is not None:
        work_parent.mkdir(parents=True, exist_ok=True)
    roots: list[Path] = []
    try:
        first = Path(tempfile.mkdtemp(prefix="garmin-release-a-", dir=work_parent))
        roots.append(first)
        wheel, manifest = build_once(
            repo,
            sha,
            commit_epoch,
            first,
            quality_gates=not arguments.skip_quality_gates,
            smoke=not arguments.skip_smoke,
            changed_paths=release_changed_paths,
        )
        unpacked_hash = wheel_content_hash(wheel)
        if arguments.reproducibility_check:
            second = Path(tempfile.mkdtemp(prefix="garmin-release-b-", dir=work_parent))
            roots.append(second)
            second_wheel, second_manifest = build_once(
                repo,
                sha,
                commit_epoch,
                second,
                quality_gates=False,
                smoke=False,
            )
            second_hash = wheel_content_hash(second_wheel)
            if manifest != second_manifest or unpacked_hash != second_hash:
                raise BuildError(
                    "reproducibility check failed: build manifests or unpacked wheel hashes differ"
                )

        destination = arguments.out_dir.resolve()
        destination.mkdir(parents=True, exist_ok=True)
        copied_wheel = destination / wheel.name
        shutil.copy2(wheel, copied_wheel)
        release_manifest = {
            **manifest,
            "wheel": copied_wheel.name,
            "wheel_sha256": hashlib.sha256(copied_wheel.read_bytes()).hexdigest(),
            "unpacked_content_sha256": unpacked_hash,
        }
        manifest_path = destination / f"release-{manifest['build_id']}.json"
        manifest_path.write_text(
            json.dumps(release_manifest, ensure_ascii=False, indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        print(f"release wheel: {copied_wheel}")
        print(f"release manifest: {manifest_path}")
        print(f"build ID: {manifest['build_id']}")
        return 0
    except BuildError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        if arguments.keep_work:
            for root in roots:
                print(f"kept build workspace: {root}")
        else:
            for root in roots:
                shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
