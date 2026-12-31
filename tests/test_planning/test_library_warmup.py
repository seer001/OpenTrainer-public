"""WU/CD on quality sessions + per-type minimum-duration floors (humane sessions)."""
from __future__ import annotations

from opentrainer.analysis.planning import library


def test_quality_run_has_warmup_and_cooldown():
    p = library.prescribe("vo2", vdot=53.0, target_duration_s=3000)  # 50 min
    assert p["warmup_min"] > 0
    assert p["cooldown_min"] > 0
    s = p["structure"].lower()
    assert "wu" in s and "cd" in s


def test_vo2_reps_count_from_main_set_not_total():
    # WU+CD must be carved OUT of the total before sizing the interval set.
    p = library.prescribe("vo2", vdot=53.0, target_duration_s=3000)  # 50 min
    main_min = (3000 - p["warmup_min"] * 60 - p["cooldown_min"] * 60) / 60.0
    assert p["reps"] == max(4, int(main_min // 5))


def test_easy_and_long_have_no_warmup_cooldown():
    for wt in ("easy", "long", "recovery"):
        p = library.prescribe(wt, vdot=53.0, target_duration_s=2400)
        assert p.get("warmup_min", 0) == 0
        assert p.get("cooldown_min", 0) == 0


def test_warmup_cooldown_scale_down_for_short_session():
    # 20-min slot can't fit a full 15+10 WU/CD; must shrink, never go negative.
    p = library.prescribe("tempo", vdot=53.0, target_duration_s=1200)  # 20 min
    assert p["warmup_min"] + p["cooldown_min"] < 20
    assert p["warmup_min"] > 0 and p["cooldown_min"] > 0


def test_bike_quality_has_warmup_cooldown():
    p = library.prescribe("threshold", target_duration_s=3600, sport="cycling", ftp=200.0)
    assert p["warmup_min"] > 0 and p["cooldown_min"] > 0
    assert "WU" in p["structure"] and "CD" in p["structure"]


def test_min_duration_floors_exist():
    assert library.min_duration_s("easy") >= 25 * 60
    assert library.min_duration_s("long") >= 45 * 60
    assert library.min_duration_s("vo2") >= 30 * 60
    assert library.min_duration_s("rest") == 0
