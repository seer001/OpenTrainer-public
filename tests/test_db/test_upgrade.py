from __future__ import annotations

import json
import os
import shutil
import sqlite3
import stat
import tarfile
from contextlib import closing
from datetime import date
from pathlib import Path

import pytest

import opentrainer.db.migrate as migrate
import opentrainer.db.upgrade as upgrade_module
from opentrainer.config import AthleteConfig, Config
from opentrainer.db.migrate import (
    apply_migrations,
    current_version,
    required_schema_version,
)
from opentrainer.db.upgrade import (
    create_paired_backup,
    rehearse_upgrade_from_source_copy,
    sha256_file,
    source_fingerprint,
    upgrade_database,
)
from tests.support import assert_private_mode


def _config(tmp_path: Path, db: Path | None = None) -> Config:
    data = tmp_path / "data"
    data.mkdir(parents=True, exist_ok=True)
    raw = data / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    config_path = tmp_path / "config.toml"
    config_path.write_text("# synthetic upgrade test\n", encoding="utf-8")
    return Config(
        config_path=config_path,
        data_dir=data,
        db_path=db or data / "tracker.db",
        raw_dir=raw,
        log_dir=data / "logs",
        garmin_email="test@example.com",
        backfill_since=date(2026, 1, 1),
        daily_overlap_days=1,
        fit_mount_candidates=[],
        athlete=AthleteConfig(max_hr=190, gender="male", resting_hr=50),
    )


def _seed_analysis_source(db: Path) -> None:
    # Seeded against the v15 schema this test deliberately builds, which still
    # has garmin_activity_id. Migration 025 rewrites it during the upgrade under
    # test — that rewrite is part of what is being rehearsed here.
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(
            "INSERT INTO activities "
            "(garmin_activity_id, start_time, sport, duration_s, distance_m, avg_hr, max_hr) "
            "VALUES (1, '2026-07-12T06:00:00+00:00', 'running', 1800, 5000, 150, 180)"
        )
        conn.execute(
            "INSERT INTO daily_wellness (date, resting_hr, sleep_score) "
            "VALUES ('2026-07-12', 50, 80)"
        )
        conn.execute(
            "INSERT INTO hrv_nightly (date, weekly_avg_ms, last_night_avg_ms) "
            "VALUES ('2026-07-12', 60, 62)"
        )


