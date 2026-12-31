"""Allowlisted repository helpers for derived analysis snapshots.

Snapshot writes are intentionally separate from source/activity upserts. The
helpers validate provenance and finite numeric values before writing, use fixed
SQL column lists, and provide a savepoint-backed bundle/rebuild operation for
recovery from partial failures.
"""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime
from typing import Any

_ACTIVITY_COLUMNS = (
    "activity_id",
    "trimp",
    "trimp_method",
    "effective_vo2max",
    "vo2max_method",
    "aerobic_decoupling",
    "algorithm_version",
    "inputs_hash",
    "computed_at",
)
_ACTIVITY_REQUIRED = ("activity_id", "algorithm_version", "inputs_hash", "computed_at")
_ACTIVITY_NUMERIC = {
    "trimp",
    "effective_vo2max",
    "aerobic_decoupling",
}

_DAILY_COLUMNS = (
    "date",
    "ctl",
    "atl",
    "tsb",
    "ctl_pct_all_time_max",
    "atl_pct_all_time_max",
    "ac_ratio",
    "monotony",
    "training_strain",
    "effective_vo2max_shape",
    "marathon_shape",
    "recovery_score",
    "recovery_band",
    "algorithm_version",
    "computed_at",
)
_DAILY_REQUIRED = ("date", "algorithm_version", "computed_at")
_DAILY_NUMERIC = {
    "ctl",
    "atl",
    "tsb",
    "ctl_pct_all_time_max",
    "atl_pct_all_time_max",
    "ac_ratio",
    "monotony",
    "training_strain",
    "effective_vo2max_shape",
    "marathon_shape",
    "recovery_score",
}

# These tables are the raw/source side of the analysis contract.  Keeping this
# list here makes it possible for the low-level sync helpers to share one
# invalidation path without coupling them to a particular importer.
_SOURCE_TABLES = frozenset(
    {
        "activities",
        "activity_records",
        "activity_laps",
        "activity_zones",
        "activity_rr",
        "daily_wellness",
        "hrv_nightly",
        "training_status_daily",
        "intraday_hr",
        "intraday_stress",
        "intraday_spo2",
        "sleep_segments",
        "lt_estimates",
    }
)


def _increment_source_revision(conn: sqlite3.Connection) -> None:
    """Advance the source generation inside the caller's transaction."""

    try:
        cursor = conn.execute(
            "UPDATE analysis_state "
            "SET source_revision = source_revision + 1 WHERE id = 1"
        )
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc).lower():
            return
        raise
    if cursor.rowcount != 1:
        raise sqlite3.IntegrityError("analysis_state singleton row is missing")


def analysis_generation(conn: sqlite3.Connection) -> dict[str, Any]:
    """Read the singleton generation plus the observed invalidation boundary."""

    row = conn.execute(
        "SELECT source_revision, built_revision, last_built_as_of "
        "FROM analysis_state WHERE id = 1"
    ).fetchone()
    if row is None:
        raise sqlite3.IntegrityError("analysis_state singleton row is missing")
    invalidation = conn.execute(
        "SELECT COALESCE(MAX(id), 0) FROM analysis_invalidations"
    ).fetchone()
    assert invalidation is not None
    return {
        "source_revision": int(row[0]),
        "built_revision": int(row[1]),
        "last_built_as_of": str(row[2]) if row[2] is not None else None,
        "observed_invalidation_id": int(invalidation[0]),
    }


def mark_analysis_built(
    conn: sqlite3.Connection,
    *,
    source_revision: int,
    as_of: date,
) -> None:
    """Publish generation metadata only if the observed source is unchanged."""

    cursor = conn.execute(
        "UPDATE analysis_state "
        "SET built_revision = ?, last_built_as_of = ? "
        "WHERE id = 1 AND source_revision = ?",
        (source_revision, as_of.isoformat(), source_revision),
    )
    if cursor.rowcount != 1:
        raise sqlite3.OperationalError("analysis source revision changed during rebuild")


def mark_source_data_changed(
    conn: sqlite3.Connection,
    *,
    reason: str = "source_data_changed",
) -> None:
    """Mark all derived analysis as stale after a source write.

    Source writers often perform several INSERT/UPDATE/DELETE operations in one
    transaction.  A single durable, de-duplicated all-scope marker is enough to
    make every dependent reader return maintenance until the rebuild commits.
    The missing-table fallback keeps low-level sync tests and pre-v16 databases
    usable while they are being migrated.
    """

    _increment_source_revision(conn)
    try:
        conn.execute(
            """
            INSERT INTO analysis_invalidations (scope, reason, created_at)
            SELECT 'all', ?, ?
            WHERE NOT EXISTS (
                SELECT 1
                FROM analysis_invalidations
                WHERE scope = 'all' AND reason = ?
            )
            """,
            (reason, datetime.now(UTC).isoformat(), reason),
        )
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc).lower():
            raise


