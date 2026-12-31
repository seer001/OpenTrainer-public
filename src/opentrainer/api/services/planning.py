"""Planning API services that wrap the existing planning store."""

from __future__ import annotations

import json
import math
import sqlite3
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast

import pandas as pd

from opentrainer.analysis import athlete, db, metrics
from opentrainer.analysis import constants as C
from opentrainer.analysis.planning import (
    adapt,
    adherence,
    generator,
    goal,
    injury,
    readiness,
    state,
    store,
)
from opentrainer.analysis.planning import (
    load as planning_load,
)
from opentrainer.analysis.planning import (
    profile as planning_profile,
)
from opentrainer.api.errors import ApiError, ensure_json_safe
from opentrainer.api.repositories.athlete import resolve_athlete_config
from opentrainer.api.repositories.local_events import record_local_event
from opentrainer.api.schemas.planning import PlanningDraftRequest
from opentrainer.config import Config

MIN_AUTO_MATCH_CONFIDENCE = 0.75
PLANNING_ALGORITHM = "ahp-core:v1"


def _local_date(value: str) -> str:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    local_tz = datetime.now().astimezone().tzinfo
    assert local_tz is not None
    return parsed.astimezone(local_tz).date().isoformat()


def _parse_prescription(value: str | None) -> dict[str, Any]:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _optional_number(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _date_value(value: Any) -> date:
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _optional_text(value: Any) -> str | None:
    if value is None or bool(pd.isna(value)):
        return None
    return str(value)


def _clean_json_value(value: Any) -> Any:
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(key): _clean_json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean_json_value(item) for item in value]
    return value


def _safe_dict(value: dict[str, Any]) -> dict[str, Any]:
    return cast(dict[str, Any], ensure_json_safe(value))


def list_plans(config: Config) -> dict[str, Any]:
    frame = store.list_plans(config)
    active_plan_id = store.active_plan(config)
    items = [
        {**row, "is_active": int(row["id"]) == active_plan_id}
        for row in frame.to_dict(orient="records")
    ]
    return _safe_dict(
        {
            "items": items,
            "page": 1,
            "page_size": 50,
            "total": len(items),
            "active_plan_id": active_plan_id,
        }
    )


def _phase_resource(row: dict[str, Any], *, default_index: int) -> dict[str, Any]:
    start = _date_value(row["start_date"])
    end = _date_value(row["end_date"])
    raw_distribution = row.get("intensity_dist_json")
    distribution: dict[str, float] = {}
    if raw_distribution:
        try:
            decoded = json.loads(str(raw_distribution))
        except json.JSONDecodeError:
            decoded = {}
        if isinstance(decoded, dict):
            distribution = {
                str(key): float(value)
                for key, value in decoded.items()
                if _optional_number(value) is not None
            }
    return {
        "id": row.get("id"),
        "plan_id": row.get("plan_id"),
        "phase_index": int(row.get("phase_index", default_index)),
        "phase_type": str(row["phase_type"]),
        "ability_focus": _optional_text(row.get("ability_focus")),
        "start_date": start,
        "end_date": end,
        "weeks": max(1, round((end - start).days / 7)),
        "target_weekly_load": _optional_number(row.get("target_weekly_load")),
        "intensity_distribution": distribution,
        "notes": _optional_text(row.get("notes")),
    }


def _workout_resource(row: dict[str, Any]) -> dict[str, Any]:
    prescription = row.get("prescription")
    if not isinstance(prescription, dict):
        prescription = _parse_prescription(row.get("prescription_json"))
    return {
        "workout_id": row.get("id", row.get("workout_id")),
        "plan_id": row.get("plan_id"),
        "date": _date_value(row["date"]),
        "sport": str(row["sport"]),
        "workout_type": str(row["workout_type"]),
        "prescription": _clean_json_value(prescription),
        "target_load": _optional_number(row.get("target_load")),
        "target_duration_s": _optional_number(row.get("target_duration_s")),
        "status": str(row.get("status") or "planned"),
        "notes": _optional_text(row.get("notes")),
    }


def _plan_detail_resource(result: dict[str, Any]) -> dict[str, Any]:
    raw_plan = result["plan"]
    discipline = str(raw_plan.get("discipline") or "road_run")
    event_type = str(raw_plan.get("event_type") or "10k")
    metadata = goal.event_meta(discipline, event_type)
    target_date = _date_value(raw_plan.get("race_date"))
    goal_id = (
        int(raw_plan["goal_id"]) if _optional_number(raw_plan.get("goal_id")) is not None else None
    )
    plan = {
        "id": int(raw_plan["id"]),
        "goal_id": goal_id,
        "created_at": str(raw_plan["created_at"]),
        "model": str(raw_plan.get("model") or "ahp"),
        "periodization_mode": str(raw_plan.get("periodization_mode") or "hybrid"),
        "start_date": _date_value(raw_plan["start_date"]),
        "race_date": target_date,
        "weekly_hours": _optional_number(raw_plan.get("weekly_hours")),
        "status": str(raw_plan["status"]),
        "discipline": discipline,
        "event_type": event_type,
        "target_value": _optional_number(raw_plan.get("target_value")),
    }
    return {
        "plan": plan,
        "goal": {
            "id": goal_id,
            "discipline": discipline,
            "event_type": event_type,
            "target_date": target_date,
            "target_value": plan["target_value"],
            "goal_kind": metadata["goal_kind"],
            "label": metadata["label"],
        },
        "phases": [
            _phase_resource(row, default_index=index) for index, row in enumerate(result["phases"])
        ],
        "workouts": [_workout_resource(row) for row in result["workouts"]],
    }


def get_plan(config: Config, plan_id: int) -> dict[str, Any]:
    result = store.load_plan(config, plan_id)
    if not result["plan"]:
        raise ApiError(
            "plan_not_found",
            "Training plan was not found.",
            status_code=404,
            details={"plan_id": plan_id},
        )
    return _safe_dict(_plan_detail_resource(result))


