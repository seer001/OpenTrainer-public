"""Goal-time / goal-power feasibility & confidence (AHP)."""
from __future__ import annotations

from dataclasses import dataclass

from opentrainer.analysis import metrics

# Event → nominal race distance (m). Trail distances are nominal (times vary with vert).
EVENT_DISTANCE_M = {"3k": 3000.0, "5k": 5000.0, "10k": 10000.0, "hm": 21097.5,
                    "marathon": 42195.0, "trail_short": 12000.0, "trail_long": 30000.0}
# Conservative trained-athlete improvement budgets (documented seeds; tunable).
VDOT_GAIN_PER_WEEK = 0.15          # ~0.6 VDOT / 4 weeks of focused training
FTP_GAIN_FRAC_PER_WEEK = 0.008     # ~0.8% FTP / week
LONG_RIDE_GROWTH_PER_WEEK = 0.07   # ~7% / week safe extension of the longest ride

# Per-event goal framing. `goal_kind` picks the feasibility model + input units;
# running/trail goals are finish-TIME over a fixed distance, but cycling goals are
# NOT (a bike "10k PR" makes no sense) — power for FTP/crit, W/kg for a hill climb,
# distance-completion for a gran fondo. `label` is the human-readable event name.
EVENT_META: dict[tuple[str, str], dict[str, str]] = {
    ("road_run", "3k"):        {"label": "3 km — target time", "goal_kind": "time"},
    ("road_run", "5k"):        {"label": "5 km — target time", "goal_kind": "time"},
    ("road_run", "10k"):       {"label": "10 km — target time", "goal_kind": "time"},
    ("road_run", "hm"):        {"label": "Half marathon — target time", "goal_kind": "time"},
    ("road_run", "marathon"):  {"label": "Marathon — target time", "goal_kind": "time"},
    ("trail", "trail_short"):  {"label": "Trail short (~12 km) — target time", "goal_kind": "time"},
    ("trail", "trail_long"):   {"label": "Trail long / ultra — target time", "goal_kind": "time"},
    ("cycling", "ftp"):        {"label": "FTP / time-trial — target power (W)",
                                "goal_kind": "power"},
    ("cycling", "long"):       {"label": "Gran fondo / endurance — target distance (km)",
                                "goal_kind": "distance"},
    ("cycling", "criterium"):  {"label": "Criterium / crit race — target power (W)",
                                "goal_kind": "power"},
    ("cycling", "climb"):      {"label": "Hill climb — target power-to-weight (W/kg)",
                                "goal_kind": "wkg"},
}
# UI input hint per goal kind.
GOAL_INPUT_HINT = {"time": "HH:MM:SS", "power": "watts e.g. 250",
                   "wkg": "W/kg e.g. 3.5", "distance": "km e.g. 160"}


def event_meta(discipline: str, event_type: str) -> dict[str, str]:
    """Goal framing for an event. Unknown → time (run/trail) or power (cycling)."""
    default = {"label": event_type,
               "goal_kind": "power" if discipline == "cycling" else "time"}
    return EVENT_META.get((discipline, event_type), default)

_NOTES = {
    "in_reach": "Goal is within current fitness — focus on specificity and durability.",
    "realistic": "Achievable with consistent training across the available weeks.",
    "ambitious": "Stretch goal — needs near-best improvement with little margin.",
    "unrealistic": "Gap exceeds realistic improvement in the time available; extend the "
                   "timeline or ease the target.",
}


@dataclass(frozen=True)
class GoalFeasibility:
    metric: str
    current: float
    required: float
    gap: float
    feasible_gain: float
    weeks: float
    confidence: float
    band: str
    predicted_now_s: float | None
    note: str


def _assess(metric, current, required, weeks, feasible_gain, predicted_now_s) -> GoalFeasibility:
    gap = required - current
    if gap <= 0:
        conf, band = 95.0, "in_reach"
    elif feasible_gain <= 0:
        conf, band = 5.0, "unrealistic"
    else:
        ratio = feasible_gain / gap
        conf = max(5.0, min(95.0, ratio * 65.0))
        band = "realistic" if ratio >= 1.0 else ("ambitious" if ratio >= 0.5 else "unrealistic")
    return GoalFeasibility(metric, float(current), float(required), float(gap),
                           float(feasible_gain), float(weeks), round(conf, 0), band,
                           predicted_now_s, _NOTES[band])


def feasibility_time(distance_m: float, goal_time_s: float, current_vdot: float, weeks: float,
                     gain_per_week: float = VDOT_GAIN_PER_WEEK) -> GoalFeasibility:
    required = metrics.vdot_from_race(distance_m, goal_time_s)
    feasible_gain = gain_per_week * max(0.0, weeks)
    predicted = metrics._predict_time_vdot(current_vdot, distance_m) if current_vdot > 0 else None
    return _assess("time", current_vdot, required, weeks, feasible_gain, predicted)


def feasibility_power(current_ftp: float, goal_ftp: float, weeks: float,
                      gain_frac: float = FTP_GAIN_FRAC_PER_WEEK) -> GoalFeasibility:
    feasible_gain = max(0.0, current_ftp) * gain_frac * max(0.0, weeks)
    return _assess("power", current_ftp, goal_ftp, weeks, feasible_gain, None)


def feasibility_wkg(current_ftp: float, weight_kg: float, goal_wkg: float, weeks: float,
                    gain_frac: float = FTP_GAIN_FRAC_PER_WEEK) -> GoalFeasibility:
    """Hill-climb goal in power-to-weight. Weight held constant; gain comes from FTP."""
    w = weight_kg if weight_kg > 0 else 70.0
    current_wkg = max(0.0, current_ftp) / w
    feasible_gain = current_wkg * gain_frac * max(0.0, weeks)
    return _assess("wkg", current_wkg, goal_wkg, weeks, feasible_gain, None)


def feasibility_endurance(current_km: float, goal_km: float, weeks: float,
                          growth_frac: float = LONG_RIDE_GROWTH_PER_WEEK) -> GoalFeasibility:
    """Gran-fondo / endurance goal: can the longest ride be extended to the distance?"""
    feasible_gain = max(0.0, current_km) * growth_frac * max(0.0, weeks)
    return _assess("distance", current_km, goal_km, weeks, feasible_gain, None)
