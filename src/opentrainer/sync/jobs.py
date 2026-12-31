"""Durable, resumable sync-job state machine backed by SQLite."""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Callable, Iterable
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

JobHandler = Callable[[str, str, dict[str, Any]], dict[str, Any]]
_PER_ITEM_CURSOR_DOMAINS = frozenset(
    {"activity_records", "activity_laps", "activity_zones"}
)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _decode(value: str | None, fallback: Any) -> Any:
    if value is None:
        return fallback
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return fallback


def submit_job(
    db_path: Path,
    *,
    operation: str,
    items: Iterable[tuple[str, str]],
    submitted_by: str,
    parameters: dict[str, Any] | None = None,
    requested_from: date | None = None,
    requested_through: date | None = None,
) -> dict[str, Any]:
    """Persist a queued job and all item boundaries before any work starts."""

    item_list = list(items)
    if not item_list:
        raise ValueError("a durable sync job requires at least one item")
    if len(set(item_list)) != len(item_list):
        raise ValueError("sync job items must be unique by domain and item key")
    if requested_from and requested_through and requested_from > requested_through:
        raise ValueError("requested_from must not be after requested_through")

    key = str(uuid.uuid4())
    submitted_at = _now()
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.execute(
            """
            INSERT INTO sync_jobs (
                job_key, operation, submitted_by, status, submitted_at,
                requested_from, requested_through, parameters_json, total_items
            ) VALUES (?, ?, ?, 'queued', ?, ?, ?, ?, ?)
            """,
            (
                key,
                operation,
                submitted_by,
                submitted_at,
                requested_from.isoformat() if requested_from else None,
                requested_through.isoformat() if requested_through else None,
                json.dumps(parameters or {}, ensure_ascii=False, sort_keys=True),
                len(item_list),
            ),
        )
        assert cursor.lastrowid is not None
        job_id = int(cursor.lastrowid)
        conn.executemany(
            "INSERT INTO sync_job_items "
            "(job_id, ordinal, domain, item_key, status) "
            "VALUES (?, ?, ?, ?, 'pending')",
            [
                (job_id, ordinal, domain, item_key)
                for ordinal, (domain, item_key) in enumerate(item_list)
            ],
        )
    job = get_job(db_path, job_id)
    assert job is not None
    return job


def append_job_items(
    db_path: Path,
    job_id: int,
    items: Iterable[tuple[str, str]],
    *,
    before_domain: str | None = None,
) -> int:
    """Append newly discovered durable boundaries to a queued/running job.

    Activity IDs are not known until Garmin's range index has been fetched.
    This operation records their component boundaries atomically and moves the
    analysis item behind them before the worker can select its next item.
    Existing ``(domain, item_key)`` pairs are retained so resuming discovery is
    idempotent and never resets successful component evidence.
    """

    requested = list(items)
    if len(set(requested)) != len(requested):
        raise ValueError("appended sync job items must be unique")
    if not requested:
        return 0

    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT status FROM sync_jobs WHERE id = ?", (job_id,)
        ).fetchone()
        if row is None:
            raise KeyError(job_id)
        if row[0] not in {"queued", "running"}:
            raise ValueError(f"job {job_id} cannot accept items from status {row[0]}")

        existing = {
            (str(domain), str(item_key))
            for domain, item_key in conn.execute(
                "SELECT domain, item_key FROM sync_job_items WHERE job_id = ?",
                (job_id,),
            )
        }
        new_items = [item for item in requested if item not in existing]
        if not new_items:
            return 0

        boundary: int | None = None
        if before_domain is not None:
            hit = conn.execute(
                "SELECT MIN(ordinal) FROM sync_job_items "
                "WHERE job_id = ? AND domain = ?",
                (job_id, before_domain),
            ).fetchone()
            if hit is not None and hit[0] is not None:
                boundary = int(hit[0])
        if boundary is None:
            hit = conn.execute(
                "SELECT COALESCE(MAX(ordinal), -1) + 1 "
                "FROM sync_job_items WHERE job_id = ?",
                (job_id,),
            ).fetchone()
            boundary = int(hit[0]) if hit is not None else 0

        conn.execute(
            "UPDATE sync_job_items SET ordinal = ordinal + ? "
            "WHERE job_id = ? AND ordinal >= ?",
            (len(new_items), job_id, boundary),
        )
        conn.executemany(
            "INSERT INTO sync_job_items "
            "(job_id, ordinal, domain, item_key, status) "
            "VALUES (?, ?, ?, ?, 'pending')",
            [
                (job_id, boundary + offset, domain, item_key)
                for offset, (domain, item_key) in enumerate(new_items)
            ],
        )
        conn.execute(
            "UPDATE sync_jobs SET total_items = total_items + ? WHERE id = ?",
            (len(new_items), job_id),
        )
    return len(new_items)


