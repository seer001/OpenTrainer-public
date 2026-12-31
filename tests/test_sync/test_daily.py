import json
import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from opentrainer.analysis.constants import CURRENT_ALGORITHM_VERSION
from opentrainer.analysis.rebuild import run_rebuild
from opentrainer.db.analysis_snapshots import snapshot_freshness
from opentrainer.db.migrate import apply_migrations
from opentrainer.sync import daily as daily_module
from opentrainer.sync.daily import (
    default_daily_sync_since,
    earliest_unfetched_day,
    run_daily_sync,
)


def make_api_mock():
    api = MagicMock()
    api.get_activities_since.return_value = iter([
        {"activityId": 100, "startTimeGMT": "2026-05-01T06:00:00",
         "activityType": {"typeKey": "running"}, "distance": 5000.0,
         "duration": 1500.0, "averageHR": 145},
    ])
    api.get_activity_details.return_value = {
        "activityId": 100, "startTimeGMT": "2026-05-01T06:00:00",
        "activityType": {"typeKey": "running"}, "distance": 5000.0,
        "duration": 1500.0, "averageHR": 145, "vO2MaxValue": 50.0,
    }
    api.get_daily_wellness.return_value = {
        "calendarDate": "2026-05-01", "restingHeartRate": 47, "totalSteps": 11000,
    }
    api.get_sleep.return_value = None
    api.get_hrv.return_value = {
        "calendarDate": "2026-05-01", "status": "BALANCED", "weeklyAvg": 60.0,
        "lastNightAvg": 62.0, "lastNight5MinHigh": 80.0,
    }
    api.get_training_status.return_value = {
        "calendarDate": "2026-05-01", "trainingStatus": "MAINTAINING",
        "vO2MaxRunning": 50.0,
    }
    api.get_intraday_hr.return_value = {
        "heartRateValues": [["2026-05-01T12:00:00Z", 70]],
    }
    api.get_intraday_stress.return_value = {
        "stressValuesArray": [["2026-05-01T12:00:00Z", 25]],
    }
    api.get_intraday_spo2.return_value = {
        "spo2HourlyAverages": [["2026-05-01T03:00:00Z", 96]],
    }
    api.get_personal_records.return_value = []
    api.get_badges.return_value = []
    api.get_lactate_threshold_range.return_value = None
    api.get_lactate_threshold_latest.return_value = None
    api.get_activity_hr_zones.return_value = [
        {"zoneNumber": 1, "secsInZone": 600, "zoneLowBoundary": 97},
        {"zoneNumber": 2, "secsInZone": 800, "zoneLowBoundary": 116},
    ]
    api.get_activity_streams.return_value = {
        "metricDescriptors": [
            {"key": "directTimestamp", "metricsIndex": 0},
            {"key": "directHeartRate", "metricsIndex": 1},
        ],
        "activityDetailMetrics": [
            {"metrics": [1_700_000_000_000, 150]},
            {"metrics": [1_700_000_001_000, 151]},
        ],
    }
    api.get_activity_typed_splits.return_value = {
        "splits": [{"distance": 5000, "duration": 1500, "averageHR": 145}],
    }
    return api


def test_personal_record_epoch_seconds_supports_pre_2001_dates():
    assert daily_module._normalize_pr_achieved_at(788_918_400) == (
        "1995-01-01T00:00:00+00:00"
    )


def test_daily_domain_adapter_and_selection_validate_boundaries():
    class LegacyAdapter:
        pass

    filtered_sleep = daily_module._DomainFilteredAPI(
        LegacyAdapter(),
        frozenset({"sleep"}),
    )
    assert filtered_sleep.get_sleep(date(2026, 5, 1)) is None

    filtered_hrv = daily_module._DomainFilteredAPI(
        LegacyAdapter(),
        frozenset({"hrv"}),
    )
    with pytest.raises(AttributeError):
        filtered_hrv.get_hrv(date(2026, 5, 1))

    with pytest.raises(ValueError, match="unknown daily sync domain"):
        daily_module._selected_domains({"unknown"})
    with pytest.raises(ValueError, match="at least one"):
        daily_module._selected_domains(set())


def test_daily_sync_helpers_handle_missing_and_legacy_history(tmp_path: Path):
    missing_db = tmp_path / "missing.db"
    assert default_daily_sync_since(
        missing_db,
        backfill_since=date(2026, 1, 1),
        overlap_days=1,
    ) == date(2026, 1, 1)

    empty_db = tmp_path / "empty.db"
    empty_db.touch()
    assert default_daily_sync_since(
        empty_db,
        backfill_since=date(2026, 1, 1),
        overlap_days=1,
    ) == date(2026, 1, 1)

    with pytest.raises(ValueError, match="non-negative"):
        default_daily_sync_since(
            missing_db,
            backfill_since=date(2026, 1, 1),
            overlap_days=-1,
        )
    with pytest.raises(ValueError, match="must not be after"):
        daily_module.durable_daily_job_items(
            date(2026, 5, 2),
            date(2026, 5, 1),
        )


