"""Persist & load generated training plans (write path into the planning tables)."""

from __future__ import annotations

import json
import math
import sqlite3
from datetime import UTC, date, datetime
from typing import Any

import pandas as pd

from opentrainer.analysis import athlete, db, metrics
from opentrainer.analysis.planning import load as pl
from opentrainer.analysis.planning import readiness, record
from opentrainer.api.repositories.athlete import resolve_athlete_config
from opentrainer.api.repositories.local_events import record_local_event


class PlanNotFoundError(LookupError):
    """Raised when a requested training plan does not exist."""


class ActivePlanDeletionError(ValueError):
    """Raised when a caller attempts to hard-delete the active plan."""


class ArchivedPlanDeletionError(ValueError):
    """Raised when a caller attempts to erase retained plan history."""


def _safe_json(obj: object) -> str:
    """Serialize to JSON, replacing float NaN/Inf with null (valid JSON)."""

    def _default(o: object) -> object:
        raise TypeError(f"Object of type {type(o)} is not JSON serializable")

    def _clean(v: object) -> object:
        if isinstance(v, float) and not math.isfinite(v):
            return None
        if isinstance(v, dict):
            return {k: _clean(val) for k, val in v.items()}
        if isinstance(v, list):
            return [_clean(i) for i in v]
        return v

    return json.dumps(_clean(obj), default=_default)


def save_plan(cfg, draft, target_value=None) -> int:
    """Insert goal → plan → phases → workouts in one transaction; return plan_id."""
    now = datetime.now(UTC).isoformat()
    with db.connect(cfg) as conn:
        goal_id = conn.execute(
            "INSERT INTO training_goals (created_at, discipline, event_type, target_date, "
            "target_value) VALUES (?,?,?,?,?)",
            (now, draft.discipline, draft.event_type, draft.race_date.isoformat(), target_value),
        ).lastrowid
        plan_id = conn.execute(
            "INSERT INTO training_plans (goal_id, created_at, periodization_mode, "
            "start_date, race_date, weekly_hours, status) VALUES (?,?,?,?,?,?, 'draft')",
            (
                goal_id,
                now,
                draft.periodization_mode,
                draft.start_date.isoformat(),
                draft.race_date.isoformat(),
                getattr(draft, "weekly_hours", None),
            ),
        ).lastrowid
        if goal_id is None or plan_id is None:
            raise RuntimeError("planning inserts returned no lastrowid")
        record_local_event(
            conn,
            aggregate_type="training_plan",
            aggregate_key=str(plan_id),
            event_type="planning_goal_created",
            projection_table="training_goals",
            projection_key={"id": int(goal_id)},
            projection_values={
                "created_at": now,
                "discipline": draft.discipline,
                "event_type": draft.event_type,
                "target_date": draft.race_date.isoformat(),
                "priority": "A",
                "target_value": target_value,
                "active": 1,
            },
        )
        record_local_event(
            conn,
            aggregate_type="training_plan",
            aggregate_key=str(plan_id),
            event_type="training_plan_draft_created",
            projection_table="training_plans",
            projection_key={"id": int(plan_id)},
            projection_values={
                "goal_id": int(goal_id),
                "created_at": now,
                "model": "ahp",
                "periodization_mode": draft.periodization_mode,
                "start_date": draft.start_date.isoformat(),
                "race_date": draft.race_date.isoformat(),
                "weekly_hours": getattr(draft, "weekly_hours", None),
                "status": "draft",
            },
        )
        phase_rows: list[tuple[int, Any]] = []
        for i, ph in enumerate(draft.phases):
            phase_id = conn.execute(
                "INSERT INTO plan_phases (plan_id, phase_index, phase_type, ability_focus, "
                "start_date, end_date, target_weekly_load, intensity_dist_json) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (
                    plan_id,
                    i,
                    ph.phase_type,
                    ph.ability_focus,
                    ph.start_date.isoformat(),
                    ph.end_date.isoformat(),
                    ph.target_weekly_load,
                    _safe_json(ph.intensity_dist),
                ),
            ).lastrowid
            if phase_id is None:
                raise RuntimeError("phase insert returned no lastrowid")
            phase_rows.append((int(phase_id), ph))
            record_local_event(
                conn,
                aggregate_type="training_plan",
                aggregate_key=str(plan_id),
                event_type="training_plan_phase_created",
                projection_table="plan_phases",
                projection_key={"id": int(phase_id)},
                projection_values={
                    "plan_id": int(plan_id),
                    "phase_index": i,
                    "phase_type": ph.phase_type,
                    "ability_focus": ph.ability_focus,
                    "start_date": ph.start_date.isoformat(),
                    "end_date": ph.end_date.isoformat(),
                    "target_weekly_load": ph.target_weekly_load,
                    "intensity_dist_json": _safe_json(ph.intensity_dist),
                },
            )
        for w in draft.workouts:
            phase_id = next(
                (
                    candidate_id
                    for index, (candidate_id, phase) in enumerate(phase_rows)
                    if phase.start_date <= w.date
                    and (
                        w.date < phase.end_date
                        or (index == len(phase_rows) - 1 and w.date <= phase.end_date)
                    )
                ),
                None,
            )
            workout_id = conn.execute(
                "INSERT INTO plan_workouts (plan_id, phase_id, date, sport, workout_type, "
                "prescription_json, target_load, target_duration_s) VALUES (?,?,?,?,?,?,?,?)",
                (
                    plan_id,
                    phase_id,
                    w.date.isoformat(),
                    w.sport,
                    w.workout_type,
                    _safe_json(w.prescription),
                    w.target_load,
                    w.target_duration_s,
                ),
            ).lastrowid
            if workout_id is None:
                raise RuntimeError("workout insert returned no lastrowid")
            record_local_event(
                conn,
                aggregate_type="training_plan",
                aggregate_key=str(plan_id),
                event_type="training_plan_workout_created",
                projection_table="plan_workouts",
                projection_key={"id": int(workout_id)},
                projection_values={
                    "plan_id": int(plan_id),
                    "phase_id": phase_id,
                    "date": w.date.isoformat(),
                    "sport": w.sport,
                    "workout_type": w.workout_type,
                    "prescription_json": _safe_json(w.prescription),
                    "target_load": w.target_load,
                    "target_duration_s": w.target_duration_s,
                    "status": "planned",
                },
            )
        conn.commit()
    return int(plan_id)