def _create_v15_drift_db(
    db: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    packaged = migrate.MIGRATIONS_DIR
    through_v15 = tmp_path / "migrations-v15"
    through_v15.mkdir()
    for version, resource in migrate._list_migrations():
        if version <= 15:
            (through_v15 / resource.name).write_text(
                resource.read_text(encoding="utf-8"), encoding="utf-8"
            )
    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", through_v15)
    assert apply_migrations(db) == 15
    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", packaged)
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(
            "CREATE UNIQUE INDEX uq_plan_adherence_workout_confirmed "
            "ON plan_adherence(plan_workout_id) WHERE plan_workout_id IS NOT NULL"
        )
        conn.execute(
            "CREATE UNIQUE INDEX uq_plan_adherence_activity_confirmed "
            "ON plan_adherence(activity_id) WHERE activity_id IS NOT NULL"
        )
    _seed_analysis_source(db)


@pytest.mark.skipif(not hasattr(stat, "S_IMODE"), reason="POSIX mode semantics")
def test_paired_backup_is_wal_safe_private_and_manifested(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    apply_migrations(cfg.db_path)
    (cfg.raw_dir / "sample.json").write_text('{"synthetic": true}', encoding="utf-8")
    writer = sqlite3.connect(cfg.db_path)
    try:
        writer.execute("PRAGMA journal_mode = WAL")
        writer.execute("PRAGMA wal_autocheckpoint = 0")
        writer.execute(
            "INSERT INTO daily_wellness (date, resting_hr) VALUES ('2026-07-13', 49)"
        )
        writer.commit()

        pair = create_paired_backup(
            cfg,
            tmp_path / "backups",
            timestamp="20260713-120000",
        )
    finally:
        writer.close()

    assert pair.db_path.name == "tracker-20260713-120000.db"
    assert pair.raw_path.name == "raw-20260713-120000.tar.gz"
    assert pair.manifest_path.name == "manifest-20260713-120000.json"
    assert_private_mode(pair.directory, 0o700)
    assert_private_mode(pair.db_path, 0o600)
    assert_private_mode(pair.raw_path, 0o600)
    assert_private_mode(pair.manifest_path, 0o600)
    with sqlite3.connect(pair.db_path) as conn:
        assert conn.execute(
            "SELECT resting_hr FROM daily_wellness WHERE date = '2026-07-13'"
        ).fetchone() == (49,)
    with tarfile.open(pair.raw_path, "r:gz") as archive:
        assert "raw/sample.json" in archive.getnames()
    manifest = json.loads(pair.manifest_path.read_text(encoding="utf-8"))
    assert manifest["timestamp"] == "20260713-120000"
    assert manifest["db"]["sha256"] == sha256_file(pair.db_path)
    assert manifest["raw"]["sha256"] == sha256_file(pair.raw_path)
    assert manifest["validation"]["integrity_check"] == "ok"
    assert manifest["validation"]["foreign_key_violations"] == []


@pytest.mark.skipif(os.name != "posix", reason="symlink semantics are POSIX-only")
def test_paired_backup_rejects_symlinked_raw_content_and_removes_partial_pair(
    tmp_path: Path,
) -> None:
    cfg = _config(tmp_path)
    apply_migrations(cfg.db_path)
    outside = tmp_path / "outside.json"
    outside.write_text('{"private": true}', encoding="utf-8")
    (cfg.raw_dir / "unsafe.json").symlink_to(outside)
    backup_dir = tmp_path / "backups"

    with pytest.raises(OSError, match="symbolic link"):
        create_paired_backup(
            cfg,
            backup_dir,
            timestamp="20260713-120100",
        )

    assert list(backup_dir.iterdir()) == []


def test_paired_backup_rejects_raw_root_that_is_not_a_directory(
    tmp_path: Path,
) -> None:
    cfg = _config(tmp_path)
    apply_migrations(cfg.db_path)
    shutil.rmtree(cfg.raw_dir)
    cfg.raw_dir.write_text("not a raw directory", encoding="utf-8")
    backup_dir = tmp_path / "backups"

    with pytest.raises(OSError, match="not a directory"):
        create_paired_backup(
            cfg,
            backup_dir,
            timestamp="20260713-120200",
        )

    assert list(backup_dir.iterdir()) == []


def test_paired_backup_materializes_an_explicit_empty_raw_root(
    tmp_path: Path,
) -> None:
    cfg = _config(tmp_path)
    apply_migrations(cfg.db_path)
    shutil.rmtree(cfg.raw_dir)

    pair = create_paired_backup(
        cfg,
        tmp_path / "backups",
        timestamp="20260713-120250",
    )

    with tarfile.open(pair.raw_path, "r:gz") as archive:
        root = archive.getmember("raw")
    assert root.isdir()


def test_upgrade_dry_run_rehearses_v15_drift_and_rollback_without_target_write(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = _config(tmp_path)
    _create_v15_drift_db(cfg.db_path, tmp_path, monkeypatch)
    (cfg.raw_dir / "activity-1.json").write_text("{}", encoding="utf-8")
    before_hash = sha256_file(cfg.db_path)

    report = upgrade_database(
        cfg,
        backup_dir=tmp_path / "upgrade-backups",
        dry_run=True,
        rebuild=False,
        as_of=date(2026, 7, 13),
        timestamp="20260713-121500",
    )

    assert report.dry_run is True
    assert report.target_changed is False
    assert report.schema_before == 15
    assert report.schema_after == 15
    assert current_version(cfg.db_path) == 15
    assert sha256_file(cfg.db_path) == before_hash
    assert report.rehearsal.schema_after == required_schema_version()
    assert report.rehearsal.integrity_check == "ok"
    assert report.rehearsal.foreign_key_violations == []
    assert report.rehearsal.freshness["status"] == "current"
    assert report.rehearsal.freshness["latest_snapshot_date"] == "2026-07-13"
    assert report.rehearsal.rollback_smoke is True
    assert report.rehearsal.api_smoke["health"] == "ok"
    assert report.rehearsal.api_smoke["dashboard"] == "ok"
    assert report.backup.db_path.is_file()
    assert report.backup.raw_path.is_file()
    assert report.backup.manifest_path.is_file()


def test_upgrade_cutover_uses_verified_candidate_on_disposable_target(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = _config(tmp_path)
    _create_v15_drift_db(cfg.db_path, tmp_path, monkeypatch)

    report = upgrade_database(
        cfg,
        backup_dir=tmp_path / "upgrade-backups",
        dry_run=False,
        rebuild=True,
        as_of=date(2026, 7, 13),
        timestamp="20260713-123000",
    )

    assert report.target_changed is True
    assert report.schema_before == 15
    assert report.schema_after == required_schema_version()
    assert current_version(cfg.db_path) == required_schema_version()
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("SELECT MAX(date) FROM daily_analysis").fetchone() == (
            "2026-07-13",
        )
        assert conn.execute(
            "SELECT source_revision, built_revision, last_built_as_of "
            "FROM analysis_state WHERE id = 1"
        ).fetchone() == (0, 0, "2026-07-13")


def test_upgrade_restores_paired_backup_when_post_cutover_validation_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = _config(tmp_path)
    _create_v15_drift_db(cfg.db_path, tmp_path, monkeypatch)
    original_validation = upgrade_module._database_validation
    original_cutover = upgrade_module._atomic_cutover
    cutover_complete = False
    injected = False

    def tracked_cutover(target: Path, candidate: Path) -> None:
        nonlocal cutover_complete
        original_cutover(target, candidate)
        cutover_complete = True

    def fail_first_post_cutover_validation(
        db_path: Path,
    ) -> tuple[dict[str, object], dict[str, int]]:
        nonlocal injected
        if cutover_complete and db_path == cfg.db_path and not injected:
            injected = True
            return {
                "integrity_check": "injected failure",
                "foreign_key_violations": [],
            }, {}
        return original_validation(db_path)

    monkeypatch.setattr(upgrade_module, "_atomic_cutover", tracked_cutover)
    monkeypatch.setattr(
        upgrade_module,
        "_database_validation",
        fail_first_post_cutover_validation,
    )

    with pytest.raises(RuntimeError, match="paired backup was restored automatically"):
        upgrade_database(
            cfg,
            backup_dir=tmp_path / "upgrade-backups",
            dry_run=False,
            rebuild=True,
            as_of=date(2026, 7, 13),
            timestamp="20260713-124000",
        )

    assert injected is True
    assert current_version(cfg.db_path) == 15
    validation, _ = original_validation(cfg.db_path)
    assert validation["integrity_check"] == "ok"
    assert validation["foreign_key_violations"] == []


def test_source_copy_rehearsal_never_locks_or_changes_source_tree(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = _config(tmp_path / "source")
    _create_v15_drift_db(cfg.db_path, tmp_path, monkeypatch)
    (cfg.raw_dir / "activity-1.json").write_text("{}", encoding="utf-8")
    before = source_fingerprint(cfg)

    evidence = rehearse_upgrade_from_source_copy(
        cfg,
        workspace=tmp_path / "disposable-rehearsal",
        as_of=date(2026, 7, 13),
        timestamp="20260713-124500",
    )

    assert evidence.source_unchanged is True
    assert evidence.source_before == before == evidence.source_after
    assert source_fingerprint(cfg) == before
    assert not Path(f"{cfg.db_path}.maintenance.lock").exists()
    assert evidence.copy_path.is_file()
    assert evidence.upgrade.schema_before == 15
    assert evidence.upgrade.schema_after == 15
    assert evidence.upgrade.rehearsal.schema_after == required_schema_version()
    assert evidence.upgrade.rehearsal.freshness["status"] == "current"
    assert evidence.upgrade.rehearsal.rollback_smoke is True


def test_compatibility_facade_keeps_cutover_checkpoint_patchable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "target.db"
    candidate = tmp_path / "candidate.db"
    target.write_bytes(b"old")
    candidate.write_bytes(b"new")
    Path(f"{target}-wal").write_bytes(b"stale")
    Path(f"{target}-shm").write_bytes(b"stale")
    checkpointed: list[Path] = []
    monkeypatch.setattr(
        upgrade_module,
        "_checkpoint_candidate",
        lambda path: checkpointed.append(path),
    )

    upgrade_module._atomic_cutover(target, candidate)

    assert checkpointed == [candidate]
    assert target.read_bytes() == b"new"
    assert not candidate.exists()
    assert not Path(f"{target}-wal").exists()
    assert not Path(f"{target}-shm").exists()


def test_compatibility_facade_keeps_rehearsal_prepare_patchable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = _config(tmp_path / "source")
    pair = upgrade_module.BackupPair(
        directory=tmp_path,
        db_path=tmp_path / "backup.db",
        raw_path=tmp_path / "raw.tar.gz",
        manifest_path=tmp_path / "manifest.json",
        validation={},
        counts={},
    )

    def patched_prepare(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("patched candidate preparation")

    monkeypatch.setattr(upgrade_module, "_prepare_candidate", patched_prepare)

    with pytest.raises(RuntimeError, match="patched candidate preparation"):
        upgrade_module._rehearse(cfg, pair, as_of=date(2026, 7, 13))
