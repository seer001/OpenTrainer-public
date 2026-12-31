from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tarfile
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from opentrainer.api.repositories.local_events import record_local_event
from opentrainer.api.services.imports import import_upload
from opentrainer.archive.reindex import ArchiveReindexBlocked, reindex_raw_files
from opentrainer.archive.replay import (
    ProjectionRegistry,
    ReplayBlocked,
    _apply_seed,
    _canonical_json,
    _project_activity_streams,
    _project_lactate_threshold_latest,
    capture_legacy_db_seed,
    replay_archive,
)
from opentrainer.archive.repository import ArchiveRepository
from opentrainer.archive.verify import verify_archive
from opentrainer.config import AthleteConfig, Config
from opentrainer.db.migrate import (
    ApplicationUpgradeRequired,
    apply_migrations,
    required_schema_version,
)
from opentrainer.db.restore import verify_backup_manifest
from opentrainer.db.upgrade import create_paired_backup
from opentrainer.parsers.activity import parse_api_activity, parse_api_zones
from opentrainer.parsers.hrv import parse_hrv_nightly
from opentrainer.parsers.training_status import parse_training_status
from opentrainer.parsers.wellness import parse_daily_wellness
from opentrainer.sources.garmin_api import (
    extract_hr_values,
    extract_spo2_values,
    extract_stress_values,
)
from opentrainer.sync.daily import project_sleep_payload
from opentrainer.sync.upsert import Source, upsert_row


def _database(tmp_path: Path) -> tuple[Path, Path]:
    database = tmp_path / "tracker.db"
    raw_root = tmp_path / "raw"
    apply_migrations(database)
    return database, raw_root


def _config(tmp_path: Path, database: Path, raw_root: Path) -> Config:
    return Config(
        config_path=tmp_path / "config.toml",
        data_dir=tmp_path,
        db_path=database,
        raw_dir=raw_root,
        log_dir=tmp_path / "logs",
        garmin_email="",
        backfill_since=date(2026, 1, 1),
        daily_overlap_days=1,
        fit_mount_candidates=[],
        athlete=AthleteConfig(),
    )


def test_stream_reprojection_uses_current_cadence_semantics_without_rewriting_capture(
    tmp_path: Path,
) -> None:
    database, raw_root = _database(tmp_path)
    payload = {
        "metricDescriptors": [
            {"key": "directTimestamp", "metricsIndex": 0},
            {"key": "directRunCadence", "metricsIndex": 1},
        ],
        "activityDetailMetrics": [
            {"metrics": [1_774_128_000_000, 87]},
        ],
    }
    with sqlite3.connect(database) as conn:
        conn.execute(
            "INSERT INTO activities (id, source, source_activity_id, start_time, sport) "
            "VALUES (1, 'garmin', '101', '2026-03-20T00:00:00+00:00', 'running')"
        )
        repository = ArchiveRepository(conn, raw_root)
        capture = repository.capture_json(
            payload,
            domain="activity_streams",
            source="garmin_api",
            source_key="activity:101",
            captured_at="2026-03-20T01:00:00+00:00",
            parser_name="activity_streams",
            parser_version="1",
        )

        _project_activity_streams(conn, capture)

        assert conn.execute(
            "SELECT cadence_spm FROM activity_records WHERE activity_id = 1"
        ).fetchone() == (174.0,)
        assert conn.execute(
            "SELECT parser_version FROM activity_data_coverage "
            "WHERE activity_id = 1 AND domain = 'records'"
        ).fetchone() == ("2",)
        assert repository.get_capture(capture.id).parser_version == "1"


def test_lt_reprojection_splits_sport_ownership_without_rewriting_capture(
    tmp_path: Path,
) -> None:
    database, raw_root = _database(tmp_path)
    payload = {
        "speed_and_heart_rate": {
            "calendarDate": "2026-03-20",
            "heartRate": 174,
            "heartRateCycling": 162,
        },
        "power": {
            "calendarDate": "2026-03-20",
            "sport": "CYCLING",
            "functionalThresholdPower": 285,
            "isStale": False,
        },
    }
    with sqlite3.connect(database) as conn:
        repository = ArchiveRepository(conn, raw_root)
        capture = repository.capture_json(
            payload,
            domain="lactate_threshold_latest",
            source="garmin_api",
            source_key="latest:2026-03-20",
            captured_at="2026-03-20T01:00:00+00:00",
            parser_name="lactate_threshold_latest",
            parser_version="1",
        )

        assert _project_lactate_threshold_latest(conn, capture) is None
        assert _project_lactate_threshold_latest(conn, capture) is None

        assert conn.execute("SELECT COUNT(*) FROM lt_estimates").fetchone() == (2,)
        assert conn.execute(
            "SELECT sport, lthr_bpm, lt_power_w FROM lt_estimates ORDER BY sport DESC"
        ).fetchall() == [
            ("running", 174.0, None),
            ("cycling", 162.0, 285.0),
        ]
        assert repository.get_capture(capture.id).parser_version == "1"


def test_projection_registry_copy_is_independent_and_binary_rows_are_canonical() -> None:
    registry = ProjectionRegistry()

    def projector(_conn, _capture) -> None:
        return None

    registry.register("test", projector)

    clone = registry.copy()
    clone.register("clone-only", projector)

    assert clone.resolve("test") is projector
    assert clone.resolve("clone-only") is projector
    assert registry.resolve("clone-only") is None
    assert _canonical_json({"payload": b"\x00\xff"}) == '{"payload":{"$bytes":"00ff"}}'


@pytest.mark.parametrize(
    "operation",
    ("verify", "reindex", "replay"),
)
def test_archive_operations_reject_a_database_newer_than_the_application(
    tmp_path: Path,
    operation: str,
) -> None:
    database, raw_root = _database(tmp_path)
    with sqlite3.connect(database) as conn:
        conn.execute(
            "INSERT INTO schema_version (version, applied_at) "
            "VALUES (999, '2026-07-25T00:00:00+00:00')"
        )

    with pytest.raises(ApplicationUpgradeRequired):
        if operation == "verify":
            verify_archive(database, raw_root)
        elif operation == "reindex":
            reindex_raw_files(database, raw_root)
        else:
            replay_archive(database, raw_root, tmp_path / "replay.db")
    assert not (tmp_path / "replay.db").exists()


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"tables": []}, "tables must be an object"),
        ({"tables": {"unsupported": []}}, "unsupported tables"),
        ({"tables": {"activities": {}}}, "is not a row list"),
        ({"tables": {"activities": [None]}}, "contains an invalid row"),
        (
            {"tables": {"activities": [{"definitely_not_a_column": 1}]}},
            "contains unknown columns",
        ),
    ],
)
def test_legacy_seed_replay_rejects_unsafe_table_shapes(
    tmp_path: Path,
    payload: dict[str, Any],
    message: str,
) -> None:
    database, _raw_root = _database(tmp_path)
    with sqlite3.connect(database) as conn, pytest.raises(ValueError, match=message):
        _apply_seed(conn, payload)


