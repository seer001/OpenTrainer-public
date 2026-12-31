from __future__ import annotations

import io
import json
import sqlite3
import tarfile
from contextlib import closing
from datetime import date
from pathlib import Path

import pytest

import opentrainer.db.restore as restore_module
from opentrainer.config import AthleteConfig, Config
from opentrainer.db.migrate import apply_migrations
from opentrainer.db.restore import (
    backup_manifests,
    complete_backup_manifests,
    restore_from_manifest,
    verify_backup_manifest,
)
from opentrainer.db.upgrade import create_paired_backup, sha256_file


def _config(tmp_path: Path) -> Config:
    data = tmp_path / "data"
    raw = data / "raw"
    raw.mkdir(parents=True)
    config_path = tmp_path / "config.toml"
    config_path.write_text("# synthetic restore test\n", encoding="utf-8")
    return Config(
        config_path=config_path,
        data_dir=data,
        db_path=data / "tracker.db",
        raw_dir=raw,
        log_dir=data / "logs",
        garmin_email="test@example.com",
        backfill_since=date(2026, 1, 1),
        daily_overlap_days=1,
        fit_mount_candidates=[],
        athlete=AthleteConfig(max_hr=190, gender="male", resting_hr=50),
    )


def _seed(cfg: Config, *, resting_hr: int, raw_value: str) -> None:
    # closing() matters here, not just tidiness. `with sqlite3.connect(...)`
    # only commits; the connection lives on until a cyclic GC pass frees it,
    # and while it lives so do tracker.db-wal and -shm. The cutover under test
    # unlinks those stale sidecars, which POSIX allows on an open file and
    # Windows refuses with "used by another process".
    with closing(sqlite3.connect(cfg.db_path)) as conn, conn:
        conn.execute(
            "INSERT OR REPLACE INTO daily_wellness (date, resting_hr) VALUES (?, ?)",
            ("2026-07-20", resting_hr),
        )
    (cfg.raw_dir / "sample.json").write_text(raw_value, encoding="utf-8")


def test_verify_backup_checks_pair_and_restore_smoke(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    apply_migrations(cfg.db_path)
    _seed(cfg, resting_hr=48, raw_value='{"version": 1}')
    pair = create_paired_backup(
        cfg, tmp_path / "backups", timestamp="20260720-120000"
    )

    verified = verify_backup_manifest(pair.manifest_path, restore_smoke=True)

    assert verified.timestamp == "20260720-120000"
    assert verified.restore_smoke is True
    assert verified.raw_member_count >= 2
    assert verified.counts["daily_wellness"] == 1
    assert backup_manifests(pair.directory, latest=True) == [pair.manifest_path]


def test_complete_backup_discovery_treats_missing_directory_as_empty(
    tmp_path: Path,
) -> None:
    assert complete_backup_manifests(tmp_path / "not-created") == []


@pytest.mark.parametrize(
    ("contents", "message"),
    [
        ("not-json", "invalid backup manifest"),
        ("[]", "root must be an object"),
        ("{}", "timestamp is missing"),
        (
            json.dumps({"timestamp": "20260720-120025", "db": [], "raw": {}}),
            "must contain db and raw objects",
        ),
    ],
)
def test_verify_backup_rejects_malformed_manifest_contracts(
    tmp_path: Path,
    contents: str,
    message: str,
) -> None:
    manifest = tmp_path / "manifest-invalid.json"
    manifest.write_text(contents, encoding="utf-8")

    with pytest.raises(ValueError, match=message):
        verify_backup_manifest(manifest)


def test_backup_manifest_selection_rejects_an_empty_directory(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="no backup manifests"):
        backup_manifests(tmp_path, latest=True)


def test_verify_backup_never_opens_or_changes_source_sqlite_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _config(tmp_path)
    apply_migrations(cfg.db_path)
    _seed(cfg, resting_hr=48, raw_value='{"version": 1}')
    pair = create_paired_backup(
        cfg, tmp_path / "backups", timestamp="20260720-120050"
    )
    # The bundle under test has to *have* a -wal sidecar for this to prove
    # anything, and SQLite deletes one when its last connection closes. So the
    # connection stays open for the whole test rather than leaking out of a
    # `with sqlite3.connect(...)` that only commits.
    with closing(sqlite3.connect(pair.db_path)) as conn:
        with conn:
            assert conn.execute("PRAGMA journal_mode = WAL").fetchone() == ("wal",)
        manifest = json.loads(pair.manifest_path.read_text(encoding="utf-8"))
        manifest["db"]["sha256"] = sha256_file(pair.db_path)
        pair.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        before = {
            path.name: path.read_bytes()
            for path in pair.directory.iterdir()
            if path.is_file()
        }
        assert f"{pair.db_path.name}-wal" in before

        real_validation = restore_module._database_validation
        real_current_version = restore_module.current_version

        def validation_only_on_copy(path: Path):
            assert path.parent != pair.directory
            return real_validation(path)

        def version_only_on_copy(path: Path):
            assert path.parent != pair.directory
            return real_current_version(path)

        monkeypatch.setattr(
            restore_module,
            "_database_validation",
            validation_only_on_copy,
        )
        monkeypatch.setattr(restore_module, "current_version", version_only_on_copy)

        verify_backup_manifest(pair.manifest_path, restore_smoke=True)

        after = {
            path.name: path.read_bytes()
            for path in pair.directory.iterdir()
            if path.is_file()
        }
        assert after == before


def test_verify_backup_rejects_checksum_mismatch(tmp_path: Path) -> None:
    cfg = _config(tmp_path)
    apply_migrations(cfg.db_path)
    pair = create_paired_backup(
        cfg, tmp_path / "backups", timestamp="20260720-120100"
    )
    pair.db_path.write_bytes(pair.db_path.read_bytes() + b"tampered")

    with pytest.raises(ValueError, match="checksum mismatch"):
        verify_backup_manifest(pair.manifest_path)


def test_verify_backup_rejects_tar_path_traversal_even_with_matching_hash(
    tmp_path: Path,
) -> None:
    cfg = _config(tmp_path)
    apply_migrations(cfg.db_path)
    pair = create_paired_backup(
        cfg, tmp_path / "backups", timestamp="20260720-120200"
    )
    with tarfile.open(pair.raw_path, "w:gz") as archive:
        payload = b"escape"
        member = tarfile.TarInfo("../escape.txt")
        member.size = len(payload)
        archive.addfile(member, io.BytesIO(payload))
    manifest = json.loads(pair.manifest_path.read_text(encoding="utf-8"))
    manifest["raw"]["sha256"] = sha256_file(pair.raw_path)
    pair.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="unsafe raw archive path"):
        verify_backup_manifest(pair.manifest_path)