def _latest_value(frame: pd.DataFrame, column: str, *, as_of: date) -> float | None:
    if frame.empty or column not in frame or "date" not in frame:
        return None
    eligible = frame[(pd.to_datetime(frame["date"]).dt.date <= as_of) & frame[column].notna()]
    if eligible.empty:
        return None
    return _optional_number(eligible.sort_values("date").iloc[-1][column])


def _planning_context(config: Config, *, as_of: date) -> dict[str, Any]:
    """Build the shared inputs once, keeping all equations in Analysis Core."""

    activities = db.load_activities(config)
    wellness = db.load_wellness(config)
    hrv = db.load_hrv(config)
    training_status = db.load_training_status(config)
    lt = db.load_lt_estimates(config)
    profile = athlete.resolve_profile(
        activities, wellness, resolve_athlete_config(config), today=as_of
    )
    resting_hr = athlete.derive_resting_hr_series(wellness)
    trimp = metrics.trimp_per_activity(activities, resting_hr, profile.max_hr, profile.gender)
    normalized = planning_load.normalized_daily_load(activities, trimp)
    blended = planning_load.blended_load_series(normalized, as_of=as_of)

    current_ctl = None
    if not blended.empty:
        eligible = blended.loc[blended.index <= pd.Timestamp(as_of)]
        if not eligible.empty:
            current_ctl = _optional_number(eligible.iloc[-1]["ctl"])

    vdot = None
    runs = activities[activities["sport"].isin(C.RUN_SPORTS)].reset_index(drop=True)
    if not runs.empty:
        preferences = db.load_analysis_preferences(config)
        per_run = metrics.effective_vo2max(
            runs,
            profile.max_hr,
            resting_hr,
            correction_factor=preferences.vo2max_correction_factor,
            gap_col="grade_adjusted_pace_s_per_km",
        )
        trend = metrics.legacy_vo2max_trend(per_run, as_of=as_of)
        if not trend.empty:
            valid = trend.loc[trend.index <= pd.Timestamp(as_of)].dropna()
            if not valid.empty:
                vdot = _optional_number(valid.iloc[-1])
    if vdot is None:
        status_rows = (
            training_status[
                (pd.to_datetime(training_status["date"]).dt.date <= as_of)
                & training_status["vo2max_running"].notna()
            ]
            if not training_status.empty
            else training_status
        )
        if not status_rows.empty:
            latest = status_rows.sort_values("date").iloc[-1]
            source_date = _date_value(latest["date"])
            if (as_of - source_date).days <= 30:
                vdot = _optional_number(latest["vo2max_running"])

    ftp = None
    if not lt.empty and {"sport", "lt_power_w"} <= set(lt.columns):
        cycling = lt[
            lt["sport"].isin(C.CYCLE_SPORTS)
            & lt["lt_power_w"].notna()
            & (pd.to_datetime(lt["date"]).dt.date <= as_of)
        ]
        if not cycling.empty:
            preferred = cycling[cycling["method"].isin(["hr_deflection", "friel_tt"])]
            ftp = _optional_number(
                (preferred if not preferred.empty else cycling)
                .sort_values("date")
                .iloc[-1]["lt_power_w"]
            )
    if ftp is None:
        ftp = _latest_value(training_status, "ftp_w", as_of=as_of)

    weight = db.load_weight(config)
    weight_kg = _latest_value(weight, "weight_kg", as_of=as_of)
    longest_ride_km = None
    if not activities.empty:
        cycling_activities = activities[
            activities["sport"].map(C.sport_group).eq("cycle") & (activities["local_date"] <= as_of)
        ]
        if not cycling_activities.empty:
            longest = _optional_number(cycling_activities["distance_m"].max())
            if longest is not None and longest > 0:
                longest_ride_km = longest / 1000.0

    return {
        "activities": activities,
        "wellness": wellness,
        "hrv": hrv,
        "trimp": trimp,
        "blended": blended,
        "current_ctl": current_ctl,
        "vdot": vdot,
        "ftp": ftp,
        "weight_kg": weight_kg,
        "longest_ride_km": longest_ride_km,
    }


def _readiness_resource(context: dict[str, Any], *, as_of: date) -> dict[str, Any]:
    score = readiness.readiness(
        context["wellness"],
        context["hrv"],
        context["blended"],
        day=as_of,
    )
    missing = score.band == "unknown"
    return {
        "as_of": as_of,
        "band": score.band,
        "score": _optional_number(score.score),
        "components": {
            key: value
            for key, raw in score.components.items()
            if (value := _optional_number(raw)) is not None
        },
        "drivers": score.drivers,
        "state": "missing" if missing else "current",
        "reason": "insufficient_current_data" if missing else None,
    }


def planning_readiness(config: Config, *, as_of: date) -> dict[str, Any]:
    return _safe_dict(_readiness_resource(_planning_context(config, as_of=as_of), as_of=as_of))


def _resolved_fitness(
    payload: PlanningDraftRequest,
    context: dict[str, Any],
) -> dict[str, float | None]:
    overrides = payload.fitness
    values = {
        "current_ctl": overrides.current_ctl
        if overrides.current_ctl is not None
        else context["current_ctl"],
        "vdot": overrides.vdot if overrides.vdot is not None else context["vdot"],
        "ftp": overrides.ftp if overrides.ftp is not None else context["ftp"],
        "weight_kg": overrides.weight_kg
        if overrides.weight_kg is not None
        else context["weight_kg"],
        "longest_ride_km": overrides.longest_ride_km
        if overrides.longest_ride_km is not None
        else context["longest_ride_km"],
    }
    missing = []
    if values["current_ctl"] is None:
        missing.append("current_ctl")
    if payload.discipline == "cycling" and values["ftp"] is None:
        missing.append("ftp")
    if payload.discipline != "cycling" and values["vdot"] is None:
        missing.append("vdot")
    if missing:
        raise ApiError(
            "planning_fitness_inputs_missing",
            "Current fitness inputs are insufficient to generate a training plan.",
            status_code=409,
            details={"missing": missing},
        )
    return values


