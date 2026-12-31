"""Workout library — concrete prescriptions from VDOT (run/trail) or FTP (bike) (AHP L4)."""
from __future__ import annotations

from opentrainer.analysis import metrics

WORKOUT_TYPES_BY_ABILITY: dict[str, list[str]] = {
    "aerobic_endurance": ["long", "easy"],
    "threshold": ["tempo", "cruise"],
    "vo2max": ["vo2"],
    "anaerobic": ["reps"],
    "neuromuscular": ["reps"],
    "durability": ["long"],
}
# Intensity factor per type → rough TSS-equivalent load = IF^2 * hours * 100.
_IF = {"recovery": 0.50, "easy": 0.60, "long": 0.65, "marathon_pace": 0.80,
       "tempo": 0.88, "cruise": 0.90, "vo2": 1.00, "reps": 1.05, "rest": 0.0,
       "endurance": 0.65, "sweetspot": 0.91, "threshold": 0.98, "climb": 1.00}

# Bike target as a fraction of FTP.
_BIKE_PCT = {"recovery": 0.50, "easy": 0.65, "endurance": 0.70, "long": 0.70,
             "sweetspot": 0.91, "threshold": 1.00, "vo2": 1.15, "reps": 1.40, "rest": 0.0}

# Trail climb budget (metres of ascent per hour) by workout type.
_TRAIL_VERT_M_PER_H = {"recovery": 150, "easy": 250, "long": 500, "tempo": 350,
                       "vo2": 600, "climb": 900, "reps": 600, "rest": 0}

# Quality sessions that earn an explicit warm-up + cool-down (carved out of the
# slot before the interval set is sized). Easy/long/recovery rides are their own WU.
_QUALITY_WITH_WU = {"tempo", "cruise", "vo2", "reps", "sweetspot", "threshold", "climb"}
_WU_MIN, _CD_MIN = 15.0, 10.0   # nominal warm-up / cool-down minutes

# Minimum session length per type (seconds): no junk-short sessions. A real easy
# run is ≥30 min; a quality session needs room for WU + a worthwhile main set + CD.
MIN_DURATION_S: dict[str, float] = {
    "recovery": 20 * 60, "easy": 30 * 60, "long": 50 * 60, "marathon_pace": 40 * 60,
    "endurance": 40 * 60, "tempo": 35 * 60, "cruise": 40 * 60, "vo2": 35 * 60,
    "reps": 30 * 60, "sweetspot": 40 * 60, "threshold": 40 * 60, "climb": 40 * 60,
    "rest": 0.0,
}


def min_duration_s(workout_type: str) -> float:
    """Floor duration (s) for a type — sessions below this are junk; default 30 min."""
    return MIN_DURATION_S.get(workout_type, 30 * 60)


def _warmup_cooldown_min(total_min: float) -> tuple[float, float, float]:
    """Split a quality slot into (warm-up, main-set, cool-down) minutes.

    WU/CD shrink proportionally for short slots so the main set never goes negative.
    Integer minutes so display, reps, and reconstructed main-set length stay consistent.
    """
    wu = round(min(_WU_MIN, total_min * 0.3))
    cd = round(min(_CD_MIN, total_min * 0.2))
    main = max(1.0, total_min - wu - cd)
    return float(wu), float(cd), main


def total_for_main_min(main_min: float) -> float:
    """Invert `_warmup_cooldown_min`: slot length that yields `main_min` of main set.

    The time-driven scheduler sizes the MAIN SET from the intensity-distribution
    target, then has to ask how long the whole session must be to contain it.
    Below a 50-minute slot the bookends are proportional (30%/20%), so the main
    set is half the slot; above it they saturate at 15 + 10 minutes.
    """
    main = max(0.0, float(main_min))
    if main <= 0:
        return 0.0
    return main + _WU_MIN + _CD_MIN if main >= _WU_MIN + _CD_MIN else main * 2.0


def estimate_load(workout_type: str, target_duration_s: float) -> float:
    inten = _IF.get(workout_type, 0.60)
    return inten ** 2 * (target_duration_s / 3600.0) * 100.0


