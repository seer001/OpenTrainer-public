"""Contract tests for metric registry and descriptive reports."""

from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from opentrainer.api.app import create_app
from opentrainer.config import Config


def _seed_report_data(cfg: Config) -> None:
    with sqlite3.connect(cfg.db_path) as conn:
        conn.executemany(
            """
            INSERT INTO activities (
                id, start_time, end_time, sport, sub_sport, duration_s,
                distance_m, calories, avg_hr, exercise_load, avg_power_w, excluded
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    1,
                    "2026-07-01T12:00:00+00:00",
                    "2026-07-01T12:25:00+00:00",
                    "running",
                    "road",
                    1500,
                    5000,
                    300,
                    145,
                    60,
                    None,
                    0,
                ),
                (
                    2,
                    "2026-07-08T12:00:00+00:00",
                    "2026-07-08T12:50:00+00:00",
                    "running",
                    "road",
                    3000,
                    10000,
                    500,
                    150,
                    80,
                    None,
                    0,
                ),
                (
                    3,
                    "2026-07-15T12:00:00+00:00",
                    "2026-07-15T13:20:00+00:00",
                    "running",
                    "road",
                    4800,
                    15000,
                    700,
                    155,
                    100,
                    None,
                    0,
                ),
                (
                    4,
                    "2026-07-10T12:00:00+00:00",
                    "2026-07-10T13:00:00+00:00",
                    "cycling",
                    "road",
                    3600,
                    20000,
                    600,
                    140,
                    90,
                    220,
                    0,
                ),
            ],
        )
        conn.executemany(
            """
            INSERT INTO activity_analysis (
                activity_id, trimp, trimp_method, algorithm_version,
                inputs_hash, computed_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (1, 55, "stream", "daily-bundle:v2", "r1", "2026-07-01T13:00:00+00:00"),
                (2, 75, "stream", "daily-bundle:v2", "r2", "2026-07-08T13:00:00+00:00"),
                (3, 95, "stream", "daily-bundle:v2", "r3", "2026-07-15T14:00:00+00:00"),
                (
                    4,
                    90,
                    "average_hr_fallback",
                    "daily-bundle:v2",
                    "r4",
                    "2026-07-10T14:00:00+00:00",
                ),
            ],
        )
        conn.commit()


@pytest.fixture
def report_client(cfg: Config) -> tuple[TestClient, Config]:
    _seed_report_data(cfg)
    return TestClient(create_app(cfg), base_url="http://localhost"), cfg