def _feasibility_resource(
    *,
    discipline: str,
    event_type: str,
    target_value: float | None,
    race_date: date,
    as_of: date,
    fitness: dict[str, float | None],
) -> dict[str, Any]:
    if target_value is None:
        return {"state": "not_requested"}
    weeks = max(0.0, (race_date - as_of).days / 7)
    kind = goal.event_meta(discipline, event_type)["goal_kind"]
    result = None
    reason = None
    if kind == "power":
        if fitness["ftp"] is None:
            reason = "current_ftp_missing"
        else:
            result = goal.feasibility_power(fitness["ftp"], target_value, weeks)
    elif kind == "wkg":
        if fitness["ftp"] is None or fitness["weight_kg"] is None:
            reason = "current_ftp_or_weight_missing"
        else:
            result = goal.feasibility_wkg(fitness["ftp"], fitness["weight_kg"], target_value, weeks)
    elif kind == "distance":
        if fitness["longest_ride_km"] is None:
            reason = "cycling_distance_history_missing"
        else:
            result = goal.feasibility_endurance(fitness["longest_ride_km"], target_value, weeks)
    elif fitness["vdot"] is None:
        reason = "current_vdot_missing"
    else:
        result = goal.feasibility_time(
            goal.EVENT_DISTANCE_M.get(event_type, 10_000.0),
            target_value,
            fitness["vdot"],
            weeks,
        )
    if result is None:
        return {"state": "missing", "reason": reason}
    return {"state": "current", "reason": None, **asdict(result)}


def _draft_resources(
    payload: PlanningDraftRequest,
    draft: generator.PlanDraft,
    *,
    context: dict[str, Any],
    fitness: dict[str, float | None],
    as_of: date,
) -> dict[str, Any]:
    metadata = goal.event_meta(payload.discipline, payload.event_type)
    phases = [
        _phase_resource(
            {
                "phase_index": index,
                "phase_type": phase.phase_type,
                "ability_focus": phase.ability_focus,
                "start_date": phase.start_date,
                "end_date": phase.end_date,
                "target_weekly_load": phase.target_weekly_load,
                "intensity_dist_json": json.dumps(phase.intensity_dist),
            },
            default_index=index,
        )
        for index, phase in enumerate(draft.phases)
    ]
    workouts = [
        _workout_resource(
            {
                "date": workout.date,
                "sport": workout.sport,
                "workout_type": workout.workout_type,
                "prescription": workout.prescription,
                "target_load": workout.target_load,
                "target_duration_s": workout.target_duration_s,
            }
        )
        for workout in draft.workouts
    ]
    menu_end = as_of + timedelta(days=14)
    menu = [item for item in workouts if as_of <= item["date"] < menu_end]
    return {
        "plan": {
            "id": None,
            "goal_id": None,
            "created_at": None,
            "model": "ahp",
            "periodization_mode": payload.periodization_mode,
            "start_date": payload.start_date,
            "race_date": payload.race_date,
            "weekly_hours": payload.weekly_hours,
            "status": "draft",
            "discipline": payload.discipline,
            "event_type": payload.event_type,
            "target_value": payload.target_value,
        },
        "goal": {
            "id": None,
            "discipline": payload.discipline,
            "event_type": payload.event_type,
            "target_date": payload.race_date,
            "target_value": payload.target_value,
            "goal_kind": metadata["goal_kind"],
            "label": metadata["label"],
        },
        "phases": phases,
        "workouts": workouts,
        "menu": menu,
        "warnings": draft.warnings,
        "feasibility": _feasibility_resource(
            discipline=payload.discipline,
            event_type=payload.event_type,
            target_value=payload.target_value,
            race_date=payload.race_date,
            as_of=as_of,
            fitness=fitness,
        ),
        "readiness": _readiness_resource(context, as_of=as_of),
        "algorithm": PLANNING_ALGORITHM,
    }


def _opening_recovery_weeks(context: dict[str, Any], as_of: date) -> frozenset[int]:
    """Whether a plan being created today should open as a recovery week.

    The reactive half of a hybrid deload policy. Building a fresh hard block for
    an athlete who is fatigued today is exactly the mistake a calendar-only
    deload makes, in the other direction (`evidence.deload_2024_rct`).
    """
    weekly = adherence.weekly_adherence([], context["activities"], context["trimp"], as_of)
    athlete_state = state.build_state(
        as_of,
        context["wellness"],
        context["hrv"],
        context["blended"],
        weekly,
        0.0,
        activities=context["activities"],
    )
    verdict = adapt.week_verdict(athlete_state)
    return frozenset({0}) if verdict.verdict == "recovery_week" else frozenset()


_DISCIPLINE_SPORTS: dict[str, frozenset[str]] = {
    "road_run": frozenset(C.RUN_SPORTS),
    "trail": frozenset({"trail_running", "running"}),
    "cycling": frozenset({"cycling", "road_biking", "indoor_cycling", "virtual_ride"}),
}


def _athlete_profile(
    context: dict[str, Any], payload: PlanningDraftRequest, as_of: date
) -> planning_profile.AthleteProfile:
    """The athlete's real trainable time, falling back to their stated hours.

    Inference reads when the athlete actually trains instead of assuming fixed
    rest and long-session weekdays. With no usable history, the stated weekly
    hours still produce a plan.
    """
    inferred = planning_profile.infer_profile(
        context["activities"],
        as_of,
        primary_sports=_DISCIPLINE_SPORTS.get(payload.discipline),
    )
    if inferred.source == "default" or not inferred.days:
        return generator.profile_from_hours(payload.weekly_hours or 0.0)
    stated = max(0.0, float(payload.weekly_hours or 0.0) * 60.0)
    if stated <= 0:
        return inferred
    # A stated figure is the ceiling the athlete asked for. It must not be raised
    # by what they happen to have done, and the plan still opens from what they
    # actually do rather than from the ceiling.
    return planning_profile.with_overrides(
        inferred,
        baseline_weekly_min=min(inferred.baseline_weekly_min or stated, stated),
    )