def load_plan(cfg, plan_id: int) -> dict:
    """Return {plan: {...,event_type}, phases: [...], workouts: [... prescription dict]}."""
    with db.connect(cfg) as conn:
        plan = pd.read_sql(
            "SELECT p.*, g.event_type, g.discipline, g.target_value FROM training_plans p "
            "LEFT JOIN training_goals g ON p.goal_id = g.id WHERE p.id = ?",
            conn,
            params=(plan_id,),
        )
        phases = pd.read_sql(
            "SELECT * FROM plan_phases WHERE plan_id = ? ORDER BY phase_index",
            conn,
            params=(plan_id,),
        )
        workouts = pd.read_sql(
            "SELECT * FROM plan_workouts WHERE plan_id = ? ORDER BY date, id",
            conn,
            params=(plan_id,),
        )
    recs = []
    for w in workouts.to_dict("records"):
        pj = w.get("prescription_json")
        w["prescription"] = json.loads(pj) if pj else {}
        recs.append(w)
    return {
        "plan": plan.iloc[0].to_dict() if not plan.empty else {},
        "phases": phases.to_dict("records"),
        "workouts": recs,
    }


def list_plans(cfg) -> pd.DataFrame:
    with db.connect(cfg) as conn:
        return pd.read_sql(
            "SELECT p.id, p.created_at, p.status, g.discipline, g.event_type, p.race_date "
            "FROM training_plans p LEFT JOIN training_goals g ON p.goal_id = g.id "
            "ORDER BY p.id DESC",
            conn,
        )


