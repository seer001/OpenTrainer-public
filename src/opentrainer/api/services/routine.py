"""Routine menu, adoption, and per-session completion (ADR-0013).

Kept out of `services/planning.py` because almost nothing here is about a plan:
there is no plan id, no phase, no adherence over a cycle. What the two share is
the athlete — the same fitness context, the same readiness, the same injury
report — so those helpers are imported rather than reimplemented.

The menu is a forecast and owns no rows. Adoption is the only write, and it is
per session: the athlete says "I am doing this today", and from then on there is
something an activity can be compared against.
"""

from __future__ import annotations

import dataclasses
import sqlite3
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast

import pandas as pd

from opentrainer.analysis import constants as C
from opentrainer.analysis import db
from opentrainer.analysis.planning import adapt, adherence, injury, record, schedule, state, store
from opentrainer.analysis.planning import load as planning_load
from opentrainer.analysis.planning import profile as planning_profile
from opentrainer.analysis.planning import routine as routine_core
from opentrainer.api.errors import ApiError
from opentrainer.api.services.planning import (
    MIN_AUTO_MATCH_CONFIDENCE,
    _clean_json_value,
    _confidence,
    _constraint_resource,
    _date_value,
    _injury_status,
    _optional_number,
    _parse_prescription,
    _planning_context,
    _readiness_resource,
    _safe_dict,
)
from opentrainer.config import Config

ROUTINE_ALGORITHM = "ahp-routine:v1"
MAX_HORIZON_DAYS = 28


def _activity_index(context: dict[str, Any]) -> dict[int, dict[str, Any]]:
    """Per-activity facts a session can be compared against.

    Load is the normalized TSS-equivalent the planner prescribes in, not raw
    TRIMP: comparing a prescription to an activity measured in another currency
    would make every completion figure wrong by a scale factor.
    """
    activities = context["activities"]
    if activities is None or activities.empty:
        return {}
    normalized = planning_load.normalized_daily_load(activities, context["trimp"])
    loads = (
        {int(row["activity_id"]): _optional_number(row["load"]) for _, row in normalized.iterrows()}
        if not normalized.empty
        else {}
    )
    index: dict[int, dict[str, Any]] = {}
    for row in activities.to_dict(orient="records"):
        activity_id = row.get("activity_id")
        if activity_id is None:
            continue
        day = row.get("local_date")
        index[int(activity_id)] = {
            "activity_id": int(activity_id),
            "date": _date_value(day) if day is not None else None,
            "sport": str(row.get("sport") or ""),
            "duration_s": _optional_number(row.get("duration_s")),
            "distance_m": _optional_number(row.get("distance_m")),
            "load": loads.get(int(activity_id)),
        }
    return index


def _session_resource(session: schedule.ScheduledSession) -> dict[str, Any]:
    return {
        "workout_id": None,
        "plan_id": None,
        "date": session.date,
        "sport": session.sport,
        "workout_type": session.workout_type,
        "prescription": _clean_json_value(session.prescription or {}),
        "target_load": _optional_number(session.target_load),
        "target_duration_s": _optional_number(session.target_duration_s),
        "status": "planned",
        "notes": None,
    }


def _adopted_resource(
    row: dict[str, Any], activities: dict[int, dict[str, Any]]
) -> dict[str, Any]:
    """One adopted session with the completion its activity implies."""
    day = _date_value(row["date"])
    target_load = _optional_number(row.get("target_load"))
    target_duration = _optional_number(row.get("target_duration_s"))
    activity_id = row.get("activity_id")
    activity = activities.get(int(activity_id)) if activity_id is not None else None
    suggested: dict[str, Any] | None = None
    if activity is None:
        suggested = _suggest_match(row, day, activities)
        if suggested is not None:
            activity = activities.get(int(suggested["activity_id"]))
    completion = record.session_completion(
        target_load=target_load,
        target_duration_s=target_duration,
        actual_load=activity.get("load") if activity else None,
        actual_duration_s=activity.get("duration_s") if activity else None,
    )
    return {
        "routine_workout_id": int(row["id"]),
        "date": day,
        "sport": str(row["sport"]),
        "workout_type": str(row["workout_type"]),
        "prescription": _clean_json_value(_parse_prescription(row.get("prescription_json"))),
        "target_load": target_load,
        "target_duration_s": target_duration,
        "adopted_at": str(row.get("adopted_at") or ""),
        "readiness_band": row.get("readiness_band"),
        "activity_id": activity["activity_id"] if activity else None,
        # An automatic suggestion is not the athlete's answer. Serving the two as
        # one would make a guess indistinguishable from a decision.
        "match_confirmed": bool(row.get("match_confirmed")),
        "match_confidence": suggested["confidence"] if suggested else None,
        "actual_load": activity.get("load") if activity else None,
        "actual_duration_s": activity.get("duration_s") if activity else None,
        **completion,
    }


