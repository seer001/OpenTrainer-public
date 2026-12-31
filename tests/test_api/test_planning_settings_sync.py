"""Contract tests for planning, equipment, settings, and sync routes."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from opentrainer.analysis import sync_adapter as _sync
from opentrainer.api.app import create_app
from opentrainer.api.services.sync import job_coordinator
from opentrainer.config import Config
from opentrainer.db.migrate import required_schema_version


def _seed_planning_data(cfg: Config) -> None:
    now = "2026-07-12T12:00:00+00:00"
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            """
            INSERT INTO activities (
                id, start_time, end_time, sport, sub_sport, duration_s,
                distance_m, exercise_load, excluded
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                1,
                "2026-07-10T12:00:00+00:00",
                "2026-07-10T12:30:00+00:00",
                "running",
                "road",
                1800,
                5000,
                50,
                0,
            ),
        )
        conn.execute(
            """
            INSERT INTO activity_analysis (
                activity_id, trimp, trimp_method, algorithm_version,
                inputs_hash, computed_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (1, 50, "stream", "daily-bundle:v2", "plan", now),
        )
        conn.execute(
            """
            INSERT INTO training_goals (
                id, created_at, discipline, event_type, target_date, priority
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (1, now, "road_run", "10k", "2026-09-01", "A"),
        )
        conn.execute(
            """
            INSERT INTO training_plans (
                id, goal_id, created_at, start_date, race_date, status
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (1, 1, now, "2026-07-01", "2026-09-01", "active"),
        )
        conn.execute(
            """
            INSERT INTO plan_phases (
                id, plan_id, phase_index, phase_type, start_date, end_date
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (1, 1, 0, "base", "2026-07-01", "2026-07-31"),
        )
        conn.execute(
            """
            INSERT INTO plan_workouts (
                id, plan_id, phase_id, date, sport, workout_type,
                target_load, target_duration_s, status, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (1, 1, 1, "2026-07-10", "running", "easy", 50, 1800, "planned", "Keep easy"),
        )
        conn.execute(
            "INSERT INTO sync_runs "
            "(started_at, ended_at, mode, status, items_synced) VALUES (?, ?, ?, ?, ?)",
            (now, now, "api", "success", 1),
        )
        conn.commit()


@pytest.fixture
def planning_client(cfg: Config) -> tuple[TestClient, Config]:
    _seed_planning_data(cfg)
    return TestClient(create_app(cfg), base_url="http://localhost"), cfg


def test_planning_calendar_wraps_store_and_matches_completed_activity(
    planning_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = planning_client
    response = client.get(
        "/api/v1/planning/calendar",
        params={"from": "2026-07-10", "to": "2026-07-10"},
    )

    assert response.status_code == 200
    day = response.json()["days"][0]
    assert day["planned"][0]["workout_type"] == "easy"
    assert day["completed"][0]["activity_id"] == 1
    assert day["matches"][0]["confidence"] > 0.9


def test_planning_match_persists_through_calendar_and_can_be_unconfirmed(
    planning_client: tuple[TestClient, Config],
) -> None:
    client, cfg = planning_client
    initial = client.get(
        "/api/v1/planning/calendar", params={"from": "2026-07-10", "to": "2026-07-10"}
    ).json()["days"][0]["matches"][0]
    assert initial["confirmed"] is False

    confirmed = client.post(
        "/api/v1/planning/matches/1",
        json={"activity_id": 1, "confirmed": True},
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["confirmed"] is True

    after_confirm = client.get(
        "/api/v1/planning/calendar", params={"from": "2026-07-10", "to": "2026-07-10"}
    ).json()["days"][0]["matches"][0]
    assert after_confirm["confirmed"] is True
    assert after_confirm["activity_id"] == 1

    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute(
            "SELECT activity_id FROM plan_adherence WHERE plan_workout_id = 1"
        ).fetchone() == (1,)

    unconfirmed = client.post(
        "/api/v1/planning/matches/1",
        json={"activity_id": 1, "confirmed": False},
    )
    assert unconfirmed.status_code == 200
    assert unconfirmed.json()["confirmed"] is False
    after_unconfirm = client.get(
        "/api/v1/planning/calendar", params={"from": "2026-07-10", "to": "2026-07-10"}
    ).json()["days"][0]["matches"][0]
    assert after_unconfirm["confirmed"] is False


@pytest.mark.parametrize(
    ("activity_id", "expected_code"),
    [
        (2, "planning_match_date_mismatch"),
        (3, "planning_match_sport_mismatch"),
    ],
)
def test_planning_confirmation_rejects_date_and_sport_mismatches(
    planning_client: tuple[TestClient, Config],
    activity_id: int,
    expected_code: str,
) -> None:
    client, cfg = planning_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.executemany(
            """
            INSERT INTO activities (
                id, start_time, end_time, sport, sub_sport, duration_s,
                distance_m, exercise_load, excluded
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    2, "2026-07-11T12:00:00+00:00", "2026-07-11T12:30:00+00:00",
                    "running", "road", 1800, 5000, 50, 0,
                ),
                (
                    3, "2026-07-10T13:00:00+00:00", "2026-07-10T13:30:00+00:00",
                    "cycling", "road", 1800, 5000, 50, 0,
                ),
            ],
        )
        conn.commit()

    response = client.post(
        "/api/v1/planning/matches/1",
        json={"activity_id": activity_id, "confirmed": True},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == expected_code
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM plan_adherence WHERE plan_workout_id = 1"
        ).fetchone() == (0,)


def test_rest_workout_never_matches_an_activity(
    planning_client: tuple[TestClient, Config],
) -> None:
    client, cfg = planning_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            "UPDATE plan_workouts SET workout_type = 'rest' WHERE id = 1"
        )
        conn.commit()

    day = client.get(
        "/api/v1/planning/calendar",
        params={"from": "2026-07-10", "to": "2026-07-10"},
    ).json()["days"][0]

    assert day["matches"] == [
        {
            "workout_id": 1,
            "activity_id": None,
            "confidence": None,
            "confirmed": False,
            "reason": "rest_workout",
        }
    ]
    response = client.post(
        "/api/v1/planning/matches/1",
        json={"activity_id": 1, "confirmed": True},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "planning_rest_workout_cannot_match"


def test_planning_auto_match_never_falls_back_across_sports(
    planning_client: tuple[TestClient, Config],
) -> None:
    client, cfg = planning_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute("UPDATE plan_workouts SET sport = 'cycling' WHERE id = 1")
        conn.commit()

    match = client.get(
        "/api/v1/planning/calendar",
        params={"from": "2026-07-10", "to": "2026-07-10"},
    ).json()["days"][0]["matches"][0]

    assert match["activity_id"] is None
    assert match["confidence"] is None
    assert match["reason"] == "no_same_sport_candidate"


def test_planning_low_confidence_returns_no_candidate_and_reason(
    planning_client: tuple[TestClient, Config],
) -> None:
    client, cfg = planning_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            """
            UPDATE plan_workouts
            SET target_load = 5000, target_duration_s = 30000
            WHERE id = 1
            """
        )
        conn.commit()

    match = client.get(
        "/api/v1/planning/calendar",
        params={"from": "2026-07-10", "to": "2026-07-10"},
    ).json()["days"][0]["matches"][0]

    assert match["activity_id"] is None
    assert match["confidence"] < 0.75
    assert match["reason"] == "low_confidence"


