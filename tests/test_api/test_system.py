"""System API contract tests for Phase 3 Task 3.1."""

from __future__ import annotations

import math
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.requests import Request

from opentrainer.api import app as app_module
from opentrainer.api import deps
from opentrainer.api.app import create_app
from opentrainer.api.errors import ensure_json_safe
from opentrainer.build import package_version
from opentrainer.db.migrate import required_schema_version


def _client(cfg, **kwargs) -> TestClient:
    return TestClient(create_app(cfg, **kwargs), base_url="http://localhost")


def test_config_dependency_loads_once_when_app_state_is_empty(
    cfg, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = FastAPI()
    calls: list[object] = []
    monkeypatch.setattr(
        deps,
        "load_config",
        lambda: calls.append(object()) or cfg,
    )
    request = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "headers": [],
            "app": app,
        }
    )

    assert deps.get_config(request) is cfg
    assert deps.get_config(request) is cfg
    assert len(calls) == 1


def _write_paired_backup(directory: Path, stamp: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    db_name = f"tracker-{stamp}.db"
    raw_name = f"raw-{stamp}.tar.gz"
    checksum = "0" * 64
    (directory / db_name).write_bytes(b"db")
    (directory / raw_name).write_bytes(b"raw")
    (directory / f"manifest-{stamp}.json").write_text(
        (
            "{"
            f'"timestamp":"{stamp}",'
            f'"created_at":"{datetime.now().astimezone().isoformat()}",'
            f'"db":{{"name":"{db_name}","sha256":"{checksum}"}},'
            f'"raw":{{"name":"{raw_name}","sha256":"{checksum}"}}'
            "}"
        ),
        encoding="utf-8",
    )


def test_health_reports_process_schema_db_and_frontend_state(cfg) -> None:
    client = _client(cfg)
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "degraded"
    assert body["schema_version"] == required_schema_version()
    assert body["required_schema_version"] == required_schema_version()
    assert body["migration_required"] is False
    assert body["analysis_status"] == "missing"
    assert "daily_snapshot_missing" in body["analysis_reasons"]
    assert body["latest_snapshot_date"] is None
    assert body["requested_date"] == datetime.now().astimezone().date().isoformat()
    assert body["current_local_date"] == body["requested_date"]
    assert body["db_readable"] is True
    assert body["frontend_build"] is (app_module.WEB_DIST / "index.html").is_file()
    assert body["algorithm_version"] == "daily-bundle:v2"
    assert body["capabilities"]["archive"]["state"] == "missing"
    assert body["capabilities"]["sleep"]["state"] == "missing"
    assert body["capabilities"]["rr"]["state"] == "not_provided"
    assert body["capabilities"]["backup"]["state"] == "missing"


def test_health_and_meta_follow_the_injected_frontend_root(
    cfg, tmp_path: Path
) -> None:
    web_root = tmp_path / "vite-dist"
    web_root.mkdir()
    (web_root / "index.html").write_text("<div id='root'></div>", encoding="utf-8")
    client = TestClient(
        create_app(cfg, web_root=web_root),
        base_url="http://localhost",
    )

    assert client.get("/api/v1/health").json()["frontend_build"] is True
    assert (
        client.get("/api/v1/meta").json()["deployment"]["frontend_build"] is True
    )


def test_health_capabilities_keep_null_sleep_and_optional_rr_distinct(cfg) -> None:
    import sqlite3

    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            "INSERT INTO daily_wellness (date, resting_hr, sleep_score, "
            "sleep_duration_s) VALUES ('2026-07-20', 50, NULL, NULL)"
        )
        activity_id = conn.execute(
            "INSERT INTO activities "
            "(source, source_activity_id, start_time, sport, duration_s) "
            "VALUES ('garmin', '42', '2026-07-20T06:00:00Z', 'running', 1800)"
        ).lastrowid
        conn.execute(
            "INSERT INTO activity_data_coverage "
            "(activity_id, domain, state, source, item_count, error_code) "
            "VALUES (?, 'laps', 'failed', 'garmin_api', 0, 'timeout')",
            (activity_id,),
        )
        conn.execute(
            "INSERT INTO activity_data_coverage "
            "(activity_id, domain, state, source, item_count) "
            "VALUES (?, 'zones', 'complete', 'garmin_api', 5)",
            (activity_id,),
        )

    capabilities = _client(cfg).get("/api/v1/health").json()["capabilities"]

    assert capabilities["sleep"]["state"] == "missing"
    assert capabilities["sleep"]["details"]["days_with_data"] == 0
    assert capabilities["rr"]["state"] == "not_provided"
    assert capabilities["laps"]["state"] == "partial"
    assert capabilities["laps"]["reason"] == "laps_items_failed"
    assert capabilities["zones"]["state"] == "current"


