from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import date
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from opentrainer.analysis.rebuild import (
    AnalysisSourceChanged,
    HistoricalRebuildRejected,
)
from opentrainer.api.app import create_app
from opentrainer.api.errors import ApiError
from opentrainer.api.schemas.sync_jobs import SyncJobSubmitRequest
from opentrainer.api.services import sync as sync_service
from opentrainer.api.services.sync import (
    execute_durable_sync_job,
    resume_durable_sync_job,
    submit_durable_sync_job,
)
from opentrainer.sync.daily import DailySyncResult
from opentrainer.sync.streams import SourceWriteCount


def test_submit_list_detail_and_cancel_durable_sync_job(cfg, monkeypatch) -> None:
    executed: list[int] = []
    monkeypatch.setattr(
        "opentrainer.api.routers.sync.execute_durable_sync_job",
        lambda _config, job_id: executed.append(job_id),
    )
    client = TestClient(create_app(cfg), base_url="http://localhost")

    response = client.post(
        "/api/v1/sync/jobs",
        json={
            "operation": "daily",
            "limit": 25,
            "from_date": "2026-07-20",
            "through": "2026-07-21",
        },
    )

    assert response.status_code == 202
    job = response.json()
    assert job["status"] == "queued"
    assert job["requested_from"] == "2026-07-20"
    assert job["requested_through"] == "2026-07-21"
    assert job["items"][0]["status"] == "pending"
    assert executed == [job["id"]]

    listing = client.get("/api/v1/sync/jobs").json()
    assert listing["items"][0]["id"] == job["id"]
    detail = client.get(f"/api/v1/sync/jobs/{job['id']}")
    assert detail.status_code == 200
    assert detail.json()["job_key"] == job["job_key"]

    cancelled = client.post(f"/api/v1/sync/jobs/{job['id']}/cancel")
    assert cancelled.status_code == 202
    assert cancelled.json()["cancel_requested_at"] is not None


def test_resume_requeues_failed_job_and_schedules_execution(cfg, monkeypatch) -> None:
    executed: list[int] = []
    monkeypatch.setattr(
        "opentrainer.api.routers.sync.execute_durable_sync_job",
        lambda _config, job_id: executed.append(job_id),
    )
    client = TestClient(create_app(cfg), base_url="http://localhost")
    submitted = client.post(
        "/api/v1/sync/jobs",
        json={"operation": "streams", "limit": 10},
    ).json()
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            "UPDATE sync_jobs SET status = 'failed', ended_at = '2026-07-20T00:00:00Z', "
            "failed_items = 1 WHERE id = ?",
            (submitted["id"],),
        )
        conn.execute(
            "UPDATE sync_job_items SET status = 'failed', error_code = 'test' "
            "WHERE job_id = ?",
            (submitted["id"],),
        )
    executed.clear()

    response = client.post(f"/api/v1/sync/jobs/{submitted['id']}/resume")

    assert response.status_code == 202
    assert response.json()["status"] == "queued"
    assert response.json()["items"][0]["status"] == "pending"
    assert executed == [submitted["id"]]


def test_sync_job_not_found_uses_typed_error_envelope(cfg) -> None:
    client = TestClient(create_app(cfg), base_url="http://localhost")
    responses = [
        client.get("/api/v1/sync/jobs/999"),
        client.post("/api/v1/sync/jobs/999/cancel"),
        client.post("/api/v1/sync/jobs/999/resume"),
    ]

    for response in responses:
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "sync_job_not_found"
    with pytest.raises(ApiError, match="Sync job not found"):
        execute_durable_sync_job(cfg, 999, api_override=object())


def test_zones_job_uses_a_stable_since_to_latest_item_key(cfg) -> None:
    job = submit_durable_sync_job(
        cfg,
        SyncJobSubmitRequest(
            operation="zones",
            from_date=date(2026, 7, 1),
            limit=12,
        ),
    )

    assert [(item["domain"], item["item_key"]) for item in job["items"]] == [
        ("zones", "2026-07-01/latest")
    ]
    assert job["parameters"]["from_date"] == "2026-07-01"
    with pytest.raises(ApiError) as not_resumable:
        resume_durable_sync_job(cfg, int(job["id"]))
    assert not_resumable.value.code == "sync_job_not_resumable"


