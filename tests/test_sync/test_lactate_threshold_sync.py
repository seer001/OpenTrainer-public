import sqlite3
from datetime import date

from opentrainer.db.migrate import apply_migrations
from opentrainer.sync.lactate_threshold import date_chunks, sync_lactate_threshold


def test_date_chunks_splits_on_max_days():
    chunks = list(date_chunks(date(2024, 1, 1), date(2026, 6, 8), max_days=366))
    assert chunks[0][0] == date(2024, 1, 1)
    assert chunks[-1][1] == date(2026, 6, 8)
    for s, e in chunks:
        # inclusive 366-day window => max day-delta of 365
        assert (e - s).days <= 365
    for (_, e1), (s2, _) in zip(chunks, chunks[1:], strict=False):
        assert (s2 - e1).days == 1


def test_date_chunks_single_window_when_short():
    chunks = list(date_chunks(date(2026, 1, 1), date(2026, 3, 1), max_days=366))
    assert chunks == [(date(2026, 1, 1), date(2026, 3, 1))]


class _FakeAPI:
    def get_lactate_threshold_range(self, start, end):
        return {"speed": [
            {"updatedDate": "2025-03-03", "value": 0.34, "series": "running"},
            {"updatedDate": "2026-03-02", "value": 0.35, "series": "running"},
        ]}

    def get_lactate_threshold_latest(self):
        return {
            "speed_and_heart_rate": {
                "calendarDate": "2026-03-02",
                "speed": 0.35,
                "heartRate": 170,
                "heartRateCycling": 160,
            },
            "power": {
                "calendarDate": "2026-03-02",
                "sport": "RUNNING",
                "functionalThresholdPower": 300,
                "isStale": False,
            },
        }


def test_sync_writes_history_then_latest_wins(tmp_path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        n = sync_lactate_threshold(
            conn,
            _FakeAPI(),
            raw_dir=tmp_path / "raw",
            since=date(2025, 1, 1),
            through=date(2026, 6, 8),
        )
        conn.commit()
        rows = conn.execute(
            "SELECT date, sport, lthr_bpm, lt_power_w FROM lt_estimates "
            "WHERE method='garmin' ORDER BY date, sport DESC"
        ).fetchall()
        captures = conn.execute(
            "SELECT domain, parse_status, parser_version FROM archive_captures "
            "ORDER BY domain, id"
        ).fetchall()
    assert n >= 3
    assert rows == [
        ("2025-03-03", "running", None, None),
        ("2026-03-02", "running", 170, 300),
        ("2026-03-02", "cycling", 160, None),
    ]
    assert {tuple(row) for row in captures} == {
        ("lactate_threshold_range", "parsed", "1"),
        ("lactate_threshold_latest", "parsed", "2"),
    }
