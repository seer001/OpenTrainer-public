"""Explicit typed saved-view operations and replay ledger contracts."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from opentrainer.api.app import create_app
from opentrainer.api.errors import ApiError
from opentrainer.api.repositories import settings as settings_repository
from opentrainer.archive.replay import _project_local_event
from opentrainer.config import Config
from opentrainer.db.migrate import apply_migrations


def test_saved_view_rename_update_duplicate_default_and_delete(
    cfg: Config,
    tmp_path: Path,
) -> None:
    client = TestClient(create_app(cfg), base_url="http://localhost")
    first = client.post(
        "/api/v1/saved-views",
        json={
            "view_type": "activities",
            "name": "Morning runs",
            "config": {"sports": ["running"]},
            "is_default": True,
        },
    )
    second = client.post(
        "/api/v1/saved-views",
        json={
            "view_type": "activities",
            "name": "Bike",
            "config": {"sports": ["cycling"]},
        },
    )
    assert first.status_code == second.status_code == 200
    first_id = first.json()["id"]
    second_id = second.json()["id"]

    renamed = client.patch(
        f"/api/v1/saved-views/{second_id}/rename",
        json={"name": "Bike quality"},
    )
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Bike quality"

    updated = client.put(
        f"/api/v1/saved-views/{second_id}",
        json={
            "config": {
                "sports": ["cycling"],
                "load_min": 40,
                "column_order": ["date", "load"],
            }
        },
    )
    assert updated.status_code == 200
    assert updated.json()["config"]["load_min"] == 40
    assert updated.json()["config"]["column_order"] == ["date", "load"]

    duplicate = client.post(
        f"/api/v1/saved-views/{second_id}/duplicate",
        json={"name": "Bike quality copy"},
    )
    assert duplicate.status_code == 200
    duplicate_id = duplicate.json()["id"]
    assert duplicate.json()["config"] == updated.json()["config"]

    selected = client.post(f"/api/v1/saved-views/{duplicate_id}/default")
    assert selected.status_code == 200
    assert selected.json()["is_default"] is True
    items = {item["id"]: item for item in client.get("/api/v1/saved-views").json()["items"]}
    assert items[first_id]["is_default"] is False
    assert items[duplicate_id]["is_default"] is True

    deleted = client.delete(f"/api/v1/saved-views/{second_id}")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True, "id": second_id}
    assert second_id not in {
        item["id"] for item in client.get("/api/v1/saved-views").json()["items"]
    }

    with sqlite3.connect(cfg.db_path) as conn:
        events = conn.execute(
            """
            SELECT event_type, payload_json
            FROM local_events
            WHERE aggregate_type = 'saved_view'
            ORDER BY id
            """
        ).fetchall()
    assert len(events) >= 8
    assert any(event_type == "saved_view.default_cleared" for event_type, _ in events)
    assert any(event_type == "saved_view.deleted" for event_type, _ in events)
    for _event_type, payload_json in events:
        payload = json.loads(payload_json)
        assert payload["projection"]["table"] == "saved_views"
        assert payload["projection"]["key"]["id"] >= 1

    replay_db = tmp_path / "saved-view-replay.db"
    apply_migrations(replay_db)
    with sqlite3.connect(replay_db) as target:
        for event_id, (event_type, payload_json) in enumerate(events, start=1):
            _project_local_event(target, (event_id, event_type, payload_json))
        target_rows = target.execute(
            """
            SELECT id, view_type, name, config_json, is_default
            FROM saved_views ORDER BY id
            """
        ).fetchall()
    with sqlite3.connect(cfg.db_path) as source:
        source_rows = source.execute(
            """
            SELECT id, view_type, name, config_json, is_default
            FROM saved_views ORDER BY id
            """
        ).fetchall()
    assert target_rows == source_rows


def test_saved_view_explicit_operations_return_json_safe_validation_details(
    cfg: Config,
) -> None:
    client = TestClient(create_app(cfg), base_url="http://localhost")
    created = client.post(
        "/api/v1/saved-views",
        json={
            "view_type": "activities",
            "name": "Ranges",
            "config": {},
        },
    )
    view_id = created.json()["id"]
    assert client.get(f"/api/v1/saved-views/{view_id}").json()["id"] == view_id

    empty_patch = client.patch(f"/api/v1/saved-views/{view_id}", json={})
    assert empty_patch.status_code == 422
    json.dumps(empty_patch.json())

    invalid = client.put(
        f"/api/v1/saved-views/{view_id}",
        json={"config": {"distance_min_m": 10, "distance_max_m": 1}},
    )

    assert invalid.status_code == 422
    body = invalid.json()
    assert body["error"]["code"] == "validation_error"
    assert body["error"]["details"]["errors"]
    json.dumps(body)

    conflict = client.post(
        f"/api/v1/saved-views/{view_id}/duplicate",
        json={"name": "Ranges"},
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "saved_view_conflict"


def test_settings_defaults_corrupt_storage_and_missing_views_are_explicit(
    cfg: Config,
) -> None:
    client = TestClient(create_app(cfg), base_url="http://localhost")

    default_display = client.get("/api/v1/preferences/display")
    default_layout = client.get("/api/v1/dashboard/layout")
    assert default_display.status_code == 200
    assert default_display.json()["value"]["theme"] == "system"
    assert default_layout.status_code == 200
    assert default_layout.json()["panels"] == []

    assert client.get("/api/v1/preferences/unknown").status_code == 400
    assert client.put("/api/v1/preferences/unknown", json={}).status_code == 400
    assert client.get("/api/v1/saved-views/999").status_code == 404
    assert client.delete("/api/v1/saved-views/999").status_code == 404

    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            """
            INSERT INTO dashboard_layouts (id, layout_json, schema_version, updated_at)
            VALUES (1, 'not-json', 1, '2026-07-25T00:00:00+00:00')
            """
        )
        conn.commit()
    corrupt = client.get("/api/v1/dashboard/layout")
    assert corrupt.status_code == 500
    assert corrupt.json()["error"]["code"] == "invalid_layout"


def test_saved_view_validation_rejects_unknown_type_and_nonfinite_report(
    cfg: Config,
) -> None:
    with pytest.raises(ApiError) as unknown:
        settings_repository._validate_view_config("unknown", {})
    assert unknown.value.code == "invalid_view_type"

    with pytest.raises(ApiError) as nonfinite:
        settings_repository._validate_view_config("report", {"value": float("nan")})
    assert nonfinite.value.code == "validation_error"