def test_daily_sync_history_tolerates_corrupt_legacy_fields(tmp_path: Path):
    db = tmp_path / "history.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            """
            INSERT INTO sync_runs (
                started_at, ended_at, mode, status, items_synced, notes
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            ("invalid-date", None, "api", "partial", 2, "legacy free-form note"),
        )

    assert default_daily_sync_since(
        db,
        backfill_since=date(2026, 1, 1),
        overlap_days=1,
    ) == date(2026, 1, 1)
    assert daily_module.get_latest_api_sync_run(db) == {
        "status": "partial",
        "items": 2,
        "error": None,
        "notes": [],
        "data_changed": False,
    }


def test_daily_sync_issues_bound_diagnostics(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(daily_module, "_MAX_RECORDED_ERRORS", 1)
    issues = daily_module._SyncIssues()

    issues.add("hrv", RuntimeError("first"))
    issues.add("sleep", RuntimeError("second"))

    assert issues.notes() == [
        {"type": "error", "endpoint": "hrv", "error": "first"},
        {"type": "error_summary", "omitted": 1},
    ]


@pytest.mark.parametrize(
    ("value", "message"),
    [
        (None, "no achieved timestamp"),
        (True, "no achieved timestamp"),
        (float("inf"), "must be finite"),
        ("", "no achieved timestamp"),
        ("not-a-timestamp", "not ISO-8601"),
    ],
)
def test_personal_record_timestamp_rejects_invalid_values(value, message):
    with pytest.raises(ValueError, match=message):
        daily_module._normalize_pr_achieved_at(value)


def test_personal_record_and_badge_projectors_validate_payload_shape():
    with sqlite3.connect(":memory:") as conn:
        with pytest.raises(ValueError, match="must be a list"):
            daily_module.project_personal_records_payload(conn, {})
        with pytest.raises(ValueError, match="entry must be an object"):
            daily_module.project_personal_records_payload(conn, [1])
        with pytest.raises(ValueError, match="must be a list"):
            daily_module.project_badges_payload(conn, {})
        with pytest.raises(ValueError, match="entry must be an object"):
            daily_module.project_badges_payload(conn, [1])


def test_run_daily_sync_writes_all_tables(tmp_path: Path):
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)

    api = make_api_mock()
    items = run_daily_sync(
        db_path=db, raw_dir=raw_dir, api=api,
        since=date(2026, 5, 1), through=date(2026, 5, 1),
    )

    assert items > 0
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM activities WHERE source_activity_id='100'"
        ).fetchone()[0] == 1
        assert conn.execute(
            "SELECT resting_hr FROM daily_wellness WHERE date='2026-05-01'"
        ).fetchone()[0] == 47
        assert conn.execute(
            "SELECT status FROM hrv_nightly WHERE date='2026-05-01'"
        ).fetchone()[0] == "BALANCED"
        assert conn.execute(
            "SELECT training_status FROM training_status_daily WHERE date='2026-05-01'"
        ).fetchone()[0] == "MAINTAINING"
        assert conn.execute(
            "SELECT hr FROM intraday_hr WHERE timestamp='2026-05-01T12:00:00Z'"
        ).fetchone()[0] == 70
        assert conn.execute(
            "SELECT COUNT(*) FROM activity_zones WHERE zone_type='hr'"
        ).fetchone()[0] == 2


def test_daily_external_payloads_finish_capture_lifecycle(tmp_path: Path):
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)

    run_daily_sync(
        db_path=db,
        raw_dir=raw_dir,
        api=make_api_mock(),
        since=date(2026, 5, 1),
        through=date(2026, 5, 1),
    )

    with sqlite3.connect(db) as conn:
        states = conn.execute(
            "SELECT domain, parse_status FROM archive_captures "
            "WHERE source = 'garmin_api'"
        ).fetchall()
    assert states
    assert not [domain for domain, state in states if state == "stored"]
    assert {
        "activities",
        "daily_wellness",
        "sleep",
        "hrv",
        "training_status",
        "intraday_hr",
        "intraday_stress",
        "intraday_spo2",
    } <= {domain for domain, state in states if state == "parsed"}


def test_training_status_empty_envelope_is_successful_no_data(tmp_path: Path):
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)
    api = make_api_mock()
    api.get_training_status.return_value = {
        "mostRecentTrainingStatus": None,
        "mostRecentVO2Max": None,
        "mostRecentTrainingLoadBalance": None,
        "heatAltitudeAcclimationDTO": None,
    }

    result = run_daily_sync(
        db_path=db,
        raw_dir=raw_dir,
        api=api,
        since=date(2026, 5, 1),
        through=date(2026, 5, 1),
        domains={"training_status"},
    )

    assert result.status == "success"
    assert int(result) == 0
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM training_status_daily"
        ).fetchone() == (0,)
        assert conn.execute(
            "SELECT parse_status, parse_error FROM archive_captures "
            "WHERE domain = 'training_status'"
        ).fetchone() == ("parsed", None)