def test_daily_item_date_parser_rejects_corrupt_persisted_boundaries() -> None:
    with pytest.raises(ValueError, match="invalid activities item range"):
        sync_service._daily_item_dates("activities", "one-date", {})
    with pytest.raises(ValueError, match="no persisted date range"):
        sync_service._daily_item_dates("unexpected", "item", {})


def test_legacy_sync_action_reports_login_and_lock_failures(
    cfg, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sync_service._sync, "login_or_reason", lambda _cfg: (None, "login"))
    blocked = sync_service.run_sync_action(cfg, "daily", 1)
    assert blocked["status"] == "blocked"
    assert blocked["error"] == "login"

    @contextmanager
    def busy_lock(_path):
        raise sync_service.CoordinationBusy("busy")
        yield

    monkeypatch.setattr(sync_service, "maintenance_lock", busy_lock)
    with pytest.raises(ApiError) as busy:
        sync_service.run_sync_action(cfg, "daily", 1)
    assert busy.value.code == "job_conflict"


@pytest.mark.parametrize(
    ("failure", "code"),
    [
        (HistoricalRebuildRejected("historical"), "historical_rebuild_rejected"),
        (AnalysisSourceChanged("changed"), "analysis_source_changed"),
    ],
)
def test_rebuild_action_translates_typed_core_failures(
    cfg,
    monkeypatch: pytest.MonkeyPatch,
    failure: Exception,
    code: str,
) -> None:
    monkeypatch.setattr(
        sync_service,
        "run_rebuild",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(failure),
    )

    with pytest.raises(ApiError) as exc:
        sync_service.rebuild_action(cfg, dry_run=False)

    assert exc.value.code == code
    assert sync_service.job_coordinator.active is False


def test_rebuild_action_rejects_a_noncurrent_postcondition(
    cfg, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        sync_service,
        "run_rebuild",
        lambda *_args, **_kwargs: SimpleNamespace(changed=True),
    )
    monkeypatch.setattr(
        sync_service,
        "get_analysis_freshness",
        lambda *_args, **_kwargs: {"status": "stale", "reasons": ["source_changed"]},
    )

    with pytest.raises(ApiError) as exc:
        sync_service.rebuild_action(
            cfg,
            dry_run=False,
            as_of=date(2026, 7, 25),
        )

    assert exc.value.code == "analysis_rebuild_incomplete"


def test_sync_job_rejects_invalid_date_range_and_non_daily_dates(cfg) -> None:
    client = TestClient(create_app(cfg), base_url="http://localhost")

    reversed_range = client.post(
        "/api/v1/sync/jobs",
        json={
            "operation": "daily",
            "from_date": "2026-07-22",
            "through": "2026-07-20",
        },
    )
    non_daily = client.post(
        "/api/v1/sync/jobs",
        json={"operation": "streams", "from_date": "2026-07-20"},
    )

    assert reversed_range.status_code == 422
    assert non_daily.status_code == 422


