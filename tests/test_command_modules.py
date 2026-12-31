"""Focused contracts for the split CLI command modules.

The Typer integration suite exercises the public command tree.  These tests
cover domain-level error reporting and terminal-state handling without hiding
the behavior behind Typer's command runner.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
import typer
from rich.console import Console

from opentrainer.commands import archive as archive_commands
from opentrainer.commands import auth as auth_commands
from opentrainer.commands import backup_restore as backup_commands
from opentrainer.commands import cadence as cadence_commands
from opentrainer.commands import doctor as doctor_commands
from opentrainer.commands import sync as sync_commands
from opentrainer.config import AthleteConfig, Config
from opentrainer.db.migrate import apply_migrations
from opentrainer.sync.repair_cadence import CadenceRepairItem, CadenceRepairReport


def _config(tmp_path: Path) -> Config:
    data = tmp_path / "data"
    raw = data / "raw"
    raw.mkdir(parents=True)
    config_path = tmp_path / "config.toml"
    config_path.write_text("# test\n", encoding="utf-8")
    db_path = data / "tracker.db"
    apply_migrations(db_path)
    return Config(
        config_path=config_path,
        data_dir=data,
        db_path=db_path,
        raw_dir=raw,
        log_dir=data / "logs",
        garmin_email="athlete@example.com",
        backfill_since=date(2026, 1, 1),
        daily_overlap_days=1,
        fit_mount_candidates=[tmp_path / "watch"],
        athlete=AthleteConfig(),
    )


def _console() -> Console:
    return Console(record=True, width=120)


def _cadence_item(action: str) -> CadenceRepairItem:
    return CadenceRepairItem(
        activity_id=1,
        source_activity_id="101",
        sport="running",
        action=action,
        reason="test_reason",
        record_count=2,
        cadence_count=2,
        changed_record_count=2 if action in {"raw_update", "applied"} else 0,
        archive_capture_id=7,
        current_median_spm=87.5,
        proposed_median_spm=175.0,
        summary_cadence_spm=174.0,
        summary_stream_ratio=1.99,
    )


def test_cadence_command_is_explicit_and_backs_up_before_apply(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = _config(tmp_path)
    console = _console()
    planned = CadenceRepairReport(dry_run=True, items=(_cadence_item("raw_update"),))
    monkeypatch.setattr(cadence_commands, "plan_cadence_repair", lambda **_kwargs: planned)
    schema_calls: list[Config] = []

    cadence_commands.repair_cadence(
        cfg,
        console,
        dry_run=True,
        apply=False,
        confirm=None,
        backup_dir=None,
        require_schema=schema_calls.append,
        maintenance_action=lambda _cfg, action: action(),
    )

    assert schema_calls == [cfg]
    assert "no database or archive files were changed" in console.export_text(clear=False)

    with pytest.raises(typer.BadParameter, match="requires --confirm"):
        cadence_commands.repair_cadence(
            cfg,
            console,
            dry_run=False,
            apply=True,
            confirm="wrong",
            backup_dir=tmp_path / "backups",
            require_schema=lambda _cfg: None,
            maintenance_action=lambda _cfg, action: action(),
        )

    applied = CadenceRepairReport(
        dry_run=False,
        items=(_cadence_item("applied"),),
        changed_activities=1,
        changed_records=2,
    )
    backup = SimpleNamespace(manifest_path=tmp_path / "backups" / "manifest.json")
    calls: list[Path] = []
    monkeypatch.setattr(
        cadence_commands,
        "create_paired_backup",
        lambda _cfg, destination: calls.append(destination) or backup,
    )
    monkeypatch.setattr(cadence_commands, "apply_cadence_repair", lambda **_kwargs: applied)

    cadence_commands.repair_cadence(
        cfg,
        console,
        dry_run=False,
        apply=True,
        confirm=cadence_commands.CADENCE_REPAIR_CONFIRMATION,
        backup_dir=tmp_path / "backups",
        require_schema=lambda _cfg: None,
        maintenance_action=lambda _cfg, action: action(),
    )

    assert calls == [tmp_path / "backups"]
    output = console.export_text(clear=False)
    assert "safety backup" in output
    assert "changed 2 cadence rows" in output


def test_cadence_command_defaults_to_dry_run_and_rejects_conflicting_modes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = _config(tmp_path)
    console = _console()
    report = CadenceRepairReport(dry_run=True, items=())
    monkeypatch.setattr(cadence_commands, "plan_cadence_repair", lambda **_kwargs: report)

    cadence_commands.repair_cadence(
        cfg,
        console,
        dry_run=False,
        apply=False,
        confirm=None,
        backup_dir=None,
        require_schema=lambda _cfg: None,
        maintenance_action=lambda _cfg, action: action(),
    )
    assert "dry-run" in console.export_text(clear=False)

    with pytest.raises(typer.BadParameter, match="mutually exclusive"):
        cadence_commands.repair_cadence(
            cfg,
            console,
            dry_run=True,
            apply=True,
            confirm=None,
            backup_dir=None,
            require_schema=lambda _cfg: None,
            maintenance_action=lambda _cfg, action: action(),
        )


def test_archive_commands_report_apply_verify_seed_and_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from opentrainer.archive import reindex, replay, verify

    cfg = _config(tmp_path)
    console = _console()
    schema_calls: list[Config] = []
    reindex_report = SimpleNamespace(
        dry_run=False,
        items=(object(),),
        reused_count=1,
        hardlink_or_copy_count=0,
        warnings=("legacy provenance",),
        errors=(),
    )
    monkeypatch.setattr(reindex, "reindex_raw_files", lambda *_args, **_kwargs: reindex_report)
    archive_commands.archive_reindex(
        cfg,
        console,
        dry_run=False,
        apply=True,
        require_schema=schema_calls.append,
        maintenance_action=lambda _cfg, action, **_kwargs: action(),
    )
    assert schema_calls == [cfg]
    assert "legacy provenance" in console.export_text()

    issue = SimpleNamespace(
        severity="warning",
        domain="sleep",
        code="parse_failed",
        message="kept evidence",
    )
    verification = SimpleNamespace(
        valid=False,
        blob_count=1,
        capture_count=2,
        verified_bytes=12,
        coverage={"sleep": {"parsed": 1, "failed": 1}},
        issues=(issue,),
    )
    monkeypatch.setattr(verify, "verify_archive", lambda *_args, **_kwargs: verification)
    with pytest.raises(typer.Exit) as verify_exit:
        archive_commands.archive_verify(
            cfg,
            console,
            domain="sleep",
            require_schema=lambda _cfg: None,
        )
    assert verify_exit.value.exit_code == 1
    assert "kept evidence" in console.export_text()

    capture = SimpleNamespace(id=7, sha256="a" * 64)
    monkeypatch.setattr(replay, "capture_legacy_db_seed", lambda *_args: capture)
    archive_commands.archive_seed_legacy(
        cfg,
        console,
        apply=True,
        require_schema=lambda _cfg: None,
        maintenance_action=lambda _cfg, action, **_kwargs: action(),
    )
    assert "capture=7" in console.export_text()

    comparison = SimpleNamespace(
        table="activities",
        content_match=False,
        natural_keys_match=True,
    )
    aggregate = SimpleNamespace(name="weekly_load", matched=False)
    replay_report = SimpleNamespace(
        success=False,
        schema_version=24,
        captures_replayed=2,
        local_events_replayed=1,
        seed_capture_id=7,
        analysis_rebuilt=False,
        table_comparisons=(comparison,),
        aggregate_comparisons=(aggregate,),
        blocked_domains=("unsupported_domain",),
    )
    monkeypatch.setattr(replay, "replay_archive", lambda *_args, **_kwargs: replay_report)
    with pytest.raises(typer.Exit) as replay_exit:
        archive_commands.archive_replay(
            cfg,
            console,
            target_db=tmp_path / "replay.db",
            as_of="2026-07-25",
            require_schema=lambda _cfg: None,
            secure_sqlite_files=lambda _path: None,
        )
    assert replay_exit.value.exit_code == 1
    output = console.export_text()
    assert "activities" in output
    assert "weekly_load" in output
    assert "unsupported_domain" in output


def test_archive_commands_wrap_domain_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from opentrainer.archive import reindex, replay, verify

    cfg = _config(tmp_path)
    console = _console()
    monkeypatch.setattr(
        reindex,
        "reindex_raw_files",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("raw unreadable")),
    )
    with pytest.raises(typer.Exit):
        archive_commands.archive_reindex(
            cfg,
            console,
            dry_run=True,
            apply=False,
            require_schema=lambda _cfg: None,
            maintenance_action=lambda _cfg, action, **_kwargs: action(),
        )

    monkeypatch.setattr(
        verify,
        "verify_archive",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(ValueError("bad archive")),
    )
    with pytest.raises(typer.Exit):
        archive_commands.archive_verify(
            cfg,
            console,
            domain=None,
            require_schema=lambda _cfg: None,
        )

    monkeypatch.setattr(
        replay,
        "capture_legacy_db_seed",
        lambda *_args: (_ for _ in ()).throw(RuntimeError("seed failed")),
    )
    with pytest.raises(typer.Exit):
        archive_commands.archive_seed_legacy(
            cfg,
            console,
            apply=True,
            require_schema=lambda _cfg: None,
            maintenance_action=lambda _cfg, action, **_kwargs: action(),
        )


def test_auth_commands_surface_missing_and_unsafe_storage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import opentrainer.auth as auth_store

    cfg = _config(tmp_path)
    console = _console()
    status = SimpleNamespace(
        keyring_error=None,
        password_present=False,
        token_error=None,
        token_file_count=1,
        token_files_private=False,
        token_dir=tmp_path / "tokens",
    )
    monkeypatch.setattr(auth_store, "inspect_auth_storage", lambda *_args: status)

    with pytest.raises(typer.Exit) as exc:
        auth_commands.auth_status(cfg, console)

    assert exc.value.exit_code == 1
    output = console.export_text()
    assert "No Keychain password" in output
    assert "unsafe" in output


def test_auth_logout_reports_both_cleanup_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import opentrainer.auth as auth_store

    cfg = _config(tmp_path)
    console = _console()
    monkeypatch.setattr(
        auth_store,
        "delete_password",
        lambda *_args: (_ for _ in ()).throw(OSError("keychain denied")),
    )
    monkeypatch.setattr(
        auth_store,
        "clear_token_store",
        lambda *_args: (_ for _ in ()).throw(OSError("token denied")),
    )

    with pytest.raises(typer.Exit) as exc:
        auth_commands.auth_logout(cfg, console, yes=True)

    assert exc.value.exit_code == 1
    output = console.export_text()
    assert "keychain denied" in output
    assert "token denied" in output


def test_backup_commands_validate_dates_and_wrap_operational_failures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import opentrainer.db.restore as restore
    import opentrainer.db.upgrade as upgrade

    cfg = _config(tmp_path)
    console = _console()
    with pytest.raises(typer.BadParameter, match="ISO date"):
        backup_commands.db_upgrade(
            cfg,
            console,
            dry_run=True,
            rebuild=False,
            backup_dir=None,
            as_of="not-a-date",
        )

    monkeypatch.setattr(
        upgrade,
        "upgrade_database",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("migration failed")),
    )
    with pytest.raises(typer.Exit):
        backup_commands.db_upgrade(
            cfg,
            console,
            dry_run=True,
            rebuild=False,
            backup_dir=None,
            as_of="2026-07-25",
        )

    monkeypatch.setattr(
        restore,
        "restore_from_manifest",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(ValueError("unsafe manifest")),
    )
    with pytest.raises(typer.Exit):
        backup_commands.db_restore(
            cfg,
            console,
            manifest=tmp_path / "manifest.json",
            dry_run=True,
            apply=False,
            confirm=None,
            backup_dir=None,
        )
    assert "unsafe manifest" in console.export_text()


def test_durable_sync_commands_cover_terminal_and_error_states(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from opentrainer.api.services import sync as sync_service
    from opentrainer.sources import garmin_api

    cfg = _config(tmp_path)
    console = _console()
    notifications: list[tuple[str, str]] = []
    api = object()
    monkeypatch.setattr(garmin_api.GarminAPI, "login", lambda *_args, **_kwargs: api)
    monkeypatch.setattr(
        sync_service,
        "submit_durable_sync_job",
        lambda *_args, **_kwargs: {"id": 5},
    )
    monkeypatch.setattr(
        sync_service,
        "execute_durable_sync_job",
        lambda *_args, **_kwargs: {
            "status": "success",
            "items": [{"result": {"items": 3}}],
        },
    )

    sync_commands.run_durable_sync(
        cfg,
        console,
        "daily",
        require_schema=lambda _cfg: None,
        notifier=lambda title, body: notifications.append((title, body)),
        ensure_private_dir=lambda path: path.mkdir(parents=True, exist_ok=True),
        set_private_mode=lambda _path, _mode: None,
    )
    assert "3 item(s)" in console.export_text()

    monkeypatch.setattr(
        sync_service,
        "execute_durable_sync_job",
        lambda *_args, **_kwargs: {
            "status": "failed",
            "items": [{"error_message": "network unavailable"}],
        },
    )
    with pytest.raises(typer.Exit) as failed:
        sync_commands.run_durable_sync(
            cfg,
            console,
            "daily",
            require_schema=lambda _cfg: None,
            notifier=lambda title, body: notifications.append((title, body)),
            ensure_private_dir=lambda path: path.mkdir(parents=True, exist_ok=True),
            set_private_mode=lambda _path, _mode: None,
        )
    assert failed.value.exit_code == 1
    assert notifications[-1] == ("Garmin sync failed", "network unavailable")

    monkeypatch.setattr(
        sync_service,
        "execute_durable_sync_job",
        lambda *_args, **_kwargs: {
            "status": "success",
            "completed_items": 2,
            "failed_items": 0,
        },
    )
    with pytest.raises(typer.Exit) as submitted:
        sync_commands.run_submitted_job(
            cfg,
            console,
            job_id=5,
            require_schema=lambda _cfg: None,
        )
    assert submitted.value.exit_code == 0


def test_sync_commands_surface_login_submit_worker_and_fit_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from opentrainer.api.services import sync as sync_service
    from opentrainer.sources import fit_reader, garmin_api
    from opentrainer.sync import backfill_ftp

    cfg = _config(tmp_path)
    console = _console()
    notifications: list[tuple[str, str]] = []
    common = {
        "require_schema": lambda _cfg: None,
        "notifier": lambda title, body: notifications.append((title, body)),
        "ensure_private_dir": lambda path: path.mkdir(parents=True, exist_ok=True),
        "set_private_mode": lambda _path, _mode: None,
    }
    monkeypatch.setattr(
        garmin_api.GarminAPI,
        "login",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("login failed")),
    )
    with pytest.raises(typer.Exit):
        sync_commands.run_durable_sync(cfg, console, "daily", **common)
    assert notifications[-1] == ("Garmin sync failed", "login failed")

    monkeypatch.setattr(garmin_api.GarminAPI, "login", lambda *_args, **_kwargs: object())
    monkeypatch.setattr(
        sync_service,
        "submit_durable_sync_job",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("queue failed")),
    )
    with pytest.raises(typer.Exit):
        sync_commands.run_durable_sync(cfg, console, "daily", **common)

    monkeypatch.setattr(
        sync_service,
        "execute_durable_sync_job",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("worker failed")),
    )
    with pytest.raises(typer.Exit):
        sync_commands.run_submitted_job(
            cfg,
            console,
            job_id=7,
            require_schema=lambda _cfg: None,
        )

    monkeypatch.setattr(fit_reader, "find_mount", lambda _paths: None)
    with pytest.raises(typer.Exit):
        sync_commands.sync_fit(
            cfg,
            console,
            require_schema=lambda _cfg: None,
            maintenance_action=lambda _cfg, action: action(),
        )

    monkeypatch.setattr(backfill_ftp, "run_backfill", lambda **_kwargs: 2)
    sync_commands.sync_backfill_ftp(
        cfg,
        console,
        require_schema=lambda _cfg: None,
        maintenance_action=lambda _cfg, action: action(),
        notifier=lambda title, body: notifications.append((title, body)),
    )
    monkeypatch.setattr(
        backfill_ftp,
        "run_backfill",
        lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("FTP failed")),
    )
    with pytest.raises(typer.Exit):
        sync_commands.sync_backfill_ftp(
            cfg,
            console,
            require_schema=lambda _cfg: None,
            maintenance_action=lambda _cfg, action: action(),
            notifier=lambda title, body: notifications.append((title, body)),
        )
    assert notifications[-1] == ("Garmin FTP backfill failed", "FTP failed")


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="launchd_job_status cannot build a domain target without os.getuid()",
)
def test_launchd_status_handles_process_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("launchctl missing")),
    )
    assert doctor_commands.launchd_job_status("test") == (
        False,
        None,
        "launchctl missing",
    )

    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(
            returncode=3,
            stdout="",
            stderr="not loaded",
        ),
    )
    assert doctor_commands.launchd_job_status("test") == (
        False,
        None,
        "not loaded",
    )


def test_doctor_launchd_reports_each_service_and_freshness_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import opentrainer.auth as auth_store
    import opentrainer.build as build
    import opentrainer.doctor as doctor_service
    from opentrainer.sources import fit_reader

    cfg = _config(tmp_path)
    console = _console()
    monkeypatch.setattr(auth_store, "get_password", lambda _email: "secret")
    monkeypatch.setattr(fit_reader, "find_mount", lambda _paths: tmp_path / "watch")
    statuses = iter(
        [
            (False, None, "daily missing"),
            (True, None, "backup has no exit"),
            (True, 0, "state = stopped"),
        ]
    )
    monkeypatch.setattr(
        doctor_commands,
        "launchd_job_status",
        lambda _label: next(statuses),
    )
    monkeypatch.setattr(
        doctor_service,
        "daily_sync_freshness",
        lambda _cfg: {"fresh": False, "reason": "daily_success_missing"},
    )
    monkeypatch.setattr(
        doctor_service,
        "latest_backup_freshness",
        lambda _cfg: {"fresh": False, "reason": "backup_missing"},
    )
    monkeypatch.setattr(
        doctor_service,
        "probe_live_meta",
        lambda _build_id: {
            "matches_package": False,
            "state": "unreachable",
            "reason": "connection_refused",
        },
    )
    monkeypatch.setattr(
        build,
        "load_build_manifest",
        lambda: {"build_id": "0.2.0-test"},
    )

    with pytest.raises(typer.Exit) as exc:
        doctor_commands.doctor(cfg, console, launchd=True, json_output=False)

    assert exc.value.exit_code == 1
    output = console.export_text()
    assert "daily missing" in output
    assert "backup has no exit" not in output
    assert "state=stopped" in output
    assert "daily_success_missing" in output
    assert "connection_refused" in output
    assert "backup_missing" in output


def _backup_set(directory: Path, stamp: str, *, sidecars: bool = False) -> None:
    """Write one complete DB/raw/manifest set, optionally with WAL leftovers."""
    (directory / f"tracker-{stamp}.db").write_bytes(b"db")
    (directory / f"raw-{stamp}.tar.gz").write_bytes(b"raw")
    (directory / f"manifest-{stamp}.json").write_text(
        json.dumps(
            {
                "timestamp": stamp,
                "db": {"name": f"tracker-{stamp}.db", "sha256": "0" * 64},
                "raw": {"name": f"raw-{stamp}.tar.gz", "sha256": "0" * 64},
            }
        ),
        encoding="utf-8",
    )
    if sidecars:
        for suffix in ("-wal", "-shm"):
            (directory / f"tracker-{stamp}.db{suffix}").write_bytes(b"")


def test_rotation_keeps_the_newest_sets_and_leaves_no_orphaned_sidecars(
    tmp_path: Path,
) -> None:
    # Validating a backup opens it, which leaves empty -wal/-shm files that the
    # manifest never mentions. Rotation used to delete the three declared files
    # and walk past those two, so a weekly backup accreted orphans for ever.
    directory = tmp_path / "backups"
    directory.mkdir()
    for stamp in ("20260101-000000", "20260108-000000", "20260115-000000"):
        _backup_set(directory, stamp, sidecars=True)

    removed = backup_commands.rotate_backups(directory, keep=1)

    assert sorted(path.name for path in removed) == [
        "manifest-20260101-000000.json",
        "manifest-20260108-000000.json",
        "raw-20260101-000000.tar.gz",
        "raw-20260108-000000.tar.gz",
        "tracker-20260101-000000.db",
        "tracker-20260101-000000.db-shm",
        "tracker-20260101-000000.db-wal",
        "tracker-20260108-000000.db",
        "tracker-20260108-000000.db-shm",
        "tracker-20260108-000000.db-wal",
    ]
    assert sorted(path.name for path in directory.iterdir()) == [
        "manifest-20260115-000000.json",
        "raw-20260115-000000.tar.gz",
        "tracker-20260115-000000.db",
        "tracker-20260115-000000.db-shm",
        "tracker-20260115-000000.db-wal",
    ]


def test_rotation_never_deletes_an_incomplete_set(tmp_path: Path) -> None:
    # A half-written set is the one thing worth keeping when the newest backup
    # turns out to be broken, so it must not be counted or rotated away.
    directory = tmp_path / "backups"
    directory.mkdir()
    _backup_set(directory, "20260101-000000")
    (directory / "manifest-20260108-000000.json").write_text(
        json.dumps({"db": {"name": "tracker-20260108-000000.db"}}), encoding="utf-8"
    )

    removed = backup_commands.rotate_backups(directory, keep=1)

    assert removed == []
    assert (directory / "tracker-20260101-000000.db").is_file()