def delete_plan(cfg, plan_id: int) -> None:
    """Hard-delete a draft plan and its dependent records.

    The active plan is a product record, not a disposable preview.  Callers
    must activate another plan (which archives the old one) before deleting
    it. Archived plans are retained as history. These guards live in the store
    so the API and future callers share the same invariant.
    """
    with db.connect(cfg) as conn:
        row = conn.execute(
            "SELECT goal_id, status FROM training_plans WHERE id=?", (plan_id,)
        ).fetchone()
        if row is None:
            return
        if row[1] == "active":
            raise ActivePlanDeletionError(f"active training plan {plan_id} cannot be hard-deleted")
        if row[1] == "archived":
            raise ArchivedPlanDeletionError(
                f"archived training plan {plan_id} is retained as history"
            )
        goal_id = row[0]
        # This function deletes dependants explicitly rather than relying on the
        # schema's ON DELETE CASCADE, which SQLite only honours with
        # `PRAGMA foreign_keys = ON`. A new dependent table has to be added here
        # too, or its rows outlive the plan they belonged to.
        conn.execute("DELETE FROM plan_workout_adjustments WHERE plan_id=?", (plan_id,))
        conn.execute("DELETE FROM injury_reports WHERE plan_id=?", (plan_id,))
        conn.execute(
            "DELETE FROM plan_adherence WHERE plan_workout_id IN "
            "(SELECT id FROM plan_workouts WHERE plan_id=?)",
            (plan_id,),
        )
        conn.execute("DELETE FROM plan_workouts WHERE plan_id=?", (plan_id,))
        conn.execute("DELETE FROM plan_phases WHERE plan_id=?", (plan_id,))
        conn.execute("DELETE FROM training_plans WHERE id=?", (plan_id,))
        record_local_event(
            conn,
            aggregate_type="training_plan",
            aggregate_key=str(plan_id),
            event_type="training_plan_draft_deleted",
            projection_table="training_plans",
            projection_key={"id": plan_id},
            projection_operation="delete",
        )
        if (
            goal_id is not None
            and conn.execute(
                "SELECT 1 FROM training_plans WHERE goal_id=? LIMIT 1", (goal_id,)
            ).fetchone()
            is None
        ):
            conn.execute("DELETE FROM training_goals WHERE id=?", (goal_id,))
            record_local_event(
                conn,
                aggregate_type="training_plan",
                aggregate_key=str(plan_id),
                event_type="planning_goal_deleted",
                projection_table="training_goals",
                projection_key={"id": int(goal_id)},
                projection_operation="delete",
            )
        conn.commit()


def set_active_plan(cfg, plan_id: int) -> None:
    with db.connect(cfg) as conn:
        conn.execute("BEGIN IMMEDIATE")
        target = conn.execute("SELECT id FROM training_plans WHERE id = ?", (plan_id,)).fetchone()
        if target is None:
            raise PlanNotFoundError(f"training plan {plan_id} was not found")
        previous = [
            int(row[0])
            for row in conn.execute(
                "SELECT id FROM training_plans WHERE status='active' AND id <> ?",
                (plan_id,),
            ).fetchall()
        ]
        conn.execute("UPDATE training_plans SET status='archived' WHERE status='active'")
        conn.execute("UPDATE training_plans SET status='active' WHERE id=?", (plan_id,))
        for previous_id in previous:
            record_local_event(
                conn,
                aggregate_type="training_plan",
                aggregate_key=str(previous_id),
                event_type="training_plan_archived",
                projection_table="training_plans",
                projection_key={"id": previous_id},
                projection_values={"status": "archived"},
                details={"activated_plan_id": plan_id},
            )
        record_local_event(
            conn,
            aggregate_type="training_plan",
            aggregate_key=str(plan_id),
            event_type="training_plan_activated",
            projection_table="training_plans",
            projection_key={"id": plan_id},
            projection_values={"status": "active"},
            details={"previous_active_plan_ids": previous},
        )
        conn.commit()