def test_daily_job_partial_resume_retries_only_failed_items_and_gates_analysis(
    cfg,
    monkeypatch,
) -> None:
    calls: list[str] = []
    fail_hrv = True

    def fake_daily_sync(*, domains, **_kwargs):
        nonlocal fail_hrv
        domain = next(iter(domains))
        calls.append(domain)
        if domain == "hrv" and fail_hrv:
            return DailySyncResult(
                0,
                status="partial",
                error="temporary HRV failure",
            )
        return DailySyncResult(1, status="success")

    ensured: list[date] = []
    monkeypatch.setattr(
        "opentrainer.sync.daily.run_daily_sync",
        fake_daily_sync,
    )
    monkeypatch.setattr(
        "opentrainer.analysis.sync_adapter.ensure_analysis_current",
        lambda _config, *, as_of: (
            ensured.append(as_of)
            or SimpleNamespace(freshness={"status": "current"})
        ),
    )
    job = submit_durable_sync_job(
        cfg,
        SyncJobSubmitRequest(
            operation="daily",
            from_date=date(2026, 7, 20),
            through=date(2026, 7, 20),
        ),
    )

    partial = execute_durable_sync_job(cfg, int(job["id"]), api_override=object())

    assert partial["status"] == "partial"
    assert ensured == []
    statuses = {item["domain"]: item["status"] for item in partial["items"]}
    assert statuses["hrv"] == "failed"
    assert statuses["analysis"] == "failed"
    assert statuses["wellness"] == "success"
    first_calls = list(calls)
    assert first_calls.count("wellness") == 1
    assert first_calls.count("hrv") == 1
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute(
            "SELECT cursor_value FROM sync_cursors WHERE domain = 'wellness'"
        ).fetchone() == ("2026-07-20",)
        assert conn.execute(
            "SELECT 1 FROM sync_cursors WHERE domain = 'hrv'"
        ).fetchone() is None

    fail_hrv = False
    queued = resume_durable_sync_job(cfg, int(job["id"]))
    assert [
        (item["domain"], item["status"])
        for item in queued["items"]
        if item["status"] == "pending"
    ] == [("hrv", "pending"), ("analysis", "pending")]

    completed = execute_durable_sync_job(
        cfg,
        int(job["id"]),
        api_override=object(),
    )

    assert completed["status"] == "success"
    assert calls[len(first_calls) :] == ["hrv"]
    assert ensured == [date.today()]
    attempts = {item["domain"]: item["attempts"] for item in completed["items"]}
    assert attempts["wellness"] == 1
    assert attempts["hrv"] == 2
    assert attempts["analysis"] == 2
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute(
            "SELECT cursor_value FROM sync_cursors WHERE domain = 'hrv'"
        ).fetchone() == ("2026-07-20",)
        assert conn.execute(
            "SELECT cursor_value FROM sync_cursors WHERE domain = 'analysis'"
        ).fetchone() == (date.today().isoformat(),)


def test_daily_job_items_keep_domain_date_boundaries_and_honor_through(
    cfg,
    monkeypatch,
) -> None:
    calls: list[tuple[str, date, date]] = []

    def fake_daily_sync(*, since, through, domains, **_kwargs):
        calls.append((next(iter(domains)), since, through))
        return DailySyncResult(0, status="success")

    monkeypatch.setattr(
        "opentrainer.sync.daily.run_daily_sync",
        fake_daily_sync,
    )
    monkeypatch.setattr(
        "opentrainer.analysis.sync_adapter.ensure_analysis_current",
        lambda _config, *, as_of: SimpleNamespace(
            freshness={"status": "current", "requested_date": as_of.isoformat()}
        ),
    )
    job = submit_durable_sync_job(
        cfg,
        SyncJobSubmitRequest(
            operation="daily",
            from_date=date(2026, 7, 20),
            through=date(2026, 7, 21),
        ),
    )

    assert [(item["domain"], item["item_key"]) for item in job["items"]] == [
        ("activities", "2026-07-20/2026-07-21"),
        ("wellness", "2026-07-20"),
        ("sleep", "2026-07-20"),
        ("hrv", "2026-07-20"),
        ("training_status", "2026-07-20"),
        ("intraday_hr", "2026-07-20"),
        ("intraday_stress", "2026-07-20"),
        ("intraday_spo2", "2026-07-20"),
        ("wellness", "2026-07-21"),
        ("sleep", "2026-07-21"),
        ("hrv", "2026-07-21"),
        ("training_status", "2026-07-21"),
        ("intraday_hr", "2026-07-21"),
        ("intraday_stress", "2026-07-21"),
        ("intraday_spo2", "2026-07-21"),
        ("lactate_threshold", "2026-07-20/2026-07-21"),
        ("personal_records", "2026-07-21"),
        ("badges", "2026-07-21"),
        ("analysis", "2026-07-21"),
    ]

    completed = execute_durable_sync_job(
        cfg,
        int(job["id"]),
        api_override=object(),
    )

    assert completed["status"] == "success"
    assert ("activities", date(2026, 7, 20), date(2026, 7, 21)) in calls
    assert ("wellness", date(2026, 7, 20), date(2026, 7, 20)) in calls
    assert ("wellness", date(2026, 7, 21), date(2026, 7, 21)) in calls
    assert ("sleep", date(2026, 7, 20), date(2026, 7, 20)) in calls
    assert ("sleep", date(2026, 7, 21), date(2026, 7, 21)) in calls
    assert max(item_through for _, _, item_through in calls) == date(2026, 7, 21)


