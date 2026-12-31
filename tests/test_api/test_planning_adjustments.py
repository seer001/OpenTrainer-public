"""Accepted adjustments persist, and the menu says which rows are overrides."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from opentrainer.analysis.planning import generator as g
from opentrainer.analysis.planning import store
from opentrainer.config import Config


@pytest.fixture
def plan(cfg: Config) -> tuple[Config, int, dict]:
    draft = g.build_plan(
        "road_run", "10k", date(2026, 1, 1), date(2026, 4, 23),
        vdot=50.0, current_ctl=50.0, weekly_hours=5.0,
    )
    plan_id = store.save_plan(cfg, draft, target_value=None)
    return cfg, plan_id, store.load_plan(cfg, plan_id)


def _override(workout: dict) -> dict:
    return {
        "workout_id": int(workout["id"]),
        "date": str(workout["date"]),
        "action": "swap_easy",
        "reason": "change_above_intensity_ceiling",
        "scale": 0.7,
        "from_type": workout["workout_type"],
        "workout_type": "easy",
        "target_duration_s": 1800.0,
        "target_load": 18.0,
        "prescription": {"type": "easy", "structure": "30 min @E"},
    }


def test_an_accepted_adjustment_survives_a_reload(plan) -> None:
    # The adaptation endpoint used to recompute from current state on every
    # request, so the menu moved whenever a night of HRV arrived.
    cfg, plan_id, loaded = plan
    workout = loaded["workouts"][2]
    assert store.accept_adjustments(cfg, plan_id, [_override(workout)]) == 1

    stored = store.load_adjustments(cfg, plan_id)
    assert int(workout["id"]) in stored
    again = store.load_adjustments(cfg, plan_id)
    assert again == stored


def test_the_original_session_is_still_recorded(plan) -> None:
    # An override layer, not a rewrite: "what was I told to do" and "what did the
    # plan originally say" stay separately answerable.
    cfg, plan_id, loaded = plan
    workout = loaded["workouts"][2]
    original_type = workout["workout_type"]
    store.accept_adjustments(cfg, plan_id, [_override(workout)])

    reloaded = store.load_plan(cfg, plan_id)
    same = next(row for row in reloaded["workouts"] if row["id"] == workout["id"])
    assert same["workout_type"] == original_type
    assert store.load_adjustments(cfg, plan_id)[int(workout["id"])]["workout_type"] == "easy"


def test_clearing_restores_the_plan(plan) -> None:
    cfg, plan_id, loaded = plan
    workout = loaded["workouts"][2]
    store.accept_adjustments(cfg, plan_id, [_override(workout)])
    assert store.clear_adjustments(cfg, plan_id) == 1
    assert store.load_adjustments(cfg, plan_id) == {}


def test_accepting_twice_replaces_rather_than_duplicates(plan) -> None:
    cfg, plan_id, loaded = plan
    workout = loaded["workouts"][2]
    store.accept_adjustments(cfg, plan_id, [_override(workout)])
    revised = _override(workout) | {"target_duration_s": 1200.0}
    store.accept_adjustments(cfg, plan_id, [revised])
    stored = store.load_adjustments(cfg, plan_id)
    assert len(stored) == 1
    assert stored[int(workout["id"])]["target_duration_s"] == 1200.0


def test_the_readiness_snapshot_travels_with_the_row(plan) -> None:
    # So an accepted change can still be explained once the state that produced
    # it is long gone.
    cfg, plan_id, loaded = plan
    workout = loaded["workouts"][2]
    store.accept_adjustments(
        cfg, plan_id, [_override(workout)], state={"readiness_band": "red", "tsb": -31.0}
    )
    row = store.load_adjustments(cfg, plan_id)[int(workout["id"])]
    assert "red" in row["state_json"]


def test_deleting_a_plan_takes_its_adjustments_with_it(plan) -> None:
    cfg, plan_id, loaded = plan
    workout = loaded["workouts"][2]
    store.accept_adjustments(cfg, plan_id, [_override(workout)])
    store.delete_plan(cfg, plan_id)
    assert store.load_adjustments(cfg, plan_id) == {}


def test_the_menu_serves_the_override_and_flags_it(plan) -> None:
    from opentrainer.api.services.planning import plan_menu

    cfg, plan_id, loaded = plan
    workout = next(
        row for row in loaded["workouts"] if row["workout_type"] not in ("rest", "race")
    )
    store.accept_adjustments(cfg, plan_id, [_override(workout)])

    day = workout["date"] if isinstance(workout["date"], date) else date.fromisoformat(
        str(workout["date"])
    )
    menu = plan_menu(cfg, plan_id, as_of=day - timedelta(days=1), days=7)
    item = next(row for row in menu["items"] if str(row["date"]) == str(day))
    assert item["workout_type"] == "easy"
    assert item["adjusted"] is True
    assert item["adjustment_reason"] == "change_above_intensity_ceiling"
    assert all(
        other["adjusted"] is False for other in menu["items"] if str(other["date"]) != str(day)
    )


def test_accept_and_clear_round_trip_over_http(plan) -> None:
    from fastapi.testclient import TestClient

    from opentrainer.api.app import create_app

    cfg, plan_id, loaded = plan
    client = TestClient(create_app(cfg), base_url="http://localhost")

    # No recovery data in a synthetic database, so there is nothing to accept and
    # the endpoint says so rather than writing an empty override set.
    response = client.post(f"/api/v1/planning/plans/{plan_id}/adaptation/accept")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "adaptation_unavailable"

    workout = next(
        row for row in loaded["workouts"] if row["workout_type"] not in ("rest", "race")
    )
    store.accept_adjustments(cfg, plan_id, [_override(workout)])
    cleared = client.delete(f"/api/v1/planning/plans/{plan_id}/adaptation")
    assert cleared.status_code == 200
    assert cleared.json()["cleared"] == 1
