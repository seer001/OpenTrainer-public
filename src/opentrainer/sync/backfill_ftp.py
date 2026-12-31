"""Compute cycling FTP from ride power, and recompute power-based TSS.

Local-only (no Garmin API). The athlete rides mostly steady endurance and rarely
does maximal efforts, so a max-effort estimate (best-20min × 0.95) just measures
easy power. The headline FTP is therefore **power at the lactate-threshold HR**:
the per-second HR↔power relationship pooled across rides, read at the cycling
LTHR (`metrics.ftp_at_lthr`). That is the power-at-lactate-threshold definition
of FTP — and needs no test effort. Stored as an `lt_estimates` row
(method='hr_deflection', sport='cycling').

Each ride's best-20min proxy is still recorded (method='friel_tt') as a per-ride
power-curve marker and a fallback FTP when a ride/DB has no HR. Normalized Power
is stored per ride; IF/TSS are recomputed against the current FTP.

Why this exists: Garmin's biometric `functionalThresholdPower` is a *running*
power threshold (its own formula), and Garmin's auto cycling FTP is empty here,
so the bike FTP must be derived from actual rides.
"""

from __future__ import annotations

import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pandas as pd

from opentrainer.analysis import constants as C
from opentrainer.analysis import metrics
from opentrainer.db.analysis_snapshots import mark_source_data_changed
from opentrainer.sync.upsert import replace_lt_estimate

_FTP_WINDOW_DAYS = 42


def cycling_activities_with_power(conn: sqlite3.Connection) -> list[tuple[int, str, float]]:
    """(db_id, start_time, duration_s) for non-excluded cycle rides with power, oldest first."""
    placeholders = ", ".join("?" * len(C.CYCLE_SPORTS))
    rows = conn.execute(
        f"""
        SELECT a.id, a.start_time, a.duration_s
        FROM activities a
        WHERE a.sport IN ({placeholders}) AND a.excluded = 0
          AND EXISTS (
              SELECT 1 FROM activity_records r
              WHERE r.activity_id = a.id AND r.power_w IS NOT NULL
          )
        ORDER BY a.start_time
        """,
        tuple(C.CYCLE_SPORTS),
    ).fetchall()
    return [(int(i), str(st), float(d or 0.0)) for i, st, d in rows]


def _ride_power(conn: sqlite3.Connection, db_id: int) -> list[float]:
    rows = conn.execute(
        "SELECT power_w FROM activity_records WHERE activity_id = ? ORDER BY timestamp",
        (db_id,),
    ).fetchall()
    return [r[0] for r in rows]


def _store_proxy(
    conn: sqlite3.Connection, db_id: int, start_time: str, duration_s: float
) -> str | None:
    """Store one ride's Normalized Power and best-20min FTP-proxy (method='friel_tt').

    NP is stored for every ride (it drives TSS). The proxy row is written only for
    rides with a usable sustained effort; otherwise any stale row is cleared.
    Returns the proxy quality, or None when insufficient.
    """
    power = _ride_power(conn, db_id)
    np_w = metrics.normalized_power(power)
    current_np = conn.execute(
        "SELECT np_power_w FROM activities WHERE id = ?", (db_id,)
    ).fetchone()
    if current_np is None or current_np[0] != np_w:
        conn.execute("UPDATE activities SET np_power_w = ? WHERE id = ?", (np_w, db_id))
        mark_source_data_changed(conn)
    mmp = metrics.mean_max_power(power)
    ftp, quality, _note = metrics.ftp_from_ride(mmp, int(duration_s))
    if ftp is None:
        existing = conn.execute(
            "SELECT 1 FROM lt_estimates WHERE activity_id = ? AND method = 'friel_tt'",
            (db_id,),
        ).fetchone()
        if existing is not None:
            conn.execute(
                "DELETE FROM lt_estimates WHERE activity_id = ? AND method = 'friel_tt'",
                (db_id,),
            )
            mark_source_data_changed(conn)
        return None
    replace_lt_estimate(
        conn,
        {
            "date": start_time[:10],
            "activity_id": db_id,
            "method": "friel_tt",
            "sport": "cycling",
            "lt_power_w": ftp,
            "quality": quality,
        },
    )
    return quality


def _cycling_lthr(conn: sqlite3.Connection) -> float | None:
    """Cycling LTHR = latest Garmin (running) LTHR minus the run→bike offset."""
    row = conn.execute(
        "SELECT lthr_bpm FROM lt_estimates WHERE method = 'garmin' AND lthr_bpm IS NOT NULL "
        "ORDER BY date DESC LIMIT 1"
    ).fetchone()
    if row is None or row[0] is None:
        return None
    return float(row[0]) - metrics.CYCLING_LTHR_OFFSET