def test_restore_dry_run_does_not_change_target_or_create_safety_backup(
    tmp_path: Path,
) -> None:
    cfg = _config(tmp_path)
    apply_migrations(cfg.db_path)
    _seed(cfg, resting_hr=48, raw_value="backup")
    pair = create_paired_backup(
        cfg, tmp_path / "backups", timestamp="20260720-120300"
    )
    _seed(cfg, resting_hr=62, raw_value="current")

    report = restore_from_manifest(
        cfg,
        pair.manifest_path,
        dry_run=True,
        apply=False,
        confirm=None,
        safety_backup_dir=tmp_path / "safety",
    )

    assert report.applied is False
    assert report.safety_backup is None
    with closing(sqlite3.connect(cfg.db_path)) as conn, conn:
        assert conn.execute(
            "SELECT resting_hr FROM daily_wellness WHERE date = '2026-07-20'"
        ).fetchone() == (62,)
    assert (cfg.raw_dir / "sample.json").read_text(encoding="utf-8") == "current"
    assert not (tmp_path / "safety").exists()


def test_restore_apply_switches_pair_and_first_backs_up_current_state(
    tmp_path: Path,
) -> None:
    cfg = _config(tmp_path)
    apply_migrations(cfg.db_path)
    _seed(cfg, resting_hr=48, raw_value="backup")
    pair = create_paired_backup(
        cfg, tmp_path / "backups", timestamp="20260720-120400"
    )
    _seed(cfg, resting_hr=62, raw_value="current")

    report = restore_from_manifest(
        cfg,
        pair.manifest_path,
        dry_run=False,
        apply=True,
        confirm="20260720-120400",
        safety_backup_dir=tmp_path / "safety",
    )

    assert report.applied is True
    assert report.safety_backup is not None
    with closing(sqlite3.connect(cfg.db_path)) as conn, conn:
        assert conn.execute(
            "SELECT resting_hr FROM daily_wellness WHERE date = '2026-07-20'"
        ).fetchone() == (48,)
    assert (cfg.raw_dir / "sample.json").read_text(encoding="utf-8") == "backup"
    with closing(sqlite3.connect(report.safety_backup.db_path)) as conn, conn:
        assert conn.execute(
            "SELECT resting_hr FROM daily_wellness WHERE date = '2026-07-20'"
        ).fetchone() == (62,)


