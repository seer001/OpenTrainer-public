from __future__ import annotations

from datetime import date

from opentrainer.analysis import constants as C
from opentrainer.analysis.planning import generator as g


def test_phases_cover_span_contiguously():
    phases, warn = g.plan_phases("marathon", date(2026, 1, 1), date(2026, 6, 1))
    assert phases[0].start_date == date(2026, 1, 1)
    assert phases[-1].end_date == date(2026, 6, 1)
    for a, b in zip(phases, phases[1:], strict=False):
        assert b.start_date == a.end_date
    assert phases[-1].phase_type == "taper"
    assert phases[0].phase_type == "base"


def test_base_meets_minimum_when_enough_weeks():
    phases, warn = g.plan_phases("marathon", date(2026, 1, 1), date(2026, 7, 1))
    base = next(p for p in phases if p.phase_type == "base")
    assert base.weeks >= C.PHASE_MIN_WEEKS["marathon"]
    assert warn == []


def test_short_horizon_warns_and_still_valid():
    phases, warn = g.plan_phases("marathon", date(2026, 1, 1), date(2026, 3, 1))
    assert warn
    assert phases[0].start_date == date(2026, 1, 1)
    assert phases[-1].end_date == date(2026, 3, 1)


def test_build_blocks_residual_ordered_shortest_last():
    phases, _ = g.plan_phases("10k", date(2026, 1, 1), date(2026, 5, 1))
    builds = [p for p in phases if p.phase_type == "build"]
    assert len(builds) >= 1
    foci = [p.ability_focus for p in builds]
    res = [C.RESIDUAL_DAYS[a] for a in foci]
    assert res == sorted(res, reverse=True)


def test_intensity_distribution_progresses():
    phases, _ = g.plan_phases("marathon", date(2026, 1, 1), date(2026, 7, 1))
    base = next(p for p in phases if p.phase_type == "base")
    peak = next(p for p in phases if p.phase_type == "peak")
    assert base.intensity_dist["z2"] > peak.intensity_dist["z2"]


def test_weekly_load_targets_respect_ramp_cap():
    phases, _ = g.plan_phases("marathon", date(2026, 1, 1), date(2026, 7, 1))
    targets = g.weekly_load_targets(phases, current_ctl=50.0)
    assert len(targets) == sum(p.weeks for p in phases)
    # Drop deload/taper dips (>=20% reductions); the remaining progressive baseline
    # must ramp no faster than the weekly cap. Post-deload rebounds are expected and
    # are NOT cap violations (a deload is a temporary dip, not a permanent setback).
    baseline = [t for i, t in enumerate(targets) if i == 0 or t >= targets[i - 1] * 0.8]
    ups = [
        (b - a) / a * 100
        for a, b in zip(baseline, baseline[1:], strict=False)
        if b > a and a > 0
    ]
    assert max(ups, default=0) <= C.CTL_RAMP_CAP_PCT * 7 + 1e-6
    assert any(targets[i] < targets[i - 1] * 0.7 for i in range(1, len(targets)))  # deloads dip