def test_meta_has_stable_version_timezone_units_and_latest_sync(cfg) -> None:
    client = _client(cfg)
    response = client.get("/api/v1/meta")
    assert response.status_code == 200
    body = response.json()
    assert body["app_version"] == package_version()
    assert body["schema_version"] == required_schema_version()
    assert body["required_schema_version"] == required_schema_version()
    assert body["migration_required"] is False
    assert body["analysis_status"] == "missing"
    assert "daily_snapshot_missing" in body["analysis_reasons"]
    assert body["latest_snapshot_date"] is None
    assert body["requested_date"] == body["current_local_date"]
    assert body["timezone"]
    assert body["units"] == "metric"
    assert body["latest_sync"] is None
    assert body["build"]["package_version"] == package_version()
    assert body["build"]["build_id"]
    assert body["build"]["source"] in {"development", "manifest"}
    assert body["deployment"]["build_id"] == body["build"]["build_id"]
    assert body["deployment"]["frontend_build"] is (
        app_module.WEB_DIST / "index.html"
    ).is_file()


@pytest.mark.parametrize(
    "host",
    ["localhost", "localhost:8000", "127.0.0.1", "127.0.0.1:8000", "[::1]", "[::1]:8000"],
)
def test_host_guard_allows_only_explicit_loopback_hosts(cfg, host: str) -> None:
    client = _client(cfg)
    assert client.get("/api/v1/health", headers={"host": host}).status_code == 200


@pytest.mark.parametrize(
    "host",
    ["evil.example", "0.0.0.0", "192.168.1.5", "[2001:db8::1]", "localhost.evil.example"],
)
def test_host_guard_rejects_non_loopback_hosts(cfg, host: str) -> None:
    response = _client(cfg).get("/api/v1/health", headers={"host": host})
    assert response.status_code == 400


def test_dev_cors_allows_only_vite_origin(cfg) -> None:
    client = _client(cfg, dev_cors=True)
    allowed = client.get(
        "/api/v1/health",
        headers={"Origin": "http://localhost:5173"},
    )
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5173"
    denied = client.get(
        "/api/v1/health",
        headers={"Origin": "https://evil.example"},
    )
    assert "access-control-allow-origin" not in denied.headers


def test_dev_cors_allows_ipv6_loopback_vite_origin(cfg) -> None:
    response = _client(cfg, dev_cors=True).get(
        "/api/v1/health",
        headers={"Host": "[::1]", "Origin": "http://[::1]:5173"},
    )
    assert response.headers["access-control-allow-origin"] == "http://[::1]:5173"


@pytest.mark.parametrize(
    ("method", "path", "payload"),
    [
        ("post", "/api/v1/analysis/rebuild?dry_run=true", None),
        ("post", "/api/v1/sync/daily", {}),
        (
            "patch",
            "/api/v1/activities/1/annotation",
            {"expected_version": 0, "include_in_vo2max": False},
        ),
        ("put", "/api/v1/preferences/display", {"theme": "light"}),
        ("post", "/api/v1/import/gpx", None),
    ],
)
def test_state_changing_requests_reject_cross_origin_before_handler(
    cfg, monkeypatch, method: str, path: str, payload: dict | None
) -> None:
    calls: list[str] = []

    monkeypatch.setattr(
        "opentrainer.api.routers.sync.rebuild_action",
        lambda *_args, **_kwargs: calls.append("rebuild"),
    )
    monkeypatch.setattr(
        "opentrainer.api.routers.sync.run_sync_action",
        lambda *_args, **_kwargs: calls.append("sync"),
    )
    monkeypatch.setattr(
        "opentrainer.api.routers.activities.update_annotation",
        lambda *_args, **_kwargs: calls.append("annotation"),
    )
    monkeypatch.setattr(
        "opentrainer.api.routers.settings.put_preference",
        lambda *_args, **_kwargs: calls.append("preference"),
    )
    monkeypatch.setattr(
        "opentrainer.api.routers.imports.import_upload",
        lambda *_args, **_kwargs: calls.append("import"),
    )

    client = _client(cfg)
    kwargs = {"headers": {"Origin": "https://evil.example"}}
    if method == "post" and path.endswith("/import/gpx"):
        response = client.request(method.upper(), path, content=b"not-a-gpx", **kwargs)
    else:
        response = client.request(method.upper(), path, json=payload, **kwargs)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "origin_not_allowed"
    assert response.json()["error"]["request_id"] == response.headers["x-request-id"]
    assert calls == []