def mark_table_source_data_changed(
    conn: sqlite3.Connection,
    table: str,
    *,
    reason: str = "source_data_changed",
) -> None:
    """Validate a source table name and mark its dependent analysis stale."""

    if table in _SOURCE_TABLES:
        mark_source_data_changed(conn, reason=reason)


def mark_invalidated(
    conn: sqlite3.Connection,
    *,
    scope: str,
    reason: str,
    activity_id: int | None = None,
    from_date: date | str | None = None,
) -> None:
    """Record a durable reason why derived snapshots must be rebuilt."""

    if scope not in {"all", "daily", "activity"}:
        raise ValueError(f"invalid analysis invalidation scope: {scope}")
    if scope == "all" and (activity_id is not None or from_date is not None):
        raise ValueError("an all-scope invalidation cannot target a date or activity")
    if scope in {"daily", "activity"} and from_date is None:
        raise ValueError(f"{scope}-scope invalidation requires from_date")
    if scope == "activity" and activity_id is None:
        raise ValueError("activity-scope invalidation requires activity_id")
    if scope == "daily" and activity_id is not None:
        raise ValueError("daily-scope invalidation cannot target an activity")
    _increment_source_revision(conn)
    date_value = from_date.isoformat() if isinstance(from_date, date) else from_date
    conn.execute(
        """
        INSERT INTO analysis_invalidations (
            scope, activity_id, from_date, reason, created_at
        ) VALUES (?, ?, ?, ?, ?)
        """,
        (scope, activity_id, date_value, reason, datetime.now(UTC).isoformat()),
    )


def clear_invalidations(
    conn: sqlite3.Connection,
    from_date: date | None = None,
    *,
    through_id: int | None = None,
) -> None:
    """Clear invalidations resolved by a successful full or windowed rebuild."""

    id_predicate = "" if through_id is None else " AND id <= ?"
    id_params: tuple[Any, ...] = () if through_id is None else (through_id,)
    if from_date is None:
        conn.execute(
            "DELETE FROM analysis_invalidations WHERE 1 = 1" + id_predicate,
            id_params,
        )
        return
    conn.execute(
        """
        DELETE FROM analysis_invalidations
        WHERE scope <> 'all' AND from_date >= ?
        """
        + id_predicate,
        (from_date.isoformat(), *id_params),
    )


def has_unresolved_invalidations(
    conn: sqlite3.Connection, from_date: date | None = None
) -> bool:
    """Return whether a rebuild output still has an invalidation to resolve.

    Windowed rebuilds are intentionally conservative: an invalidation outside
    the rebuilt window is retained and prevents a false "current" result until
    a full rebuild resolves it.
    """

    del from_date
    row = conn.execute("SELECT 1 FROM analysis_invalidations LIMIT 1").fetchone()
    return row is not None


