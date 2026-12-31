from __future__ import annotations

import json
import plistlib
import sqlite3
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

import opentrainer.doctor as doctor_module
from opentrainer.config import AthleteConfig, Config
from opentrainer.db.migrate import apply_migrations
from opentrainer.doctor import (
    _database_report,
    _NoRedirectHandler,
    collect_doctor_report,
    latest_backup_freshness,
    probe_live_meta,
)

# These probe launchd and the `runtime/current -> releases/<build-id>` symlink
# layout that scripts/install.sh creates. Windows has neither os.getuid() to
# address a launchd domain nor meaningful os.access(X_OK) — every readable file
# reports as executable there. They still run on Linux, where the POSIX
# primitives behave, and on the macOS gate where the real thing is installed.
not_on_windows = pytest.mark.skipif(
    sys.platform == "win32",
    reason="launchd and POSIX executable bits do not exist on Windows",
)


def _config(tmp_path: Path) -> Config:
    config_path = tmp_path / "config.toml"
    config_path.write_text("# doctor test\n", encoding="utf-8")
    data = tmp_path / "data"
    data.mkdir()
    return Config(
        config_path=config_path,
        data_dir=data,
        db_path=data / "tracker.db",
        raw_dir=data / "raw",
        log_dir=data / "logs",
        garmin_email="test@example.com",
        backfill_since=date(2026, 1, 1),
        daily_overlap_days=1,
        fit_mount_candidates=[],
        athlete=AthleteConfig(max_hr=190, gender="male", resting_hr=50),
    )


def _plist(path: Path, label: str, program: Path, config: Config, backup: Path) -> None:
    arguments = [str(program), "--config", str(config.config_path)]
    if label.endswith(".daily"):
        arguments.extend(["sync", "daily"])
    elif label.endswith(".backup"):
        arguments.extend(["backup", "--out", str(backup), "--keep", "8"])
    else:
        arguments.extend(
            [
                "dashboard",
                "--address",
                "127.0.0.1",
                "--port",
                "8000",
            ]
        )
    with path.open("wb") as handle:
        plistlib.dump(
            {
                "Label": label,
                "ProgramArguments": arguments,
            },
            handle,
        )


