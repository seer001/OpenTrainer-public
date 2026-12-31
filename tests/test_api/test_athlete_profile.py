"""The athlete profile: stated values, config fallback, and derivation.

The profile is what makes the app usable by someone who owns nothing but a
tape measure and a bathroom scale, so the layering matters: what the athlete
states must win, what they leave blank must fall through, and the UI must be
able to tell the two apart.
"""

from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from opentrainer.api.app import create_app
from opentrainer.api.repositories.athlete import resolve_athlete_config
from opentrainer.config import Config


@pytest.fixture
def client(cfg: Config) -> TestClient:
    return TestClient(create_app(cfg), base_url="http://localhost")


def test_an_unset_profile_states_nothing(client: TestClient):
    body = client.get("/api/v1/settings/athlete").json()

    assert body["height_cm"] is None
    assert body["birth_date"] is None
    assert body["updated_at"] is None


def test_a_stated_profile_round_trips(client: TestClient):
    response = client.put(
        "/api/v1/settings/athlete",
        json={
            "height_cm": 176.5,
            "birth_date": "1990-04-12",
            "gender": "male",
            "max_hr": 188,
            "resting_hr": 48,
            "hr_zones": [120, 140, 155, 170, 188],
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["height_cm"] == 176.5
    assert body["birth_date"] == "1990-04-12"
    assert body["hr_zones"] == [120, 140, 155, 170]
    assert body["warnings"] == ["legacy_terminal_cap_dropped:hr_zones"]
    assert body["updated_at"] is not None

    # The compatibility reader never writes the deprecated terminal cap back.
    with sqlite3.connect(client.app.state.config.db_path) as conn:
        stored = conn.execute("SELECT hr_zones_json FROM athlete_profile WHERE id = 1").fetchone()
    assert stored == ("[120,140,155,170]",)


def test_the_response_separates_stated_values_from_effective_ones(client: TestClient):
    """The UI has to be able to show what was derived rather than entered."""
    client.put("/api/v1/settings/athlete", json={"max_hr": 191})

    body = client.get("/api/v1/settings/athlete").json()

    assert body["max_hr"] == 191
    assert body["effective"]["max_hr"] == 191
    # Gender was never stated, but the analysis layer still needs one.
    assert body["gender"] is None
    assert body["effective"]["gender"] == "male"


def test_omitting_a_field_clears_it_rather_than_merging(client: TestClient):
    """A PUT states the whole profile, so a field can actually be un-stated."""
    client.put("/api/v1/settings/athlete", json={"height_cm": 176.5, "max_hr": 188})

    client.put("/api/v1/settings/athlete", json={"max_hr": 190})

    body = client.get("/api/v1/settings/athlete").json()
    assert body["max_hr"] == 190
    assert body["height_cm"] is None


def test_the_stored_profile_overrides_config_toml(cfg: Config, client: TestClient):
    """config.toml keeps existing installations working, but is the fallback."""
    from dataclasses import replace

    from opentrainer.config import AthleteConfig

    configured = replace(cfg, athlete=AthleteConfig(max_hr=185, gender="female"))
    assert resolve_athlete_config(configured).max_hr == 185

    client.put("/api/v1/settings/athlete", json={"max_hr": 191})

    merged = resolve_athlete_config(configured)
    assert merged.max_hr == 191
    # Gender was not stated in the DB, so config.toml still answers it.
    assert merged.gender == "female"


def test_birth_date_supplies_the_birth_year_the_analysis_layer_wants(
    cfg: Config, client: TestClient
):
    client.put("/api/v1/settings/athlete", json={"birth_date": "1990-04-12"})

    assert resolve_athlete_config(cfg).birth_year == 1990


def test_a_resting_rate_above_maximum_is_refused(client: TestClient):
    response = client.put("/api/v1/settings/athlete", json={"max_hr": 150, "resting_hr": 160})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_athlete_profile"


def test_heart_rate_zones_must_ascend(client: TestClient):
    response = client.put("/api/v1/settings/athlete", json={"hr_zones": [120, 140, 130, 170, 188]})

    assert response.status_code == 422


def test_zone_bounds_must_number_four_or_legacy_five(client: TestClient):
    too_short = client.put("/api/v1/settings/athlete", json={"hr_zones": [120, 140, 170]})
    canonical = client.put("/api/v1/settings/athlete", json={"hr_zones": [120, 140, 155, 170]})

    assert too_short.status_code == 422
    assert canonical.status_code == 200
    assert canonical.json()["hr_zones"] == [120, 140, 155, 170]
    assert canonical.json()["warnings"] == []


def test_profile_writes_are_replayable(cfg: Config, client: TestClient):
    client.put("/api/v1/settings/athlete", json={"height_cm": 176.5})

    with sqlite3.connect(cfg.db_path) as conn:
        events = conn.execute(
            "SELECT event_type FROM local_events WHERE aggregate_type = 'athlete_profile'"
        ).fetchall()

    assert events == [("athlete_profile.updated",)]


def test_bmi_is_derived_from_a_stated_height_when_a_scale_does_not_report_one(
    client: TestClient,
):
    """The whole point of storing height: make a plain scale produce a BMI."""
    client.put("/api/v1/settings/athlete", json={"height_cm": 176.0})

    measurement = client.put(
        "/api/v1/body/measurements/2026-08-25", json={"weight_kg": 68.4}
    ).json()

    assert measurement["bmi"] == pytest.approx(22.08, abs=0.01)


def test_a_reported_bmi_is_never_overwritten_by_derivation(client: TestClient):
    client.put("/api/v1/settings/athlete", json={"height_cm": 176.0})

    measurement = client.put(
        "/api/v1/body/measurements/2026-08-25", json={"weight_kg": 68.4, "bmi": 21.9}
    ).json()

    assert measurement["bmi"] == 21.9


def test_without_a_stated_height_bmi_stays_missing_rather_than_guessed(
    client: TestClient,
):
    measurement = client.put(
        "/api/v1/body/measurements/2026-08-25", json={"weight_kg": 68.4}
    ).json()

    assert measurement["bmi"] is None