def test_state_changing_request_allows_local_and_dev_vite_origins(cfg, monkeypatch) -> None:
    calls: list[tuple[bool, bool, object]] = []

    def fake_rebuild(*_args, **kwargs):
        calls.append((kwargs["dry_run"], kwargs["force"], kwargs["as_of"]))
        return {
            "schema_version": required_schema_version(),
            "algorithm_version": "test",
            "dry_run": True,
            "skipped": False,
            "activity_count": 0,
            "daily_count": 0,
            "changed_activity_count": 0,
            "new_activity_count": 0,
            "removed_activity_count": 0,
            "changed_daily_count": 0,
            "new_daily_count": 0,
            "removed_daily_count": 0,
            "duration_s": 0.0,
            "freshness": {"status": "current"},
        }

    monkeypatch.setattr("opentrainer.api.routers.sync.rebuild_action", fake_rebuild)
    client = _client(cfg, dev_cors=True)

    for origin in ("http://localhost", "http://localhost:5173"):
        response = client.post(
            "/api/v1/analysis/rebuild?dry_run=true",
            headers={"Origin": origin},
        )
        assert response.status_code == 200, origin

    assert len(calls) == 2


def test_state_changing_request_rejects_same_host_but_cross_port_without_dev_cors(
    cfg, monkeypatch
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(
        "opentrainer.api.routers.sync.rebuild_action",
        lambda *_args, **_kwargs: calls.append("rebuild"),
    )
    client = _client(cfg, dev_cors=False)
    response = client.post(
        "/api/v1/analysis/rebuild?dry_run=true",
        headers={"Origin": "http://localhost:5173"},
    )
    assert response.status_code == 403
    assert calls == []


def test_corrupt_database_health_is_degraded_json(cfg) -> None:
    # Remove WAL sidecars so SQLite cannot recover the intentionally corrupt
    # main file before the health probe sees it.
    cfg.db_path.with_name(cfg.db_path.name + "-wal").unlink(missing_ok=True)
    cfg.db_path.with_name(cfg.db_path.name + "-shm").unlink(missing_ok=True)
    cfg.db_path.write_bytes(b"not a sqlite database")
    response = _client(cfg).get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "degraded"
    assert response.json()["db_readable"] is False


def test_backup_health_remains_independent_when_database_is_unreadable(cfg) -> None:
    backup_dir = cfg.data_dir / "backups"
    _write_paired_backup(backup_dir, "20260725-120000")
    cfg.db_path.with_name(cfg.db_path.name + "-wal").unlink(missing_ok=True)
    cfg.db_path.with_name(cfg.db_path.name + "-shm").unlink(missing_ok=True)
    cfg.db_path.write_bytes(b"not a sqlite database")

    backup = _client(cfg).get("/api/v1/health").json()["capabilities"]["backup"]

    assert backup["state"] == "current"
    assert backup["reason"] is None


def test_backup_health_uses_explicit_external_backup_directory(cfg) -> None:
    external = cfg.data_dir.parent / "off-device" / "opentrainer"
    _write_paired_backup(external, "20260725-120100")
    configured = replace(cfg, backup_dir=external)

    backup = _client(configured).get("/api/v1/health").json()["capabilities"][
        "backup"
    ]

    assert backup["state"] == "current"
    assert backup["details"]["directory"] == str(external.resolve())


def test_backup_health_uses_environment_directory_and_ignores_orphan_manifest(
    cfg, monkeypatch: pytest.MonkeyPatch
) -> None:
    external = cfg.data_dir.parent / "environment-backups"
    _write_paired_backup(external, "20260725-120200")
    (external / "manifest-99999999-999999.json").write_text(
        '{"timestamp":"99999999-999999","created_at":"2999-01-01T00:00:00Z"}',
        encoding="utf-8",
    )
    monkeypatch.setenv("OPENTRAINER_BACKUP_DIR", str(external))

    backup = _client(cfg).get("/api/v1/health").json()["capabilities"]["backup"]

    assert backup["state"] == "current"
    assert backup["details"]["manifest"] == "manifest-20260725-120200.json"


def test_unexpected_error_uses_generic_envelope_and_correlated_request_id(
    cfg, monkeypatch
) -> None:
    monkeypatch.setattr(
        "opentrainer.api.routers.system._capability_health",
        lambda *_args: (_ for _ in ()).throw(
            RuntimeError("private implementation detail")
        ),
    )
    response = TestClient(
        create_app(cfg),
        base_url="http://localhost",
        raise_server_exceptions=False,
    ).get("/api/v1/health")

    assert response.status_code == 500
    error = response.json()["error"]
    assert error["code"] == "internal_error"
    assert error["request_id"] == response.headers["x-request-id"]
    assert "private implementation detail" not in response.text


def test_validation_error_details_are_json_and_include_request_id(cfg) -> None:
    response = _client(cfg).post(
        "/api/v1/sync/jobs",
        json={
            "operation": "daily",
            "from_date": "2026-07-22",
            "through": "2026-07-20",
        },
    )

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_error"
    assert isinstance(error["details"]["errors"], list)
    assert error["request_id"] == response.headers["x-request-id"]


@pytest.mark.parametrize("endpoint", ["health", "meta"])
def test_system_reads_do_not_create_a_missing_database(cfg, endpoint: str) -> None:
    missing = cfg.db_path.parent / "missing" / "tracker.db"
    isolated_cfg = replace(
        cfg,
        data_dir=missing.parent,
        db_path=missing,
        raw_dir=missing.parent / "raw",
        log_dir=missing.parent / "logs",
    )

    response = _client(isolated_cfg).get(f"/api/v1/{endpoint}")

    assert response.status_code == 200
    assert response.json()["schema_version"] == 0
    assert response.json()["migration_required"] is True
    assert response.json()["analysis_status"] == "unavailable"
    assert not missing.exists()
    assert not missing.parent.exists()


def test_health_reports_schema_upgrade_before_analysis_rebuild(cfg, tmp_path: Path) -> None:
    old_db = tmp_path / "v15.db"
    migrations_dir = tmp_path / "migrations-v15"
    migrations_dir.mkdir()
    import opentrainer.db.migrate as migrate

    packaged_dir = migrate.MIGRATIONS_DIR
    for version, resource in migrate._list_migrations():
        if version <= 15:
            (migrations_dir / resource.name).write_text(
                resource.read_text(encoding="utf-8"), encoding="utf-8"
            )
    migrate.MIGRATIONS_DIR = migrations_dir
    try:
        migrate.apply_migrations(old_db)
    finally:
        migrate.MIGRATIONS_DIR = packaged_dir
    old_cfg = replace(cfg, db_path=old_db)

    response = _client(old_cfg).get("/api/v1/health")

    assert response.status_code == 200
    assert response.json()["status"] == "degraded"
    assert response.json()["schema_version"] == 15
    assert response.json()["migration_required"] is True
    assert response.json()["analysis_status"] == "migration_required"
    assert response.json()["analysis_reasons"] == ["schema_upgrade_required"]


def test_errors_are_structured_and_snake_case(cfg) -> None:
    client = _client(cfg)
    response = client.get("/api/v1/does-not-exist")
    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "not_found"
    assert error["message"] == "Not Found"
    assert error["details"] == {}
    assert error["request_id"] == response.headers["X-Request-ID"]

    response = client.get("/api/v1/health?unexpected=true")
    assert response.status_code == 200  # unknown query parameters are harmless


def test_json_safety_rejects_nan_and_infinity() -> None:
    assert ensure_json_safe({"value": 1.25, "nested": [None, "ok"]}) == {
        "value": 1.25,
        "nested": [None, "ok"],
    }
    for value in (math.nan, math.inf, -math.inf):
        try:
            ensure_json_safe({"value": value})
        except ValueError as exc:
            assert "finite" in str(exc)
        else:
            raise AssertionError("non-finite JSON value was accepted")


def test_openapi_contract_is_stable(cfg) -> None:
    app = create_app(cfg)
    schema = app.openapi()
    assert schema["info"] == {
        "title": "Garmin Tracker API",
        "version": "1.0.0",
        "description": "Local-first Garmin training analytics API.",
    }
    assert "/api/v1/health" in schema["paths"]
    assert "/api/v1/meta" in schema["paths"]
    health_schema = schema["paths"]["/api/v1/health"]["get"]["responses"]["200"][
        "content"
    ]["application/json"]["schema"]
    meta_schema = schema["paths"]["/api/v1/meta"]["get"]["responses"]["200"][
        "content"
    ]["application/json"]["schema"]
    assert health_schema["$ref"].endswith("/HealthResponse")
    assert meta_schema["$ref"].endswith("/MetaResponse")