def preview_plan(
    config: Config,
    payload: PlanningDraftRequest,
    *,
    as_of: date | None = None,
) -> dict[str, Any]:
    resolved_as_of = as_of or payload.start_date
    context = _planning_context(config, as_of=resolved_as_of)
    fitness = _resolved_fitness(payload, context)
    athlete = _athlete_profile(context, payload, resolved_as_of)
    _plan_as_of = resolved_as_of
    draft = generator.build_plan(
        payload.discipline,
        payload.event_type,
        payload.start_date,
        payload.race_date,
        fitness["vdot"] or 0.0,
        fitness["current_ctl"] or 0.0,
        payload.weekly_hours,
        ftp=fitness["ftp"],
        mode=payload.periodization_mode,
        b_races=payload.b_races or None,
        profile=athlete,
        recovery_weeks=_opening_recovery_weeks(context, _plan_as_of),
    )
    return _safe_dict(
        _draft_resources(
            payload,
            draft,
            context=context,
            fitness=fitness,
            as_of=resolved_as_of,
        )
    )


def create_draft_plan(
    config: Config,
    payload: PlanningDraftRequest,
) -> dict[str, Any]:
    context = _planning_context(config, as_of=payload.start_date)
    fitness = _resolved_fitness(payload, context)
    athlete = _athlete_profile(context, payload, payload.start_date)
    _plan_as_of = payload.start_date
    draft = generator.build_plan(
        payload.discipline,
        payload.event_type,
        payload.start_date,
        payload.race_date,
        fitness["vdot"] or 0.0,
        fitness["current_ctl"] or 0.0,
        payload.weekly_hours,
        ftp=fitness["ftp"],
        mode=payload.periodization_mode,
        b_races=payload.b_races or None,
        profile=athlete,
        recovery_weeks=_opening_recovery_weeks(context, _plan_as_of),
    )
    plan_id = store.save_plan(config, draft, target_value=payload.target_value)
    return {"plan_id": plan_id, "status": "draft", "previous_active_plan_id": None}


def activate_plan(config: Config, plan_id: int) -> dict[str, Any]:
    previous = store.active_plan(config)
    try:
        store.set_active_plan(config, plan_id)
    except store.PlanNotFoundError as exc:
        raise ApiError(
            "plan_not_found",
            "Training plan was not found.",
            status_code=404,
            details={"plan_id": plan_id},
        ) from exc
    return {
        "plan_id": plan_id,
        "status": "active",
        "previous_active_plan_id": previous if previous != plan_id else None,
    }


def archive_plan(config: Config, plan_id: int) -> dict[str, Any]:
    try:
        store.archive_plan(config, plan_id)
    except store.PlanNotFoundError as exc:
        raise ApiError(
            "plan_not_found",
            "Training plan was not found.",
            status_code=404,
            details={"plan_id": plan_id},
        ) from exc
    return {"plan_id": plan_id, "status": "archived", "previous_active_plan_id": None}


def delete_draft_plan(config: Config, plan_id: int) -> dict[str, Any]:
    try:
        store.delete_plan(config, plan_id)
    except store.ActivePlanDeletionError as exc:
        raise ApiError(
            "active_plan_cannot_be_deleted",
            "The active training plan must be archived or replaced, not deleted.",
            status_code=409,
            details={"plan_id": plan_id},
        ) from exc
    except store.ArchivedPlanDeletionError as exc:
        raise ApiError(
            "archived_plan_cannot_be_deleted",
            "Archived plans are retained as history and cannot be deleted.",
            status_code=409,
            details={"plan_id": plan_id},
        ) from exc
    return {"plan_id": plan_id, "status": "deleted", "previous_active_plan_id": None}


def _activity_rows(config: Config) -> list[dict[str, Any]]:
    activities = db.load_activities(config)
    if activities.empty:
        return []
    with db.connect(config) as conn:
        try:
            analysis = pd.read_sql("SELECT activity_id, trimp FROM activity_analysis", conn)
        except sqlite3.OperationalError as exc:
            if "no such table" not in str(exc).lower():
                raise
            analysis = pd.DataFrame(columns=["activity_id", "trimp"])
    frame = activities.merge(analysis, on="activity_id", how="left")
    frame["load"] = (
        pd.to_numeric(frame["trimp"], errors="coerce")
        .combine_first(pd.to_numeric(frame["exercise_load"], errors="coerce"))
        .combine_first(pd.to_numeric(frame["tss"], errors="coerce"))
    )
    return cast(list[dict[str, Any]], frame.to_dict(orient="records"))


def _confidence(workout: dict[str, Any], activity: dict[str, Any]) -> float:
    if str(workout.get("workout_type", "")).lower() == "rest":
        return 0.0
    if str(workout["sport"]).lower() != str(activity["sport"]).lower():
        return 0.0
    score = 1.0
    target_duration = workout.get("target_duration_s")
    actual_duration = activity.get("duration_s")
    if target_duration and actual_duration:
        score += 0.25 * max(
            0.0, 1.0 - abs(float(actual_duration) - float(target_duration)) / float(target_duration)
        )
    target_load = workout.get("target_load")
    actual_load = activity.get("load")
    if target_load and actual_load:
        score += 0.25 * max(
            0.0, 1.0 - abs(float(actual_load) - float(target_load)) / float(target_load)
        )
    return min(score / 1.5, 1.0)


def _plan_scope(plan_id: int | None) -> tuple[str, tuple[Any, ...]]:
    """Return the canonical calendar plan scope.

    Product calendars default to the single active plan.  A draft can be
    previewed only when its id is explicit; archived plans remain available
    through plan history/detail rather than leaking into current calendars.
    """

    if plan_id is None:
        return "p.status = 'active'", ()
    return "p.id = ? AND p.status IN ('draft', 'active')", (plan_id,)