def _pooled_hr_power(conn: sqlite3.Connection) -> pd.DataFrame:
    placeholders = ", ".join("?" * len(C.CYCLE_SPORTS))
    return pd.read_sql(
        f"""
        SELECT r.hr, r.power_w FROM activity_records r
        JOIN activities a ON a.id = r.activity_id
        WHERE a.sport IN ({placeholders}) AND a.excluded = 0
          AND r.hr IS NOT NULL AND r.power_w IS NOT NULL
        """,
        conn,
        params=tuple(C.CYCLE_SPORTS),
    )


def compute_lthr_ftp(conn: sqlite3.Connection) -> tuple[float, float, str, int] | None:
    """Power at cycling LTHR from pooled HR↔power. (ftp_w, lthr, quality, n) or None."""
    lthr = _cycling_lthr(conn)
    if lthr is None:
        return None
    ftp, n, quality = metrics.ftp_at_lthr(_pooled_hr_power(conn), lthr)
    if ftp is None:
        return None
    return ftp, lthr, quality, n


def store_lthr_ftp(conn: sqlite3.Connection) -> float | None:
    """Write the current power-at-LTHR FTP as an lt_estimates 'hr_deflection' row."""
    res = compute_lthr_ftp(conn)
    if res is None:
        return None
    ftp, lthr, quality, _n = res
    last_date = conn.execute(
        f"SELECT MAX(date(start_time)) FROM activities WHERE sport IN "
        f"({', '.join('?' * len(C.CYCLE_SPORTS))})",
        tuple(C.CYCLE_SPORTS),
    ).fetchone()[0]
    replace_lt_estimate(
        conn,
        {
            "date": last_date,
            "activity_id": None,
            "method": "hr_deflection",
            "sport": "cycling",
            "lthr_bpm": lthr,
            "lt_power_w": ftp,
            "quality": quality,
        },
    )
    return ftp


def current_ftp(conn: sqlite3.Connection) -> float | None:
    """Best available current cycling FTP: power-at-LTHR, else best-20min rolling max."""
    res = compute_lthr_ftp(conn)
    if res is not None:
        return res[0]
    proxies = pd.read_sql(
        "SELECT date, lt_power_w FROM lt_estimates WHERE method = 'friel_tt'", conn
    )
    trend = metrics.cycling_ftp_trend(proxies, _FTP_WINDOW_DAYS)
    return float(trend.iloc[-1]) if not trend.empty else None


def refresh_tss(conn: sqlite3.Connection) -> None:
    """Recompute IF/TSS/ftp_at_activity for every cycle ride from the current FTP.

    TSS = duration_h · IF² · 100 with IF = NP / FTP. FTP is the single current
    estimate (power-at-LTHR), so a ride's load is measured against present fitness.
    """
    ftp = current_ftp(conn)
    if ftp is None or ftp <= 0:
        return
    placeholders = ", ".join("?" * len(C.CYCLE_SPORTS))
    rides = conn.execute(
        f"""
        SELECT id, duration_s, np_power_w FROM activities
        WHERE sport IN ({placeholders}) AND np_power_w IS NOT NULL AND duration_s > 0
        """,
        tuple(C.CYCLE_SPORTS),
    ).fetchall()
    changed = False
    for db_id, duration_s, np_w in rides:
        ifac = np_w / ftp
        tss = (duration_s / 3600.0) * ifac * ifac * 100.0
        current = conn.execute(
            "SELECT intensity_factor, tss, ftp_at_activity FROM activities WHERE id = ?",
            (db_id,),
        ).fetchone()
        if current is not None and current == (ifac, tss, ftp):
            continue
        conn.execute(
            "UPDATE activities SET intensity_factor = ?, tss = ?, ftp_at_activity = ? "
            "WHERE id = ?",
            (ifac, tss, ftp, db_id),
        )
        changed = True
    if changed:
        mark_source_data_changed(conn)


def recompute_one(conn: sqlite3.Connection, db_id: int) -> str | None:
    """Recompute one ride's NP/proxy, refresh the FTP estimate and all cycling TSS."""
    row = conn.execute(
        "SELECT start_time, duration_s FROM activities WHERE id = ?", (db_id,)
    ).fetchone()
    if row is None:
        return None
    quality = _store_proxy(conn, db_id, row[0], row[1] or 0.0)
    store_lthr_ftp(conn)
    refresh_tss(conn)
    return quality


def run_backfill(*, db_path: Path, strict: bool = False) -> int:
    """Store per-ride NP/proxy, compute power-at-LTHR FTP, refresh TSS. Idempotent.

    Returns #rides that yielded a best-20min proxy.  Normal maintenance skips
    one malformed ride; archive replay uses strict mode so any projection
    failure rolls back and blocks reconciliation.
    """
    written = 0
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        for db_id, start_time, duration_s in cycling_activities_with_power(conn):
            try:
                if _store_proxy(conn, db_id, start_time, duration_s) is not None:
                    written += 1
            except Exception as exc:  # one bad ride must not abort normal maintenance
                if strict:
                    raise
                print(f"skip ftp {db_id}: {exc}", file=sys.stderr)
        store_lthr_ftp(conn)
        refresh_tss(conn)
        conn.commit()
    return written
