"""Routine without a goal race, over the wire (ADR-0013).

The point of the feature is that it needs no plan, so every test here runs
against a database that has never held one.
"""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from opentrainer.api.app import create_app
from opentrainer.config import Config

AS_OF = date(2026, 8, 26)  # a Wednesday
PATTERN = (
    {0: 40.0, 1: 55.0, 3: 45.0, 5: 80.0},
    {0: 50.0, 1: 60.0, 3: 55.0, 4: 35.0, 5: 100.0},
    {1: 45.0, 3: 50.0, 5: 90.0},
    {0: 45.0, 1: 65.0, 3: 40.0, 4: 40.0, 5: 110.0},
)


def _seed(cfg: Config, weeks: int = 12, sport: str = "running") -> None:
    monday = AS_OF - timedelta(days=AS_OF.weekday())
    rows = []
    for week in range(1, weeks + 1):
        start = monday - timedelta(weeks=week)
        for weekday, minutes in PATTERN[week % len(PATTERN)].items():
            day = start + timedelta(days=weekday)
            rows.append(
                (
                    len(rows) + 1,
                    f"{day.isoformat()}T07:00:00+00:00",
                    f"{day.isoformat()}T08:00:00+00:00",
                    sport,
                    minutes * 60.0,
                    minutes * 180.0,
                    minutes * 1.2,
                    140.0,
                )
            )
    with sqlite3.connect(cfg.db_path) as conn:
        conn.executemany(
            """
            INSERT INTO activities
                (id, source, source_activity_id, start_time, end_time, sport,
                 duration_s, distance_m, exercise_load, avg_hr, excluded)
            VALUES (?, 'garmin', ?, ?, ?, ?, ?, ?, ?, ?, 0)
            """,
            [(row[0], row[0], *row[1:]) for row in rows],
        )


@pytest.fixture
def client(cfg: Config) -> TestClient:
    _seed(cfg)
    return TestClient(create_app(cfg), base_url="http://localhost")


def _menu(client: TestClient, **params) -> dict:
    response = client.get(
        "/api/v1/planning/routine", params={"as_of": AS_OF.isoformat(), **params}
    )
    assert response.status_code == 200, response.text
    return response.json()