def _suggest_match(
    row: dict[str, Any], day: date, activities: dict[int, dict[str, Any]]
) -> dict[str, Any] | None:
    """The same-day activity most likely to be this session, if any is likely."""
    if str(row.get("workout_type", "")).lower() == "rest":
        return None
    candidates = [
        activity
        for activity in activities.values()
        if activity["date"] == day
        and str(activity["sport"]).lower() == str(row["sport"]).lower()
    ]
    if not candidates:
        return None
    workout = {
        "workout_type": row["workout_type"],
        "sport": row["sport"],
        "target_load": row.get("target_load"),
        "target_duration_s": row.get("target_duration_s"),
    }
    best = max(candidates, key=lambda activity: _confidence(workout, activity))
    confidence = _confidence(workout, best)
    if confidence < MIN_AUTO_MATCH_CONFIDENCE:
        return None
    return {"activity_id": best["activity_id"], "confidence": confidence}


def _week_load(sessions: tuple[schedule.ScheduledSession, ...], as_of: date) -> float:
    start = routine_core.week_start_of(as_of)
    end = start + timedelta(days=7)
    return sum(s.target_load for s in sessions if start <= s.date < end)


def _build_menu(
    config: Config, *, as_of: date, days: int, sport: str | None
) -> dict[str, Any]:
    """Everything the menu endpoints need, computed once."""
    context = _planning_context(config, as_of=as_of)
    detected, shares, sport_weeks = routine_core.primary_sport(context["activities"], as_of)
    chosen = sport or detected
    if chosen not in routine_core.SPORTS:
        raise ApiError(
            "unsupported_routine_sport",
            "The routine can be scheduled for running, trail running, or cycling.",
            status_code=400,
            details={"sport": chosen},
        )
    members = routine_core.sport_members(chosen)
    profile = planning_profile.infer_profile(
        context["activities"], as_of, primary_sports=members
    )
    realized = routine_core.realized_weekly_minutes(context["activities"], as_of, members)
    anchor, anchor_source = routine_core.progression_anchor(realized, profile)

    # The verdict has to be known before the week can be built, so this state is
    # assembled without a prescription and the two prescription-dependent fields
    # are filled in afterwards rather than by building the state twice — each
    # build recomputes readiness for a fortnight.
    athlete_state = state.build_state(
        as_of,
        context["wellness"],
        context["hrv"],
        context["blended"],
        adherence.weekly_adherence([], context["activities"], context["trimp"], as_of),
        0.0,
        activities=context["activities"],
    )
    verdict = adapt.week_verdict(athlete_state)
    recovery_week = verdict.verdict == "recovery_week"
    constraint = injury.constrain(_injury_status(config, None, as_of))
    blocked = routine_core.growth_gates(
        blended=context["blended"],
        as_of=as_of,
        recovery_week=recovery_week,
        constraint=constraint,
        anchor_min=anchor,
        ceiling_min=profile.ceiling_weekly_min,
    )
    menu = routine_core.build_routine(
        as_of=as_of,
        profile=profile,
        sport=chosen,
        vdot=context["vdot"],
        ftp=context["ftp"],
        days=days,
        anchor_min=anchor,
        anchor_source=anchor_source,
        constraint=constraint,
        force_recovery=recovery_week,
        skip_scheduled_deload=routine_core.deload_already_taken(realized, anchor),
        growth_blocked=blocked,
    )

    # Now the routine has a prescription, so "on plan" means something: the week
    # it would have set is the thing realized load can be measured against.
    weekly = adherence.weekly_adherence(
        [
            {"date": session.date, "target_load": session.target_load}
            for session in menu.week_sessions
            if session.date <= as_of
        ],
        context["activities"],
        context["trimp"],
        as_of,
    )
    informed = dataclasses.replace(
        athlete_state,
        adherence_7d=_adherence_ratio(weekly, athlete_state.adherence_7d),
        ctl_vs_plan=_ctl_vs_plan(weekly),
    )
    adjustment = adapt.adapt_upcoming(
        None, list(menu.sessions), informed, days, constraint=constraint
    )
    revised = adapt.apply_adjustment(
        list(menu.sessions), adjustment, vdot=context["vdot"], ftp=context["ftp"]
    )
    return {
        "context": context,
        "menu": menu,
        "sessions": revised,
        "state": informed,
        "verdict": verdict,
        "adjustment": adjustment,
        "constraint": constraint,
        "profile": profile,
        "sport_shares": shares,
        "sport_source": "requested" if sport else "detected",
        "sport_window_weeks": sport_weeks,
    }