def test_daily_activity_components_are_durable_and_resume_only_the_failure(
    cfg,
    monkeypatch,
) -> None:
    component_calls: list[tuple[int, str]] = []
    fail_laps = True

    def fake_daily_sync(*, domains, **_kwargs):
        domain = next(iter(domains))
        if domain == "activities":
            with sqlite3.connect(cfg.db_path) as conn:
                conn.executemany(
                    "INSERT INTO activities "
                    "(source, source_activity_id, start_time, sport, duration_s) "
                    "VALUES ('garmin', ?, ?, 'running', 1800)",
                    [
                        (101, "2026-07-20T06:00:00+00:00"),
                        (102, "2026-07-21T06:00:00+00:00"),
                    ],
                )
            return DailySyncResult(
                2,
                status="success",
                activity_ids=(101, 102),
            )
        return DailySyncResult(1, status="success")

    def fake_component(
        _conn,
        _api,
        _db_id,
        garmin_activity_id,
        component,
        *,
        raw_dir: object,
    ):
        del raw_dir
        nonlocal fail_laps
        component_calls.append((garmin_activity_id, component))
        if garmin_activity_id == 101 and component == "laps" and fail_laps:
            raise RuntimeError("temporary laps failure")
        return SourceWriteCount(1, changed=True)

    ensured: list[date] = []
    monkeypatch.setattr(
        "opentrainer.sync.daily.run_daily_sync",
        fake_daily_sync,
    )
    monkeypatch.setattr(
        "opentrainer.sync.backfill_streams.fetch_and_store_activity_component",
        fake_component,
    )
    monkeypatch.setattr(
        "opentrainer.analysis.sync_adapter.ensure_analysis_current",
        lambda _config, *, as_of: (
            ensured.append(as_of)
            or SimpleNamespace(freshness={"status": "current"})
        ),
    )
    job = submit_durable_sync_job(
        cfg,
        SyncJobSubmitRequest(
            operation="daily",
            from_date=date(2026, 7, 20),
            through=date(2026, 7, 21),
        ),
    )

    partial = execute_durable_sync_job(cfg, int(job["id"]), api_override=object())

    assert partial["status"] == "partial"
    component_items = {
        (item["domain"], item["item_key"]): item for item in partial["items"]
        if item["domain"].startswith("activity_")
    }
    assert set(component_items) == {
        ("activity_records", "101"),
        ("activity_laps", "101"),
        ("activity_zones", "101"),
        ("activity_records", "102"),
        ("activity_laps", "102"),
        ("activity_zones", "102"),
    }
    assert component_items[("activity_laps", "101")]["status"] == "failed"
    assert component_items[("activity_records", "101")]["status"] == "success"
    assert component_items[("activity_zones", "101")]["status"] == "success"
    assert ensured == []
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute(
            "SELECT cursor_value FROM sync_cursors "
            "WHERE domain = 'activity_records' AND cursor_key = '101'"
        ).fetchone() == ("2026-07-20",)
        assert conn.execute(
            "SELECT 1 FROM sync_cursors "
            "WHERE domain = 'activity_laps' AND cursor_key = '101'"
        ).fetchone() is None

    first_calls = list(component_calls)
    fail_laps = False
    queued = resume_durable_sync_job(cfg, int(job["id"]))
    assert {
        (item["domain"], item["item_key"])
        for item in queued["items"]
        if item["status"] == "pending"
    } == {("activity_laps", "101"), ("analysis", "2026-07-21")}

    completed = execute_durable_sync_job(
        cfg,
        int(job["id"]),
        api_override=object(),
    )

    assert completed["status"] == "success"
    assert component_calls[len(first_calls) :] == [(101, "laps")]
    assert ensured == [date.today()]
    attempts = {
        (item["domain"], item["item_key"]): item["attempts"]
        for item in completed["items"]
    }
    assert attempts[("activity_records", "101")] == 1
    assert attempts[("activity_laps", "101")] == 2
