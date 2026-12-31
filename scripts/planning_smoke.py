"""Prove the M1 foundation end-to-end against the real tracker DB. No UI.

Usage: .venv/bin/python scripts/planning_smoke.py [discipline] [event_type]
"""

from __future__ import annotations

import sys
from datetime import date

from opentrainer.analysis import athlete, db, metrics
from opentrainer.analysis.planning import demand, load, readiness
from opentrainer.config import load_config


def main() -> None:
    discipline = sys.argv[1] if len(sys.argv) > 1 else "road_run"
    event = sys.argv[2] if len(sys.argv) > 2 else "10k"
    cfg = load_config()

    activities = db.load_activities(cfg)
    wellness = db.load_wellness(cfg)
    hrv = db.load_hrv(cfg)

    # Build the athlete profile to get max_hr and gender (mirrors _shared.py).
    prof = athlete.resolve_profile(activities, wellness, cfg.athlete)
    rest = athlete.derive_resting_hr_series(wellness)

    # Real signature: trimp_per_activity(activities, rest_hr_by_date, max_hr, gender)
    # Returns DataFrame[local_date, activity_id, trimp]
    trimp_rows = metrics.trimp_per_activity(activities, rest, prof.max_hr, prof.gender)

    nd = load.normalized_daily_load(activities, trimp_rows)
    blended = load.blended_load_series(nd)
    ramp = load.ramp_guardrail(blended["ctl"])
    prof_demand = demand.demand_profile(discipline, event)
    today = blended.index.max().date() if not blended.empty else date.today()
    ready = readiness.readiness(wellness, hrv, blended, day=today)

    print("=== demand profile ===", discipline, event)
    for k, v in prof_demand.items():
        print(f"  {k:18s} {v:.2f}")
    print("=== blended load (tail) ===")
    print(blended.tail(3).round(1).to_string())
    print(f"  over_ramp today: {bool(ramp['over_ramp'].iloc[-1]) if not ramp.empty else 'n/a'}")
    print("=== readiness ===", ready.band, round(ready.score, 2))
    print("  components:", {k: round(v, 2) for k, v in ready.components.items()})
    print("  drivers:", ready.drivers)


if __name__ == "__main__":
    main()
