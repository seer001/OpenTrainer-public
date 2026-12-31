from __future__ import annotations

import os
import plistlib
import stat
import subprocess
import sys
from pathlib import Path

import pytest

# scripts/install.sh installs launchd jobs and shells out to plutil, so it can
# only ever run on macOS. Exercising it elsewhere would test something that
# cannot exist there; the macOS CI job is where these actually run.
pytestmark = pytest.mark.skipif(
    sys.platform != "darwin", reason="the installer is macOS-only (launchd, plutil)"
)

PROJECT = Path(__file__).resolve().parents[2]
INSTALLER = PROJECT / "scripts" / "install.sh"
BACKUP_WRAPPER = PROJECT / "scripts" / "backup.sh"


def _executable(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)


def _fake_tools(tmp_path: Path) -> tuple[Path, Path, Path]:
    bin_dir = tmp_path / "fake-bin"
    bin_dir.mkdir()
    launch_log = tmp_path / "launchctl.log"
    uv_log = tmp_path / "uv.log"
    artifact_builder = tmp_path / "fake_artifact_builder.py"
    _executable(
        artifact_builder,
        """#!/usr/bin/python3
import hashlib
import json
import os
import sys
import zipfile
from pathlib import Path

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
version = os.environ.get("FAKE_BUILD_VERSION", "0.2.0")
git_sha = os.environ.get("FAKE_GIT_SHA", "a" * 40)
build_id = f"{version}-{git_sha[:12]}"
wheel = out / f"opentrainer-{version}-py3-none-any.whl"
packaged = {
    "package_version": version,
    "git_sha": git_sha,
    "build_id": build_id,
    "build_time_utc": "2026-07-25T00:00:00Z",
    "frontend_tree_hash": "b" * 64,
    "schema_head": 23,
    "algorithm_versions": {},
    "toolchain": {},
}
with zipfile.ZipFile(wheel, "w") as archive:
    archive.writestr(
        "opentrainer/build_manifest.json",
        json.dumps(packaged, sort_keys=True),
    )
    archive.writestr(
        "opentrainer/web_dist/index.html",
        '<div id="root"></div>',
    )

digest = hashlib.sha256()
with zipfile.ZipFile(wheel) as archive:
    for name in sorted(
        item for item in archive.namelist() if not item.endswith("/")
    ):
        encoded = name.encode()
        content = archive.read(name)
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
release = {
    **packaged,
    "wheel": wheel.name,
    "wheel_sha256": hashlib.sha256(wheel.read_bytes()).hexdigest(),
    "unpacked_content_sha256": digest.hexdigest(),
}
if os.environ.get("FAKE_BAD_WHEEL_SHA") == "1":
    release["wheel_sha256"] = "0" * 64
(out / f"release-{build_id}.json").write_text(
    json.dumps(release, sort_keys=True),
    encoding="utf-8",
)
""",
    )
    _executable(
        bin_dir / "uv",
        f"""#!/bin/sh
set -eu
printf '%s\\n' "$*" >> '{uv_log}'
case "$1" in
  run)
    while [ "$#" -gt 0 ]; do
      if [ "$1" = "--out-dir" ]; then shift; out="$1"; fi
      shift || true
    done
    '{artifact_builder}' "$out"
    ;;
  venv)
    runtime=""
    relocatable=0
    for value in "$@"; do
      if [ "$value" = "--relocatable" ]; then relocatable=1; fi
    done
    for value in "$@"; do runtime="$value"; done
    mkdir -p "$runtime/bin"
    if [ "$relocatable" = 1 ]; then
      : > "$runtime/.relocatable"
    fi
    printf '%s\\n' '#!/bin/sh' > "$runtime/bin/python"
    printf '%s\\n' 'case " $* " in' >> "$runtime/bin/python"
    printf '%s\\n' '  *"web_dist/index.html"*)' \
      >> "$runtime/bin/python"
    printf '%s\\n' '    if [ "${{FAKE_SPA_MISSING:-0}}" = 1 ]; then' \
      >> "$runtime/bin/python"
    printf '%s\\n' '      echo "packaged SPA is missing" >&2; exit 1' \
      >> "$runtime/bin/python"
    printf '%s\\n' '    fi;;' >> "$runtime/bin/python"
    printf '%s\\n' 'esac' >> "$runtime/bin/python"
    printf '%s\\n' 'case " $* " in' >> "$runtime/bin/python"
    printf '%s\\n' '  *" verify-runtime "*" --config "*)' >> "$runtime/bin/python"
    printf '%s\\n' '    if [ "${{FAKE_SCHEMA_FAIL:-0}}" = 1 ]; then' \
      >> "$runtime/bin/python"
    printf '%s\\n' '      echo "configured DB schema differs from release head" >&2' \
      >> "$runtime/bin/python"
    printf '%s\\n' '      exit 1' >> "$runtime/bin/python"
    printf '%s\\n' '    fi;;' >> "$runtime/bin/python"
    printf '%s\\n' 'esac' >> "$runtime/bin/python"
    printf '%s\\n' 'case " $* " in' >> "$runtime/bin/python"
    printf '%s\\n' \
      '  *" --expected-build-id ${{FAKE_RUNTIME_REJECT_BUILD:-__none__}} "*)' \
      >> "$runtime/bin/python"
    printf '%s\\n' '    echo "runtime build rejected" >&2; exit 1;;' \
      >> "$runtime/bin/python"
    printf '%s\\n' 'esac' >> "$runtime/bin/python"
    printf '%s\\n' 'case " $* " in' >> "$runtime/bin/python"
    printf '%s\\n' '  *" verify-service "*)' >> "$runtime/bin/python"
    printf '%s\\n' '    if [ "${{FAKE_SERVICE_PROBE_FAIL:-0}}" = 1 ]; then' \
      >> "$runtime/bin/python"
    printf '%s\\n' '      echo "service did not become ready" >&2; exit 1' \
      >> "$runtime/bin/python"
    printf '%s\\n' '    fi;;' >> "$runtime/bin/python"
    printf '%s\\n' 'esac' >> "$runtime/bin/python"
    printf '%s\\n' 'exit 0' >> "$runtime/bin/python"
    chmod 755 "$runtime/bin/python"
    ;;
  pip)
    python=""
    while [ "$#" -gt 0 ]; do
      if [ "$1" = "--python" ]; then shift; python="$1"; fi
      shift || true
    done
    bindir=$(dirname "$python")
    printf '%s\\n' '#!/bin/sh' > "$bindir/opentrainer"
    printf '%s\\n' \
      'if [ ! -f "$(dirname "$0")/../.relocatable" ] && [ ! -x "'"$python"'" ]; then' \
      >> "$bindir/opentrainer"
    printf '%s\\n' '  echo "stale virtualenv interpreter" >&2; exit 126' \
      >> "$bindir/opentrainer"
    printf '%s\\n' 'fi' >> "$bindir/opentrainer"
    printf '%s\\n' 'if [ "${{FAKE_RELEASE_CLI_FAIL:-0}}" = 1 ]; then' \
      >> "$bindir/opentrainer"
    printf '%s\\n' '  echo "release CLI smoke failed" >&2; exit 1' \
      >> "$bindir/opentrainer"
    printf '%s\\n' 'fi' >> "$bindir/opentrainer"
    printf '%s\\n' 'if [ "${{1:-}}" = "--version" ]; then' \
      >> "$bindir/opentrainer"
    installed_version="${{FAKE_BUILD_VERSION:-0.2.0}}"
    installed_sha="${{FAKE_GIT_SHA:-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa}}"
    installed_prefix=$(printf '%.12s' "$installed_sha")
    printf '  echo "opentrainer %s build=%s-%s"\\n' \
      "$installed_version" "$installed_version" "$installed_prefix" \
      >> "$bindir/opentrainer"
    printf '%s\\n' 'fi' >> "$bindir/opentrainer"
    printf '%s\\n' 'exit 0' >> "$bindir/opentrainer"
    chmod 755 "$bindir/opentrainer"
    ;;
  *) exit 2 ;;
esac
""",
    )
    _executable(
        bin_dir / "launchctl",
        f"""#!/bin/sh
printf '%s\\n' "$*" >> '{launch_log}'
case "$*" in
  *"bootstrap"*"${{FAKE_LAUNCHCTL_FAIL_MATCH:-__none__}}"*) exit 1 ;;
esac
exit 0
""",
    )
    _executable(
        bin_dir / "swift",
        """#!/bin/sh
set -eu
shift
for value in "$@"; do
  case "$value" in
    *"com.user.opentrainer.${FAKE_BTM_DISALLOWED:-__none__}.plist")
      echo "error: macOS background execution requires approval for $(basename "$value")" >&2
      exit 1
      ;;
  esac
done
exit 0
""",
    )
    return bin_dir, launch_log, uv_log