def _unmatched(
    workout_id: int,
    reason: str,
    *,
    confidence: float | None = None,
) -> dict[str, Any]:
    return {
        "workout_id": workout_id,
        "activity_id": None,
        "confidence": confidence,
        "confirmed": False,
        "reason": reason,
    }


def planning_calendar(
    config: Config,
    from_date: date,
    to_date: date,
    *,
    plan_id: int | None = None,
) -> dict[str, Any]:
    if from_date > to_date:
        raise ApiError(
            "invalid_date_range",
            "The from date must not be later than the to date.",
            status_code=400,
        )
    scope_sql, scope_params = _plan_scope(plan_id)
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        planned_rows = conn.execute(
            f"""
            SELECT w.id, w.plan_id, w.date, w.sport, w.workout_type,
                   w.prescription_json, w.target_load, w.target_duration_s,
                   w.status, w.notes
            FROM plan_workouts AS w
            JOIN training_plans AS p ON p.id = w.plan_id
            WHERE w.date >= ? AND w.date <= ? AND {scope_sql}
            ORDER BY w.date, w.id
            """,
            (from_date.isoformat(), to_date.isoformat(), *scope_params),
        ).fetchall()
        adherence_rows = conn.execute(
            f"""
            SELECT pa.plan_workout_id, pa.activity_id, pa.match_score
            FROM plan_adherence AS pa
            JOIN plan_workouts AS w ON w.id = pa.plan_workout_id
            JOIN training_plans AS p ON p.id = w.plan_id
            WHERE w.date >= ? AND w.date <= ?
              AND {scope_sql}
              AND pa.activity_id IS NOT NULL
            ORDER BY pa.id
            """,
            (from_date.isoformat(), to_date.isoformat(), *scope_params),
        ).fetchall()
    planned = [
        {
            "workout_id": int(row["id"]),
            "plan_id": int(row["plan_id"]),
            "date": row["date"],
            "sport": row["sport"],
            "workout_type": row["workout_type"],
            "prescription": _parse_prescription(row["prescription_json"]),
            "target_load": row["target_load"],
            "target_duration_s": row["target_duration_s"],
            "status": row["status"],
            "notes": row["notes"],
        }
        for row in planned_rows
    ]
    completed = [
        {
            "activity_id": int(row["activity_id"]),
            "date": row["local_date"],
            "sport": row["sport"],
            "distance_m": row.get("distance_m"),
            "duration_s": row.get("duration_s"),
            "load": row.get("load"),
        }
        for row in _activity_rows(config)
        if row.get("local_date") is not None and from_date <= row["local_date"] <= to_date
    ]
    all_completed = _activity_rows(config)
    completed_by_id = {int(row["activity_id"]): row for row in all_completed}
    adherence_by_workout = {int(row["plan_workout_id"]): row for row in adherence_rows}
    confirmed_activity_ids = {
        int(row["activity_id"]) for row in adherence_rows if row["activity_id"] is not None
    }
    days: list[dict[str, Any]] = []
    cursor = from_date
    while cursor <= to_date:
        key = cursor.isoformat()
        day_planned = [row for row in planned if row["date"] == key]
        day_completed = [row for row in completed if str(row["date"]) == key]
        matches: list[dict[str, Any]] = []
        used: set[int] = set()
        for workout in day_planned:
            if str(workout["workout_type"]).lower() == "rest":
                matches.append(_unmatched(workout["workout_id"], "rest_workout"))
                continue
            persisted = adherence_by_workout.get(workout["workout_id"])
            if persisted is not None:
                activity_id = int(persisted["activity_id"])
                activity = completed_by_id.get(activity_id)
                if activity is not None:
                    score = persisted["match_score"]
                    confidence = (
                        float(score) if score is not None else _confidence(workout, activity)
                    )
                    matches.append(
                        {
                            "workout_id": workout["workout_id"],
                            "activity_id": activity_id,
                            "confidence": confidence,
                            "confirmed": True,
                            "reason": None,
                        }
                    )
                    used.add(activity_id)
                continue
            candidates = [
                row
                for row in day_completed
                if row["activity_id"] not in used
                and row["activity_id"] not in confirmed_activity_ids
                and str(row["sport"]).lower() == str(workout["sport"]).lower()
            ]
            if not candidates:
                matches.append(_unmatched(workout["workout_id"], "no_same_sport_candidate"))
                continue
            candidate = max(candidates, key=lambda row: _confidence(workout, row))
            confidence = _confidence(workout, candidate)
            if confidence < MIN_AUTO_MATCH_CONFIDENCE:
                matches.append(
                    _unmatched(
                        workout["workout_id"],
                        "low_confidence",
                        confidence=confidence,
                    )
                )
            else:
                used.add(candidate["activity_id"])
                matches.append(
                    {
                        "workout_id": workout["workout_id"],
                        "activity_id": candidate["activity_id"],
                        "confidence": confidence,
                        "confirmed": False,
                        "reason": None,
                    }
                )
        days.append(
            {
                "date": key,
                "planned": day_planned,
                "completed": day_completed,
                "matches": matches,
            }
        )
        cursor += timedelta(days=1)
    return _safe_dict({"from": from_date, "to": to_date, "days": days})


def _loaded_or_404(config: Config, plan_id: int) -> dict[str, Any]:
    loaded = store.load_plan(config, plan_id)
    if not loaded["plan"]:
        raise ApiError(
            "plan_not_found",
            "Training plan was not found.",
            status_code=404,
            details={"plan_id": plan_id},
        )
    return loaded


def plan_menu(
    config: Config,
    plan_id: int,
    *,
    as_of: date,
    days: int = 14,
) -> dict[str, Any]:
    loaded = _loaded_or_404(config, plan_id)
    end = as_of + timedelta(days=days)
    phases = [
        _phase_resource(row, default_index=index) for index, row in enumerate(loaded["phases"])
    ]
    current_phase = next(
        (phase for phase in phases if phase["start_date"] <= as_of < phase["end_date"]),
        None,
    )
    overrides = store.load_adjustments(config, plan_id)
    items = []
    for row in loaded["workouts"]:
        if not (as_of <= _date_value(row["date"]) < end):
            continue
        override = overrides.get(int(row["id"])) if row.get("id") is not None else None
        item = _workout_resource(_with_override(row, override))
        # A menu that silently served an override would make an accepted change
        # indistinguishable from what the plan originally prescribed.
        item["adjusted"] = override is not None
        item["adjustment_reason"] = override["reason"] if override else None
        items.append(item)
    return _safe_dict(
        {
            "plan_id": plan_id,
            "as_of": as_of,
            "days": days,
            "current_phase": current_phase,
            "items": items,
        }
    )