MANUAL_GPX = b"""<?xml version="1.0"?>
<gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1">
  <trk><type>running</type><trkseg>
    <trkpt lat="25.0330" lon="121.5654">
      <ele>10</ele><time>2026-07-12T07:00:00Z</time><hr>130</hr>
    </trkpt>
    <trkpt lat="25.0340" lon="121.5664">
      <ele>12</ele><time>2026-07-12T07:01:00Z</time><hr>140</hr>
    </trkpt>
  </trkseg></trk>
</gpx>"""

MANUAL_TCX = b"""<?xml version="1.0"?>
<TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2">
  <Activities><Activity Sport="Running"><Id>2026-07-12T08:00:00Z</Id><Lap>
    <Track>
      <Trackpoint><Time>2026-07-12T08:00:00Z</Time><Position>
        <LatitudeDegrees>25.033</LatitudeDegrees><LongitudeDegrees>121.565</LongitudeDegrees>
      </Position><DistanceMeters>0</DistanceMeters><HeartRateBpm><Value>120</Value></HeartRateBpm></Trackpoint>
      <Trackpoint><Time>2026-07-12T08:01:00Z</Time><Position>
        <LatitudeDegrees>25.034</LatitudeDegrees><LongitudeDegrees>121.566</LongitudeDegrees>
      </Position><DistanceMeters>140</DistanceMeters><HeartRateBpm><Value>135</Value></HeartRateBpm></Trackpoint>
    </Track>
  </Lap></Activity></Activities>
</TrainingCenterDatabase>"""


def test_content_addressing_prevents_filename_collision(tmp_path: Path) -> None:
    database, raw_root = _database(tmp_path)
    first = tmp_path / "one" / "activity.fit"
    second = tmp_path / "two" / "activity.fit"
    first.parent.mkdir()
    second.parent.mkdir()
    first.write_bytes(b"first")
    second.write_bytes(b"second")

    with sqlite3.connect(database) as conn:
        repository = ArchiveRepository(conn, raw_root)
        capture_one = repository.capture_file(
            first,
            domain="fit_activity",
            source="manual_import",
            source_key="one/activity.fit",
            captured_at="2026-07-20T00:00:00+00:00",
            parser_name="fit_activity",
            parser_version="1",
        )
        capture_two = repository.capture_file(
            second,
            domain="fit_activity",
            source="manual_import",
            source_key="two/activity.fit",
            captured_at="2026-07-20T00:00:01+00:00",
            parser_name="fit_activity",
            parser_version="1",
        )
        conn.commit()

    assert capture_one.sha256 != capture_two.sha256
    assert capture_one.path != capture_two.path
    assert capture_one.path.read_bytes() == b"first"
    assert capture_two.path.read_bytes() == b"second"
    assert capture_one.path.name == capture_one.sha256
    assert capture_two.path.name == capture_two.sha256


def test_capture_first_projection_rolls_back_failure_and_repairs_missing_projection(
    tmp_path: Path,
) -> None:
    database, raw_root = _database(tmp_path)
    body = b'{"date":"2026-07-20","note":"ok"}'

    with sqlite3.connect(database) as conn:
        repository = ArchiveRepository(conn, raw_root)
        capture = repository.capture_bytes(
            body,
            domain="daily_note",
            source="test",
            source_key="2026-07-20",
            captured_at="2026-07-20T00:00:00+00:00",
            parser_name="daily_note",
            parser_version="1",
            coverage_provenance="local_event",
        )

        def project(_capture) -> int:
            conn.execute(
                "INSERT OR REPLACE INTO daily_notes (date, note, updated_at) "
                "VALUES ('2026-07-20', 'ok', '2026-07-20T00:00:00+00:00')"
            )
            return 1

        first = repository.project_capture(capture, project)
        assert first.status == "parsed"
        conn.execute("DELETE FROM daily_notes WHERE date = '2026-07-20'")

        same_capture = repository.capture_bytes(
            body,
            domain="daily_note",
            source="test",
            source_key="2026-07-20",
            captured_at="2026-07-20T00:00:00+00:00",
            parser_name="daily_note",
            parser_version="1",
            coverage_provenance="local_event",
        )
        repaired = repository.project_capture(
            same_capture,
            project,
            projection_present=lambda _capture: conn.execute(
                "SELECT 1 FROM daily_notes WHERE date = '2026-07-20'"
            ).fetchone()
            is not None,
        )
        assert repaired.status == "repaired"

        failed_capture = repository.capture_bytes(
            b"bad",
            domain="daily_note",
            source="test",
            source_key="bad",
            captured_at="2026-07-20T00:00:01+00:00",
            parser_name="daily_note",
            parser_version="1",
            coverage_provenance="local_event",
        )

        def fail_after_write(_capture) -> None:
            conn.execute(
                "INSERT OR REPLACE INTO daily_notes (date, note, updated_at) "
                "VALUES ('2026-07-21', 'must rollback', '2026-07-21T00:00:00+00:00')"
            )
            raise ValueError("synthetic parser failure")

        failed = repository.project_capture(failed_capture, fail_after_write)
        conn.commit()

        assert failed.status == "failed"
        assert failed.capture.path.read_bytes() == b"bad"
        assert conn.execute(
            "SELECT 1 FROM daily_notes WHERE date = '2026-07-21'"
        ).fetchone() is None
        assert conn.execute(
            "SELECT parse_status FROM archive_captures WHERE id = ?",
            (failed_capture.id,),
        ).fetchone() == ("failed",)


