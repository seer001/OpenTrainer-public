"""Application-wide exact schema guard contract tests."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from opentrainer.api.app import create_app
from opentrainer.config import Config
from opentrainer.db.migrate import required_schema_version

_DB_BACKED_ROUTES = (
    ("GET", "/api/v1/activities"),
    ("GET", "/api/v1/equipment/items"),
    ("GET", "/api/v1/performance/load"),
    ("GET", "/api/v1/reports/weekly"),
    ("GET", "/api/v1/recovery"),
    ("GET", "/api/v1/dashboard"),
    ("GET", "/api/v1/planning/plans"),
    ("GET", "/api/v1/preferences/display"),
    ("GET", "/api/v1/tags"),
    ("GET", "/api/v1/sync/status"),
    ("POST", "/api/v1/import/gpx"),
)


@pytest.mark.parametrize(
    ("config_fixture", "expected_code", "version_delta"),
    [
        ("older_schema_cfg", "schema_upgrade_required", -1),
        ("newer_schema_cfg", "application_upgrade_required", 1),
    ],
)
@pytest.mark.parametrize(("method", "path"), _DB_BACKED_ROUTES)
def test_every_data_router_rejects_an_inexact_schema(
    request: pytest.FixtureRequest,
    config_fixture: str,
    expected_code: str,
    version_delta: int,
    method: str,
    path: str,
) -> None:
    cfg: Config = request.getfixturevalue(config_fixture)
    response = TestClient(create_app(cfg), base_url="http://localhost").request(
        method,
        path,
        content=b"<gpx/>" if method == "POST" else None,
    )

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == expected_code
    assert error["details"] == {
        "current_schema_version": required_schema_version() + version_delta,
        "required_schema_version": required_schema_version(),
        "maintenance": expected_code,
    }
    assert error["request_id"] == response.headers["X-Request-ID"]


@pytest.mark.parametrize("config_fixture", ["older_schema_cfg", "newer_schema_cfg"])
@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/health",
        "/api/v1/meta",
        "/api/v1/openapi.json",
        "/api/v1/docs",
        "/api/v1/redoc",
    ],
)
def test_diagnostics_remain_available_during_schema_mismatch(
    request: pytest.FixtureRequest,
    config_fixture: str,
    path: str,
) -> None:
    cfg: Config = request.getfixturevalue(config_fixture)

    response = TestClient(create_app(cfg), base_url="http://localhost").get(path)

    assert response.status_code == 200
    assert response.headers["X-Request-ID"]


def test_health_explains_a_database_newer_than_the_application(
    newer_schema_cfg: Config,
) -> None:
    response = TestClient(
        create_app(newer_schema_cfg),
        base_url="http://localhost",
    ).get("/api/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "degraded"
    assert body["migration_required"] is False
    assert body["analysis_status"] == "unavailable"
    assert body["analysis_reasons"] == ["application_upgrade_required"]
    for name, capability in body["capabilities"].items():
        if name != "backup":
            assert capability["state"] == "unavailable"
            assert capability["reason"] == "application_upgrade_required"


@pytest.mark.parametrize("config_fixture", ["older_schema_cfg", "newer_schema_cfg"])
def test_spa_and_static_assets_remain_available_during_schema_mismatch(
    request: pytest.FixtureRequest,
    config_fixture: str,
    tmp_path: Path,
) -> None:
    cfg: Config = request.getfixturevalue(config_fixture)
    web_root = tmp_path / config_fixture
    assets = web_root / "assets"
    assets.mkdir(parents=True)
    (web_root / "index.html").write_text("<main>tracker</main>", encoding="utf-8")
    (assets / "app.js").write_text("export {};", encoding="utf-8")
    client = TestClient(
        create_app(cfg, web_root=web_root),
        base_url="http://localhost",
    )

    assert client.get("/").status_code == 200
    assert client.get("/activities").status_code == 200
    assert client.get("/assets/app.js").status_code == 200