def test_training_status_value_without_date_still_fails_closed(tmp_path: Path):
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)
    api = make_api_mock()
    api.get_training_status.return_value = {"vO2MaxRunning": 51.0}

    result = run_daily_sync(
        db_path=db,
        raw_dir=raw_dir,
        api=api,
        since=date(2026, 5, 1),
        through=date(2026, 5, 1),
        domains={"training_status"},
    )

    assert result.status == "partial"
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM training_status_daily"
        ).fetchone() == (0,)
        assert conn.execute(
            "SELECT parse_status, parse_error FROM archive_captures "
            "WHERE domain = 'training_status'"
        ).fetchone() == (
            "failed",
            "training_status payload is missing date",
        )


def test_daily_parse_failure_marks_capture_failed_and_preserves_bytes(tmp_path: Path):
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)
    api = make_api_mock()
    api.get_hrv.return_value = ["not", "an", "object"]

    result = run_daily_sync(
        db_path=db,
        raw_dir=raw_dir,
        api=api,
        since=date(2026, 5, 1),
        through=date(2026, 5, 1),
        domains={"hrv"},
    )

    assert result.status == "partial"
    with sqlite3.connect(db) as conn:
        capture = conn.execute(
            """
            SELECT c.parse_status, c.parse_error, b.relative_path
            FROM archive_captures c
            JOIN archive_blobs b ON b.sha256 = c.blob_sha256
            WHERE c.domain = 'hrv'
            """
        ).fetchone()
        assert conn.execute("SELECT COUNT(*) FROM hrv_nightly").fetchone() == (0,)
    assert capture is not None
    assert capture[0] == "failed"
    assert "JSON object" in capture[1]
    assert (raw_dir / capture[2]).read_text(encoding="utf-8") == (
        '[\n  "not",\n  "an",\n  "object"\n]'
    )


def test_run_daily_sync_domain_subset_calls_only_selected_endpoint(tmp_path: Path):
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)
    api = make_api_mock()

    result = run_daily_sync(
        db_path=db,
        raw_dir=raw_dir,
        api=api,
        since=date(2026, 5, 1),
        through=date(2026, 5, 1),
        domains={"hrv"},
    )

    assert result.status == "success"
    api.get_hrv.assert_called_once_with(date(2026, 5, 1))
    api.get_activities_since.assert_not_called()
    api.get_daily_wellness.assert_not_called()
    api.get_training_status.assert_not_called()
    api.get_intraday_hr.assert_not_called()
    api.get_intraday_stress.assert_not_called()
    api.get_intraday_spo2.assert_not_called()
    api.get_personal_records.assert_not_called()
    api.get_badges.assert_not_called()
    api.get_lactate_threshold_range.assert_not_called()
    api.get_lactate_threshold_latest.assert_not_called()
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT status FROM hrv_nightly WHERE date = '2026-05-01'"
        ).fetchone() == ("BALANCED",)
        assert conn.execute("SELECT COUNT(*) FROM daily_wellness").fetchone() == (0,)


def test_run_daily_sync_skips_zone_fetch_when_present(tmp_path: Path):
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)

    run_daily_sync(db_path=db, raw_dir=raw_dir, api=make_api_mock(),
                   since=date(2026, 5, 1), through=date(2026, 5, 1))
    api2 = make_api_mock()
    run_daily_sync(db_path=db, raw_dir=raw_dir, api=api2,
                   since=date(2026, 5, 1), through=date(2026, 5, 1))

    api2.get_activity_hr_zones.assert_not_called()
    with sqlite3.connect(db) as conn:
        n = conn.execute("SELECT COUNT(*) FROM activity_zones").fetchone()[0]
    assert n == 2  # still one set, not duplicated


def test_run_daily_sync_fetches_streams_for_new_activity(tmp_path: Path):
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)

    api = make_api_mock()
    run_daily_sync(db_path=db, raw_dir=raw_dir, api=api,
                   since=date(2026, 5, 1), through=date(2026, 5, 1))

    with sqlite3.connect(db) as conn:
        recs = conn.execute("SELECT COUNT(*) FROM activity_records").fetchone()[0]
        laps = conn.execute("SELECT COUNT(*) FROM activity_laps").fetchone()[0]
        zones = conn.execute("SELECT COUNT(*) FROM activity_zones").fetchone()[0]
    assert recs == 2          # per-second streams stored
    assert laps == 1
    assert zones == 2         # zones from the zones block survived the stream write
    # zones already stored by the zones block → stream path must not re-fetch them
    assert api.get_activity_hr_zones.call_count == 1


