from __future__ import annotations

from datetime import date

from opentrainer.analysis.planning import generator as g
from opentrainer.analysis.planning import store


def test_save_and_load_roundtrip(cfg):
    draft = g.build_plan("road_run", "10k", date(2026, 1, 1), date(2026, 4, 1),
                         vdot=53.0, current_ctl=45.0, weekly_hours=6.0)
    plan_id = store.save_plan(cfg, draft)
    assert isinstance(plan_id, int) and plan_id > 0
    loaded = store.load_plan(cfg, plan_id)
    assert loaded["plan"]["event_type"] == "10k"
    assert len(loaded["phases"]) == len(draft.phases)
    assert len(loaded["workouts"]) == len(draft.workouts)
    assert loaded["workouts"][0]["prescription"]


def test_list_plans(cfg):
    draft = g.build_plan("road_run", "5k", date(2026, 1, 1), date(2026, 3, 1),
                         vdot=53.0, current_ctl=45.0, weekly_hours=5.0)
    store.save_plan(cfg, draft)
    df = store.list_plans(cfg)
    assert len(df) >= 1
    assert "event_type" in df.columns