def _ctl_vs_plan(weekly: pd.DataFrame) -> float:
    """Realized load against what the routine itself asked for this week.

    With no plan there is nothing to be ahead of, and `build_state` reports 0.0.
    The routine does prescribe a week, so once it exists the comparison is real —
    and it is what lets a well-recovered athlete who is training more than the
    routine asked earn the progression bump.
    """
    if weekly.empty:
        return 0.0
    ratios = weekly["ratio"].dropna()
    return float(ratios.iloc[-1]) - 1.0 if not ratios.empty else 0.0


def _adherence_ratio(weekly: pd.DataFrame, fallback: float) -> float:
    if weekly.empty:
        return fallback
    ratios = weekly["ratio"].dropna()
    return float(ratios.iloc[-1]) if not ratios.empty else fallback


def _state_resource(athlete_state: adapt.AthleteState) -> dict[str, Any]:
    return {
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


def routine_menu(
    config: Config, *, as_of: date, days: int = 14, sport: str | None = None
) -> dict[str, Any]:
    built = _build_menu(config, as_of=as_of, days=days, sport=sport)
    menu: routine_core.RoutineMenu = built["menu"]
    activities = _activity_index(built["context"])
    adopted = {
        _date_value(row["date"]): row
        for row in store.load_routine_workouts(
            config, start=as_of, end=as_of + timedelta(days=days)
        )
    }
    items = []
    for session in built["sessions"]:
        item = _session_resource(session)
        row = adopted.get(session.date)
        item["adopted"] = row is not None
        item["routine_workout_id"] = int(row["id"]) if row is not None else None
        item["completion"] = (
            _adopted_resource(row, activities)["completion"] if row is not None else None
        )
        items.append(item)
    unknown = built["state"].readiness_band == "unknown"
    return _safe_dict(
        {
            "as_of": as_of,
            "days": days,
            "sport": menu.sport,
            "sport_source": built["sport_source"],
            "sport_shares": built["sport_shares"],
            "sport_window_weeks": built["sport_window_weeks"],
            "philosophy_id": menu.philosophy_id,
            "algorithm": ROUTINE_ALGORITHM,
            "progression": {
                "anchor_min": menu.anchor_min,
                "anchor_source": menu.anchor_source,
                "growth_cap": C.WEEKLY_VOLUME_GROWTH_CAP,
                "growth_blocked": list(menu.growth_blocked),
                "week_kind": menu.weeks[0].week_kind if menu.weeks else None,
                "progression_step": (
                    menu.weeks[0].progression_step if menu.weeks else None
                ),
                "baseline_weekly_min": built["profile"].baseline_weekly_min,
                "ceiling_weekly_min": built["profile"].ceiling_weekly_min,
                "profile_source": built["profile"].source,
            },
            "weeks": [dataclasses.asdict(week) for week in menu.weeks],
            "distribution": menu.distribution,
            "distribution_target": menu.distribution_target,
            "warnings": list(menu.warnings),
            "items": items,
            "readiness": _readiness_resource(built["context"], as_of=as_of),
            "athlete_state": _state_resource(built["state"]),
            "adaptation": {
                "state": "missing" if unknown else "current",
                "reason": "insufficient_current_recovery_data" if unknown else None,
                "rationale": built["adjustment"].rationale,
                "week": dataclasses.asdict(built["adjustment"].week),
                "evidence_ids": list(built["adjustment"].evidence_ids),
            },
            "injury": _constraint_resource(built["constraint"]),
        }
    )


def adopt_routine_session(
    config: Config, day: date, *, as_of: date, days: int = 14
) -> dict[str, Any]:
    """Commit to one day of the routine.

    The prescription is recomputed here rather than accepted from the caller: the
    stored session has to be the one the engine would produce for that date, or
    the completion it is later compared against measures nothing.
    """
    if day < as_of:
        raise ApiError(
            "routine_date_in_the_past",
            "A routine session can only be adopted from today onwards.",
            status_code=400,
            details={"date": day.isoformat(), "as_of": as_of.isoformat()},
        )
    if day >= as_of + timedelta(days=days):
        raise ApiError(
            "routine_date_outside_horizon",
            "That date is beyond the routine horizon.",
            status_code=400,
            details={"date": day.isoformat(), "days": days},
        )
    built = _build_menu(config, as_of=as_of, days=days, sport=None)
    session = next((s for s in built["sessions"] if s.date == day), None)
    if session is None:
        raise ApiError(
            "routine_session_not_found",
            "The routine has no session on that date.",
            status_code=404,
            details={"date": day.isoformat()},
        )
    if session.workout_type == "rest":
        raise ApiError(
            "routine_rest_cannot_be_adopted",
            "A rest day is not a session to adopt.",
            status_code=400,
            details={"date": day.isoformat()},
        )
    routine_id = store.adopt_routine_workout(
        config,
        {
            "date": day.isoformat(),
            "sport": session.sport,
            "workout_type": session.workout_type,
            "prescription": session.prescription,
            "target_load": session.target_load,
            "target_duration_s": session.target_duration_s,
            "readiness_band": built["state"].readiness_band,
        },
    )
    stored = store.routine_workout(config, routine_id)
    assert stored is not None
    return _safe_dict(_adopted_resource(stored, _activity_index(built["context"])))


def drop_routine_session(config: Config, routine_id: int) -> dict[str, Any]:
    if not store.delete_routine_workout(config, routine_id):
        raise _not_found(routine_id)
    return _safe_dict({"routine_workout_id": routine_id, "deleted": True})


def _not_found(routine_id: int) -> ApiError:
    return ApiError(
        "routine_session_not_found",
        "Adopted routine session was not found.",
        status_code=404,
        details={"routine_workout_id": routine_id},
    )


def match_routine_session(
    config: Config, routine_id: int, activity_id: int | None, confirmed: bool
) -> dict[str, Any]:
    """Link the activity that realized an adopted session, or unlink it."""
    row = store.routine_workout(config, routine_id)
    if row is None:
        raise _not_found(routine_id)
    if not confirmed:
        store.set_routine_match(config, routine_id, None)
        return _routine_detail(config, routine_id)
    if activity_id is None:
        raise ApiError(
            "activity_required",
            "A confirmed routine match must include an activity.",
            status_code=400,
        )
    with db.connect(config) as conn:
        conn.row_factory = sqlite3.Row
        activity = conn.execute(
            "SELECT id, start_time, sport FROM activities WHERE id = ?", (activity_id,)
        ).fetchone()
    if activity is None:
        raise ApiError("activity_not_found", "Activity was not found.", status_code=404)
    if str(row["workout_type"]).lower() == "rest":
        raise ApiError(
            "routine_rest_cannot_match",
            "A rest day cannot be matched to an activity.",
            status_code=400,
            details={"routine_workout_id": routine_id},
        )
    activity_day = _activity_local_date(str(activity["start_time"]))
    if activity_day != str(row["date"]):
        raise ApiError(
            "routine_match_date_mismatch",
            "The activity date does not match the adopted session's date.",
            status_code=400,
            details={"session_date": row["date"], "activity_date": activity_day},
        )
    if str(activity["sport"]).lower() != str(row["sport"]).lower():
        raise ApiError(
            "routine_match_sport_mismatch",
            "The activity sport does not match the adopted session's sport.",
            status_code=400,
            details={"session_sport": row["sport"], "activity_sport": activity["sport"]},
        )
    store.set_routine_match(config, routine_id, int(activity_id))
    return _routine_detail(config, routine_id)


def _activity_local_date(value: str) -> str:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    local = datetime.now().astimezone().tzinfo
    assert local is not None
    return parsed.astimezone(local).date().isoformat()


def _routine_detail(config: Config, routine_id: int) -> dict[str, Any]:
    row = store.routine_workout(config, routine_id)
    if row is None:
        raise _not_found(routine_id)
    context = _planning_context(config, as_of=_date_value(row["date"]))
    return _safe_dict(_adopted_resource(row, _activity_index(context)))


def routine_history(
    config: Config, *, before: date | None = None, limit: int = 30, as_of: date
) -> dict[str, Any]:
    """Adopted sessions, newest first, each with its completion.

    Unbounded by default. Filtering to dates already past hid a session the
    athlete had just adopted for tomorrow — the menu said "adopted" while the
    record of adoptions said none had ever happened.
    """
    rows = store.load_routine_workouts(config, end=before, limit=limit)
    context = _planning_context(config, as_of=as_of)
    activities = _activity_index(context)
    items = [_adopted_resource(row, activities) for row in rows]
    done = [item["completion"] for item in items if item["completion"] is not None]
    return _safe_dict(
        {
            "before": before,
            "limit": limit,
            "items": items,
            "matched": sum(1 for item in items if item["activity_id"] is not None),
            "median_completion": (
                float(cast(Any, pd.Series(done).median())) if done else None
            ),
        }
    )