def test_metric_registry_exposes_contract_fields(
    report_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = report_client
    response = client.get("/api/v1/reports/metrics")

    assert response.status_code == 200
    metrics = {item["name"]: item for item in response.json()["items"]}
    assert metrics["distance"]["unit"] == "km"
    assert metrics["distance"]["aggregation"] == "sum"
    assert "run" in metrics["distance"]["valid_groups"]


def test_trend_returns_points_distribution_and_direction(
    report_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = report_client
    response = client.post(
        "/api/v1/reports/trend",
        json={
            "metric": "distance",
            "group": "run",
            "from": "2026-07-01",
            "to": "2026-07-21",
            "bucket": "week",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["aggregation"] == "sum"
    assert len(body["points"]) == 3
    assert body["median"] == 10.0
    assert body["p10"] <= body["median"] <= body["p90"]
    assert body["trend"]["direction"] == "up"
    assert body["trend"]["slope"] > 0
    assert body["coverage"]["state"] == "current"
    assert body["algorithm_version"] == "daily-bundle:v2"
    assert body["missing_reason"] is None


def test_small_trend_does_not_invent_direction(
    report_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = report_client
    response = client.post(
        "/api/v1/reports/trend",
        json={"metric": "distance", "from": "2026-07-01", "to": "2026-07-08", "bucket": "week"},
    )
    assert response.status_code == 200
    assert response.json()["trend"] == {
        "direction": "unknown",
        "slope": None,
        "slope_unit": "per_bucket",
        "reason": "insufficient_buckets_for_trend",
    }


def test_trend_slope_unit_is_explicit_and_per_day_uses_elapsed_dates(
    report_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = report_client
    per_bucket = client.post(
        "/api/v1/reports/trend",
        json={"metric": "distance", "group": "run", "bucket": "week"},
    ).json()["trend"]
    per_day = client.post(
        "/api/v1/reports/trend",
        json={
            "metric": "distance",
            "group": "run",
            "bucket": "week",
            "slope_unit": "per_day",
        },
    ).json()["trend"]

    assert per_bucket["slope_unit"] == "per_bucket"
    assert per_day["slope_unit"] == "per_day"
    assert per_day["slope"] == pytest.approx(per_bucket["slope"] / 7.0)


def test_histogram_returns_numeric_distribution_bins(
    report_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = report_client
    response = client.post(
        "/api/v1/reports/histogram",
        json={
            "metric": "load",
            "group": "all",
            "from": "2026-07-01",
            "to": "2026-07-31",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["bin_method"] == "freedman_diaconis"
    assert sum(bucket["count"] for bucket in body["buckets"]) == 4
    assert all(bucket["lower"] < bucket["upper"] for bucket in body["buckets"])


def test_histogram_uses_numeric_value_bins_not_time_buckets(
    report_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = report_client
    response = client.post(
        "/api/v1/reports/histogram",
        json={
            "metric": "distance",
            "group": "run",
            "from": "2026-07-01",
            "to": "2026-07-31",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["bin_method"] == "freedman_diaconis"
    assert body["bucket_count"] == len(body["buckets"])
    assert sum(bucket["count"] for bucket in body["buckets"]) == 3
    assert all(bucket["lower"] < bucket["upper"] for bucket in body["buckets"])
    assert all("2026-" not in bucket["bucket"] for bucket in body["buckets"])


def test_histogram_can_hide_empty_bins_and_never_starts_below_zero(
    report_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = report_client
    response = client.post(
        "/api/v1/reports/histogram",
        json={
            "metric": "distance",
            "group": "run",
            "bins": 50,
            "hide_empty": True,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert 1 <= body["bucket_count"] <= 50
    assert all(bucket["count"] > 0 for bucket in body["buckets"])
    assert all(bucket["lower"] >= 0 for bucket in body["buckets"])


def test_anova_returns_descriptive_boxplot_stats_without_significance_claim(
    report_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = report_client
    response = client.post(
        "/api/v1/reports/anova",
        json={
            "metric": "distance",
            "groups": ["run", "cycle"],
            "from": "2026-07-01",
            "to": "2026-07-31",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert {group["group"] for group in body["groups"]} == {"run", "cycle"}
    run = next(group for group in body["groups"] if group["group"] == "run")
    assert run["count"] == 3
    assert run["q1"] <= run["median"] <= run["q3"]
    assert "p_value" not in body
    assert body["note"] == "descriptive_statistics_only"


def test_empty_and_invalid_report_inputs_use_safe_contract(
    report_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = report_client
    empty = client.post(
        "/api/v1/reports/trend",
        json={"metric": "distance", "from": "2020-01-01", "to": "2020-01-31", "bucket": "day"},
    )
    assert empty.status_code == 200
    assert empty.json()["points"] == []
    assert empty.json()["trend"]["direction"] == "unknown"
    assert empty.json()["coverage"]["state"] == "missing"
    assert empty.json()["missing_reason"] == "no_data"

    invalid_metric = client.post(
        "/api/v1/reports/trend",
        json={"metric": "a.distance_m;DROP", "bucket": "day"},
    )
    assert invalid_metric.status_code == 400
    assert invalid_metric.json()["error"]["code"] == "invalid_report_metric"

    invalid_bins = client.post(
        "/api/v1/reports/histogram",
        json={"metric": "distance", "bins": 1},
    )
    assert invalid_bins.status_code == 422
    assert invalid_bins.json()["error"]["code"] == "validation_error"


def test_report_validation_rejects_invalid_groups_ranges_and_comparison_modes(
    report_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = report_client
    invalid_group = client.post(
        "/api/v1/reports/trend",
        json={"metric": "distance", "group": "swim", "bucket": "week"},
    )
    assert invalid_group.status_code == 400
    assert invalid_group.json()["error"]["code"] == "invalid_report_group"

    invalid_metric_group = client.post(
        "/api/v1/reports/trend",
        json={"metric": "pace", "group": "cycle", "bucket": "week"},
    )
    assert invalid_metric_group.status_code == 400
    assert invalid_metric_group.json()["error"]["code"] == "invalid_report_group"

    invalid_range = client.post(
        "/api/v1/reports/trend",
        json={
            "metric": "distance",
            "from": "2026-07-31",
            "to": "2026-07-01",
            "bucket": "week",
        },
    )
    assert invalid_range.status_code == 400
    assert invalid_range.json()["error"]["code"] == "invalid_date_range"

    invalid_comparison = client.post(
        "/api/v1/reports/group-comparison",
        json={"metric": "distance", "group_by": "activity_type"},
    )
    assert invalid_comparison.status_code == 400
    assert invalid_comparison.json()["error"]["code"] == "invalid_report_group_by"


def test_constant_histogram_uses_nonnegative_fallback_range(
    report_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = report_client
    response = client.post(
        "/api/v1/reports/histogram",
        json={
            "metric": "distance",
            "from": "2026-07-01",
            "to": "2026-07-01",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["bin_method"] == "constant_fallback"
    assert body["buckets"][0]["lower"] >= 0
    assert body["buckets"][0]["count"] == 1


def test_report_handles_large_synthetic_input(
    report_client: tuple[TestClient, Config],
) -> None:
    client, cfg = report_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.executemany(
            """
            INSERT INTO activities (
                id, start_time, sport, duration_s, distance_m, exercise_load, excluded
            ) VALUES (?, ?, ?, ?, ?, ?, 0)
            """,
            [
                (
                    1000 + index,
                    f"2026-07-{(index % 28) + 1:02d}T12:00:00+00:00",
                    "running",
                    1800,
                    5000 + index,
                    40,
                )
                for index in range(1200)
            ],
        )
        conn.commit()
    response = client.post(
        "/api/v1/reports/histogram",
        json={"metric": "distance", "from": "2026-07-01", "to": "2026-07-31"},
    )
    assert response.status_code == 200
    assert sum(bucket["count"] for bucket in response.json()["buckets"]) == 1204


def test_pace_can_be_compared_across_temperature_bands(
    report_client: tuple[TestClient, Config],
) -> None:
    """Synthetic activities can be compared without assigning missing temperatures."""
    client, _cfg = report_client
    response = client.post(
        "/api/v1/reports/group-comparison",
        json={"metric": "pace", "group": "run", "group_by": "temperature_band"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["group_by"] == "temperature_band"
    allowed = {"cold", "cool", "mild", "warm", "hot", "very_hot"}
    assert {group["group"] for group in body["groups"]} <= allowed


def test_an_unknown_grouping_names_the_ones_that_exist(
    report_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = report_client
    response = client.post(
        "/api/v1/reports/group-comparison",
        json={"metric": "pace", "group": "run", "group_by": "phase_of_moon"},
    )
    assert response.status_code == 400
    assert response.json()["error"]["details"]["allowed"] == [
        "sport_group",
        "temperature_band",
    ]


def test_an_activity_with_no_distance_cannot_make_a_group_infinite() -> None:
    """Pace is duration / distance, so a strength session yields inf.

    dropna() does not remove it, every quantile becomes infinite, and the
    response then fails JSON encoding rather than reporting the group.
    """
    import pandas as pd

    from opentrainer.api.services.reports import _anova_stats

    stats = _anova_stats("run", pd.Series([300.0, float("inf"), 360.0, float("nan")]))
    assert stats["count"] == 2
    assert stats["median"] == 330.0
    assert stats["maximum"] == 360.0


# --- weekly volume ----------------------------------------------------------------


def _seed_weeks(cfg: Config) -> None:
    """Three weeks apart, in three sports, with a gap week between two of them."""
    rows = [
        # week of 2026-08-03 (Mon) — running only
        (901, "2026-08-04T07:00:00+00:00", "running", 3600, 10_000, 80),
        (902, "2026-08-08T07:00:00+00:00", "running", 1800, 5_000, 40),
        # week of 2026-08-10 — running + cycling
        (903, "2026-08-12T07:00:00+00:00", "running", 3600, 10_000, 70),
        (904, "2026-08-15T07:00:00+00:00", "cycling", 7200, 60_000, 120),
        # week of 2026-08-17 — nothing at all
        # week of 2026-08-24 — a Sunday session, which lands in a different
        # week under each convention
        (905, "2026-08-30T07:00:00+00:00", "running", 2700, 8_000, 55),
    ]
    with sqlite3.connect(cfg.db_path) as conn:
        conn.executemany(
            """
            INSERT INTO activities (
                id, start_time, end_time, sport, duration_s, distance_m,
                exercise_load, avg_hr, excluded
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 140, 0)
            """,
            [
                (row[0], row[1], row[1], row[2], row[3], row[4], row[5])
                for row in rows
            ],
        )


def _volume(client: TestClient, **params) -> dict:
    response = client.get(
        "/api/v1/reports/weekly-volume",
        params={"as_of": "2026-08-30", "weeks": 4, **params},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_every_week_in_the_window_is_returned_including_the_empty_ones(
    cfg: Config,
) -> None:
    # A fortnight off must read as two empty bars, not as a shorter chart.
    _seed_weeks(cfg)
    body = _volume(TestClient(create_app(cfg), base_url="http://localhost"))
    assert body["weeks"] == 4
    assert [point["bucket"] for point in body["points"]] == [
        "2026-08-03",
        "2026-08-10",
        "2026-08-17",
        "2026-08-24",
    ]
    empty = next(point for point in body["points"] if point["bucket"] == "2026-08-17")
    assert empty["count"] == 0
    assert empty["totals"]["load"] == 0
    assert empty["by_group"] == {}


def test_the_parts_add_up_to_the_total(cfg: Config) -> None:
    _seed_weeks(cfg)
    body = _volume(TestClient(create_app(cfg), base_url="http://localhost"))
    for point in body["points"]:
        for metric in ("load", "distance", "duration"):
            parts = sum(values[metric] for values in point["by_group"].values())
            assert parts == pytest.approx(point["totals"][metric])
        assert sum(point["count_by_group"].values()) == point["count"]


def test_only_the_groups_actually_trained_are_listed(cfg: Config) -> None:
    # A legend entry empty in every week is noise on someone who does one sport.
    _seed_weeks(cfg)
    body = _volume(TestClient(create_app(cfg), base_url="http://localhost"))
    assert body["groups"] == ["run", "cycle"]


def test_all_three_metrics_come_back_together(cfg: Config) -> None:
    _seed_weeks(cfg)
    body = _volume(TestClient(create_app(cfg), base_url="http://localhost"))
    assert [metric["name"] for metric in body["metrics"]] == [
        "load",
        "distance",
        "duration",
    ]
    assert set(body["trends"]) == {"load", "distance", "duration"}
    assert set(body["coverage"]) == {"load", "distance", "duration"}


def test_the_week_in_progress_is_marked(cfg: Config) -> None:
    _seed_weeks(cfg)
    body = _volume(TestClient(create_app(cfg), base_url="http://localhost"))
    partial = [point["bucket"] for point in body["points"] if point["partial"]]
    assert partial == [body["points"][-1]["bucket"]]


def test_the_trend_ignores_the_week_in_progress(cfg: Config) -> None:
    # Including a two-day-old week tilted every slope downwards every Monday.
    _seed_weeks(cfg)
    client = TestClient(create_app(cfg), base_url="http://localhost")
    body = _volume(client, weeks=12)
    complete = [
        point["totals"]["load"] for point in body["points"] if not point["partial"]
    ]
    assert len(complete) == 11
    assert body["trends"]["load"]["slope"] is not None


def test_the_week_boundary_follows_the_display_preference(cfg: Config) -> None:
    _seed_weeks(cfg)
    client = TestClient(create_app(cfg), base_url="http://localhost")
    monday = _volume(client)
    assert client.put(
        "/api/v1/preferences/display",
        json={"schema_version": 1, "week_start": "sunday"},
    ).status_code == 200
    sunday = _volume(client)

    assert monday["week_start"] == "monday"
    assert sunday["week_start"] == "sunday"
    # Sunday 30 August closes one convention's week and opens the other's, so
    # the same session lands in a differently-dated week.
    assert monday["points"][-1]["bucket"] == "2026-08-24"
    assert sunday["points"][-1]["bucket"] == "2026-08-30"
    # And the earlier sessions regroup: two runs share a Monday week that the
    # Sunday convention splits away from the window entirely.
    assert monday["points"][0]["count"] == 2
    assert sunday["points"][0]["bucket"] == "2026-08-09"
    assert sum(point["count"] for point in sunday["points"]) == 3


def test_an_empty_database_says_so_rather_than_failing(cfg: Config) -> None:
    body = _volume(TestClient(create_app(cfg), base_url="http://localhost"))
    assert body["missing_reason"] == "no_data"
    assert body["quality"]["level"] == "insufficient"
    assert len(body["points"]) == 4
    assert body["groups"] == []


def test_the_window_is_bounded(cfg: Config) -> None:
    client = TestClient(create_app(cfg), base_url="http://localhost")
    assert client.get("/api/v1/reports/weekly-volume", params={"weeks": 3}).status_code == 422
    assert client.get("/api/v1/reports/weekly-volume", params={"weeks": 53}).status_code == 422
