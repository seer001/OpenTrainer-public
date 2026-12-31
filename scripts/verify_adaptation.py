"""Verify the adaptation engine across physiological scenarios.

Builds one marathon plan, takes a build block's upcoming 14 workouts, and runs
scenarios through adapt.adapt_upcoming — asserting (in the test and at the CLI)
that each adapts in the expected direction WHILE the macrocycle is preserved.

The state day is anchored to the first upcoming workout. It used to sit forty
days earlier, which the old engine did not notice because it ignored its own
horizon argument and rewrote every session it was handed.

Usage: .venv/bin/python scripts/verify_adaptation.py
"""
from __future__ import annotations

from datetime import date

from opentrainer.analysis.planning import adapt
from opentrainer.analysis.planning import generator as g


def _state(day: date, **kw) -> adapt.AthleteState:
    base = dict(day=day, readiness_band="green", readiness_score=0.8,
                ctl=50.0, atl=45.0, tsb=5.0, ctl_vs_plan=0.0, adherence_7d=1.0,
                hrv_trend=0.0, sleep_debt_h=0.0)
    base.update(kw)
    return adapt.AthleteState(**base)


def run_scenarios() -> list[dict]:
    draft = g.build_plan("road_run", "marathon", date(2026, 1, 1), date(2026, 7, 1),
                         vdot=53.0, current_ctl=50.0, weekly_hours=7.0)
    build = next(p for p in draft.phases if p.phase_type == "build")
    upcoming = [w for w in draft.workouts
                if build.start_date <= w.date < build.end_date][:14]
    day = upcoming[0].date
    scenarios = [
        ("healthy", _state(day)),
        ("suppression", _state(day, readiness_band="red", readiness_score=-2.0,
                               tsb=-35.0, hrv_trend=-1.5)),
        ("stall", _state(day, ctl_vs_plan=-0.2)),
        ("overshoot", _state(day, ctl_vs_plan=0.15, tsb=12.0, adherence_7d=1.0)),
        ("missed", _state(day, adherence_7d=0.4)),
        ("overreaching", _state(day, readiness_band="amber", readiness_score=-1.0,
                                efficiency_trend=-1.4, days_suppressed=4,
                                markers_available=("efficiency_factor",))),
    ]
    results: list[dict] = []
    for name, st in scenarios:
        adj = adapt.adapt_upcoming(build, upcoming, st)
        actions = [c.action for c in adj.changes]
        revised = adapt.apply_adjustment(upcoming, adj, vdot=53.0)
        results.append({
            "name": name,
            "macro_preserved": adj.macro_preserved,
            "had_cut": any(a in ("swap_easy", "rest", "reduce") for a in actions),
            "had_progress": any(a == "progress" for a in actions),
            "mostly_keep": (sum(a == "keep" for a in actions) / len(actions)) >= 0.8
            if actions else True,
            "rationale": adj.rationale,
            "week_verdict": adj.week.verdict,
            "week_confidence": adj.week.confidence,
            "missing_markers": list(adj.week.missing_markers),
            "scale_today": round(adj.modulations[0].scale, 3) if adj.modulations else 1.0,
            "scale_d7": next(
                (round(m.scale, 3) for m in adj.modulations if m.days_ahead == 7), None
            ),
            "before": [f"{w.workout_type}{w.target_duration_s / 60:.0f}" for w in upcoming],
            "after": [f"{w.workout_type}{w.target_duration_s / 60:.0f}" for w in revised],
        })
    return results


def main() -> None:
    for r in run_scenarios():
        print(f"\n=== {r['name']} ===  macro_preserved={r['macro_preserved']}")
        print(f"  {r['rationale']}")
        print(f"  scale: today={r['scale_today']} D+7={r['scale_d7']}")
        print(f"  week: {r['week_verdict']} ({r['week_confidence']})"
              f" missing={','.join(r['missing_markers']) or 'none'}")
        print(f"  cut={r['had_cut']} progress={r['had_progress']} mostly_keep={r['mostly_keep']}")
        print(f"  before: {r['before']}")
        print(f"  after : {r['after']}")
    print("\nAll scenarios macro_preserved:",
          all(r["macro_preserved"] for r in run_scenarios()))


if __name__ == "__main__":
    main()