def archive_plan(cfg, plan_id: int) -> None:
    """Archive a draft or active plan while retaining its full history."""

    with db.connect(cfg) as conn:
        conn.execute("BEGIN IMMEDIATE")
        target = conn.execute(
            "SELECT status FROM training_plans WHERE id = ?", (plan_id,)
        ).fetchone()
        if target is None:
            raise PlanNotFoundError(f"training plan {plan_id} was not found")
        if target[0] == "archived":
            conn.commit()
            return
        conn.execute("UPDATE training_plans SET status='archived' WHERE id=?", (plan_id,))
        record_local_event(
            conn,
            aggregate_type="training_plan",
            aggregate_key=str(plan_id),
            event_type="training_plan_archived",
            projection_table="training_plans",
            projection_key={"id": plan_id},
            projection_values={"status": "archived"},
        )
        conn.commit()


def active_plan(cfg) -> int | None:
    df = list_plans(cfg)
    if df.empty:
        return None
    act = df[df["status"] == "active"]
    return int(act.iloc[0]["id"]) if not act.empty else None


def upsert_adherence(cfg, row: dict) -> None:
    with db.connect(cfg) as conn:
        if row.get("plan_workout_id") is not None:
            replaced_ids = [
                int(item[0])
                for item in conn.execute(
                    "SELECT id FROM plan_adherence WHERE plan_workout_id=?",
                    (row["plan_workout_id"],),
                ).fetchall()
            ]
            conn.execute(
                "DELETE FROM plan_adherence WHERE plan_workout_id=?",
                (row["plan_workout_id"],),
            )
        else:
            replaced_ids = [
                int(item[0])
                for item in conn.execute(
                    "SELECT id FROM plan_adherence WHERE date=? AND plan_workout_id IS NULL",
                    (row["date"],),
                ).fetchall()
            ]
            conn.execute(
                "DELETE FROM plan_adherence WHERE date=? AND plan_workout_id IS NULL",
                (row["date"],),
            )
        for adherence_id in replaced_ids:
            record_local_event(
                conn,
                aggregate_type="training_plan_adherence",
                aggregate_key=str(row.get("plan_workout_id") or row["date"]),
                event_type="planning_adherence_replaced",
                projection_table="plan_adherence",
                projection_key={"id": adherence_id},
                projection_operation="delete",
            )
        inserted_adherence_id = conn.execute(
            "INSERT INTO plan_adherence "
            "(plan_workout_id, activity_id, date, prescribed_load, "
            "actual_load, match_score, readiness_band) VALUES (?,?,?,?,?,?,?)",
            (
                row.get("plan_workout_id"),
                row.get("activity_id"),
                row["date"],
                row.get("prescribed_load"),
                row.get("actual_load"),
                row.get("match_score"),
                row.get("readiness_band"),
            ),
        ).lastrowid
        if inserted_adherence_id is None:
            raise RuntimeError("planning adherence insert returned no lastrowid")
        record_local_event(
            conn,
            aggregate_type="training_plan_adherence",
            aggregate_key=str(row.get("plan_workout_id") or row["date"]),
            event_type="planning_adherence_recorded",
            projection_table="plan_adherence",
            projection_key={"id": int(inserted_adherence_id)},
            projection_values={
                "plan_workout_id": row.get("plan_workout_id"),
                "activity_id": row.get("activity_id"),
                "date": row["date"],
                "prescribed_load": row.get("prescribed_load"),
                "actual_load": row.get("actual_load"),
                "match_score": row.get("match_score"),
                "readiness_band": row.get("readiness_band"),
            },
        )
        conn.commit()


def remove_adherence(cfg, plan_workout_id: int) -> None:
    """Remove the explicit workout/activity confirmation for a workout."""
    with db.connect(cfg) as conn:
        adherence_ids = [
            int(row[0])
            for row in conn.execute(
                "SELECT id FROM plan_adherence WHERE plan_workout_id = ?",
                (plan_workout_id,),
            ).fetchall()
        ]
        conn.execute(
            "DELETE FROM plan_adherence WHERE plan_workout_id = ?",
            (plan_workout_id,),
        )
        for adherence_id in adherence_ids:
            record_local_event(
                conn,
                aggregate_type="training_plan_adherence",
                aggregate_key=str(plan_workout_id),
                event_type="planning_adherence_removed",
                projection_table="plan_adherence",
                projection_key={"id": adherence_id},
                projection_operation="delete",
            )
        conn.commit()


