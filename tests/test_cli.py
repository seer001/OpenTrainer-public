import json
import os
import stat
import sys
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

import opentrainer.cli as cli
from opentrainer.cli import _build_react_cmd, app
from opentrainer.db.migrate import required_schema_version
from tests.support import plain_output

runner = CliRunner()

def _unwrapped_path(output: str) -> str:
    """Console output with Rich's wrapping removed, for matching a file path.

    A path contains no spaces, so a wrap inside one must be joined with nothing.
    """
    return plain_output(output).replace("\n", "")


def _unwrapped_words(output: str) -> str:
    """Console output with Rich's wrapping collapsed to single spaces.

    A wrap can land on the space inside a command like `db upgrade --dry-run`.
    Stripping newlines outright would glue the words together, making the
    assertion sensitive to the length of unrelated strings such as the program
    name — which is exactly what a rename changes.
    """
    return " ".join(plain_output(output).split())




def _reset_state():
    cli._state["config"] = None
    cli._state["config_path"] = None


def _write_config(tmp_path: Path) -> Path:
    cfg = tmp_path / "config.toml"
    cfg.write_text(f"""
[paths]
data_dir = "{tmp_path.as_posix()}/data"
db_path = "{tmp_path.as_posix()}/data/tracker.db"
raw_dir = "{tmp_path.as_posix()}/data/raw"
log_dir = "{tmp_path.as_posix()}/data/logs"

[garmin]
email = "user@example.com"

[sync]
backfill_since = "2026-05-01"
daily_overlap_days = 1

[fit]
mount_candidates = ["/Volumes/GARMIN"]
""")
    return cfg


def test_cli_version_uses_installed_package_metadata() -> None:
    from opentrainer.build import load_build_manifest, package_version

    result = runner.invoke(app, ["--version"])

    assert result.exit_code == 0, result.output
    assert result.output.strip() == (
        f"opentrainer {package_version()} "
        f"build={load_build_manifest()['build_id']}"
    )


