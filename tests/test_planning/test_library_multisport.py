from __future__ import annotations

import pytest

from opentrainer.analysis import metrics
from opentrainer.analysis.planning import library


def test_running_path_unchanged():
    p = library.prescribe("tempo", 53.0, 1200)
    assert p["pace_s_per_km"] == pytest.approx(metrics.daniels_paces(53.0)["T"])
    assert "target_watts" not in p


def test_bike_sweetspot_watts():
    p = library.prescribe("sweetspot", target_duration_s=1200, sport="cycling", ftp=200.0)
    assert p["target_watts"] == 182
    assert p["type"] == "sweetspot"


def test_bike_vo2_and_rest():
    vo2_p = library.prescribe("vo2", target_duration_s=900, sport="cycling", ftp=200.0)
    assert vo2_p["target_watts"] == 230
    rest = library.prescribe("rest", target_duration_s=0, sport="cycling", ftp=200.0)
    assert rest["target_load"] == 0.0
    assert "target_watts" in rest


def test_trail_uses_pace_and_climb():
    t = library.prescribe("tempo", 53.0, 1200, sport="trail_running")
    assert t["pace_s_per_km"] == pytest.approx(metrics.daniels_paces(53.0)["T"])
    c = library.prescribe("climb", 53.0, 1200, sport="trail_running")
    assert c["reps"] >= 4
    assert "target_watts" not in t


def test_bike_load_monotonic():
    a = library.prescribe(
        "sweetspot", target_duration_s=1200, sport="cycling", ftp=200.0
    )["target_load"]
    b = library.prescribe(
        "sweetspot", target_duration_s=2400, sport="cycling", ftp=200.0
    )["target_load"]
    assert b > a > 0
