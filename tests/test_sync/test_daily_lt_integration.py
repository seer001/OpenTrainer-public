import sqlite3
from datetime import date

from opentrainer.db.migrate import apply_migrations
from opentrainer.sync.daily import run_daily_sync


class _StubAPI:
    """Minimal API: no activities/wellness, but returns LT payloads."""
    def get_activities_since(self, since):
        return iter([])

    def _empty(self, *a, **k):
        return None

    get_daily_wellness = get_hrv = get_training_status = _empty
    get_intraday_hr = get_intraday_stress = get_intraday_spo2 = _empty

    def get_personal_records(self):
        return []

    def get_badges(self):
        return []

    def get_lactate_threshold_range(self, start, end):
        return {"speed": [{"updatedDate": "2026-03-02", "value": 0.35, "series": "running"}]}

    def get_lactate_threshold_latest(self):
        return {
            "speed_and_heart_rate": {
                "calendarDate": "2026-03-02",
                "speed": 0.35,
                "heartRate": 170,
            }
        }


def test_daily_sync_populates_lt_estimates(tmp_path):
    db = tmp_path / "t.db"
    raw = tmp_path / "raw"
    apply_migrations(db)
    run_daily_sync(db_path=db, raw_dir=raw, api=_StubAPI(),
                   since=date(2026, 3, 1), through=date(2026, 3, 2))
    with sqlite3.connect(db) as conn:
        row = conn.execute(
            "SELECT lthr_bpm FROM lt_estimates WHERE date='2026-03-02' AND method='garmin'"
        ).fetchone()
    assert row == (170,)


class _BoomAPI(_StubAPI):
    """LT endpoints raise — daily sync must still complete."""
    def get_lactate_threshold_range(self, start, end):
        raise RuntimeError("garmin 500")

    def get_lactate_threshold_latest(self):
        raise RuntimeError("garmin 500")


def test_daily_sync_survives_lt_failure(tmp_path):
    db = tmp_path / "t.db"
    raw = tmp_path / "raw"
    apply_migrations(db)
    # A raising LT endpoint must not abort the whole daily sync.
    run_daily_sync(db_path=db, raw_dir=raw, api=_BoomAPI(),
                   since=date(2026, 3, 1), through=date(2026, 3, 2))
    with sqlite3.connect(db) as conn:
        n = conn.execute("SELECT COUNT(*) FROM lt_estimates").fetchone()[0]
    assert n == 0