def test_reindex_plans_then_materializes_without_deleting_legacy_files(
    tmp_path: Path,
) -> None:
    database, raw_root = _database(tmp_path)
    first = raw_root / "api" / "2026" / "07" / "activity.json"
    second = raw_root / "api" / "2026" / "08" / "activity.json"
    first.parent.mkdir(parents=True)
    second.parent.mkdir(parents=True)
    first.write_bytes(b'{"activityId": 1}')
    second.write_bytes(b'{"activityId": 2}')

    with sqlite3.connect(database) as conn:
        conn.executemany(
            """
            INSERT INTO raw_files (path, sha256, source, captured_at)
            VALUES (?, ?, 'api_export', ?)
            """,
            [
                (
                    str(first),
                    "0" * 64,
                    "2026-07-20T00:00:00+00:00",
                ),
                (
                    str(second),
                    hashlib.sha256(second.read_bytes()).hexdigest(),
                    "2026-07-21T00:00:00+00:00",
                ),
            ],
        )

    dry_run = reindex_raw_files(database, raw_root)
    assert dry_run.dry_run is True
    assert dry_run.safe_to_apply is True
    assert dry_run.applied_count == 0
    assert len(dry_run.warnings) == 1
    with sqlite3.connect(database) as conn:
        assert conn.execute("SELECT COUNT(*) FROM archive_blobs").fetchone() == (0,)

    applied = reindex_raw_files(database, raw_root, apply=True)
    assert applied.applied_count == 2
    assert first.is_file()
    assert second.is_file()
    with sqlite3.connect(database) as conn:
        rows = conn.execute(
            "SELECT path, sha256 FROM raw_files ORDER BY path"
        ).fetchall()
        assert len(rows) == 2
        assert all(not Path(row[0]).is_absolute() for row in rows)
        assert len({row[0] for row in rows}) == 2
        assert conn.execute("SELECT COUNT(*) FROM archive_blobs").fetchone() == (2,)
        assert conn.execute("SELECT COUNT(*) FROM archive_captures").fetchone() == (2,)

    second_apply = reindex_raw_files(database, raw_root, apply=True)
    assert second_apply.applied_count == 0
    with sqlite3.connect(database) as conn:
        assert conn.execute("SELECT COUNT(*) FROM archive_captures").fetchone() == (2,)


@pytest.mark.skipif(os.name != "posix", reason="hardlink semantics are POSIX-only")
def test_reindexed_hardlinks_produce_a_restorable_raw_backup(
    tmp_path: Path,
) -> None:
    database, raw_root = _database(tmp_path)
    legacy = raw_root / "legacy" / "activity.fit"
    legacy.parent.mkdir(parents=True)
    legacy.write_bytes(b"synthetic FIT payload")
    legacy.chmod(0o600)
    digest = hashlib.sha256(legacy.read_bytes()).hexdigest()
    with sqlite3.connect(database) as conn:
        conn.execute(
            "INSERT INTO raw_files (path, sha256, source, captured_at) "
            "VALUES (?, ?, 'fit_usb', '2026-07-20T00:00:00+00:00')",
            (str(legacy), digest),
        )

    report = reindex_raw_files(
        database,
        raw_root,
        apply=True,
        prefer_hardlink=True,
    )
    assert report.applied_count == 1
    with sqlite3.connect(database) as conn:
        canonical_relative = conn.execute(
            "SELECT path FROM raw_files"
        ).fetchone()[0]
    canonical = raw_root / canonical_relative
    assert canonical.stat().st_ino == legacy.stat().st_ino

    pair = create_paired_backup(
        _config(tmp_path, database, raw_root),
        tmp_path / "backups",
        timestamp="20260720-010000",
    )
    verified = verify_backup_manifest(pair.manifest_path, restore_smoke=True)

    assert verified.restore_smoke is True
    with tarfile.open(pair.raw_path, "r:gz") as archive:
        members = {
            member.name: member
            for member in archive.getmembers()
            if not member.isdir()
        }
    assert f"raw/{legacy.relative_to(raw_root).as_posix()}" in members
    assert f"raw/{canonical.relative_to(raw_root).as_posix()}" in members
    assert members
    assert all(member.isfile() and not member.islnk() for member in members.values())


def test_reindex_blocks_paths_outside_raw_root(tmp_path: Path) -> None:
    database, raw_root = _database(tmp_path)
    outside = tmp_path / "outside.fit"
    outside.write_bytes(b"private")
    with sqlite3.connect(database) as conn:
        conn.execute(
            "INSERT INTO raw_files (path, sha256, source, captured_at) "
            "VALUES (?, ?, 'fit_usb', '2026-07-20')",
            (str(outside), hashlib.sha256(outside.read_bytes()).hexdigest()),
        )

    plan = reindex_raw_files(database, raw_root)
    assert plan.safe_to_apply is False
    with pytest.raises(ArchiveReindexBlocked):
        reindex_raw_files(database, raw_root, apply=True)
    assert outside.read_bytes() == b"private"


def test_reindex_materializes_absolute_source_from_explicit_legacy_root(
    tmp_path: Path,
) -> None:
    database, raw_root = _database(tmp_path)
    legacy_root = tmp_path / "legacy-raw"
    source = legacy_root / "api" / "activity-9001.json"
    source.parent.mkdir(parents=True)
    source.write_bytes(b'{"activityId":9001}')
    source.chmod(0o600)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    with sqlite3.connect(database) as conn:
        conn.execute(
            "INSERT INTO raw_files (path, sha256, source, captured_at) "
            "VALUES (?, ?, 'api_export', '2026-07-20')",
            (str(source), digest),
        )

    blocked = reindex_raw_files(database, raw_root)
    assert blocked.safe_to_apply is False
    planned = reindex_raw_files(
        database,
        raw_root,
        legacy_roots=(legacy_root,),
    )
    assert planned.safe_to_apply is True
    assert planned.hardlink_or_copy_count == 1

    applied = reindex_raw_files(
        database,
        raw_root,
        apply=True,
        legacy_roots=(legacy_root,),
    )

    assert applied.applied_count == 1
    assert applied.hardlink_or_copy_count == 1
    assert source.read_bytes() == b'{"activityId":9001}'
    canonical = raw_root / f"sha256/{digest[:2]}/{digest[2:4]}/{digest}"
    assert canonical.read_bytes() == source.read_bytes()
    assert canonical.resolve().is_relative_to(raw_root.resolve())
    with sqlite3.connect(database) as conn:
        assert conn.execute("SELECT path FROM raw_files").fetchone() == (
            f"sha256/{digest[:2]}/{digest[2:4]}/{digest}",
        )


def test_reindex_trusted_root_does_not_allow_sibling_absolute_source(
    tmp_path: Path,
) -> None:
    database, raw_root = _database(tmp_path)
    legacy_root = tmp_path / "legacy-raw"
    legacy_root.mkdir()
    outside = tmp_path / "sibling" / "private.fit"
    outside.parent.mkdir()
    outside.write_bytes(b"private")
    with sqlite3.connect(database) as conn:
        conn.execute(
            "INSERT INTO raw_files (path, sha256, source, captured_at) "
            "VALUES (?, ?, 'fit_usb', '2026-07-20')",
            (str(outside), hashlib.sha256(outside.read_bytes()).hexdigest()),
        )

    plan = reindex_raw_files(
        database,
        raw_root,
        legacy_roots=(legacy_root,),
    )

    assert plan.safe_to_apply is False
    assert "outside the configured raw root and trusted legacy roots" in plan.errors[0]
    with pytest.raises(ArchiveReindexBlocked):
        reindex_raw_files(
            database,
            raw_root,
            apply=True,
            legacy_roots=(legacy_root,),
        )


