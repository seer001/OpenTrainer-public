from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from opentrainer.db.migrate import apply_migrations
from opentrainer.sync.jobs import (
    get_job,
    list_jobs,
    request_cancel,
    resume_job,
    run_job,
    submit_job,
)


def _db(tmp_path: Path) -> Path:
    path = tmp_path / "jobs.db"
    apply_migrations(path)
    return path


def test_submit_job_persists_all_item_boundaries_before_work(tmp_path: Path) -> None:
    db = _db(tmp_path)

    job = submit_job(
        db,
        operation="daily",
        items=[("wellness", "2026-07-20"), ("hrv", "2026-07-20")],
        submitted_by="api",
        parameters={"limit": 50},
    )

    assert job["status"] == "queued"
    assert job["total_items"] == 2
    assert [item["status"] for item in job["items"]] == ["pending", "pending"]
    assert list_jobs(db)[0]["id"] == job["id"]


def test_submit_job_rejects_duplicate_domain_item_key(tmp_path: Path) -> None:
    db = _db(tmp_path)
    with pytest.raises(ValueError, match="must be unique"):
        submit_job(
            db,
            operation="daily",
            items=[("wellness", "2026-07-20"), ("wellness", "2026-07-20")],
            submitted_by="api",
        )


def test_partial_job_never_reports_success_and_resume_retries_only_failure(
    tmp_path: Path,
) -> None:
    db = _db(tmp_path)
    job = submit_job(
        db,
        operation="daily",
        items=[("wellness", "2026-07-20"), ("hrv", "2026-07-20")],
        submitted_by="cli",
    )
    first_calls: list[str] = []

    def first_handler(domain, item_key, _parameters):
        first_calls.append(domain)
        if domain == "hrv":
            return {"status": "partial", "error": "rate limited"}
        return {
            "status": "success",
            "cursor_after": item_key,
            "coverage_start": item_key,
            "coverage_through": item_key,
        }

    partial = run_job(db, job["id"], first_handler)

    assert partial["status"] == "partial"
    assert partial["completed_items"] == 1
    assert partial["failed_items"] == 1
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT cursor_value FROM sync_cursors "
            "WHERE domain = 'wellness' AND cursor_key = 'default'"
        ).fetchone() == ("2026-07-20",)
        assert conn.execute(
            "SELECT 1 FROM sync_cursors WHERE domain = 'hrv'"
        ).fetchone() is None

    queued = resume_job(db, job["id"])
    assert queued["status"] == "queued"
    assert [item["status"] for item in queued["items"]] == ["success", "pending"]
    retry_calls: list[str] = []

    def retry_handler(domain, item_key, _parameters):
        retry_calls.append(domain)
        return {"status": "success", "cursor_after": item_key}

    completed = run_job(db, job["id"], retry_handler)

    assert completed["status"] == "success"
    assert completed["completed_items"] == 2
    assert retry_calls == ["hrv"]
    assert first_calls == ["wellness", "hrv"]


def test_cancel_is_observed_at_item_boundary(tmp_path: Path) -> None:
    db = _db(tmp_path)
    job = submit_job(
        db,
        operation="daily",
        items=[("wellness", "2026-07-20"), ("hrv", "2026-07-20")],
        submitted_by="api",
    )
    calls: list[str] = []

    def handler(domain, item_key, _parameters):
        calls.append(domain)
        request_cancel(db, job["id"])
        return {"status": "success", "cursor_after": item_key}

    cancelled = run_job(db, job["id"], handler)

    assert cancelled["status"] == "cancelled"
    assert cancelled["completed_items"] == 1
    assert [item["status"] for item in cancelled["items"]] == [
        "success",
        "cancelled",
    ]
    assert calls == ["wellness"]


def test_explicit_resume_recovers_interrupted_running_item(tmp_path: Path) -> None:
    db = _db(tmp_path)
    job = submit_job(
        db,
        operation="streams",
        items=[("activity", "42")],
        submitted_by="cli",
    )
    with sqlite3.connect(db) as conn:
        conn.execute(
            "UPDATE sync_jobs SET status = 'running' WHERE id = ?", (job["id"],)
        )
        conn.execute(
            "UPDATE sync_job_items SET status = 'running' WHERE job_id = ?",
            (job["id"],),
        )

    queued = resume_job(db, job["id"])

    assert queued["status"] == "queued"
    assert queued["items"][0]["status"] == "pending"
    assert get_job(db, job["id"]) == queued


def test_retrying_an_older_date_does_not_rewind_the_domain_cursor(
    tmp_path: Path,
) -> None:
    db = _db(tmp_path)
    job = submit_job(
        db,
        operation="daily",
        items=[("wellness", "2026-07-20"), ("wellness", "2026-07-21")],
        submitted_by="api",
    )

    first = run_job(
        db,
        job["id"],
        lambda _domain, item_key, _parameters: (
            {"status": "partial", "error": "temporary"}
            if item_key == "2026-07-20"
            else {
                "status": "success",
                "cursor_after": item_key,
                "coverage_start": item_key,
                "coverage_through": item_key,
            }
        ),
    )
    assert first["status"] == "partial"

    resume_job(db, job["id"])
    completed = run_job(
        db,
        job["id"],
        lambda _domain, item_key, _parameters: {
            "status": "success",
            "cursor_after": item_key,
            "coverage_start": item_key,
            "coverage_through": item_key,
        },
    )

    assert completed["status"] == "success"
    retried = completed["items"][0]
    assert retried["attempts"] == 2
    assert retried["cursor_before"] == "2026-07-21"
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT cursor_value, coverage_start, coverage_through "
            "FROM sync_cursors WHERE domain = 'wellness'"
        ).fetchone() == ("2026-07-21", "2026-07-20", "2026-07-21")


def test_activity_component_cursor_is_per_activity_and_never_rewinds(
    tmp_path: Path,
) -> None:
    db = _db(tmp_path)
    newer = submit_job(
        db,
        operation="daily",
        items=[("activity_laps", "42")],
        submitted_by="api",
    )
    run_job(
        db,
        newer["id"],
        lambda _domain, _item_key, _parameters: {
            "status": "success",
            "cursor_key": "42",
            "cursor_after": "2026-07-21",
            "coverage_start": "2026-07-21",
            "coverage_through": "2026-07-21",
        },
    )
    older = submit_job(
        db,
        operation="daily",
        items=[("activity_laps", "42")],
        submitted_by="api",
    )
    completed = run_job(
        db,
        older["id"],
        lambda _domain, _item_key, _parameters: {
            "status": "success",
            "cursor_key": "42",
            "cursor_after": "2026-07-20",
            "coverage_start": "2026-07-20",
            "coverage_through": "2026-07-20",
        },
    )

    assert completed["items"][0]["cursor_before"] == "2026-07-21"
    with sqlite3.connect(db) as conn:
        assert conn.execute(
            "SELECT cursor_value, coverage_start, coverage_through "
            "FROM sync_cursors "
            "WHERE domain = 'activity_laps' AND cursor_key = '42'"
        ).fetchone() == ("2026-07-21", "2026-07-20", "2026-07-21")
