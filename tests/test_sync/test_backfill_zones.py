"""Tests for the zones-only writer + HR-zone backfill orchestration."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

from opentrainer.db.migrate import apply_migrations
from opentrainer.sync.backfill_zones import (
    activities_missing_hr_zones,
    run_backfill_zones,
)
from opentrainer.sync.streams import write_activity_streams, write_activity_zones

_ZONES_PAYLOAD = [
    {"zoneNumber": 1, "secsInZone": 600, "zoneLowBoundary": 97},
    {"zoneNumber": 2, "secsInZone": 900, "zoneLowBoundary": 116},
]


def _add_activity(conn, gid, *, day=None, avg_hr=150):
    d = day or f"2026-06-{gid:02d}"
    cur = conn.execute(
        "INSERT INTO activities (source, source_activity_id, start_time, sport, duration_s, avg_hr)"
        "VALUES ('garmin', ?, ?, 'running', 1800, ?)",
        (gid, f"{d}T06:00:00+00:00", avg_hr),
    )
    return cur.lastrowid


class _FakeAPI:
    def __init__(self, payload=None):
        self.calls = []
        self.payload = _ZONES_PAYLOAD if payload is None else payload

    def get_activity_hr_zones(self, gid):
        self.calls.append(gid)
        return self.payload


def test_write_activity_zones_leaves_records_alone(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    recs = [{"timestamp": "2026-06-01T06:00:00+00:00", "hr": 150}]
    with sqlite3.connect(db) as conn:
        aid = _add_activity(conn, 1)
        conn.commit()
        write_activity_streams(conn, aid, recs, [], [])
        n = write_activity_zones(
            conn, aid,
            [{"zone_type": "hr", "zone_index": 1, "time_s": 600, "low_bound": 97}],
        )
        assert n == 1
        # records survive a zones-only rewrite (write_activity_streams would wipe them)
        n_rec = conn.execute("SELECT COUNT(*) FROM activity_records").fetchone()[0]
        n_zon = conn.execute("SELECT COUNT(*) FROM activity_zones").fetchone()[0]
    assert n_rec == 1
    assert n_zon == 1


def test_targets_newest_first_and_skip_no_hr(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        _add_activity(conn, 1, day="2026-06-01")
        _add_activity(conn, 2, day="2026-06-05")
        _add_activity(conn, 3, day="2026-06-03", avg_hr=None)  # no HR -> skip
        conn.commit()
        targets = activities_missing_hr_zones(conn)
    assert [g for _, g, _ in targets] == [2, 1]  # newest first, no-HR excluded


def test_targets_since_cutoff(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        _add_activity(conn, 1, day="2025-01-01")
        _add_activity(conn, 2, day="2026-06-05")
        conn.commit()
        targets = activities_missing_hr_zones(conn, since=date(2026, 1, 1))
    assert [g for _, g, _ in targets] == [2]


def test_backfill_writes_zones_and_raw_json(tmp_path: Path):
    db = tmp_path / "t.db"
    raw = tmp_path / "raw"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        _add_activity(conn, 7)
        conn.commit()
    api = _FakeAPI()
    done = run_backfill_zones(db_path=db, raw_dir=raw, api=api, sleeper=lambda _s: None)
    assert done == 1
    assert api.calls == [7]
    with sqlite3.connect(db) as conn:
        zones = conn.execute(
            "SELECT zone_index, time_s FROM activity_zones ORDER BY zone_index"
        ).fetchall()
        n_raw = conn.execute(
            "SELECT COUNT(*) FROM raw_files WHERE path LIKE '%hr-zones-7-%'"
        ).fetchone()[0]
    assert zones == [(1, 600), (2, 900)]
    assert n_raw == 1
    assert list(raw.glob("api/2026/06/hr-zones-7-*.json"))


def test_backfill_converges_on_empty_payload(tmp_path: Path):
    """An activity whose endpoint returns no zones must not be re-fetched forever."""
    db = tmp_path / "t.db"
    raw = tmp_path / "raw"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        _add_activity(conn, 5)
        conn.commit()
    api = _FakeAPI(payload=[])
    assert run_backfill_zones(db_path=db, raw_dir=raw, api=api, sleeper=lambda _s: None) == 1
    # second run: raw fetch is registered, so the activity is no longer a target
    api2 = _FakeAPI(payload=[])
    assert run_backfill_zones(db_path=db, raw_dir=raw, api=api2, sleeper=lambda _s: None) == 0
    assert api2.calls == []


def test_backfill_one_failure_does_not_abort(tmp_path: Path):
    db = tmp_path / "t.db"
    raw = tmp_path / "raw"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        _add_activity(conn, 1, day="2026-06-01")
        _add_activity(conn, 2, day="2026-06-05")
        conn.commit()

    class _Flaky(_FakeAPI):
        def get_activity_hr_zones(self, gid):
            super().get_activity_hr_zones(gid)
            if gid == 2:
                raise RuntimeError("boom")
            return self.payload

    api = _Flaky()
    done = run_backfill_zones(db_path=db, raw_dir=raw, api=api, sleeper=lambda _s: None)
    assert done == 1  # gid=2 (newest) failed, gid=1 still processed
    with sqlite3.connect(db) as conn:
        n = conn.execute("SELECT COUNT(DISTINCT activity_id) FROM activity_zones").fetchone()[0]
    assert n == 1


def test_backfill_limit(tmp_path: Path):
    db = tmp_path / "t.db"
    raw = tmp_path / "raw"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        for g in (1, 2, 3):
            _add_activity(conn, g)
        conn.commit()
    api = _FakeAPI()
    done = run_backfill_zones(db_path=db, raw_dir=raw, api=api, limit=2, sleeper=lambda _s: None)
    assert done == 2
    assert len(api.calls) == 2
