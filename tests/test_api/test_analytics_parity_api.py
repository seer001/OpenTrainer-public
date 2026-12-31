"""Fixed-fixture parity contracts for the first React analysis routes."""

from __future__ import annotations

import sqlite3
from datetime import date

import pytest
from fastapi.testclient import TestClient

from opentrainer.analysis import athlete, db, metrics
from opentrainer.api.app import create_app
from opentrainer.config import Config


def _seed_parity_fixture(config: Config) -> None:
    with sqlite3.connect(config.db_path) as conn:
        conn.executemany(
            """
            INSERT INTO activities (
                id, start_time, end_time, sport, sub_sport, duration_s,
                distance_m, calories, avg_hr, max_hr, exercise_load,
                elevation_gain_m, excluded
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
            """,
            [
                (
                    101,
                    "2026-07-01T06:00:00+00:00",
                    "2026-07-01T06:25:00+00:00",
                    "running",
                    "road",
                    1500,
                    5000,
                    250,
                    150,
                    175,
                    55,
                    20,
                ),
                (
                    102,
                    "2026-07-08T06:00:00+00:00",
                    "2026-07-08T06:52:00+00:00",
                    "running",
                    "road",
                    3120,
                    10000,
                    500,
                    152,
                    178,
                    78,
                    35,
                ),
                (
                    103,
                    "2026-07-10T06:00:00+00:00",
                    "2026-07-10T07:00:00+00:00",
                    "cycling",
                    "road",
                    3600,
                    24000,
                    600,
                    138,
                    165,
                    65,
                    100,
                ),
            ],
        )
        conn.executemany(
            """
            UPDATE activities
            SET avg_cadence_spm = ?,
                avg_stride_length_m = ?,
                avg_vertical_oscillation_cm = ?,
                avg_vertical_ratio_pct = ?,
                avg_ground_contact_time_ms = ?,
                avg_gct_balance_pct = ?,
                avg_running_power_w = ?,
                grade_adjusted_pace_s_per_km = ?,
                intensity_factor = ?,
                tss = ?
            WHERE id = ?
            """,
            [
                (176, 1.20, 8.2, 7.0, 245, 50.3, 280, 290, None, None, 101),
                (180, 1.25, 8.0, None, 240, 50.1, 300, 280, None, None, 102),
                (None, None, None, None, None, None, None, None, 0.8, 80, 103),
            ],
        )
        conn.executemany(
            """
            INSERT INTO daily_wellness (date, resting_hr)
            VALUES (?, ?)
            """,
            [
                ("2026-07-01", 50),
                ("2026-07-08", 49),
                ("2026-07-10", 50),
            ],
        )
        conn.executemany(
            """
            INSERT INTO training_status_daily (
                date, training_status, vo2max_running, vo2max_cycling
            ) VALUES (?, ?, ?, ?)
            """,
            [
                ("2026-07-08", "PRODUCTIVE", 51, None),
                ("2026-07-10", "PRODUCTIVE", 52, 48),
            ],
        )
        conn.executemany(
            """
            INSERT INTO activity_zones (
                activity_id, zone_type, zone_index, time_s
            ) VALUES (?, 'hr', ?, ?)
            """,
            [
                (101, 1, 600),
                (101, 2, 700),
                (101, 3, 200),
                (102, 1, 900),
                (102, 2, 1500),
                (102, 3, 720),
                (103, 1, 1200),
                (103, 2, 1800),
                (103, 3, 600),
            ],
        )
        conn.executemany(
            """
            INSERT INTO lt_estimates (
                date, activity_id, method, sport, lthr_bpm,
                lt_pace_s_per_km, lt_power_w, hrvt1_bpm, hrvt2_bpm,
                alpha1_mean, artifact_pct, quality
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    "2026-07-08",
                    None,
                    "garmin",
                    "running",
                    170,
                    260,
                    310,
                    None,
                    None,
                    None,
                    None,
                    "ok",
                ),
                (
                    "2026-07-09",
                    102,
                    "dfa_a1",
                    "running",
                    None,
                    None,
                    None,
                    150,
                    168,
                    0.72,
                    0.01,
                    "ok",
                ),
                (
                    "2026-07-09",
                    103,
                    "friel_tt",
                    "cycling",
                    None,
                    None,
                    240,
                    None,
                    None,
                    None,
                    None,
                    "ok",
                ),
                (
                    "2026-07-10",
                    103,
                    "hr_deflection",
                    "cycling",
                    160,
                    None,
                    250,
                    None,
                    None,
                    None,
                    None,
                    "ok",
                ),
            ],
        )
        conn.execute(
            """
            INSERT INTO personal_records (type, value, unit, achieved_at, activity_id)
            VALUES ('fastest_5k', 1500, 's', '2026-07-01T06:25:00+00:00', 101)
            """
        )
        conn.execute(
            """
            INSERT INTO badges (garmin_badge_id, name, earned_at, category)
            VALUES (7001, 'July 10K', '2026-07-08T06:52:00+00:00', 'running')
            """
        )
        conn.commit()


@pytest.fixture
def parity_client(cfg: Config) -> TestClient:
    _seed_parity_fixture(cfg)
    return TestClient(create_app(cfg), base_url="http://localhost")


def test_performance_load_reuses_core_formulas_and_exposes_coverage(
    parity_client: TestClient,
) -> None:
    response = parity_client.get(
        "/api/v1/performance/load",
        params={"days": 30, "as_of": "2026-07-12"},
    )
    assert response.status_code == 200
    body = response.json()
    config = parity_client.app.state.config
    activities = db.load_activities(config)
    wellness = db.load_wellness(config)
    profile = athlete.resolve_profile(activities, wellness, config.athlete)
    rest_hr = athlete.derive_resting_hr_series(wellness)
    trimp = metrics.trimp_per_activity(activities, rest_hr, profile.max_hr, profile.gender)
    expected = metrics.training_load_series(
        metrics.daily_trimp_series(trimp, end=date.fromisoformat(response.json()["as_of"]))
    ).iloc[-1]
    assert body["algorithm_version"] == "daily-bundle:v2"
    assert body["coverage"]["state"] == "current"
    assert body["latest"]["ctl"] == pytest.approx(expected["ctl"])
    assert body["latest"]["atl"] == pytest.approx(expected["atl"])
    assert body["latest"]["tsb"] == pytest.approx(expected["tsb"])
    assert {point["group"] for point in body["sport_ctl"]} == {"run", "cycle"}
    assert all(point["relative_trimp"] >= 0 for point in body["relative_trimp"])


def test_performance_fitness_returns_core_vo2_shape_paces_and_pb_progression(
    parity_client: TestClient,
) -> None:
    response = parity_client.get(
        "/api/v1/performance/fitness",
        params={"days": 30, "as_of": "2026-07-12"},
    )
    assert response.status_code == 200
    body = response.json()
    config = parity_client.app.state.config
    activities = db.load_activities(config)
    runs = activities[activities["sport"].isin({"running", "trail_running"})]
    wellness = db.load_wellness(config)
    profile = athlete.resolve_profile(activities, wellness, config.athlete)
    expected_shape = metrics.effective_vo2max_shape(
        runs,
        profile.max_hr,
        athlete.derive_resting_hr_series(wellness),
        as_of=date.fromisoformat(response.json()["as_of"]),
        gap_col="grade_adjusted_pace_s_per_km",
    )
    assert body["effective_vo2"]["algorithm_version"] == "vo2shape:v2-mean30"
    assert body["effective_vo2"]["sample_count"] == 2
    assert body["effective_vo2"]["shape"] == pytest.approx(expected_shape.shape)
    assert body["vdot"] > 0
    assert {row["zone"] for row in body["daniels_paces"]} == {"E", "M", "T", "I", "R"}
    assert {row["distance_key"] for row in body["pb_progression"]} >= {"5k", "10k"}
    assert body["native_vo2_points"][-1]["cycling"] == 48


def test_running_form_reuses_core_roll10_and_exposes_per_metric_coverage(
    parity_client: TestClient,
) -> None:
    response = parity_client.get(
        "/api/v1/performance/running-form",
        params={"days": 30, "as_of": "2026-07-12"},
    )
    assert response.status_code == 200
    body = response.json()
    config = parity_client.app.state.config
    runs = db.load_runs(config)
    expected = metrics.running_form_trends(runs, rolling_window=10)

    cadence = [point for point in body["points"] if point["metric"] == "cadence"]
    assert body["algorithm_version"] == "running-form:v1-roll10"
    assert body["coverage"]["state"] == "current"
    assert [point["rolling_10"] for point in cadence] == pytest.approx(
        expected["avg_cadence_spm_rolling"].dropna().tolist()
    )
    vertical_ratio = next(
        row for row in body["metric_coverage"] if row["metric"] == "vertical_ratio"
    )
    assert vertical_ratio["state"] == "partial"
    assert vertical_ratio["ratio"] == pytest.approx(0.5)
    assert body["provenance"]["formula_owner"].endswith("running_form_trends")


def test_thresholds_preserve_sport_ownership_and_dfa_quality(
    parity_client: TestClient,
) -> None:
    response = parity_client.get(
        "/api/v1/performance/thresholds",
        params={"days": 30, "as_of": "2026-07-12"},
    )
    assert response.status_code == 200
    body = response.json()

    assert body["algorithm_version"] == "thresholds:v1-source-precedence"
    assert body["coverage"]["state"] == "current"
    assert body["latest"] == {
        "running_lthr_bpm": 170.0,
        "running_lt_pace_s_per_km": 260.0,
        "running_lt_power_w": 310.0,
        "cycling_lthr_bpm": None,
        "dfa_hrvt1_bpm": 150.0,
        "dfa_hrvt2_bpm": 168.0,
    }
    assert {row["method"] for row in body["points"]} == {"garmin", "dfa_a1"}
    dfa_provenance = next(row for row in body["provenance"] if row["method"] == "dfa_a1")
    assert dfa_provenance["quality"] == "ok"


def test_threshold_api_never_crosses_running_and_cycling_power_ownership(
    parity_client: TestClient,
) -> None:
    config = parity_client.app.state.config
    with sqlite3.connect(config.db_path) as conn:
        conn.execute(
            """
            INSERT INTO lt_estimates (
                date, method, sport, lthr_bpm, lt_power_w, quality
            ) VALUES ('2026-07-11', 'garmin', 'cycling', 160, 999, 'ok')
            """
        )
        conn.commit()

    thresholds = parity_client.get(
        "/api/v1/performance/thresholds",
        params={"days": 30, "as_of": "2026-07-12"},
    )
    cycling = parity_client.get(
        "/api/v1/performance/cycling",
        params={"days": 30, "as_of": "2026-07-12"},
    )

    assert thresholds.status_code == 200
    assert thresholds.json()["latest"]["running_lt_power_w"] == 310.0
    assert thresholds.json()["latest"]["cycling_lthr_bpm"] == 160.0
    # Garmin cycle-owned power is preserved as source evidence, but the
    # existing cycling FTP precedence remains hr_deflection/friel_tt.
    assert cycling.status_code == 200
    assert cycling.json()["latest_ftp_w"] == 250.0
    assert cycling.json()["ftp_provenance"]["method"] == "hr_deflection"


def test_cycling_reuses_ftp_tss_zone_and_volume_core_formulas(
    parity_client: TestClient,
) -> None:
    response = parity_client.get(
        "/api/v1/performance/cycling",
        params={"days": 30, "as_of": "2026-07-12"},
    )
    assert response.status_code == 200
    body = response.json()
    config = parity_client.app.state.config
    activities = db.load_activities(config)
    rides = activities[activities["sport"].isin({"cycling", "road_biking"})]
    expected_tss = metrics.tss_weekly(rides).iloc[-1]
    expected_volume = metrics.aggregate_mileage(rides, freq="W", moving_avg=4).iloc[-1]

    assert body["algorithm_version"] == "cycling:v1-ftp-precedence"
    assert body["coverage"]["state"] == "current"
    assert body["latest_ftp_w"] == 250.0
    assert body["ftp_provenance"]["method"] == "hr_deflection"
    assert body["weekly_load"][-1]["tss"] == pytest.approx(expected_tss["tss"])
    assert body["weekly_load"][-1]["if_mean"] == pytest.approx(expected_tss["if_mean"])
    assert body["volume"][-1]["distance_km"] == pytest.approx(expected_volume["distance_km"])
    assert {row["zone_index"] for row in body["zones"]} == {1, 2, 3}
    assert {row["formula_owner"] for row in body["provenance"]} >= {
        "opentrainer.analysis.metrics.cycling_ftp_trend",
        "opentrainer.analysis.metrics.tss_weekly",
        "opentrainer.analysis.metrics.zone_time_weekly",
        "opentrainer.analysis.metrics.aggregate_mileage",
    }


def test_cycling_ftp_falls_back_to_core_rolling_max_with_provenance(
    parity_client: TestClient,
) -> None:
    config = parity_client.app.state.config
    with sqlite3.connect(config.db_path) as conn:
        conn.execute("DELETE FROM lt_estimates WHERE method = 'hr_deflection'")
        conn.commit()

    response = parity_client.get(
        "/api/v1/performance/cycling",
        params={"days": 30, "as_of": "2026-07-12"},
    )
    assert response.status_code == 200
    body = response.json()
    estimates = db.load_lt_estimates(config)
    friel = estimates[estimates["method"] == "friel_tt"]
    expected = metrics.cycling_ftp_trend(friel, 42).iloc[-1]

    assert body["latest_ftp_w"] == pytest.approx(expected)
    assert body["ftp_provenance"] == {
        "method": "friel_tt_rolling_max",
        "source_date": "2026-07-09",
        "activity_id": 103,
        "quality": "ok",
        "rolling_window_days": 42,
    }


def test_new_performance_domains_report_missing_and_partial_explicitly(
    parity_client: TestClient,
) -> None:
    for path in ("running-form", "thresholds", "cycling"):
        response = parity_client.get(
            f"/api/v1/performance/{path}",
            params={"days": 30, "as_of": "2020-01-31"},
        )
        assert response.status_code == 200
        assert response.json()["coverage"]["state"] == "missing"
        assert response.json()["missing_reason"]

    config = parity_client.app.state.config
    with sqlite3.connect(config.db_path) as conn:
        conn.execute("UPDATE activities SET tss = NULL, intensity_factor = NULL WHERE id = 103")
        conn.commit()
    partial = parity_client.get(
        "/api/v1/performance/cycling",
        params={"days": 30, "as_of": "2026-07-12"},
    ).json()
    assert partial["coverage"]["state"] == "partial"
    assert partial["coverage"]["ratio"] == 0.0
    tss = next(row for row in partial["component_coverage"] if row["metric"] == "tss_if")
    assert tss["state"] == "missing"
    assert tss["reason"] == "cycling_tss_not_provided"


def test_weekly_and_statistics_match_fixed_fixture_without_fabricated_rows(
    parity_client: TestClient,
) -> None:
    weekly = parity_client.get(
        "/api/v1/reports/weekly",
        params={"weeks": 16, "as_of": "2026-07-12"},
    )
    assert weekly.status_code == 200
    weeks = weekly.json()
    config = parity_client.app.state.config
    activities = db.load_activities(config)
    wellness = db.load_wellness(config)
    profile = athlete.resolve_profile(activities, wellness, config.athlete)
    trimp = metrics.trimp_per_activity(
        activities,
        athlete.derive_resting_hr_series(wellness),
        profile.max_hr,
        profile.gender,
    )
    expected_week = metrics.weekly_summary(
        activities, trimp, as_of=date.fromisoformat(weeks["to"])
    ).iloc[-1]
    expected_load = metrics.training_load_series(
        metrics.daily_trimp_series(
            trimp,
            end=date.fromisoformat(weeks["to"]),
        )
    )
    runs = activities[activities["sport"].isin({"running", "trail_running"})]
    preferences = db.load_analysis_preferences(config)
    expected_vo2 = metrics.effective_vo2max(
        runs,
        profile.max_hr,
        athlete.derive_resting_hr_series(wellness),
        correction_factor=preferences.vo2max_correction_factor,
        gap_col="grade_adjusted_pace_s_per_km",
    )
    expected_direction = metrics.vo2max_direction(
        metrics.legacy_vo2max_trend(
            expected_vo2,
            as_of=date.fromisoformat(weeks["to"]),
        )
    )
    assert weeks["coverage"]["state"] == "current"
    assert weeks["items"][-1]["distance_km"] == pytest.approx(expected_week["distance_km"])
    assert weeks["items"][-1]["trimp"] == pytest.approx(expected_week["trimp"])
    assert weeks["items"][-1]["zone_coverage"] is not None
    assert weeks["latest_tsb"] == pytest.approx(expected_load["tsb"].iloc[-1])
    assert weeks["vo2max_direction"] == expected_direction

    statistics = parity_client.get(
        "/api/v1/reports/statistics",
        params={
            "from": "2026-07-01",
            "to": "2026-07-12",
            "frequency": "week",
            "volume_metric": "distance",
        },
    )
    assert statistics.status_code == 200
    body = statistics.json()
    assert body["coverage"]["sample_count"] == 3
    assert {row["distance_key"] for row in body["records"]} >= {"5k", "10k"}
    assert {row["kind"] for row in body["achievements"]} == {
        "personal_record",
        "badge",
    }
    assert all(row["value"] >= 0 for row in body["calendar"])


def test_empty_windows_return_missing_with_reason(parity_client: TestClient) -> None:
    response = parity_client.get(
        "/api/v1/reports/statistics",
        params={"from": "2020-01-01", "to": "2020-01-31"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["coverage"]["state"] == "missing"
    assert body["missing_reason"] == "no_activities_in_window"
    assert body["mileage"] == []
    assert body["records"] == []


def test_group_comparison_is_canonical_and_anova_is_deprecated(
    parity_client: TestClient,
) -> None:
    payload = {
        "metric": "distance",
        "groups": ["run", "cycle"],
        "from": "2026-07-01",
        "to": "2026-07-12",
    }
    canonical = parity_client.post("/api/v1/reports/group-comparison", json=payload)
    legacy = parity_client.post("/api/v1/reports/anova", json=payload)
    assert canonical.status_code == legacy.status_code == 200
    assert canonical.json() == legacy.json()
    assert canonical.json()["note"] == "descriptive_statistics_only"
    operation = parity_client.get("/api/v1/openapi.json").json()["paths"]["/api/v1/reports/anova"][
        "post"
    ]
    assert operation["deprecated"] is True


def test_personal_record_types_are_named_only_where_the_archive_confirms_them() -> None:
    """Garmin sends a bare `typeId` and leaves `prTypeLabelKey` null.

    Known codes keep their documented labels. Other codes must stay unnamed
    rather than acquire a plausible-looking guess, because a
    record shown as "最長跑步 545 km" is worse than one shown as unnamed.
    """
    from opentrainer.api.services.analytics import _personal_record_label

    assert _personal_record_label("3", None) == ("5 公里最快時間", "s")
    assert _personal_record_label("5", None) == ("半程馬拉松最快時間", "s")
    assert _personal_record_label("7", None) == ("最長跑步距離", "m")
    assert _personal_record_label("10", None) == ("20 分鐘最大平均功率", "W")

    # Undecoded codes keep the value but claim no meaning.
    assert _personal_record_label("14", None) == ("Garmin 紀錄 #14", None)
    assert _personal_record_label("16", None) == ("Garmin 紀錄 #16", None)

    # A unit that actually arrived in the capture outranks the table.
    assert _personal_record_label("3", "ms") == ("5 公里最快時間", "ms")
    assert _personal_record_label("99", "kg") == ("Garmin 紀錄 #99", "kg")

    # A non-numeric code must not raise on its way to being unnamed.
    assert _personal_record_label("weird", None) == ("Garmin 紀錄 #weird", None)


def test_the_calendar_reports_the_same_units_as_every_other_volume_series(
    parity_client: TestClient,
) -> None:
    """`mileage` and `seasons` report km and hours; the calendar has to agree.

    It previously returned the raw metric column, so a 10 km day arrived as
    10000.0 under an axis labelled km.
    """
    for metric, ceiling in (("distance", 500.0), ("time", 24.0)):
        response = parity_client.get(
            "/api/v1/reports/statistics",
            params={
                "from": "2026-07-01",
                "to": "2026-07-12",
                "volume_metric": metric,
            },
        )
        assert response.status_code == 200
        calendar = response.json()["calendar"]
        assert calendar, f"{metric}: expected calendar days in this window"
        # A single day cannot exceed these in km or in hours; base units would.
        assert all(0 <= row["value"] <= ceiling for row in calendar), (
            f"{metric}: {[row['value'] for row in calendar]}"
        )


def test_intraday_samples_are_reachable_at_all(parity_client: TestClient) -> None:
    """These tables were populated daily and had no endpoint.

    Heart rate, stress and blood oxygen are recorded all day, every day; the
    daily wellness summary is derived from them, but nothing in the
    application could read the samples themselves.
    """
    response = parity_client.get("/api/v1/wellness/intraday", params={"date": "2026-07-12"})
    assert response.status_code == 200
    body = response.json()
    assert body["date"] == "2026-07-12"
    assert set(body["series"]) == {"hr", "stress", "spo2"}
    for series in body["series"].values():
        assert isinstance(series["points"], list)
        assert all({"timestamp", "value"} <= set(point) for point in series["points"])


def test_an_unknown_series_says_which_ones_exist(parity_client: TestClient) -> None:
    response = parity_client.get(
        "/api/v1/wellness/intraday",
        params={"date": "2026-07-12", "series": "hr,respiration"},
    )
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "unknown_series"
    assert error["details"]["unknown"] == ["respiration"]
    assert error["details"]["allowed"] == ["hr", "spo2", "stress"]


def test_intraday_defaults_to_the_newest_day_rather_than_erroring(
    parity_client: TestClient,
) -> None:
    response = parity_client.get("/api/v1/wellness/intraday")
    assert response.status_code == 200
    assert response.json()["date"]


def test_training_paces_survive_a_window_without_a_race(parity_client: TestClient) -> None:
    """Paces are a prescription, not a statistic of the selected window.

    VDOT was derived only from standard-distance bests inside the window, so an
    athlete who had not raced in 90 days saw "資料不足" where the same response
    carried a perfectly usable effective VO2max. Daniels treats the two as
    equivalent; the response now says which basis was used, because a race is
    the stronger footing.
    """
    response = parity_client.get(
        "/api/v1/performance/fitness",
        params={"days": 30, "as_of": "2026-07-12"},
    )
    assert response.status_code == 200
    body = response.json()
    if body["coverage"]["state"] == "missing":
        return  # nothing to prescribe from, which the endpoint says plainly
    assert body["vdot"] is not None
    assert body["vdot_basis"] in {"race_bests", "effective_vo2max"}
    zones = {pace["zone"] for pace in body["daniels_paces"]}
    assert zones == {"E", "M", "T", "I", "R"}
    # Easy is the slowest and repetition the fastest, whatever the basis.
    by_zone = {pace["zone"]: pace["seconds_per_km"] for pace in body["daniels_paces"]}
    assert by_zone["E"] > by_zone["M"] > by_zone["T"] > by_zone["I"] > by_zone["R"]


def test_a_race_can_be_recorded_and_removed(parity_client: TestClient) -> None:
    """The races table, its insert and its event bookkeeping all predate this.

    Nothing ever reached them — no endpoint, no interface, zero rows — so
    every prognosis reads "估算基礎 · 依據已久" and the VO2max correction
    factor has nothing to be calibrated against.
    """
    assert parity_client.get("/api/v1/races").json()["items"] == []

    created = parity_client.post(
        "/api/v1/races",
        json={
            "date": "2024-03-10",
            "distance_m": 21097.5,
            "duration_s": 6630.4,
            "name": "2024 示範城市馬拉松半程組",
        },
    )
    assert created.status_code == 201
    race = created.json()
    assert race["name"] == "2024 示範城市馬拉松半程組"
    assert race["distance_m"] == 21097.5

    listed = parity_client.get("/api/v1/races").json()["items"]
    assert [item["id"] for item in listed] == [race["id"]]

    removed = parity_client.delete(f"/api/v1/races/{race['id']}")
    assert removed.status_code == 200
    assert removed.json() == {"id": race["id"], "deleted": True}
    assert parity_client.get("/api/v1/races").json()["items"] == []


def test_a_race_without_a_result_is_refused_rather_than_stored(
    parity_client: TestClient,
) -> None:
    # A race with no distance or no time calibrates nothing, which is the only
    # reason to record one.
    for payload in (
        {"date": "2024-03-10", "distance_m": 0, "duration_s": 6630.4},
        {"date": "2024-03-10", "distance_m": 21097.5, "duration_s": 0},
    ):
        response = parity_client.post("/api/v1/races", json=payload)
        assert response.status_code == 422


def test_a_race_cannot_point_at_an_activity_that_is_not_there(
    parity_client: TestClient,
) -> None:
    response = parity_client.post(
        "/api/v1/races",
        json={
            "date": "2024-03-10",
            "distance_m": 21097.5,
            "duration_s": 6630.4,
            "activity_id": 999_999,
        },
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "activity_not_found"


def test_removing_a_race_that_is_not_there_says_so(parity_client: TestClient) -> None:
    response = parity_client.delete("/api/v1/races/999999")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "race_not_found"