@not_on_windows
def test_collect_doctor_report_is_structured_and_checks_launchd_freshness(
    tmp_path: Path, monkeypatch
) -> None:
    cfg = _config(tmp_path)
    apply_migrations(cfg.db_path)
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            "INSERT INTO sync_runs "
            "(started_at, ended_at, mode, status, items_synced) VALUES (?, ?, ?, ?, ?)",
            (
                "2026-07-24T11:00:00+00:00",
                "2026-07-24T12:00:00+00:00",
                "api",
                "success",
                10,
            ),
        )

    runtime = tmp_path / "runtime"
    release_program = runtime / "releases" / "test-build" / "bin" / "opentrainer"
    release_program.parent.mkdir(parents=True)
    release_program.write_text("#!/bin/sh\n", encoding="utf-8")
    release_program.chmod(0o755)
    (runtime / "current").symlink_to(
        Path("releases") / "test-build",
        target_is_directory=True,
    )
    program = runtime / "current" / "bin" / "opentrainer"
    launch_agents = tmp_path / "LaunchAgents"
    launch_agents.mkdir()
    backup = tmp_path / "backups"
    backup.mkdir()
    (backup / "tracker-20260724-120000.db").write_bytes(b"db")
    (backup / "raw-20260724-120000.tar.gz").write_bytes(b"raw")
    (backup / "manifest-20260724-120000.json").write_text(
        json.dumps(
            {
                "timestamp": "20260724-120000",
                "created_at": "2026-07-24T12:00:00+00:00",
                "db": {
                    "name": "tracker-20260724-120000.db",
                    "sha256": "0" * 64,
                },
                "raw": {
                    "name": "raw-20260724-120000.tar.gz",
                    "sha256": "0" * 64,
                },
            }
        ),
        encoding="utf-8",
    )
    for name in ("daily", "backup", "dashboard"):
        label = f"com.user.opentrainer.{name}"
        _plist(launch_agents / f"{label}.plist", label, program, cfg, backup)

    def fake_run(command, **_kwargs):
        if command[0] == "launchctl":
            state = (
                "state = running\npid = 123\n"
                if command[-1].endswith("dashboard")
                else "state = waiting\nlast exit code = 0\n"
            )
            return SimpleNamespace(
                returncode=0,
                stdout=state,
                stderr="",
            )
        return SimpleNamespace(
            returncode=0,
            stdout="opentrainer 0.2.0 build=test-build\n",
            stderr="",
        )

    monkeypatch.setattr("opentrainer.doctor.get_password", lambda _email: "present")
    monkeypatch.setattr("opentrainer.doctor.subprocess.run", fake_run)
    monkeypatch.setattr(
        "opentrainer.doctor.probe_live_meta",
        lambda _build_id: {
            "endpoint": "http://127.0.0.1:8000/api/v1/meta",
            "state": "current",
            "reachable": True,
            "build_id": "test-build",
            "matches_package": True,
            "reason": None,
        },
    )
    monkeypatch.setattr(
        "opentrainer.doctor.load_build_manifest",
        lambda: {
            "build_id": "test-build",
            "package_version": "0.2.0",
            "schema_head": 22,
            "algorithm_versions": {},
        },
    )

    report = collect_doctor_report(
        cfg,
        launchd=True,
        launch_agents_dir=launch_agents,
        now=datetime(2026, 7, 25, 0, 0, tzinfo=UTC),
    )

    assert report["status"] == "degraded"  # analysis fixture is intentionally missing
    checks = report["checks"]
    assert checks["database"]["daily_sync"]["fresh"] is True
    assert checks["database"]["specialized_tables"] == {
        "activity_splits_auto": {
            "row_count": 0,
            "parser_owner": False,
            "consumer": False,
        },
        "activity_best_efforts": {
            "row_count": 0,
            "parser_owner": False,
            "consumer": False,
        },
        "strength_sets": {
            "row_count": 0,
            "parser_owner": False,
            "consumer": False,
        },
        "swim_lengths": {
            "row_count": 0,
            "parser_owner": False,
            "consumer": False,
        },
    }
    assert checks["launchd"]["backup"]["fresh"] is True
    assert checks["launchd"]["runtime_build_matches_package"] is True
    assert checks["launchd"]["live_meta"]["matches_package"] is True
    assert all(
        job["loaded"] and job["last_exit"] == 0
        for name, job in checks["launchd"]["jobs"].items()
        if name in {"daily", "backup"}
    )
    assert all(
        job["loaded"]
        and job["state"] == "running"
        and job["service_contract"]["loopback_only"]
        for name, job in checks["launchd"]["jobs"].items()
        if name == "dashboard"
    )


def test_collect_doctor_report_catches_keyring_error(tmp_path: Path, monkeypatch) -> None:
    import keyring.errors

    cfg = _config(tmp_path)
    apply_migrations(cfg.db_path)
    monkeypatch.setattr(
        "opentrainer.doctor.get_password",
        lambda _email: (_ for _ in ()).throw(
            keyring.errors.NoKeyringError("unavailable")
        ),
    )

    report = collect_doctor_report(cfg, launchd=False)

    assert report["status"] == "degraded"
    assert report["checks"]["credentials"]["state"] == "unavailable"
    assert "NoKeyringError" in report["checks"]["credentials"]["error"]


@not_on_windows
def test_collect_doctor_does_not_execute_an_untrusted_plist_program(
    tmp_path: Path,
    monkeypatch,
) -> None:
    cfg = _config(tmp_path)
    apply_migrations(cfg.db_path)
    launch_agents = tmp_path / "LaunchAgents"
    launch_agents.mkdir()
    backup = tmp_path / "backups"
    backup.mkdir()
    untrusted = tmp_path / "current" / "bin" / "opentrainer"
    untrusted.parent.mkdir(parents=True)
    untrusted.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    untrusted.chmod(0o755)
    label = "com.user.opentrainer.daily"
    _plist(
        launch_agents / f"{label}.plist",
        label,
        untrusted,
        cfg,
        backup,
    )
    executed: list[list[str]] = []

    def fake_run(command, **_kwargs):
        executed.append(command)
        assert command[0] == "launchctl"
        return SimpleNamespace(returncode=1, stdout="", stderr="not loaded")

    monkeypatch.setattr("opentrainer.doctor.get_password", lambda _email: "present")
    monkeypatch.setattr("opentrainer.doctor.subprocess.run", fake_run)
    monkeypatch.setattr(
        "opentrainer.doctor.probe_live_meta",
        lambda _build_id: {"matches_package": False},
    )

    report = collect_doctor_report(
        cfg,
        launchd=True,
        launch_agents_dir=launch_agents,
    )

    daily = report["checks"]["launchd"]["jobs"]["daily"]
    assert daily["points_to_current_release"] is False
    assert daily["runtime"]["error"] == "program_is_not_runtime_current_cli"
    assert "Login Items & Extensions" in daily["recovery_hint"]
    assert executed
    assert all(command[0] == "launchctl" for command in executed)


