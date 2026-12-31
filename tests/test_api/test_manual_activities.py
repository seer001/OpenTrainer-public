"""Entering an activity by hand — the path for someone with no device at all.

A hand-entered session must be a first-class row: it counts toward load, it
replays from the archive, and it is honest about being an entry rather than a
measurement.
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


def _post(client: TestClient, **body):
    return client.post("/api/v1/activities", json=body)


def test_a_start_time_and_sport_are_enough(client: TestClient):
    """Someone recording a gym session may genuinely know nothing else."""
    response = _post(client, start_time="2026-08-25T07:00:00+08:00", sport="strength")

    assert response.status_code == 201
    assert response.json()["activity_id"] > 0
    assert response.json()["possible_duplicate_of"] is None


def test_a_hand_entered_activity_identifies_itself_as_manual(
    cfg: Config, client: TestClient
):
    """It must never be mistaken for something a device measured."""
    activity_id = _post(
        client, start_time="2026-08-25T07:00:00+08:00", sport="running", duration_s=1800
    ).json()["activity_id"]

    with sqlite3.connect(cfg.db_path) as conn:
        source, source_activity_id = conn.execute(
            "SELECT source, source_activity_id FROM activities WHERE id = ?", (activity_id,)
        ).fetchone()

    assert source == "manual"
    assert source_activity_id  # a locally issued id, not a provider's


def test_it_appears_in_the_activity_list(client: TestClient):
    _post(
        client,
        start_time="2026-08-25T07:00:00+08:00",
        sport="running",
        duration_s=1800,
        distance_m=5000,
    )

    listing = client.get(
        "/api/v1/activities", params={"from": "2026-08-01", "to": "2026-08-31"}
    ).json()

    assert len(listing["items"]) == 1
    assert listing["items"][0]["source"] == "manual"
    assert listing["items"][0]["distance_m"] == 5000


def test_duration_is_derived_from_an_end_time_when_not_stated(
    cfg: Config, client: TestClient
):
    activity_id = _post(
        client,
        start_time="2026-08-25T07:00:00+08:00",
        end_time="2026-08-25T07:45:00+08:00",
        sport="running",
    ).json()["activity_id"]

    with sqlite3.connect(cfg.db_path) as conn:
        duration = conn.execute(
            "SELECT duration_s FROM activities WHERE id = ?", (activity_id,)
        ).fetchone()[0]

    assert duration == 2700


def test_fields_that_were_not_stated_stay_missing(cfg: Config, client: TestClient):
    """Not entered is not zero."""
    activity_id = _post(
        client, start_time="2026-08-25T07:00:00+08:00", sport="strength"
    ).json()["activity_id"]

    with sqlite3.connect(cfg.db_path) as conn:
        distance, avg_hr, calories = conn.execute(
            "SELECT distance_m, avg_hr, calories FROM activities WHERE id = ?",
            (activity_id,),
        ).fetchone()

    assert (distance, avg_hr, calories) == (None, None, None)


def test_an_end_time_before_the_start_is_a_typed_error(client: TestClient):
    response = _post(
        client,
        start_time="2026-08-25T08:00:00+08:00",
        end_time="2026-08-25T07:00:00+08:00",
        sport="running",
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_activity"


def test_an_average_above_the_maximum_heart_rate_is_refused(client: TestClient):
    response = _post(
        client,
        start_time="2026-08-25T07:00:00+08:00",
        sport="running",
        avg_hr=180,
        max_hr=170,
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_activity"


@pytest.mark.parametrize(
    ("field", "value"),
    [("duration_s", 0), ("distance_m", -1), ("avg_hr", 0), ("rpe", 11), ("feeling", 6)],
)
def test_impossible_values_are_refused(client: TestClient, field, value):
    response = _post(
        client, start_time="2026-08-25T07:00:00+08:00", sport="running", **{field: value}
    )

    assert response.status_code == 422


def test_unknown_fields_are_refused(client: TestClient):
    response = _post(
        client, start_time="2026-08-25T07:00:00+08:00", sport="running", vo2max=52.0
    )

    assert response.status_code == 422


def test_a_likely_duplicate_is_reported_but_still_recorded(client: TestClient):
    """Show the duplicate; never silently merge or refuse the entry."""
    first = _post(
        client, start_time="2026-08-25T07:00:00+08:00", sport="running", duration_s=3600
    ).json()

    second = _post(
        client, start_time="2026-08-25T07:00:30+08:00", sport="running", duration_s=3590
    ).json()

    assert second["possible_duplicate_of"] == first["activity_id"]
    assert second["activity_id"] != first["activity_id"]


def test_a_different_session_the_same_day_is_not_flagged(client: TestClient):
    _post(client, start_time="2026-08-25T07:00:00+08:00", sport="running", duration_s=3600)

    evening = _post(
        client, start_time="2026-08-25T18:00:00+08:00", sport="running", duration_s=1800
    ).json()

    assert evening["possible_duplicate_of"] is None


def test_entry_invalidates_the_derived_analysis(cfg: Config, client: TestClient):
    """A new session changes load and fitness, so they must be marked stale."""
    _post(client, start_time="2026-08-25T07:00:00+08:00", sport="running", duration_s=1800)

    with sqlite3.connect(cfg.db_path) as conn:
        reasons = [
            row[0]
            for row in conn.execute("SELECT reason FROM analysis_invalidations")
        ]
        source_revision, built_revision = conn.execute(
            "SELECT source_revision, built_revision FROM analysis_state WHERE id = 1"
        ).fetchone()

    assert reasons == ["source_data_changed"]
    # The snapshots are now behind the source, which is what makes them stale.
    assert source_revision > built_revision


def test_entry_is_replayable_from_the_event_ledger(cfg: Config, client: TestClient):
    _post(client, start_time="2026-08-25T07:00:00+08:00", sport="running", duration_s=1800)

    with sqlite3.connect(cfg.db_path) as conn:
        events = conn.execute(
            "SELECT event_type FROM local_events WHERE aggregate_type = 'activity'"
        ).fetchall()

    assert events == [("activity.entered",)]


def test_a_local_offset_entry_is_stored_in_utc(cfg: Config, client: TestClient):
    """Every activity timestamp is stored in UTC, whatever the client sent.

    The list and calendar queries compare start_time as a *string* against a
    UTC boundary, so a row kept at a local offset sorts by its wall clock
    instead of its instant and silently vanishes from date ranges.
    """
    activity_id = _post(
        client,
        start_time="2026-08-25T18:00:00+08:00",
        sport="running",
        duration_s=3600,
    ).json()["activity_id"]

    with sqlite3.connect(cfg.db_path) as conn:
        stored = conn.execute(
            "SELECT start_time FROM activities WHERE id = ?", (activity_id,)
        ).fetchone()[0]

    assert stored == "2026-08-25T10:00:00+00:00"


def test_an_evening_entry_still_appears_in_that_day_range(client: TestClient):
    """The regression the UTC rule exists to prevent."""
    _post(
        client,
        start_time="2026-08-25T18:00:00+08:00",
        sport="running",
        duration_s=3600,
        distance_m=11000,
    )

    listing = client.get(
        "/api/v1/activities", params={"from": "2026-08-25", "to": "2026-08-25"}
    ).json()

    assert [item["distance_m"] for item in listing["items"]] == [11000]


def test_a_naive_timestamp_is_read_as_utc_not_silently_shifted(
    cfg: Config, client: TestClient
):
    activity_id = _post(
        client, start_time="2026-08-25T10:00:00", sport="running", duration_s=1800
    ).json()["activity_id"]

    with sqlite3.connect(cfg.db_path) as conn:
        stored = conn.execute(
            "SELECT start_time FROM activities WHERE id = ?", (activity_id,)
        ).fetchone()[0]

    assert stored == "2026-08-25T10:00:00+00:00"