def test_reindex_rejects_symlink_source_inside_trusted_root(tmp_path: Path) -> None:
    database, raw_root = _database(tmp_path)
    legacy_root = tmp_path / "legacy-raw"
    legacy_root.mkdir()
    target = legacy_root / "actual.fit"
    target.write_bytes(b"private")
    source = legacy_root / "linked.fit"
    source.symlink_to(target.name)
    with sqlite3.connect(database) as conn:
        conn.execute(
            "INSERT INTO raw_files (path, sha256, source, captured_at) "
            "VALUES (?, ?, 'fit_usb', '2026-07-20')",
            (str(source), hashlib.sha256(target.read_bytes()).hexdigest()),
        )

    plan = reindex_raw_files(
        database,
        raw_root,
        legacy_roots=(legacy_root,),
    )

    assert plan.safe_to_apply is False
    assert "regular non-symlink file" in plan.errors[0]


def test_reindex_blocks_missing_source_inside_trusted_root(tmp_path: Path) -> None:
    database, raw_root = _database(tmp_path)
    legacy_root = tmp_path / "legacy-raw"
    legacy_root.mkdir()
    missing = legacy_root / "missing.fit"
    with sqlite3.connect(database) as conn:
        conn.execute(
            "INSERT INTO raw_files (path, sha256, source, captured_at) "
            "VALUES (?, ?, 'fit_usb', '2026-07-20')",
            (str(missing), "0" * 64),
        )

    plan = reindex_raw_files(
        database,
        raw_root,
        legacy_roots=(legacy_root,),
    )

    assert plan.safe_to_apply is False
    assert plan.items[0].action == "blocked"
    with pytest.raises(ArchiveReindexBlocked):
        reindex_raw_files(
            database,
            raw_root,
            apply=True,
            legacy_roots=(legacy_root,),
        )


def test_reindex_rejects_missing_or_symlink_trusted_root(tmp_path: Path) -> None:
    database, raw_root = _database(tmp_path)
    missing = tmp_path / "missing-legacy"
    with pytest.raises(ValueError, match="trusted legacy root does not exist"):
        reindex_raw_files(database, raw_root, legacy_roots=(missing,))

    real_root = tmp_path / "real-legacy"
    real_root.mkdir()
    linked_root = tmp_path / "linked-legacy"
    linked_root.symlink_to(real_root, target_is_directory=True)
    with pytest.raises(ValueError, match="trusted legacy root must not be a symlink"):
        reindex_raw_files(database, raw_root, legacy_roots=(linked_root,))


def test_reindex_relative_path_never_falls_back_to_legacy_roots(
    tmp_path: Path,
) -> None:
    database, raw_root = _database(tmp_path)
    legacy_root = tmp_path / "legacy-raw"
    source = legacy_root / "api" / "activity.json"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"legacy")
    with sqlite3.connect(database) as conn:
        conn.execute(
            "INSERT INTO raw_files (path, sha256, source, captured_at) "
            "VALUES ('api/activity.json', ?, 'api_export', '2026-07-20')",
            (hashlib.sha256(source.read_bytes()).hexdigest(),),
        )

    plan = reindex_raw_files(
        database,
        raw_root,
        legacy_roots=(legacy_root,),
    )

    assert plan.safe_to_apply is False
    assert plan.items[0].source_path == raw_root / "api/activity.json"


def test_archive_verify_detects_tampered_blob(tmp_path: Path) -> None:
    database, raw_root = _database(tmp_path)
    with sqlite3.connect(database) as conn:
        repository = ArchiveRepository(conn, raw_root)
        capture = repository.capture_json(
            {"calendarDate": "2026-07-20"},
            domain="daily_wellness",
            source="garmin_api",
            source_key="2026-07-20",
            captured_at="2026-07-20T00:00:00+00:00",
            parser_name="daily_wellness",
            parser_version="1",
        )
        repository.mark_parsed(capture.id)
        conn.commit()

    assert verify_archive(database, raw_root).valid is True
    capture.path.write_bytes(b"tampered")
    report = verify_archive(database, raw_root)
    assert report.valid is False
    assert {issue.code for issue in report.issues} & {
        "blob_size_mismatch",
        "blob_hash_mismatch",
    }


def test_archive_verification_exposes_error_and_warning_counts(tmp_path: Path) -> None:
    database, raw_root = _database(tmp_path)
    with sqlite3.connect(database) as conn:
        repository = ArchiveRepository(conn, raw_root)
        failed = repository.capture_json(
            {"calendarDate": "2026-07-20"},
            domain="daily_wellness",
            source="garmin_api",
            source_key="failed",
            captured_at="2026-07-20T00:00:00+00:00",
            parser_name="daily_wellness",
            parser_version="1",
        )
        repository.mark_failed(failed.id, "synthetic parser failure")
        repair = repository.capture_json(
            {"calendarDate": "2026-07-21"},
            domain="daily_wellness",
            source="garmin_api",
            source_key="repair",
            captured_at="2026-07-21T00:00:00+00:00",
            parser_name="daily_wellness",
            parser_version="1",
        )
        repository.mark_repair_needed(repair.id)
        conn.commit()

    report = verify_archive(database, raw_root)

    assert report.warning_count == 1
    assert report.error_count == 1


