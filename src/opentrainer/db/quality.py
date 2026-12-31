"""Read-only data-quality scan over the tracker DB.

Pure query layer: takes an open connection, returns findings, never mutates.
Surfaced by the `doctor` CLI command.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from opentrainer.analysis import constants as C

RUN_SPORTS = tuple(sorted(C.RUN_SPORTS))

# Every typeKey with an assigned analysis treatment (grouped or deliberately
# ungrouped). Anything outside this set is a new Garmin type needing triage.
_CLASSIFIED_SPORTS = frozenset().union(*C.SPORT_GROUPS.values()) | C.KNOWN_OTHER_SPORTS

# Fastest/slowest believable pace for a >1 km run (s per km).
PACE_MIN_S_PER_KM = 120.0
PACE_MAX_S_PER_KM = 1200.0

# Faster than any human-powered average — a vehicle/GPS artifact that silently
# inflates every distance statistic (mileage, YoY, sport distribution).
SPEED_MAX_KMH = 50.0

WELLNESS_GAP_DAYS = 3

# Columns a dashboard page renders; being entirely NULL means the page shows
# an empty chart while everything looks healthy (silent data rot).
PAGE_DEPENDENT_COLUMNS = (
    ("daily_wellness", "resting_hr"),
    ("daily_wellness", "sleep_duration_s"),
    ("daily_wellness", "sleep_deep_s"),
    ("daily_wellness", "sleep_light_s"),
    ("daily_wellness", "sleep_rem_s"),
    ("daily_wellness", "sleep_score"),
)


@dataclass(frozen=True)
class Finding:
    check: str
    count: int
    detail: str


def _nonpositive_duration(conn: sqlite3.Connection) -> Finding | None:
    n = conn.execute(
        "SELECT COUNT(*) FROM activities "
        "WHERE excluded = 0 AND duration_s <= 0 AND distance_m > 0"
    ).fetchone()[0]
    if not n:
        return None
    return Finding("activities: duration<=0 with distance>0", n,
                   "likely bad imports; inspect with raw_json/fit_file_path")


def _inverted_hr(conn: sqlite3.Connection) -> Finding | None:
    n = conn.execute(
        "SELECT COUNT(*) FROM activities WHERE excluded = 0 "
        "AND max_hr IS NOT NULL AND avg_hr IS NOT NULL AND max_hr < avg_hr"
    ).fetchone()[0]
    if not n:
        return None
    return Finding("activities: max_hr < avg_hr", n, "inconsistent HR summary fields")


def _implausible_run_pace(conn: sqlite3.Connection) -> Finding | None:
    marks = ",".join("?" for _ in RUN_SPORTS)
    n = conn.execute(
        f"SELECT COUNT(*) FROM activities WHERE excluded = 0 AND sport IN ({marks}) "
        "AND distance_m > 1000 AND duration_s > 0 "
        "AND (duration_s / (distance_m / 1000.0) < ? OR duration_s / (distance_m / 1000.0) > ?)",
        (*RUN_SPORTS, PACE_MIN_S_PER_KM, PACE_MAX_S_PER_KM),
    ).fetchone()[0]
    if not n:
        return None
    return Finding(
        "runs: implausible pace", n,
        f"outside {PACE_MIN_S_PER_KM:.0f}-{PACE_MAX_S_PER_KM:.0f} s/km over >1 km",
    )


def _implausible_speed(conn: sqlite3.Connection) -> Finding | None:
    rows = conn.execute(
        "SELECT id, sport, start_time, "
        "distance_m / 1000.0 / (duration_s / 3600.0) AS kmh, "
        "source, source_activity_id "
        "FROM activities WHERE excluded = 0 AND duration_s > 600 AND distance_m > 0 "
        "AND distance_m / 1000.0 / (duration_s / 3600.0) > ?",
        (SPEED_MAX_KMH,),
    ).fetchall()
    if not rows:
        return None
    shown = "; ".join(
        f"{r[1]} {str(r[2])[:10]} ({r[3]:.0f} km/h, id {r[0]}, {r[4]}:{r[5]})"
        for r in rows[:3]
    )
    if len(rows) > 3:
        shown += "; ..."
    return Finding(
        "activities: implausible avg speed",
        len(rows),
        f"> {SPEED_MAX_KMH:.0f} km/h — vehicle/GPS artifact inflating distance stats: {shown}",
    )


def _unknown_sports(conn: sqlite3.Connection) -> Finding | None:
    rows = conn.execute(
        "SELECT sport, COUNT(*) FROM activities GROUP BY sport"
    ).fetchall()
    unknown = [(s, n) for s, n in rows if s not in _CLASSIFIED_SPORTS]
    if not unknown:
        return None
    shown = ", ".join(f"{s} ({n})" for s, n in unknown[:5])
    if len(unknown) > 5:
        shown += ", ..."
    return Finding(
        "activities: unclassified sport typeKey",
        sum(n for _, n in unknown),
        f"add to SPORT_GROUPS or KNOWN_OTHER_SPORTS in analysis.constants: {shown}",
    )


def _wellness_gaps(conn: sqlite3.Connection) -> Finding | None:
    rows = conn.execute("SELECT date FROM daily_wellness ORDER BY date").fetchall()
    dates = [date.fromisoformat(r[0]) for r in rows]
    gaps = []
    for prev, cur in zip(dates, dates[1:], strict=False):
        delta = (cur - prev).days
        if delta > WELLNESS_GAP_DAYS:
            gaps.append(f"{prev} -> {cur} ({delta}d)")
    if not gaps:
        return None
    shown = "; ".join(gaps[:3]) + ("; ..." if len(gaps) > 3 else "")
    return Finding(f"daily_wellness: gaps > {WELLNESS_GAP_DAYS}d", len(gaps), shown)


def _missing_raw_files(conn: sqlite3.Connection) -> Finding | None:
    rows = conn.execute("SELECT path FROM raw_files").fetchall()
    missing = []
    for (p,) in rows:
        path = Path(p)
        if not path.is_absolute():
            continue  # legacy relative entries: can't verify without a base
        if not path.exists():
            missing.append(path.name)
    if not missing:
        return None
    shown = ", ".join(missing[:5]) + (", ..." if len(missing) > 5 else "")
    return Finding("raw_files: path missing on disk", len(missing), shown)


def _all_null_page_columns(conn: sqlite3.Connection) -> list[Finding]:
    findings = []
    for table, column in PAGE_DEPENDENT_COLUMNS:
        total, filled = conn.execute(
            f"SELECT COUNT(*), COUNT({column}) FROM {table}"  # noqa: S608 - constants above
        ).fetchone()
        if total > 0 and filled == 0:
            findings.append(Finding(
                f"{table}.{column}: 100% NULL", total,
                "a dashboard page renders this column; chart will be empty",
            ))
    return findings


def _has_tables(conn: sqlite3.Connection, *names: str) -> bool:
    marks = ",".join("?" for _ in names)
    rows = conn.execute(
        f"SELECT name FROM sqlite_master WHERE type = 'table' AND name IN ({marks})",
        names,
    ).fetchall()
    return {row[0] for row in rows} == set(names)


def _future_active_health_events(conn: sqlite3.Connection) -> Finding | None:
    if not _has_tables(conn, "health_events"):
        return None
    n = conn.execute(
        "SELECT COUNT(*) FROM health_events WHERE end_date IS NULL AND start_date > ?",
        (date.today().isoformat(),),
    ).fetchone()[0]
    if not n:
        return None
    return Finding(
        "health_events: active event starts in future",
        n,
        "check start_date; future active events are not current recovery context",
    )


def _orphan_equipment_relations(conn: sqlite3.Connection) -> Finding | None:
    if not _has_tables(
        conn,
        "equipment_categories",
        "equipment_category_sports",
        "equipment_items",
        "equipment_defaults",
        "activity_equipment",
    ):
        return None
    queries = (
        """
        SELECT COUNT(*) FROM equipment_category_sports s
        LEFT JOIN equipment_categories c ON c.id = s.category_id
        WHERE c.id IS NULL
        """,
        """
        SELECT COUNT(*) FROM equipment_defaults d
        LEFT JOIN equipment_categories c ON c.id = d.category_id
        LEFT JOIN equipment_items i ON i.id = d.equipment_id
        WHERE c.id IS NULL OR i.id IS NULL
        """,
        """
        SELECT COUNT(*) FROM activity_equipment ae
        LEFT JOIN activities a ON a.id = ae.activity_id
        LEFT JOIN equipment_items i ON i.id = ae.equipment_id
        WHERE a.id IS NULL OR i.id IS NULL
        """,
    )
    count = sum(conn.execute(query).fetchone()[0] for query in queries)
    if not count:
        return None
    return Finding(
        "equipment: orphan relation",
        count,
        "foreign keys should prevent this; repair before using equipment defaults/history",
    )


def scan(conn: sqlite3.Connection) -> list[Finding]:
    """Run all quality checks; returns only non-empty findings."""
    findings = [
        _nonpositive_duration(conn),
        _inverted_hr(conn),
        _implausible_run_pace(conn),
        _implausible_speed(conn),
        _unknown_sports(conn),
        _wellness_gaps(conn),
        _missing_raw_files(conn),
        _future_active_health_events(conn),
        _orphan_equipment_relations(conn),
    ]
    out = [f for f in findings if f is not None]
    out.extend(_all_null_page_columns(conn))
    return out
