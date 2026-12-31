"""Contract and query-plan tests for the activities API."""

from __future__ import annotations

import json
import sqlite3
from datetime import date

import pytest
from fastapi.testclient import TestClient

from opentrainer.api.app import create_app
from opentrainer.api.repositories.activities import (
    ActivityFilters,
    explain_activity_query,
    list_activities,
)
from opentrainer.config import Config


def _seed_activity_data(cfg: Config) -> None:
    now = "2026-07-12T12:00:00+00:00"
    with sqlite3.connect(cfg.db_path) as conn:
        conn.executemany(
            """
            INSERT INTO activities (id, source, source_activity_id, start_time, end_time,
                sport, sub_sport, duration_s, distance_m, calories, elevation_gain_m, avg_hr,
                max_hr, exercise_load, tss, vo2max_after, rpe, feeling, excluded)
            VALUES (?, 'garmin', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    1,
                    1001,
                    "2026-01-10T12:00:00+00:00",
                    "2026-01-10T12:50:00+00:00",
                    "running",
                    "road",
                    3000,
                    10000,
                    600,
                    80,
                    150,
                    170,
                    80,
                    None,
                    49.0,
                    7,
                    4,
                    0,
                ),
                (
                    2,
                    1002,
                    "2026-01-09T12:00:00+00:00",
                    "2026-01-09T13:00:00+00:00",
                    "cycling",
                    "road",
                    3600,
                    20000,
                    700,
                    120,
                    140,
                    165,
                    120,
                    None,
                    None,
                    None,
                    None,
                    0,
                ),
                (
                    3,
                    1003,
                    "2026-01-08T12:00:00+00:00",
                    "2026-01-08T12:30:00+00:00",
                    "running",
                    "trail",
                    1800,
                    5000,
                    300,
                    200,
                    145,
                    175,
                    40,
                    None,
                    47.0,
                    None,
                    None,
                    1,
                ),
                (
                    4,
                    1004,
                    "2026-01-11T12:00:00+00:00",
                    "2026-01-11T13:00:00+00:00",
                    "hiking",
                    None,
                    3600,
                    8000,
                    400,
                    350,
                    125,
                    150,
                    None,
                    30,
                    None,
                    None,
                    None,
                    0,
                ),
                (
                    5,
                    1005,
                    "2026-02-01T12:00:00+00:00",
                    "2026-02-01T14:00:00+00:00",
                    "running",
                    "road",
                    7200,
                    21000,
                    1200,
                    150,
                    155,
                    180,
                    180,
                    None,
                    51.0,
                    8,
                    3,
                    0,
                ),
            ],
        )
        conn.execute(
            "INSERT INTO activity_types (id, name, sport, color, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (1, "Tempo", "running", "#3366cc", now),
        )
        conn.executemany(
            """
            INSERT INTO activity_annotations (
                activity_id, title, notes, activity_type_id, route_name,
                include_in_vo2max, version, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (1, "Tempo Park", "river interval", 1, "Riverside", 1, 1, now, now),
                (2, "Bike commute", "work route", None, None, 1, 1, now, now),
            ],
        )
        conn.executemany(
            "INSERT INTO tags (id, name, color, created_at) VALUES (?, ?, ?, ?)",
            [(1, "key", "#ff0000", now), (2, "easy", "#00aa00", now)],
        )
        conn.executemany(
            "INSERT INTO activity_tags (activity_id, tag_id) VALUES (?, ?)",
            [(1, 1), (1, 2), (2, 2)],
        )
        conn.execute(
            "INSERT INTO equipment_categories (id, name, created_at) VALUES (?, ?, ?)",
            (1, "Shoes", now),
        )
        conn.execute(
            """
            INSERT INTO equipment_items (
                id, category_id, name, brand, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (1, 1, "Racer One", "Acme", now, now),
        )
        conn.executemany(
            "INSERT INTO activity_equipment (activity_id, equipment_id) VALUES (?, ?)",
            [(1, 1), (5, 1)],
        )
        conn.executemany(
            """
            INSERT INTO activity_analysis (
                activity_id, trimp, trimp_method, effective_vo2max,
                vo2max_method, aerobic_decoupling, algorithm_version,
                inputs_hash, computed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (1, 90.0, "stream", 50.5, "gap", 3.2, "daily-bundle:v2", "hash-1", now),
                (
                    2,
                    110.0,
                    "average_hr_fallback",
                    None,
                    None,
                    None,
                    "daily-bundle:v2",
                    "hash-2",
                    now,
                ),
                (5, 190.0, "stream", 52.0, "gap", 2.1, "daily-bundle:v2", "hash-5", now),
            ],
        )
        conn.execute(
            """
            INSERT INTO training_plans (
                id, created_at, start_date, race_date, status
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (1, now, "2026-01-01", "2026-03-01", "active"),
        )
        conn.executemany(
            """
            INSERT INTO plan_workouts (
                id, plan_id, date, sport, workout_type, prescription_json,
                target_load, target_duration_s, status, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    1,
                    1,
                    "2026-01-10",
                    "running",
                    "tempo",
                    '{"pace":"threshold"}',
                    95,
                    3000,
                    "planned",
                    "Keep controlled",
                ),
                (2, 1, "2026-01-12", "cycling", "easy", None, 40, 2400, "planned", None),
            ],
        )
        conn.commit()


@pytest.fixture
def api_client(cfg: Config) -> tuple[TestClient, Config]:
    _seed_activity_data(cfg)
    return TestClient(create_app(cfg), base_url="http://localhost"), cfg


