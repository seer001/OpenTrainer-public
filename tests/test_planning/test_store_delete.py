"""Deleting a goal/plan removes the plan + its phases, workouts, adherence and goal."""
from __future__ import annotations

from datetime import date

import pytest

from opentrainer.analysis import db
from opentrainer.analysis.planning import generator as g
from opentrainer.analysis.planning import store


def _draft(ev="10k"):
    return g.build_plan("road_run", ev, date(2026, 1, 1), date(2026, 4, 1),
                        vdot=53.0, current_ctl=45.0, weekly_hours=6.0)


def _count(cfg, table, plan_id):
    with db.connect(cfg) as conn:
        return conn.execute(
            f"SELECT COUNT(*) FROM {table} WHERE plan_id=?", (plan_id,)).fetchone()[0]


def test_delete_plan_cascades_children(cfg):
    pid = store.save_plan(cfg, _draft())
    store.record_daily(cfg, pid, date(2026, 1, 1))  # writes an adherence row
    assert _count(cfg, "plan_workouts", pid) > 0
    store.delete_plan(cfg, pid)
    assert store.list_plans(cfg).empty
    assert _count(cfg, "plan_workouts", pid) == 0
    assert _count(cfg, "plan_phases", pid) == 0
    assert store.load_adherence(cfg, pid).empty


def test_delete_one_plan_keeps_others(cfg):
    keep = store.save_plan(cfg, _draft("5k"))
    drop = store.save_plan(cfg, _draft("marathon"))
    store.delete_plan(cfg, drop)
    ids = set(store.list_plans(cfg)["id"])
    assert keep in ids and drop not in ids


def test_delete_active_plan_is_rejected(cfg):
    pid = store.save_plan(cfg, _draft())
    store.set_active_plan(cfg, pid)
    assert store.active_plan(cfg) == pid
    with pytest.raises(store.ActivePlanDeletionError, match="cannot be hard-deleted"):
        store.delete_plan(cfg, pid)
    assert store.active_plan(cfg) == pid
    assert pid in set(store.list_plans(cfg)["id"])


def test_activating_new_plan_archives_previous_active(cfg):
    old = store.save_plan(cfg, _draft("5k"))
    new = store.save_plan(cfg, _draft("10k"))
    store.set_active_plan(cfg, old)

    store.set_active_plan(cfg, new)

    plans = store.list_plans(cfg).set_index("id")
    assert plans.loc[old, "status"] == "archived"
    assert plans.loc[new, "status"] == "active"
    assert store.active_plan(cfg) == new


def test_missing_activation_target_does_not_archive_current_plan(cfg):
    current = store.save_plan(cfg, _draft())
    store.set_active_plan(cfg, current)

    with pytest.raises(store.PlanNotFoundError):
        store.set_active_plan(cfg, 999_999)

    assert store.active_plan(cfg) == current


def test_delete_removes_orphan_goal(cfg):
    pid = store.save_plan(cfg, _draft())
    with db.connect(cfg) as conn:
        gid = conn.execute(
            "SELECT goal_id FROM training_plans WHERE id=?", (pid,)).fetchone()[0]
    store.delete_plan(cfg, pid)
    with db.connect(cfg) as conn:
        n = conn.execute(
            "SELECT COUNT(*) FROM training_goals WHERE id=?", (gid,)).fetchone()[0]
    assert n == 0