def _adopt(client: TestClient, day: date) -> dict:
    response = client.post(
        "/api/v1/planning/routine/adopt",
        params={"as_of": AS_OF.isoformat()},
        json={"date": day.isoformat()},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _first_session_date(menu: dict) -> date:
    return next(
        date.fromisoformat(item["date"])
        for item in menu["items"]
        if item["workout_type"] != "rest"
    )


# --- the menu ---------------------------------------------------------------------


def test_a_menu_exists_without_any_plan(client: TestClient, cfg: Config) -> None:
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM training_plans").fetchone()[0] == 0
    body = _menu(client)
    assert body["items"]
    assert all(item["plan_id"] is None for item in body["items"])
    assert body["days"] == 14


def test_the_menu_reports_all_three_zones(client: TestClient) -> None:
    body = _menu(client)
    assert set(body["distribution"]) == {"z1", "z2", "z3"}
    assert body["distribution"]["z1"] > 0
    assert body["distribution_target"]["z1"] > body["distribution_target"]["z2"]


def test_the_menu_says_where_its_numbers_came_from(client: TestClient) -> None:
    body = _menu(client)
    progression = body["progression"]
    assert progression["anchor_source"] == "realized"
    assert progression["anchor_min"] > 0
    assert progression["profile_source"] == "inferred"
    assert body["sport"] == "running"
    assert body["sport_source"] == "detected"


def test_an_empty_database_still_answers_and_labels_the_seed(cfg: Config) -> None:
    body = _menu(TestClient(create_app(cfg), base_url="http://localhost"))
    assert body["items"]
    assert "profile_is_a_seed" in body["warnings"]
    assert body["progression"]["anchor_source"] == "baseline"


def test_missing_recovery_data_keeps_the_menu_and_names_the_gap(
    client: TestClient,
) -> None:
    body = _menu(client)
    assert body["items"]
    assert body["adaptation"]["state"] == "missing"
    assert body["adaptation"]["reason"] == "insufficient_current_recovery_data"


def test_the_sport_can_be_overridden(client: TestClient) -> None:
    body = _menu(client, sport="cycling")
    assert body["sport"] == "cycling"
    assert body["sport_source"] == "requested"
    assert all(item["sport"] == "cycling" for item in body["items"])


def test_the_same_horizon_is_returned_for_the_same_day(client: TestClient) -> None:
    first, second = _menu(client), _menu(client)
    assert [item["date"] for item in first["items"]] == [
        item["date"] for item in second["items"]
    ]
    assert first["progression"] == second["progression"]


# --- adopting one session ----------------------------------------------------------


def test_adopting_stores_the_session_the_engine_produced(client: TestClient) -> None:
    menu = _menu(client)
    day = _first_session_date(menu)
    served = next(item for item in menu["items"] if item["date"] == day.isoformat())
    adopted = _adopt(client, day)
    assert adopted["workout_type"] == served["workout_type"]
    assert adopted["target_load"] == pytest.approx(served["target_load"])
    assert _menu(client)["items"][0]["adopted"] is True


def test_adopting_twice_leaves_one_row(client: TestClient, cfg: Config) -> None:
    day = _first_session_date(_menu(client))
    _adopt(client, day)
    _adopt(client, day)
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM routine_workouts").fetchone()[0] == 1


def test_a_past_date_cannot_be_adopted(client: TestClient) -> None:
    response = client.post(
        "/api/v1/planning/routine/adopt",
        params={"as_of": AS_OF.isoformat()},
        json={"date": (AS_OF - timedelta(days=1)).isoformat()},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "routine_date_in_the_past"


def test_a_date_beyond_the_horizon_cannot_be_adopted(client: TestClient) -> None:
    response = client.post(
        "/api/v1/planning/routine/adopt",
        params={"as_of": AS_OF.isoformat()},
        json={"date": (AS_OF + timedelta(days=30)).isoformat()},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "routine_date_outside_horizon"


def test_an_adopted_session_can_be_dropped(client: TestClient) -> None:
    adopted = _adopt(client, _first_session_date(_menu(client)))
    response = client.delete(
        f"/api/v1/planning/routine/{adopted['routine_workout_id']}"
    )
    assert response.status_code == 200
    assert response.json() == {
        "routine_workout_id": adopted["routine_workout_id"],
        "deleted": True,
    }
    assert client.delete(
        f"/api/v1/planning/routine/{adopted['routine_workout_id']}"
    ).status_code == 404


# --- completion of that one session -------------------------------------------------


def _log_activity(cfg: Config, day: date, sport: str, minutes: float, load: float) -> int:
    activity_id = 90_000 + day.toordinal() % 1000
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            """
            INSERT INTO activities
                (id, source, source_activity_id, start_time, end_time, sport,
                 duration_s, distance_m, exercise_load, tss, avg_hr, excluded)
            VALUES (?, 'garmin', ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
            """,
            (
                activity_id,
                activity_id,
                f"{day.isoformat()}T07:00:00+00:00",
                f"{day.isoformat()}T08:00:00+00:00",
                sport,
                minutes * 60.0,
                minutes * 180.0,
                load,
                load,
                140.0,
            ),
        )
    return activity_id


def test_a_matched_activity_gives_that_session_a_completion(
    client: TestClient, cfg: Config
) -> None:
    menu = _menu(client)
    day = _first_session_date(menu)
    adopted = _adopt(client, day)
    activity_id = _log_activity(
        cfg, day, adopted["sport"], adopted["target_duration_s"] / 60.0, 40.0
    )
    response = client.post(
        f"/api/v1/planning/routine/{adopted['routine_workout_id']}/match",
        json={"activity_id": activity_id, "confirmed": True},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["activity_id"] == activity_id
    assert body["match_confirmed"] is True
    assert body["state"] == "current"
    # Minutes against minutes. Prescribed load is a TSS-style estimate while
    # realized load is the TRIMP-scaled blend, so dividing the two would report a
    # completed session as a 1.8x overshoot.
    assert body["basis"] == "duration"
    assert body["completion"] == pytest.approx(1.0, rel=1e-3)


def test_completion_is_not_capped_at_one(client: TestClient, cfg: Config) -> None:
    day = _first_session_date(_menu(client))
    adopted = _adopt(client, day)
    activity_id = _log_activity(
        cfg, day, adopted["sport"], adopted["target_duration_s"] / 60.0 * 2, 40.0
    )
    body = client.post(
        f"/api/v1/planning/routine/{adopted['routine_workout_id']}/match",
        json={"activity_id": activity_id, "confirmed": True},
    ).json()
    assert body["completion"] == pytest.approx(2.0, rel=1e-3)


def test_an_unmatched_session_says_so_rather_than_reporting_zero(
    client: TestClient,
) -> None:
    adopted = _adopt(client, _first_session_date(_menu(client)))
    assert adopted["activity_id"] is None
    assert adopted["completion"] is None
    assert adopted["state"] == "missing"
    assert adopted["reason"] == "no_comparable_actual"


def test_a_zero_load_does_not_read_as_a_zero_percent_session(
    client: TestClient, cfg: Config
) -> None:
    # A real 34-minute run whose analysis had produced no load yet reported 0%
    # completion. A missing measurement is not a measured zero (ADR-0004).
    day = _first_session_date(_menu(client))
    adopted = _adopt(client, day)
    activity_id = _log_activity(
        cfg, day, adopted["sport"], adopted["target_duration_s"] / 60.0, 0.0
    )
    body = client.post(
        f"/api/v1/planning/routine/{adopted['routine_workout_id']}/match",
        json={"activity_id": activity_id, "confirmed": True},
    ).json()
    assert body["load_ratio"] is None
    assert body["completion"] == pytest.approx(1.0, rel=1e-3)


def test_a_match_can_be_removed(client: TestClient, cfg: Config) -> None:
    day = _first_session_date(_menu(client))
    adopted = _adopt(client, day)
    activity_id = _log_activity(cfg, day, adopted["sport"], 50.0, 40.0)
    routine_id = adopted["routine_workout_id"]
    client.post(
        f"/api/v1/planning/routine/{routine_id}/match",
        json={"activity_id": activity_id, "confirmed": True},
    )
    body = client.post(
        f"/api/v1/planning/routine/{routine_id}/match", json={"confirmed": False}
    ).json()
    assert body["match_confirmed"] is False


def test_a_match_must_be_the_same_day(client: TestClient, cfg: Config) -> None:
    day = _first_session_date(_menu(client))
    adopted = _adopt(client, day)
    other = _log_activity(cfg, day + timedelta(days=1), adopted["sport"], 50.0, 40.0)
    response = client.post(
        f"/api/v1/planning/routine/{adopted['routine_workout_id']}/match",
        json={"activity_id": other, "confirmed": True},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "routine_match_date_mismatch"


# --- history -------------------------------------------------------------------------


def test_history_returns_adopted_sessions_with_their_completion(
    client: TestClient, cfg: Config
) -> None:
    day = _first_session_date(_menu(client))
    adopted = _adopt(client, day)
    activity_id = _log_activity(cfg, day, adopted["sport"], 50.0, 30.0)
    client.post(
        f"/api/v1/planning/routine/{adopted['routine_workout_id']}/match",
        json={"activity_id": activity_id, "confirmed": True},
    )
    body = client.get("/api/v1/planning/routine/history").json()
    assert body["matched"] == 1
    assert body["items"][0]["routine_workout_id"] == adopted["routine_workout_id"]
    assert body["median_completion"] is not None


def test_history_lists_a_session_adopted_for_a_future_day(client: TestClient) -> None:
    # The menu said "adopted" while the record of adoptions said none had ever
    # happened, because the listing only looked at dates already past.
    adopted = _adopt(client, _first_session_date(_menu(client)))
    body = client.get("/api/v1/planning/routine/history").json()
    assert [item["routine_workout_id"] for item in body["items"]] == [
        adopted["routine_workout_id"]
    ]


def test_history_is_empty_before_anything_is_adopted(client: TestClient) -> None:
    body = client.get("/api/v1/planning/routine/history").json()
    assert body["items"] == []
    assert body["matched"] == 0
    assert body["median_completion"] is None


# --- the schema guard applies here too ------------------------------------------------


def test_an_older_schema_is_refused(older_schema_cfg: Config) -> None:
    client = TestClient(create_app(older_schema_cfg), base_url="http://localhost")
    response = client.get("/api/v1/planning/routine")
    assert response.status_code == 409