def snapshot_freshness(
    conn: sqlite3.Connection,
    *,
    algorithm_version: str,
    from_date: date | None = None,
    to_date: date | None = None,
    include_daily: bool = False,
    include_activity: bool = False,
    activity_id: int | None = None,
) -> dict[str, Any]:
    """Return the shared freshness judgment used by dashboard readers.

    Invalidations are append-only until a successful rebuild. Version checks
    are range-aware so a stale snapshot outside a requested panel does not
    block an otherwise current response.
    """

    reasons: list[str] = []
    source_revision: int | None = None
    built_revision: int | None = None
    last_built_as_of: str | None = None
    latest_date: date | None = None

    def add(reason: str) -> None:
        if reason not in reasons:
            reasons.append(reason)

    try:
        generation = analysis_generation(conn)
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc).lower():
            raise
        generation = None
        add("analysis_generation_state_missing")
    if generation is not None:
        source_revision = int(generation["source_revision"])
        built_revision = int(generation["built_revision"])
        last_built_as_of = generation["last_built_as_of"]
        if source_revision != built_revision:
            add("analysis_source_revision_not_built")

    try:
        invalidations = conn.execute(
            """
            SELECT scope, activity_id, from_date, reason
            FROM analysis_invalidations
            ORDER BY id
            """
        ).fetchall()
    except sqlite3.OperationalError as exc:
        if "no such table" not in str(exc).lower():
            raise
        invalidations = []
        add("analysis_invalidation_state_missing")

    for row in invalidations:
        scope = str(row[0])
        invalidation_activity = row[1]
        invalidation_date = (
            date.fromisoformat(str(row[2])) if row[2] is not None else None
        )
        if to_date is not None and invalidation_date is not None and invalidation_date > to_date:
            continue
        if scope == "all":
            add(str(row[3]))
            continue
        if scope in {"daily", "activity"} and include_daily:
            add(str(row[3]))
            continue
        if (
            scope == "activity"
            and include_activity
            and (activity_id is None or int(invalidation_activity) == activity_id)
        ):
            add(str(row[3]))

    if include_daily:
        predicates = ["algorithm_version <> ?"]
        params: list[Any] = [algorithm_version]
        if from_date is not None:
            predicates.append("date >= ?")
            params.append(from_date.isoformat())
        if to_date is not None:
            predicates.append("date <= ?")
            params.append(to_date.isoformat())
        try:
            row = conn.execute(
                "SELECT 1 FROM daily_analysis WHERE " + " AND ".join(predicates) + " LIMIT 1",
                params,
            ).fetchone()
        except sqlite3.OperationalError as exc:
            if "no such table" not in str(exc).lower():
                raise
            row = (1,)
        if row is not None:
            add("daily_algorithm_version_mismatch")

        if to_date is not None:
            try:
                latest_row = conn.execute("SELECT MAX(date) FROM daily_analysis").fetchone()
            except sqlite3.OperationalError as exc:
                if "no such table" not in str(exc).lower():
                    raise
                latest_row = None
            latest_date = (
                date.fromisoformat(str(latest_row[0]))
                if latest_row is not None and latest_row[0] is not None
                else None
            )
            if latest_date is None:
                add("daily_snapshot_missing")
            elif latest_date < to_date:
                add("daily_snapshot_not_covered")

    if include_activity:
        predicates = ["aa.algorithm_version <> ?"]
        params = [algorithm_version]
        if activity_id is not None:
            predicates.append("aa.activity_id = ?")
            params.append(activity_id)
        else:
            predicates.extend(
                [
                    "a.id = aa.activity_id",
                    "substr(a.start_time, 1, 10) >= ?",
                ]
            )
            params.append((from_date or date.min).isoformat())
            if to_date is not None:
                predicates.append("substr(a.start_time, 1, 10) <= ?")
                params.append(to_date.isoformat())
        try:
            row = conn.execute(
                "SELECT 1 FROM activity_analysis AS aa "
                + ("JOIN activities AS a ON a.id = aa.activity_id " if activity_id is None else "")
                + "WHERE "
                + " AND ".join(predicates)
                + " LIMIT 1",
                params,
            ).fetchone()
        except sqlite3.OperationalError as exc:
            if "no such table" not in str(exc).lower():
                raise
            row = (1,)
        if row is not None:
            add("activity_algorithm_version_mismatch")

    return {
        "status": "stale" if reasons else "current",
        "reasons": reasons,
        "latest_snapshot_date": latest_date.isoformat() if latest_date is not None else None,
        "requested_date": to_date.isoformat() if to_date is not None else None,
        "source_revision": source_revision,
        "built_revision": built_revision,
        "last_built_as_of": last_built_as_of,
    }


def _validated_values(
    row: Mapping[str, Any],
    columns: tuple[str, ...],
    required: tuple[str, ...],
    numeric: set[str],
) -> tuple[Any, ...]:
    unknown = set(row) - set(columns)
    if unknown:
        raise ValueError(f"unknown snapshot fields: {sorted(unknown)}")
    missing = [
        key
        for key in required
        if key not in row
        or row[key] is None
        or (isinstance(row[key], str) and not row[key].strip())
    ]
    if missing:
        raise ValueError(f"missing snapshot fields: {missing}")
    for key in numeric:
        value = row.get(key)
        if value is None:
            continue
        try:
            finite = math.isfinite(float(value))
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"snapshot field {key} must be numeric and finite") from exc
        if not finite:
            raise ValueError(f"snapshot field {key} must be numeric and finite")
    return tuple(row.get(key) for key in columns)


def _activity_values(row: Mapping[str, Any]) -> tuple[Any, ...]:
    return _validated_values(row, _ACTIVITY_COLUMNS, _ACTIVITY_REQUIRED, _ACTIVITY_NUMERIC)