def load_adherence(cfg, plan_id: int) -> pd.DataFrame:
    with db.connect(cfg) as conn:
        return pd.read_sql(
            "SELECT a.date, a.prescribed_load, a.actual_load, a.match_score, "
            "a.readiness_band "
            "FROM plan_adherence a JOIN plan_workouts w ON a.plan_workout_id = w.id "
            "WHERE w.plan_id = ? ORDER BY a.date",
            conn,
            params=(plan_id,),
        )


def record_daily(cfg, plan_id: int, day: date) -> dict:
    """Compute + persist today's plan_adherence row for a plan (idempotent)."""
    plan = load_plan(cfg, plan_id)
    acts = db.load_activities(cfg)
    well = db.load_wellness(cfg)
    hrv = db.load_hrv(cfg)
    prof = athlete.resolve_profile(acts, well, resolve_athlete_config(cfg))
    rest = athlete.derive_resting_hr_series(well)
    tr = metrics.trimp_per_activity(acts, rest, prof.max_hr, prof.gender)
    nd = pl.normalized_daily_load(acts, tr)
    blended = pl.blended_load_series(nd)
    band = readiness.readiness(well, hrv, blended, day=day).band
    row = record.compute_record(plan["workouts"], nd, band, day)
    upsert_adherence(cfg, row)
    return row


def accept_adjustments(cfg, plan_id: int, rows: list[dict], state: dict | None = None) -> int:
    """Persist the adaptation the athlete accepted, as an override layer.

    `plan_workouts` keeps what the plan originally prescribed. Storing the
    revision separately is what lets "what was I told to do" and "what did the
    plan originally say" stay separately answerable, and lets an accepted change
    be undone by deleting a row rather than by regenerating the plan.

    The readiness snapshot travels with the row so an accepted change can still
    be explained once the state that produced it is long gone.
    """
    if not rows:
        return 0
    accepted_at = datetime.now(UTC).isoformat()
    state_json = _safe_json(state) if state else None
    written = 0
    with db.connect(cfg) as conn:
        for row in rows:
            workout_id = int(row["workout_id"])
            conn.execute(
                "DELETE FROM plan_workout_adjustments WHERE plan_id=? AND workout_id=?",
                (plan_id, workout_id),
            )
            adjustment_id = conn.execute(
                "INSERT INTO plan_workout_adjustments "
                "(plan_id, workout_id, date, accepted_at, action, reason, scale, "
                "from_type, workout_type, target_duration_s, target_load, "
                "prescription_json, state_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    plan_id,
                    workout_id,
                    row["date"],
                    accepted_at,
                    row["action"],
                    row["reason"],
                    row.get("scale"),
                    row["from_type"],
                    row.get("workout_type"),
                    row.get("target_duration_s"),
                    row.get("target_load"),
                    _safe_json(row.get("prescription")) if row.get("prescription") else None,
                    state_json,
                ),
            ).lastrowid
            if adjustment_id is None:
                raise RuntimeError("plan workout adjustment insert returned no lastrowid")
            record_local_event(
                conn,
                aggregate_type="training_plan",
                aggregate_key=str(plan_id),
                event_type="planning_adjustment_accepted",
                projection_table="plan_workout_adjustments",
                projection_key={"id": int(adjustment_id)},
                projection_values={
                    "plan_id": plan_id,
                    "workout_id": workout_id,
                    "date": row["date"],
                    "action": row["action"],
                    "reason": row["reason"],
                    "workout_type": row.get("workout_type"),
                },
            )
            written += 1
        conn.commit()
    return written


def load_adjustments(cfg, plan_id: int) -> dict[int, dict]:
    """Accepted overrides for a plan, keyed by plan_workout id."""
    with db.connect(cfg) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT * FROM plan_workout_adjustments WHERE plan_id=? ORDER BY date",
            (plan_id,),
        ).fetchall()
    out: dict[int, dict] = {}
    for row in rows:
        item = dict(row)
        item["prescription"] = (
            json.loads(item["prescription_json"]) if item["prescription_json"] else None
        )
        out[int(item["workout_id"])] = item
    return out