def test_nullable_float_tolerates_junk_text() -> None:
    from opentrainer.api.repositories.activities import _nullable_float

    assert _nullable_float("junk") is None
    assert _nullable_float(None) is None
    assert _nullable_float("12.5") == 12.5
    assert _nullable_float(float("inf")) is None


def test_list_contract_and_joined_metadata(api_client: tuple[TestClient, Config]) -> None:
    client, _cfg = api_client

    response = client.get(
        "/api/v1/activities",
        params={"from": "2026-01-01", "to": "2026-02-28", "page_size": 10},
    )

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"items", "page", "page_size", "total"}
    assert (body["page"], body["page_size"], body["total"]) == (1, 10, 4)
    assert [item["id"] for item in body["items"]] == [5, 4, 1, 2]

    tempo = next(item for item in body["items"] if item["id"] == 1)
    assert tempo["annotation"]["title"] == "Tempo Park"
    assert tempo["activity_type"]["name"] == "Tempo"
    assert {tag["name"] for tag in tempo["tags"]} == {"key", "easy"}
    assert tempo["equipment"][0]["name"] == "Racer One"
    assert tempo["analysis"]["trimp"] == 90.0
    assert tempo["load"] == 90.0
    assert tempo["date"] == "2026-01-10"


def test_filters_sort_and_pagination_keep_total_in_sync(
    api_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = api_client

    response = client.get(
        "/api/v1/activities",
        params=[
            ("from", "2026-01-01"),
            ("to", "2026-02-28"),
            ("sports", "running"),
            ("distance_min_m", "9000"),
            ("load_min", "80"),
            ("sort", "distance_asc"),
            ("page", "2"),
            ("page_size", "1"),
        ],
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert [item["id"] for item in body["items"]] == [5]

    cycling = client.get(
        "/api/v1/activities",
        params={"from": "2026-01-01", "to": "2026-01-31", "sports": "cycling"},
    ).json()
    assert cycling["total"] == 1
    assert cycling["items"][0]["id"] == 2


def test_search_covers_annotations_tags_and_equipment(
    api_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = api_client
    common = {"from": "2026-01-01", "to": "2026-02-28"}

    assert (
        client.get("/api/v1/activities", params={**common, "search": "interval"}).json()["total"]
        == 1
    )
    assert client.get("/api/v1/activities", params={**common, "search": "key"}).json()["total"] == 1
    assert (
        client.get("/api/v1/activities", params={**common, "search": "Racer"}).json()["total"] == 2
    )


def test_excluded_and_injection_values_are_safe(
    api_client: tuple[TestClient, Config],
) -> None:
    client, cfg = api_client
    common = {"from": "2026-01-01", "to": "2026-02-28"}

    visible = client.get("/api/v1/activities", params=common).json()
    assert 3 not in {item["id"] for item in visible["items"]}
    all_items = client.get(
        "/api/v1/activities", params={**common, "include_excluded": "true"}
    ).json()
    assert 3 in {item["id"] for item in all_items["items"]}

    bad_sort = client.get(
        "/api/v1/activities", params={**common, "sort": "date_desc;DROP TABLE activities"}
    )
    assert bad_sort.status_code == 400
    assert bad_sort.json()["error"]["code"] == "invalid_sort"

    malicious_sport = "running' OR 1=1 --"
    safe = client.get("/api/v1/activities", params={**common, "sports": malicious_sport})
    assert safe.status_code == 200
    assert safe.json()["total"] == 0
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0] == 5


def test_invalid_date_range_uses_structured_error(
    api_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = api_client
    response = client.get(
        "/api/v1/activities",
        params={"from": "2026-02-01", "to": "2026-01-01"},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_date_range"


def test_calendar_returns_daily_activity_groups_and_plans(
    api_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = api_client
    response = client.get(
        "/api/v1/activities/calendar",
        params={"from": "2026-01-09", "to": "2026-01-12"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["from"] == "2026-01-09"
    assert body["to"] == "2026-01-12"
    days = {day["date"]: day for day in body["days"]}
    assert set(days) == {"2026-01-09", "2026-01-10", "2026-01-11", "2026-01-12"}
    assert days["2026-01-10"]["summary"]["activity_count"] == 1
    assert days["2026-01-10"]["planned_workouts"][0]["workout_type"] == "tempo"
    assert days["2026-01-12"]["planned_workouts"][0]["sport"] == "cycling"


def test_repository_query_plans_use_date_sport_and_tag_indexes(cfg: Config) -> None:
    _seed_activity_data(cfg)

    date_plan = explain_activity_query(
        cfg, ActivityFilters(from_date=date(2026, 1, 1), to_date=date(2026, 2, 1))
    )
    sport_plan = explain_activity_query(cfg, ActivityFilters(sports=("running",)))
    tag_plan = explain_activity_query(cfg, ActivityFilters(tag="key"))

    assert any("idx_activities_start_time" in detail for detail in date_plan)
    assert any("idx_activities_sport" in detail for detail in sport_plan)
    assert any("idx_activity_tags_tag" in detail for detail in tag_plan)


def test_repository_direct_result_is_json_serializable(cfg: Config) -> None:
    _seed_activity_data(cfg)
    result = list_activities(
        cfg,
        ActivityFilters(from_date=date(2026, 1, 1), to_date=date(2026, 2, 28), page_size=10),
    )
    json.dumps(result)
    assert result["total"] == 4
