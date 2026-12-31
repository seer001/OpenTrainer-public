"""Vertical Planning workflow contracts from preview through retained history."""

from __future__ import annotations

import sqlite3
from datetime import date

import pytest
from fastapi.testclient import TestClient

from opentrainer.api.app import create_app
from opentrainer.api.services import planning
from opentrainer.config import Config
from opentrainer.db.migrate import required_schema_version


def _draft_payload(event_type: str = "10k") -> dict:
    return {
        "discipline": "road_run",
        "event_type": event_type,
        "start_date": "2026-07-25",
        "race_date": "2026-10-25",
        "weekly_hours": 6,
        "periodization_mode": "hybrid",
        "target_value": 3000,
        "b_races": ["2026-09-20"],
        "fitness": {"vdot": 50, "current_ctl": 40},
    }


def test_preview_is_typed_and_does_not_persist(cfg: Config) -> None:
    client = TestClient(create_app(cfg), base_url="http://localhost")

    response = client.post(
        "/api/v1/planning/plans/preview",
        params={"as_of": "2026-07-25"},
        json=_draft_payload(),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["plan"]["status"] == "draft"
    assert body["goal"]["goal_kind"] == "time"
    assert body["phases"][0]["phase_type"] == "base"
    assert body["menu"]
    assert all("2026-07-25" <= workout["date"] < "2026-08-08" for workout in body["menu"])
    assert body["feasibility"]["state"] == "current"
    assert body["readiness"] == {
        "as_of": "2026-07-25",
        "band": "unknown",
        "score": None,
        "components": {},
        "drivers": ["insufficient_current_data"],
        "state": "missing",
        "reason": "insufficient_current_data",
    }
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM training_plans").fetchone() == (0,)


def test_draft_activate_archive_and_delete_guards_are_event_sourced(
    cfg: Config,
) -> None:
    client = TestClient(create_app(cfg), base_url="http://localhost")
    first = client.post("/api/v1/planning/plans", json=_draft_payload("5k"))
    second = client.post("/api/v1/planning/plans", json=_draft_payload("10k"))
    assert first.status_code == second.status_code == 201
    first_id, second_id = first.json()["plan_id"], second.json()["plan_id"]

    activated_first = client.post(f"/api/v1/planning/plans/{first_id}/activate")
    activated_second = client.post(f"/api/v1/planning/plans/{second_id}/activate")
    assert activated_first.json()["status"] == "active"
    assert activated_second.json()["previous_active_plan_id"] == first_id

    listed = client.get("/api/v1/planning/plans").json()
    assert listed["active_plan_id"] == second_id
    by_id = {item["id"]: item for item in listed["items"]}
    assert by_id[first_id]["status"] == "archived"
    assert by_id[first_id]["is_active"] is False
    assert by_id[second_id]["is_active"] is True

    active_delete = client.delete(f"/api/v1/planning/plans/{second_id}")
    archived_delete = client.delete(f"/api/v1/planning/plans/{first_id}")
    assert active_delete.status_code == archived_delete.status_code == 409
    assert active_delete.json()["error"]["code"] == "active_plan_cannot_be_deleted"
    assert archived_delete.json()["error"]["code"] == "archived_plan_cannot_be_deleted"

    third = client.post("/api/v1/planning/plans", json=_draft_payload("hm"))
    third_id = third.json()["plan_id"]
    deleted = client.delete(f"/api/v1/planning/plans/{third_id}")
    assert deleted.status_code == 200
    assert deleted.json()["status"] == "deleted"

    archived = client.post(f"/api/v1/planning/plans/{second_id}/archive")
    assert archived.status_code == 200
    assert archived.json()["status"] == "archived"
    with sqlite3.connect(cfg.db_path) as conn:
        event_types = {row[0] for row in conn.execute("SELECT event_type FROM local_events")}
        assert {
            "training_plan_draft_created",
            "training_plan_activated",
            "training_plan_archived",
            "training_plan_draft_deleted",
        } <= event_types


def test_plan_detail_menu_adherence_adaptation_and_history_are_typed(
    cfg: Config,
) -> None:
    client = TestClient(create_app(cfg), base_url="http://localhost")
    created = client.post("/api/v1/planning/plans", json=_draft_payload())
    plan_id = created.json()["plan_id"]
    client.post(f"/api/v1/planning/plans/{plan_id}/activate")

    detail = client.get(f"/api/v1/planning/plans/{plan_id}")
    menu = client.get(
        f"/api/v1/planning/plans/{plan_id}/menu",
        params={"as_of": "2026-07-25", "days": 14},
    )
    adherence = client.get(
        f"/api/v1/planning/plans/{plan_id}/adherence",
        params={"as_of": "2026-08-10"},
    )
    adaptation = client.get(
        f"/api/v1/planning/plans/{plan_id}/adaptation",
        params={"as_of": "2026-07-25"},
    )
    history = client.get(f"/api/v1/planning/plans/{plan_id}/history")

    assert detail.status_code == menu.status_code == adherence.status_code == 200
    assert adaptation.status_code == history.status_code == 200
    assert detail.json()["plan"]["weekly_hours"] == 6
    assert menu.json()["days"] == 14
    assert menu.json()["current_phase"]["phase_type"] == "base"
    assert adherence.json()["weeks"]
    assert adherence.json()["weeks"][0]["actual_load"] == 0
    assert adaptation.json()["state"] == "missing"
    assert adaptation.json()["reason"] == "insufficient_current_recovery_data"
    assert history.json() == {"plan_id": plan_id, "items": []}


def test_preview_rejects_missing_fitness_and_invalid_event_pair(cfg: Config) -> None:
    client = TestClient(create_app(cfg), base_url="http://localhost")
    missing = _draft_payload()
    missing["fitness"] = {}

    response = client.post("/api/v1/planning/plans/preview", json=missing)
    invalid = client.post(
        "/api/v1/planning/plans/preview",
        json={**_draft_payload(), "discipline": "cycling"},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "planning_fitness_inputs_missing"
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "validation_error"


@pytest.mark.parametrize(
    ("discipline", "event_type", "fitness", "expected_state", "expected_reason"),
    [
        ("cycling", "ftp", {"ftp": None}, "missing", "current_ftp_missing"),
        ("cycling", "ftp", {"ftp": 250.0}, "current", None),
        (
            "cycling",
            "climb",
            {"ftp": 250.0, "weight_kg": None},
            "missing",
            "current_ftp_or_weight_missing",
        ),
        (
            "cycling",
            "climb",
            {"ftp": 250.0, "weight_kg": 70.0},
            "current",
            None,
        ),
        (
            "cycling",
            "long",
            {"longest_ride_km": None},
            "missing",
            "cycling_distance_history_missing",
        ),
        (
            "cycling",
            "long",
            {"longest_ride_km": 100.0},
            "current",
            None,
        ),
        ("road_run", "10k", {"vdot": None}, "missing", "current_vdot_missing"),
    ],
)
def test_goal_feasibility_dispatches_to_the_analysis_core(
    discipline: str,
    event_type: str,
    fitness: dict[str, float | None],
    expected_state: str,
    expected_reason: str | None,
) -> None:
    complete_fitness = {
        "vdot": None,
        "ftp": None,
        "weight_kg": None,
        "longest_ride_km": None,
        "current_ctl": 40.0,
        **fitness,
    }

    result = planning._feasibility_resource(
        discipline=discipline,
        event_type=event_type,
        target_value=300.0 if discipline == "cycling" else 3000.0,
        race_date=date(2026, 10, 25),
        as_of=date(2026, 7, 25),
        fitness=complete_fitness,
    )

    assert result["state"] == expected_state
    assert result.get("reason") == expected_reason


def test_planning_transport_normalizers_reject_non_numbers_and_clean_nested_nan() -> None:
    assert planning._optional_number("not-a-number") is None
    assert planning._parse_prescription("{broken") == {}
    assert planning._parse_prescription("[]") == {}
    assert planning._clean_json_value({"series": [1.0, float("nan")]}) == {"series": [1.0, None]}


def test_planning_missing_resources_and_invalid_range_use_typed_errors(cfg: Config) -> None:
    client = TestClient(create_app(cfg), base_url="http://localhost")

    responses = [
        client.get("/api/v1/planning/plans/999"),
        client.post("/api/v1/planning/plans/999/activate"),
        client.post("/api/v1/planning/plans/999/archive"),
        client.get(
            "/api/v1/planning/plans/999/menu",
            params={"as_of": "2026-07-25"},
        ),
    ]
    invalid_range = client.get(
        "/api/v1/planning/calendar",
        params={"from": "2026-07-26", "to": "2026-07-25"},
    )
    missing_workout = client.post(
        "/api/v1/planning/matches/999",
        json={"activity_id": 1, "confirmed": True},
    )

    assert all(response.status_code == 404 for response in responses)
    assert all(response.json()["error"]["code"] == "plan_not_found" for response in responses)
    assert invalid_range.status_code == 400
    assert invalid_range.json()["error"]["code"] == "invalid_date_range"
    assert missing_workout.status_code == 404
    assert missing_workout.json()["error"]["code"] == "workout_not_found"


@pytest.mark.parametrize(
    ("schema_version", "expected_code"),
    [
        ("old", "schema_upgrade_required"),
        ("new", "application_upgrade_required"),
    ],
)
def test_planning_rejects_old_and_new_database_schemas(
    cfg: Config,
    schema_version: str,
    expected_code: str,
) -> None:
    with sqlite3.connect(cfg.db_path) as conn:
        if schema_version == "old":
            conn.execute(
                "DELETE FROM schema_version WHERE version = ?",
                (required_schema_version(),),
            )
        else:
            conn.execute(
                "INSERT INTO schema_version (version, applied_at) VALUES (999, '2026-07-25')"
            )
        conn.commit()

    client = TestClient(create_app(cfg), base_url="http://localhost")
    response = client.get("/api/v1/planning/plans")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == expected_code
