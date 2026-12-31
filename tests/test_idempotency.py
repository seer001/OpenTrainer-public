import hashlib
import sqlite3
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

from opentrainer.analysis.constants import CURRENT_ALGORITHM_VERSION
from opentrainer.analysis.rebuild import run_rebuild
from opentrainer.config import load_config
from opentrainer.db.analysis_snapshots import snapshot_freshness
from opentrainer.db.migrate import apply_migrations
from opentrainer.sync.daily import run_daily_sync


def _api_mock():
    api = MagicMock()
    api.get_activities_since.side_effect = lambda since: iter([
        {"activityId": 1, "startTimeGMT": "2026-05-01T06:00:00",
         "activityType": {"typeKey": "running"}, "distance": 5000.0,
         "duration": 1500.0, "averageHR": 145},
    ])
    api.get_activity_details.return_value = {
        "activityId": 1, "startTimeGMT": "2026-05-01T06:00:00",
        "activityType": {"typeKey": "running"}, "distance": 5000.0,
        "duration": 1500.0, "averageHR": 145,
    }
    api.get_daily_wellness.return_value = {
        "calendarDate": "2026-05-01", "restingHeartRate": 48,
    }
    api.get_sleep.return_value = None
    api.get_hrv.return_value = None
    api.get_training_status.return_value = None
    api.get_intraday_hr.return_value = {"heartRateValues": []}
    api.get_intraday_stress.return_value = {"stressValuesArray": []}
    api.get_intraday_spo2.return_value = {"spo2HourlyAverages": []}
    api.get_activity_hr_zones.return_value = []
    api.get_activity_streams.return_value = {}
    api.get_activity_typed_splits.return_value = {}
    api.get_personal_records.return_value = []
    api.get_badges.return_value = []
    api.get_lactate_threshold_range.return_value = None
    api.get_lactate_threshold_latest.return_value = None
    return api


def test_double_run_produces_identical_data(tmp_path: Path):
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)

    run_daily_sync(db_path=db, raw_dir=raw_dir, api=_api_mock(),
                   since=date(2026, 5, 1), through=date(2026, 5, 1))

    def data_hash():
        with sqlite3.connect(db) as conn:
            chunks = []
            for tbl in ("activities", "daily_wellness", "hrv_nightly",
                        "training_status_daily", "intraday_hr"):
                rows = conn.execute(f"SELECT * FROM {tbl}").fetchall()
                chunks.append(repr(rows))
        return hashlib.sha256("\n".join(chunks).encode()).hexdigest()

    h1 = data_hash()
    run_daily_sync(db_path=db, raw_dir=raw_dir, api=_api_mock(),
                   since=date(2026, 5, 1), through=date(2026, 5, 1))
    h2 = data_hash()
    assert h1 == h2


def test_identical_daily_sync_does_not_reinvalidate_rebuilt_analysis(tmp_path: Path):
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)
    run_daily_sync(
        db_path=db, raw_dir=raw_dir, api=_api_mock(),
        since=date(2026, 5, 1), through=date(2026, 5, 1),
    )
    # A successful scheduled rebuild clears the first source invalidation.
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
    with sqlite3.connect(db) as conn:
        before = conn.execute("SELECT COUNT(*) FROM analysis_invalidations").fetchone()[0]

    run_daily_sync(
        db_path=db, raw_dir=raw_dir, api=_api_mock(),
        since=date(2026, 5, 1), through=date(2026, 5, 1),
    )

    with sqlite3.connect(db) as conn:
        after = conn.execute("SELECT COUNT(*) FROM analysis_invalidations").fetchone()[0]
        freshness = snapshot_freshness(
            conn,
            algorithm_version=CURRENT_ALGORITHM_VERSION,
            to_date=date(2026, 5, 1),
            include_daily=True,
        )
    assert before == after == 0
    assert freshness["status"] == "current"