def test_daily_freshness_ignores_fit_success_and_api_partial(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    apply_migrations(cfg.db_path)
    with sqlite3.connect(cfg.db_path) as conn:
        conn.executemany(
            "INSERT INTO sync_runs "
            "(started_at, ended_at, mode, status, items_synced) "
            "VALUES (?, ?, ?, ?, ?)",
            [
                (
                    "2026-07-20T11:00:00+00:00",
                    "2026-07-20T12:00:00+00:00",
                    "api",
                    "success",
                    10,
                ),
                (
                    "2026-07-24T11:00:00+00:00",
                    "2026-07-24T12:00:00+00:00",
                    "fit",
                    "success",
                    1,
                ),
                (
                    "2026-07-24T12:00:00+00:00",
                    "2026-07-24T13:00:00+00:00",
                    "api",
                    "partial",
                    5,
                ),
            ],
        )

    report = _database_report(
        cfg,
        datetime(2026, 7, 25, 0, 0, tzinfo=UTC),
    )

    assert report["daily_sync"]["status"] == "success"
    assert report["daily_sync"]["ended_at"] == "2026-07-20T12:00:00+00:00"
    assert report["daily_sync"]["fresh"] is False
    assert report["daily_sync"]["reason"] == "daily_sync_older_than_36_hours"


def test_doctor_finds_complete_pair_in_configured_external_directory(
    tmp_path: Path,
) -> None:
    cfg = _config(tmp_path)
    backup = tmp_path / "external-backups"
    backup.mkdir()
    stamp = "20260724-120000"
    (backup / f"tracker-{stamp}.db").write_bytes(b"db")
    (backup / f"raw-{stamp}.tar.gz").write_bytes(b"raw")
    (backup / f"manifest-{stamp}.json").write_text(
        json.dumps(
            {
                "timestamp": stamp,
                "created_at": "2026-07-24T12:00:00+00:00",
                "db": {
                    "name": f"tracker-{stamp}.db",
                    "sha256": "0" * 64,
                },
                "raw": {
                    "name": f"raw-{stamp}.tar.gz",
                    "sha256": "0" * 64,
                },
            }
        ),
        encoding="utf-8",
    )
    configured = replace(cfg, backup_dir=backup)
    launch_agents = tmp_path / "empty-launch-agents"
    launch_agents.mkdir()

    report = latest_backup_freshness(
        configured,
        launch_agents_dir=launch_agents,
        now=datetime(2026, 7, 25, 0, 0, tzinfo=UTC),
    )

    assert report["fresh"] is True
    assert report["directory"] == str(backup.resolve())
    assert report["latest_manifest"].endswith(f"manifest-{stamp}.json")


def test_probe_live_meta_compares_loopback_build(
    monkeypatch,
) -> None:
    requested: list[str] = []

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self, _limit: int) -> bytes:
            return json.dumps(
                {"deployment": {"build_id": "expected-build"}}
            ).encode()

    def fake_urlopen(request, *, timeout):
        requested.append(request.full_url)
        assert timeout == 2
        return Response()

    monkeypatch.setattr("opentrainer.doctor._open_loopback_url", fake_urlopen)

    report = probe_live_meta("expected-build")

    assert report["state"] == "current"
    assert report["matches_package"] is True
    assert requested == ["http://127.0.0.1:8000/api/v1/meta"]


def test_probe_live_meta_reports_stopped_service_without_raising(monkeypatch) -> None:
    monkeypatch.setattr(
        "opentrainer.doctor._open_loopback_url",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            urllib.error.URLError("connection refused")
        ),
    )

    report = probe_live_meta("expected-build")

    assert report["state"] == "unavailable"
    assert report["reachable"] is False
    assert report["matches_package"] is None
    assert report["reason"] == "dashboard_service_unavailable:URLError"


