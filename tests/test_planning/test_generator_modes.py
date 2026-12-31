from __future__ import annotations

from datetime import date

from opentrainer.analysis.planning import generator as g


def _base_weeks(phases):
    return next(p for p in phases if p.phase_type == "base").weeks


def _builds(phases):
    return [p for p in phases if p.phase_type == "build"]


def test_traditional_single_undifferentiated_build():
    phases, _ = g.plan_phases("marathon", date(2026, 1, 1), date(2026, 7, 1), mode="traditional")
    builds = _builds(phases)
    assert len(builds) == 1
    assert builds[0].ability_focus is None


def test_hybrid_two_blocks_regression():
    phases, _ = g.plan_phases("marathon", date(2026, 1, 1), date(2026, 7, 1))
    assert len(_builds(phases)) == 2
    assert all(p.ability_focus for p in _builds(phases))


def test_block_more_blocks_and_shorter_base():
    hyb, _ = g.plan_phases("marathon", date(2026, 1, 1), date(2026, 7, 1), mode="hybrid")
    blk, _ = g.plan_phases("marathon", date(2026, 1, 1), date(2026, 7, 1), mode="block")
    assert len(_builds(blk)) >= 3
    assert _base_weeks(blk) < _base_weeks(hyb)


def test_all_modes_contiguous():
    for mode in ("traditional", "hybrid", "block"):
        phases, _ = g.plan_phases("10k", date(2026, 1, 1), date(2026, 5, 1), mode=mode)
        assert phases[0].start_date == date(2026, 1, 1)
        assert phases[-1].end_date == date(2026, 5, 1)
        for a, b in zip(phases, phases[1:], strict=False):
            assert b.start_date == a.end_date