def clear_adjustments(cfg, plan_id: int, workout_ids: list[int] | None = None) -> int:
    """Undo accepted overrides, restoring the plan's original sessions."""
    with db.connect(cfg) as conn:
        conn.row_factory = sqlite3.Row
        if workout_ids is None:
            rows = conn.execute(
                "SELECT id FROM plan_workout_adjustments WHERE plan_id=?", (plan_id,)
            ).fetchall()
        else:
            if not workout_ids:
                return 0
            marks = ",".join("?" for _ in workout_ids)
            rows = conn.execute(
                f"SELECT id FROM plan_workout_adjustments "
                f"WHERE plan_id=? AND workout_id IN ({marks})",
                (plan_id, *workout_ids),
            ).fetchall()
        for row in rows:
            conn.execute("DELETE FROM plan_workout_adjustments WHERE id=?", (row["id"],))
            record_local_event(
                conn,
                aggregate_type="training_plan",
                aggregate_key=str(plan_id),
                event_type="planning_adjustment_cleared",
                projection_table="plan_workout_adjustments",
                projection_key={"id": int(row["id"])},
                projection_operation="delete",
            )
        conn.commit()
        return len(rows)


def report_injury(cfg, row: dict) -> int:
    """Append an injury report. History, not a single mutable current row.

    A return protocol is symptom-gated in both directions, so what was reported
    and when is the record that decides whether a stage advances or steps back.
    """
    with db.connect(cfg) as conn:
        report_id = conn.execute(
            "INSERT INTO injury_reports "
            "(plan_id, reported_at, date, state, tissue, site, pain_during, "
            "pain_next_day, stage, pre_injury_weekly_min, note) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                row.get("plan_id"),
                datetime.now(UTC).isoformat(),
                row["date"],
                row["state"],
                row.get("tissue"),
                row.get("site"),
                row.get("pain_during"),
                row.get("pain_next_day"),
                int(row.get("stage") or 0),
                row.get("pre_injury_weekly_min"),
                row.get("note"),
            ),
        ).lastrowid
        if report_id is None:
            raise RuntimeError("injury report insert returned no lastrowid")
        record_local_event(
            conn,
            aggregate_type="injury_report",
            aggregate_key=str(row.get("plan_id") or "unassigned"),
            event_type="injury_reported",
            projection_table="injury_reports",
            projection_key={"id": int(report_id)},
            projection_values={
                "plan_id": row.get("plan_id"),
                "date": row["date"],
                "state": row["state"],
                "tissue": row.get("tissue"),
                "stage": int(row.get("stage") or 0),
            },
        )
        conn.commit()
        return int(report_id)


def current_injury(cfg, plan_id: int | None = None, as_of: date | None = None) -> dict | None:
    """The most recent report on or before `as_of`, or None if never reported."""
    clauses = ["1=1"]
    params: list[Any] = []
    if plan_id is not None:
        clauses.append("(plan_id = ? OR plan_id IS NULL)")
        params.append(plan_id)
    if as_of is not None:
        clauses.append("date <= ?")
        params.append(as_of.isoformat())
    with db.connect(cfg) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            f"SELECT * FROM injury_reports WHERE {' AND '.join(clauses)} "
            "ORDER BY date DESC, id DESC LIMIT 1",
            params,
        ).fetchone()
    return dict(row) if row is not None else None


def injury_history(cfg, plan_id: int | None = None, limit: int = 50) -> list[dict]:
    clauses = ["1=1"]
    params: list[Any] = []
    if plan_id is not None:
        clauses.append("(plan_id = ? OR plan_id IS NULL)")
        params.append(plan_id)
    params.append(int(limit))
    with db.connect(cfg) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            f"SELECT * FROM injury_reports WHERE {' AND '.join(clauses)} "
            "ORDER BY date DESC, id DESC LIMIT ?",
            params,
        ).fetchall()
    return [dict(row) for row in rows]