def test_restore_failure_before_db_replace_still_restores_the_safety_pair(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _config(tmp_path)
    apply_migrations(cfg.db_path)
    _seed(cfg, resting_hr=48, raw_value="backup")
    pair = create_paired_backup(
        cfg, tmp_path / "backups", timestamp="20260720-120450"
    )
    _seed(cfg, resting_hr=62, raw_value="current")
    original_cutover = restore_module._atomic_cutover
    calls = 0

    def fail_before_first_replace(target: Path, candidate: Path) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            # Model _atomic_cutover failing after it begins mutating the live
            # DB bundle (for example after removing WAL/SHM), but before the
            # main-file os.replace returns.
            for suffix in ("-wal", "-shm"):
                Path(f"{target}{suffix}").unlink(missing_ok=True)
            raise RuntimeError("forced cutover failure before replace")
        original_cutover(target, candidate)

    monkeypatch.setattr(
        "opentrainer.db.restore._atomic_cutover",
        fail_before_first_replace,
    )

    with pytest.raises(RuntimeError, match="forced cutover failure before replace"):
        restore_from_manifest(
            cfg,
            pair.manifest_path,
            dry_run=False,
            apply=True,
            confirm="20260720-120450",
            safety_backup_dir=tmp_path / "safety",
        )

    assert calls == 2
    with closing(sqlite3.connect(cfg.db_path)) as conn, conn:
        assert conn.execute(
            "SELECT resting_hr FROM daily_wellness WHERE date = '2026-07-20'"
        ).fetchone() == (62,)
    assert (cfg.raw_dir / "sample.json").read_text(encoding="utf-8") == "current"


def test_restore_failure_after_db_replace_restores_safety_db_and_original_raw(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _config(tmp_path)
    apply_migrations(cfg.db_path)
    _seed(cfg, resting_hr=48, raw_value="backup")
    pair = create_paired_backup(
        cfg, tmp_path / "backups", timestamp="20260720-120500"
    )
    _seed(cfg, resting_hr=62, raw_value="current")
    original_cutover = restore_module._atomic_cutover
    first = True

    def fail_after_first_replace(target: Path, candidate: Path) -> None:
        nonlocal first
        original_cutover(target, candidate)
        if first:
            first = False
            raise RuntimeError("forced cutover failure after replace")

    monkeypatch.setattr(
        "opentrainer.db.restore._atomic_cutover",
        fail_after_first_replace,
    )

    with pytest.raises(RuntimeError, match="forced cutover failure after replace"):
        restore_from_manifest(
            cfg,
            pair.manifest_path,
            dry_run=False,
            apply=True,
            confirm="20260720-120500",
            safety_backup_dir=tmp_path / "safety",
        )

    with closing(sqlite3.connect(cfg.db_path)) as conn, conn:
        assert conn.execute(
            "SELECT resting_hr FROM daily_wellness WHERE date = '2026-07-20'"
        ).fetchone() == (62,)
    assert (cfg.raw_dir / "sample.json").read_text(encoding="utf-8") == "current"


def test_restore_reports_incomplete_db_rollback_but_still_restores_original_raw(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = _config(tmp_path)
    apply_migrations(cfg.db_path)
    _seed(cfg, resting_hr=48, raw_value="backup")
    pair = create_paired_backup(
        cfg, tmp_path / "backups", timestamp="20260720-120600"
    )
    _seed(cfg, resting_hr=62, raw_value="current")
    original_cutover = restore_module._atomic_cutover
    calls = 0

    def fail_cutover_and_rollback(target: Path, candidate: Path) -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            original_cutover(target, candidate)
            raise RuntimeError("forced post-replace failure")
        raise RuntimeError("forced rollback failure")

    monkeypatch.setattr(
        "opentrainer.db.restore._atomic_cutover",
        fail_cutover_and_rollback,
    )

    with pytest.raises(RuntimeError, match="automatic rollback was incomplete"):
        restore_from_manifest(
            cfg,
            pair.manifest_path,
            dry_run=False,
            apply=True,
            confirm="20260720-120600",
            safety_backup_dir=tmp_path / "safety",
        )

    assert calls == 2
    assert (cfg.raw_dir / "sample.json").read_text(encoding="utf-8") == "current"