def _job_row(row: sqlite3.Row) -> dict[str, Any]:
    result = dict(row)
    result["parameters"] = _decode(result.pop("parameters_json"), {})
    return result


def _item_row(row: sqlite3.Row) -> dict[str, Any]:
    result = dict(row)
    result["result"] = _decode(result.pop("result_json"), None)
    return result


def get_job(db_path: Path, job_id: int) -> dict[str, Any] | None:
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM sync_jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            return None
        job = _job_row(row)
        job["items"] = [
            _item_row(item)
            for item in conn.execute(
                "SELECT * FROM sync_job_items WHERE job_id = ? ORDER BY ordinal, id",
                (job_id,),
            ).fetchall()
        ]
        return job


def list_jobs(
    db_path: Path,
    *,
    limit: int = 50,
    status: str | None = None,
) -> list[dict[str, Any]]:
    if limit < 1 or limit > 500:
        raise ValueError("limit must be between 1 and 500")
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.row_factory = sqlite3.Row
        if status is None:
            rows = conn.execute(
                "SELECT * FROM sync_jobs ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM sync_jobs WHERE status = ? ORDER BY id DESC LIMIT ?",
                (status, limit),
            ).fetchall()
    return [_job_row(row) for row in rows]


def request_cancel(db_path: Path, job_id: int) -> dict[str, Any]:
    """Request cancellation; workers observe it only between item boundaries."""

    with closing(sqlite3.connect(db_path)) as conn, conn:
        cursor = conn.execute(
            "UPDATE sync_jobs SET cancel_requested_at = COALESCE(cancel_requested_at, ?) "
            "WHERE id = ? AND status IN ('queued', 'running')",
            (_now(), job_id),
        )
        if cursor.rowcount == 0:
            exists = conn.execute(
                "SELECT 1 FROM sync_jobs WHERE id = ?", (job_id,)
            ).fetchone()
            if exists is None:
                raise KeyError(job_id)
    job = get_job(db_path, job_id)
    assert job is not None
    return job


def resume_job(db_path: Path, job_id: int) -> dict[str, Any]:
    """Requeue only unfinished items while preserving successful evidence."""

    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT status FROM sync_jobs WHERE id = ?", (job_id,)
        ).fetchone()
        if row is None:
            raise KeyError(job_id)
        if row[0] not in {"running", "partial", "failed", "cancelled"}:
            raise ValueError(f"job {job_id} is not resumable from status {row[0]}")
        conn.execute(
            "UPDATE sync_job_items SET status = 'pending', started_at = NULL, "
            "ended_at = NULL, cursor_after = NULL, error_code = NULL, "
            "error_message = NULL, result_json = NULL "
            "WHERE job_id = ? AND status IN ('failed', 'cancelled', 'running')",
            (job_id,),
        )
        pending = int(
            conn.execute(
                "SELECT COUNT(*) FROM sync_job_items "
                "WHERE job_id = ? AND status = 'pending'",
                (job_id,),
            ).fetchone()[0]
        )
        if pending == 0:
            raise ValueError(f"job {job_id} has no unfinished items")
        completed = int(
            conn.execute(
                "SELECT COUNT(*) FROM sync_job_items "
                "WHERE job_id = ? AND status IN ('success', 'skipped')",
                (job_id,),
            ).fetchone()[0]
        )
        conn.execute(
            "UPDATE sync_jobs SET status = 'queued', started_at = NULL, ended_at = NULL, "
            "cancel_requested_at = NULL, completed_items = ?, failed_items = 0, "
            "error_code = NULL, error_message = NULL WHERE id = ?",
            (completed, job_id),
        )
    job = get_job(db_path, job_id)
    assert job is not None
    return job