def test_probe_live_meta_refuses_non_loopback_without_network(monkeypatch) -> None:
    called = False

    def unexpected_call(*_args, **_kwargs):
        nonlocal called
        called = True
        raise AssertionError("network must not be called")

    monkeypatch.setattr(
        "opentrainer.doctor._open_loopback_url",
        unexpected_call,
    )

    report = probe_live_meta(
        "expected-build",
        endpoint="http://192.168.1.10:8000",
    )

    assert report["state"] == "unsafe_configuration"
    assert report["reason"] == "dashboard_meta_probe_requires_loopback_http"
    assert called is False


def test_doctor_probe_redirect_handler_never_follows_location() -> None:
    handler = _NoRedirectHandler()

    assert (
        handler.redirect_request(
            urllib.request.Request("http://127.0.0.1:8000/api/v1/meta"),
            None,
            302,
            "Found",
            {},
            "https://example.invalid/",
        )
        is None
    )


def test_doctor_datetime_and_url_helpers_cover_invalid_inputs(monkeypatch) -> None:
    now = datetime(2026, 7, 25, 12, 0, tzinfo=UTC)

    assert doctor_module._iso_datetime(None) is None
    assert doctor_module._iso_datetime("not-a-date") is None
    assert doctor_module._iso_datetime("2026-07-25T10:00:00") == datetime(
        2026,
        7,
        25,
        10,
        0,
        tzinfo=UTC,
    )
    assert doctor_module._age_hours(None, now) is None
    assert doctor_module._age_hours(datetime(2026, 7, 26, tzinfo=UTC), now) == 0

    opened: list[tuple[str, float]] = []

    class Opener:
        def open(self, request, *, timeout):
            opened.append((request.full_url, timeout))
            return "response"

    monkeypatch.setattr(
        urllib.request,
        "build_opener",
        lambda handler: Opener(),
    )
    request = urllib.request.Request("http://127.0.0.1:8000/api/v1/meta")

    assert doctor_module._open_loopback_url(request, timeout=0.5) == "response"
    assert opened == [("http://127.0.0.1:8000/api/v1/meta", 0.5)]


@not_on_windows
def test_doctor_process_probes_report_os_and_timeout_failures(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        doctor_module.subprocess,
        "run",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("unavailable")),
    )
    launchctl = doctor_module._launchctl_state("com.user.opentrainer.daily")

    assert launchctl == {
        "loaded": False,
        "state": None,
        "pid": None,
        "last_exit": None,
        "error": "unavailable",
    }
    assert doctor_module._runtime_version(tmp_path / "missing") == {
        "executable": False,
        "version": None,
        "build_id": None,
        "error": None,
    }

    executable = tmp_path / "opentrainer"
    executable.write_text("#!/bin/sh\n", encoding="utf-8")
    executable.chmod(0o755)
    monkeypatch.setattr(
        doctor_module.subprocess,
        "run",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            subprocess.TimeoutExpired("opentrainer", 15)
        ),
    )

    runtime = doctor_module._runtime_version(executable)

    assert runtime["executable"] is True
    assert runtime["version"] is None
    assert runtime["build_id"] is None
    assert "timed out" in runtime["error"]


@not_on_windows
def test_current_release_validation_rejects_unsafe_and_invalid_targets(
    tmp_path: Path,
) -> None:
    unsafe_runtime = tmp_path / "unsafe-runtime"
    outside_releases = tmp_path / "outside-releases"
    outside_releases.mkdir()
    unsafe_runtime.mkdir()
    (unsafe_runtime / "releases").symlink_to(outside_releases)
    (unsafe_runtime / "current").symlink_to(
        Path("releases") / "build",
        target_is_directory=True,
    )

    assert doctor_module._is_current_release_program(
        unsafe_runtime / "current" / "bin" / "opentrainer"
    ) == (False, "runtime_releases_directory_is_unsafe")

    broken_runtime = tmp_path / "broken-runtime"
    (broken_runtime / "releases").mkdir(parents=True)
    (broken_runtime / "current").symlink_to(
        Path("releases") / "missing",
        target_is_directory=True,
    )

    assert doctor_module._is_current_release_program(
        broken_runtime / "current" / "bin" / "opentrainer"
    ) == (False, "runtime_current_target_is_invalid")

    nonexec_runtime = tmp_path / "nonexec-runtime"
    release_program = (
        nonexec_runtime / "releases" / "build" / "bin" / "opentrainer"
    )
    release_program.parent.mkdir(parents=True)
    release_program.write_text("#!/bin/sh\n", encoding="utf-8")
    release_program.chmod(0o644)
    (nonexec_runtime / "current").symlink_to(
        Path("releases") / "build",
        target_is_directory=True,
    )

    assert doctor_module._is_current_release_program(
        nonexec_runtime / "current" / "bin" / "opentrainer"
    ) == (False, "runtime_current_target_is_invalid")


