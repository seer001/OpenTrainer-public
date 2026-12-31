"""Generate, save, and print a periodized running plan.

Usage: .venv/bin/python scripts/generate_plan.py [discipline] [event] [race_YYYY-MM-DD]
"""
from __future__ import annotations

import sys
from datetime import date, datetime

from opentrainer.analysis import athlete, db, metrics
from opentrainer.analysis.planning import generator as g
from opentrainer.analysis.planning import load as pl
from opentrainer.analysis.planning import store
from opentrainer.config import load_config
from opentrainer.db.migrate import require_current_schema


def main() -> None:
    discipline = sys.argv[1] if len(sys.argv) > 1 else "road_run"
    event = sys.argv[2] if len(sys.argv) > 2 else "marathon"
    race = (datetime.strptime(sys.argv[3], "%Y-%m-%d").date()
            if len(sys.argv) > 3 else date(2026, 10, 1))
    cfg = load_config()
    require_current_schema(cfg.db_path)
    activities = db.load_activities(cfg)
    wellness = db.load_wellness(cfg)
    prof = athlete.resolve_profile(activities, wellness, cfg.athlete)
    rest = athlete.derive_resting_hr_series(wellness)
    trimp_rows = metrics.trimp_per_activity(activities, rest, prof.max_hr, prof.gender)
    blended = pl.blended_load_series(pl.normalized_daily_load(activities, trimp_rows))
    current_ctl = float(blended["ctl"].iloc[-1]) if not blended.empty else 40.0
    # Prefer the computed recent-trend effective VO2max (from pace+HR); Garmin as fallback.
    runs = db.load_runs(cfg)
    vdot = None
    if not runs.empty:
        trend = metrics.vo2max_trend(
            metrics.effective_vo2max(runs, prof.max_hr, rest,
                                     gap_col="grade_adjusted_pace_s_per_km")).dropna()
        if not trend.empty:
            vdot = float(trend.iloc[-1])
    if vdot is None:
        ts = db.load_training_status(cfg)
        gv = ts["vo2max_running"].dropna() if "vo2max_running" in ts else None
        vdot = float(gv.iloc[-1]) if gv is not None and not gv.empty else 50.0
    start = blended.index.max().date() if not blended.empty else date.today()
    ftp = None
    if discipline == "cycling":
        lt = db.load_lt_estimates(cfg)
        if not lt.empty:
            cyc = lt[(lt["sport"] == "cycling") & lt["lt_power_w"].notna()]
            if not cyc.empty:
                hd = cyc[cyc["method"] == "hr_deflection"]
                ftp = float((hd if not hd.empty else cyc)["lt_power_w"].iloc[-1])
    draft = g.build_plan(discipline, event, start, race, vdot, current_ctl,
                         weekly_hours=6.0, ftp=ftp)
    plan_id = store.save_plan(cfg, draft)
    print(
        f"plan {plan_id}: {discipline}/{event} {start}->{race}"
        f"  vdot={vdot:.0f} ctl={current_ctl:.0f}" + (f" ftp={ftp:.0f}" if ftp else "")
    )
    if draft.warnings:
        print("warnings:", draft.warnings)
    print("phases:")
    for ph in draft.phases:
        print(
            f"  {ph.phase_type:6s} {ph.weeks}wk "
            f"{ph.start_date}->{ph.end_date} focus={ph.ability_focus}"
        )
    print("first 2 weeks:")
    for w in draft.workouts[:14]:
        print(f"  {w.date} {w.workout_type:12s} load={w.target_load:5.0f}  "
              f"{w.prescription.get('structure', '')}")


if __name__ == "__main__":
    main()