def adopt_routine_workout(cfg, row: dict) -> int:
    """Persist the one routine session the athlete decided to do on a date.

    Upsert on the date rather than append: adopting is a decision about a day,
    and adopting twice is the same decision restated, not two of them. An
    existing match survives a re-adoption — the athlete changing their mind about
    the prescription does not un-run the activity they already linked to it.
    """
    with db.connect(cfg) as conn:
        conn.execute(
            """
            INSERT INTO routine_workouts
                (date, adopted_at, sport, workout_type, prescription_json,
                 target_load, target_duration_s, readiness_band, note)
            VALUES (?,?,?,?,?,?,?,?,?)
            ON CONFLICT(date) DO UPDATE SET
                adopted_at        = excluded.adopted_at,
                sport             = excluded.sport,
                workout_type      = excluded.workout_type,
                prescription_json = excluded.prescription_json,
                target_load       = excluded.target_load,
                target_duration_s = excluded.target_duration_s,
                readiness_band    = excluded.readiness_band,
                note              = excluded.note
            """,
            (
                row["date"],
                datetime.now(UTC).isoformat(),
                row["sport"],
                row["workout_type"],
                _safe_json(row.get("prescription") or {}),
                row.get("target_load"),
                row.get("target_duration_s"),
                row.get("readiness_band"),
                row.get("note"),
            ),
        )
        found = conn.execute(
            "SELECT id FROM routine_workouts WHERE date = ?", (row["date"],)
        ).fetchone()
        if found is None:
            raise RuntimeError("routine workout upsert stored no row")
        routine_id = int(found[0])
        record_local_event(
            conn,
            aggregate_type="routine_workout",
            aggregate_key=str(row["date"]),
            event_type="routine_workout_adopted",
            projection_table="routine_workouts",
            projection_key={"id": routine_id},
            projection_values={
                "date": row["date"],
                "sport": row["sport"],
                "workout_type": row["workout_type"],
                "target_load": row.get("target_load"),
            },
        )
        conn.commit()
        return routine_id


def load_routine_workouts(
    cfg, start: date | None = None, end: date | None = None, limit: int | None = None
) -> list[dict]:
    """Adopted routine sessions in [start, end], newest first."""
    clauses = ["1=1"]
    params: list[Any] = []
    if start is not None:
        clauses.append("date >= ?")
        params.append(start.isoformat())
    if end is not None:
        clauses.append("date <= ?")
        params.append(end.isoformat())
    sql = (
        f"SELECT * FROM routine_workouts WHERE {' AND '.join(clauses)} "
        "ORDER BY date DESC, id DESC"
    )
    if limit is not None:
        sql += " LIMIT ?"
        params.append(int(limit))
    with db.connect(cfg) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]


def routine_workout(cfg, routine_id: int) -> dict | None:
    with db.connect(cfg) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT * FROM routine_workouts WHERE id = ?", (routine_id,)
        ).fetchone()
    return dict(row) if row is not None else None


def delete_routine_workout(cfg, routine_id: int) -> bool:
    with db.connect(cfg) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT date FROM routine_workouts WHERE id = ?", (routine_id,)
        ).fetchone()
        if row is None:
            return False
        conn.execute("DELETE FROM routine_workouts WHERE id = ?", (routine_id,))
        record_local_event(
            conn,
            aggregate_type="routine_workout",
            aggregate_key=str(row["date"]),
            event_type="routine_workout_dropped",
            projection_table="routine_workouts",
            projection_key={"id": int(routine_id)},
            projection_operation="delete",
        )
        conn.commit()
        return True


def set_routine_match(cfg, routine_id: int, activity_id: int | None) -> bool:
    """Link an adopted session to the activity that realized it, or unlink it."""
    with db.connect(cfg) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT date FROM routine_workouts WHERE id = ?", (routine_id,)
        ).fetchone()
        if row is None:
            return False
        conn.execute(
            "UPDATE routine_workouts SET activity_id = ?, match_confirmed = ? WHERE id = ?",
            (activity_id, 1 if activity_id is not None else 0, routine_id),
        )
        record_local_event(
            conn,
            aggregate_type="routine_workout",
            aggregate_key=str(row["date"]),
            event_type=(
                "routine_match_confirmed" if activity_id is not None
                else "routine_match_removed"
            ),
            projection_table="routine_workouts",
            projection_key={"id": int(routine_id)},
            projection_values={"activity_id": activity_id},
        )
        conn.commit()
        return True