def _cancel_at_boundary(conn: sqlite3.Connection, job_id: int) -> bool:
    requested = conn.execute(
        "SELECT cancel_requested_at FROM sync_jobs WHERE id = ?", (job_id,)
    ).fetchone()
    if requested is None:
        raise KeyError(job_id)
    if requested[0] is None:
        return False
    now = _now()
    conn.execute(
        "UPDATE sync_job_items SET status = 'cancelled', ended_at = ? "
        "WHERE job_id = ? AND status = 'pending'",
        (now, job_id),
    )
    conn.execute(
        "UPDATE sync_jobs SET status = 'cancelled', ended_at = ?, "
        "completed_items = ("
        "  SELECT COUNT(*) FROM sync_job_items "
        "  WHERE job_id = ? AND status IN ('success', 'skipped')"
        "), failed_items = ("
        "  SELECT COUNT(*) FROM sync_job_items "
        "  WHERE job_id = ? AND status = 'failed'"
        ") WHERE id = ?",
        (now, job_id, job_id, job_id),
    )
    conn.commit()
    return True


def _finish_job(conn: sqlite3.Connection, job_id: int) -> None:
    counts = {
        str(row[0]): int(row[1])
        for row in conn.execute(
            "SELECT status, COUNT(*) FROM sync_job_items "
            "WHERE job_id = ? GROUP BY status",
            (job_id,),
        )
    }
    partial_marker = conn.execute(
        "SELECT 1 FROM sync_job_items "
        "WHERE job_id = ? AND error_code = 'partial' LIMIT 1",
        (job_id,),
    ).fetchone()
    succeeded = counts.get("success", 0) + counts.get("skipped", 0)
    failed = counts.get("failed", 0)
    if failed:
        status = "partial" if succeeded or partial_marker is not None else "failed"
    else:
        status = "success"
    conn.execute(
        "UPDATE sync_jobs SET status = ?, ended_at = ?, completed_items = ?, "
        "failed_items = ?, error_code = ?, error_message = ? WHERE id = ?",
        (
            status,
            _now(),
            succeeded,
            failed,
            "item_failures" if failed else None,
            f"{failed} item(s) failed" if failed else None,
            job_id,
        ),
    )
    conn.commit()


def _cursor_key_for_item(domain: str, item_key: str) -> str:
    if domain in _PER_ITEM_CURSOR_DOMAINS:
        return item_key
    return "default"


