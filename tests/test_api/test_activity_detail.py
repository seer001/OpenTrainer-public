"""Contract tests for activity detail, streams, and local metadata writes."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from opentrainer.analysis import db
from opentrainer.analysis.intensity import (
    FullStreamAnalysis,
    RunWalkSummary,
    TimelineSummary,
)
from opentrainer.api.app import create_app
from opentrainer.api.repositories.local_events import record_local_event
from opentrainer.api.services.activity_intensity import (
    ActivityIntensityBundle,
    intensity_resource,
)
from opentrainer.config import Config


def _seed_detail_data(cfg: Config) -> None:
    now = "2026-07-12T12:00:00+00:00"
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            """
            INSERT INTO activities (id, source, source_activity_id, start_time, end_time,
                sport, sub_sport, duration_s, distance_m, calories, elevation_gain_m,
                total_descent_m, avg_hr, max_hr, min_hr, exercise_load, raw_json, fit_file_path,
                excluded)
            VALUES (?, 'garmin', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                1,
                9001,
                "2026-01-10T12:00:00+00:00",
                "2026-01-10T12:50:00+00:00",
                "running",
                "road",
                3000,
                10000,
                600,
                80,
                75,
                150,
                170,
                90,
                80,
                '{"deviceInfo":{"deviceId":"do-not-return"}}',
                "/private/garmin/secret.fit",
                0,
            ),
        )
        conn.execute(
            "INSERT INTO activity_types (id, name, sport, created_at) VALUES (?, ?, ?, ?)",
            (1, "Tempo", "running", now),
        )
        conn.execute(
            """
            INSERT INTO activity_annotations (
                activity_id, title, notes, activity_type_id, route_name,
                include_in_vo2max, version, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (1, "Detail run", "keep form", 1, "River", 1, 1, now, now),
        )
        conn.executemany(
            "INSERT INTO tags (id, name, created_at) VALUES (?, ?, ?)",
            [(1, "quality", now), (2, "outdoor", now), (3, "easy", now)],
        )
        conn.executemany(
            "INSERT INTO activity_tags (activity_id, tag_id) VALUES (?, ?)",
            [(1, 1), (1, 2)],
        )
        conn.execute(
            "INSERT INTO equipment_categories (id, name, created_at) VALUES (?, ?, ?)",
            (1, "Shoes", now),
        )
        conn.executemany(
            """
            INSERT INTO equipment_items (
                id, category_id, name, brand, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            [(1, 1, "Daily Trainer", "Acme", now, now), (2, 1, "Racer", "Acme", now, now)],
        )
        conn.executemany(
            "INSERT INTO activity_equipment (activity_id, equipment_id) VALUES (?, ?)",
            [(1, 1)],
        )
        conn.execute(
            """
            INSERT INTO activity_analysis (
                activity_id, trimp, trimp_method, effective_vo2max,
                vo2max_method, algorithm_version, inputs_hash, computed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (1, 90, "stream", 50, "gap", "daily-bundle:v2", "detail", now),
        )
        records = [
            ("2026-01-10T12:00:00+00:00", 100, 300, 200, 80, 10, 20, 20),
            ("2026-01-10T12:00:01+00:00", 120, 280, 220, 82, 11, 21, 21),
            ("2026-01-10T12:00:02+00:00", 110, 290, 210, 81, 12, 22, 22),
            ("2026-01-10T12:00:03+00:00", 160, 250, 260, 90, 13, 23, 23),
            ("2026-01-10T12:00:04+00:00", 90, 320, 180, 75, 14, 24, 24),
            ("2026-01-10T12:00:05+00:00", 130, 270, 240, 88, 15, 25, 25),
            ("2026-01-10T12:00:06+00:00", 115, 285, 230, 84, 16, 26, 26),
        ]
        conn.executemany(
            """
            INSERT INTO activity_records (
                activity_id, timestamp, hr, pace_s_per_km, power_w,
                cadence_spm, altitude_m, lat, lon
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [(1, *record) for record in records],
        )
        conn.executemany(
            """
            INSERT INTO activity_laps (
                activity_id, lap_index, duration_s, distance_m, avg_hr,
                avg_pace_s_per_km, avg_power_w
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [(1, 1, 1500, 5000, 145, 300, 210), (1, 2, 1500, 5000, 155, 280, 230)],
        )
        conn.executemany(
            """
            INSERT INTO activity_zones (
                activity_id, zone_type, zone_index, time_s, low_bound, high_bound
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (1, "hr", 1, 600, 90, 120),
                (1, "hr", 2, 1200, 121, 145),
                (1, "power", 1, 300, 0, 150),
            ],
        )
        conn.commit()


@pytest.fixture
def detail_client(cfg: Config) -> tuple[TestClient, Config]:
    _seed_detail_data(cfg)
    return TestClient(create_app(cfg), base_url="http://localhost"), cfg


def test_summary_is_explicit_and_detail_contract_is_joined(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = detail_client
    response = client.get("/api/v1/activities/1")

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == 1
    assert body["annotation"]["title"] == "Detail run"
    assert body["analysis"]["algorithm_version"] == "daily-bundle:v2"
    assert "raw_json" not in body
    assert "fit_file_path" not in body


def test_laps_and_zones_have_scoped_contracts(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = detail_client

    laps = client.get("/api/v1/activities/1/laps")
    assert laps.status_code == 200
    assert laps.json()["activity_id"] == 1
    assert [row["lap_index"] for row in laps.json()["items"]] == [1, 2]

    zones = client.get("/api/v1/activities/1/zones", params={"zone_type": "hr"})
    assert zones.status_code == 200
    assert {row["zone_type"] for row in zones.json()["items"]} == {"hr"}

    invalid = client.get("/api/v1/activities/1/zones", params={"zone_type": "hr;DROP"})
    assert invalid.status_code == 400
    assert invalid.json()["error"]["code"] == "invalid_zone_type"


def test_laps_hide_event_rows_by_default_and_preserve_them_in_raw_view(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, cfg = detail_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.executemany(
            """
            INSERT INTO activity_laps (
                activity_id, lap_index, duration_s, distance_m, source,
                source_lap_key, lap_kind, quality_flag, is_canonical
            ) VALUES (1, ?, ?, ?, 'garmin_api', ?, ?, ?, ?)
            """,
            [
                (3, 30, 0, "event:3", "unknown", "legacy_unclassified", 1),
                (4, 1, 5, "event:4", "event", "short_event", 0),
                (5, 60, None, "event:5", "unknown", "legacy_unclassified", 1),
            ],
        )
        conn.execute(
            """
            INSERT INTO activity_data_coverage (
                activity_id, domain, state, source, parser_version, item_count,
                checked_at, error_code, error_message
            ) VALUES (
                1, 'laps', 'failed', 'garmin_api', 'typed-splits:v1', 5,
                '2026-07-12T13:00:00+00:00', 'TimeoutError', 'retry available'
            )
            """
        )
        conn.commit()

    canonical = client.get("/api/v1/activities/1/laps")
    assert canonical.status_code == 200
    assert canonical.json() == {
        "activity_id": 1,
        "raw": False,
        "canonical_count": 2,
        "hidden_count": 3,
        "coverage": {
            "state": "failed",
            "source": "garmin_api",
            "parser_version": "typed-splits:v1",
            "item_count": 5,
            "checked_at": "2026-07-12T13:00:00+00:00",
            "last_success_at": None,
            "error_code": "TimeoutError",
            "error_message": "retry available",
        },
        "items": [
            {
                "lap_index": index,
                "duration_s": 1500.0,
                "distance_m": 5000.0,
                "avg_hr": avg_hr,
                "avg_pace_s_per_km": pace,
                "avg_power_w": power,
                "source": "legacy_db",
                "lap_kind": "lap",
                "quality_flag": "ok",
                "is_canonical": True,
                "provenance": {
                    "source_lap_key": None,
                    "archive_capture_id": None,
                },
            }
            for index, avg_hr, pace, power in [
                (1, 145, 300.0, 210.0),
                (2, 155, 280.0, 230.0),
            ]
        ],
    }

    raw = client.get("/api/v1/activities/1/laps", params={"raw": "true"})
    assert raw.status_code == 200
    body = raw.json()
    assert body["raw"] is True
    assert [item["lap_index"] for item in body["items"]] == [1, 2, 3, 4, 5]
    assert [item["quality_flag"] for item in body["items"][2:]] == [
        "zero_distance",
        "short_event",
        "missing_distance",
    ]
    assert all(item["is_canonical"] is False for item in body["items"][2:])
    assert body["items"][2]["source"] == "garmin_api"
    assert body["items"][2]["provenance"]["source_lap_key"] == "event:3"


def test_laps_report_failed_coverage_when_projection_is_missing(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, cfg = detail_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            "INSERT INTO activities (id, start_time, sport) "
            "VALUES (2, '2026-07-13T00:00:00+00:00', 'running')"
        )
        conn.execute(
            """
            INSERT INTO activity_data_coverage (
                activity_id, domain, state, source, item_count, checked_at,
                error_code, error_message
            ) VALUES (
                2, 'laps', 'failed', 'garmin_api', 0,
                '2026-07-13T01:00:00+00:00', 'UpstreamError', 'typed splits failed'
            )
            """
        )
        conn.commit()

    response = client.get("/api/v1/activities/2/laps")
    assert response.status_code == 200
    body = response.json()
    assert body["items"] == []
    assert body["canonical_count"] == body["hidden_count"] == 0
    assert body["coverage"]["state"] == "failed"
    assert body["coverage"]["error_code"] == "UpstreamError"


def test_stream_allowlist_and_downsample_preserve_extrema(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = detail_client
    response = client.get(
        "/api/v1/activities/1/streams",
        params=[
            ("series", "hr"),
            ("series", "pace_s_per_km"),
            ("max_points", "5"),
        ],
    )

    assert response.status_code == 200
    body = response.json()
    assert body["source_point_count"] == 7
    assert body["downsampled"] is True
    hr_values = [point["value"] for point in body["series"]["hr"]]
    pace_values = [point["value"] for point in body["series"]["pace_s_per_km"]]
    assert len(hr_values) <= 5
    assert {hr_values[0], hr_values[-1], min(hr_values), max(hr_values)} == {90, 100, 115, 160}
    assert {pace_values[0], pace_values[-1], min(pace_values), max(pace_values)} == {
        250,
        285,
        300,
        320,
    }

    invalid = client.get("/api/v1/activities/1/streams", params={"series": "hr;DROP"})
    assert invalid.status_code == 400
    assert invalid.json()["error"]["code"] == "invalid_stream_series"


def test_route_has_only_local_coordinate_points(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = detail_client
    response = client.get("/api/v1/activities/1/route", params={"max_points": 4})

    assert response.status_code == 200
    body = response.json()
    assert body["activity_id"] == 1
    assert len(body["points"]) <= 4
    assert {"lat", "lon", "timestamp", "elapsed_s"}.issubset(body["points"][0])
    assert all(point["pace_s_per_km"] is not None for point in body["points"])
    assert "raw_json" not in body
    assert "device_id" not in body
    assert "garmin_activity_id" not in body


def _seed_intensity_thresholds(cfg: Config) -> None:
    with sqlite3.connect(cfg.db_path) as conn:
        conn.executemany(
            """
            INSERT INTO lt_estimates (
                date, method, sport, lthr_bpm, lt_pace_s_per_km,
                lt_power_w, quality
            ) VALUES (?, 'garmin', 'running', ?, ?, ?, 'ok')
            """,
            [
                ("2026-01-01", 170, 300, 250),
                # Future evidence must never replace the activity-time basis.
                ("2026-01-11", 180, 240, 350),
            ],
        )
        conn.commit()


def test_intensity_contract_is_as_of_and_independent_of_presentation_limit(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, cfg = detail_client
    _seed_intensity_thresholds(cfg)

    compact = client.get("/api/v1/activities/1/intensity", params={"max_points": 2})
    complete = client.get("/api/v1/activities/1/intensity", params={"max_points": 2000})

    assert compact.status_code == complete.status_code == 200
    small = compact.json()
    full = complete.json()
    assert small["algorithm_version"] == "activity-intensity:v2-coverage-gated-ratios"
    assert small["timeline"]["source_point_count"] == 7
    assert small["timeline"]["returned_point_count"] == 2
    assert full["timeline"]["returned_point_count"] == 7
    assert small["timeline"]["eligible_duration_s"] == full["timeline"]["eligible_duration_s"]
    assert small["run_walk"] == full["run_walk"]

    small_metrics = {metric["key"]: metric for metric in small["metrics"]}
    full_metrics = {metric["key"]: metric for metric in full["metrics"]}
    assert small_metrics["pace"]["basis"]["source_date"] == "2026-01-01"
    assert small_metrics["pace"]["basis"]["value"] == 300
    assert small_metrics["running_power"]["basis"]["value"] == 250
    assert small_metrics["cycling_power"]["state"] == "unsupported"
    assert small_metrics["pace"]["time_in_zone"] == full_metrics["pace"]["time_in_zone"]
    assert small["provenance"]["formula_owner"] == "opentrainer.analysis.intensity"


def test_streams_and_route_carry_backend_owned_annotations(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, cfg = detail_client
    _seed_intensity_thresholds(cfg)

    streams = client.get(
        "/api/v1/activities/1/streams",
        params={"series": "pace_s_per_km", "max_points": 7},
    )
    route = client.get("/api/v1/activities/1/route", params={"max_points": 7})

    assert streams.status_code == route.status_code == 200
    stream_points = streams.json()["series"]["pace_s_per_km"]
    assert {point["pace_zone"] for point in stream_points} >= {"z4", "z5"}
    assert all("movement_state" in point for point in stream_points)
    assert all("segment_break_before" in point for point in stream_points)
    assert all("pace_zone" in point for point in route.json()["points"])

    bounded = client.get(
        "/api/v1/activities/1/streams",
        params={"series": "hr,pace_s_per_km", "max_points": 2},
    ).json()
    assert bounded["returned_point_count"] == 2
    assert all(len(points) <= 2 for points in bounded["series"].values())


def test_profile_history_is_resolved_as_of_and_legacy_caps_are_normalized(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, cfg = detail_client
    with sqlite3.connect(cfg.db_path) as conn:
        for occurred_at, zones in (
            ("2026-01-01T00:00:00+00:00", "[110,130,150,170,190]"),
            ("2026-01-11T00:00:00+00:00", "[120,140,160,180]"),
        ):
            record_local_event(
                conn,
                aggregate_type="athlete_profile",
                aggregate_key="athlete_profile:1",
                event_type="athlete_profile.updated",
                projection_table="athlete_profile",
                projection_key={"id": 1},
                projection_values={"hr_zones_json": zones},
                occurred_at=occurred_at,
            )
        conn.commit()

    body = client.get("/api/v1/activities/1/intensity").json()
    hr = next(metric for metric in body["metrics"] if metric["key"] == "hr")

    assert hr["state"] == "available"
    assert hr["basis"]["source_date"] == "2026-01-01"
    assert hr["basis"]["cutpoints"] == [110, 130, 150, 170]
    assert hr["basis"]["normalized_legacy_input"] is True
    assert "legacy_terminal_cap_dropped:hr_zones_json" in body["warnings"]


def test_future_only_and_stale_bases_are_typed_not_guessed(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, cfg = detail_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.executemany(
            """
            INSERT INTO activities (id, start_time, sport, duration_s)
            VALUES (?, ?, 'running', 1)
            """,
            [
                (10, "2025-01-01T00:00:00+00:00"),
                (11, "2027-02-01T00:00:00+00:00"),
            ],
        )
        conn.execute(
            """
            INSERT INTO lt_estimates (
                date, method, sport, lthr_bpm, lt_pace_s_per_km,
                lt_power_w, quality
            ) VALUES ('2026-01-01', 'garmin', 'running', 170, 300, 250, 'ok')
            """
        )
        conn.commit()

    future = client.get("/api/v1/activities/10/intensity").json()
    stale = client.get("/api/v1/activities/11/intensity").json()
    future_pace = next(metric for metric in future["metrics"] if metric["key"] == "pace")
    stale_pace = next(metric for metric in stale["metrics"] if metric["key"] == "pace")

    assert future_pace["state"] == "missing"
    assert future_pace["missing_reason"] == "basis_not_available_as_of_activity"
    assert future_pace["basis"] is None
    assert stale_pace["state"] == "stale_basis"
    assert stale_pace["missing_reason"] == "basis_expired"
    assert stale_pace["basis"]["value"] == 300
    assert stale_pace["zones"] == []


def test_running_power_never_falls_through_to_cycling_ftp(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, cfg = detail_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            """
            INSERT INTO activities (
                id, start_time, sport, duration_s, ftp_at_activity
            ) VALUES (12, '2026-01-10T00:00:00+00:00', 'cycling', 1, NULL)
            """
        )
        conn.execute(
            """
            INSERT INTO lt_estimates (
                date, method, sport, lt_power_w, quality
            ) VALUES ('2026-01-01', 'garmin', 'running', 250, 'ok')
            """
        )
        conn.commit()

    body = client.get("/api/v1/activities/12/intensity").json()
    metrics = {metric["key"]: metric for metric in body["metrics"]}

    assert metrics["running_power"]["state"] == "unsupported"
    assert metrics["cycling_power"]["state"] == "missing"
    assert metrics["cycling_power"]["basis"] is None
    assert body["run_walk"]["state"] == "unsupported"
    assert body["run_walk"]["running_ratio"] is None


def test_cycling_hr_deflection_lthr_is_a_sport_owned_hr_basis(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, cfg = detail_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            """
            INSERT INTO activities (id, start_time, sport, duration_s)
            VALUES (15, '2026-01-31T00:00:00+00:00', 'cycling', 1)
            """
        )
        conn.execute(
            """
            INSERT INTO lt_estimates (
                date, method, sport, lthr_bpm, lt_power_w, quality
            ) VALUES ('2026-01-20', 'hr_deflection', 'cycling', 162, 270, 'ok')
            """
        )
        conn.commit()

    body = client.get("/api/v1/activities/15/intensity").json()
    hr = next(metric for metric in body["metrics"] if metric["key"] == "hr")

    assert hr["state"] == "available"
    assert hr["basis"]["kind"] == "lthr"
    assert hr["basis"]["sport"] == "cycling"
    assert hr["basis"]["method"] == "hr_deflection"
    assert [zone["upper_bound"] for zone in hr["zones"][:4]] == [131, 144, 151, 160]


def test_cycling_ftp_uses_the_as_of_42_day_rolling_model(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, cfg = detail_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            """
            INSERT INTO activities (id, start_time, sport, duration_s)
            VALUES (14, '2026-01-31T00:00:00+00:00', 'cycling', 1)
            """
        )
        conn.executemany(
            """
            INSERT INTO lt_estimates (
                date, activity_id, method, sport, lt_power_w, quality
            ) VALUES (?, ?, 'friel_tt', 'cycling', ?, 'ok')
            """,
            [
                ("2025-11-01", None, 400),
                ("2026-01-01", None, 250),
                ("2026-01-20", None, 270),
            ],
        )
        conn.commit()

    body = client.get("/api/v1/activities/14/intensity").json()
    power = next(metric for metric in body["metrics"] if metric["key"] == "cycling_power")

    assert power["state"] == "available"
    assert power["basis"]["value"] == 270
    assert power["basis"]["source_date"] == "2026-01-20"
    assert power["basis"]["method"] == "friel_tt_rolling_max_42d"


def test_full_stream_run_walk_ratio_is_invariant_across_max_points(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, cfg = detail_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            """
            INSERT INTO activities (id, start_time, sport, duration_s)
            VALUES (13, '2026-01-10T00:00:00+00:00', 'running', 36)
            """
        )
        rows = []
        for second in range(36):
            running = second < 16
            rows.append(
                (
                    13,
                    f"2026-01-10T00:00:{second:02d}+00:00",
                    400 if running else 600,
                    170 if running else 100,
                    second * (3 if running else 1),
                )
            )
        conn.executemany(
            """
            INSERT INTO activity_records (
                activity_id, timestamp, pace_s_per_km, cadence_spm, distance_m
            ) VALUES (?, ?, ?, ?, ?)
            """,
            rows,
        )
        conn.commit()

    compact = client.get("/api/v1/activities/13/intensity", params={"max_points": 2}).json()
    full = client.get("/api/v1/activities/13/intensity", params={"max_points": 2000}).json()

    assert compact["run_walk"] == full["run_walk"]
    assert compact["run_walk"]["denominator_s"] > 0
    assert compact["run_walk"]["running_s"] > 0
    assert compact["run_walk"]["walking_s"] > 0
    assert compact["run_walk"]["running_ratio"] + compact["run_walk"][
        "walking_ratio"
    ] == pytest.approx(1)
    assert compact["timeline"]["source_point_count"] == 36
    assert compact["timeline"]["returned_point_count"] == 2


def test_legacy_garmin_half_cadence_is_unverified_not_walking(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, cfg = detail_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            """
            INSERT INTO activities (
                id, source, source_activity_id, start_time, sport, duration_s
            ) VALUES (
                16, 'garmin', 'legacy-half-cadence',
                '2026-01-10T00:00:00+00:00', 'running', 30
            )
            """
        )
        conn.executemany(
            """
            INSERT INTO activity_records (
                activity_id, timestamp, pace_s_per_km, cadence_spm, distance_m
            ) VALUES (?, ?, ?, ?, ?)
            """,
            [
                (
                    16,
                    f"2026-01-10T00:00:{second:02d}+00:00",
                    360,
                    88,
                    second * 3,
                )
                for second in range(30)
            ],
        )
        conn.execute(
            """
            INSERT INTO activity_data_coverage (
                activity_id, domain, state, source, parser_version, item_count
            ) VALUES (16, 'records', 'present', 'legacy_db_seed', NULL, 30)
            """
        )
        conn.commit()

    body = client.get("/api/v1/activities/16/intensity").json()
    cadence = next(metric for metric in body["metrics"] if metric["key"] == "cadence")

    assert cadence["state"] == "missing"
    assert cadence["missing_reason"] == "cadence_semantics_unverified"
    assert cadence["zones"] == []
    assert body["run_walk"]["quality"] == "partial"
    assert body["run_walk"]["running_s"] > 0
    assert body["run_walk"]["walking_s"] == 0
    assert body["run_walk"]["running_ratio"] is None
    assert body["run_walk"]["walking_ratio"] is None
    assert body["run_walk"]["reason"] == "cadence_semantics_unverified"
    assert "cadence_semantics_unverified" in body["warnings"]

    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            "UPDATE activity_records SET cadence_spm = 176 WHERE activity_id = 16"
        )
        conn.execute(
            """
            UPDATE activity_data_coverage
            SET state = 'complete', source = 'garmin_api', parser_version = '2'
            WHERE activity_id = 16 AND domain = 'records'
            """
        )
        conn.commit()

    repaired = client.get("/api/v1/activities/16/intensity").json()
    repaired_cadence = next(
        metric for metric in repaired["metrics"] if metric["key"] == "cadence"
    )
    assert repaired_cadence["state"] == "available"
    assert repaired["run_walk"]["quality"] == "current"
    assert repaired["run_walk"]["running_ratio"] == 1
    assert repaired["run_walk"]["walking_ratio"] == 0
    assert repaired["run_walk"]["reason"] is None
    assert "cadence_semantics_unverified" not in repaired["warnings"]


@pytest.mark.parametrize(
    (
        "sport",
        "coverage_source",
        "parser_version",
        "cadence",
        "pace",
        "cadence_state",
        "run_walk_quality",
    ),
    [
        ("running", "garmin_api", "1", 88, 360, "missing", "partial"),
        ("running", "fit_usb", "fit_activity:v1", 176, 360, "available", "current"),
        ("running", "manual_fit", "fit_activity:v1", 176, 360, "available", "current"),
        ("walking", "legacy_db_seed", None, 110, 700, "available", "current"),
        ("cycling", "legacy_db_seed", None, 90, 360, "unsupported", "unsupported"),
    ],
)
def test_cadence_provenance_matrix_at_api_boundary(
    detail_client: tuple[TestClient, Config],
    sport: str,
    coverage_source: str,
    parser_version: str | None,
    cadence: float,
    pace: float,
    cadence_state: str,
    run_walk_quality: str,
) -> None:
    client, cfg = detail_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            """
            INSERT INTO activities (
                id, source, source_activity_id, start_time, sport, duration_s
            ) VALUES (
                17, 'garmin', 'cadence-provenance-case',
                '2026-01-10T00:00:00+00:00', ?, 30
            )
            """,
            (sport,),
        )
        conn.executemany(
            """
            INSERT INTO activity_records (
                activity_id, timestamp, pace_s_per_km, cadence_spm, distance_m
            ) VALUES (?, ?, ?, ?, ?)
            """,
            [
                (
                    17,
                    f"2026-01-10T00:00:{second:02d}+00:00",
                    pace,
                    cadence,
                    second * 3,
                )
                for second in range(30)
            ],
        )
        conn.execute(
            """
            INSERT INTO activity_data_coverage (
                activity_id, domain, state, source, parser_version, item_count
            ) VALUES (17, 'records', 'complete', ?, ?, 30)
            """,
            (coverage_source, parser_version),
        )
        conn.commit()

    body = client.get("/api/v1/activities/17/intensity").json()
    cadence_metric = next(
        metric for metric in body["metrics"] if metric["key"] == "cadence"
    )

    assert cadence_metric["state"] == cadence_state
    assert body["run_walk"]["quality"] == run_walk_quality
    if cadence_state == "missing":
        assert cadence_metric["missing_reason"] == "cadence_semantics_unverified"
        assert body["run_walk"]["running_ratio"] is None
    elif sport == "running":
        assert body["run_walk"]["running_ratio"] == 1
    elif sport == "walking":
        assert body["run_walk"]["walking_ratio"] == 1
    else:
        assert body["run_walk"]["state"] == "unsupported"
        assert body["run_walk"]["running_ratio"] is None


@pytest.mark.parametrize(
    ("coverage", "reason", "expected_quality"),
    [
        (0.699, "classified_coverage_below_threshold", "partial"),
        (0.7, None, "current"),
        (0.701, None, "current"),
        (0.9, "cadence_semantics_unverified", "partial"),
    ],
)
def test_run_walk_quality_contract_at_coverage_boundary(
    coverage: float,
    reason: str | None,
    expected_quality: str,
) -> None:
    ratio = None if expected_quality == "partial" else 0.6
    analysis = FullStreamAnalysis(
        points=(),
        timeline=TimelineSummary(0, 100.0, 100.0, 0.0, 0),
        metrics={},
        run_walk=RunWalkSummary(
            state="available",
            running_s=60.0,
            walking_s=40.0,
            stopped_s=0.0,
            unknown_s=0.0,
            gap_s=0.0,
            denominator_s=100.0,
            running_ratio=ratio,
            walking_ratio=None if ratio is None else 0.4,
            transition_count=1,
            classified_coverage=coverage,
            reason=reason,
        ),
    )
    bundle = ActivityIntensityBundle(
        activity_id=18,
        sport="running",
        start_time=datetime(2026, 1, 10, tzinfo=UTC),
        summary_duration_s=100.0,
        records=(),
        analysis=analysis,
        metrics=(),
        warnings=(),
    )

    resource = intensity_resource(bundle)

    assert resource["run_walk"]["quality"] == expected_quality
    assert resource["run_walk"]["running_ratio"] == ratio


def test_annotation_update_requires_current_version(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, cfg = detail_client
    update = client.patch(
        "/api/v1/activities/1/annotation",
        json={"expected_version": 1, "title": "Edited title"},
    )
    assert update.status_code == 200
    assert update.json()["version"] == 2
    assert update.json()["title"] == "Edited title"

    conflict = client.patch(
        "/api/v1/activities/1/annotation",
        json={"expected_version": 1, "notes": "stale write"},
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "annotation_conflict"
    assert conflict.json()["error"]["details"]["current_version"] == 2
    with sqlite3.connect(cfg.db_path) as conn:
        row = conn.execute(
            "SELECT title, notes, version FROM activity_annotations WHERE activity_id = 1"
        ).fetchone()
    assert row == ("Edited title", "keep form", 2)


def test_subjective_fields_are_validated_persisted_and_event_sourced(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, cfg = detail_client

    response = client.patch(
        "/api/v1/activities/1/annotation",
        json={"expected_version": 1, "rpe": 8, "feeling": 2},
    )

    assert response.status_code == 200
    assert response.json()["rpe"] == 8
    assert response.json()["feeling"] == 2
    detail = client.get("/api/v1/activities/1").json()
    assert detail["rpe"] == 8
    assert detail["feeling"] == 2
    assert (
        client.patch(
            "/api/v1/activities/1/annotation",
            json={"expected_version": 2, "rpe": 11},
        ).status_code
        == 422
    )

    with sqlite3.connect(cfg.db_path) as conn:
        row = conn.execute(
            """
            SELECT event_type, json_extract(payload_json, '$.projection.operation')
            FROM local_events
            WHERE aggregate_type = 'activity' AND aggregate_key = '1'
            ORDER BY id
            """
        ).fetchall()
    assert row == [
        ("activity.annotation.updated", "upsert"),
        ("activity.subjective.updated", "update"),
    ]


def test_annotation_only_include_flag_survives_summary_round_trip(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, cfg = detail_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute("DELETE FROM activity_annotations WHERE activity_id = 1")
        conn.commit()

    updated = client.patch(
        "/api/v1/activities/1/annotation",
        json={"expected_version": 0, "include_in_vo2max": False},
    )
    assert updated.status_code == 200
    assert updated.json()["version"] == 1
    assert updated.json()["include_in_vo2max"] is False

    detail = client.get("/api/v1/activities/1").json()
    assert detail["annotation"] is not None
    assert detail["annotation"]["include_in_vo2max"] is False
    assert detail["annotation"]["version"] == 1


def test_annotation_include_toggle_marks_analysis_snapshots_stale(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, cfg = detail_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            "INSERT INTO daily_analysis (date, algorithm_version, computed_at) VALUES (?, ?, ?)",
            ("2026-01-10", "daily-bundle:v2", "2026-01-12T12:00:00+00:00"),
        )
        conn.commit()

    updated = client.patch(
        "/api/v1/activities/1/annotation",
        json={"expected_version": 1, "include_in_vo2max": False},
    )
    assert updated.status_code == 200

    response = client.get("/api/v1/performance/shape")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "analysis_snapshot_stale"
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute(
            "SELECT scope, activity_id, from_date, reason "
            "FROM analysis_invalidations ORDER BY id DESC LIMIT 1"
        ).fetchone() == ("activity", 1, "2026-01-10", "activity_annotation_changed")


def test_annotation_only_route_name_survives_summary_round_trip(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, cfg = detail_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute("DELETE FROM activity_annotations WHERE activity_id = 1")
        conn.commit()

    updated = client.patch(
        "/api/v1/activities/1/annotation",
        json={"expected_version": 0, "route_name": "River loop"},
    )
    assert updated.status_code == 200
    detail = client.get("/api/v1/activities/1").json()
    assert detail["annotation"]["route_name"] == "River loop"
    assert detail["annotation"]["version"] == updated.json()["version"]


def test_annotation_only_activity_type_and_second_server_version_patch_succeed(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, cfg = detail_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute("DELETE FROM activity_annotations WHERE activity_id = 1")
        conn.commit()

    first = client.patch(
        "/api/v1/activities/1/annotation",
        json={"expected_version": 0, "activity_type_id": 1},
    )
    assert first.status_code == 200
    detail = client.get("/api/v1/activities/1").json()
    assert detail["annotation"]["activity_type_id"] == 1
    assert detail["activity_type"]["id"] == 1
    assert detail["annotation"]["version"] == first.json()["version"]

    second = client.patch(
        "/api/v1/activities/1/annotation",
        json={"expected_version": detail["annotation"]["version"], "route_name": "Typed loop"},
    )
    assert second.status_code == 200
    refreshed = client.get("/api/v1/activities/1").json()
    assert refreshed["annotation"]["route_name"] == "Typed loop"
    assert refreshed["annotation"]["version"] == second.json()["version"]


def test_tag_and_equipment_replacements_are_atomic(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, cfg = detail_client

    invalid_tags = client.put("/api/v1/activities/1/tags", json={"tag_ids": [3, 999]})
    assert invalid_tags.status_code == 400
    assert invalid_tags.json()["error"]["code"] == "invalid_tag_ids"
    invalid_equipment = client.put(
        "/api/v1/activities/1/equipment", json={"equipment_ids": [2, 999]}
    )
    assert invalid_equipment.status_code == 400
    assert invalid_equipment.json()["error"]["code"] == "invalid_equipment_ids"
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute(
            "SELECT tag_id FROM activity_tags WHERE activity_id = 1 ORDER BY tag_id"
        ).fetchall() == [(1,), (2,)]
        assert conn.execute(
            "SELECT equipment_id FROM activity_equipment WHERE activity_id = 1"
        ).fetchall() == [(1,)]

    tags = client.put("/api/v1/activities/1/tags", json={"tag_ids": [3]})
    equipment = client.put("/api/v1/activities/1/equipment", json={"equipment_ids": [2]})
    assert tags.status_code == equipment.status_code == 200
    assert [tag["name"] for tag in tags.json()["tags"]] == ["easy"]
    assert [item["name"] for item in equipment.json()["equipment"]] == ["Racer"]
    with sqlite3.connect(cfg.db_path) as conn:
        events = conn.execute(
            """
            SELECT event_type, json_extract(payload_json, '$.projection.operation')
            FROM local_events
            WHERE aggregate_type = 'activity' AND aggregate_key = '1'
            ORDER BY id
            """
        ).fetchall()
    assert events == [
        ("activity.tag.removed", "delete"),
        ("activity.tag.removed", "delete"),
        ("activity.tag.assigned", "upsert"),
        ("activity.equipment.removed", "delete"),
        ("activity.equipment.assigned", "upsert"),
    ]


def test_unknown_activity_uses_api_error_envelope(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = detail_client
    response = client.get("/api/v1/activities/999/laps")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "activity_not_found"


def _seed_records(conn, activity_id: int, rows: list[tuple], with_distance: bool) -> None:
    columns = "activity_id, timestamp, pace_s_per_km, hr, altitude_m"
    if with_distance:
        columns += ", distance_m"
    placeholders = ", ".join("?" * (len(columns.split(", "))))
    conn.executemany(
        f"INSERT INTO activity_records ({columns}) VALUES ({placeholders})",
        [(activity_id, *row) for row in rows],
    )


def test_even_splits_use_the_device_distance_when_it_is_there(
    detail_client: tuple[TestClient, Config],
) -> None:
    """Even splits use cumulative device distance rather than manual lap boundaries."""
    client, cfg = detail_client
    activity_id = client.get("/api/v1/activities").json()["items"][0]["id"]

    # Two clean kilometres: the first in 300s, the second in 360s.
    rows = []
    for second in range(0, 661, 10):
        distance = second * (1000 / 300) if second <= 300 else 1000 + (second - 300) * (1000 / 360)
        stamp = f"2026-08-25T00:{second // 60:02d}:{second % 60:02d}+00:00"
        rows.append((stamp, 300.0, 150, 0.0, distance))
    with db.connect(cfg) as conn:
        conn.execute("DELETE FROM activity_records WHERE activity_id = ?", (activity_id,))
        _seed_records(conn, activity_id, rows, with_distance=True)
        conn.commit()

    body = client.get(f"/api/v1/activities/{activity_id}/splits").json()
    assert body["source"] == "device_distance"
    assert body["split_distance_m"] == 1000.0
    paces = [item["avg_pace_s_per_km"] for item in body["items"]]
    assert round(paces[0]) == 300
    assert round(paces[1]) == 360


def test_splits_fall_back_to_integrating_pace_and_say_so(
    detail_client: tuple[TestClient, Config],
) -> None:
    """Records written before migration 029 carry no cumulative distance.

    They still produce splits, and the response names the method so an
    approximation is never mistaken for a measurement.
    """
    client, cfg = detail_client
    activity_id = client.get("/api/v1/activities").json()["items"][0]["id"]
    rows = [
        (f"2026-08-25T00:{second // 60:02d}:{second % 60:02d}+00:00", 300.0, 150, 0.0)
        for second in range(0, 601, 10)
    ]
    with db.connect(cfg) as conn:
        conn.execute("DELETE FROM activity_records WHERE activity_id = ?", (activity_id,))
        _seed_records(conn, activity_id, rows, with_distance=False)
        conn.commit()

    body = client.get(f"/api/v1/activities/{activity_id}/splits").json()
    assert body["source"] == "integrated_from_pace"
    assert round(body["items"][0]["avg_pace_s_per_km"]) == 300


def test_a_split_distance_outside_the_useful_range_is_refused(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = detail_client
    activity_id = client.get("/api/v1/activities").json()["items"][0]["id"]
    for km in (0, 100):
        response = client.get(f"/api/v1/activities/{activity_id}/splits", params={"km": km})
        assert response.status_code == 422


def test_splits_for_an_activity_that_is_not_there_say_so(
    detail_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = detail_client
    response = client.get("/api/v1/activities/999999/splits")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "activity_not_found"
