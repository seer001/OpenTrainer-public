"""Reporting an injury reaches the scheduler instead of stopping at a form."""
from __future__ import annotations

from datetime import date

import pytest
from fastapi.testclient import TestClient

from opentrainer.api.app import create_app
from opentrainer.config import Config

TODAY = "2026-03-01"


@pytest.fixture
def client(cfg: Config) -> TestClient:
    return TestClient(create_app(cfg), base_url="http://localhost")


def _report(client: TestClient, **payload) -> dict:
    response = client.post(
        f"/api/v1/planning/injury?as_of={TODAY}", json={"date": TODAY, **payload}
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_no_report_means_no_constraint(client: TestClient) -> None:
    body = client.get(f"/api/v1/planning/injury?as_of={TODAY}").json()
    assert body["current"] is None
    assert body["constraint"]["max_zone"] == "z3"
    assert body["constraint"]["suspend_primary_sport"] is False


def test_reporting_returns_the_constraint_immediately(client: TestClient) -> None:
    # Reporting a niggle should show what the plan will now refuse to prescribe,
    # not just acknowledge the form.
    body = _report(client, state="niggle")
    assert body["current"]["state"] == "niggle"
    assert body["constraint"]["max_zone"] == "z2"
    assert body["constraint"]["allow_long"] is True


def test_an_acute_injury_suspends_the_sport_and_asks_for_a_clinician(
    client: TestClient,
) -> None:
    body = _report(client, state="acute", tissue="muscle", site="left calf")
    assert body["constraint"]["suspend_primary_sport"] is True
    assert body["constraint"]["offload_sport"] == "cycling"
    assert body["constraint"]["clinical_referral"] is True


def test_bone_stress_gets_no_cross_training_and_a_screening_prompt(
    client: TestClient,
) -> None:
    body = _report(client, state="acute", tissue="bone_stress")
    assert body["constraint"]["offload_sport"] is None
    assert body["constraint"]["budget_scale"] == 0.0
    assert "screen_energy_availability" in body["constraint"]["reasons"]
    assert "mountjoy_2023_reds" in body["constraint"]["evidence_ids"]


def test_reports_accumulate_as_history(client: TestClient) -> None:
    # A return protocol is symptom-gated in both directions, so what was reported
    # and when is the record that decides whether a stage advances.
    _report(client, state="acute", tissue="muscle")
    _report(client, state="returning", stage=0, pain_during=1.0, pain_next_day=1.0)
    body = client.get(f"/api/v1/planning/injury?as_of={TODAY}").json()
    assert body["current"]["state"] == "returning"
    assert len(body["history"]) == 2


def test_the_return_protocol_length_is_reported_not_duplicated(
    client: TestClient,
) -> None:
    body = client.get(f"/api/v1/planning/injury?as_of={TODAY}").json()
    assert body["return_stages"] >= 4


def test_recovering_clears_the_constraint(client: TestClient) -> None:
    _report(client, state="acute", tissue="muscle")
    body = _report(client, state="none")
    assert body["constraint"]["suspend_primary_sport"] is False
    assert body["constraint"]["max_zone"] == "z3"


def test_an_out_of_range_pain_score_is_rejected(client: TestClient) -> None:
    response = client.post(
        f"/api/v1/planning/injury?as_of={TODAY}",
        json={"date": TODAY, "state": "returning", "pain_during": 42},
    )
    assert response.status_code == 422


def test_an_unknown_tissue_is_rejected(client: TestClient) -> None:
    response = client.post(
        f"/api/v1/planning/injury?as_of={TODAY}",
        json={"date": TODAY, "state": "acute", "tissue": "spirit"},
    )
    assert response.status_code == 422


def test_the_state_is_required(client: TestClient) -> None:
    response = client.post("/api/v1/planning/injury", json={"date": TODAY})
    assert response.status_code == 422


def test_reporting_reaches_the_adaptation_engine(cfg: Config) -> None:
    # The whole point: injury.py could already narrow what may be prescribed and
    # none of it was reachable, because nothing could report an injury.
    from opentrainer.analysis.planning import generator as g
    from opentrainer.analysis.planning import injury, store
    from opentrainer.api.services.planning import _injury_status

    draft = g.build_plan(
        "road_run", "10k", date(2026, 1, 1), date(2026, 4, 23),
        vdot=50.0, current_ctl=50.0, weekly_hours=5.0,
    )
    plan_id = store.save_plan(cfg, draft, target_value=None)
    store.report_injury(
        cfg, {"plan_id": plan_id, "date": TODAY, "state": "acute", "tissue": "muscle"}
    )
    status = _injury_status(cfg, plan_id, date(2026, 3, 1))
    assert status.state == "acute"
    assert injury.constrain(status).suspend_primary_sport is True


def test_deleting_a_plan_takes_its_injury_reports_with_it(cfg: Config) -> None:
    from opentrainer.analysis.planning import generator as g
    from opentrainer.analysis.planning import store

    draft = g.build_plan(
        "road_run", "10k", date(2026, 1, 1), date(2026, 4, 23),
        vdot=50.0, current_ctl=50.0, weekly_hours=5.0,
    )
    plan_id = store.save_plan(cfg, draft, target_value=None)
    store.report_injury(cfg, {"plan_id": plan_id, "date": TODAY, "state": "niggle"})
    store.delete_plan(cfg, plan_id)
    assert store.injury_history(cfg, plan_id) == []