def test_run_daily_sync_skips_stream_fetch_when_present(tmp_path: Path):
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)

    run_daily_sync(db_path=db, raw_dir=raw_dir, api=make_api_mock(),
                   since=date(2026, 5, 1), through=date(2026, 5, 1))
    api2 = make_api_mock()
    run_daily_sync(db_path=db, raw_dir=raw_dir, api=api2,
                   since=date(2026, 5, 1), through=date(2026, 5, 1))

    api2.get_activity_streams.assert_not_called()
    with sqlite3.connect(db) as conn:
        recs = conn.execute("SELECT COUNT(*) FROM activity_records").fetchone()[0]
    assert recs == 2  # not duplicated


def test_run_daily_sync_idempotent(tmp_path: Path):
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)

    api1 = make_api_mock()
    run_daily_sync(db_path=db, raw_dir=raw_dir, api=api1,
                   since=date(2026, 5, 1), through=date(2026, 5, 1))
    api2 = make_api_mock()
    run_daily_sync(db_path=db, raw_dir=raw_dir, api=api2,
                   since=date(2026, 5, 1), through=date(2026, 5, 1))

    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM daily_wellness").fetchone()[0] == 1


def test_run_daily_sync_changed_source_value_invalidates_analysis(tmp_path: Path):
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)
    run_daily_sync(
        db_path=db,
        raw_dir=raw_dir,
        api=make_api_mock(),
        since=date(2026, 5, 1),
        through=date(2026, 5, 1),
    )
    from opentrainer.config import load_config

    config_file = tmp_path / "config.toml"
    config_file.write_text(
        f"""
[paths]
data_dir = "{tmp_path.as_posix()}"
db_path = "{db.as_posix()}"
raw_dir = "{raw_dir.as_posix()}"
log_dir = "{(tmp_path / 'logs').as_posix()}"
[garmin]
email = "user@example.com"
[sync]
backfill_since = "2026-01-01"
daily_overlap_days = 1
[fit]
mount_candidates = []
"""
    )
    cfg = load_config(config_file)
    run_rebuild(cfg, as_of=date(2026, 5, 1))

    changed_api = make_api_mock()
    changed_api.get_daily_wellness.return_value["restingHeartRate"] = 49
    run_daily_sync(
        db_path=db,
        raw_dir=raw_dir,
        api=changed_api,
        since=date(2026, 5, 1),
        through=date(2026, 5, 1),
    )

    with sqlite3.connect(db) as conn:
        resting_hr = conn.execute(
            "SELECT resting_hr FROM daily_wellness WHERE date = '2026-05-01'"
        ).fetchone()[0]
        freshness = snapshot_freshness(
            conn,
            algorithm_version=CURRENT_ALGORITHM_VERSION,
            to_date=date(2026, 5, 1),
            include_daily=True,
        )
    assert resting_hr == 49
    assert freshness["status"] == "stale"


def test_run_daily_sync_records_sync_run(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    api = make_api_mock()
    run_daily_sync(db_path=db, raw_dir=tmp_path / "raw", api=api,
                   since=date(2026, 5, 1), through=date(2026, 5, 1))
    with sqlite3.connect(db) as conn:
        rows = conn.execute(
            "SELECT mode, status FROM sync_runs"
        ).fetchall()
        assert ("api", "success") in rows


def test_run_daily_sync_records_notes_when_conflict(tmp_path: Path):
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)
    # Pre-populate with a row whose avg_hr conflicts with the API mock's 145
    with sqlite3.connect(db) as conn:
        conn.execute(
            """
            INSERT INTO activities (source, source_activity_id, start_time, sport, avg_hr,
                fit_file_path)
            VALUES ('garmin', 100, '2026-05-01T06:00:00+00:00', 'running', 199, 'fixture.fit')
            """
        )
    api = make_api_mock()  # detail returns avg_hr=145 — conflicts with 199
    run_daily_sync(
        db_path=db, raw_dir=raw_dir, api=api,
        since=date(2026, 5, 1), through=date(2026, 5, 1),
    )
    with sqlite3.connect(db) as conn:
        notes = conn.execute(
            "SELECT notes FROM sync_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()[0]
        assert notes is not None
        entries = json.loads(notes)
        assert any(
            e.get("table") == "activities" and "avg_hr" in e.get("dropped", [])
            for e in entries
        )


def test_run_daily_sync_skips_activity_with_missing_date(tmp_path: Path):
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)

    api = make_api_mock()
    # Override detail to return payload without startTimeGMT at top level
    api.get_activity_details.return_value = {
        "activityId": 100,
        "activityType": {"typeKey": "running"},
        "distance": 5000.0,
    }
    # Summary still has the date — use it as fallback
    api.get_activities_since.return_value = iter([
        {"activityId": 100, "startTimeGMT": "2026-05-01T06:00:00",
         "activityType": {"typeKey": "running"}, "distance": 5000.0,
         "duration": 1500.0, "averageHR": 145},
    ])

    items = run_daily_sync(
        db_path=db, raw_dir=raw_dir, api=api,
        since=date(2026, 5, 1), through=date(2026, 5, 1),
    )
    # Should not crash; should still write activity using summary's date
    assert items > 0
    with sqlite3.connect(db) as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM activities WHERE source_activity_id='100'"
        ).fetchone()[0]
        assert count == 1