def _daily_values(row: Mapping[str, Any]) -> tuple[Any, ...]:
    return _validated_values(row, _DAILY_COLUMNS, _DAILY_REQUIRED, _DAILY_NUMERIC)


def _upsert(
    conn: sqlite3.Connection,
    table: str,
    columns: tuple[str, ...],
    values: tuple[Any, ...],
    conflict_column: str,
) -> None:
    assignments = ", ".join(
        f"{column}=excluded.{column}" for column in columns if column != conflict_column
    )
    placeholders = ", ".join("?" for _ in columns)
    conn.execute(
        f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders}) "
        f"ON CONFLICT({conflict_column}) DO UPDATE SET {assignments}",
        values,
    )


def replace_activity_analysis(conn: sqlite3.Connection, row: Mapping[str, Any]) -> None:
    """Insert or replace one activity snapshot after validation."""

    _upsert(conn, "activity_analysis", _ACTIVITY_COLUMNS, _activity_values(row), "activity_id")


def replace_daily_analysis(conn: sqlite3.Connection, row: Mapping[str, Any]) -> None:
    """Insert or replace one daily snapshot after validation."""

    _upsert(conn, "daily_analysis", _DAILY_COLUMNS, _daily_values(row), "date")


def _validated_bundle(
    activity_rows: Iterable[Mapping[str, Any]], daily_rows: Iterable[Mapping[str, Any]]
) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    """Validate every row before opening a write savepoint."""

    return (
        [_activity_values(row) for row in activity_rows],
        [_daily_values(row) for row in daily_rows],
    )


def _write_bundle(
    conn: sqlite3.Connection,
    activity_values: list[tuple[Any, ...]],
    daily_values: list[tuple[Any, ...]],
) -> None:
    for values in activity_values:
        _upsert(conn, "activity_analysis", _ACTIVITY_COLUMNS, values, "activity_id")
    for values in daily_values:
        _upsert(conn, "daily_analysis", _DAILY_COLUMNS, values, "date")


def replace_snapshot_bundle(
    conn: sqlite3.Connection,
    activity_rows: Iterable[Mapping[str, Any]],
    daily_rows: Iterable[Mapping[str, Any]],
) -> None:
    """Atomically upsert an activity/daily snapshot bundle."""

    activity_values, daily_values = _validated_bundle(activity_rows, daily_rows)
    conn.execute("SAVEPOINT analysis_snapshot_bundle")
    try:
        _write_bundle(conn, activity_values, daily_values)
        conn.execute("RELEASE SAVEPOINT analysis_snapshot_bundle")
    except Exception:
        conn.execute("ROLLBACK TO SAVEPOINT analysis_snapshot_bundle")
        conn.execute("RELEASE SAVEPOINT analysis_snapshot_bundle")
        raise


def rebuild_analysis(
    conn: sqlite3.Connection,
    activity_rows: Iterable[Mapping[str, Any]],
    daily_rows: Iterable[Mapping[str, Any]],
    preserve_before: date | None = None,
) -> None:
    """Replace snapshots in one savepoint, optionally preserving earlier rows."""

    activity_values, daily_values = _validated_bundle(activity_rows, daily_rows)
    conn.execute("SAVEPOINT analysis_snapshot_rebuild")
    try:
        if preserve_before is None:
            conn.execute("DELETE FROM activity_analysis")
            conn.execute("DELETE FROM daily_analysis")
        else:
            before = preserve_before.isoformat()
            conn.execute(
                "DELETE FROM activity_analysis WHERE activity_id IN "
                "(SELECT id FROM activities WHERE substr(start_time, 1, 10) >= ?)",
                (before,),
            )
            activity_ids = [int(values[0]) for values in activity_values]
            if activity_ids:
                placeholders = ", ".join("?" for _ in activity_ids)
                conn.execute(
                    f"DELETE FROM activity_analysis WHERE activity_id IN ({placeholders})",
                    activity_ids,
                )
            conn.execute("DELETE FROM daily_analysis WHERE date >= ?", (before,))
        _write_bundle(conn, activity_values, daily_values)
        conn.execute("RELEASE SAVEPOINT analysis_snapshot_rebuild")
    except Exception:
        conn.execute("ROLLBACK TO SAVEPOINT analysis_snapshot_rebuild")
        conn.execute("RELEASE SAVEPOINT analysis_snapshot_rebuild")
        raise