def test_archive_verify_reports_projection_status_and_coverage(tmp_path: Path) -> None:
    database, raw_root = _database(tmp_path)
    with sqlite3.connect(database) as conn:
        repository = ArchiveRepository(conn, raw_root)
        parsed = repository.capture_json(
            {"calendarDate": "2026-07-20"},
            domain="daily_wellness",
            source="garmin_api",
            source_key="parsed",
            captured_at="2026-07-20T00:00:00+00:00",
        )
        repository.mark_parsed(parsed.id)
        failed = repository.capture_json(
            {"calendarDate": "2026-07-21"},
            domain="daily_wellness",
            source="garmin_api",
            source_key="failed",
            captured_at="2026-07-21T00:00:00+00:00",
            parser_name="daily_wellness",
            parser_version="1",
        )
        repository.mark_failed(failed.id, "synthetic failure")
        repair = repository.capture_json(
            {"calendarDate": "2026-07-22"},
            domain="daily_wellness",
            source="garmin_api",
            source_key="repair",
            captured_at="2026-07-22T00:00:00+00:00",
            parser_name="daily_wellness",
            parser_version="1",
        )
        repository.mark_repair_needed(repair.id)
        repository.capture_json(
            {"calendarDate": "2026-07-23"},
            domain="daily_wellness",
            source="garmin_api",
            source_key="stored",
            captured_at="2026-07-23T00:00:00+00:00",
            parser_name="daily_wellness",
            parser_version="1",
        )
        compatibility = raw_root / "legacy.json"
        compatibility.write_text("{}")
        conn.execute(
            "INSERT INTO raw_files (path, sha256, source, captured_at) "
            "VALUES ('missing/compatibility.json', ?, 'api_export', '2026-07-22')",
            ("f" * 64,),
        )
        conn.execute(
            "INSERT INTO raw_files (path, sha256, source, captured_at) "
            "VALUES (?, ?, 'api_export', '2026-07-23')",
            (str(compatibility), hashlib.sha256(b"{}").hexdigest()),
        )
        conn.commit()

    orphan = raw_root / "sha256" / "ff" / "ff" / ("f" * 64)
    orphan.parent.mkdir(parents=True)
    orphan.write_bytes(b"orphan")
    report = verify_archive(database, raw_root)
    codes = {issue.code for issue in report.issues}
    assert report.valid is False
    assert report.coverage["daily_wellness"] == {
        "failed": 1,
        "parsed": 1,
        "repair_needed": 1,
        "stored": 1,
    }
    assert {
        "parser_provenance_missing",
        "parse_failed",
        "projection_repair_needed",
        "raw_file_missing",
        "orphan_blob_file",
        "not_yet_parsed",
        "legacy_absolute_raw_path",
    } <= codes

    scoped = verify_archive(database, raw_root, domain="daily_wellness")
    assert scoped.capture_count == 4
    assert scoped.blob_count == 4
    assert verify_archive(database, raw_root, domain="not_present").blob_count == 0