def test_run_daily_sync_activity_fetch_respects_through_date(tmp_path: Path):
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)
    api = make_api_mock()
    api.get_activities_since.return_value = iter(
        [
            {
                "activityId": 101,
                "startTimeGMT": "2026-05-02T06:00:00",
                "activityType": {"typeKey": "running"},
            }
        ]
    )

    run_daily_sync(
        db_path=db,
        raw_dir=raw_dir,
        api=api,
        since=date(2026, 5, 1),
        through=date(2026, 5, 1),
    )

    api.get_activity_details.assert_not_called()
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM activities").fetchone() == (0,)


def test_default_daily_sync_since_uses_backfill_without_success(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)

    assert daily_module.get_latest_api_sync_run(db) is None
    assert default_daily_sync_since(
        db,
        backfill_since=date(2026, 1, 1),
        overlap_days=3,
        today=date(2026, 6, 20),
    ) == date(2026, 1, 1)


def test_default_since_resumes_from_partial_run(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO sync_runs (started_at, ended_at, mode, status, items_synced) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                "2026-07-05T21:00:00+00:00",
                "2026-07-05T21:05:00+00:00",
                "api",
                "success",
                5,
            ),
        )
        conn.execute(
            "INSERT INTO sync_runs (started_at, ended_at, mode, status, items_synced) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                "2026-07-10T21:00:00+00:00",
                "2026-07-10T21:05:00+00:00",
                "api",
                "partial",
                5,
            ),
        )

    # This is about the resume rule, so give the lookback nothing to recover:
    # gap detection is exercised separately and would otherwise reach further
    # back than any resume point and mask what is under test here.
    _wellness_days(db, _window(date(2026, 7, 14)))

    since = default_daily_sync_since(
        db,
        backfill_since=date(2026, 1, 1),
        overlap_days=1,
        today=date(2026, 7, 14),
    )

    assert since >= date(2026, 7, 9)
    assert since != date(2026, 1, 1)


def test_default_since_ignores_failed_runs(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO sync_runs (started_at, ended_at, mode, status, items_synced) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                "2026-07-10T21:00:00+00:00",
                "2026-07-10T21:05:00+00:00",
                "api",
                "failure",
                0,
            ),
        )

    since = default_daily_sync_since(
        db,
        backfill_since=date(2026, 1, 1),
        overlap_days=1,
        today=date(2026, 7, 14),
    )

    assert since == date(2026, 1, 1)