def test_plan_list_and_detail_use_stable_list_contract(
    planning_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = planning_client
    listed = client.get("/api/v1/planning/plans")
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    detail = client.get("/api/v1/planning/plans/1")
    assert detail.status_code == 200
    assert detail.json()["plan"]["id"] == 1
    assert detail.json()["workouts"][0]["prescription"] == {}


def test_seventeen_plan_fixture_scopes_current_views_to_the_one_active_plan(
    planning_client: tuple[TestClient, Config],
) -> None:
    client, cfg = planning_client
    now = "2026-07-12T12:00:00+00:00"
    with sqlite3.connect(cfg.db_path) as conn:
        conn.executemany(
            """
            INSERT INTO training_plans (
                id, created_at, start_date, race_date, status
            ) VALUES (?, ?, ?, ?, 'draft')
            """,
            [
                (plan_id, now, "2026-07-01", "2026-09-01")
                for plan_id in range(2, 18)
            ],
        )
        conn.executemany(
            """
            INSERT INTO plan_workouts (
                id, plan_id, date, sport, workout_type,
                target_load, target_duration_s, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    plan_id,
                    plan_id,
                    "2026-07-10",
                    "running",
                    "easy",
                    float(plan_id * 10),
                    1800.0,
                    "planned",
                )
                for plan_id in range(2, 18)
            ],
        )
        conn.execute("UPDATE training_plans SET status = 'archived' WHERE id = 16")
        conn.commit()

    params = {"from": "2026-07-10", "to": "2026-07-10"}
    planning_day = client.get("/api/v1/planning/calendar", params=params).json()["days"][0]
    activity_day = client.get("/api/v1/activities/calendar", params=params).json()["days"][0]
    dashboard = client.get("/api/v1/dashboard", params=params).json()
    dashboard_plan = next(
        panel for panel in dashboard["panels"] if panel["id"] == "training_plan"
    )["data"]

    assert [item["plan_id"] for item in planning_day["planned"]] == [1]
    assert [item["plan_id"] for item in activity_day["planned_workouts"]] == [1]
    assert dashboard_plan == {
        "planned_count": 1,
        "target_load": 50.0,
        "target_duration_s": 1800.0,
    }

    draft_params = {**params, "plan_id": 17}
    assert [
        item["plan_id"]
        for item in client.get(
            "/api/v1/planning/calendar", params=draft_params
        ).json()["days"][0]["planned"]
    ] == [17]
    assert [
        item["plan_id"]
        for item in client.get(
            "/api/v1/activities/calendar", params=draft_params
        ).json()["days"][0]["planned_workouts"]
    ] == [17]

    archived = client.get(
        "/api/v1/planning/calendar", params={**params, "plan_id": 16}
    ).json()["days"][0]
    assert archived["planned"] == []


def test_equipment_category_item_default_and_retire(
    planning_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = planning_client
    category = client.post(
        "/api/v1/equipment/categories",
        json={"name": "Shoes", "selection_mode": "single", "sports": ["running"]},
    )
    assert category.status_code == 200
    category_id = category.json()["id"]
    item = client.post(
        "/api/v1/equipment/items",
        json={"category_id": category_id, "name": "Daily Trainer", "brand": "Acme"},
    )
    assert item.status_code == 200
    item_id = item.json()["id"]
    updated = client.patch(
        f"/api/v1/equipment/items/{item_id}",
        json={"active": False, "default_sports": ["running"]},
    )
    assert updated.status_code == 400
    assert updated.json()["error"]["code"] == "inactive_equipment_default"
    retired = client.patch(f"/api/v1/equipment/items/{item_id}", json={"active": False})
    assert retired.status_code == 200
    assert retired.json()["active"] is False
    categories = client.get("/api/v1/equipment/categories").json()["items"]
    assert categories[0]["items"][0]["id"] == item_id


def test_equipment_category_can_be_edited_without_losing_sport_scope(
    planning_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = planning_client
    category = client.post(
        "/api/v1/equipment/categories",
        json={"name": "Bike", "selection_mode": "single", "sports": ["cycling"]},
    )
    assert category.status_code == 200
    category_id = category.json()["id"]

    updated = client.patch(
        f"/api/v1/equipment/categories/{category_id}",
        json={
            "name": "Road bikes",
            "selection_mode": "multiple",
            "sports": ["cycling", "gravel_cycling"],
        },
    )

    assert updated.status_code == 200
    assert updated.json()["name"] == "Road bikes"
    assert updated.json()["selection_mode"] == "multiple"
    assert updated.json()["sports"] == ["cycling", "gravel_cycling"]


def test_equipment_full_lifecycle_fields_defaults_and_reactivation(
    planning_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = planning_client
    category = client.post(
        "/api/v1/equipment/categories",
        json={
            "name": "Lifecycle shoes",
            "selection_mode": "single",
            "sports": ["running", "trail_running"],
        },
    )
    created = client.post(
        "/api/v1/equipment/items",
        json={
            "category_id": category.json()["id"],
            "name": "Mountain trainer",
            "brand": "Acme",
            "max_distance_m": 800_000,
            "max_duration_s": 360_000,
            "purchased_at": "2026-06-01",
            "notes": "Rotate weekly",
            "default_sports": ["trail_running"],
        },
    )

    assert created.status_code == 200
    item = created.json()
    assert item["purchased_at"] == "2026-06-01"
    assert item["notes"] == "Rotate weekly"
    assert item["max_duration_s"] == 360_000
    assert item["default_sports"] == ["trail_running"]

    retired = client.patch(
        f"/api/v1/equipment/items/{item['id']}",
        json={"active": False},
    )
    assert retired.status_code == 200
    assert retired.json()["active"] is False
    assert retired.json()["retired_at"] is not None
    assert retired.json()["default_sports"] == []

    reactivated = client.patch(
        f"/api/v1/equipment/items/{item['id']}",
        json={
            "active": True,
            "purchased_at": "2026-06-02",
            "max_duration_s": 400_000,
            "notes": "Reactivated",
            "default_sports": ["running"],
        },
    )
    assert reactivated.status_code == 200
    assert reactivated.json()["active"] is True
    assert reactivated.json()["retired_at"] is None
    assert reactivated.json()["purchased_at"] == "2026-06-02"
    assert reactivated.json()["max_duration_s"] == 400_000
    assert reactivated.json()["notes"] == "Reactivated"
    assert reactivated.json()["default_sports"] == ["running"]


def test_equipment_reports_bound_activity_totals_and_enforces_single_selection(
    planning_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = planning_client
    category = client.post(
        "/api/v1/equipment/categories",
        json={"name": "Single shoes", "selection_mode": "single", "sports": ["running"]},
    )
    assert category.status_code == 200
    category_id = category.json()["id"]
    first = client.post(
        "/api/v1/equipment/items",
        json={"category_id": category_id, "name": "Trainer A", "initial_distance_m": 1000},
    )
    second = client.post(
        "/api/v1/equipment/items",
        json={"category_id": category_id, "name": "Trainer B"},
    )
    assert first.status_code == second.status_code == 200
    first_id = first.json()["id"]
    second_id = second.json()["id"]

    conflict = client.put(
        "/api/v1/activities/1/equipment", json={"equipment_ids": [first_id, second_id]}
    )
    assert conflict.status_code == 400
    assert conflict.json()["error"]["code"] == "equipment_selection_conflict"

    linked = client.put(
        "/api/v1/activities/1/equipment", json={"equipment_ids": [first_id]}
    )
    assert linked.status_code == 200
    item = client.get("/api/v1/equipment/items").json()["items"]
    first_row = next(row for row in item if row["id"] == first_id)
    assert first_row["initial_distance_m"] == 1000
    assert first_row["activity_distance_m"] == 5000
    assert first_row["total_distance_m"] == 6000
    assert first_row["activity_duration_s"] == 1800
    assert first_row["total_duration_s"] == 1800


def test_equipment_rejects_multiple_to_single_when_activity_has_two_items(
    planning_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = planning_client
    category = client.post(
        "/api/v1/equipment/categories",
        json={"name": "Multi shoes", "selection_mode": "multiple", "sports": ["running"]},
    )
    category_id = category.json()["id"]
    first = client.post("/api/v1/equipment/items", json={"category_id": category_id, "name": "A"})
    second = client.post("/api/v1/equipment/items", json={"category_id": category_id, "name": "B"})
    linked = client.put(
        "/api/v1/activities/1/equipment",
        json={"equipment_ids": [first.json()["id"], second.json()["id"]]},
    )
    assert linked.status_code == 200

    changed = client.patch(
        f"/api/v1/equipment/categories/{category_id}",
        json={"selection_mode": "single"},
    )
    assert changed.status_code == 409
    assert changed.json()["error"]["code"] == "equipment_selection_conflict"


def test_equipment_cannot_leave_inactive_item_as_default(
    planning_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = planning_client
    category = client.post(
        "/api/v1/equipment/categories",
        json={"name": "Default shoes", "selection_mode": "single", "sports": ["running"]},
    )
    item = client.post(
        "/api/v1/equipment/items",
        json={"category_id": category.json()["id"], "name": "Default"},
    )
    item_id = item.json()["id"]
    rejected = client.patch(
        f"/api/v1/equipment/items/{item_id}",
        json={"active": False, "default_sports": ["running"]},
    )
    assert rejected.status_code == 400
    assert rejected.json()["error"]["code"] == "inactive_equipment_default"

    client.patch(f"/api/v1/equipment/items/{item_id}", json={"default_sports": ["running"]})
    retired = client.patch(f"/api/v1/equipment/items/{item_id}", json={"active": False})
    assert retired.status_code == 200
    assert retired.json()["default_sports"] == []


def test_preferences_layout_and_saved_views_validate_json_contracts(
    planning_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = planning_client
    display = client.put(
        "/api/v1/preferences/display",
        json={"theme": "dark", "density": "compact", "units": "metric"},
    )
    assert display.status_code == 200
    assert display.json()["value"]["theme"] == "dark"
    invalid = client.put("/api/v1/preferences/display", json={"theme": "neon"})
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "validation_error"

    layout = client.put(
        "/api/v1/dashboard/layout",
        json={"panels": [{"id": "activity_browser", "order": 0, "width": 3}]},
    )
    assert layout.status_code == 200
    assert layout.json()["panels"][0]["width"] == 3

    view = client.post(
        "/api/v1/saved-views",
        json={
            "view_type": "activities",
            "name": "Runs",
            "config": {"sports": ["running"], "distance_min_m": 1000},
            "is_default": True,
        },
    )
    assert view.status_code == 200
    duplicate = client.post(
        "/api/v1/saved-views",
        json={"view_type": "activities", "name": "Runs", "config": {}},
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "saved_view_conflict"


def test_osm_tile_consent_defaults_off_persists_and_revokes_with_local_events(
    planning_client: tuple[TestClient, Config],
) -> None:
    client, cfg = planning_client

    default = client.get("/api/v1/preferences/display")
    assert default.status_code == 200
    assert default.json()["value"]["allow_osm_tiles"] is False

    base = default.json()["value"]
    enabled = client.put(
        "/api/v1/preferences/display",
        json={**base, "allow_osm_tiles": True},
    )
    unchanged = client.put(
        "/api/v1/preferences/display",
        json={**base, "allow_osm_tiles": True},
    )
    revoked = client.put(
        "/api/v1/preferences/display",
        json={**base, "allow_osm_tiles": False},
    )

    assert enabled.status_code == unchanged.status_code == revoked.status_code == 200
    assert enabled.json()["value"]["allow_osm_tiles"] is True
    assert revoked.json()["value"]["allow_osm_tiles"] is False
    with sqlite3.connect(cfg.db_path) as conn:
        events = conn.execute(
            """
            SELECT event_type,
                   json_extract(payload_json, '$.projection.values.value_json')
            FROM local_events
            WHERE aggregate_key = 'preference:display'
            ORDER BY id
            """
        ).fetchall()
    assert [event[0] for event in events] == ["preference.created", "preference.updated"]
    assert '"allow_osm_tiles":true' in events[0][1]
    assert '"allow_osm_tiles":false' in events[1][1]


def test_activity_saved_view_round_trips_the_typed_filter_and_layout_contract(
    planning_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = planning_client
    config = {
        "schema_version": 1,
        "period": "custom",
        "anchor": "2026-07-12",
        "from": "2026-07-01",
        "to": "2026-07-12",
        "search": "tempo",
        "sports": ["running"],
        "activity_types": ["tempo"],
        "tags": ["quality", "race-specific"],
        "equipment": ["daily trainer"],
        "distance_min_m": 5000,
        "distance_max_m": 20000,
        "load_min": 40,
        "load_max": 150,
        "include_excluded": True,
        "sort": "load_desc",
        "page_size": 100,
        "column_visibility": {"date": True, "load": False},
        "column_order": ["date", "activity", "load"],
        "density": "compact",
    }
    response = client.post(
        "/api/v1/saved-views",
        json={"view_type": "activities", "name": "Tempo filter", "config": config},
    )

    assert response.status_code == 200
    saved = response.json()["config"]
    assert saved["sports"] == ["running"]
    assert saved["activity_types"] == ["tempo"]
    assert saved["tags"] == ["quality", "race-specific"]
    assert saved["distance_min_m"] == 5000
    assert saved["include_excluded"] is True
    assert saved["column_visibility"] == {"date": True, "load": False}
    assert saved["density"] == "compact"
    assert "page" not in saved

    listed = client.get("/api/v1/saved-views")
    assert listed.status_code == 200
    assert listed.json()["items"][0]["config"] == saved


def test_sync_status_preserves_partial_result_and_job_conflict(
    planning_client: tuple[TestClient, Config], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _cfg = planning_client
    monkeypatch.setattr(_sync, "login_or_reason", lambda _cfg: (object(), None))
    monkeypatch.setattr(
        _sync,
        "run_action",
        lambda *_args, **_kwargs: _sync.SyncResult(
            ok=False,
            items=1,
            status="partial",
            errors=[{"type": "activity", "error": "timeout"}],
            summary="one item failed",
        ),
    )
    result = client.post("/api/v1/sync/daily", json={"limit": 1})
    assert result.status_code == 200
    assert result.json()["status"] == "partial"
    assert result.json()["errors"][0]["type"] == "activity"
    status = client.get("/api/v1/sync/status")
    assert status.status_code == 200
    body = status.json()
    assert body["last"] == {
        "started_at": "2026-07-12T12:00:00+00:00",
        "ended_at": "2026-07-12T12:00:00+00:00",
        "mode": "api",
        "status": "success",
        "items_synced": 1,
        "error": None,
    }
    assert body["coverage"]["activity"] == {
        "latest_date": "2026-07-10",
        "age_days": (date.today() - date(2026, 7, 10)).days,
    }
    assert body["coverage"]["wellness"] == {
        "latest_date": None,
        "age_days": None,
    }
    assert body["coverage"]["hrv"] == {"latest_date": None, "age_days": None}
    assert body["coverage"]["snapshot"] == {
        "latest_date": None,
        "age_days": None,
    }
    assert body["job_active"] is False

    assert job_coordinator.try_begin() is True
    try:
        conflict = client.post("/api/v1/sync/daily", json={"limit": 1})
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "job_conflict"
    finally:
        job_coordinator.finish()


def test_sync_status_uses_a_named_openapi_response_model(
    planning_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = planning_client
    operation = client.get("/api/v1/openapi.json").json()["paths"][
        "/api/v1/sync/status"
    ]["get"]

    assert operation["responses"]["200"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/SyncStatusResponse"
    }


def test_sync_action_and_rebuild_use_named_openapi_response_models(
    planning_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = planning_client
    paths = client.get("/api/v1/openapi.json").json()["paths"]

    sync_schema = paths["/api/v1/sync/daily"]["post"]["responses"]["200"][
        "content"
    ]["application/json"]["schema"]
    rebuild_schema = paths["/api/v1/analysis/rebuild"]["post"]["responses"]["200"][
        "content"
    ]["application/json"]["schema"]

    assert sync_schema == {"$ref": "#/components/schemas/SyncActionResponse"}
    assert rebuild_schema == {"$ref": "#/components/schemas/AnalysisRebuildResponse"}
    schemas = client.get("/api/v1/openapi.json").json()["components"]["schemas"]
    assert schemas["SyncStatusResponse"]["properties"]["partial_errors"]["items"] == {
        "$ref": "#/components/schemas/SyncErrorResponse"
    }
    assert schemas["SyncActionResponse"]["properties"]["errors"]["items"] == {
        "$ref": "#/components/schemas/SyncErrorResponse"
    }
    assert schemas["SyncErrorResponse"]["additionalProperties"] is False


def test_sync_and_rebuild_fail_closed_when_schema_upgrade_is_required(
    planning_client: tuple[TestClient, Config],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _existing_client, cfg = planning_client
    old_db = tmp_path / "old-schema.db"
    with sqlite3.connect(cfg.db_path) as source, sqlite3.connect(old_db) as destination:
        source.backup(destination)
    with sqlite3.connect(old_db) as conn:
        conn.execute("PRAGMA journal_mode = DELETE")
        conn.execute(
            "DELETE FROM schema_version WHERE version = ?",
            (required_schema_version(),),
        )
    client = TestClient(
        create_app(replace(cfg, db_path=old_db)), base_url="http://localhost"
    )
    login_calls: list[str] = []
    monkeypatch.setattr(
        _sync,
        "login_or_reason",
        lambda _cfg: (login_calls.append("login"), None),
    )

    sync_response = client.post("/api/v1/sync/daily", json={"limit": 1})
    rebuild_response = client.post("/api/v1/analysis/rebuild?dry_run=false")

    for response in (sync_response, rebuild_response):
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "schema_upgrade_required"
        assert response.json()["error"]["details"] == {
            "current_schema_version": required_schema_version() - 1,
            "required_schema_version": required_schema_version(),
            "maintenance": "schema_upgrade_required",
        }
    assert login_calls == []