def test_replay_empty_target_from_seed_captures_and_local_events(
    tmp_path: Path,
) -> None:
    source_db, raw_root = _database(tmp_path)
    with sqlite3.connect(source_db) as conn:
        conn.execute(
            """
            INSERT INTO activities (id, source, source_activity_id, start_time, sport,
                duration_s, distance_m)
            VALUES (1, 'garmin', 101, '2026-07-20T00:00:00+00:00', 'running', 1800, 5000)
            """
        )
        conn.execute(
            "INSERT INTO activity_records (activity_id, timestamp, hr) "
            "VALUES (1, '2026-07-20T00:00:01+00:00', 140)"
        )
    seed = capture_legacy_db_seed(
        source_db,
        raw_root,
        captured_at="2026-07-21T00:00:00+00:00",
    )

    wellness_payload = {
        "calendarDate": "2026-07-21",
        "restingHeartRate": 50,
        "totalSteps": 8_000,
    }
    with sqlite3.connect(source_db) as conn:
        repository = ArchiveRepository(conn, raw_root)
        wellness_capture = repository.capture_json(
            wellness_payload,
            domain="daily_wellness",
            source="garmin_api",
            source_key="daily_wellness:2026-07-21",
            captured_at="2026-07-21T01:00:00+00:00",
            parser_name="daily_wellness",
            parser_version="1",
            coverage_start="2026-07-21",
            coverage_end="2026-07-21",
        )
        repository.mark_parsed(wellness_capture.id)
        upsert_row(
            conn,
            "daily_wellness",
            parse_daily_wellness(wellness_payload),
            ["date"],
            Source.API,
            replace_source=True,
        )
        preference = {
            "projection": {
                "table": "app_preferences",
                "operation": "upsert",
                "key": {"key": "display"},
                "values": {
                    "value_json": json.dumps({"theme": "dark"}),
                    "schema_version": 1,
                    "updated_at": "2026-07-21T02:00:00+00:00",
                },
            }
        }
        conn.execute(
            """
            INSERT INTO local_events (
                event_key, aggregate_type, aggregate_key, event_type,
                occurred_at, recorded_at, payload_json
            ) VALUES (
                'event-display-dark', 'preference', 'display',
                'preference.updated', '2026-07-21T02:00:00+00:00',
                '2026-07-21T02:00:01+00:00', ?
            )
            """,
            (json.dumps(preference),),
        )
        conn.execute(
            """
            INSERT INTO app_preferences (
                key, value_json, schema_version, updated_at
            ) VALUES ('display', ?, 1, '2026-07-21T02:00:00+00:00')
            """,
            (json.dumps({"theme": "dark"}),),
        )
        conn.commit()

    target_db = tmp_path / "replayed.db"
    report = replay_archive(
        source_db,
        raw_root,
        target_db,
        as_of=date(2026, 7, 25),
    )

    assert report.success is True, (
        report.blocked_domains,
        report.source_coverage,
        report.target_coverage,
    )
    assert report.schema_version == required_schema_version()
    assert report.seed_capture_id == seed.id
    assert report.captures_replayed == 1
    assert report.local_events_replayed == 1
    assert report.analysis_rebuilt is True
    assert all(comparison.content_match for comparison in report.table_comparisons)
    assert all(comparison.matched for comparison in report.aggregate_comparisons)
    with sqlite3.connect(target_db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM activities").fetchone() == (1,)
        assert conn.execute("SELECT COUNT(*) FROM activity_records").fetchone() == (1,)
        assert conn.execute(
            "SELECT resting_hr, steps FROM daily_wellness WHERE date = '2026-07-21'"
        ).fetchone() == (50, 8000)
        assert conn.execute(
            "SELECT json_extract(value_json, '$.theme') "
            "FROM app_preferences WHERE key = 'display'"
        ).fetchone() == ("dark",)
        assert conn.execute("SELECT COUNT(*) FROM activity_analysis").fetchone() == (1,)


def test_replay_preserves_empty_laps_as_not_provided(tmp_path: Path) -> None:
    from opentrainer.sync.backfill_streams import (  # noqa: PLC0415
        fetch_and_store_activity_component,
    )

    source_db, raw_root = _database(tmp_path)
    with sqlite3.connect(source_db) as conn:
        conn.execute(
            """
            INSERT INTO activities (id, source, source_activity_id, start_time, sport,
                duration_s, distance_m)
            VALUES (1, 'garmin', 101, '2026-07-20T00:00:00+00:00', 'running', 1800, 5000)
            """
        )
    capture_legacy_db_seed(
        source_db,
        raw_root,
        captured_at="2026-07-21T00:00:00+00:00",
    )

    class EmptyLapsAPI:
        @staticmethod
        def get_activity_typed_splits(_garmin_activity_id: int) -> dict[str, list]:
            return {"splits": []}

    with sqlite3.connect(source_db) as conn:
        result = fetch_and_store_activity_component(
            conn,
            EmptyLapsAPI(),
            1,
            101,
            "laps",
            raw_dir=raw_root,
        )
        assert int(result) == 0
        assert conn.execute(
            "SELECT state FROM activity_data_coverage "
            "WHERE activity_id = 1 AND domain = 'laps'"
        ).fetchone() == ("not_provided",)

    target_db = tmp_path / "replayed-empty-laps.db"
    report = replay_archive(
        source_db,
        raw_root,
        target_db,
        as_of=date(2026, 7, 25),
    )

    assert report.success is True, (
        report.blocked_domains,
        report.source_coverage,
        report.target_coverage,
    )
    with sqlite3.connect(target_db) as conn:
        assert conn.execute(
            """
            SELECT state, item_count, archive_capture_id IS NOT NULL
            FROM activity_data_coverage
            WHERE activity_id = 1 AND domain = 'laps'
            """
        ).fetchone() == ("not_provided", 0, 1)


def test_replay_rebuilds_post_seed_cycling_derived_projections(
    tmp_path: Path,
) -> None:
    from opentrainer.sync.backfill_ftp import recompute_one  # noqa: PLC0415
    from opentrainer.sync.backfill_streams import (  # noqa: PLC0415
        fetch_and_store_activity_component,
    )

    source_db, raw_root = _database(tmp_path)
    with sqlite3.connect(source_db) as conn:
        conn.execute(
            """
            INSERT INTO activities (id, source, source_activity_id, start_time, sport,
                duration_s, distance_m)
            VALUES (1, 'garmin', 101, '2026-07-20T00:00:00+00:00', 'indoor_cycling', 1200, 10000)
            """
        )
        conn.execute(
            """
            INSERT INTO lt_estimates (date, method, sport, lthr_bpm)
            VALUES ('2026-07-19', 'garmin', 'running', 170)
            """
        )
    capture_legacy_db_seed(
        source_db,
        raw_root,
        captured_at="2026-07-21T00:00:00+00:00",
    )

    class PowerStreamsAPI:
        @staticmethod
        def get_activity_streams(_garmin_activity_id: int) -> dict[str, Any]:
            base_ms = 1_774_128_000_000
            rows = []
            for index in range(1200):
                hr = (155, 160, 165, 170)[index % 4]
                rows.append(
                    {
                        "metrics": [
                            base_ms + index * 1000,
                            hr,
                            150 + (hr - 155) * 4,
                        ]
                    }
                )
            return {
                "metricDescriptors": [
                    {"key": "directTimestamp", "metricsIndex": 0},
                    {"key": "directHeartRate", "metricsIndex": 1},
                    {"key": "directPower", "metricsIndex": 2},
                ],
                "activityDetailMetrics": rows,
            }

    with sqlite3.connect(source_db) as conn:
        result = fetch_and_store_activity_component(
            conn,
            PowerStreamsAPI(),
            1,
            101,
            "records",
            raw_dir=raw_root,
        )
        assert int(result) == 1200
        recompute_one(conn, 1)
        conn.commit()
        source_metrics = conn.execute(
            """
            SELECT np_power_w, intensity_factor, tss, ftp_at_activity
            FROM activities WHERE id = 1
            """
        ).fetchone()
        source_estimates = conn.execute(
            """
            SELECT COUNT(*) FROM lt_estimates
            WHERE method IN ('friel_tt', 'hr_deflection')
            """
        ).fetchone()

    assert source_metrics is not None
    assert all(value is not None for value in source_metrics)
    assert source_estimates == (2,)

    target_db = tmp_path / "replayed-cycling-derived.db"
    report = replay_archive(
        source_db,
        raw_root,
        target_db,
        as_of=date(2026, 7, 25),
    )

    assert report.success is True, report.blocked_domains
    assert all(comparison.content_match for comparison in report.table_comparisons)
    with sqlite3.connect(target_db) as conn:
        assert conn.execute(
            """
            SELECT np_power_w, intensity_factor, tss, ftp_at_activity
            FROM activities WHERE id = 1
            """
        ).fetchone() == source_metrics
        assert conn.execute(
            """
            SELECT COUNT(*) FROM lt_estimates
            WHERE method IN ('friel_tt', 'hr_deflection')
            """
        ).fetchone() == (2,)


def test_replay_blocks_when_cycling_derived_projection_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from opentrainer.sync import backfill_ftp  # noqa: PLC0415

    source_db, raw_root = _database(tmp_path)
    with sqlite3.connect(source_db) as conn:
        conn.execute(
            """
            INSERT INTO activities (id, source, source_activity_id, start_time, sport, duration_s)
            VALUES (1, 'garmin', 101, '2026-07-20T00:00:00+00:00', 'indoor_cycling', 1200)
            """
        )
        conn.execute(
            """
            INSERT INTO activity_records (
                activity_id, timestamp, hr, power_w
            ) VALUES (
                1, '2026-07-20T00:00:01+00:00', 160, 200
            )
            """
        )
    capture_legacy_db_seed(
        source_db,
        raw_root,
        captured_at="2026-07-21T00:00:00+00:00",
    )

    def fail_projection(
        _conn: sqlite3.Connection,
        _db_id: int,
        _start_time: str,
        _duration_s: float,
    ) -> None:
        raise RuntimeError("synthetic cycling projection failure")

    monkeypatch.setattr(backfill_ftp, "_store_proxy", fail_projection)
    report = replay_archive(
        source_db,
        raw_root,
        tmp_path / "blocked-cycling-derived.db",
        as_of=date(2026, 7, 25),
    )

    assert report.success is False
    assert "cycling_derived:RuntimeError" in report.blocked_domains


def test_replay_refuses_target_inside_raw_archive_without_creating_it(
    tmp_path: Path,
) -> None:
    source_db, raw_root = _database(tmp_path)
    target_db = raw_root / "unsafe-replay.db"

    with pytest.raises(ValueError, match="inside the raw archive"):
        replay_archive(source_db, raw_root, target_db)

    assert not target_db.exists()


def test_replay_refuses_symbolic_link_target(
    tmp_path: Path,
) -> None:
    source_db, raw_root = _database(tmp_path)
    actual_target = tmp_path / "actual-target.db"
    target_link = tmp_path / "target-link.db"
    target_link.symlink_to(actual_target)

    with pytest.raises(ValueError, match="symbolic link"):
        replay_archive(source_db, raw_root, target_link)

    assert not actual_target.exists()


def test_replay_from_original_json_captures_without_seed(tmp_path: Path) -> None:
    source_db, raw_root = _database(tmp_path)
    payloads: list[tuple[str, str, Any]] = [
        (
            "activities",
            "activity-101:2026-07-20",
            {
                "activityId": 101,
                "activityTypeDTO": {"typeKey": "running"},
                "summaryDTO": {
                    "startTimeGMT": "2026-07-20T00:00:00",
                    "duration": 1800,
                    "distance": 5000,
                    "averageHR": 140,
                },
            },
        ),
        (
            "hrv",
            "hrv:2026-07-20",
            {
                "hrvSummary": {
                    "calendarDate": "2026-07-20",
                    "status": "BALANCED",
                    "weeklyAvg": 52,
                    "lastNightAvg": 50,
                }
            },
        ),
        (
            "training_status",
            "training_status:2026-07-20",
            {
                "calendarDate": "2026-07-20",
                "trainingStatus": "PRODUCTIVE",
                "acuteLoad": 400,
                "chronicLoad": 380,
            },
        ),
        (
            "intraday_hr",
            "intraday_hr:2026-07-20",
            {"heartRateValues": [["2026-07-20T01:00:00Z", 60]]},
        ),
        (
            "intraday_stress",
            "intraday_stress:2026-07-20",
            {"stressValuesArray": [["2026-07-20T01:00:00Z", 20]]},
        ),
        (
            "intraday_spo2",
            "intraday_spo2:2026-07-20",
            {"spO2HourlyAverages": [["2026-07-20T01:00:00Z", 97]]},
        ),
        (
            "activity_zones",
            "hr-zones-101:2026-07-20",
            [
                {
                    "zoneNumber": 1,
                    "secsInZone": 300,
                    "zoneLowBoundary": 100,
                    "zoneHighBoundary": 120,
                }
            ],
        ),
    ]
    captures = {}
    with sqlite3.connect(source_db) as conn:
        repository = ArchiveRepository(conn, raw_root)
        for index, (domain, source_key, payload) in enumerate(payloads):
            capture = repository.capture_json(
                payload,
                domain=domain,
                source="garmin_api",
                source_key=source_key,
                captured_at=f"2026-07-20T00:00:0{index}+00:00",
                parser_name=domain,
                parser_version="1",
            )
            repository.mark_parsed(capture.id)
            captures[domain] = capture

        canonical_activity = json.loads(captures["activities"].path.read_text(encoding="utf-8"))
        upsert_row(
            conn,
            "activities",
            parse_api_activity(canonical_activity),
            ["source", "source_activity_id"],
            Source.API,
            replace_source=True,
        )
        upsert_row(
            conn,
            "hrv_nightly",
            parse_hrv_nightly(payloads[1][2]),
            ["date"],
            Source.API,
            replace_source=True,
        )
        upsert_row(
            conn,
            "training_status_daily",
            parse_training_status(payloads[2][2]),
            ["date"],
            Source.API,
            replace_source=True,
        )
        for timestamp, value in extract_hr_values(payloads[3][2]):
            conn.execute(
                "INSERT INTO intraday_hr (timestamp, hr) VALUES (?, ?)",
                (timestamp, value),
            )
        for timestamp, value in extract_stress_values(payloads[4][2]):
            conn.execute(
                "INSERT INTO intraday_stress (timestamp, stress_score) VALUES (?, ?)",
                (timestamp, value),
            )
        for timestamp, value in extract_spo2_values(payloads[5][2]):
            conn.execute(
                "INSERT INTO intraday_spo2 (timestamp, spo2_pct) VALUES (?, ?)",
                (timestamp, value),
            )
        activity_id = conn.execute(
            "SELECT id FROM activities WHERE source_activity_id = '101'"
        ).fetchone()[0]
        for zone in parse_api_zones(payloads[6][2]):
            conn.execute(
                "INSERT INTO activity_zones "
                "(activity_id, zone_type, zone_index, time_s, low_bound, high_bound) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    activity_id,
                    zone["zone_type"],
                    zone["zone_index"],
                    zone["time_s"],
                    zone["low_bound"],
                    zone["high_bound"],
                ),
            )
        conn.commit()

    report = replay_archive(
        source_db,
        raw_root,
        tmp_path / "capture-only.db",
        as_of=date(2026, 7, 25),
    )
    assert report.success is True, (
        report.blocked_domains,
        report.source_coverage,
        report.target_coverage,
    )
    assert report.captures_replayed == len(payloads)
    assert all(comparison.content_match for comparison in report.table_comparisons)


