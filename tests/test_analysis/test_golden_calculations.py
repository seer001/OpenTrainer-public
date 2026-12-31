"""Golden calculations over the deterministic Phase 0 synthetic dataset."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from opentrainer.analysis import metrics

FIXTURE_DIR = Path(__file__).resolve().parents[2] / "tests/fixtures/synthetic/runalyze_core"


def _load(name: str) -> dict:
    return json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))


def _activities() -> tuple[pd.DataFrame, pd.Series, float]:
    fixture = _load("activities.json")
    activities = pd.DataFrame(fixture["activities"])
    activities["local_date"] = pd.to_datetime(activities["local_date"]).dt.date
    rest = pd.Series(
        {date.fromisoformat(day): value for day, value in fixture["rest_hr_by_date"].items()},
        dtype="float64",
    )
    return activities, rest, float(fixture["max_hr"])


def test_legacy_trimp_activity_values_are_golden() -> None:
    activities, rest, max_hr = _activities()
    out = metrics.trimp_per_activity(activities, rest, max_hr)

    assert out["activity_id"].tolist() == [1, 2, 3, 4]
    assert out["trimp"].tolist() == pytest.approx(
        [
            102.287222090,
            170.110466127,
            136.382962786,
            83.303320890,
        ],
        rel=1e-9,
    )


def test_legacy_load_and_monotony_values_are_golden() -> None:
    fixture = _load("daily_load.json")
    daily = pd.Series(
        fixture["trimp"], index=pd.to_datetime(fixture["dates"]), dtype="float64"
    )
    load = metrics.training_load_series(daily)
    monotony = metrics.legacy_monotony_strain(daily)

    assert load.iloc[-1][["trimp", "ctl", "atl", "tsb"]].to_dict() == pytest.approx(
        {"trimp": 100.0, "ctl": 76.464684042, "atl": 65.560268256, "tsb": 10.904415786},
        rel=1e-9,
    )
    assert monotony.iloc[-1].to_dict() == pytest.approx(
        {"monotony": 1.318760916, "weekly_load": 400.0, "strain": 527.504366543},
        rel=1e-9,
    )


def test_legacy_vo2_shape_values_are_golden() -> None:
    activities, rest, max_hr = _activities()
    runs = activities[activities["sport"].isin({"running", "trail_running"})]
    out = metrics.effective_vo2max(
        runs,
        max_hr=max_hr,
        rest_hr_by_date=rest,
        gap_col="grade_adjusted_pace_s_per_km",
    )

    assert out["activity_id"].tolist() == [1, 2, 3]
    assert out["vo2max"].tolist() == pytest.approx(
        [52.229647587, 42.063969748, 52.229647587], rel=1e-9
    )
    trend = metrics.legacy_vo2max_trend(out, window_days=30, as_of=date(2026, 6, 4))
    assert trend.iloc[-1] == pytest.approx(52.229647587, rel=1e-9)


def test_legacy_marathon_shape_proxy_is_golden() -> None:
    fixture = _load("marathon_runs.json")
    runs = pd.DataFrame(fixture["runs"])
    runs["local_date"] = pd.to_datetime(runs["local_date"]).dt.date
    shape = metrics.legacy_marathon_shape(
        runs,
        date.fromisoformat(fixture["today"]),
        weeks=int(fixture["weeks"]),
    )

    assert shape.shape_pct == pytest.approx(28.733645826, rel=1e-9)
    assert shape.mileage_component == pytest.approx(27.963546391, rel=1e-9)
    assert shape.long_run_component == pytest.approx(30.273844695, rel=1e-9)


def test_stale_recovery_fixture_is_unknown_without_fake_neutral_score() -> None:
    fixture = _load("recovery.json")
    wellness = pd.DataFrame(fixture["wellness"])
    hrv = pd.DataFrame(fixture["hrv"])
    load = pd.DataFrame(fixture["load"])
    load.index = pd.to_datetime(load.pop("date"))

    status = metrics.recovery_status(
        wellness,
        hrv,
        load,
        as_of=date.fromisoformat(fixture["as_of"]),
        max_age_days=int(fixture["max_age_days"]),
    )

    assert status.light == "unknown"
    assert status.score is None
    assert status.components == {}
