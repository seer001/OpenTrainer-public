from __future__ import annotations

from datetime import date

from opentrainer.analysis import db
from opentrainer.analysis.planning import generator as g
from opentrainer.analysis.planning import store


def _save(cfg):
    draft = g.build_plan(
        "road_run",
        "10k",
        date(2026, 1, 1),
        date(2026, 4, 1),
        vdot=53.0,
        current_ctl=45.0,
        weekly_hours=6.0,
    )
    return store.save_plan(cfg, draft)


def test_active_plan_roundtrip(cfg):
    pid = _save(cfg)
    assert store.active_plan(cfg) is None  # a draft is not active until explicitly activated
    store.set_active_plan(cfg, pid)
    assert store.active_plan(cfg) == pid


def test_upsert_adherence_idempotent(cfg):
    pid = _save(cfg)
    w = store.load_plan(cfg, pid)["workouts"][5]
    store.upsert_adherence(
        cfg,
        {
            "plan_workout_id": w["id"],
            "date": w["date"],
            "prescribed_load": 50.0,
            "actual_load": 40.0,
            "match_score": 0.8,
            "readiness_band": "green",
        },
    )
    store.upsert_adherence(
        cfg,
        {
            "plan_workout_id": w["id"],
            "date": w["date"],
            "prescribed_load": 50.0,
            "actual_load": 45.0,
            "match_score": 0.9,
            "readiness_band": "amber",
        },
    )
    df = store.load_adherence(cfg, pid)
    assert len(df) == 1
    assert df.iloc[0]["readiness_band"] == "amber"
    assert df.iloc[0]["actual_load"] == 45.0
    with db.connect(cfg) as conn:
        event_types = [
            row[0]
            for row in conn.execute(
                "SELECT event_type FROM local_events "
                "WHERE aggregate_type = 'training_plan_adherence' ORDER BY id"
            )
        ]
    assert event_types == [
        "planning_adherence_recorded",
        "planning_adherence_replaced",
        "planning_adherence_recorded",
    ]


def test_save_plan_persists_target_value(cfg):
    from datetime import date

    from opentrainer.analysis.planning import generator as g

    draft = g.build_plan(
        "road_run",
        "marathon",
        date(2026, 1, 1),
        date(2026, 7, 1),
        vdot=53.0,
        current_ctl=45.0,
        weekly_hours=6.0,
    )
    pid = store.save_plan(cfg, draft, target_value=10800.0)
    loaded = store.load_plan(cfg, pid)
    assert loaded["plan"]["target_value"] == 10800.0
    assert all(workout["phase_id"] is not None for workout in loaded["workouts"])
    phases = {phase["id"]: phase for phase in loaded["phases"]}
    for workout in loaded["workouts"]:
        phase = phases[workout["phase_id"]]
        assert phase["start_date"] <= workout["date"] <= phase["end_date"]
    for phase in loaded["phases"][1:]:
        # The scheduler emits only scheduled sessions, so a phase boundary can
        # land on a day with no workout. Where one exists it must belong to the
        # phase that starts there.
        boundary_workout = next(
            (
                workout
                for workout in loaded["workouts"]
                if workout["date"] == phase["start_date"]
            ),
            None,
        )
        if boundary_workout is not None:
            assert boundary_workout["phase_id"] == phase["id"]