def test_sleep_capture_replay_preserves_fit_owned_duration(tmp_path: Path) -> None:
    source_db, raw_root = _database(tmp_path)
    with sqlite3.connect(source_db) as conn:
        conn.execute(
            "INSERT INTO daily_wellness "
            "(date, sleep_duration_s, sleep_deep_s) VALUES (?, ?, ?)",
            ("2026-07-20", 25_200.0, 5_400.0),
        )
        conn.commit()
    capture_legacy_db_seed(
        source_db,
        raw_root,
        captured_at="2026-07-20T01:00:00+00:00",
    )

    payload = {
        "dailySleepDTO": {
            "calendarDate": "2026-07-20",
            "sleepTimeSeconds": 18_000,
            "deepSleepSeconds": 1_800,
            "averageSpO2Value": 95,
            "sleepScores": {"overall": {"value": 84}},
        }
    }
    with sqlite3.connect(source_db) as conn:
        repository = ArchiveRepository(conn, raw_root)
        capture = repository.capture_json(
            payload,
            domain="sleep",
            source="garmin_api",
            source_key="sleep:2026-07-20",
            captured_at="2026-07-20T02:00:00+00:00",
            parser_name="sleep",
            parser_version="1",
            coverage_start="2026-07-20",
            coverage_end="2026-07-20",
        )
        outcome = repository.project_capture(
            capture,
            lambda _capture: project_sleep_payload(conn, payload),
            raise_on_error=True,
        )
        conn.commit()
        assert outcome.status == "parsed"

    target_db = tmp_path / "sleep-replay.db"
    report = replay_archive(
        source_db,
        raw_root,
        target_db,
        as_of=date(2026, 7, 25),
    )

    assert report.success is True, report.blocked_domains
    with sqlite3.connect(target_db) as conn:
        assert conn.execute(
            "SELECT sleep_score, sleep_avg_spo2, sleep_duration_s, sleep_deep_s "
            "FROM daily_wellness WHERE date = '2026-07-20'"
        ).fetchone() == (84, 95.0, 25_200.0, 5_400.0)


def test_empty_training_status_capture_replays_as_no_data(tmp_path: Path) -> None:
    source_db, raw_root = _database(tmp_path)
    payload = {
        "mostRecentTrainingStatus": None,
        "mostRecentVO2Max": None,
        "mostRecentTrainingLoadBalance": None,
        "heatAltitudeAcclimationDTO": None,
    }
    with sqlite3.connect(source_db) as conn:
        repository = ArchiveRepository(conn, raw_root)
        capture = repository.capture_json(
            payload,
            domain="training_status",
            source="garmin_api",
            source_key="training_status:2026-07-31",
            captured_at="2026-07-31T00:00:00+00:00",
            parser_name="training_status",
            parser_version="1",
            coverage_start="2026-07-31",
            coverage_end="2026-07-31",
        )
        repository.mark_parsed(capture.id)
        conn.commit()

    target_db = tmp_path / "empty-training-status-replay.db"
    report = replay_archive(
        source_db,
        raw_root,
        target_db,
        as_of=date(2026, 7, 31),
    )

    assert report.success is True, report.blocked_domains
    assert report.captures_replayed == 1
    with sqlite3.connect(target_db) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM training_status_daily"
        ).fetchone() == (0,)


