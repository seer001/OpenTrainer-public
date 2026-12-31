"""Tests for the stream writer + backfill orchestration."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from opentrainer.db.migrate import apply_migrations
from opentrainer.sync import backfill_streams as backfill_streams_module
from opentrainer.sync.backfill_streams import (
    StreamComponentsIncomplete,
    activities_missing_streams,
    fetch_and_store_activity_component,
    fetch_and_store_streams,
    run_backfill,
)
from opentrainer.sync.streams import (
    write_activity_laps,
    write_activity_streams,
    write_activity_zones,
)


def _add_activity(conn, gid):
    cur = conn.execute(
        "INSERT INTO activities (source, source_activity_id, start_time, sport, duration_s)"
        "VALUES ('garmin', ?, ?, 'running', 1800)",
        (gid, f"2026-06-0{gid}T06:00:00+00:00"),
    )
    return cur.lastrowid


_RECS = [
    {"timestamp": "2026-06-01T06:00:00+00:00", "hr": 150, "pace_s_per_km": 300.0},
    {"timestamp": "2026-06-01T06:00:01+00:00", "hr": 151, "pace_s_per_km": 298.0},
]
_LAPS = [{"lap_index": 0, "duration_s": 1800, "distance_m": 6000, "avg_hr": 150}]
_ZONES = [{"zone_type": "hr", "zone_index": 1, "time_s": 600, "low_bound": 90, "high_bound": 110}]


def test_write_streams_idempotent(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        aid = _add_activity(conn, 1)
        conn.commit()
        write_activity_streams(conn, aid, _RECS, _LAPS, _ZONES)
        write_activity_streams(conn, aid, _RECS, _LAPS, _ZONES)  # re-write

        def count(tbl):
            return conn.execute(
                f"SELECT COUNT(*) FROM {tbl} WHERE activity_id=?", (aid,)
            ).fetchone()[0]

        rec, lap, zon = count("activity_records"), count("activity_laps"), count("activity_zones")
    assert rec == 2  # not 4 — replace, not append
    assert lap == 1
    assert zon == 1


def test_lap_writer_preserves_events_with_quality_provenance(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        aid = _add_activity(conn, 1)
        conn.commit()
        laps = [
            {"lap_index": 0, "duration_s": 300, "distance_m": 1000},
            {"lap_index": 1, "duration_s": 30, "distance_m": 0},
            {"lap_index": 2, "duration_s": 2, "distance_m": 5},
        ]
        first = write_activity_laps(conn, aid, laps)
        second = write_activity_laps(conn, aid, laps)
        rows = conn.execute(
            """
            SELECT lap_index, source, source_lap_key, lap_kind, quality_flag,
                   is_canonical
            FROM activity_laps
            WHERE activity_id = ?
            ORDER BY lap_index
            """,
            (aid,),
        ).fetchall()

    assert first.changed is True
    assert second.changed is False
    assert rows == [
        (0, "garmin_api", "lap:0", "lap", "ok", 1),
        (1, "garmin_api", "lap:1", "event", "zero_distance", 0),
        (2, "garmin_api", "lap:2", "event", "short_event", 0),
    ]


class _FakeAPI:
    def __init__(self):
        self.calls = []
        self.split_calls = []
        self.zone_calls = []

    def get_activity_streams(self, gid):
        self.calls.append(gid)
        return {
            "metricDescriptors": [
                {"key": "directTimestamp", "metricsIndex": 0},
                {"key": "directHeartRate", "metricsIndex": 1},
                {"key": "directRunCadence", "metricsIndex": 2},
            ],
            "activityDetailMetrics": [
                {"metrics": [1_700_000_000_000, 150, 87]},
                {"metrics": [1_700_000_001_000, 151, 88]},
            ],
        }

    def get_activity_typed_splits(self, gid):
        self.split_calls.append(gid)
        return {"splits": [{"distance": 6000, "duration": 1800, "averageHR": 150}]}

    def get_activity_hr_zones(self, gid):
        self.zone_calls.append(gid)
        return [
            {"zoneNumber": 1, "secsInZone": 600, "zoneLowBoundary": 90, "zoneHighBoundary": 110},
        ]


def test_write_streams_replace_zones_false_preserves_zones(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        aid = _add_activity(conn, 1)
        conn.commit()
        write_activity_zones(conn, aid, _ZONES)  # seed zones first
        write_activity_streams(conn, aid, _RECS, _LAPS, [], replace_zones=False)

        def count(tbl):
            return conn.execute(
                f"SELECT COUNT(*) FROM {tbl} WHERE activity_id=?", (aid,)
            ).fetchone()[0]

        rec, lap, zon = count("activity_records"), count("activity_laps"), count("activity_zones")
    assert rec == 2          # records written
    assert lap == 1
    assert zon == 1          # seeded zone untouched, not wiped


def test_fetch_and_store_streams_skips_zone_fetch_when_zones_exist(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        aid = _add_activity(conn, 1)
        conn.commit()
        write_activity_zones(conn, aid, _ZONES)
        api = _FakeAPI()
        fetch_and_store_streams(conn, api, aid, 1, raw_dir=tmp_path / "raw")

        def count(tbl):
            return conn.execute(
                f"SELECT COUNT(*) FROM {tbl} WHERE activity_id=?", (aid,)
            ).fetchone()[0]

        rec, zon = count("activity_records"), count("activity_zones")
    assert api.zone_calls == []   # zones already present → not re-fetched
    assert rec == 2               # records written
    assert zon == 1               # existing zone preserved


def test_backfill_preserves_existing_zones(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        aid = _add_activity(conn, 1)  # has zones, no records → still a backfill target
        conn.commit()
        write_activity_zones(conn, aid, _ZONES)
    api = _FakeAPI()
    run_backfill(
        db_path=db,
        raw_dir=tmp_path / "raw",
        api=api,
        sleeper=lambda _s: None,
    )
    with sqlite3.connect(db) as conn:
        rec = conn.execute(
            "SELECT COUNT(*) FROM activity_records WHERE activity_id=?", (aid,)
        ).fetchone()[0]
        zon = conn.execute(
            "SELECT COUNT(*) FROM activity_zones WHERE activity_id=?", (aid,)
        ).fetchone()[0]
    assert api.zone_calls == []  # existing zones not clobbered
    assert rec == 2
    assert zon == 1


def test_missing_targets_and_backfill(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        a1 = _add_activity(conn, 1)
        _add_activity(conn, 2)
        conn.commit()
        # a1 has records but lacks laps/zones, so its missing domains still retry.
        write_activity_streams(conn, a1, _RECS, [], [])
    with sqlite3.connect(db) as conn:
        missing = activities_missing_streams(conn)
    assert [g for _, g in missing] == [1, 2]

    api = _FakeAPI()
    done = run_backfill(
        db_path=db,
        raw_dir=tmp_path / "raw",
        api=api,
        sleeper=lambda _s: None,
    )
    assert done == 2
    assert api.calls == [2]  # a1 records were preserved; only its missing domains ran
    with sqlite3.connect(db) as conn:
        n = conn.execute("SELECT COUNT(*) FROM activity_records").fetchone()[0]
    assert n == 4  # 2 (a1 seeded) + 2 (a2 backfilled)

    # re-run: nothing missing now
    assert (
        run_backfill(
            db_path=db,
            raw_dir=tmp_path / "raw",
            api=_FakeAPI(),
            sleeper=lambda _s: None,
        )
        == 0
    )


def test_laps_retry_is_independent_when_records_already_exist(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        aid = _add_activity(conn, 1)
        conn.commit()
        write_activity_streams(conn, aid, _RECS, [], _ZONES)

        class FailOnceAPI(_FakeAPI):
            def __init__(self):
                super().__init__()
                self.fail_laps = True

            def get_activity_typed_splits(self, gid):
                self.split_calls.append(gid)
                if self.fail_laps:
                    raise RuntimeError("temporary laps failure")
                return super().get_activity_typed_splits(gid)

        api = FailOnceAPI()
        with pytest.raises(StreamComponentsIncomplete, match="temporary laps failure"):
            fetch_and_store_streams(
                conn,
                api,
                aid,
                1,
                raw_dir=tmp_path / "raw",
            )

        assert conn.execute(
            "SELECT state FROM activity_data_coverage "
            "WHERE activity_id = ? AND domain = 'laps'",
            (aid,),
        ).fetchone() == ("failed",)
        assert conn.execute(
            "SELECT COUNT(*) FROM activity_records WHERE activity_id = ?", (aid,)
        ).fetchone() == (2,)

        api.fail_laps = False
        fetch_and_store_streams(
            conn,
            api,
            aid,
            1,
            raw_dir=tmp_path / "raw",
        )
        assert conn.execute(
            "SELECT COUNT(*) FROM activity_laps WHERE activity_id = ?", (aid,)
        ).fetchone() == (1,)
        assert conn.execute(
            "SELECT state FROM activity_data_coverage "
            "WHERE activity_id = ? AND domain = 'laps'",
            (aid,),
        ).fetchone() == ("complete",)

    assert api.calls == []
    assert len(api.split_calls) >= 2
    assert set(api.split_calls) == {1}


def test_explicit_laps_item_runs_when_records_projection_already_exists(
    tmp_path: Path,
) -> None:
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        activity_id = _add_activity(conn, 1)
        conn.commit()
        write_activity_streams(conn, activity_id, _RECS, [], _ZONES)
        api = _FakeAPI()

        result = fetch_and_store_activity_component(
            conn,
            api,
            activity_id,
            1,
            "laps",
            raw_dir=tmp_path / "raw",
        )

        assert int(result) == 1
        assert api.calls == []
        assert api.split_calls == [1]
        assert conn.execute(
            "SELECT COUNT(*) FROM activity_records WHERE activity_id = ?",
            (activity_id,),
        ).fetchone() == (2,)
        assert conn.execute(
            "SELECT state FROM activity_data_coverage "
            "WHERE activity_id = ? AND domain = 'laps'",
            (activity_id,),
        ).fetchone() == ("complete",)


def test_empty_laps_payload_converges_as_not_provided(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        activity_id = _add_activity(conn, 1)
        conn.commit()
        write_activity_streams(conn, activity_id, _RECS, [], _ZONES)
        conn.executemany(
            """
            INSERT INTO activity_data_coverage (
                activity_id, domain, state, source, item_count
            ) VALUES (?, ?, 'complete', 'test', 1)
            """,
            [(activity_id, "records"), (activity_id, "zones")],
        )
        conn.commit()

        class EmptyLapsAPI(_FakeAPI):
            def get_activity_typed_splits(self, gid):
                self.split_calls.append(gid)
                return {"splits": []}

        api = EmptyLapsAPI()
        first = fetch_and_store_activity_component(
            conn,
            api,
            activity_id,
            1,
            "laps",
            raw_dir=tmp_path / "raw",
        )
        second = fetch_and_store_activity_component(
            conn,
            api,
            activity_id,
            1,
            "laps",
            raw_dir=tmp_path / "raw",
        )

        assert int(first) == 0
        assert int(second) == 0
        assert api.split_calls == [1]
        assert conn.execute(
            """
            SELECT state, item_count, error_code, last_success_at IS NOT NULL,
                   archive_capture_id IS NOT NULL
            FROM activity_data_coverage
            WHERE activity_id = ? AND domain = 'laps'
            """,
            (activity_id,),
        ).fetchone() == ("not_provided", 0, None, 1, 1)
        assert conn.execute(
            """
            SELECT parse_status
            FROM archive_captures
            WHERE domain = 'activity_laps' AND source_key = 'activity:1'
            """
        ).fetchone() == ("parsed",)
        assert activities_missing_streams(conn) == []


def test_malformed_laps_payload_remains_failed(tmp_path: Path) -> None:
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        activity_id = _add_activity(conn, 1)
        conn.commit()
        write_activity_streams(conn, activity_id, _RECS, [], _ZONES)

        class MalformedLapsAPI(_FakeAPI):
            def get_activity_typed_splits(self, gid):
                self.split_calls.append(gid)
                return {"splits": ["invalid"]}

        with pytest.raises(
            backfill_streams_module.ActivityComponentIncomplete,
            match="activity laps payload contains a non-object split",
        ):
            fetch_and_store_activity_component(
                conn,
                MalformedLapsAPI(),
                activity_id,
                1,
                "laps",
                raw_dir=tmp_path / "raw",
            )

        capture = conn.execute(
            """
            SELECT id, parse_status, parse_error
            FROM archive_captures
            WHERE domain = 'activity_laps' AND source_key = 'activity:1'
            """
        ).fetchone()
        coverage = conn.execute(
            """
            SELECT state, archive_capture_id, error_message
            FROM activity_data_coverage
            WHERE activity_id = ? AND domain = 'laps'
            """,
            (activity_id,),
        ).fetchone()

    assert capture is not None
    assert capture[1:] == (
        "failed",
        "activity laps payload contains a non-object split",
    )
    assert coverage == (
        "failed",
        capture[0],
        "activity laps payload contains a non-object split",
    )


def test_backfill_limit(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        for g in (1, 2, 3):
            _add_activity(conn, g)
        conn.commit()
    api = _FakeAPI()
    done = run_backfill(
        db_path=db,
        raw_dir=tmp_path / "raw",
        api=api,
        limit=2,
        sleeper=lambda _s: None,
    )
    assert done == 2
    assert len(api.calls) == 2


def test_stream_components_are_archived_before_projection(tmp_path: Path):
    db = tmp_path / "t.db"
    raw = tmp_path / "raw"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        aid = _add_activity(conn, 1)
        conn.commit()
        fetch_and_store_streams(conn, _FakeAPI(), aid, 1, raw_dir=raw)
        captures = conn.execute(
            """
            SELECT domain, parse_status
            FROM archive_captures
            WHERE source_key = 'activity:1'
            ORDER BY domain
            """
        ).fetchall()
        coverage = conn.execute(
            """
            SELECT domain, archive_capture_id, parser_version
            FROM activity_data_coverage
            WHERE activity_id = ?
            ORDER BY domain
            """,
            (aid,),
        ).fetchall()

    assert captures == [
        ("activity_laps", "parsed"),
        ("activity_streams", "parsed"),
        ("activity_zones", "parsed"),
    ]
    assert [(domain, version) for domain, _capture_id, version in coverage] == [
        ("laps", "1"),
        ("records", "2"),
        ("zones", "1"),
    ]
    assert all(capture_id is not None for _domain, capture_id, _version in coverage)
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT cadence_spm FROM activity_records "
            "WHERE activity_id = ? ORDER BY timestamp",
            (aid,),
        ).fetchall() == [(174.0,), (176.0,)]
    assert len(list((raw / "sha256").glob("*/*/*"))) == 3


def test_stream_parse_failure_retains_failed_capture(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    db = tmp_path / "t.db"
    raw = tmp_path / "raw"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        aid = _add_activity(conn, 1)
        conn.executemany(
            """
            INSERT INTO activity_data_coverage (
                activity_id, domain, state, source, item_count
            ) VALUES (?, ?, 'complete', 'test', 1)
            """,
            [(aid, "laps"), (aid, "zones")],
        )
        conn.commit()
        monkeypatch.setattr(
            backfill_streams_module,
            "parse_api_streams",
            lambda _payload, **_kwargs: (
                _ for _ in ()
            ).throw(ValueError("bad stream payload")),
        )

        with pytest.raises(StreamComponentsIncomplete, match="bad stream payload"):
            fetch_and_store_streams(conn, _FakeAPI(), aid, 1, raw_dir=raw)

        capture = conn.execute(
            """
            SELECT c.id, c.parse_status, c.parse_error, b.relative_path
            FROM archive_captures c
            JOIN archive_blobs b ON b.sha256 = c.blob_sha256
            WHERE c.domain = 'activity_streams'
            """
        ).fetchone()
        coverage = conn.execute(
            """
            SELECT state, archive_capture_id
            FROM activity_data_coverage
            WHERE activity_id = ? AND domain = 'records'
            """,
            (aid,),
        ).fetchone()

    assert capture is not None
    assert capture[1:3] == ("failed", "bad stream payload")
    assert coverage == ("failed", capture[0])
    assert (raw / capture[3]).is_file()