def test_probe_live_meta_reports_configuration_http_and_payload_failures(
    monkeypatch,
) -> None:
    invalid_port = probe_live_meta(
        "expected",
        endpoint="http://127.0.0.1:not-a-port",
    )
    invalid_path = probe_live_meta(
        "expected",
        endpoint="http://127.0.0.1:8000/wrong",
    )

    assert invalid_port["state"] == "invalid_configuration"
    assert invalid_port["reason"].startswith("invalid_dashboard_url:")
    assert invalid_path["reason"] == "dashboard_url_path_must_be_empty_or_api_v1_meta"

    monkeypatch.setattr(
        doctor_module,
        "_open_loopback_url",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            urllib.error.HTTPError(
                "http://127.0.0.1:8000/api/v1/meta",
                503,
                "Unavailable",
                {},
                None,
            )
        ),
    )
    assert probe_live_meta("expected")["reason"] == "meta_http_status:503"

    class Response:
        def __init__(self, payload: bytes, status: int = 200) -> None:
            self.payload = payload
            self.status = status

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self, _limit: int) -> bytes:
            return self.payload

    monkeypatch.setattr(
        doctor_module,
        "_open_loopback_url",
        lambda *_args, **_kwargs: Response(b"{}", status=204),
    )
    assert probe_live_meta("expected")["reason"] == "meta_http_status:204"

    monkeypatch.setattr(
        doctor_module,
        "_open_loopback_url",
        lambda *_args, **_kwargs: Response(b"x" * (1024 * 1024 + 1)),
    )
    assert probe_live_meta("expected")["reason"] == "meta_response_too_large"

    monkeypatch.setattr(
        doctor_module,
        "_open_loopback_url",
        lambda *_args, **_kwargs: Response(
            json.dumps({"deployment": {"build_id": ""}}).encode()
        ),
    )
    invalid_payload = probe_live_meta("expected")
    assert invalid_payload["state"] == "invalid_response"
    assert invalid_payload["reason"] == "invalid_meta_response:TypeError"


def test_plist_backup_and_database_error_fallbacks(
    tmp_path: Path,
    monkeypatch,
) -> None:
    label = "com.user.opentrainer.daily"
    invalid_plist = tmp_path / "invalid.plist"
    invalid_plist.write_bytes(b"not a plist")
    invalid_structure = tmp_path / "invalid-structure.plist"
    with invalid_structure.open("wb") as handle:
        plistlib.dump({"Label": "wrong", "ProgramArguments": []}, handle)

    assert doctor_module._argument_value("not-a-list", "--port") is None
    assert doctor_module._read_plist(invalid_plist, label)["plist_valid"] is False
    assert doctor_module._read_plist(invalid_structure, label)["error"] == (
        "plist label or ProgramArguments is invalid"
    )

    config_root = tmp_path / "config-root"
    config_root.mkdir()
    cfg = _config(config_root)
    manifest = tmp_path / "manifest.json"
    manifest.write_text("{not-json", encoding="utf-8")
    monkeypatch.setattr(
        "opentrainer.db.restore.latest_complete_backup_manifest",
        lambda _directories: manifest,
    )
    backup = doctor_module._latest_backup(
        cfg,
        {"program_arguments": []},
        datetime.now(UTC),
    )

    assert backup["latest_manifest"] == str(manifest)
    assert backup["age_hours"] is not None

    cfg.db_path.touch()
    monkeypatch.setattr(
        doctor_module,
        "current_version",
        lambda _path: (_ for _ in ()).throw(sqlite3.DatabaseError("corrupt")),
    )
    database = doctor_module._database_report(cfg, datetime.now(UTC))

    assert database["readable"] is False
    assert database["error"] == "DatabaseError: corrupt"


def test_daily_sync_freshness_handles_missing_database(tmp_path: Path) -> None:
    report = doctor_module.daily_sync_freshness(
        _config(tmp_path),
        now=datetime(2026, 7, 25, tzinfo=UTC),
    )

    assert report["fresh"] is False
    assert report["reason"] == "successful_sync_missing"