def _environment(tmp_path: Path, bin_dir: Path) -> dict[str, str]:
    home = tmp_path / "home"
    home.mkdir()
    return {
        **os.environ,
        "HOME": str(home),
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "OPENTRAINER_SWIFT": str(bin_dir / "swift"),
    }


def _write_installed_config(home: Path) -> Path:
    support = home / "Library" / "Application Support" / "OpenTrainer"
    support.mkdir(parents=True, exist_ok=True)
    config = support / "config.toml"
    config.write_text(
        """[paths]
data_dir = "data"
db_path = "data/tracker.db"
raw_dir = "data/raw"
log_dir = "logs"
[garmin]
email = "test@example.com"
[sync]
backfill_since = "2020-01-01"
daily_overlap_days = 3
[fit]
mount_candidates = []
""",
        encoding="utf-8",
    )
    return config


def _run_install(
    env: dict[str, str],
    *arguments: str,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["/bin/bash", str(INSTALLER), *arguments],
        cwd=PROJECT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def _support(env: dict[str, str]) -> Path:
    return (
        Path(env["HOME"])
        / "Library"
        / "Application Support"
        / "OpenTrainer"
    )


def test_install_uses_isolated_library_runtime_and_modern_launchctl(tmp_path: Path) -> None:
    bin_dir, launch_log, _uv_log = _fake_tools(tmp_path)
    env = _environment(tmp_path, bin_dir)
    home = Path(env["HOME"])
    config = _write_installed_config(home)

    result = _run_install(env)

    assert result.returncode == 0, result.stderr
    support = _support(env)
    runtime = support / "runtime"
    current = runtime / "current"
    runtime_bin = current / "bin" / "opentrainer"
    log_dir = home / "Library" / "Logs" / "OpenTrainer"
    backup_dir = support / "backups"
    agents = home / "Library" / "LaunchAgents"
    assert current.is_symlink()
    assert current.readlink() == Path("releases/0.2.0-aaaaaaaaaaaa")
    assert (
        runtime
        / "releases"
        / "0.2.0-aaaaaaaaaaaa"
        / "release-manifest.json"
    ).is_file()
    assert not (runtime / ".installer-lock").exists()
    assert runtime_bin.is_file()
    assert config.is_file()
    assert stat.S_IMODE(support.stat().st_mode) == 0o700
    assert stat.S_IMODE(log_dir.stat().st_mode) == 0o700
    assert stat.S_IMODE(backup_dir.stat().st_mode) == 0o700

    for job in ("daily", "backup", "dashboard"):
        plist_path = agents / f"com.user.opentrainer.{job}.plist"
        assert plist_path.is_file()
        assert stat.S_IMODE(plist_path.stat().st_mode) == 0o600
        plist = plistlib.loads(plist_path.read_bytes())
        joined = " ".join(plist["ProgramArguments"])
        assert str(runtime_bin) in joined
        assert str(config) in joined
        assert str(PROJECT) not in joined
        assert "/Documents/" not in joined
        assert str(log_dir) in plist["StandardOutPath"]
        assert str(log_dir) in plist["StandardErrorPath"]
        assert (
            plist["EnvironmentVariables"]["OPENTRAINER_BACKUP_DIR"]
            == str(backup_dir)
        )
    backup = plistlib.loads(
        (agents / "com.user.opentrainer.backup.plist").read_bytes()
    )
    daily = plistlib.loads(
        (agents / "com.user.opentrainer.daily.plist").read_bytes()
    )
    assert daily["RunAtLoad"] is True
    assert str(backup_dir) in " ".join(backup["ProgramArguments"])
    dashboard = plistlib.loads(
        (agents / "com.user.opentrainer.dashboard.plist").read_bytes()
    )
    assert dashboard["RunAtLoad"] is True
    assert dashboard["KeepAlive"] is True
    assert dashboard["ThrottleInterval"] == 30
    assert "--address 127.0.0.1" in " ".join(dashboard["ProgramArguments"])
    assert "--port 8000" in " ".join(dashboard["ProgramArguments"])
    uv_calls = _uv_log.read_text(encoding="utf-8")
    assert "venv --python 3.12 --clear --relocatable" in uv_calls
    assert ".whl" in uv_calls

    calls = launch_log.read_text(encoding="utf-8")
    assert calls.count("bootout gui/") == 3
    assert calls.count("bootstrap gui/") == 3
    assert calls.count("print gui/") == 3
    assert " unload " not in f" {calls} "
    assert " load " not in f" {calls} "


def test_install_first_run_creates_private_config_but_does_not_load_jobs(
    tmp_path: Path,
) -> None:
    bin_dir, launch_log, _uv_log = _fake_tools(tmp_path)
    env = _environment(tmp_path, bin_dir)

    result = _run_install(env)

    config = (
        Path(env["HOME"])
        / "Library"
        / "Application Support"
        / "OpenTrainer"
        / "config.toml"
    )
    assert result.returncode == 0, result.stderr
    assert config.is_file()
    assert stat.S_IMODE(config.stat().st_mode) == 0o600
    assert (
        f'backup_dir = "{_support(env) / "backups"}"'
        in config.read_text(encoding="utf-8")
    )
    assert "edit" in result.stdout.lower()
    assert not launch_log.exists()
    current = _support(env) / "runtime" / "current"
    assert current.readlink() == Path("releases/0.2.0-aaaaaaaaaaaa")


def test_install_fails_before_tools_when_runtime_is_under_protected_documents(
    tmp_path: Path,
) -> None:
    bin_dir, launch_log, _uv_log = _fake_tools(tmp_path)
    env = _environment(tmp_path, bin_dir)
    env["OPENTRAINER_APP_SUPPORT"] = str(
        Path(env["HOME"]) / "Documents" / "OpenTrainer"
    )

    result = _run_install(env)

    assert result.returncode != 0
    assert "protected" in result.stderr.lower()
    assert not launch_log.exists()


def test_backup_wrapper_uses_isolated_runtime_not_project_venv() -> None:
    script = BACKUP_WRAPPER.read_text(encoding="utf-8")

    assert "Library/Application Support/OpenTrainer" in script
    assert "runtime/current/bin/opentrainer" in script
    assert 'PROJECT_DIR' not in script
    assert '/.venv/' not in script


def test_install_uses_the_shared_committed_ref_release_builder() -> None:
    script = INSTALLER.read_text(encoding="utf-8")

    assert "scripts/build_release.py" in script
    assert "--ref" in script
    assert "--reproducibility-check" in script
    assert "rsync" not in script


def test_install_can_consume_the_exact_preverified_artifact(
    tmp_path: Path,
) -> None:
    bin_dir, launch_log, uv_log = _fake_tools(tmp_path)
    env = _environment(tmp_path, bin_dir)
    _write_installed_config(Path(env["HOME"]))
    artifact_dir = tmp_path / "release-artifact"
    subprocess.run(
        [str(tmp_path / "fake_artifact_builder.py"), str(artifact_dir)],
        check=True,
    )
    env["OPENTRAINER_ARTIFACT_DIR"] = str(artifact_dir)

    result = _run_install(env)

    assert result.returncode == 0, result.stderr
    assert "Verifying the supplied release artifact" in result.stdout
    assert not any(
        line.startswith("run ") for line in uv_log.read_text(encoding="utf-8").splitlines()
    )
    assert launch_log.exists()


def test_artifact_verifier_refuses_unsafe_output_locations(
    tmp_path: Path,
) -> None:
    from scripts import install_runtime

    _bin_dir, _launch_log, _uv_log = _fake_tools(tmp_path)
    artifact_dir = tmp_path / "release-artifact"
    subprocess.run(
        [str(tmp_path / "fake_artifact_builder.py"), str(artifact_dir)],
        check=True,
    )

    with pytest.raises(
        install_runtime.InstallValidationError,
        match="must not overlap",
    ):
        install_runtime.verify_artifact(
            artifact_dir,
            artifact_dir / "verified",
        )

    symlink_target = tmp_path / "symlink-target"
    symlink_target.mkdir()
    symlink_output = tmp_path / "verified-symlink"
    symlink_output.symlink_to(symlink_target, target_is_directory=True)
    with pytest.raises(
        install_runtime.InstallValidationError,
        match="cannot be a symlink",
    ):
        install_runtime.verify_artifact(artifact_dir, symlink_output)

    nonempty_output = tmp_path / "verified-nonempty"
    nonempty_output.mkdir()
    sentinel = nonempty_output / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")
    with pytest.raises(
        install_runtime.InstallValidationError,
        match="must be empty",
    ):
        install_runtime.verify_artifact(artifact_dir, nonempty_output)
    assert sentinel.read_text(encoding="utf-8") == "keep"


def test_install_fails_closed_before_launchd_when_schema_preflight_fails(
    tmp_path: Path,
) -> None:
    bin_dir, launch_log, _uv_log = _fake_tools(tmp_path)
    env = _environment(tmp_path, bin_dir)
    _write_installed_config(Path(env["HOME"]))
    env["FAKE_SCHEMA_FAIL"] = "1"

    result = _run_install(env)

    assert result.returncode != 0
    assert "schema differs" in result.stderr.lower()
    assert not launch_log.exists()
    assert not (_support(env) / "runtime" / "current").exists()


def test_install_fails_closed_when_the_packaged_spa_is_missing(
    tmp_path: Path,
) -> None:
    bin_dir, launch_log, _uv_log = _fake_tools(tmp_path)
    env = _environment(tmp_path, bin_dir)
    _write_installed_config(Path(env["HOME"]))
    env["FAKE_SPA_MISSING"] = "1"

    result = _run_install(env)

    assert result.returncode != 0
    assert "packaged spa is missing" in result.stderr.lower()
    assert not launch_log.exists()
    assert not (_support(env) / "runtime" / "current").exists()


def test_install_runs_moved_release_cli_before_loading_launchd(tmp_path: Path) -> None:
    bin_dir, launch_log, _uv_log = _fake_tools(tmp_path)
    env = _environment(tmp_path, bin_dir)
    _write_installed_config(Path(env["HOME"]))
    env["FAKE_RELEASE_CLI_FAIL"] = "1"

    result = _run_install(env)

    assert result.returncode != 0
    assert "release cli smoke failed" in result.stderr.lower()
    assert not launch_log.exists()
    runtime = _support(env) / "runtime"
    assert not (runtime / "current").exists()
    assert not (runtime / "releases" / "0.2.0-aaaaaaaaaaaa").exists()


def test_install_rejects_tampered_release_before_creating_runtime(
    tmp_path: Path,
) -> None:
    bin_dir, launch_log, uv_log = _fake_tools(tmp_path)
    env = _environment(tmp_path, bin_dir)
    _write_installed_config(Path(env["HOME"]))
    env["FAKE_BAD_WHEEL_SHA"] = "1"

    result = _run_install(env)

    assert result.returncode != 0
    assert "sha-256 mismatch" in result.stderr.lower()
    assert not launch_log.exists()
    assert "venv" not in uv_log.read_text(encoding="utf-8")
    assert not (_support(env) / "runtime" / "current").exists()


def test_install_failure_after_cutover_restores_previous_current(
    tmp_path: Path,
) -> None:
    bin_dir, _launch_log, _uv_log = _fake_tools(tmp_path)
    env = _environment(tmp_path, bin_dir)
    _write_installed_config(Path(env["HOME"]))
    first = _run_install(env)
    assert first.returncode == 0, first.stderr

    env["FAKE_BUILD_VERSION"] = "0.3.0"
    env["FAKE_GIT_SHA"] = "b" * 40
    env["FAKE_LAUNCHCTL_FAIL_MATCH"] = "com.user.opentrainer.backup.plist"
    failed = _run_install(env)

    assert failed.returncode != 0
    assert "restoring previous current release" in failed.stderr.lower()
    current = _support(env) / "runtime" / "current"
    assert current.readlink() == Path("releases/0.2.0-aaaaaaaaaaaa")


def test_service_probe_failure_restores_previous_runtime_and_jobs(
    tmp_path: Path,
) -> None:
    bin_dir, launch_log, _uv_log = _fake_tools(tmp_path)
    env = _environment(tmp_path, bin_dir)
    _write_installed_config(Path(env["HOME"]))
    assert _run_install(env).returncode == 0
    env["FAKE_BUILD_VERSION"] = "0.3.0"
    env["FAKE_GIT_SHA"] = "b" * 40
    env["FAKE_SERVICE_PROBE_FAIL"] = "1"

    failed = _run_install(env)

    assert failed.returncode != 0
    assert "service did not become ready" in failed.stderr.lower()
    assert "restoring previous current release" in failed.stderr.lower()
    current = _support(env) / "runtime" / "current"
    assert current.readlink() == Path("releases/0.2.0-aaaaaaaaaaaa")
    calls = launch_log.read_text(encoding="utf-8")
    assert calls.count("bootstrap gui/") == 9


def test_first_cutover_failure_restores_valid_flat_runtime_job_plists(
    tmp_path: Path,
) -> None:
    bin_dir, launch_log, _uv_log = _fake_tools(tmp_path)
    env = _environment(tmp_path, bin_dir)
    config = _write_installed_config(Path(env["HOME"]))
    support = _support(env)
    flat_bin = support / "runtime" / "bin" / "opentrainer"
    flat_bin.parent.mkdir(parents=True)
    _executable(flat_bin, "#!/bin/sh\nexit 0\n")
    agents = Path(env["HOME"]) / "Library" / "LaunchAgents"
    agents.mkdir(parents=True)
    previous: dict[str, bytes] = {}
    for name, command in (
        ("daily", ["sync", "daily"]),
        ("backup", ["backup", "--out", str(support / "backups"), "--keep", "8"]),
    ):
        label = f"com.user.opentrainer.{name}"
        path = agents / f"{label}.plist"
        path.write_bytes(
            plistlib.dumps(
                {
                    "Label": label,
                    "ProgramArguments": [
                        str(flat_bin),
                        "--config",
                        str(config),
                        *command,
                    ],
                }
            )
        )
        previous[name] = path.read_bytes()
    env["FAKE_SERVICE_PROBE_FAIL"] = "1"

    failed = _run_install(env)

    assert failed.returncode != 0
    assert not (support / "runtime" / "current").exists()
    for name, content in previous.items():
        assert (
            agents / f"com.user.opentrainer.{name}.plist"
        ).read_bytes() == content
    assert not (agents / "com.user.opentrainer.dashboard.plist").exists()
    calls = launch_log.read_text(encoding="utf-8")
    assert calls.count("bootout gui/") == 6  # three before the attempt, three on rollback
    assert calls.count("bootstrap gui/") == 3 + len(previous)  # attempt, then restore


def test_installer_rollback_selects_existing_verified_release(
    tmp_path: Path,
) -> None:
    bin_dir, launch_log, uv_log = _fake_tools(tmp_path)
    env = _environment(tmp_path, bin_dir)
    _write_installed_config(Path(env["HOME"]))
    assert _run_install(env).returncode == 0
    env["FAKE_BUILD_VERSION"] = "0.3.0"
    env["FAKE_GIT_SHA"] = "b" * 40
    assert _run_install(env).returncode == 0
    uv_before = uv_log.read_text(encoding="utf-8")

    result = _run_install(env, "--rollback", "0.2.0-aaaaaaaaaaaa")

    assert result.returncode == 0, result.stderr
    current = _support(env) / "runtime" / "current"
    assert current.readlink() == Path("releases/0.2.0-aaaaaaaaaaaa")
    assert uv_log.read_text(encoding="utf-8") == uv_before
    assert "rolled back" in result.stdout.lower()
    assert launch_log.read_text(encoding="utf-8").count("bootstrap gui/") == 9


def test_installer_rollback_rejects_unknown_build_without_touching_jobs(
    tmp_path: Path,
) -> None:
    bin_dir, launch_log, _uv_log = _fake_tools(tmp_path)
    env = _environment(tmp_path, bin_dir)
    _write_installed_config(Path(env["HOME"]))
    assert _run_install(env).returncode == 0
    calls_before = launch_log.read_text(encoding="utf-8")

    result = _run_install(env, "--rollback", "0.1.0-cccccccccccc")

    assert result.returncode != 0
    assert "not installed" in result.stderr.lower()
    assert launch_log.read_text(encoding="utf-8") == calls_before
    assert (
        _support(env) / "runtime" / "current"
    ).readlink() == Path("releases/0.2.0-aaaaaaaaaaaa")


def test_repair_jobs_uses_current_release_without_rebuilding(
    tmp_path: Path,
) -> None:
    bin_dir, launch_log, uv_log = _fake_tools(tmp_path)
    env = _environment(tmp_path, bin_dir)
    _write_installed_config(Path(env["HOME"]))
    assert _run_install(env).returncode == 0
    uv_before = uv_log.read_text(encoding="utf-8")
    calls_before = launch_log.read_text(encoding="utf-8")

    result = _run_install(env, "--repair-jobs")

    assert result.returncode == 0, result.stderr
    assert "jobs repaired" in result.stdout.lower()
    assert uv_log.read_text(encoding="utf-8") == uv_before
    calls_after = launch_log.read_text(encoding="utf-8")
    assert calls_after.count("bootstrap gui/") == (
        calls_before.count("bootstrap gui/") + 3
    )


def test_repair_jobs_rejects_disallowed_background_item_before_reload(
    tmp_path: Path,
) -> None:
    bin_dir, launch_log, _uv_log = _fake_tools(tmp_path)
    env = _environment(tmp_path, bin_dir)
    _write_installed_config(Path(env["HOME"]))
    assert _run_install(env).returncode == 0
    calls_before = launch_log.read_text(encoding="utf-8")
    env["FAKE_BTM_DISALLOWED"] = "daily"

    result = _run_install(env, "--repair-jobs")

    assert result.returncode != 0
    assert "background execution requires approval" in result.stderr.lower()
    assert "com.user.opentrainer.daily" in result.stderr
    assert launch_log.read_text(encoding="utf-8") == calls_before


def test_failed_job_repair_boots_out_all_jobs(tmp_path: Path) -> None:
    bin_dir, launch_log, _uv_log = _fake_tools(tmp_path)
    env = _environment(tmp_path, bin_dir)
    _write_installed_config(Path(env["HOME"]))
    assert _run_install(env).returncode == 0
    env["FAKE_LAUNCHCTL_FAIL_MATCH"] = "com.user.opentrainer.backup.plist"

    result = _run_install(env, "--repair-jobs")

    assert result.returncode != 0
    assert "all jobs were booted out" in result.stderr.lower()
    calls = launch_log.read_text(encoding="utf-8")
    assert calls.count("bootout gui/") >= 6


def test_install_keeps_current_and_two_previous_releases(tmp_path: Path) -> None:
    bin_dir, _launch_log, _uv_log = _fake_tools(tmp_path)
    env = _environment(tmp_path, bin_dir)
    _write_installed_config(Path(env["HOME"]))
    releases = (
        ("0.2.0", "a"),
        ("0.3.0", "b"),
        ("0.4.0", "c"),
        ("0.5.0", "d"),
    )
    for version, sha_character in releases:
        env["FAKE_BUILD_VERSION"] = version
        env["FAKE_GIT_SHA"] = sha_character * 40
        result = _run_install(env)
        assert result.returncode == 0, result.stderr

    installed = {
        path.name
        for path in (_support(env) / "runtime" / "releases").iterdir()
        if path.is_dir()
    }
    assert installed == {
        "0.3.0-bbbbbbbbbbbb",
        "0.4.0-cccccccccccc",
        "0.5.0-dddddddddddd",
    }
    assert (
        _support(env) / "runtime" / "current"
    ).readlink() == Path("releases/0.5.0-dddddddddddd")


def test_installer_rejects_ambiguous_or_incomplete_arguments(tmp_path: Path) -> None:
    bin_dir, launch_log, _uv_log = _fake_tools(tmp_path)
    env = _environment(tmp_path, bin_dir)

    missing = _run_install(env, "--rollback")
    extra = _run_install(env, "--repair-jobs", "unexpected")

    assert missing.returncode == 2
    assert extra.returncode == 2
    assert not launch_log.exists()


def test_installer_fails_closed_when_another_installer_holds_the_lock(
    tmp_path: Path,
) -> None:
    bin_dir, launch_log, uv_log = _fake_tools(tmp_path)
    env = _environment(tmp_path, bin_dir)
    runtime = _support(env) / "runtime"
    (runtime / ".installer-lock").mkdir(parents=True)

    result = _run_install(env)

    assert result.returncode != 0
    assert "another installer" in result.stderr.lower()
    assert not launch_log.exists()
    assert not uv_log.exists()


def test_runtime_verifier_smokes_formal_config_without_mutating_it(
    tmp_path: Path,
    monkeypatch,
) -> None:
    from importlib import resources

    from opentrainer import build
    from opentrainer.analysis.constants import ALGORITHM_VERSIONS
    from opentrainer.api import app as api_app
    from opentrainer.api.routers import system
    from opentrainer.db.migrate import apply_migrations, required_schema_version
    from scripts import install_runtime

    package = tmp_path / "package"
    web_dist = package / "web_dist"
    web_dist.mkdir(parents=True)
    (web_dist / "index.html").write_text(
        '<div id="root"></div>',
        encoding="utf-8",
    )
    data = tmp_path / "data"
    db = data / "tracker.db"
    apply_migrations(db)
    config = tmp_path / "config.toml"
    config.write_text(
        f"""[paths]
data_dir = "{data}"
db_path = "{db}"
raw_dir = "{data / "raw"}"
log_dir = "{data / "logs"}"
[garmin]
email = "test@example.com"
[sync]
backfill_since = "2020-01-01"
daily_overlap_days = 3
[fit]
mount_candidates = []
""",
        encoding="utf-8",
    )
    build_id = "0.2.0-aaaaaaaaaaaa"
    provenance = {
        "package_version": "0.2.0",
        "git_sha": "a" * 40,
        "build_id": build_id,
        "build_time_utc": "2026-07-25T00:00:00Z",
        "frontend_tree_hash": "b" * 64,
        "schema_head": required_schema_version(),
        "algorithm_versions": dict(ALGORITHM_VERSIONS),
        "toolchain": {},
        "source": "manifest",
    }
    monkeypatch.setattr(resources, "files", lambda _package: package)
    monkeypatch.setattr(api_app, "WEB_DIST", web_dist)
    monkeypatch.setattr(system, "_frontend_build_exists", lambda *_args: True)
    monkeypatch.setattr(system, "load_build_manifest", lambda: provenance)
    monkeypatch.setattr(system, "package_version", lambda: "0.2.0")
    monkeypatch.setattr(build, "load_build_manifest", lambda: provenance)
    monkeypatch.setattr(build, "package_version", lambda: "0.2.0")
    monkeypatch.setitem(sys.modules, "fastapi.testclient", None)
    before = (config.stat().st_mtime_ns, db.stat().st_mtime_ns)

    install_runtime.verify_runtime(
        expected_build_id=build_id,
        expected_version="0.2.0",
        config_path=config,
    )

    assert (config.stat().st_mtime_ns, db.stat().st_mtime_ns) == before


def test_service_verifier_accepts_expected_loopback_build(monkeypatch) -> None:
    from scripts import install_runtime

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self, _limit: int) -> bytes:
            return b'{"deployment":{"build_id":"0.2.0-aaaaaaaaaaaa"}}'

    requested: list[str] = []

    def fake_urlopen(request, *, timeout):
        requested.append(request.full_url)
        assert timeout == 2
        return Response()

    monkeypatch.setattr(install_runtime, "_open_loopback_url", fake_urlopen)

    install_runtime.verify_loopback_service(
        "http://127.0.0.1:8000/api/v1/meta",
        expected_build_id="0.2.0-aaaaaaaaaaaa",
        attempts=1,
        interval_seconds=0,
    )

    assert requested == ["http://127.0.0.1:8000/api/v1/meta"]


def test_service_verifier_refuses_external_url_without_fetching(monkeypatch) -> None:
    from scripts import install_runtime

    called = False

    def unexpected_call(*_args, **_kwargs):
        nonlocal called
        called = True
        raise AssertionError("network must not be called")

    monkeypatch.setattr(install_runtime, "_open_loopback_url", unexpected_call)

    with pytest.raises(
        install_runtime.InstallValidationError,
        match="loopback HTTP",
    ):
        install_runtime.verify_loopback_service(
            "http://192.168.1.20:8000/api/v1/meta",
            attempts=1,
            interval_seconds=0,
        )

    assert called is False


def test_service_verifier_redirect_handler_never_follows_location() -> None:
    from scripts import install_runtime

    handler = install_runtime._NoRedirectHandler()

    assert (
        handler.redirect_request(
            None, None, 302, "Found", {}, "https://example.invalid/"
        )
        is None
    )