def _with_override(row: dict[str, Any], override: dict[str, Any] | None) -> dict[str, Any]:
    """Apply an accepted adjustment on top of the plan's original session."""
    if override is None:
        return row
    merged = dict(row)
    if override.get("workout_type"):
        merged["workout_type"] = override["workout_type"]
    if override.get("target_duration_s") is not None:
        merged["target_duration_s"] = override["target_duration_s"]
    if override.get("target_load") is not None:
        merged["target_load"] = override["target_load"]
    if override.get("prescription"):
        merged["prescription"] = override["prescription"]
        merged.pop("prescription_json", None)
    return merged


def plan_feasibility(
    config: Config,
    plan_id: int,
    *,
    as_of: date,
) -> dict[str, Any]:
    detail = _plan_detail_resource(_loaded_or_404(config, plan_id))
    context = _planning_context(config, as_of=as_of)
    fitness = {
        key: context[key] for key in ("vdot", "ftp", "weight_kg", "longest_ride_km", "current_ctl")
    }
    plan = detail["plan"]
    return _safe_dict(
        _feasibility_resource(
            discipline=plan["discipline"],
            event_type=plan["event_type"],
            target_value=plan["target_value"],
            race_date=plan["race_date"],
            as_of=as_of,
            fitness=fitness,
        )
    )


def plan_adherence(
    config: Config,
    plan_id: int,
    *,
    as_of: date,
) -> dict[str, Any]:
    loaded = _loaded_or_404(config, plan_id)
    context = _planning_context(config, as_of=as_of)
    weekly = adherence.weekly_adherence(
        loaded["workouts"],
        context["activities"],
        context["trimp"],
        as_of,
    )
    rows = []
    for row in weekly.to_dict(orient="records"):
        rows.append(
            {
                "week_start": _date_value(row["week_start"]),
                "prescribed_load": _optional_number(row["prescribed_load"]) or 0.0,
                "actual_load": _optional_number(row["actual_load"]) or 0.0,
                "ratio": _optional_number(row["ratio"]),
            }
        )
    return _safe_dict(
        {
            "plan_id": plan_id,
            "as_of": as_of,
            "overall": adherence.overall_adherence(weekly),
            "weeks": rows,
        }
    )


def plan_history(config: Config, plan_id: int) -> dict[str, Any]:
    _loaded_or_404(config, plan_id)
    frame = store.load_adherence(config, plan_id)
    items = [
        {
            "date": _date_value(row["date"]),
            "prescribed_load": _optional_number(row.get("prescribed_load")),
            "actual_load": _optional_number(row.get("actual_load")),
            "match_score": _optional_number(row.get("match_score")),
            "readiness_band": row.get("readiness_band"),
        }
        for row in frame.to_dict(orient="records")
    ]
    return _safe_dict({"plan_id": plan_id, "items": items})


def adaptation_preview(
    config: Config,
    plan_id: int,
    *,
    as_of: date,
    days: int = 14,
) -> dict[str, Any]:
    loaded = _loaded_or_404(config, plan_id)
    context = _planning_context(config, as_of=as_of)
    end = as_of + timedelta(days=days)
    upcoming_rows = [row for row in loaded["workouts"] if as_of <= _date_value(row["date"]) < end]
    upcoming = [
        generator.Workout(
            date=_date_value(row["date"]),
            sport=str(row.get("sport") or "running"),
            workout_type=str(row["workout_type"]),
            prescription=(
                row["prescription"]
                if isinstance(row.get("prescription"), dict)
                else _parse_prescription(row.get("prescription_json"))
            ),
            target_load=_optional_number(row.get("target_load")) or 0.0,
            target_duration_s=_optional_number(row.get("target_duration_s")) or 0.0,
        )
        for row in upcoming_rows
    ]
    weekly = adherence.weekly_adherence(
        loaded["workouts"],
        context["activities"],
        context["trimp"],
        as_of,
    )
    week_start = as_of - timedelta(days=as_of.weekday())
    planned_week_load = sum(
        _optional_number(row.get("target_load")) or 0.0
        for row in loaded["workouts"]
        if week_start <= _date_value(row["date"]) < week_start + timedelta(days=7)
    )
    athlete_state = state.build_state(
        as_of,
        context["wellness"],
        context["hrv"],
        context["blended"],
        weekly,
        planned_week_load,
        activities=context["activities"],
    )
    state_resource = {
        "readiness_band": athlete_state.readiness_band,
        "readiness_score": _optional_number(athlete_state.readiness_score),
        "ctl": athlete_state.ctl,
        "atl": athlete_state.atl,
        "tsb": athlete_state.tsb,
        "ctl_vs_plan": athlete_state.ctl_vs_plan,
        "adherence_7d": athlete_state.adherence_7d,
        "hrv_trend": athlete_state.hrv_trend,
        "sleep_debt_h": athlete_state.sleep_debt_h,
        "efficiency_trend": athlete_state.efficiency_trend,
        "days_suppressed": athlete_state.days_suppressed,
        "markers_available": list(athlete_state.markers_available),
    }
    if athlete_state.readiness_band == "unknown":
        return _safe_dict(
            {
                "plan_id": plan_id,
                "as_of": as_of,
                "state": "missing",
                "reason": "insufficient_current_recovery_data",
                "athlete_state": state_resource,
                "rationale": None,
                "macro_preserved": None,
                "changes": [],
                "revised_menu": [],
            }
        )
    current_phase = next(
        (
            row
            for row in loaded["phases"]
            if _date_value(row["start_date"]) <= as_of < _date_value(row["end_date"])
        ),
        None,
    )
    constraint = injury.constrain(_injury_status(config, plan_id, as_of))
    adjustment = adapt.adapt_upcoming(
        current_phase, upcoming, athlete_state, days, constraint=constraint
    )
    revised = adapt.apply_adjustment(
        upcoming, adjustment, vdot=context["vdot"], ftp=context["ftp"]
    )
    by_date = {_date_value(row["date"]): row for row in upcoming_rows}
    revised_resources = [
        _workout_resource(
            {
                **by_date.get(workout.date, {}),
                "date": workout.date,
                "sport": workout.sport,
                "workout_type": workout.workout_type,
                "prescription": workout.prescription,
                "target_load": workout.target_load,
                "target_duration_s": workout.target_duration_s,
            }
        )
        for workout in revised
    ]
    return _safe_dict(
        {
            "plan_id": plan_id,
            "as_of": as_of,
            "state": "current",
            "reason": None,
            "athlete_state": state_resource,
            "rationale": adjustment.rationale,
            "macro_preserved": adjustment.macro_preserved,
            "injury": _constraint_resource(constraint),
            "accepted_dates": sorted(
                str(row["date"]) for row in store.load_adjustments(config, plan_id).values()
            ),
            "changes": [asdict(change) for change in adjustment.changes],
            "modulations": [asdict(item) for item in adjustment.modulations],
            "week": asdict(adjustment.week),
            "evidence_ids": list(adjustment.evidence_ids),
            "revised_menu": revised_resources,
        }
    )