@pytest.mark.parametrize(
    ("file_format", "payload", "expected_source"),
    [
        ("gpx", MANUAL_GPX, "manual_gpx"),
        ("tcx", MANUAL_TCX, "manual_tcx"),
    ],
)
def test_replay_projects_manual_xml_imports_with_fill_only_provenance(
    tmp_path: Path,
    file_format: str,
    payload: bytes,
    expected_source: str,
) -> None:
    source_db, raw_root = _database(tmp_path)
    source_config = _config(tmp_path, source_db, raw_root)
    imported = import_upload(source_config, file_format, payload)
    assert imported["status"] == "imported"

    target_db = tmp_path / f"replayed-{file_format}.db"
    report = replay_archive(
        source_db,
        raw_root,
        target_db,
        source_config=source_config,
        as_of=date(2026, 7, 25),
    )

    assert report.success is True, (
        report.blocked_domains,
        report.source_coverage,
        report.target_coverage,
    )
    assert report.captures_replayed == 1
    with sqlite3.connect(target_db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM activities").fetchone() == (1,)
        assert conn.execute("SELECT COUNT(*) FROM activity_records").fetchone() == (2,)
        coverage = conn.execute(
            "SELECT source, archive_capture_id FROM activity_data_coverage "
            "WHERE domain = 'records'"
        ).fetchone()
        assert coverage is not None
        assert coverage[0] == expected_source
        assert coverage[1] is not None


def test_replay_preserves_manual_fit_capture_provenance(
    tmp_path: Path,
    synthetic_fit_file: Path,
) -> None:
    source_db, raw_root = _database(tmp_path)
    source_config = _config(tmp_path, source_db, raw_root)
    imported = import_upload(source_config, "fit", synthetic_fit_file.read_bytes())
    assert imported["status"] == "imported"

    target_db = tmp_path / "replayed-manual-fit.db"
    report = replay_archive(
        source_db,
        raw_root,
        target_db,
        source_config=source_config,
        as_of=date(2026, 7, 25),
    )

    assert report.success is True, (
        report.blocked_domains,
        report.source_coverage,
        report.target_coverage,
    )
    with sqlite3.connect(target_db) as conn:
        rows = conn.execute(
            "SELECT source, archive_capture_id FROM activity_data_coverage "
            "WHERE domain IN ('records', 'laps') ORDER BY domain"
        ).fetchall()
    assert rows
    assert all(source == "manual_fit" for source, _capture_id in rows)
    assert all(capture_id is not None for _source, capture_id in rows)


def test_replay_without_evidence_is_fail_closed(tmp_path: Path) -> None:
    source_db, raw_root = _database(tmp_path)
    with sqlite3.connect(source_db) as conn:
        conn.execute(
            "INSERT INTO activities (source, source_activity_id, start_time, sport)"
            "VALUES ('garmin', 99, '2026-07-20T00:00:00+00:00', 'running')"
        )

    report = replay_archive(
        source_db,
        raw_root,
        tmp_path / "blocked.db",
        as_of=date(2026, 7, 25),
    )
    assert report.success is False
    assert "activities" in report.blocked_domains


def test_replay_applies_subjective_activity_update_event(tmp_path: Path) -> None:
    source_db, raw_root = _database(tmp_path)
    with sqlite3.connect(source_db) as conn:
        conn.execute(
            """
            INSERT INTO activities (id, source, source_activity_id, start_time, sport)
            VALUES (1, 'garmin', 99, '2026-07-20T00:00:00+00:00', 'running')
            """
        )
        conn.commit()
    capture_legacy_db_seed(
        source_db,
        raw_root,
        captured_at="2026-07-20T01:00:00+00:00",
    )
    with sqlite3.connect(source_db) as conn:
        conn.execute("UPDATE activities SET rpe = 8, feeling = 2 WHERE id = 1")
        record_local_event(
            conn,
            aggregate_type="activity",
            aggregate_key="1",
            event_type="activity.subjective.updated",
            projection_table="activities",
            projection_key={"id": 1},
            projection_values={"rpe": 8, "feeling": 2},
            projection_operation="update",
            occurred_at="2026-07-20T02:00:00+00:00",
        )
        conn.commit()

    target = tmp_path / "subjective-replay.db"
    report = replay_archive(
        source_db,
        raw_root,
        target,
        as_of=date(2026, 7, 25),
    )

    assert report.success is True
    assert report.local_events_replayed == 1
    with sqlite3.connect(target) as conn:
        assert conn.execute(
            "SELECT rpe, feeling FROM activities WHERE id = 1"
        ).fetchone() == (8, 2)


def test_replay_blocks_unsupported_capture_and_local_event(tmp_path: Path) -> None:
    source_db, raw_root = _database(tmp_path)
    with sqlite3.connect(source_db) as conn:
        repository = ArchiveRepository(conn, raw_root)
        capture = repository.capture_json(
            {"unknown": True},
            domain="future_domain",
            source="garmin_api",
            source_key="future:1",
            captured_at="2026-07-20T00:00:00+00:00",
            parser_name="future",
            parser_version="1",
        )
        repository.mark_parsed(capture.id)
        conn.execute(
            """
            INSERT INTO local_events (
                event_key, aggregate_type, aggregate_key, event_type,
                occurred_at, recorded_at, payload_json
            ) VALUES (
                'future-event', 'future', 'future:1', 'future.changed',
                '2026-07-20T00:00:00+00:00',
                '2026-07-20T00:00:01+00:00', '{}'
            )
            """
        )
        conn.commit()

    target = tmp_path / "unsupported.db"
    report = replay_archive(
        source_db,
        raw_root,
        target,
        as_of=date(2026, 7, 25),
    )
    assert report.success is False
    assert {"capture:future_domain", "local_event:future.changed"} <= set(
        report.blocked_domains
    )
    assert report.as_json_data()["target_db"] == str(target)

    with pytest.raises(ReplayBlocked):
        replay_archive(
            source_db,
            raw_root,
            tmp_path / "unsupported-raise.db",
            as_of=date(2026, 7, 25),
            raise_on_blocked=True,
        )
    with pytest.raises(ValueError):
        ProjectionRegistry().register(" ", lambda _conn, _capture: None)
