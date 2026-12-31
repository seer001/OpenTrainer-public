"""Contract tests for dashboard, performance, and recovery API services."""

from __future__ import annotations

import sqlite3
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from opentrainer.api.app import create_app
from opentrainer.api.errors import ApiError
from opentrainer.api.services.dashboard import build_dashboard
from opentrainer.config import Config
from opentrainer.db.migrate import required_schema_version


def _seed_analysis_data(cfg: Config) -> None:
    now = "2026-07-12T12:00:00+00:00"
    with sqlite3.connect(cfg.db_path) as conn:
        conn.executemany(
            """
            INSERT INTO activities (id, source, source_activity_id, start_time, end_time,
                sport, sub_sport, duration_s, distance_m, calories, avg_hr, max_hr, exercise_load,
                avg_power_w, np_power_w, tss, excluded)
            VALUES (?, 'garmin', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    1,
                    7001,
                    "2026-07-10T12:00:00+00:00",
                    "2026-07-10T12:25:00+00:00",
                    "running",
                    "road",
                    1500,
                    5000,
                    300,
                    150,
                    170,
                    80,
                    None,
                    None,
                    None,
                    0,
                ),
                (
                    2,
                    7002,
                    "2026-07-05T12:00:00+00:00",
                    "2026-07-05T13:00:00+00:00",
                    "running",
                    "road",
                    3300,
                    10000,
                    600,
                    145,
                    165,
                    70,
                    None,
                    None,
                    None,
                    0,
                ),
                (
                    3,
                    7003,
                    "2026-06-20T12:00:00+00:00",
                    "2026-06-20T13:00:00+00:00",
                    "cycling",
                    "road",
                    3600,
                    30000,
                    700,
                    140,
                    160,
                    100,
                    220,
                    230,
                    100,
                    0,
                ),
                (
                    4,
                    7004,
                    "2025-01-01T12:00:00+00:00",
                    "2025-01-01T13:00:00+00:00",
                    "running",
                    "road",
                    3600,
                    10000,
                    500,
                    140,
                    160,
                    60,
                    None,
                    None,
                    None,
                    0,
                ),
            ],
        )
        conn.executemany(
            """
            INSERT INTO daily_analysis (
                date, ctl, atl, tsb, ctl_pct_all_time_max, atl_pct_all_time_max,
                ac_ratio, monotony, training_strain, effective_vo2max_shape,
                marathon_shape, recovery_score, recovery_band,
                algorithm_version, computed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    "2026-07-08",
                    100,
                    110,
                    -10,
                    80,
                    85,
                    1.10,
                    0.40,
                    180,
                    50,
                    60,
                    70,
                    "green",
                    "daily-bundle:v2",
                    now,
                ),
                (
                    "2026-07-09",
                    102,
                    95,
                    7,
                    82,
                    73,
                    0.93,
                    0.42,
                    190,
                    51,
                    62,
                    75,
                    "green",
                    "daily-bundle:v2",
                    now,
                ),
                (
                    "2026-07-10",
                    105,
                    90,
                    15,
                    84,
                    70,
                    0.86,
                    0.45,
                    200,
                    52,
                    65,
                    80,
                    "green",
                    "daily-bundle:v2",
                    now,
                ),
            ],
        )
        conn.execute(
            """
            INSERT INTO daily_wellness (
                date, resting_hr, sleep_score, sleep_duration_s, avg_stress
            ) VALUES (?, ?, ?, ?, ?)
            """,
            ("2026-07-10", 50, 85, 28800, 20),
        )
        conn.execute(
            """
            INSERT INTO hrv_nightly (
                date, status, weekly_avg_ms, last_night_avg_ms, last_night_5min_high_ms
            ) VALUES (?, ?, ?, ?, ?)
            """,
            ("2026-07-10", "balanced", 50, 55, 65),
        )
        conn.execute(
            """
            INSERT INTO weight_log (
                date, weight_kg, body_fat_pct, source
            ) VALUES (?, ?, ?, ?)
            """,
            ("2026-07-10", 70.4, 18.2, "manual"),
        )
        conn.execute(
            """
            INSERT INTO daily_notes (
                date, mental_state, fatigue, stress, soreness, note, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            ("2026-07-10", 4, 2, 2, 1, "Feeling ready", now),
        )
        conn.execute(
            """
            INSERT INTO health_events (
                event_type, start_date, end_date, severity, body_part,
                title, notes, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            ("injury", "2026-07-09", None, 2, "calf", "Monitor calf", "Context only", now, now),
        )
        conn.execute(
            """
            INSERT INTO training_plans (id, created_at, start_date, race_date, status)
            VALUES (?, ?, ?, ?, ?)
            """,
            (1, now, "2026-07-01", "2026-09-01", "active"),
        )
        conn.execute(
            """
            INSERT INTO plan_workouts (
                id, plan_id, date, sport, workout_type, target_load, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (1, 1, "2026-07-10", "running", "easy", 50, "planned"),
        )
        conn.execute(
            """
            INSERT INTO sync_runs (
                started_at, ended_at, mode, status, items_synced, notes
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            ("2026-07-11T12:00:00+00:00", now, "api", "success", 4, "ok"),
        )
        conn.commit()


@pytest.fixture
def analysis_client(cfg: Config) -> tuple[TestClient, Config]:
    _seed_analysis_data(cfg)
    return TestClient(create_app(cfg), base_url="http://localhost"), cfg


def test_dashboard_rejects_old_schema_with_typed_error(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, cfg = analysis_client
    with sqlite3.connect(cfg.db_path) as conn:
        for table in (
            "analysis_state",
            "analysis_invalidations",
            "daily_analysis",
            "activity_analysis",
        ):
            conn.execute(f"DROP TABLE IF EXISTS {table}")
        conn.execute("DELETE FROM schema_version WHERE version >= 15")
        conn.commit()

    response = client.get("/api/v1/dashboard")

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "schema_upgrade_required"
    assert error["details"] == {
        "current_schema_version": 14,
        "required_schema_version": required_schema_version(),
        "maintenance": "schema_upgrade_required",
    }
    assert error["request_id"] == response.headers["X-Request-ID"]


def test_dashboard_returns_at_least_six_configurable_panels(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = analysis_client
    response = client.get(
        "/api/v1/dashboard",
        params={"from": "2026-07-01", "to": "2026-07-10"},
    )

    assert response.status_code == 200
    body = response.json()
    panel_ids = [panel["id"] for panel in body["panels"]]
    assert len(panel_ids) >= 6
    assert len(panel_ids) == len(set(panel_ids))
    assert "activity_browser" in panel_ids
    assert (
        next(panel for panel in body["panels"] if panel["id"] == "activity_browser")["data"][
            "count"
        ]
        == 2
    )


def test_dashboard_rejects_an_inverted_date_range(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = analysis_client

    response = client.get(
        "/api/v1/dashboard",
        params={"from": "2026-07-11", "to": "2026-07-10"},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_date_range"


def test_dashboard_maps_typed_domain_maintenance_errors_independently(
    analysis_client: tuple[TestClient, Config],
) -> None:
    _client, cfg = analysis_client

    def unavailable(*_args, **_kwargs):
        raise ApiError(
            "analysis_unavailable",
            "Synthetic maintenance state.",
            status_code=409,
            details={"maintenance": "analysis_rebuild_required"},
        )

    result = build_dashboard(
        cfg,
        datetime.fromisoformat("2026-07-01").date(),
        datetime.fromisoformat("2026-07-10").date(),
        performance_shape_service=unavailable,
        prognosis_service=unavailable,
        recovery_service=unavailable,
    )
    panels = {panel["id"]: panel for panel in result["panels"]}

    assert panels["performance"]["status"] == "maintenance"
    assert panels["recovery"]["status"] == "maintenance"
    assert panels["prognosis"]["status"] == "maintenance"


@pytest.mark.parametrize(
    "panel_id",
    [
        "activity_browser",
        "load",
        "performance",
        "recovery",
        "prognosis",
        "training_plan",
        "sync",
    ],
)
def test_dashboard_panel_endpoint_returns_one_typed_panel(
    analysis_client: tuple[TestClient, Config],
    panel_id: str,
) -> None:
    client, _cfg = analysis_client

    response = client.get(
        f"/api/v1/dashboard/panels/{panel_id}",
        params={"from": "2026-07-01", "to": "2026-07-10"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["from"] == "2026-07-01"
    assert body["to"] == "2026-07-10"
    assert body["panel"]["id"] == panel_id
    assert body["panel"]["status"] in {"ok", "maintenance"}
    assert body["analysis"]["requested_date"] == "2026-07-10"


def test_dashboard_panels_are_evaluated_independently(
    analysis_client: tuple[TestClient, Config],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _cfg = analysis_client
    monkeypatch.setattr(
        "opentrainer.api.services.analysis.recovery",
        lambda config, as_of: (_ for _ in ()).throw(TypeError("recovery bug")),
    )

    activity = client.get(
        "/api/v1/dashboard/panels/activity_browser",
        params={"from": "2026-07-01", "to": "2026-07-10"},
    )

    assert activity.status_code == 200
    assert activity.json()["panel"]["data"]["count"] == 2
    with pytest.raises(TypeError, match="recovery bug"):
        client.get(
            "/api/v1/dashboard/panels/recovery",
            params={"from": "2026-07-01", "to": "2026-07-10"},
        )


def test_dashboard_recovery_panel_reports_missing_instead_of_zero(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, cfg = analysis_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute("DELETE FROM daily_wellness")
        conn.execute("DELETE FROM hrv_nightly")
        conn.commit()

    response = client.get(
        "/api/v1/dashboard/panels/recovery",
        params={"from": "2026-07-01", "to": "2026-07-10"},
    )

    assert response.status_code == 200
    status = response.json()["panel"]["data"]["status"]
    assert status["score"] is None
    assert status["light"] == "unknown"
    assert status["missing_reasons"]


def test_dashboard_recovery_bug_is_not_masked(
    analysis_client: tuple[TestClient, Config], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _cfg = analysis_client
    monkeypatch.setattr(
        "opentrainer.api.services.analysis.recovery",
        lambda config, as_of: (_ for _ in ()).throw(TypeError("real bug")),
    )

    with pytest.raises(TypeError, match="real bug"):
        client.get(
            "/api/v1/dashboard",
            params={"from": "2026-07-01", "to": "2026-07-10"},
        )


def test_default_analysis_endpoints_are_today_relative_and_expose_maintenance_when_snapshot_lags(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = analysis_client
    today = datetime.now().astimezone().date().isoformat()

    dashboard = client.get("/api/v1/dashboard")
    shape = client.get("/api/v1/performance/shape", params={"days": 30})
    curves = client.get("/api/v1/performance/curves", params={"metric": "pace", "days": 30})
    recovery = client.get("/api/v1/recovery")

    assert dashboard.status_code == 200
    assert shape.status_code == 409
    assert curves.status_code == 409
    assert recovery.status_code == 409
    assert dashboard.json()["to"] == today
    panels = {panel["id"]: panel for panel in dashboard.json()["panels"]}
    assert panels["performance"]["status"] == "maintenance"
    assert panels["recovery"]["status"] == "maintenance"
    assert shape.json()["error"]["details"]["maintenance"] == "analysis_rebuild_required"


def test_explicit_historical_as_of_reads_the_historical_snapshot(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = analysis_client
    response = client.get(
        "/api/v1/performance/shape", params={"days": 30, "as_of": "2026-07-10"}
    )

    assert response.status_code == 200
    assert response.json()["as_of"] == "2026-07-10"
    assert response.json()["latest"]["date"] == "2026-07-10"


def test_shape_uses_daily_snapshot_and_exposes_provenance(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = analysis_client
    response = client.get(
        "/api/v1/performance/shape",
        params={"days": 30, "as_of": "2026-07-10"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "daily_analysis"
    assert body["latest"]["date"] == "2026-07-10"
    assert body["latest"]["effective_vo2max_shape"] == 52.0
    assert len(body["points"]) == 3


def test_shape_rejects_a_snapshot_with_a_stale_algorithm_version(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, cfg = analysis_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            "UPDATE daily_analysis SET algorithm_version = 'legacy:v1' WHERE date = ?",
            ("2026-07-10",),
        )
        conn.commit()

    response = client.get("/api/v1/performance/shape", params={"days": 30})

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "analysis_snapshot_stale"
    assert response.json()["error"]["details"]["maintenance"] == "analysis_rebuild_required"


def test_analysis_preference_write_invalidates_snapshot_reads(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, cfg = analysis_client
    saved = client.put(
        "/api/v1/preferences/analysis",
        json={"vo2max_correction_factor": 1.1},
    )
    assert saved.status_code == 200

    response = client.get("/api/v1/performance/shape", params={"days": 30})

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "analysis_snapshot_stale"
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute(
            "SELECT reason FROM analysis_invalidations ORDER BY id DESC LIMIT 1"
        ).fetchone() == ("analysis_preference_changed",)


def test_unchanged_analysis_preference_does_not_advance_revision(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, cfg = analysis_client
    payload = {"vo2max_correction_factor": 1.1}
    assert client.put("/api/v1/preferences/analysis", json=payload).status_code == 200
    with sqlite3.connect(cfg.db_path) as conn:
        first = conn.execute(
            "SELECT source_revision FROM analysis_state WHERE id = 1"
        ).fetchone()[0]
        marker_count = conn.execute(
            "SELECT COUNT(*) FROM analysis_invalidations"
        ).fetchone()[0]

    assert client.put("/api/v1/preferences/analysis", json=payload).status_code == 200

    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute(
            "SELECT source_revision FROM analysis_state WHERE id = 1"
        ).fetchone()[0] == first
        assert conn.execute(
            "SELECT COUNT(*) FROM analysis_invalidations"
        ).fetchone()[0] == marker_count


def test_dashboard_marks_shape_and_recovery_maintenance_for_the_same_stale_snapshot(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, cfg = analysis_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            "UPDATE daily_analysis SET algorithm_version = 'legacy:v1' WHERE date = ?",
            ("2026-07-10",),
        )
        conn.commit()

    response = client.get(
        "/api/v1/dashboard", params={"from": "2026-07-01", "to": "2026-07-10"}
    )

    assert response.status_code == 200
    panels = {panel["id"]: panel for panel in response.json()["panels"]}
    assert panels["activity_browser"]["status"] == "ok"
    assert panels["training_plan"]["status"] == "ok"
    assert panels["sync"]["status"] == "ok"
    assert panels["performance"]["status"] == "maintenance"
    assert panels["recovery"]["status"] == "maintenance"
    analysis = response.json()["analysis"]
    assert analysis["status"] == "stale"
    assert "daily_algorithm_version_mismatch" in analysis["reasons"]
    assert analysis["latest_snapshot_date"] == "2026-07-10"
    assert analysis["requested_date"] == "2026-07-10"
    assert analysis["schema_version"] == required_schema_version()
    assert analysis["required_schema_version"] == required_schema_version()
    assert analysis["migration_required"] is False


def test_shape_missing_snapshot_is_explicit_maintenance_conflict(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, cfg = analysis_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute("DELETE FROM daily_analysis")
        conn.commit()

    response = client.get("/api/v1/performance/shape", params={"days": 30})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "analysis_snapshot_missing"
    assert response.json()["error"]["details"]["maintenance"] == "analysis_rebuild_required"


def test_analysis_rebuild_api_previews_then_confirms_current_freshness(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, cfg = analysis_client
    from opentrainer.db.analysis_snapshots import mark_source_data_changed

    with sqlite3.connect(cfg.db_path) as conn:
        mark_source_data_changed(conn, reason="api_rebuild_test")

    preview = client.post(
        "/api/v1/analysis/rebuild",
        params={"dry_run": "true", "as_of": "2026-07-10"},
    )
    assert preview.status_code == 200
    assert preview.json()["dry_run"] is True
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM analysis_invalidations").fetchone()[0] > 0

    confirmed = client.post(
        "/api/v1/analysis/rebuild",
        params={"dry_run": "false", "as_of": "2026-07-10"},
    )

    assert confirmed.status_code == 200
    assert confirmed.json()["dry_run"] is False
    assert confirmed.json()["freshness"]["status"] == "current"
    assert confirmed.json()["freshness"]["requested_date"] == "2026-07-10"


def test_prognosis_contains_model_basis_shape_context_and_quality(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = analysis_client
    response = client.get(
        "/api/v1/performance/prognosis", params={"as_of": "2026-07-10"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["shape_adjustment"]["applied"] is False
    assert body["shape_adjustment"]["source"] == "daily_analysis"
    five_k = [item for item in body["items"] if item["target_key"] == "5k"]
    assert five_k
    assert {item["model"] for item in five_k} >= {"riegel", "vdot", "cameron"}
    assert all("basis" in item and "quality" in item for item in five_k)


def test_performance_curves_are_allowlisted_and_limited_to_ninety_days(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = analysis_client
    response = client.get(
        "/api/v1/performance/curves",
        params={"metric": "pace", "days": 90, "as_of": "2026-07-10"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["metric"] == "pace"
    assert body["days"] == 90
    assert body["better_direction"] == "lower"
    assert body["points"] == []
    assert body["quality"]["reason"] == "no_stream_windows"

    invalid = client.get("/api/v1/performance/curves", params={"metric": "sql_column", "days": 90})
    assert invalid.status_code == 400
    assert invalid.json()["error"]["code"] == "invalid_curve_metric"


def test_performance_curves_use_stream_windows_and_report_coverage(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, cfg = analysis_client
    with sqlite3.connect(cfg.db_path) as conn:
        times = ["12:00:00", "12:00:15", "12:00:30", "12:00:45", "12:01:00"]
        conn.executemany(
            "INSERT INTO activity_records "
            "(activity_id, timestamp, pace_s_per_km, power_w, hr) VALUES (?, ?, ?, ?, ?)",
            [
                (1, f"2026-07-10T{timestamp}+00:00", 300 - index, 250 + index, 150)
                for index, timestamp in enumerate(times)
            ],
        )
        conn.commit()

    response = client.get(
        "/api/v1/performance/curves",
        params={"metric": "pace", "days": 90, "as_of": "2026-07-10"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["better_direction"] == "lower"
    assert any(point["duration_s"] == 60 for point in body["points"])
    point = next(point for point in body["points"] if point["duration_s"] == 60)
    assert point["activity_id"] == 1
    assert point["best_value"] == point["value"]
    assert 0 < point["coverage"] <= 1


def test_performance_curves_time_weight_samples_and_reject_sampling_gaps(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, cfg = analysis_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.executemany(
            "INSERT INTO activity_records "
            "(activity_id, timestamp, pace_s_per_km, hr) VALUES (?, ?, ?, ?)",
            [
                (2, "2026-07-05T12:00:00+00:00", 300, 140),
                (2, "2026-07-05T12:00:01+00:00", 300, 140),
                (2, "2026-07-05T12:00:11+00:00", 600, 160),
                (2, "2026-07-05T12:00:12+00:00", 600, 160),
            ],
        )
        conn.commit()

    response = client.get(
        "/api/v1/performance/curves",
        params={"metric": "pace", "days": 90, "as_of": "2026-07-05"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["to"] == "2026-07-05"
    assert body["quality"]["gap_count"] >= 1
    assert not any(point["activity_id"] == 2 for point in body["points"])


def test_performance_curve_rejects_extremely_sparse_two_point_window() -> None:
    from opentrainer.api.services.analysis import _best_stream_window

    assert _best_stream_window([0.0, 300.0], [300.0, 300.0], 300, direction="lower") is None


def test_performance_curve_does_not_count_a_middle_sparse_gap_as_coverage() -> None:
    from opentrainer.api.services.analysis import _best_stream_window

    candidate = _best_stream_window(
        [0.0, 30.0, 300.0], [300.0, 300.0, 300.0], 300, direction="lower"
    )

    assert candidate is None or candidate["coverage"] < 1.0


@pytest.mark.parametrize(
    ("direction", "values", "expected"),
    [
        ("higher", [200.0, 220.0, 240.0, 260.0, 280.0], 239.0),
        ("higher", [140.0, 150.0, 160.0, 170.0, 180.0], 159.5),
    ],
)
def test_power_and_hr_curve_values_are_time_weighted_for_dense_irregular_samples(
    direction: str, values: list[float], expected: float
) -> None:
    from opentrainer.api.services.analysis import _best_stream_window

    candidate = _best_stream_window(
        [0.0, 15.0, 31.0, 47.0, 60.0], values, 60, direction=direction
    )

    assert candidate is not None
    assert candidate["coverage"] == pytest.approx(1.0)
    assert candidate["value"] == pytest.approx(expected)


def test_pace_curve_integrates_speed_for_dense_irregular_samples() -> None:
    from opentrainer.api.services.analysis import _best_stream_window

    elapsed = [0.0, 15.0, 31.0, 47.0, 60.0]
    paces = [300.0, 330.0, 300.0, 330.0, 300.0]
    expected_speed_integral = sum(
        (right - left) * (1 / left_pace + 1 / right_pace) / 2
        for left, right, left_pace, right_pace in zip(
            elapsed, elapsed[1:], paces, paces[1:], strict=False
        )
    )

    candidate = _best_stream_window(elapsed, paces, 60, direction="lower")

    assert candidate is not None
    assert candidate["coverage"] == pytest.approx(1.0)
    assert candidate["value"] == pytest.approx(60 / expected_speed_integral)


def test_hr_curve_is_descriptive_max_sustained_response(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = analysis_client
    response = client.get(
        "/api/v1/performance/curves",
        params={"metric": "hr", "days": 90, "as_of": "2026-07-10"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["better_direction"] == "higher"
    assert "descriptive" in body["semantics"]


def test_recovery_includes_freshness_subjective_and_health_context(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = analysis_client
    response = client.get("/api/v1/recovery", params={"date": "2026-07-10"})

    assert response.status_code == 200
    body = response.json()
    status = body["status"]
    assert status["light"] in {"green", "yellow", "red"}
    assert status["score"] is not None
    assert {"rhr", "hrv", "sleep"}.issubset(status["components"])
    assert status["freshness"]["rhr"] == "current"
    assert status["subjective"]["mental_state"] == 4.0
    assert body["health_events"][0]["event_type"] == "injury"


def test_recovery_history_and_local_note_write(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = analysis_client
    history = client.get(
        "/api/v1/recovery/history",
        params={"from": "2026-07-08", "to": "2026-07-10"},
    )
    assert history.status_code == 200
    points = history.json()["points"]
    assert len(points) == 3
    assert points[0]["resting_hr_bpm"] is None
    assert points[0]["sleep_duration_h"] is None
    assert points[0]["sleep_debt_h"] is None
    assert points[-1]["resting_hr_bpm"] == 50
    assert points[-1]["hrv_last_night_ms"] == 55
    assert points[-1]["sleep_duration_h"] == 8
    assert points[-1]["sleep_debt_h"] == 0
    assert points[-1]["weight_kg"] == 70.4
    assert points[-1]["body_fat_pct"] == 18.2
    assert history.json()["source"] == "daily_analysis+wellness+hrv_nightly+weight_log"

    saved = client.put(
        "/api/v1/recovery/notes/2026-07-10",
        json={"mental_state": 5, "fatigue": 1, "note": "Updated locally"},
    )
    assert saved.status_code == 200
    assert saved.json()["note"] == "Updated locally"
    current = client.get("/api/v1/recovery", params={"date": "2026-07-10"})
    assert current.status_code == 409
    assert current.json()["error"]["code"] == "analysis_snapshot_stale"


def test_recovery_history_skips_legacy_null_dated_rows(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, cfg = analysis_client
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            """
            INSERT INTO hrv_nightly (
                date, status, weekly_avg_ms, last_night_avg_ms
            ) VALUES (NULL, 'LEGACY_INVALID', 999, 999)
            """
        )
        conn.commit()

    response = client.get(
        "/api/v1/recovery/history",
        params={"from": "2026-07-08", "to": "2026-07-10"},
    )

    assert response.status_code == 200
    points = response.json()["points"]
    assert len(points) == 3
    assert points[-1]["hrv_last_night_ms"] == 55
    assert all(point["hrv_last_night_ms"] != 999 for point in points)


def test_daily_note_changed_and_unchanged_writes_have_transactional_revision(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, cfg = analysis_client
    payload = {"mental_state": 5, "fatigue": 1, "note": "Same local note"}

    first_response = client.put("/api/v1/recovery/notes/2026-07-10", json=payload)
    assert first_response.status_code == 200
    with sqlite3.connect(cfg.db_path) as conn:
        first_revision = conn.execute(
            "SELECT source_revision FROM analysis_state WHERE id = 1"
        ).fetchone()[0]
        reasons = conn.execute(
            "SELECT reason FROM analysis_invalidations ORDER BY id"
        ).fetchall()
    assert reasons[-1] == ("daily_note_changed",)

    second_response = client.put("/api/v1/recovery/notes/2026-07-10", json=payload)
    assert second_response.status_code == 200
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute(
            "SELECT source_revision FROM analysis_state WHERE id = 1"
        ).fetchone()[0] == first_revision


def test_health_event_create_and_patch(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = analysis_client
    created = client.post(
        "/api/v1/recovery/events",
        json={
            "event_type": "illness",
            "start_date": "2026-07-10",
            "severity": 3,
            "title": "Cold",
        },
    )
    assert created.status_code == 200
    event_id = created.json()["id"]
    assert created.json()["event_type"] == "illness"

    updated = client.patch(
        f"/api/v1/recovery/events/{event_id}",
        json={"end_date": "2026-07-12", "notes": "Resolved"},
    )
    assert updated.status_code == 200
    assert updated.json()["end_date"] == "2026-07-12"
    assert updated.json()["notes"] == "Resolved"


def test_health_event_changed_and_unchanged_updates_advance_once(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, cfg = analysis_client
    created = client.post(
        "/api/v1/recovery/events",
        json={
            "event_type": "illness",
            "start_date": "2026-07-10",
            "severity": 2,
            "title": "Cold",
        },
    )
    assert created.status_code == 200
    event_id = created.json()["id"]
    with sqlite3.connect(cfg.db_path) as conn:
        created_revision = conn.execute(
            "SELECT source_revision FROM analysis_state WHERE id = 1"
        ).fetchone()[0]

    unchanged = client.patch(
        f"/api/v1/recovery/events/{event_id}", json={"severity": 2, "title": "Cold"}
    )
    assert unchanged.status_code == 200
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute(
            "SELECT source_revision FROM analysis_state WHERE id = 1"
        ).fetchone()[0] == created_revision

    changed = client.patch(
        f"/api/v1/recovery/events/{event_id}", json={"severity": 3}
    )
    assert changed.status_code == 200
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute(
            "SELECT source_revision FROM analysis_state WHERE id = 1"
        ).fetchone()[0] == created_revision + 1
        assert conn.execute(
            "SELECT reason FROM analysis_invalidations ORDER BY id DESC LIMIT 1"
        ).fetchone() == ("health_event_changed",)

    deleted = client.delete(f"/api/v1/recovery/events/{event_id}")
    assert deleted.status_code == 204
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute(
            "SELECT source_revision FROM analysis_state WHERE id = 1"
        ).fetchone()[0] == created_revision + 2
        assert conn.execute(
            "SELECT COUNT(*) FROM health_events WHERE id = ?", (event_id,)
        ).fetchone() == (0,)


def test_analysis_openapi_uses_named_nested_dtos(
    analysis_client: tuple[TestClient, Config],
) -> None:
    client, _cfg = analysis_client
    schemas = client.get("/api/v1/openapi.json").json()["components"]["schemas"]

    # The newest snapshot carries interpretation fields the series does not, so
    # it has its own named DTO. The point of this test is that nested objects
    # are named rather than inlined — not that both share one name.
    assert schemas["PerformanceShapeResponse"]["properties"]["latest"] == {
        "$ref": "#/components/schemas/DailyAnalysisLatest"
    }
    assert set(schemas["DailyAnalysisLatest"]["properties"]) >= {
        "ctl_max",
        "atl_max",
        "tsb_band",
        "ac_ratio_band",
    }
    assert schemas["PerformanceShapeResponse"]["properties"]["points"]["items"] == {
        "$ref": "#/components/schemas/DailyAnalysisPoint"
    }
    assert schemas["PrognosisItem"]["properties"]["basis"] == {
        "$ref": "#/components/schemas/PredictionBasis"
    }
    assert schemas["PrognosisItem"]["properties"]["quality"] == {
        "$ref": "#/components/schemas/PredictionQuality"
    }
    assert schemas["RecoveryResponse"]["properties"]["status"] == {
        "$ref": "#/components/schemas/RecoveryStatusResponse"
    }
    assert schemas["RecoveryResponse"]["properties"]["health_events"]["items"] == {
        "$ref": "#/components/schemas/HealthEventResource"
    }
