"""Tests for the statistics suite (cluster 2)."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from opentrainer.analysis import metrics


def _r(d, dist_m, dur_s=1500.0, sport="running"):
    return {"local_date": d, "distance_m": dist_m, "duration_s": dur_s, "sport": sport}


def _acts(rows):
    return pd.DataFrame(rows)


def test_aggregate_mileage_weekly_with_ma():
    base = date(2026, 1, 5)  # a Monday
    rows = [
        _r(base, 10000.0, 3000.0),
        _r(base + timedelta(days=1), 5000.0),
        _r(base + timedelta(days=7), 8000.0),
    ]
    out = metrics.aggregate_mileage(_acts(rows), freq="W", moving_avg=2)
    assert out["distance_km"].iloc[0] == pytest.approx(15.0)  # week 1: 10+5
    assert out["distance_km"].iloc[1] == pytest.approx(8.0)   # week 2: 8
    assert "ma_distance_km" in out
    assert "ma_moving_time_h" in out
    # week 1: 3000+1500 s; week 2 MA: mean of 4500 and 1500 → 3000 s
    assert out["ma_moving_time_h"].iloc[1] == pytest.approx(3000.0 / 3600.0)


def test_sport_distribution_shares_sum_100():
    rows = [
        _r(date(2026, 1, 1), 10000.0, 3000.0, "running"),
        _r(date(2026, 1, 2), 30000.0, 3600.0, "road_biking"),
    ]
    out = metrics.sport_distribution(_acts(rows))
    assert out["share_pct"].sum() == pytest.approx(100.0)
    assert set(out["sport"]) == {"running", "road_biking"}


def test_records_table_extended_distances():
    runs = pd.DataFrame(
        {
            "activity_id": [1, 2],
            "local_date": [date(2026, 1, 1), date(2026, 2, 1)],
            "distance_m": [1000.0, 3000.0],
            "duration_s": [240.0, 800.0],
        }
    )
    out = metrics.records_table(runs)
    keys = set(out["distance_key"])
    assert "1k" in keys and "3k" in keys


def test_streaks_current_and_longest():
    today = date(2026, 6, 10)
    dates = [
        today, today - timedelta(days=1), today - timedelta(days=2),
        today - timedelta(days=10), today - timedelta(days=11),
    ]
    s = metrics.streaks(_acts([_r(d, 5000.0) for d in dates]), today)
    assert s.current == 3
    assert s.longest == 3


def test_streaks_current_zero_when_no_activity_today():
    today = date(2026, 6, 10)
    s = metrics.streaks(_acts([_r(today - timedelta(days=5), 5000.0)]), today)
    assert s.current == 0
    assert s.longest == 1


def test_calendar_matrix_sums_per_day():
    rows = [_r(date(2026, 3, 1), 5000.0), _r(date(2026, 3, 1), 3000.0)]
    out = metrics.calendar_matrix(_acts(rows), metric="distance_m", year=2026)
    day = out[out["date"] == date(2026, 3, 1)]
    assert day["value"].iloc[0] == pytest.approx(8000.0)


def test_season_compare_cumulative():
    rows = [
        _r(date(2025, 1, 1), 10000.0),
        _r(date(2025, 1, 2), 10000.0),
        _r(date(2026, 1, 1), 5000.0),
    ]
    out = metrics.season_compare(_acts(rows), metric="distance_m")
    y2025 = out[out["year"] == 2025].sort_values("day_of_year")
    assert y2025["cumulative"].iloc[-1] == pytest.approx(20.0)


def test_season_compare_time_metric_with_scale():
    rows = [
        _r(date(2025, 1, 1), 0.0, 1800.0),
        _r(date(2025, 1, 2), 0.0, 1800.0),
    ]
    out = metrics.season_compare(_acts(rows), metric="duration_s", scale=3600.0)
    y2025 = out[out["year"] == 2025].sort_values("day_of_year")
    assert y2025["cumulative"].iloc[-1] == pytest.approx(1.0)  # 3600 s → 1 h


def test_histogram_bins_weekday_order():
    rows = [_r(date(2026, 1, 5), 10000.0), _r(date(2026, 1, 11), 6000.0)]  # Mon, Sun
    out = metrics.histogram_bins(_acts(rows), value_col="distance_m", group_by="weekday")
    assert list(out["bucket"])[0] == "Mon"
    assert list(out["bucket"])[-1] == "Sun"


# ----------------------------------------------------------- sport-group suite
def test_group_distribution_order_and_share():
    rows = [
        _r(date(2026, 1, 1), 10000.0, 3000.0, "running"),
        _r(date(2026, 1, 2), 30000.0, 3600.0, "road_biking"),
        _r(date(2026, 1, 3), 5000.0, 7200.0, "hiking"),
        _r(date(2026, 1, 4), 0.0, 1800.0, "yoga"),
    ]
    out = metrics.group_distribution(_acts(rows))
    assert out["group"].tolist() == ["run", "cycle", "hike", "other"]
    assert out["share_pct"].sum() == pytest.approx(100.0)
    assert out.set_index("group").loc["cycle", "distance_km"] == pytest.approx(30.0)


def test_climb_metrics_ascent_rate_and_guards():
    from opentrainer.analysis import constants as C

    acts = pd.DataFrame(
        [
            {"activity_id": 1, "local_date": date(2026, 1, 1), "sport": "hiking",
             "distance_m": 8000.0, "duration_s": 7200.0, "elevation_gain_m": 600.0},
            {"activity_id": 2, "local_date": date(2026, 1, 2), "sport": "hiking",
             "distance_m": 5000.0, "duration_s": 0.0, "elevation_gain_m": 100.0},
            {"activity_id": 3, "local_date": date(2026, 1, 3), "sport": "walking",
             "distance_m": 4000.0, "duration_s": 3600.0, "elevation_gain_m": None},
            {"activity_id": 4, "local_date": date(2026, 1, 4), "sport": "running",
             "distance_m": 10000.0, "duration_s": 3600.0, "elevation_gain_m": 100.0},
        ]
    )
    out = metrics.climb_metrics(acts, C.HIKE_SPORTS)
    assert out["activity_id"].tolist() == [1]  # zero-duration, no-elevation, non-hike dropped
    assert out["ascent_rate_m_per_h"].iloc[0] == pytest.approx(300.0)  # 600 m / 2 h


def test_tss_weekly_coverage():
    acts = pd.DataFrame(
        [
            {"local_date": date(2026, 1, 5), "sport": "indoor_cycling",
             "tss": 80.0, "intensity_factor": 0.8, "distance_m": 0.0, "duration_s": 3600.0},
            {"local_date": date(2026, 1, 6), "sport": "road_biking",
             "tss": None, "intensity_factor": None, "distance_m": 40000.0, "duration_s": 5400.0},
            {"local_date": date(2026, 1, 7), "sport": "running",
             "tss": None, "intensity_factor": None, "distance_m": 10000.0, "duration_s": 3600.0},
        ]
    )
    out = metrics.tss_weekly(acts)
    assert len(out) == 1
    assert out["tss"].iloc[0] == pytest.approx(80.0)
    assert out["rides"].iloc[0] == 2  # running excluded
    assert out["tss_coverage"].iloc[0] == pytest.approx(0.5)


def test_tss_weekly_empty_without_cycle_sports():
    acts = _acts([_r(date(2026, 1, 1), 10000.0, 3000.0, "running")])
    assert metrics.tss_weekly(acts).empty
