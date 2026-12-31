"""Repository tests for safe analysis snapshot writes and rebuilds."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

import pytest

from opentrainer.db.analysis_snapshots import (
    mark_source_data_changed,
    rebuild_analysis,
    replace_activity_analysis,
    replace_daily_analysis,
    replace_snapshot_bundle,
    snapshot_freshness,
)
from opentrainer.db.migrate import apply_migrations


def _db_with_activities(tmp_path: Path) -> sqlite3.Connection:
    db = tmp_path / "t.db"
    apply_migrations(db)
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executemany(
        "INSERT INTO activities (id, start_time, sport) VALUES (?, ?, ?)",
        [
            (1, "2026-07-01T06:00:00+00:00", "running"),
            (2, "2026-07-02T06:00:00+00:00", "cycling"),
        ],
    )
    return conn


def _activity_row(activity_id: int, version: str = "daily-bundle:v2") -> dict:
    return {
        "activity_id": activity_id,
        "trimp": 100.0,
        "trimp_method": "average_hr_fallback",
        "effective_vo2max": 50.0,
        "vo2max_method": "hrr",
        "aerobic_decoupling": None,
        "algorithm_version": version,
        "inputs_hash": f"hash-{activity_id}-{version}",
        "computed_at": "2026-07-02T12:00:00+00:00",
    }


def _daily_row(day: str, version: str = "daily-bundle:v2") -> dict:
    return {
        "date": day,
        "ctl": 42.0,
        "atl": 55.0,
        "tsb": -13.0,
        "ctl_pct_all_time_max": 80.0,
        "atl_pct_all_time_max": 90.0,
        "ac_ratio": 1.3,
        "monotony": 0.8,
        "training_strain": 200.0,
        "effective_vo2max_shape": 49.0,
        "marathon_shape": 30.0,
        "recovery_score": None,
        "recovery_band": "unknown",
        "algorithm_version": version,
        "computed_at": "2026-07-02T12:00:00+00:00",
    }


def test_snapshot_coverage_is_stale_only_after_the_latest_snapshot_date(
    tmp_path: Path,
) -> None:
    conn = _db_with_activities(tmp_path)
    replace_daily_analysis(conn, _daily_row("2026-07-12"))

    next_day = snapshot_freshness(
        conn,
        algorithm_version="daily-bundle:v2",
        to_date=date(2026, 7, 13),
        include_daily=True,
    )
    historical = snapshot_freshness(
        conn,
        algorithm_version="daily-bundle:v2",
        to_date=date(2026, 7, 12),
        include_daily=True,
    )

    assert next_day["status"] == "stale"
    assert "daily_snapshot_not_covered" in next_day["reasons"]
    assert historical["status"] == "current"
    assert historical["reasons"] == []
    assert historical["latest_snapshot_date"] == "2026-07-12"
    assert historical["requested_date"] == "2026-07-12"
    conn.close()


def test_source_revision_and_invalidation_share_the_source_transaction(
    tmp_path: Path,
) -> None:
    conn = _db_with_activities(tmp_path)
    try:
        conn.commit()
        conn.execute("BEGIN")
        mark_source_data_changed(conn, reason="test_source_write")
        assert conn.execute(
            "SELECT source_revision FROM analysis_state WHERE id = 1"
        ).fetchone() == (1,)
        assert conn.execute(
            "SELECT reason FROM analysis_invalidations"
        ).fetchall() == [("test_source_write",)]
        conn.rollback()

        assert conn.execute(
            "SELECT source_revision FROM analysis_state WHERE id = 1"
        ).fetchone() == (0,)
        assert conn.execute("SELECT COUNT(*) FROM analysis_invalidations").fetchone() == (0,)
    finally:
        conn.close()


def test_revision_mismatch_is_typed_stale_even_without_an_invalidation_marker(
    tmp_path: Path,
) -> None:
    conn = _db_with_activities(tmp_path)
    try:
        replace_daily_analysis(conn, _daily_row("2026-07-12"))
        conn.execute(
            "UPDATE analysis_state "
            "SET source_revision = 2, built_revision = 1, "
            "last_built_as_of = '2026-07-12' WHERE id = 1"
        )

        freshness = snapshot_freshness(
            conn,
            algorithm_version="daily-bundle:v2",
            to_date=date(2026, 7, 12),
            include_daily=True,
        )

        assert freshness["status"] == "stale"
        assert "analysis_source_revision_not_built" in freshness["reasons"]
        assert freshness["source_revision"] == 2
        assert freshness["built_revision"] == 1
        assert freshness["last_built_as_of"] == "2026-07-12"
    finally:
        conn.close()


def test_replace_upserts_same_and_new_algorithm_versions(tmp_path: Path) -> None:
    conn = _db_with_activities(tmp_path)
    try:
        replace_activity_analysis(conn, _activity_row(1))
        replace_activity_analysis(conn, {**_activity_row(1), "trimp": 125.0})
        replace_daily_analysis(conn, _daily_row("2026-07-01"))
        replace_daily_analysis(
            conn, {**_daily_row("2026-07-01", "daily-bundle:v3"), "ctl": 44.0}
        )
        assert conn.execute(
            "SELECT trimp, algorithm_version FROM activity_analysis WHERE activity_id = 1"
        ).fetchone() == (125.0, "daily-bundle:v2")
        assert conn.execute(
            "SELECT ctl, algorithm_version FROM daily_analysis WHERE date = '2026-07-01'"
        ).fetchone() == (44.0, "daily-bundle:v3")
    finally:
        conn.close()


def test_snapshot_bundle_is_atomic_and_rejects_non_finite_values(tmp_path: Path) -> None:
    conn = _db_with_activities(tmp_path)
    try:
        with pytest.raises(ValueError, match="finite"):
            replace_snapshot_bundle(
                conn,
                [_activity_row(1)],
                [{**_daily_row("2026-07-01"), "ctl": float("nan")}],
            )
        assert conn.execute("SELECT COUNT(*) FROM activity_analysis").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM daily_analysis").fetchone()[0] == 0
    finally:
        conn.close()


def test_rebuild_replaces_all_rows_when_algorithm_version_changes(tmp_path: Path) -> None:
    conn = _db_with_activities(tmp_path)
    try:
        rebuild_analysis(conn, [_activity_row(1)], [_daily_row("2026-07-01")])
        rebuild_analysis(
            conn,
            [_activity_row(2, "daily-bundle:v3")],
            [_daily_row("2026-07-02", "daily-bundle:v3")],
        )
        assert conn.execute("SELECT activity_id FROM activity_analysis").fetchall() == [(2,)]
        assert conn.execute("SELECT date FROM daily_analysis").fetchall() == [("2026-07-02",)]
    finally:
        conn.close()
