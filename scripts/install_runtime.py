#!/usr/bin/env python3
"""Fail-closed helpers for the macOS release installer.

This file intentionally uses only the standard library for artifact and
filesystem validation.  ``verify-runtime`` is executed by the candidate
release's Python so it validates the code that would actually become current.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import time
import urllib.error
import urllib.request
import zipfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

BUILD_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,127}$")
GIT_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
ARTIFACT_ONLY_FIELDS = {
    "wheel",
    "wheel_sha256",
    "unpacked_content_sha256",
}
PACKAGED_FIELDS = {
    "package_version",
    "git_sha",
    "build_id",
    "build_time_utc",
    "frontend_tree_hash",
    "schema_head",
    "algorithm_versions",
    "toolchain",
}


class InstallValidationError(RuntimeError):
    """A release cannot safely be installed or selected."""


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Keep service verification on the caller-validated loopback URL."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> None:
        return None


def _open_loopback_url(
    request: urllib.request.Request,
    *,
    timeout: float,
) -> Any:
    opener = urllib.request.build_opener(_NoRedirectHandler())
    return opener.open(request, timeout=timeout)


def _json_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InstallValidationError(f"invalid JSON file: {path.name}") from exc
    if not isinstance(value, dict):
        raise InstallValidationError(f"JSON root must be an object: {path.name}")
    return value


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _wheel_content_hash(wheel: Path) -> str:
    digest = hashlib.sha256()
    try:
        with zipfile.ZipFile(wheel) as archive:
            members = [item for item in archive.infolist() if not item.is_dir()]
            names = [item.filename for item in members]
            if len(names) != len(set(names)):
                raise InstallValidationError(
                    "release wheel contains duplicate member names"
                )
            for item in members:
                name = item.filename
                member = Path(name)
                mode = (item.external_attr >> 16) & 0o170000
                if (
                    not name
                    or "\\" in name
                    or member.is_absolute()
                    or ".." in member.parts
                    or mode == stat.S_IFLNK
                ):
                    raise InstallValidationError(
                        f"unsafe member in release wheel: {name}"
                    )
            for name in sorted(names):
                encoded = name.encode()
                content = archive.read(name)
                digest.update(len(encoded).to_bytes(8, "big"))
                digest.update(encoded)
                digest.update(len(content).to_bytes(8, "big"))
                digest.update(content)
    except (OSError, zipfile.BadZipFile, KeyError) as exc:
        raise InstallValidationError("release wheel is unreadable") from exc
    return digest.hexdigest()


def _safe_artifact_file(directory: Path, name: str, *, suffix: str) -> Path:
    if Path(name).name != name or not name.endswith(suffix):
        raise InstallValidationError(f"unsafe artifact filename: {name!r}")
    candidate = directory / name
    if candidate.is_symlink() or not candidate.is_file():
        raise InstallValidationError(f"artifact is missing or is a symlink: {name}")
    try:
        candidate.resolve().relative_to(directory)
    except ValueError as exc:
        raise InstallValidationError(f"artifact escapes its directory: {name}") from exc
    return candidate


def verify_artifact(artifact_dir: Path, output_dir: Path) -> None:
    directory = artifact_dir.resolve()
    verified_directory = output_dir.resolve()
    if (
        verified_directory == directory
        or directory in verified_directory.parents
        or verified_directory in directory.parents
    ):
        raise InstallValidationError(
            "verified artifact output must not overlap its source"
        )
    manifests = sorted(directory.glob("release-*.json"))
    manifests = [path for path in manifests if path.is_file() and not path.is_symlink()]
    if len(manifests) != 1:
        raise InstallValidationError(
            f"expected exactly one release manifest, found {len(manifests)}"
        )
    manifest_path = manifests[0]
    release = _json_object(manifest_path)
    if set(release) != PACKAGED_FIELDS | ARTIFACT_ONLY_FIELDS:
        raise InstallValidationError("release manifest has missing or unexpected fields")

    build_id = release["build_id"]
    package_version = release["package_version"]
    git_sha = release["git_sha"]
    wheel_name = release["wheel"]
    if not isinstance(build_id, str) or BUILD_ID_RE.fullmatch(build_id) is None:
        raise InstallValidationError("release manifest has an unsafe build ID")
    if not isinstance(package_version, str) or not package_version:
        raise InstallValidationError("release manifest has an invalid package version")
    if not isinstance(git_sha, str) or GIT_SHA_RE.fullmatch(git_sha) is None:
        raise InstallValidationError("release manifest has an invalid Git SHA")
    if build_id != f"{package_version}-{git_sha[:12]}":
        raise InstallValidationError("build ID does not match package version and Git SHA")
    if (
        not isinstance(release["build_time_utc"], str)
        or not isinstance(release["frontend_tree_hash"], str)
        or not isinstance(release["schema_head"], int)
        or isinstance(release["schema_head"], bool)
        or not isinstance(release["algorithm_versions"], dict)
        or not isinstance(release["toolchain"], dict)
        or any(
            not isinstance(key, str) or not isinstance(value, str)
            for field in ("algorithm_versions", "toolchain")
            for key, value in release[field].items()
        )
    ):
        raise InstallValidationError("release manifest has invalid provenance types")
    if not isinstance(wheel_name, str):
        raise InstallValidationError("release manifest has an invalid wheel filename")

    wheel = _safe_artifact_file(directory, wheel_name, suffix=".whl")
    expected_sha = release["wheel_sha256"]
    expected_content_hash = release["unpacked_content_sha256"]
    if not isinstance(expected_sha, str) or _sha256(wheel) != expected_sha:
        raise InstallValidationError("release wheel SHA-256 mismatch")
    if (
        not isinstance(expected_content_hash, str)
        or _wheel_content_hash(wheel) != expected_content_hash
    ):
        raise InstallValidationError("release wheel content hash mismatch")

    try:
        with zipfile.ZipFile(wheel) as archive:
            packaged = json.loads(
                archive.read("opentrainer/build_manifest.json").decode("utf-8")
            )
            names = set(archive.namelist())
    except (
        OSError,
        KeyError,
        UnicodeDecodeError,
        json.JSONDecodeError,
        zipfile.BadZipFile,
    ) as exc:
        raise InstallValidationError(
            "release wheel has no readable packaged build manifest"
        ) from exc
    expected_packaged = {
        key: value for key, value in release.items() if key not in ARTIFACT_ONLY_FIELDS
    }
    if packaged != expected_packaged:
        raise InstallValidationError(
            "release and packaged build manifests do not match"
        )
    if "opentrainer/web_dist/index.html" not in names:
        raise InstallValidationError("release wheel does not contain the React SPA")

    if output_dir.is_symlink():
        raise InstallValidationError("verified artifact output cannot be a symlink")
    if output_dir.exists():
        if not output_dir.is_dir():
            raise InstallValidationError(
                "verified artifact output must be a directory"
            )
        if any(output_dir.iterdir()):
            raise InstallValidationError(
                "verified artifact output directory must be empty"
            )
    else:
        output_dir.mkdir(parents=True)
    output_dir.chmod(0o700)
    verified_wheel = output_dir / wheel.name
    verified_manifest = output_dir / manifest_path.name
    with wheel.open("rb") as source, verified_wheel.open("xb") as destination:
        shutil.copyfileobj(source, destination)
    with (
        manifest_path.open("rb") as source,
        verified_manifest.open("xb") as destination,
    ):
        shutil.copyfileobj(source, destination)
    verified_wheel.chmod(0o600)
    verified_manifest.chmod(0o600)
    if (
        _sha256(verified_wheel) != expected_sha
        or _wheel_content_hash(verified_wheel) != expected_content_hash
        or _json_object(verified_manifest) != release
    ):
        raise InstallValidationError("verified artifact snapshot changed during copy")

    fields = {
        "build-id": build_id,
        "package-version": package_version,
        "wheel-path": str(verified_wheel.resolve()),
        "manifest-path": str(verified_manifest.resolve()),
    }
    for name, value in fields.items():
        field_path = output_dir / name
        with field_path.open("x", encoding="utf-8") as field_handle:
            field_handle.write(f"{value}\n")
        field_path.chmod(0o600)


def _path_state(path: Path, *, hash_content: bool = False) -> tuple[Any, ...]:
    try:
        info = path.stat()
    except FileNotFoundError:
        return (False,)
    value: tuple[Any, ...] = (
        True,
        info.st_dev,
        info.st_ino,
        info.st_size,
        info.st_mtime_ns,
        stat.S_IMODE(info.st_mode),
    )
    return (*value, _sha256(path)) if hash_content and path.is_file() else value


def _asgi_get(app: Any, path: str) -> tuple[int, bytes]:
    """Execute one dependency-free GET request against an ASGI application."""

    async def request() -> tuple[int, bytes]:
        messages: list[dict[str, Any]] = []
        request_available = True

        async def receive() -> dict[str, Any]:
            nonlocal request_available
            if request_available:
                request_available = False
                return {"type": "http.request", "body": b"", "more_body": False}
            return {"type": "http.disconnect"}

        async def send(message: dict[str, Any]) -> None:
            messages.append(message)

        encoded_path = path.encode("ascii")
        await app(
            {
                "type": "http",
                "asgi": {"version": "3.0", "spec_version": "2.3"},
                "http_version": "1.1",
                "method": "GET",
                "scheme": "http",
                "path": path,
                "raw_path": encoded_path,
                "query_string": b"",
                "root_path": "",
                "headers": [(b"host", b"localhost")],
                "client": ("127.0.0.1", 1),
                "server": ("127.0.0.1", 80),
            },
            receive,
            send,
        )
        starts = [
            message for message in messages if message.get("type") == "http.response.start"
        ]
        if len(starts) != 1 or not isinstance(starts[0].get("status"), int):
            raise InstallValidationError("configured runtime returned an invalid ASGI response")
        body = b"".join(
            bytes(message.get("body", b""))
            for message in messages
            if message.get("type") == "http.response.body"
        )
        return int(starts[0]["status"]), body

    return asyncio.run(request())


def verify_runtime(
    *,
    expected_build_id: str,
    expected_version: str | None,
    config_path: Path | None,
) -> None:
    if BUILD_ID_RE.fullmatch(expected_build_id) is None:
        raise InstallValidationError("expected build ID is unsafe")

    from importlib import resources

    from opentrainer.analysis.constants import ALGORITHM_VERSIONS
    from opentrainer.build import load_build_manifest, package_version
    from opentrainer.db.migrate import required_schema_version

    build = load_build_manifest()
    if build.get("source") != "manifest":
        raise InstallValidationError("runtime has no packaged build provenance")
    if build.get("build_id") != expected_build_id:
        raise InstallValidationError("runtime build ID does not match selected release")
    installed_version = package_version()
    if build.get("package_version") != installed_version:
        raise InstallValidationError(
            "runtime package metadata differs from packaged provenance"
        )
    if expected_version is not None and installed_version != expected_version:
        raise InstallValidationError("runtime version differs from release manifest")
    if build.get("schema_head") != required_schema_version():
        raise InstallValidationError(
            "runtime schema resources differ from packaged provenance"
        )
    if build.get("algorithm_versions") != ALGORITHM_VERSIONS:
        raise InstallValidationError(
            "runtime algorithms differ from packaged provenance"
        )
    index = resources.files("opentrainer").joinpath("web_dist/index.html")
    if not index.is_file():
        raise InstallValidationError("runtime does not contain the React SPA")
    if config_path is None:
        return

    from opentrainer.api.app import create_app
    from opentrainer.config import load_config
    from opentrainer.db.migrate import current_version

    config_path = config_path.resolve()
    config = load_config(config_path)
    current = current_version(config.db_path)
    required = required_schema_version()
    if current != required:
        raise InstallValidationError(
            f"configured DB schema differs from release head "
            f"(current={current}, required={required})"
        )

    # SQLite may create/update ``-shm`` solely to coordinate WAL readers.  The
    # config, primary DB, and WAL are the durable state that must remain byte/
    # stat stable during this read-only smoke.
    guarded = {
        config_path: _path_state(config_path, hash_content=True),
        config.db_path: _path_state(config.db_path),
        Path(f"{config.db_path}-wal"): _path_state(Path(f"{config.db_path}-wal")),
    }
    app = create_app(config)
    root_status, root_body = _asgi_get(app, "/")
    health_status, health_payload = _asgi_get(app, "/api/v1/health")
    meta_status, meta_payload = _asgi_get(app, "/api/v1/meta")
    try:
        health_body = json.loads(health_payload)
    except (UnicodeDecodeError, json.JSONDecodeError):
        health_body = {}
    try:
        meta_body = json.loads(meta_payload)
    except (UnicodeDecodeError, json.JSONDecodeError):
        meta_body = {}
    if root_status != 200 or b'id="root"' not in root_body:
        raise InstallValidationError("configured runtime SPA smoke failed")
    if (
        health_status != 200
        or not isinstance(health_body, dict)
        or health_body.get("frontend_build") is not True
    ):
        raise InstallValidationError("configured runtime health smoke failed")
    if (
        meta_status != 200
        or not isinstance(meta_body, dict)
        or meta_body.get("build", {}).get("build_id") != expected_build_id
        or meta_body.get("deployment", {}).get("build_id") != expected_build_id
        or meta_body.get("app_version") != installed_version
    ):
        raise InstallValidationError("configured runtime metadata smoke failed")
    changed = [
        path.name
        for path, before in guarded.items()
        if _path_state(path, hash_content=path == config_path) != before
    ]
    if changed:
        raise InstallValidationError(
            "configured runtime smoke modified protected files: "
            + ", ".join(sorted(changed))
        )


def verify_loopback_service(
    url: str,
    *,
    expected_build_id: str | None = None,
    expected_body: str | None = None,
    attempts: int = 30,
    interval_seconds: float = 1.0,
) -> None:
    """Wait for one installed service and validate its loopback identity."""

    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise InstallValidationError("service URL is invalid") from exc
    if (
        parsed.scheme != "http"
        or host not in {"127.0.0.1", "localhost", "::1"}
        or port is None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise InstallValidationError(
            "service verification only accepts loopback HTTP URLs"
        )
    if attempts < 1 or attempts > 120:
        raise InstallValidationError("service verification attempts must be 1-120")
    if interval_seconds < 0 or interval_seconds > 10:
        raise InstallValidationError(
            "service verification interval must be between 0 and 10 seconds"
        )
    if expected_build_id is not None and BUILD_ID_RE.fullmatch(expected_build_id) is None:
        raise InstallValidationError("expected service build ID is unsafe")

    last_reason = "no response"
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json, text/plain"},
        method="GET",
    )
    for attempt in range(attempts):
        try:
            with _open_loopback_url(request, timeout=2) as response:
                payload = response.read(1024 * 1024 + 1)
                status = getattr(response, "status", 200)
            if status != 200:
                last_reason = f"HTTP {status}"
            elif len(payload) > 1024 * 1024:
                last_reason = "response exceeded 1 MiB"
            elif expected_build_id is not None:
                try:
                    document = json.loads(payload)
                    live_build_id = document["deployment"]["build_id"]
                except (json.JSONDecodeError, KeyError, TypeError):
                    last_reason = "metadata response was invalid"
                else:
                    if live_build_id == expected_build_id:
                        return
                    last_reason = (
                        f"build ID mismatch ({live_build_id!r} != "
                        f"{expected_build_id!r})"
                    )
            elif expected_body is not None:
                try:
                    body = payload.decode("utf-8").strip()
                except UnicodeDecodeError:
                    last_reason = "health response was not UTF-8"
                else:
                    if body == expected_body:
                        return
                    last_reason = f"health body mismatch ({body!r})"
            else:
                return
        except urllib.error.HTTPError as exc:
            last_reason = f"HTTP {exc.code}"
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_reason = type(exc).__name__
        if attempt + 1 < attempts:
            time.sleep(interval_seconds)
    raise InstallValidationError(f"service did not become ready: {url} ({last_reason})")


def current_build_id(runtime_dir: Path) -> str:
    runtime = runtime_dir.resolve()
    releases = (runtime / "releases").resolve()
    current = runtime / "current"
    if not current.is_symlink():
        raise InstallValidationError("runtime/current is not a symlink")
    resolved = current.resolve(strict=True)
    try:
        relative = resolved.relative_to(releases)
    except ValueError as exc:
        raise InstallValidationError("runtime/current escapes releases/") from exc
    if len(relative.parts) != 1 or not resolved.is_dir():
        raise InstallValidationError(
            "runtime/current must select one direct release directory"
        )
    build_id = relative.name
    if BUILD_ID_RE.fullmatch(build_id) is None:
        raise InstallValidationError("runtime/current selects an unsafe build ID")
    if not (resolved / "bin/python").is_file():
        raise InstallValidationError("selected release has no Python runtime")
    return build_id


def release_path(runtime_dir: Path, build_id: str) -> Path:
    if BUILD_ID_RE.fullmatch(build_id) is None:
        raise InstallValidationError("requested build ID is unsafe")
    releases = (runtime_dir.resolve() / "releases").resolve()
    candidate = releases / build_id
    if candidate.is_symlink() or not candidate.is_dir():
        raise InstallValidationError(f"release is not installed: {build_id}")
    if candidate.resolve().parent != releases:
        raise InstallValidationError("release directory escapes releases/")
    if not (candidate / "bin/python").is_file():
        raise InstallValidationError(f"release runtime is incomplete: {build_id}")
    return candidate


def select_release(runtime_dir: Path, build_id: str) -> None:
    """Atomically repoint ``runtime/current`` to a verified direct child."""

    runtime = runtime_dir.resolve()
    release_path(runtime, build_id)
    current = runtime / "current"
    if current.exists() and not current.is_symlink():
        raise InstallValidationError("runtime/current exists but is not a symlink")
    temporary = runtime / f".current-{os.getpid()}"
    try:
        temporary.unlink(missing_ok=True)
        temporary.symlink_to(Path("releases") / build_id)
        temporary.replace(current)
    finally:
        temporary.unlink(missing_ok=True)


def prune_releases(runtime_dir: Path, *, keep_previous: int) -> None:
    if keep_previous < 0:
        raise InstallValidationError("keep_previous cannot be negative")
    current_id = current_build_id(runtime_dir)
    releases = runtime_dir.resolve() / "releases"
    candidates: list[Path] = []
    for path in releases.iterdir():
        if (
            path.name.startswith(".")
            or path.name == current_id
            or path.is_symlink()
            or not path.is_dir()
            or BUILD_ID_RE.fullmatch(path.name) is None
        ):
            continue
        candidates.append(path)
    candidates.sort(key=lambda path: path.stat().st_mtime_ns, reverse=True)
    for path in candidates[keep_previous:]:
        shutil.rmtree(path)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    artifact = subparsers.add_parser("verify-artifact")
    artifact.add_argument("--artifact-dir", type=Path, required=True)
    artifact.add_argument("--output-dir", type=Path, required=True)

    runtime = subparsers.add_parser("verify-runtime")
    runtime.add_argument("--expected-build-id", required=True)
    runtime.add_argument("--expected-version")
    runtime.add_argument("--config", type=Path)

    service = subparsers.add_parser("verify-service")
    service.add_argument("--url", required=True)
    service.add_argument("--expected-build-id")
    service.add_argument("--expected-body")
    service.add_argument("--attempts", type=int, default=30)
    service.add_argument("--interval-seconds", type=float, default=1.0)

    current = subparsers.add_parser("current-build-id")
    current.add_argument("--runtime-dir", type=Path, required=True)

    release = subparsers.add_parser("release-path")
    release.add_argument("--runtime-dir", type=Path, required=True)
    release.add_argument("--build-id", required=True)

    select = subparsers.add_parser("select-release")
    select.add_argument("--runtime-dir", type=Path, required=True)
    select.add_argument("--build-id", required=True)

    prune = subparsers.add_parser("prune-releases")
    prune.add_argument("--runtime-dir", type=Path, required=True)
    prune.add_argument("--keep-previous", type=int, default=2)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    try:
        if arguments.command == "verify-artifact":
            verify_artifact(arguments.artifact_dir, arguments.output_dir)
        elif arguments.command == "verify-runtime":
            verify_runtime(
                expected_build_id=arguments.expected_build_id,
                expected_version=arguments.expected_version,
                config_path=arguments.config,
            )
        elif arguments.command == "verify-service":
            verify_loopback_service(
                arguments.url,
                expected_build_id=arguments.expected_build_id,
                expected_body=arguments.expected_body,
                attempts=arguments.attempts,
                interval_seconds=arguments.interval_seconds,
            )
        elif arguments.command == "current-build-id":
            print(current_build_id(arguments.runtime_dir))
        elif arguments.command == "release-path":
            print(release_path(arguments.runtime_dir, arguments.build_id))
        elif arguments.command == "select-release":
            select_release(arguments.runtime_dir, arguments.build_id)
        elif arguments.command == "prune-releases":
            prune_releases(
                arguments.runtime_dir,
                keep_previous=arguments.keep_previous,
            )
        else:  # pragma: no cover - argparse owns the choices.
            raise AssertionError(arguments.command)
    except InstallValidationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
