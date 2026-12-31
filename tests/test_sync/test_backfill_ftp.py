"""Tests for cycling-FTP backfill: per-ride proxy + power-based TSS recompute."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from opentrainer.db.migrate import apply_migrations
from opentrainer.sync.backfill_ftp import (
    cycling_activities_with_power,
    recompute_one,
    run_backfill,
)


def _add_hr_power_ride(conn, gid, *, slope=2.0, intercept=10.0, day="2026-03-15"):
    """Ride whose per-second power = slope·hr + intercept across an HR sweep 120-185."""
    samples = []
    for hr in range(120, 186):
        samples += [(hr, slope * hr + intercept)] * 20
    cur = conn.execute(
        "INSERT INTO activities (source, source_activity_id, start_time, sport,"
        "duration_s, excluded) "
        "VALUES ('garmin', ?, ?, 'indoor_cycling', ?, 0)",
        (gid, f"{day}T06:00:00+00:00", float(len(samples))),
    )
    aid = cur.lastrowid
    conn.executemany(
        "INSERT INTO activity_records (activity_id, timestamp, hr, power_w) VALUES (?, ?, ?, ?)",
        [
            (
                aid,
                f"{day}T{6 + i // 3600:02d}:{(i // 60) % 60:02d}:{i % 60:02d}+00:00",
                hr,
                p,
            )
            for i, (hr, p) in enumerate(samples)
        ],
    )
    return aid


def _add_garmin_lthr(conn, bpm=174, day="2026-03-10"):
    conn.execute(
        "INSERT INTO lt_estimates (date, method, sport, lthr_bpm) "
        "VALUES (?, 'garmin', 'running', ?)",
        (day, bpm),
    )


def _add_ride(conn, gid, *, sport="indoor_cycling", power=None, day="2026-03-01"):
    """Insert a cycling activity and its per-second power stream. Returns db_id."""
    power = [200.0] * 1300 if power is None else power
    cur = conn.execute(
        "INSERT INTO activities (source, source_activity_id, start_time, sport,"
        "duration_s, excluded) "
        "VALUES ('garmin', ?, ?, ?, ?, 0)",
        (gid, f"{day}T06:00:00+00:00", sport, float(len(power))),
    )
    aid = cur.lastrowid
    conn.executemany(
        "INSERT INTO activity_records (activity_id, timestamp, power_w) VALUES (?, ?, ?)",
        [(aid, f"{day}T06:{i // 60:02d}:{i % 60:02d}+00:00", p) for i, p in enumerate(power)],
    )
    return aid


def test_recompute_one_writes_friel_tt_cycling_row(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        aid = _add_ride(conn, 1)  # 1300 s @ 200 W → steady, FTP = 190
        conn.commit()
        recompute_one(conn, aid)
        row = conn.execute(
            "SELECT method, sport, lt_power_w, quality, activity_id FROM lt_estimates "
            "WHERE activity_id=?",
            (aid,),
        ).fetchone()
    assert row[0] == "friel_tt"
    assert row[1] == "cycling"
    assert abs(row[2] - 190.0) < 0.5  # 200 × 0.95
    assert row[3] == "ok"
    assert row[4] == aid


def test_recompute_one_recomputes_tss_with_local_ftp(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        aid = _add_ride(conn, 1)  # NP=200, FTP=190 → IF≈1.05, TSS≈ (1300/3600)*1.05^2*100
        conn.commit()
        recompute_one(conn, aid)
        np_w, ifac, tss, ftp = conn.execute(
            "SELECT np_power_w, intensity_factor, tss, ftp_at_activity FROM activities WHERE id=?",
            (aid,),
        ).fetchone()
    assert abs(np_w - 200.0) < 0.5
    assert abs(ftp - 190.0) < 0.5
    assert abs(ifac - 200.0 / 190.0) < 0.01
    # TSS = duration_h * IF^2 * 100 = (1300/3600) * (200/190)^2 * 100
    assert abs(tss - (1300 / 3600) * (200 / 190) ** 2 * 100) < 0.5


def test_short_ride_is_insufficient_no_row(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        aid = _add_ride(conn, 1, power=[300.0] * 100)  # 100 s → no usable window
        conn.commit()
        recompute_one(conn, aid)
        n = conn.execute(
            "SELECT COUNT(*) FROM lt_estimates WHERE activity_id=?", (aid,)
        ).fetchone()[0]
    assert n == 0


def test_run_backfill_is_idempotent(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        _add_ride(conn, 1, day="2026-03-01")
        _add_ride(conn, 2, day="2026-03-20")
        # outdoor ride with no power stream → not a target
        conn.execute(
            "INSERT INTO activities (source, source_activity_id, start_time, sport,"
            "duration_s, excluded) "
            "VALUES ('garmin', 3, '2026-03-05T06:00:00+00:00', 'road_biking', 3600, 0)"
        )
        conn.commit()

    n1 = run_backfill(db_path=db)
    n2 = run_backfill(db_path=db)
    assert n1 == 2  # two power rides, the outdoor one skipped
    assert n2 == 2  # re-run touches the same two
    with sqlite3.connect(db) as conn:
        rows = conn.execute(
            "SELECT COUNT(*) FROM lt_estimates WHERE method='friel_tt'"
        ).fetchone()[0]
    assert rows == 2  # replaced, not duplicated


def test_cycling_activities_with_power_excludes_no_power_and_excluded(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        a1 = _add_ride(conn, 1)
        # excluded ride with power → must be skipped
        a2 = _add_ride(conn, 2)
        conn.execute("UPDATE activities SET excluded=1 WHERE id=?", (a2,))
        conn.commit()
        ids = [r[0] for r in cycling_activities_with_power(conn)]
    assert ids == [a1]


def test_refresh_tss_uses_rolling_window_ftp(tmp_path: Path):
    # ride B is weaker but within 42 days of stronger ride A → B's TSS uses A's FTP
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        a = _add_ride(conn, 1, power=[220.0] * 1300, day="2026-03-01")  # strong, FTP≈209
        b = _add_ride(conn, 2, power=[150.0] * 1300, day="2026-03-20")  # weak, FTP≈142.5
        conn.commit()
        recompute_one(conn, a)
        recompute_one(conn, b)
        ftp_b = conn.execute(
            "SELECT ftp_at_activity FROM activities WHERE id=?", (b,)
        ).fetchone()[0]
    # within-window current FTP = max(209, 142.5) = 209, not B's own 142.5
    assert abs(ftp_b - 220.0 * 0.95) < 0.5


def test_store_lthr_ftp_writes_power_at_threshold(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        _add_garmin_lthr(conn, bpm=174)  # cycling LTHR = 174 - 5 = 169
        aid = _add_hr_power_ride(conn, 1)  # power = 2·hr + 10
        recompute_one(conn, aid)  # stores NP, computes power@LTHR
        row = conn.execute(
            "SELECT lt_power_w, lthr_bpm, quality, activity_id FROM lt_estimates "
            "WHERE method='hr_deflection' AND sport='cycling'"
        ).fetchone()
    assert row is not None
    assert abs(row[0] - (2 * 169 + 10)) < 3.0  # power @ cycling LTHR 169 ≈ 348 W
    assert row[1] == 169.0
    assert row[2] == "ok"
    assert row[3] is None  # daily snapshot, not tied to one ride


def test_tss_uses_power_at_lthr_when_hr_present(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        _add_garmin_lthr(conn, bpm=174)
        aid = _add_hr_power_ride(conn, 1)
        recompute_one(conn, aid)
        ftp_at = conn.execute(
            "SELECT ftp_at_activity FROM activities WHERE id=?", (aid,)
        ).fetchone()[0]
    assert abs(ftp_at - (2 * 169 + 10)) < 3.0  # TSS basis is power@LTHR, not best-20
