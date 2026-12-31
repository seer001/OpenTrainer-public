"""Body composition entered by hand — the path that needs no device at all.

An InBody printout or a bathroom scale is the only training data some people
have, so this endpoint has to work standalone: weight alone is a valid reading,
and the fields a simple scale cannot measure must stay missing rather than
being stored as zero.
"""

from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from opentrainer.api.app import create_app
from opentrainer.config import Config


@pytest.fixture
def client(cfg: Config) -> TestClient:
    return TestClient(create_app(cfg), base_url="http://localhost")


def _put(client: TestClient, day: str, **body):
    return client.put(f"/api/v1/body/measurements/{day}", json=body)


def test_weight_alone_is_a_complete_measurement(client: TestClient):
    """A bathroom scale gives one number and that has to be enough."""
    response = _put(client, "2026-08-25", weight_kg=68.4)

    assert response.status_code == 200
    body = response.json()
    assert body["weight_kg"] == 68.4
    assert body["source"] == "manual"
    # Not measured is not zero.
    assert body["body_fat_pct"] is None
    assert body["muscle_mass_kg"] is None
    assert body["bmi"] is None


def test_a_full_body_composition_scan_round_trips(client: TestClient):
    response = _put(
        client,
        "2026-08-25",
        weight_kg=68.4,
        body_fat_pct=13.2,
        muscle_mass_kg=55.1,
        body_water_pct=61.8,
        bmi=21.4,
        note="InBody 770",
    )

    assert response.status_code == 200
    assert response.json() == {
        "date": "2026-08-25",
        "weight_kg": 68.4,
        "body_fat_pct": 13.2,
        "muscle_mass_kg": 55.1,
        "body_water_pct": 61.8,
        "bmi": 21.4,
        "source": "manual",
        "note": "InBody 770",
    }


def test_re_entering_a_day_replaces_it_rather_than_duplicating(client: TestClient):
    _put(client, "2026-08-25", weight_kg=68.4)
    _put(client, "2026-08-25", weight_kg=68.9, body_fat_pct=13.0)

    listing = client.get(
        "/api/v1/body/measurements", params={"from": "2026-08-01", "to": "2026-08-31"}
    ).json()
    assert len(listing["items"]) == 1
    assert listing["items"][0]["weight_kg"] == 68.9
    assert listing["items"][0]["body_fat_pct"] == 13.0


def test_the_listing_is_windowed_and_ordered(client: TestClient):
    for day, kg in (("2026-08-01", 70.0), ("2026-08-15", 69.0), ("2026-09-01", 68.0)):
        _put(client, day, weight_kg=kg)

    listing = client.get(
        "/api/v1/body/measurements", params={"from": "2026-08-01", "to": "2026-08-31"}
    ).json()

    assert [item["date"] for item in listing["items"]] == ["2026-08-01", "2026-08-15"]
    assert listing["from"] == "2026-08-01"
    assert listing["to"] == "2026-08-31"


def test_an_inverted_window_is_a_typed_error(client: TestClient):
    response = client.get(
        "/api/v1/body/measurements", params={"from": "2026-08-31", "to": "2026-08-01"}
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_date_range"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("weight_kg", 0),
        ("weight_kg", -1),
        ("weight_kg", 501),
        ("body_fat_pct", -0.1),
        ("body_fat_pct", 100.1),
        ("body_water_pct", 101),
        ("bmi", 0),
    ],
)
def test_physiologically_impossible_values_are_refused(client: TestClient, field, value):
    body = {"weight_kg": 68.4, field: value}
    response = _put(client, "2026-08-25", **body)

    assert response.status_code == 422


def test_unknown_fields_are_refused_rather_than_silently_dropped(client: TestClient):
    response = _put(client, "2026-08-25", weight_kg=68.4, visceral_fat=7)

    assert response.status_code == 422


def test_deleting_a_measurement_removes_it(client: TestClient):
    _put(client, "2026-08-25", weight_kg=68.4)

    deleted = client.delete("/api/v1/body/measurements/2026-08-25")

    assert deleted.status_code == 204
    listing = client.get(
        "/api/v1/body/measurements", params={"from": "2026-08-01", "to": "2026-08-31"}
    ).json()
    assert listing["items"] == []


def test_deleting_a_day_that_was_never_recorded_is_a_typed_404(client: TestClient):
    response = client.delete("/api/v1/body/measurements/2026-08-25")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "body_measurement_not_found"


def test_every_write_is_replayable_from_the_event_ledger(cfg: Config, client: TestClient):
    """The archive, not the database, is the record of what was entered."""
    _put(client, "2026-08-25", weight_kg=68.4, body_fat_pct=13.2)
    _put(client, "2026-08-26", weight_kg=68.1)
    client.delete("/api/v1/body/measurements/2026-08-26")

    with sqlite3.connect(cfg.db_path) as conn:
        events = conn.execute(
            "SELECT event_type, aggregate_key FROM local_events "
            "WHERE aggregate_type = 'weight' ORDER BY id"
        ).fetchall()

    assert events == [
        ("weight.upserted", "weight:2026-08-25"),
        ("weight.upserted", "weight:2026-08-26"),
        ("weight.deleted", "weight:2026-08-26"),
    ]


def test_measurements_survive_an_archive_replay(cfg: Config, client: TestClient, tmp_path):
    """Rebuilding the database from events reproduces what was entered."""
    from opentrainer.archive.replay import _project_local_event
    from opentrainer.db.migrate import apply_migrations

    _put(client, "2026-08-25", weight_kg=68.4, body_fat_pct=13.2, note="InBody")
    _put(client, "2026-08-26", weight_kg=68.1)
    client.delete("/api/v1/body/measurements/2026-08-26")

    rebuilt = tmp_path / "replayed.db"
    apply_migrations(rebuilt)
    with sqlite3.connect(cfg.db_path) as source, sqlite3.connect(rebuilt) as target:
        events = source.execute(
            "SELECT id, event_type, payload_json FROM local_events "
            "WHERE aggregate_type = 'weight' ORDER BY id"
        ).fetchall()
        for event in events:
            _project_local_event(target, event)
        target.commit()
        replayed = target.execute(
            "SELECT date, weight_kg, body_fat_pct, note FROM weight_log ORDER BY date"
        ).fetchall()

    # 08-26 was entered and then deleted, so the replay must not resurrect it.
    assert replayed == [("2026-08-25", 68.4, 13.2, "InBody")]
