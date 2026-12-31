"""Typed activity metadata, lifecycle, and filter-option API contracts."""

from __future__ import annotations

import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from opentrainer.api.app import create_app
from opentrainer.config import Config
from opentrainer.db.migrate import required_schema_version


@pytest.fixture
def metadata_client(cfg: Config) -> tuple[TestClient, Config]:
    now = "2026-07-25T08:00:00+00:00"
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(
            """
            INSERT INTO activities (id, start_time, sport)
            VALUES (1, '2026-07-24T23:00:00+00:00', 'roller_ski')
            """
        )
        conn.executemany(
            """
            INSERT INTO activity_types (
                id, name, sport, color, active, sort_order, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (1, "Threshold", "roller_ski", "#112233", 1, 10, now),
                (2, "Old drills", "running", None, 0, 20, now),
            ],
        )
        conn.execute(
            """
            INSERT INTO activity_annotations (
                activity_id, activity_type_id, created_at, updated_at
            ) VALUES (1, 1, ?, ?)
            """,
            (now, now),
        )
        conn.executemany(
            "INSERT INTO tags (id, name, color, active, created_at) VALUES (?, ?, ?, ?, ?)",
            [
                (1, "Quality", "#aa0000", 1, now),
                (2, "Archived", None, 0, now),
            ],
        )
        conn.execute("INSERT INTO activity_tags (activity_id, tag_id) VALUES (1, 1)")
        conn.execute(
            """
            INSERT INTO equipment_categories (
                id, name, selection_mode, created_at
            ) VALUES (1, 'Skis', 'single', ?)
            """,
            (now,),
        )
        conn.execute(
            "INSERT INTO equipment_category_sports (category_id, sport) VALUES (1, 'roller_ski')"
        )
        conn.executemany(
            """
            INSERT INTO equipment_items (
                id, category_id, name, brand, active, created_at, updated_at
            ) VALUES (?, 1, ?, ?, ?, ?, ?)
            """,
            [
                (1, "Race pair", "Acme", 1, now, now),
                (2, "Retired pair", None, 0, now, now),
            ],
        )
        conn.commit()
    return TestClient(create_app(cfg), base_url="http://localhost"), cfg


def test_filter_options_are_db_derived_and_hide_archived_metadata(
    metadata_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = metadata_client

    response = client.get("/api/v1/activities/filter-options")

    assert response.status_code == 200
    body = response.json()
    assert "roller_ski" in body["sports"]
    assert [item["name"] for item in body["activity_types"]] == ["Threshold"]
    assert body["activity_types"][0]["usage_count"] == 1
    assert [item["name"] for item in body["tags"]] == ["Quality"]
    assert body["tags"][0]["usage_count"] == 1
    assert body["equipment"] == [
        {
            "id": 1,
            "name": "Race pair",
            "category": "Skis",
            "brand": "Acme",
            "selection_mode": "single",
        }
    ]


def test_activity_type_crud_archives_referenced_and_deletes_unreferenced(
    metadata_client: tuple[TestClient, Config],
) -> None:
    client, cfg = metadata_client
    created = client.post(
        "/api/v1/activity-types",
        json={
            "name": " Endurance ",
            "sport": "roller_ski",
            "color": "#334455",
            "sort_order": 5,
        },
    )
    assert created.status_code == 200
    item_id = created.json()["id"]
    assert created.json()["name"] == "Endurance"
    assert client.get(f"/api/v1/activity-types/{item_id}").json()["id"] == item_id

    patched = client.patch(
        f"/api/v1/activity-types/{item_id}",
        json={"name": "Long endurance", "active": False},
    )
    assert patched.status_code == 200
    assert patched.json()["active"] is False
    reactivated = client.patch(
        f"/api/v1/activity-types/{item_id}",
        json={"active": True},
    )
    assert reactivated.status_code == 200
    assert reactivated.json()["active"] is True

    deleted = client.delete(f"/api/v1/activity-types/{item_id}")
    assert deleted.json() == {
        "id": item_id,
        "disposition": "deleted",
        "active": None,
        "usage_count": 0,
    }
    archived = client.delete("/api/v1/activity-types/1")
    assert archived.status_code == 200
    assert archived.json()["disposition"] == "archived"
    assert archived.json()["usage_count"] == 1

    include_archived = client.get(
        "/api/v1/activity-types",
        params={"include_archived": "true"},
    ).json()["items"]
    assert next(item for item in include_archived if item["id"] == 1)["active"] is False
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM activity_types WHERE id = ?",
            (item_id,),
        ).fetchone() == (0,)
        assert conn.execute("SELECT active FROM activity_types WHERE id = 1").fetchone() == (0,)


def test_tag_crud_archives_referenced_and_events_are_replayable(
    metadata_client: tuple[TestClient, Config],
) -> None:
    client, cfg = metadata_client
    created = client.post("/api/v1/tags", json={"name": " New tag ", "color": "#abcdef"})
    assert created.status_code == 200
    tag_id = created.json()["id"]
    assert client.get(f"/api/v1/tags/{tag_id}").json()["id"] == tag_id
    assert (
        client.patch(
            f"/api/v1/tags/{tag_id}",
            json={"name": "Renamed tag"},
        ).json()["name"]
        == "Renamed tag"
    )
    assert client.delete(f"/api/v1/tags/{tag_id}").json()["disposition"] == "deleted"

    archived = client.delete("/api/v1/tags/1")
    assert archived.status_code == 200
    assert archived.json() == {
        "id": 1,
        "disposition": "archived",
        "active": False,
        "usage_count": 1,
    }
    assert client.patch("/api/v1/tags/1", json={"active": True}).json()["active"] is True

    with sqlite3.connect(cfg.db_path) as conn:
        events = conn.execute(
            """
            SELECT event_type, payload_json
            FROM local_events
            WHERE aggregate_type IN ('activity_type', 'tag')
            ORDER BY id
            """
        ).fetchall()
    assert events
    for _event_type, payload_json in events:
        payload = json.loads(payload_json)
        assert payload["projection"]["table"] in {"activity_types", "tags"}
        assert payload["projection"]["operation"] in {"upsert", "delete"}
        assert payload["projection"]["key"]["id"] >= 1


def test_metadata_validation_and_schema_guards_use_typed_error_envelope(
    metadata_client: tuple[TestClient, Config],
) -> None:
    client, cfg = metadata_client
    invalid = client.post("/api/v1/tags", json={"name": "   "})
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "validation_error"
    json.dumps(invalid.json())

    empty_patch = client.patch("/api/v1/tags/1", json={})
    assert empty_patch.status_code == 422
    json.dumps(empty_patch.json())

    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            "DELETE FROM schema_version WHERE version = ?",
            (required_schema_version(),),
        )
        conn.commit()
    old = client.get("/api/v1/tags")
    assert old.status_code == 409
    assert old.json()["error"]["code"] == "schema_upgrade_required"


def test_metadata_rejects_database_newer_than_application(
    metadata_client: tuple[TestClient, Config],
) -> None:
    client, cfg = metadata_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute("INSERT INTO schema_version (version, applied_at) VALUES (999, '2026-07-25')")
        conn.commit()

    response = client.get("/api/v1/activities/filter-options")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "application_upgrade_required"


def test_metadata_missing_resources_and_name_conflicts_are_typed(
    metadata_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = metadata_client
    for endpoint in (
        "/api/v1/activity-types/999",
        "/api/v1/tags/999",
    ):
        response = client.get(endpoint)
        assert response.status_code == 404
        assert response.json()["error"]["code"].endswith("_not_found")

    assert client.patch("/api/v1/activity-types/999", json={"name": "Missing"}).status_code == 404
    assert client.delete("/api/v1/activity-types/999").status_code == 404
    assert client.patch("/api/v1/tags/999", json={"name": "Missing"}).status_code == 404
    assert client.delete("/api/v1/tags/999").status_code == 404

    activity_type_conflict = client.post(
        "/api/v1/activity-types",
        json={"name": "Threshold", "sport": "roller_ski"},
    )
    tag_conflict = client.post("/api/v1/tags", json={"name": "Quality"})
    assert activity_type_conflict.status_code == 409
    assert activity_type_conflict.json()["error"]["code"] == "activity_type_conflict"
    assert tag_conflict.status_code == 409
    assert tag_conflict.json()["error"]["code"] == "tag_conflict"