def test_knowledge_command_wrappers_delegate_all_arguments(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from opentrainer.commands import knowledge

    calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(
        knowledge,
        "search",
        lambda *args, **kwargs: calls.append(("search", *args, kwargs)),
    )
    monkeypatch.setattr(
        knowledge,
        "coverage",
        lambda *args: calls.append(("coverage", *args)),
    )
    monkeypatch.setattr(
        knowledge,
        "conflicts",
        lambda *args: calls.append(("conflicts", *args)),
    )
    monkeypatch.setattr(
        knowledge,
        "summary",
        lambda *args: calls.append(("summary", *args)),
    )
    monkeypatch.setattr(
        knowledge,
        "export",
        lambda *args, **kwargs: calls.append(("export", *args, kwargs)),
    )
    monkeypatch.setattr(
        knowledge,
        "why",
        lambda *args: calls.append(("why", *args)),
    )

    cli.knowledge_search(
        "threshold",
        topic="zones",
        sport="running",
        strength="strong",
        since=2020,
        full=True,
    )
    cli.knowledge_coverage()
    cli.knowledge_conflicts()
    cli.knowledge_summary()
    cli.knowledge_export(tmp_path / "vault", dry_run=True)
    cli.knowledge_why("TaperPolicy")

    assert [call[0] for call in calls] == [
        "search",
        "coverage",
        "conflicts",
        "summary",
        "export",
        "why",
    ]
    assert calls[0][-1] == {
        "topic": "zones",
        "sport": "running",
        "strength": "strong",
        "since": 2020,
        "full": True,
    }
    assert calls[4][-1] == {"dry_run": True}


def test_cadence_cli_wrapper_delegates_safety_controls(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from opentrainer.commands import cadence

    cfg = SimpleNamespace(name="config")
    calls: list[tuple[object, ...]] = []
    monkeypatch.setattr(cli, "_config", lambda: cfg)
    monkeypatch.setattr(
        cadence,
        "repair_cadence",
        lambda *args, **kwargs: calls.append((*args, kwargs)),
    )

    cli.db_repair_cadence(
        dry_run=False,
        apply=True,
        confirm=cadence.CADENCE_REPAIR_CONFIRMATION,
        backup_dir=tmp_path / "backups",
    )

    assert calls[0][0] is cfg
    assert calls[0][-1]["apply"] is True
    assert calls[0][-1]["confirm"] == cadence.CADENCE_REPAIR_CONFIRMATION
    assert calls[0][-1]["require_schema"] is cli._require_schema_or_exit
    assert calls[0][-1]["maintenance_action"] is cli._run_maintenance_action


def test_init_creates_db_and_applies_schema(tmp_path):
    cfg = _write_config(tmp_path)
    with (
        patch("opentrainer.cli.typer.prompt", return_value="pw"),
        patch("opentrainer.cli.set_password") as setpw,
    ):
        result = runner.invoke(app, ["--config", str(cfg), "init"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "data" / "tracker.db").exists()
    setpw.assert_called_once_with("user@example.com", "pw")


def test_init_requires_explicit_upgrade_for_an_existing_old_database(tmp_path):
    import sqlite3

    from opentrainer.db.migrate import apply_migrations, current_version

    _reset_state()
    cfg = _write_config(tmp_path)
    db = tmp_path / "data" / "tracker.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "DELETE FROM schema_version WHERE version = ?",
            (required_schema_version(),),
        )

    with (
        patch("opentrainer.cli.typer.prompt") as prompt,
        patch("opentrainer.cli.set_password") as set_password,
    ):
        result = runner.invoke(app, ["--config", str(cfg), "init"])

    assert result.exit_code == 1
    assert "requires explicit schema upgrade" in result.output
    assert current_version(db) == required_schema_version() - 1
    prompt.assert_not_called()
    set_password.assert_not_called()


@pytest.mark.skipif(os.name != "posix", reason="POSIX mode semantics")
def test_init_repairs_configured_directory_and_db_permissions(tmp_path):
    _reset_state()
    cfg = _write_config(tmp_path)
    data = tmp_path / "data"
    raw = data / "raw"
    logs = data / "logs"
    for directory in (data, raw, logs):
        directory.mkdir(parents=True, exist_ok=True)
        directory.chmod(0o755)
    db = data / "tracker.db"
    db.touch()
    db.chmod(0o644)
    unrelated = data / "keep-user-mode.txt"
    unrelated.touch()
    unrelated.chmod(0o644)

    with (
        patch("opentrainer.cli.typer.prompt", return_value="pw"),
        patch("opentrainer.cli.set_password"),
    ):
        result = runner.invoke(app, ["--config", str(cfg), "init"])

    assert result.exit_code == 0, result.output
    assert all(stat.S_IMODE(path.stat().st_mode) == 0o700 for path in (data, raw, logs))
    assert stat.S_IMODE(db.stat().st_mode) == 0o600
    assert stat.S_IMODE(unrelated.stat().st_mode) == 0o644


def test_auth_status_reports_non_secret_storage_state(tmp_path):
    from opentrainer.auth import AuthStorageStatus

    _reset_state()
    cfg = _write_config(tmp_path)
    status = AuthStorageStatus(
        password_present=True,
        keyring_error=None,
        token_dir=tmp_path / "tokens",
        token_file_count=2,
        token_dir_mode=0o700,
        token_files_private=True,
        token_error=None,
    )
    with patch("opentrainer.auth.inspect_auth_storage", return_value=status):
        result = runner.invoke(app, ["--config", str(cfg), "auth", "status"])

    assert result.exit_code == 0, result.output
    assert "Keychain password present" in result.output
    assert "2 cached token file" in result.output


def test_auth_status_fails_cleanly_when_keychain_is_unavailable(tmp_path):
    from opentrainer.auth import AuthStorageStatus

    _reset_state()
    cfg = _write_config(tmp_path)
    status = AuthStorageStatus(
        password_present=False,
        keyring_error="NoKeyringError: unavailable",
        token_dir=tmp_path / "tokens",
        token_file_count=0,
        token_dir_mode=None,
        token_files_private=True,
        token_error=None,
    )
    with patch("opentrainer.auth.inspect_auth_storage", return_value=status):
        result = runner.invoke(app, ["--config", str(cfg), "auth", "status"])

    assert result.exit_code == 1
    assert "Keychain unavailable" in result.output


def test_auth_logout_requires_explicit_yes(tmp_path):
    _reset_state()
    cfg = _write_config(tmp_path)
    with (
        patch("opentrainer.auth.delete_password") as delete,
        patch("opentrainer.auth.clear_token_store") as clear,
    ):
        result = runner.invoke(app, ["--config", str(cfg), "auth", "logout"])

    assert result.exit_code == 2
    assert "without explicit `--yes`" in result.output
    delete.assert_not_called()
    clear.assert_not_called()


def test_auth_logout_clears_keychain_and_token_store(tmp_path):
    _reset_state()
    cfg = _write_config(tmp_path)
    with (
        patch("opentrainer.auth.delete_password") as delete,
        patch("opentrainer.auth.clear_token_store", return_value=2) as clear,
    ):
        result = runner.invoke(
            app, ["--config", str(cfg), "auth", "logout", "--yes"]
        )

    assert result.exit_code == 0, result.output
    delete.assert_called_once_with("user@example.com")
    clear.assert_called_once()
    assert "Removed 2 cached Garmin token file" in result.output


def test_status_reports_db_info(tmp_path):
    cfg = _write_config(tmp_path)
    with (
        patch("opentrainer.cli.typer.prompt", return_value="pw"),
        patch("opentrainer.cli.set_password"),
    ):
        runner.invoke(app, ["--config", str(cfg), "init"])
    result = runner.invoke(app, ["--config", str(cfg), "status"])
    assert result.exit_code == 0
    # Assert on width-independent content (the DB path in the title can be
    # line-wrapped by Rich depending on the terminal width / tmp-path length).
    assert "Status" in result.output
    assert "Schema version" in result.output
    assert "Activities" in result.output


def _init_db(cfg: Path):
    with (
        patch("opentrainer.cli.typer.prompt", return_value="pw"),
        patch("opentrainer.cli.set_password"),
    ):
        runner.invoke(app, ["--config", str(cfg), "init"])


def test_backup_includes_uncheckpointed_wal_pages(tmp_path):
    import sqlite3

    _reset_state()
    cfg = _write_config(tmp_path)
    _init_db(cfg)
    db = tmp_path / "data" / "tracker.db"

    conn = sqlite3.connect(db)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA wal_autocheckpoint=0")
        conn.execute("INSERT INTO daily_wellness (date, resting_hr) VALUES ('2026-06-01', 45)")
        conn.commit()  # lands in -wal; held connection prevents checkpoint-on-close
        out = tmp_path / "bk"
        result = runner.invoke(app, ["--config", str(cfg), "backup", "--out", str(out)])
    finally:
        conn.close()

    assert result.exit_code == 0, result.output
    [snapshot] = list(out.glob("tracker-*.db"))
    with sqlite3.connect(snapshot) as check:
        n = check.execute("SELECT COUNT(*) FROM daily_wellness").fetchone()[0]
    assert n == 1, "backup must include rows still in the WAL sidecar"


def test_backup_rotation_keeps_newest_n_and_ignores_other_files(tmp_path):
    _reset_state()
    cfg = _write_config(tmp_path)
    _init_db(cfg)
    out = tmp_path / "bk"
    out.mkdir()
    for stamp in ("20260101-000000", "20260102-000000", "20260103-000000"):
        (out / f"tracker-{stamp}.db").touch()
        (out / f"raw-{stamp}.tar.gz").touch()
        (out / f"manifest-{stamp}.json").write_text(
            json.dumps(
                {
                    "db": {"name": f"tracker-{stamp}.db"},
                    "raw": {"name": f"raw-{stamp}.tar.gz"},
                }
            ),
            encoding="utf-8",
        )
    (out / "tracker-20251231-000000.db").touch()
    (out / "unrelated.txt").touch()

    result = runner.invoke(app, ["--config", str(cfg), "backup", "--out", str(out), "--keep", "2"])

    assert result.exit_code == 0, result.output
    dbs = sorted(p.name for p in out.glob("tracker-*.db"))
    raws = sorted(p.name for p in out.glob("raw-*.tar.gz"))
    manifests = sorted(p.name for p in out.glob("manifest-*.json"))
    assert len(dbs) == 3 and len(raws) == 2 and len(manifests) == 2
    # newest pre-seeded file plus the snapshot just taken survive
    assert "tracker-20260103-000000.db" in dbs
    assert (out / "tracker-20251231-000000.db").exists()
    assert (out / "unrelated.txt").exists()


def test_backup_default_keeps_eight_complete_sets(tmp_path):
    _reset_state()
    cfg = _write_config(tmp_path)
    _init_db(cfg)
    out = tmp_path / "bk"
    out.mkdir()
    stamps = [f"202601{day:02d}-000000" for day in range(1, 10)]
    for stamp in stamps:
        (out / f"tracker-{stamp}.db").touch()
        (out / f"raw-{stamp}.tar.gz").touch()
        (out / f"manifest-{stamp}.json").write_text(
            json.dumps(
                {
                    "db": {"name": f"tracker-{stamp}.db"},
                    "raw": {"name": f"raw-{stamp}.tar.gz"},
                }
            ),
            encoding="utf-8",
        )

    result = runner.invoke(app, ["--config", str(cfg), "backup", "--out", str(out)])

    assert result.exit_code == 0, result.output
    assert len(list(out.glob("tracker-*.db"))) == 8
    assert len(list(out.glob("raw-*.tar.gz"))) == 8
    assert len(list(out.glob("manifest-*.json"))) == 8
    assert not (out / "tracker-20260101-000000.db").exists()
    assert not (out / "raw-20260101-000000.tar.gz").exists()
    assert not (out / "manifest-20260101-000000.json").exists()


def test_backup_verify_latest_with_restore_smoke(tmp_path):
    _reset_state()
    cfg = _write_config(tmp_path)
    _init_db(cfg)
    out = tmp_path / "bk"
    assert runner.invoke(
        app, ["--config", str(cfg), "backup", "--out", str(out)]
    ).exit_code == 0

    result = runner.invoke(
        app,
        [
            "--config",
            str(cfg),
            "backup-verify",
            "--out",
            str(out),
            "--latest",
            "--restore-smoke",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "verified 1 complete backup pair" in result.output


def test_db_restore_dry_run_verifies_pair_without_mutation(tmp_path):
    _reset_state()
    cfg = _write_config(tmp_path)
    _init_db(cfg)
    out = tmp_path / "bk"
    assert runner.invoke(
        app, ["--config", str(cfg), "backup", "--out", str(out)]
    ).exit_code == 0
    [manifest] = list(out.glob("manifest-*.json"))

    result = runner.invoke(
        app,
        [
            "--config",
            str(cfg),
            "db",
            "restore",
            "--manifest",
            str(manifest),
            "--dry-run",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "dry-run complete" in result.output


def test_db_restore_requires_explicit_mode(tmp_path):
    _reset_state()
    cfg = _write_config(tmp_path)
    manifest = tmp_path / "manifest.json"
    manifest.write_text("{}")

    result = runner.invoke(
        app,
        ["--config", str(cfg), "db", "restore", "--manifest", str(manifest)],
    )

    assert result.exit_code == 2
    assert "Choose exactly one" in result.output


def test_archive_reindex_requires_explicit_mode(tmp_path):
    _reset_state()
    cfg = _write_config(tmp_path)

    result = runner.invoke(
        app,
        ["--config", str(cfg), "archive", "reindex"],
    )

    assert result.exit_code == 2
    assert "Choose exactly one" in result.output


def test_archive_reindex_and_verify_empty_archive(tmp_path):
    _reset_state()
    cfg = _write_config(tmp_path)
    _init_db(cfg)

    reindex = runner.invoke(
        app,
        ["--config", str(cfg), "archive", "reindex", "--dry-run"],
    )
    verify = runner.invoke(
        app,
        ["--config", str(cfg), "archive", "verify"],
    )

    assert reindex.exit_code == 0, reindex.output
    assert "0 item(s)" in reindex.output
    assert verify.exit_code == 0, verify.output
    assert "0 blob(s), 0 capture(s)" in verify.output


def test_archive_reindex_forwards_repeated_trusted_legacy_roots(tmp_path):
    _reset_state()
    cfg = _write_config(tmp_path)
    first = tmp_path / "legacy-one"
    second = tmp_path / "legacy-two"

    with patch("opentrainer.commands.archive.archive_reindex") as run:
        result = runner.invoke(
            app,
            [
                "--config",
                str(cfg),
                "archive",
                "reindex",
                "--dry-run",
                "--legacy-root",
                str(first),
                "--legacy-root",
                str(second),
            ],
        )

    assert result.exit_code == 0, result.output
    run.assert_called_once()
    assert run.call_args.kwargs["legacy_roots"] == (first, second)


def test_archive_seed_legacy_requires_apply(tmp_path):
    _reset_state()
    cfg = _write_config(tmp_path)

    result = runner.invoke(
        app,
        ["--config", str(cfg), "archive", "seed-legacy"],
    )

    assert result.exit_code == 2
    assert "without explicit `--apply`" in result.output


def test_archive_replay_rejects_configured_database_as_target(tmp_path):
    _reset_state()
    cfg = _write_config(tmp_path)
    _init_db(cfg)
    target = tmp_path / "data" / "tracker.db"

    result = runner.invoke(
        app,
        [
            "--config",
            str(cfg),
            "archive",
            "replay",
            "--target-db",
            str(target),
        ],
    )

    assert result.exit_code == 2
    assert "must not be the configured database" in result.output


def _upgrade_report(tmp_path: Path, *, dry_run: bool) -> SimpleNamespace:
    backup_dir = tmp_path / "upgrade-backups"
    schema_head = required_schema_version()
    return SimpleNamespace(
        dry_run=dry_run,
        target_changed=not dry_run,
        schema_before=15,
        schema_after=15 if dry_run else schema_head,
        backup=SimpleNamespace(
            db_path=backup_dir / "tracker-20260713-120000.db",
            raw_path=backup_dir / "raw-20260713-120000.tar.gz",
            manifest_path=backup_dir / "manifest-20260713-120000.json",
        ),
        rehearsal=SimpleNamespace(
            schema_before=15,
            schema_after=schema_head,
            integrity_check="ok",
            foreign_key_violations=[],
            source_counts={"activities": 808, "daily_wellness": 1092},
            candidate_counts={
                "activities": 808,
                "daily_wellness": 1092,
                "activity_analysis": 807,
                "daily_analysis": 1139,
            },
            rebuild=SimpleNamespace(
                activity_count=807,
                daily_count=1139,
                changed_activity_count=807,
                new_activity_count=807,
                removed_activity_count=0,
                changed_daily_count=1139,
                new_daily_count=1139,
                removed_daily_count=0,
            ),
            freshness={"status": "current", "latest_snapshot_date": "2026-07-13"},
            rollback_smoke=True,
            api_smoke={"health": "ok", "dashboard": "ok"},
        ),
    )


def test_db_upgrade_dry_run_prints_rehearsal_and_never_requests_cutover(tmp_path):
    _reset_state()
    cfg = _write_config(tmp_path)
    backup_dir = tmp_path / "upgrade-backups"
    report = _upgrade_report(tmp_path, dry_run=True)

    with patch("opentrainer.db.upgrade.upgrade_database", return_value=report) as upgrade:
        result = runner.invoke(
            app,
            [
                "--config",
                str(cfg),
                "db",
                "upgrade",
                "--dry-run",
                "--backup-dir",
                str(backup_dir),
                "--as-of",
                "2026-07-13",
            ],
        )

    assert result.exit_code == 0, result.output
    assert "target unchanged" in result.output.lower()
    assert f"schema rehearsal: v15 -> v{required_schema_version()}" in result.output
    assert "activities: 808 -> 808" in result.output
    assert "latest snapshot: 2026-07-13" in result.output
    assert "rollback smoke: ok" in result.output.lower()
    assert "api smoke: health=ok, dashboard=ok" in result.output.lower()
    assert "manifest-20260713-120000.json" in _unwrapped_path(result.output)
    called = upgrade.call_args
    assert called.kwargs == {
        "backup_dir": backup_dir,
        "dry_run": True,
        "rebuild": False,
        "as_of": date(2026, 7, 13),
    }


def test_db_upgrade_requires_explicit_dry_run_or_rebuild(tmp_path):
    _reset_state()
    cfg = _write_config(tmp_path)

    result = runner.invoke(app, ["--config", str(cfg), "db", "upgrade"])

    assert result.exit_code == 2
    assert "choose exactly one of --dry-run or --rebuild" in plain_output(result.output).lower()


def test_build_react_cmd():
    cmd = _build_react_cmd(8600)
    assert cmd[-4:] == ["--host", "127.0.0.1", "--port", "8600"]
    assert "uvicorn" in cmd and "--factory" in cmd


def _packaged_spa(tmp_path: Path):
    """Patch the SPA seam so the test does not depend on a real Vite build."""
    index = tmp_path / "web_dist" / "index.html"
    index.parent.mkdir(parents=True, exist_ok=True)
    index.write_text("<!doctype html>")
    return patch("opentrainer.cli._react_index_path", return_value=index)


def test_dashboard_errors_without_a_built_web_interface(tmp_path):
    """A source checkout is told to build it; an installation is told it is broken.

    The two situations have different fixes, and pointing a developer at the
    release builder — or a user at an npm command they have no tree for — sends
    them somewhere they cannot act.
    """
    _reset_state()
    cfg = _write_config(tmp_path)
    missing = tmp_path / "absent" / "index.html"
    with patch("opentrainer.cli._react_index_path", return_value=missing):
        result = runner.invoke(app, ["--config", str(cfg), "dashboard"])
    assert result.exit_code == 1
    output = _unwrapped_words(result.output)
    assert "The web interface has not been built" in output
    # This test runs from the source tree, so it must get the buildable path.
    assert "npm run build:local --prefix web" in output


def test_dashboard_errors_without_db(tmp_path):
    _reset_state()
    cfg = _write_config(tmp_path)  # db not created
    with _packaged_spa(tmp_path):
        result = runner.invoke(app, ["--config", str(cfg), "dashboard"])
    assert result.exit_code == 1
    assert "No DB" in result.output


def test_dashboard_launches_react(tmp_path):
    _reset_state()
    cfg = _write_config(tmp_path)
    db = tmp_path / "data" / "tracker.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    db.touch()
    with (
        _packaged_spa(tmp_path),
        patch("subprocess.call", return_value=0) as call,
    ):
        result = runner.invoke(app, ["--config", str(cfg), "dashboard", "--port", "8777"])
    assert result.exit_code == 0
    call.assert_called_once()
    sent_cmd = call.call_args.args[0]
    assert "uvicorn" in sent_cmd and "--factory" in sent_cmd
    assert sent_cmd[sent_cmd.index("--port") + 1] == "8777"
    assert sent_cmd[sent_cmd.index("--host") + 1] == "127.0.0.1"
    env = call.call_args.kwargs["env"]
    assert env["OPENTRAINER_CONFIG"] == str(cfg)


@pytest.mark.parametrize("address", ["0.0.0.0", "192.168.1.10", "example.test"])
def test_dashboard_rejects_non_loopback_bind_address(tmp_path, address):
    _reset_state()
    cfg = _write_config(tmp_path)
    db = tmp_path / "data" / "tracker.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    db.touch()
    with (
        _packaged_spa(tmp_path),
        patch(
            "subprocess.call",
            return_value=0,
        ) as call,
    ):
        result = runner.invoke(
            app,
            ["--config", str(cfg), "dashboard", "--address", address],
        )

    assert result.exit_code == 2
    assert "must be one of 127.0.0.1, localhost, or ::1" in result.output
    call.assert_not_called()


def test_dashboard_allows_ipv6_loopback_bind_address(tmp_path):
    _reset_state()
    cfg = _write_config(tmp_path)
    db = tmp_path / "data" / "tracker.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    db.touch()
    with (
        _packaged_spa(tmp_path),
        patch("subprocess.call", return_value=0) as call,
    ):
        result = runner.invoke(
            app,
            ["--config", str(cfg), "dashboard", "--address", "::1"],
        )

    assert result.exit_code == 0
    sent_cmd = call.call_args.args[0]
    assert sent_cmd[sent_cmd.index("--host") + 1] == "::1"


def test_sync_daily_uses_resume_date_when_since_is_omitted(tmp_path):
    _reset_state()
    cfg = _write_config(tmp_path)
    _init_db(cfg)
    expected_since = date(2026, 6, 7)
    with (
        patch(
            "opentrainer.sources.garmin_api.GarminAPI.login",
            return_value=object(),
        ),
        patch(
            "opentrainer.sync.daily.default_daily_sync_since",
            return_value=expected_since,
        ) as choose_since,
        patch(
            "opentrainer.sync.daily.run_daily_sync",
            return_value=0,
        ) as run,
        patch("opentrainer.analysis.sync_adapter.ensure_analysis_current"),
    ):
        result = runner.invoke(app, ["--config", str(cfg), "sync", "daily"])

    assert result.exit_code == 0, result.output
    assert choose_since.call_count == 1
    assert choose_since.call_args.kwargs["backfill_since"] == date(2026, 5, 1)
    assert choose_since.call_args.kwargs["overlap_days"] == 1
    assert run.call_args.kwargs["since"] == expected_since


def test_sync_daily_detach_spawns_worker_after_persisting_job(tmp_path):
    import sqlite3

    _reset_state()
    cfg = _write_config(tmp_path)
    _init_db(cfg)
    worker = SimpleNamespace(pid=4321)
    with (
        patch("opentrainer.sources.garmin_api.GarminAPI.login") as login,
        patch("subprocess.Popen", return_value=worker) as popen,
    ):
        result = runner.invoke(
            app,
            ["--config", str(cfg), "sync", "daily", "--detach"],
        )

    assert result.exit_code == 0, result.output
    assert "queued sync job 1" in result.output
    assert "worker pid=4321" in result.output
    login.assert_not_called()
    popen.assert_called_once()
    command = popen.call_args.args[0]
    assert command[-3:] == ["sync", "run-job", "1"]
    with sqlite3.connect(tmp_path / "data" / "tracker.db") as conn:
        assert conn.execute(
            "SELECT submitted_by, status FROM sync_jobs WHERE id = 1"
        ).fetchone() == ("cli", "queued")


def test_sync_worker_and_fit_commands_delegate_to_shared_orchestrator(tmp_path):
    _reset_state()
    cfg = _write_config(tmp_path)
    with (
        patch("opentrainer.commands.sync.run_submitted_job") as run_job,
        patch("opentrainer.commands.sync.sync_fit") as run_fit,
    ):
        worker = runner.invoke(
            app,
            ["--config", str(cfg), "sync", "run-job", "7"],
        )
        fit = runner.invoke(app, ["--config", str(cfg), "sync", "fit"])

    assert worker.exit_code == 0, worker.output
    assert fit.exit_code == 0, fit.output
    assert run_job.call_args.kwargs["job_id"] == 7
    assert run_job.call_args.kwargs["require_schema"] is cli._require_schema_or_exit
    assert run_fit.call_args.kwargs["require_schema"] is cli._require_schema_or_exit
    assert run_fit.call_args.kwargs["maintenance_action"] is cli._run_maintenance_action


def test_sync_daily_holds_cross_process_maintenance_lock_through_publish(tmp_path):
    _reset_state()
    cfg = _write_config(tmp_path)
    _init_db(cfg)
    held = False

    @contextmanager
    def fake_lock(_db_path):
        nonlocal held
        held = True
        try:
            yield
        finally:
            held = False

    def run_while_locked(**_kwargs):
        assert held is True
        return 0

    def ensure_while_locked(_cfg, **_kwargs):
        assert held is True

    with (
        patch("opentrainer.api.services.sync.maintenance_lock", side_effect=fake_lock),
        patch("opentrainer.sources.garmin_api.GarminAPI.login", return_value=object()),
        patch("opentrainer.sync.daily.run_daily_sync", side_effect=run_while_locked),
        patch(
            "opentrainer.sync.daily.get_latest_api_sync_run",
            return_value={"status": "success", "error": None, "notes": []},
        ),
        patch(
            "opentrainer.analysis.sync_adapter.ensure_analysis_current",
            side_effect=ensure_while_locked,
        ),
    ):
        result = runner.invoke(app, ["--config", str(cfg), "sync", "daily"])

    assert result.exit_code == 0, result.output
    assert held is False


def test_sync_daily_rebuild_failure_notifies_once(monkeypatch, tmp_path):
    """A rebuild failure must not also emit a generic sync-failure notification."""
    _reset_state()
    cfg = _write_config(tmp_path)
    _init_db(cfg)
    calls: list[tuple[str, str]] = []

    monkeypatch.setattr(
        "opentrainer.cli.notify",
        lambda title, message="": calls.append((title, message)),
    )
    monkeypatch.setattr(
        "opentrainer.analysis.sync_adapter.ensure_analysis_current",
        lambda _cfg, as_of=None: (_ for _ in ()).throw(RuntimeError("boom")),
    )
    monkeypatch.setattr(
        "opentrainer.sources.garmin_api.GarminAPI.login",
        lambda *_args, **_kwargs: object(),
    )
    monkeypatch.setattr(
        "opentrainer.sync.daily.run_daily_sync",
        lambda **_kwargs: 0,
    )
    monkeypatch.setattr(
        "opentrainer.sync.daily.get_latest_api_sync_run",
        lambda _db_path: {
            "status": "success",
            "error": None,
            "notes": [],
        },
    )

    result = runner.invoke(
        app,
        ["--config", str(cfg), "sync", "daily", "--since", "2026-07-14"],
    )

    assert result.exit_code == 1
    titles = [title for title, _ in calls]
    assert "Analysis rebuild failed after Garmin sync" in titles, (
        titles,
        calls,
        result.output,
    )
    assert "Garmin sync failed" not in titles


def test_sync_daily_old_schema_fails_without_login_or_implicit_migration(tmp_path):
    import sqlite3

    from opentrainer.db.migrate import current_version

    _reset_state()
    cfg = _write_config(tmp_path)
    _init_db(cfg)
    db = tmp_path / "data" / "tracker.db"
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.execute("PRAGMA journal_mode = DELETE")
        conn.execute(
            "DELETE FROM schema_version WHERE version = ?",
            (required_schema_version(),),
        )

    with patch("opentrainer.sources.garmin_api.GarminAPI.login") as login:
        result = runner.invoke(app, ["--config", str(cfg), "sync", "daily"])

    assert result.exit_code == 1
    assert "schema upgrade required" in result.output.lower()
    assert f"current={required_schema_version() - 1}" in result.output
    assert f"required={required_schema_version()}" in result.output
    assert current_version(db) == required_schema_version() - 1
    login.assert_not_called()


def test_analysis_rebuild_old_schema_fails_with_operator_upgrade_message(tmp_path):
    import sqlite3

    from opentrainer.db.migrate import current_version

    _reset_state()
    cfg = _write_config(tmp_path)
    _init_db(cfg)
    db = tmp_path / "data" / "tracker.db"
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.execute("PRAGMA journal_mode = DELETE")
        conn.execute(
            "DELETE FROM schema_version WHERE version = ?",
            (required_schema_version(),),
        )

    result = runner.invoke(
        app,
        ["--config", str(cfg), "analysis", "rebuild", "--dry-run"],
    )

    assert result.exit_code == 1
    assert "schema upgrade required" in result.output.lower()
    assert f"current={required_schema_version() - 1}" in result.output
    assert f"required={required_schema_version()}" in result.output
    assert current_version(db) == required_schema_version() - 1


def test_historical_sync_through_never_rewinds_analysis_horizon(tmp_path):
    _reset_state()
    cfg = _write_config(tmp_path)
    _init_db(cfg)
    ensured: list[date] = []

    with (
        patch("opentrainer.sources.garmin_api.GarminAPI.login", return_value=object()),
        patch("opentrainer.sync.daily.run_daily_sync", return_value=0),
        patch(
            "opentrainer.sync.daily.get_latest_api_sync_run",
            return_value={
                "status": "success",
                "error": None,
                "notes": [],
                "data_changed": False,
            },
        ),
        patch(
            "opentrainer.analysis.sync_adapter.ensure_analysis_current",
            side_effect=lambda _cfg, **kwargs: ensured.append(kwargs["as_of"]),
        ),
    ):
        result = runner.invoke(
            app,
            [
                "--config",
                str(cfg),
                "sync",
                "daily",
                "--since",
                "2026-01-01",
                "--through",
                "2026-01-31",
            ],
        )

    assert result.exit_code == 0, result.output
    assert ensured == [date.today()]


def test_sync_daily_prints_partial_warning(tmp_path):
    import json
    import sqlite3

    _reset_state()
    cfg = _write_config(tmp_path)
    _init_db(cfg)

    def _partial_sync(**kwargs):
        with sqlite3.connect(kwargs["db_path"]) as conn:
            conn.execute(
                "INSERT INTO sync_runs "
                "(started_at, ended_at, mode, status, items_synced, error, notes) "
                "VALUES (?, ?, 'api', 'partial', 4, ?, ?)",
                (
                    "2026-06-10T01:00:00",
                    "2026-06-10T01:05:00",
                    "HRV endpoint unavailable",
                    json.dumps([]),
                ),
            )
        return 4

    with (
        patch(
            "opentrainer.sources.garmin_api.GarminAPI.login",
            return_value=object(),
        ),
        patch(
            "opentrainer.sync.daily.default_daily_sync_since",
            return_value=date(2026, 6, 7),
        ),
        patch(
            "opentrainer.sync.daily.run_daily_sync",
            side_effect=_partial_sync,
        ),
        patch("opentrainer.analysis.sync_adapter.ensure_analysis_current"),
    ):
        result = runner.invoke(app, ["--config", str(cfg), "sync", "daily"])

    assert result.exit_code == 1, result.output
    assert "partial" in result.output
    assert "HRV endpoint unavailable" in result.output


def test_exclude_and_undo_round_trip(tmp_path):
    import sqlite3

    from opentrainer.db.migrate import apply_migrations

    cfg = _write_config(tmp_path)
    _reset_state()
    db = tmp_path / "data" / "tracker.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        activity_id = conn.execute(
            "INSERT INTO activities (source, source_activity_id, start_time, sport,"
            "duration_s, distance_m) "
            "VALUES ('garmin', '42', '2026-06-01T06:00:00Z', 'other', 15546, 3478300)"
        ).lastrowid

    # exclude takes the internal activity id, the one identifier every source shares.
    result = runner.invoke(app, ["--config", str(cfg), "exclude", str(activity_id)])
    assert result.exit_code == 0, result.output
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT excluded FROM activities").fetchone()[0] == 1

    _reset_state()
    result = runner.invoke(app, ["--config", str(cfg), "exclude", str(activity_id), "--undo"])
    assert result.exit_code == 0, result.output
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT excluded FROM activities").fetchone()[0] == 0

    _reset_state()
    result = runner.invoke(app, ["--config", str(cfg), "exclude", "999"])
    assert result.exit_code == 1


def test_exclude_and_undo_invalidate_analysis_until_rebuild(tmp_path):
    import sqlite3

    from opentrainer.analysis.constants import CURRENT_ALGORITHM_VERSION
    from opentrainer.analysis.rebuild import run_rebuild
    from opentrainer.config import load_config
    from opentrainer.db.analysis_snapshots import snapshot_freshness
    from opentrainer.db.migrate import apply_migrations

    _reset_state()
    cfg = _write_config(tmp_path)
    db = tmp_path / "data" / "tracker.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO activities (source, source_activity_id, start_time, sport, duration_s, "
            "distance_m, avg_hr, max_hr) VALUES "
            "('garmin', '42', '2026-06-01T06:00:00Z', 'running', 1800, 5000, 150, 180)"
        )
        activity_id = conn.execute("SELECT id FROM activities").fetchone()[0]
    run_rebuild(load_config(cfg), as_of=date(2026, 6, 1))

    def freshness() -> dict:
        with sqlite3.connect(db) as conn:
            return snapshot_freshness(
                conn,
                algorithm_version=CURRENT_ALGORITHM_VERSION,
                to_date=date(2026, 6, 1),
                include_daily=True,
            )

    assert freshness()["status"] == "current"
    assert runner.invoke(app, ["--config", str(cfg), "exclude", str(activity_id)]).exit_code == 0
    assert freshness()["status"] == "stale"
    assert (
        runner.invoke(app, ["--config", str(cfg), "exclude", str(activity_id), "--undo"]).exit_code
        == 0
    )
    assert freshness()["status"] == "stale"

    run_rebuild(load_config(cfg), as_of=date(2026, 6, 1))
    assert freshness()["status"] == "current"


def test_doctor_fails_closed_on_old_schema_without_migrating(tmp_path):
    import sqlite3

    from opentrainer.db.migrate import current_version

    _reset_state()
    cfg = _write_config(tmp_path)
    _init_db(cfg)
    db = tmp_path / "data" / "tracker.db"
    with sqlite3.connect(db) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.execute("PRAGMA journal_mode = DELETE")
        conn.execute(
            "DELETE FROM schema_version WHERE version = ?",
            (required_schema_version(),),
        )

    with patch("opentrainer.auth.get_password", return_value="present"):
        result = runner.invoke(app, ["--config", str(cfg), "doctor"])

    assert result.exit_code == 1
    assert "schema upgrade required" in result.output.lower()
    assert f"current={required_schema_version() - 1}" in result.output
    assert f"required={required_schema_version()}" in result.output
    assert "db upgrade --dry-run" in _unwrapped_words(result.output)
    assert current_version(db) == required_schema_version() - 1


def test_doctor_reports_keyring_error_and_continues_checks(tmp_path):
    import keyring.errors

    _reset_state()
    cfg = _write_config(tmp_path)
    _init_db(cfg)
    with patch(
        "opentrainer.auth.get_password",
        side_effect=keyring.errors.NoKeyringError("unavailable"),
    ):
        result = runner.invoke(app, ["--config", str(cfg), "doctor"])

    assert result.exit_code == 1
    assert "Keychain check failed: NoKeyringError" in result.output
    assert "Schema current" in result.output


def test_doctor_json_emits_machine_readable_report(tmp_path):
    import json

    _reset_state()
    cfg = _write_config(tmp_path)
    report = {
        "status": "degraded",
        "checked_at": "2026-07-25T00:00:00+00:00",
        "process_executable": "/runtime/python",
        "checks": {"database": {"readable": False}},
    }
    with patch("opentrainer.doctor.collect_doctor_report", return_value=report):
        result = runner.invoke(
            app, ["--config", str(cfg), "doctor", "--launchd", "--json"]
        )

    assert result.exit_code == 1
    assert json.loads(result.output) == report


def test_doctor_launchd_mode_rejects_protected_runtime_path(tmp_path):
    _reset_state()
    cfg = _write_config(tmp_path)
    _init_db(cfg)

    with (
        patch("opentrainer.auth.get_password", return_value="present"),
        patch("sys.executable", str(Path.home() / "Documents" / "runtime" / "python")),
        patch("subprocess.run") as launchctl,
    ):
        result = runner.invoke(app, ["--config", str(cfg), "doctor", "--launchd"])

    assert result.exit_code == 1
    assert "protected user folder" in result.output.lower()
    launchctl.assert_not_called()


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="the launchctl domain target needs os.getuid(), which Windows lacks",
)
def test_doctor_launchd_checks_loaded_jobs_and_last_exit_status(tmp_path):
    _reset_state()
    cfg = _write_config(tmp_path)
    _init_db(cfg)
    runtime = tmp_path / "runtime" / "bin" / "python"
    runtime.parent.mkdir(parents=True)
    runtime.write_text("#!/bin/sh\n", encoding="utf-8")
    runtime.chmod(0o755)
    calls: list[list[str]] = []

    def fake_launchctl(command, **_kwargs):
        calls.append(command)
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

    with (
        patch("opentrainer.auth.get_password", return_value="present"),
        patch("sys.executable", str(runtime)),
        patch("subprocess.run", side_effect=fake_launchctl),
        patch(
            "opentrainer.db.analysis_snapshots.snapshot_freshness",
            return_value={"status": "current", "latest_snapshot_date": date.today().isoformat()},
        ),
        patch("opentrainer.db.quality.scan", return_value=[]),
        patch(
            "opentrainer.doctor.daily_sync_freshness",
            return_value={
                "fresh": True,
                "ended_at": "2026-07-25T00:00:00+00:00",
                "reason": None,
            },
        ),
        patch(
            "opentrainer.doctor.latest_backup_freshness",
            return_value={
                "fresh": True,
                "latest_manifest": "/backups/manifest-current.json",
                "reason": None,
            },
        ),
        patch(
            "opentrainer.doctor.probe_live_meta",
            return_value={
                "state": "current",
                "matches_package": True,
                "reason": None,
            },
        ),
    ):
        result = runner.invoke(app, ["--config", str(cfg), "doctor", "--launchd"])

    assert result.exit_code == 0, result.output
    assert calls == [
        ["launchctl", "print", f"gui/{os.getuid()}/com.user.opentrainer.daily"],
        ["launchctl", "print", f"gui/{os.getuid()}/com.user.opentrainer.backup"],
        ["launchctl", "print", f"gui/{os.getuid()}/com.user.opentrainer.dashboard"],
    ]
    assert "daily loaded" in result.output
    assert "backup loaded" in result.output
    assert result.output.count("last_exit=0") == 2
    assert "dashboard running" in result.output
    assert "daily/API success is fresh" in result.output
    assert "paired backup is fresh" in result.output
    assert "live /meta build matches package" in result.output