def run_job(db_path: Path, job_id: int, handler: JobHandler) -> dict[str, Any]:
    """Run pending items synchronously; the caller chooses thread/process policy."""

    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT status, parameters_json FROM sync_jobs WHERE id = ?", (job_id,)
        ).fetchone()
        if row is None:
            raise KeyError(job_id)
        if row["status"] != "queued":
            raise ValueError(f"job {job_id} cannot run from status {row['status']}")
        parameters = _decode(row["parameters_json"], {})
        conn.execute(
            "UPDATE sync_jobs SET status = 'running', started_at = ?, ended_at = NULL "
            "WHERE id = ?",
            (_now(), job_id),
        )
        conn.commit()

        while True:
            item = conn.execute(
                "SELECT id, domain, item_key FROM sync_job_items "
                "WHERE job_id = ? AND status = 'pending' "
                "ORDER BY ordinal, id LIMIT 1",
                (job_id,),
            ).fetchone()
            if item is None:
                _finish_job(conn, job_id)
                break
            if _cancel_at_boundary(conn, job_id):
                break
            item_id = int(item["id"])
            started = _now()
            item_domain = str(item["domain"])
            item_key = str(item["item_key"])
            cursor_key = _cursor_key_for_item(item_domain, item_key)
            cursor = conn.execute(
                "SELECT cursor_value FROM sync_cursors "
                "WHERE domain = ? AND cursor_key = ?",
                (item_domain, cursor_key),
            ).fetchone()
            conn.execute(
                "UPDATE sync_job_items SET status = 'running', attempts = attempts + 1, "
                "started_at = ?, ended_at = NULL, cursor_before = ? WHERE id = ?",
                (started, cursor[0] if cursor is not None else None, item_id),
            )
            conn.commit()
            try:
                result = handler(
                    item_domain,
                    item_key,
                    dict(parameters),
                )
                outcome = str(result.get("status", "success"))
                if outcome not in {"success", "partial", "failed"}:
                    raise ValueError(f"handler returned invalid status {outcome}")
                success = outcome == "success"
                conn.execute(
                    "UPDATE sync_job_items SET status = ?, ended_at = ?, "
                    "cursor_after = ?, error_code = ?, error_message = ?, "
                    "result_json = ? WHERE id = ?",
                    (
                        "success" if success else "failed",
                        _now(),
                        result.get("cursor_after"),
                        (
                            None
                            if success
                            else str(result.get("error_code") or outcome)
                        ),
                        result.get("error"),
                        json.dumps(result, ensure_ascii=False, sort_keys=True),
                        item_id,
                    ),
                )
                if success and result.get("cursor_after") is not None:
                    cursor_key = str(
                        result.get(
                            "cursor_key",
                            _cursor_key_for_item(item_domain, item_key),
                        )
                    )
                    cursor_value = str(result["cursor_after"])
                    conn.execute(
                        """
                        INSERT INTO sync_cursors (
                            domain, cursor_key, cursor_value, coverage_start,
                            coverage_through, last_success_at, last_job_item_id,
                            revision, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                        ON CONFLICT(domain, cursor_key) DO UPDATE SET
                            cursor_value = CASE
                                WHEN sync_cursors.cursor_value IS NULL
                                  OR excluded.cursor_value > sync_cursors.cursor_value
                                THEN excluded.cursor_value
                                ELSE sync_cursors.cursor_value
                            END,
                            coverage_start = CASE
                                WHEN sync_cursors.coverage_start IS NULL
                                THEN excluded.coverage_start
                                WHEN excluded.coverage_start IS NULL
                                THEN sync_cursors.coverage_start
                                WHEN excluded.coverage_start
                                   < sync_cursors.coverage_start
                                THEN excluded.coverage_start
                                ELSE sync_cursors.coverage_start
                            END,
                            coverage_through = CASE
                                WHEN sync_cursors.coverage_through IS NULL
                                THEN excluded.coverage_through
                                WHEN excluded.coverage_through IS NULL
                                THEN sync_cursors.coverage_through
                                WHEN excluded.coverage_through
                                   > sync_cursors.coverage_through
                                THEN excluded.coverage_through
                                ELSE sync_cursors.coverage_through
                            END,
                            last_success_at = excluded.last_success_at,
                            last_job_item_id = CASE
                                WHEN sync_cursors.cursor_value IS NULL
                                  OR excluded.cursor_value >= sync_cursors.cursor_value
                                THEN excluded.last_job_item_id
                                ELSE sync_cursors.last_job_item_id
                            END,
                            revision = sync_cursors.revision + 1,
                            updated_at = excluded.updated_at
                        """,
                        (
                            item_domain,
                            cursor_key,
                            cursor_value,
                            result.get("coverage_start"),
                            result.get("coverage_through"),
                            _now(),
                            item_id,
                            _now(),
                        ),
                    )
                conn.commit()
            except Exception as exc:
                conn.execute(
                    "UPDATE sync_job_items SET status = 'failed', ended_at = ?, "
                    "error_code = ?, error_message = ? WHERE id = ?",
                    (_now(), type(exc).__name__, str(exc)[:2000], item_id),
                )
                conn.commit()

    job = get_job(db_path, job_id)
    assert job is not None
    return job