def _prescribe_run(workout_type: str, vdot: float, target_duration_s: float) -> dict:
    paces = metrics.daniels_paces(vdot)
    dur_min = target_duration_s / 60.0
    out: dict = {"type": workout_type, "target_duration_s": float(target_duration_s)}
    if workout_type in ("easy", "long", "recovery"):
        out |= {"pace_s_per_km": paces["E"], "structure": f"{dur_min:.0f} min @E"}
    elif workout_type == "marathon_pace":
        out |= {"pace_s_per_km": paces["M"], "structure": f"{dur_min:.0f} min @M"}
    elif workout_type in _QUALITY_WITH_WU:
        wu, cd, main = _warmup_cooldown_min(dur_min)
        out["warmup_min"], out["cooldown_min"] = wu, cd
        if workout_type == "tempo":
            out |= {"pace_s_per_km": paces["T"],
                    "structure": f"{wu:.0f}min WU + ~{main:.0f}min continuous @T + {cd:.0f}min CD"}
        elif workout_type == "cruise":
            reps = max(3, int(main // 6))
            out |= {"pace_s_per_km": paces["T"], "reps": reps,
                    "structure": f"{wu:.0f}min WU + {reps}x5 min @T / 60 s jog (5:1) "
                                 f"+ {cd:.0f}min CD"}
        elif workout_type == "vo2":
            reps = max(4, int(main // 5))
            out |= {"pace_s_per_km": paces["I"], "reps": reps,
                    "structure": f"{wu:.0f}min WU + {reps}x3-5 min @I (>=2 min) / equal jog "
                                 f"+ {cd:.0f}min CD"}
        else:  # reps
            reps = max(6, int(main // 2))
            out |= {"pace_s_per_km": paces["R"], "reps": reps,
                    "structure": f"{wu:.0f}min WU + {reps}x short @R / full recovery "
                                 f"+ {cd:.0f}min CD"}
    elif workout_type == "rest":
        out |= {"pace_s_per_km": float("nan"), "structure": "rest"}
    else:
        out |= {"pace_s_per_km": paces["E"], "structure": f"{dur_min:.0f} min @E"}
    out["target_load"] = estimate_load(workout_type, target_duration_s)
    return out


def _prescribe_bike(workout_type: str, ftp: float | None, target_duration_s: float) -> dict:
    ftp_v = float(ftp or 0.0)
    dur_min = target_duration_s / 60.0
    pct = _BIKE_PCT.get(workout_type, 0.65)
    watts = round(pct * ftp_v) if ftp_v > 0 and pct > 0 else None
    out: dict = {"type": workout_type, "target_duration_s": float(target_duration_s),
                 "target_watts": watts, "pct_ftp": pct}
    if workout_type in _QUALITY_WITH_WU:
        wu, cd, main = _warmup_cooldown_min(dur_min)
        out["warmup_min"], out["cooldown_min"] = wu, cd
        pctp = int(pct * 100)
        if workout_type in ("sweetspot", "threshold"):
            reps = max(2, int(main // 15))
            out["structure"] = f"{wu:.0f}min WU + {reps}x12-20 min @{pctp}% FTP + {cd:.0f}min CD"
        elif workout_type == "vo2":
            reps = max(4, int(main // 5))
            out |= {"reps": reps,
                    "structure": f"{wu:.0f}min WU + {reps}x3-5 min @{pctp}% FTP / equal easy "
                                 f"+ {cd:.0f}min CD"}
        else:  # reps
            reps = max(6, int(main // 2))
            out |= {"reps": reps,
                    "structure": f"{wu:.0f}min WU + {reps}x short hard / full recovery "
                                 f"+ {cd:.0f}min CD"}
    elif workout_type == "rest":
        out["structure"] = "rest"
    else:
        out["structure"] = f"{dur_min:.0f} min @{pct * 100:.0f}% FTP"
    out["target_load"] = estimate_load(workout_type, target_duration_s)
    return out


def _prescribe_trail(workout_type: str, vdot: float, target_duration_s: float) -> dict:
    paces = metrics.daniels_paces(vdot)
    dur_min = target_duration_s / 60.0
    out: dict = {"type": workout_type, "target_duration_s": float(target_duration_s)}
    if workout_type in ("easy", "long", "recovery"):
        out |= {"pace_s_per_km": paces["E"],
                "structure": f"{dur_min:.0f} min @E (trail, grade-adjusted)"}
    elif workout_type in _QUALITY_WITH_WU:
        wu, cd, main = _warmup_cooldown_min(dur_min)
        out["warmup_min"], out["cooldown_min"] = wu, cd
        if workout_type == "tempo":
            out |= {"pace_s_per_km": paces["T"],
                    "structure": f"{wu:.0f}min WU + ~{main:.0f}min @T (rolling terrain) "
                                 f"+ {cd:.0f}min CD"}
        elif workout_type in ("vo2", "climb"):
            reps = max(4, int(main // 5))
            out |= {"pace_s_per_km": paces["I"], "reps": reps,
                    "structure": f"{wu:.0f}min WU + {reps}x3-4 min uphill @I-effort / jog down "
                                 f"+ {cd:.0f}min CD"}
        else:  # reps
            reps = max(6, int(main // 2))
            out |= {"pace_s_per_km": paces["R"], "reps": reps,
                    "structure": f"{wu:.0f}min WU + {reps}x short hill strides + {cd:.0f}min CD"}
    elif workout_type == "rest":
        out |= {"pace_s_per_km": float("nan"), "structure": "rest"}
    else:
        out |= {"pace_s_per_km": paces["E"], "structure": f"{dur_min:.0f} min @E (trail)"}
    out["target_vert_m"] = round(
        _TRAIL_VERT_M_PER_H.get(workout_type, 250) * (target_duration_s / 3600.0))
    out["target_load"] = estimate_load(workout_type, target_duration_s)
    return out


def prescribe(workout_type: str, vdot: float | None = None, target_duration_s: float = 0.0,
              weekly_hours: float | None = None, *, sport: str = "running",
              ftp: float | None = None) -> dict:
    if sport == "cycling":
        return _prescribe_bike(workout_type, ftp, target_duration_s)
    if sport == "trail_running":
        return _prescribe_trail(workout_type, vdot if vdot is not None else 50.0, target_duration_s)
    return _prescribe_run(workout_type, vdot if vdot is not None else 50.0, target_duration_s)


def add_strides(prescription: dict, strides_min: float, reps: int = 6) -> dict:
    """Attach a short fast finisher to an easy or long session.

    A phase can owe less high-intensity time than a standalone session needs —
    5% of a 110-minute week is about five minutes. Dropping it (the old
    behaviour) loses work the athlete could easily do; strides at the end of an
    easy run are how that dose is actually delivered.
    """
    minutes = max(0.0, float(strides_min))
    if minutes <= 0:
        return prescription
    out = dict(prescription)
    out["strides_min"] = minutes
    out["strides_reps"] = reps
    seconds = round(minutes * 60.0 / reps)
    out["structure"] = f"{out.get('structure', '')} + {reps}x{seconds}s strides".strip(" +")
    return out


def duration_for_load(workout_type: str, target_load: float) -> float:
    """Seconds to accrue `target_load` at this type's intensity (inverse of estimate_load)."""
    inten = _IF.get(workout_type, 0.60)
    if inten <= 0 or target_load <= 0:
        return 0.0
    return target_load / (inten ** 2 * 100.0) * 3600.0