def test_run_daily_sync_records_partial_and_error_summary(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    db = tmp_path / "t.db"
    apply_migrations(db)
    api = make_api_mock()
    api.get_hrv.side_effect = RuntimeError("HRV endpoint unavailable")
    # Exercise the retry-facing exception path without slowing the unit test.
    monkeypatch.setattr(
        daily_module,
        "with_backoff",
        lambda fn, **_kwargs: fn(),
    )

    items = run_daily_sync(
        db_path=db,
        raw_dir=tmp_path / "raw",
        api=api,
        since=date(2026, 5, 1),
        through=date(2026, 5, 1),
    )

    assert items > 0
    with sqlite3.connect(db) as conn:
        status, error, raw_notes = conn.execute(
            "SELECT status, error, notes FROM sync_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
    assert status == "partial"
    assert error is not None and "hrv" in error and "unavailable" in error
    assert any(
        note.get("type") == "error" and note.get("endpoint") == "hrv"
        for note in json.loads(raw_notes)
    )


def test_run_daily_sync_retries_endpoint_exception(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    db = tmp_path / "t.db"
    apply_migrations(db)
    api = make_api_mock()
    hrv_payload = api.get_hrv.return_value
    api.get_hrv.side_effect = [RuntimeError("temporary HRV failure"), hrv_payload]
    monkeypatch.setattr("opentrainer.sync.retry.time.sleep", lambda _delay: None)

    run_daily_sync(
        db_path=db,
        raw_dir=tmp_path / "raw",
        api=api,
        since=date(2026, 5, 1),
        through=date(2026, 5, 1),
    )

    assert api.get_hrv.call_count == 2
    with sqlite3.connect(db) as conn:
        status = conn.execute(
            "SELECT status FROM sync_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()[0]
        hrv_count = conn.execute("SELECT COUNT(*) FROM hrv_nightly").fetchone()[0]
    assert status == "success"
    assert hrv_count == 1


def test_run_daily_sync_persists_fatal_failure(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    api = make_api_mock()
    api.get_activities_since.side_effect = RuntimeError("activity index failed")

    with pytest.raises(RuntimeError, match="activity index failed"):
        run_daily_sync(
            db_path=db,
            raw_dir=tmp_path / "raw",
            api=api,
            since=date(2026, 5, 1),
            through=date(2026, 5, 1),
        )

    with sqlite3.connect(db) as conn:
        status, error = conn.execute(
            "SELECT status, error FROM sync_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
    assert status == "failure"
    assert "activity index failed" in error


def test_personal_records_and_badges_do_not_invalidate_analysis(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    api = make_api_mock()
    api.get_activities_since.return_value = iter([])
    api.get_daily_wellness.return_value = None
    api.get_hrv.return_value = None
    api.get_training_status.return_value = None
    api.get_intraday_hr.return_value = None
    api.get_intraday_stress.return_value = None
    api.get_intraday_spo2.return_value = None
    api.get_lactate_threshold_range.return_value = None
    api.get_lactate_threshold_latest.return_value = None
    api.get_personal_records.return_value = [
        {
            "id": 1,
            "type": "fastest_5k",
            "value": 1200,
            "unit": "seconds",
            "prStartTimeGmt": 1_717_245_296_123,
        }
    ]
    api.get_badges.return_value = [
        {"badgeId": 1, "badgeName": "First Run", "badgeEarnedDate": "2026-05-01"}
    ]

    result = run_daily_sync(
        db_path=db,
        raw_dir=tmp_path / "raw",
        api=api,
        since=date(2026, 5, 1),
        through=date(2026, 5, 1),
    )

    assert int(result) == 2
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT source_revision FROM analysis_state WHERE id = 1"
        ).fetchone() == (0,)
        assert conn.execute("SELECT COUNT(*) FROM analysis_invalidations").fetchone() == (0,)
        achieved_at = conn.execute(
            "SELECT achieved_at FROM personal_records WHERE garmin_pr_id = 1"
        ).fetchone()[0]
        capture_states = dict(
            conn.execute(
                "SELECT domain, parse_status FROM archive_captures "
                "WHERE domain IN ('personal_records', 'badges')"
            ).fetchall()
        )
    assert achieved_at == "2024-06-01T12:34:56.123000+00:00"
    assert capture_states == {"personal_records": "parsed", "badges": "parsed"}


def test_daily_wellness_does_not_clobber_fit_sleep(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    api = make_api_mock()
    api.get_daily_wellness.return_value = {
        "calendarDate": "2026-05-01",
        "restingHeartRate": 47,
        "sleepScore": 88,
        "sleepingSeconds": 21000,
        "deepSleepSeconds": 4000,
    }
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO sleep_segments (start_time, sleep_level, label) VALUES (?, ?, ?)",
            ("2026-05-01T00:10:00", 3.0, "deep"),
        )
        conn.execute(
            "INSERT INTO daily_wellness (date, sleep_duration_s, sleep_deep_s) "
            "VALUES (?, ?, ?)",
            ("2026-05-01", 25200.0, 5400.0),
        )
        conn.commit()
    run_daily_sync(
        db_path=db,
        raw_dir=tmp_path / "raw",
        api=api,
        since=date(2026, 5, 1),
        through=date(2026, 5, 1),
    )
    with sqlite3.connect(db) as conn:
        dur, deep, score, rhr = conn.execute(
            "SELECT sleep_duration_s, sleep_deep_s, sleep_score, resting_hr "
            "FROM daily_wellness WHERE date='2026-05-01'"
        ).fetchone()
    assert dur == 25200.0
    assert deep == 5400.0
    assert score == 88
    assert rhr == 47


def _sleep_payload() -> dict:
    return {
        "dailySleepDTO": {
            "calendarDate": "2026-05-01",
            "sleepTimeSeconds": 21_000,
            "deepSleepSeconds": 4_000,
            "averageSpO2Value": 96,
            "skinTempDeviationCelsius": -0.2,
            "sleepScores": {"overall": {"value": 91}},
        }
    }


def test_sleep_api_supplies_duration_when_no_fit_capture_covers_the_night(
    tmp_path: Path,
):
    # Sleep FIT is the better source for stages, but it was briefly the *only*
    # one, and a watch that cannot be mounted for FIT export never supplies a
    # capture — which left these columns null while this payload carried the
    # values nightly.
    db = tmp_path / "t.db"
    apply_migrations(db)
    api = make_api_mock()
    api.get_sleep.return_value = _sleep_payload()

    result = run_daily_sync(
        db_path=db,
        raw_dir=tmp_path / "raw",
        api=api,
        since=date(2026, 5, 1),
        through=date(2026, 5, 1),
        domains={"sleep"},
    )

    assert result.status == "success"
    api.get_sleep.assert_called_once_with(date(2026, 5, 1))
    with closing(sqlite3.connect(db)) as conn:
        row = conn.execute(
            "SELECT sleep_score, sleep_avg_spo2, skin_temp_deviation_c, "
            "sleep_duration_s, sleep_deep_s "
            "FROM daily_wellness WHERE date = '2026-05-01'"
        ).fetchone()
        capture_state = conn.execute(
            "SELECT parse_status FROM archive_captures WHERE domain = 'sleep'"
        ).fetchone()
    assert row == (91, 96.0, -0.2, 21_000.0, 4_000.0)
    assert capture_state == ("parsed",)


def test_sleep_api_never_overwrites_stage_totals_already_recorded(tmp_path: Path):
    # A Sleep FIT capture derives these from per-minute segments and the API
    # only has rounded totals, so the API fills these columns but never
    # refreshes them. Score is the API's own and refreshes regardless.
    db = tmp_path / "t.db"
    apply_migrations(db)
    api = make_api_mock()
    api.get_sleep.return_value = _sleep_payload()
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(
            "INSERT INTO daily_wellness "
            "(date, sleep_duration_s, sleep_deep_s) VALUES (?, ?, ?)",
            ("2026-05-01", 25_200.0, 5_400.0),
        )

    run_daily_sync(
        db_path=db,
        raw_dir=tmp_path / "raw",
        api=api,
        since=date(2026, 5, 1),
        through=date(2026, 5, 1),
        domains={"sleep"},
    )

    with closing(sqlite3.connect(db)) as conn:
        row = conn.execute(
            "SELECT sleep_score, sleep_duration_s, sleep_deep_s "
            "FROM daily_wellness WHERE date = '2026-05-01'"
        ).fetchone()
    assert row == (91, 25_200.0, 5_400.0)


def test_sleep_api_missing_values_remain_null(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    api = make_api_mock()
    api.get_sleep.return_value = {
        "dailySleepDTO": {"calendarDate": "2026-05-01"}
    }

    run_daily_sync(
        db_path=db,
        raw_dir=tmp_path / "raw",
        api=api,
        since=date(2026, 5, 1),
        through=date(2026, 5, 1),
        domains={"sleep"},
    )

    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT sleep_score, sleep_avg_spo2, skin_temp_deviation_c, "
            "sleep_duration_s, sleep_deep_s "
            "FROM daily_wellness WHERE date = '2026-05-01'"
        ).fetchone() == (None, None, None, None, None)


def test_daily_wellness_missing_sleep_fields_remain_null(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    api = make_api_mock()
    api.get_daily_wellness.return_value = {
        "calendarDate": "2026-05-01",
        "restingHeartRate": 47,
        "sleepScore": None,
        "sleepingSeconds": None,
        "deepSleepSeconds": None,
        "lightSleepSeconds": None,
        "remSleepSeconds": None,
    }

    run_daily_sync(
        db_path=db,
        raw_dir=tmp_path / "raw",
        api=api,
        since=date(2026, 5, 1),
        through=date(2026, 5, 1),
    )

    with sqlite3.connect(db) as conn:
        sleep = conn.execute(
            """
            SELECT sleep_score, sleep_duration_s, sleep_deep_s,
                   sleep_light_s, sleep_rem_s
            FROM daily_wellness
            WHERE date = '2026-05-01'
            """
        ).fetchone()
    assert sleep == (None, None, None, None, None)


def test_daily_wellness_api_never_owns_sleep_duration_without_fit(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    api = make_api_mock()
    api.get_daily_wellness.return_value = {
        "calendarDate": "2026-05-01",
        "restingHeartRate": 47,
        "sleepingSeconds": 21000,
    }
    run_daily_sync(
        db_path=db,
        raw_dir=tmp_path / "raw",
        api=api,
        since=date(2026, 5, 1),
        through=date(2026, 5, 1),
    )
    with sqlite3.connect(db) as conn:
        dur = conn.execute(
            "SELECT sleep_duration_s FROM daily_wellness WHERE date='2026-05-01'"
        ).fetchone()[0]
    assert dur is None


def test_daily_retries_zone_fetch_after_empty_payload(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    api = make_api_mock()
    api.get_activity_hr_zones.return_value = []
    run_daily_sync(
        db_path=db,
        raw_dir=tmp_path / "raw",
        api=api,
        since=date(2026, 5, 1),
        through=date(2026, 5, 1),
    )
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM activity_zones WHERE zone_type='hr'"
        ).fetchone()[0] == 0

    api2 = make_api_mock()
    run_daily_sync(
        db_path=db,
        raw_dir=tmp_path / "raw",
        api=api2,
        since=date(2026, 5, 1),
        through=date(2026, 5, 1),
    )
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM activity_zones WHERE zone_type='hr'"
        ).fetchone()[0] > 0


def _capture_days(db: Path, days: list[str], *, domain: str = "daily_wellness") -> None:
    """Record that Garmin was asked about each day, whatever it answered."""
    with closing(sqlite3.connect(db)) as conn, conn:
        for index, day in enumerate(days):
            conn.execute(
                "INSERT INTO archive_blobs "
                "(sha256, byte_size, relative_path, media_type, stored_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (f"{index:064x}", 2, f"api/{day}-{domain}.json", "application/json",
                 f"{day}T00:00:00+00:00"),
            )
            conn.execute(
                "INSERT INTO archive_captures "
                "(blob_sha256, domain, source, source_key, captured_at, parser_name, "
                " parser_version, parse_status, coverage_start, coverage_end) "
                "VALUES (?, ?, 'garmin_api', ?, ?, ?, '1', 'parsed', ?, ?)",
                (f"{index:064x}", domain, f"{domain}:{day}", f"{day}T00:00:00+00:00",
                 domain, day, day),
            )


def _sync_run(db: Path, ended_at: str) -> None:
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute(
            "INSERT INTO sync_runs (started_at, ended_at, mode, status, items_synced) "
            "VALUES (?, ?, 'api', 'success', 1)",
            (ended_at, ended_at),
        )


def test_implicit_since_reaches_a_day_that_was_never_fetched(tmp_path: Path):
    # The real failure: the machine was off for a week, so a later sync resumed
    # from the newest run minus three days and the days before that were never
    # covered by anything again.
    db = tmp_path / "t.db"
    apply_migrations(db)
    today = date(2026, 6, 26)
    _sync_run(db, "2026-06-24T03:29:00+00:00")
    covered = _window(today)
    for hole in ("2026-06-18", "2026-06-19", "2026-06-20"):
        covered.remove(hole)
    _capture_days(db, covered)
    _wellness_days(db, covered)

    since = default_daily_sync_since(
        db, backfill_since=date(2020, 1, 1), overlap_days=3, today=today
    )

    assert since == date(2026, 6, 18)


def test_implicit_since_is_unchanged_when_every_recent_day_was_fetched(
    tmp_path: Path,
):
    db = tmp_path / "t.db"
    apply_migrations(db)
    today = date(2026, 6, 26)
    _sync_run(db, "2026-06-24T03:29:00+00:00")
    days = _window(today)
    _capture_days(db, days)
    _wellness_days(db, days)

    since = default_daily_sync_since(
        db, backfill_since=date(2020, 1, 1), overlap_days=3, today=today
    )

    assert since == date(2026, 6, 21)  # 06-24 minus the three-day overlap


def _window(today: date, days: int = 61) -> list[str]:
    """Every day of the gap lookback, so a test can punch a deliberate hole."""
    return [(today - timedelta(days=i)).isoformat() for i in range(1, days + 1)]


def _wellness_days(db: Path, days: list[str]) -> None:
    with closing(sqlite3.connect(db)) as conn, conn:
        for day in days:
            conn.execute(
                "INSERT INTO daily_wellness (date, resting_hr) VALUES (?, 45)", (day,)
            )


def test_a_day_that_holds_data_is_not_a_gap_even_without_a_capture(tmp_path: Path):
    # The capture archive is younger than the database: most history was synced
    # before anything recorded that it had been asked for. Counting those as
    # gaps would send every sync back through the whole lookback for ever.
    db = tmp_path / "t.db"
    apply_migrations(db)
    today = date(2026, 6, 26)
    _sync_run(db, "2026-06-24T03:29:00+00:00")
    _wellness_days(db, _window(today))
    _capture_days(db, ["2026-06-23", "2026-06-24", "2026-06-25"])

    assert (
        earliest_unfetched_day(db, backfill_since=date(2020, 1, 1), today=today)
        is None
    )


def test_a_day_with_a_capture_is_not_a_gap_even_without_data(tmp_path: Path):
    # Garmin has nothing for some days — a watch left on the shelf. The capture
    # is written whatever comes back, so those are asked once and never again.
    db = tmp_path / "t.db"
    apply_migrations(db)
    today = date(2026, 6, 26)
    _capture_days(db, _window(today))

    assert (
        earliest_unfetched_day(db, backfill_since=date(2020, 1, 1), today=today)
        is None
    )


def test_a_gap_is_ignored_when_it_predates_the_backfill_boundary(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    today = date(2026, 6, 26)
    _capture_days(db, ["2026-06-10", "2026-06-25"])

    # The 06-11..06-24 hole is real, but the athlete asked not to go before this.
    assert earliest_unfetched_day(
        db, backfill_since=date(2026, 6, 25), today=today
    ) is None


def test_today_is_never_reported_as_a_gap(tmp_path: Path):
    # Today is always inside the sync range, so counting it would drag the
    # start back by the whole lookback on the very first run of the day.
    db = tmp_path / "t.db"
    apply_migrations(db)
    today = date(2026, 6, 26)
    _capture_days(db, _window(today))

    # Today has no capture yet and must not count, or the very first run of the
    # day would drag the start back by the whole lookback.
    assert earliest_unfetched_day(
        db, backfill_since=date(2020, 1, 1), today=today
    ) is None


def test_gap_detection_survives_a_database_without_the_archive_tables(
    tmp_path: Path,
):
    # A pre-migration database must not make a sync fail; it simply has
    # nothing to say about which days were fetched.
    db = tmp_path / "empty.db"
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("CREATE TABLE placeholder (id INTEGER PRIMARY KEY)")

    assert earliest_unfetched_day(
        db, backfill_since=date(2020, 1, 1), today=date(2026, 6, 26)
    ) is None