def confirm_match(
    config: Config, workout_id: int, activity_id: int | None, confirmed: bool
) -> dict[str, Any]:
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        # The conflict check and the adherence replacement must share one
        # write transaction.  BEGIN IMMEDIATE prevents two browser tabs from
        # both passing the check before either one writes its match.
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            """
            SELECT w.id, w.date, w.sport, w.target_load, w.workout_type, p.status
            FROM plan_workouts AS w
            JOIN training_plans AS p ON p.id = w.plan_id
            WHERE w.id = ?
            """,
            (workout_id,),
        ).fetchone()
        if row is None:
            raise ApiError("workout_not_found", "Planned workout was not found.", status_code=404)

        if not confirmed:
            conn.execute("DELETE FROM plan_adherence WHERE plan_workout_id = ?", (workout_id,))
            record_local_event(
                conn,
                aggregate_type="training_plan_match",
                aggregate_key=str(workout_id),
                event_type="planning_match_removed",
                projection_table="plan_adherence",
                projection_key={"plan_workout_id": workout_id},
                projection_operation="delete",
            )
            conn.commit()
            return _safe_dict(
                {
                    "workout_id": workout_id,
                    "activity_id": activity_id,
                    "confirmed": False,
                    "confidence": None,
                }
            )

        if row["status"] != "active":
            raise ApiError(
                "planning_match_inactive_plan",
                "Only the active training plan can record activity matches.",
                status_code=409,
                details={"workout_id": workout_id, "plan_status": row["status"]},
            )
        if str(row["workout_type"]).lower() == "rest":
            raise ApiError(
                "planning_rest_workout_cannot_match",
                "A rest workout cannot be matched to an activity.",
                status_code=400,
                details={"workout_id": workout_id},
            )

        if activity_id is None:
            raise ApiError(
                "activity_required",
                "A confirmed planning match must include an activity.",
                status_code=400,
            )
        activity = conn.execute(
            """
            SELECT a.id, a.start_time, a.sport, a.exercise_load, a.tss, an.trimp
            FROM activities AS a
            LEFT JOIN activity_analysis AS an ON an.activity_id = a.id
            WHERE a.id = ?
            """,
            (activity_id,),
        ).fetchone()
        if activity is None:
            raise ApiError("activity_not_found", "Activity was not found.", status_code=404)
        if _local_date(str(activity["start_time"])) != row["date"]:
            raise ApiError(
                "planning_match_date_mismatch",
                "The activity date does not match the planned workout date.",
                status_code=400,
                details={
                    "workout_date": row["date"],
                    "activity_date": _local_date(str(activity["start_time"])),
                },
            )
        if str(activity["sport"]).lower() != str(row["sport"]).lower():
            raise ApiError(
                "planning_match_sport_mismatch",
                "The activity sport does not match the planned workout sport.",
                status_code=400,
                details={"workout_sport": row["sport"], "activity_sport": activity["sport"]},
            )
        conflict = conn.execute(
            """
            SELECT plan_workout_id
            FROM plan_adherence
            WHERE activity_id = ?
              AND plan_workout_id IS NOT NULL
              AND plan_workout_id <> ?
            LIMIT 1
            """,
            (activity_id, workout_id),
        ).fetchone()
        if conflict is not None:
            raise ApiError(
                "planning_match_conflict",
                "The activity is already confirmed for another workout.",
                status_code=409,
                details={"activity_id": activity_id, "workout_id": conflict[0]},
            )
        actual_load = activity[5]
        if actual_load is None:
            actual_load = activity[3] if activity[3] is not None else activity[4]
        match_score = None
        if row[3] and actual_load is not None:
            match_score = min(float(actual_load) / float(row[3]), 1.0)
        try:
            # Replace a candidate row for this workout in the same transaction
            # as the conflict check.  The partial unique indexes provide a
            # second line of defence for concurrent or legacy callers.
            conn.execute("DELETE FROM plan_adherence WHERE plan_workout_id = ?", (workout_id,))
            record_local_event(
                conn,
                aggregate_type="training_plan_match",
                aggregate_key=str(workout_id),
                event_type="planning_match_replaced",
                projection_table="plan_adherence",
                projection_key={"plan_workout_id": workout_id},
                projection_operation="delete",
            )
            adherence_id = conn.execute(
                """
                INSERT INTO plan_adherence (
                    plan_workout_id, activity_id, date, prescribed_load,
                    actual_load, match_score, readiness_band
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    workout_id,
                    activity_id,
                    row[1],
                    row[3],
                    actual_load,
                    match_score,
                    None,
                ),
            ).lastrowid
            if adherence_id is None:
                raise RuntimeError("planning adherence insert returned no lastrowid")
            record_local_event(
                conn,
                aggregate_type="training_plan_match",
                aggregate_key=str(workout_id),
                event_type="planning_match_confirmed",
                projection_table="plan_adherence",
                projection_key={"id": int(adherence_id)},
                projection_values={
                    "plan_workout_id": workout_id,
                    "activity_id": activity_id,
                    "date": row[1],
                    "prescribed_load": row[3],
                    "actual_load": actual_load,
                    "match_score": match_score,
                    "readiness_band": None,
                },
            )
            conn.commit()
        except sqlite3.IntegrityError as exc:
            raise ApiError(
                "planning_match_conflict",
                "The activity is already confirmed for another workout.",
                status_code=409,
                details={"activity_id": activity_id, "workout_id": workout_id},
            ) from exc
    return _safe_dict(
        {
            "workout_id": workout_id,
            "activity_id": activity_id,
            "confirmed": confirmed,
            "confidence": match_score,
        }
    )


def accept_adaptation(
    config: Config, plan_id: int, *, as_of: date, days: int = 14
) -> dict[str, Any]:
    """Persist the current adjustment so the athlete's menu stops moving.

    Accepting is an action rather than something that happens automatically. A
    plan is a hypothesis about how this athlete will respond, and until they act
    on the revision the preview stays live and keeps tracking their state.
    """
    preview = adaptation_preview(config, plan_id, as_of=as_of, days=days)
    if preview.get("state") != "current":
        raise ApiError(
            "adaptation_unavailable",
            str(preview.get("reason") or "no adaptation to accept"),
            status_code=409,
        )
    loaded = _loaded_or_404(config, plan_id)
    by_date = {
        _date_value(row["date"]): row for row in loaded["workouts"] if row.get("id") is not None
    }
    revised = {_date_value(item["date"]): item for item in preview.get("revised_menu", [])}
    scales = {_date_value(item["date"]): item["scale"] for item in preview.get("modulations", [])}

    rows: list[dict[str, Any]] = []
    for change in preview.get("changes", []):
        if change["action"] == "keep":
            continue
        day = _date_value(change["date"])
        original = by_date.get(day)
        session = revised.get(day)
        if original is None or session is None:
            continue
        rows.append(
            {
                "workout_id": int(original["id"]),
                "date": day.isoformat(),
                "action": change["action"],
                "reason": change["reason"],
                "scale": scales.get(day),
                "from_type": change["from_type"],
                "workout_type": session.get("workout_type"),
                "target_duration_s": session.get("target_duration_s"),
                "target_load": session.get("target_load"),
                "prescription": session.get("prescription"),
            }
        )
    written = store.accept_adjustments(
        config, plan_id, rows, state=preview.get("athlete_state")
    )
    return _safe_dict(
        {
            "plan_id": plan_id,
            "as_of": as_of,
            "accepted": written,
            "rationale": preview.get("rationale"),
            "week": preview.get("week"),
        }
    )


def clear_adaptation(config: Config, plan_id: int) -> dict[str, Any]:
    """Undo accepted adjustments, restoring the plan's original sessions."""
    _loaded_or_404(config, plan_id)
    return _safe_dict({"plan_id": plan_id, "cleared": store.clear_adjustments(config, plan_id)})


def _constraint_resource(constraint: injury.InjuryConstraint) -> dict[str, Any]:
    return {
        "budget_scale": constraint.budget_scale,
        "max_zone": constraint.max_zone,
        "allow_long": constraint.allow_long,
        "suspend_primary_sport": constraint.suspend_primary_sport,
        "offload_sport": constraint.offload_sport,
        "clinical_referral": constraint.clinical_referral,
        "reasons": list(constraint.reasons),
        "evidence_ids": list(constraint.evidence_ids),
    }


def _report_resource(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": int(row["id"]),
        "date": row["date"],
        "state": row["state"],
        "tissue": row.get("tissue"),
        "site": row.get("site"),
        "pain_during": row.get("pain_during"),
        "pain_next_day": row.get("pain_next_day"),
        "stage": int(row.get("stage") or 0),
        "note": row.get("note"),
    }


def _injury_status(config: Config, plan_id: int | None, as_of: date) -> injury.InjuryStatus:
    """The athlete's reported state, or no injury when nothing was ever reported."""
    row = store.current_injury(config, plan_id, as_of)
    if row is None:
        return injury.InjuryStatus()
    return injury.InjuryStatus(
        state=row["state"],
        tissue=row.get("tissue"),
        pain_during=row.get("pain_during"),
        pain_next_day=row.get("pain_next_day"),
        stage=int(row.get("stage") or 0),
        pre_injury_weekly_min=row.get("pre_injury_weekly_min"),
    )


def injury_status(
    config: Config, *, plan_id: int | None = None, as_of: date
) -> dict[str, Any]:
    status = _injury_status(config, plan_id, as_of)
    return _safe_dict(
        {
            "current": _report_resource(store.current_injury(config, plan_id, as_of)),
            "constraint": _constraint_resource(injury.constrain(status)),
            "return_stages": len(injury.RETURN_STAGES),
            "history": [
                _report_resource(row) for row in store.injury_history(config, plan_id)
            ],
        }
    )


def report_injury(config: Config, payload: Any, *, as_of: date) -> dict[str, Any]:
    """Record what the athlete reported and return the constraint it produces.

    Returning the constraint immediately is the point: reporting a niggle should
    show what the plan will now refuse to prescribe, not just acknowledge the form.
    """
    row = payload.model_dump(exclude_none=True)
    row["date"] = (payload.date or as_of).isoformat()
    store.report_injury(config, row)
    return injury_status(config, plan_id=payload.plan_id, as_of=payload.date or as_of)
