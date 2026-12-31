"""Static analytics constants: sport groupings, race distances, TRIMP coefficients."""

from __future__ import annotations

from dataclasses import dataclass

# Calculation provenance identifiers. Each versioned calculation is switched
# deliberately by its phase and remains auditable through this registry.
TRIMP_ALGORITHM_VERSION = "trimp:v2-stream"
MONOTONY_ALGORITHM_VERSION = "monotony:v2-runalyze-2025"
VO2_SHAPE_ALGORITHM_VERSION = "vo2shape:v2-mean30"
MARATHON_SHAPE_ALGORITHM_VERSION = "marathon-shape:v2-public-proxy"
RECOVERY_ALGORITHM_VERSION = "recovery:v2-multicomponent"
DAILY_BUNDLE_ALGORITHM_VERSION = "daily-bundle:v2"
RUNNING_FORM_ALGORITHM_VERSION = "running-form:v1-roll10"
THRESHOLDS_ALGORITHM_VERSION = "thresholds:v1-source-precedence"
CYCLING_ALGORITHM_VERSION = "cycling:v1-ftp-precedence"
ACTIVITY_INTENSITY_ALGORITHM_VERSION = "activity-intensity:v2-coverage-gated-ratios"
RUN_WALK_CLASSIFIER_VERSION = "run-walk:v2-cadence-provenance"
CURRENT_ALGORITHM_VERSION = DAILY_BUNDLE_ALGORITHM_VERSION
ALGORITHM_VERSIONS: dict[str, str] = {
    "trimp": TRIMP_ALGORITHM_VERSION,
    "monotony": MONOTONY_ALGORITHM_VERSION,
    "vo2shape": VO2_SHAPE_ALGORITHM_VERSION,
    "marathon_shape": MARATHON_SHAPE_ALGORITHM_VERSION,
    "recovery": RECOVERY_ALGORITHM_VERSION,
    "daily_bundle": DAILY_BUNDLE_ALGORITHM_VERSION,
    "running_form": RUNNING_FORM_ALGORITHM_VERSION,
    "thresholds": THRESHOLDS_ALGORITHM_VERSION,
    "cycling": CYCLING_ALGORITHM_VERSION,
    "activity_intensity": ACTIVITY_INTENSITY_ALGORITHM_VERSION,
    "run_walk": RUN_WALK_CLASSIFIER_VERSION,
}

# Sports treated as "running" for run-specific metrics (form, pace PBs, aerobic eff).
RUN_SPORTS: frozenset[str] = frozenset(
    {"running", "trail_running", "track_running", "treadmill_running"}
)

# --- Sport-group classification ------------------------------------------------
# Analysis-layer opinion over raw Garmin typeKeys (activities.sport is the
# untouched source of truth). Unmapped typeKeys fall into OTHER_GROUP; the
# doctor scan flags typeKeys absent from groups ∪ KNOWN_OTHER_SPORTS so new
# Garmin types get triaged instead of silently vanishing into "other".
CYCLE_SPORTS: frozenset[str] = frozenset(
    {"cycling", "road_biking", "indoor_cycling", "virtual_ride"}
)
HIKE_SPORTS: frozenset[str] = frozenset({"hiking", "walking"})
# Trail pace is not comparable to road pace: pace-based analyses (Daniels
# VO2max, PBs, pace trends) take PACE_SPORTS, with trail entering only via
# grade-adjusted pace where available.
TRAIL_SPORTS: frozenset[str] = frozenset({"trail_running"})
PACE_SPORTS: frozenset[str] = RUN_SPORTS - TRAIL_SPORTS

SPORT_GROUPS: dict[str, frozenset[str]] = {
    "run": RUN_SPORTS,
    "cycle": CYCLE_SPORTS,
    "hike": HIKE_SPORTS,
}
OTHER_GROUP = "other"
GROUP_ORDER: tuple[str, ...] = ("run", "cycle", "hike", OTHER_GROUP)

# Observed typeKeys deliberately ungrouped: they count toward total-body load
# but get no sport-specific analysis.
KNOWN_OTHER_SPORTS: frozenset[str] = frozenset(
    {
        "assistance",
        "basketball",
        "breathwork",
        "indoor_cardio",
        "multi_sport",
        "open_water_swimming",
        "other",
        "strength_training",
        "yoga",
    }
)

_SPORT_TO_GROUP: dict[str, str] = {
    sport: group for group, members in SPORT_GROUPS.items() for sport in members
}


def sport_group(sport: str | None) -> str:
    """Group key for a raw Garmin sport typeKey; unknown/None → OTHER_GROUP."""
    return _SPORT_TO_GROUP.get(sport, OTHER_GROUP) if sport is not None else OTHER_GROUP


# Banister TRIMP gender coefficients: (k, b).
TRIMP_COEFF: dict[str, tuple[float, float]] = {
    "male": (0.64, 1.92),
    "female": (0.86, 1.67),
}
DEFAULT_GENDER = "male"

# EWMA time constants (days) for training load.
CTL_DAYS = 42
ATL_DAYS = 7
MONOTONY_WINDOW = 7
MONOTONY_STRAIN_SCALE = 0.5

# Riegel race-time scaling exponent: T2 = T1 * (D2/D1)^RIEGEL_EXPONENT.
RIEGEL_EXPONENT = 1.06

# --- Daniels/Gilbert VO2 model: VO2(v) = A + B*v + C*v^2, v in m/min -----------
DANIELS_A = -4.60
DANIELS_B = 0.182258
DANIELS_C = 0.000104
# %VO2max sustained as a function of race duration t (min):
#   pct(t) = 0.8 + P1*exp(D1*t) + P2*exp(D2*t)
DANIELS_PCT_BASE = 0.8
DANIELS_PCT_P1, DANIELS_PCT_D1 = 0.1894393, -0.012778
DANIELS_PCT_P2, DANIELS_PCT_D2 = 0.2989558, -0.1932605
# Training-zone intensities as fraction of VDOT (%VO2max).
DANIELS_ZONE_PCT = {"E": 0.70, "M": 0.84, "T": 0.88, "I": 0.97, "R": 1.05}
# Floor for the HRR -> %VO2max mapping in effective VO2max.
VO2MAX_PCT_MIN = 0.5

# --- Cameron race-prediction coefficients: a(d) = CA + CB*d + CC*d^CE ----------
CAMERON_A = 13.49681
CAMERON_B = -0.000030363
CAMERON_C = 835.7114
CAMERON_E = -0.7905

# --- Marathon shape / basic endurance -----------------------------------------
BASIC_ENDURANCE_EXP = 1.23  # basic_endurance(d_km) = d_km**1.23 (10k≈17, HM≈42.5, M≈100)
MARATHON_SHAPE_WEEKS = 26
MARATHON_LONG_RUN_WEEKS = 10
MARATHON_MILEAGE_WEIGHT = 2 / 3
MARATHON_TARGET_DISTANCE_KM = 42.195
MARATHON_LONG_RUN_TARGET_FRACTION = 0.75
MARATHON_LONG_RUN_QUALIFY_FRACTION = 0.50

# --- A:C ratio bands (lo, hi, label) ------------------------------------------
AC_BANDS = (
    (0.0, 0.8, "detraining"),
    (0.8, 1.3, "optimal"),
    (1.3, 1.5, "caution"),
    (1.5, 99.0, "high_risk"),
)

# Non-medical workload labels for the v2 UI/API. A:C is descriptive, not an
# injury prediction.
AC_WORKLOAD_BANDS = (
    (0.0, 0.8, "low_load"),
    (0.8, 1.3, "balanced"),
    (1.3, 1.5, "elevated_load"),
    (1.5, 99.0, "high_load"),
)

# --- Easy-TRIMP EWMA lambdas (distinct from CTL/ATL tau of 42/7) ---------------
EASY_TRIMP_LAMBDA_A = 2 / 8
EASY_TRIMP_LAMBDA_C = 2 / 43

# --- Recovery-status composite ------------------------------------------------
RECOVERY_WEIGHTS = {"rhr": 0.25, "hrv": 0.30, "sleep": 0.25, "atl": 0.20}
RECOVERY_GREEN, RECOVERY_YELLOW = 66.0, 40.0

# --- TSB interpretation bands (lo, hi, label) ----------------------------------
TSB_BANDS = (
    (-999.0, -30.0, "high_fatigue"),
    (-30.0, -10.0, "productive"),
    (-10.0, 10.0, "neutral"),
    (10.0, 999.0, "fresh"),
)


def band_for(value: float | None, bands: tuple[tuple[float, float, str], ...]) -> str | None:
    """The label whose half-open range `[lo, hi)` contains `value`.

    Returns None for a missing value rather than guessing a band, so a metric
    that could not be computed does not arrive on screen labelled "neutral".
    The final band is closed at the top so the maximum still lands somewhere.
    """
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    for index, (low, high, label) in enumerate(bands):
        last = index == len(bands) - 1
        if low <= number < high or (last and number >= low):
            return label
    return None


# --- Weekly report --------------------------------------------------------------
RAMP_WARN_PCT = 10.0  # week-over-week TRIMP increase considered risky
RAMP_WARN_WEEKS = 2  # consecutive weeks above RAMP_WARN_PCT to flag
# Net change (ml/kg/min) below which a VO2max trend reads as flat; absorbs the
# staircase Garmin's quantized values produce.
VO2MAX_DEADBAND = 0.5
SLEEP_NEED_MIN_S = 6.5 * 3600
SLEEP_NEED_MAX_S = 9.0 * 3600
SLEEP_DEBT_WINDOW_DAYS = 14

# --- HR zone derivation ----------------------------------------------------------
# Upper bounds of Z1..Z4 as % of LTHR (Z5 open-ended) — Friel running LTHR zones.
HR_ZONE_PCT_LTHR = (0.85, 0.89, 0.94, 0.99)
# Friel bike zones — cycling LTHR sits below running LTHR and the bands differ;
# reusing the run bands would systematically inflate cycling intensity.
HR_ZONE_PCT_LTHR_CYCLING = (0.81, 0.89, 0.93, 0.99)
# Fallback: upper bounds of Z1..Z4 as % of max HR.
HR_ZONE_PCT_MAX = (0.60, 0.70, 0.80, 0.90)

# --- Activity-intensity v1 -----------------------------------------------------
# These values are product-locked scientific defaults. They live in Analysis
# Core so API and React consumers cannot silently drift into different zones.
ACTIVITY_INTENSITY_MAX_GAP_S = 3.0
ACTIVITY_INTENSITY_LTHR_MAX_AGE_DAYS = 180
ACTIVITY_INTENSITY_LT_PACE_MAX_AGE_DAYS = 180
ACTIVITY_INTENSITY_RUN_POWER_MAX_AGE_DAYS = 180
ACTIVITY_INTENSITY_VDOT_MAX_AGE_DAYS = 365
ACTIVITY_INTENSITY_CYCLING_FTP_MAX_AGE_DAYS = 42
ACTIVITY_INTENSITY_PARTIAL_COVERAGE = 0.70

# Threshold-pace ratios are ordered from the fastest Z5 boundary toward Z1.
RUN_PACE_ZONE_RATIOS = (0.99, 1.06, 1.14, 1.29)
RUN_POWER_ZONE_RATIOS = (0.80, 0.90, 1.00, 1.15)
CYCLING_FTP_ZONE_RATIOS = (0.55, 0.75, 0.90, 1.05, 1.20)

CADENCE_WALK_MAX_SPM = 129.0
CADENCE_LOW_RUN_MAX_SPM = 159.0
CADENCE_MIDDLE_RUN_MAX_SPM = 179.0
RUN_WALK_MEDIAN_WINDOW_S = 5.0
RUN_WALK_CONFIRM_S = 5.0
RUN_WALK_GUARD_MAX_S = 10.0
RUN_WALK_RUN_CADENCE_SPM = 135.0
RUN_WALK_WALK_CADENCE_SPM = 125.0
RUN_WALK_RUN_PACE_S_PER_KM = 480.0
RUN_WALK_WALK_PACE_S_PER_KM = 540.0
RUN_WALK_STOP_CADENCE_SPM = 1.0
RUN_WALK_STOP_PACE_S_PER_KM = 1800.0
RUN_WALK_SPORTS: frozenset[str] = RUN_SPORTS | frozenset({"hiking", "walking"})

# Horizontal running energy cost (J/kg/m) for calculated running power.
RUN_ENERGY_COST = 0.98

# Fallback max/resting HR when neither config nor data provide one.
FALLBACK_MAX_HR = 190
FALLBACK_RESTING_HR = 50


@dataclass(frozen=True)
class RaceDistance:
    key: str  # "5k", "10k", "HM", "M"
    label: str
    meters: float
    tolerance_pct: float  # bucket half-width for PB binning


STANDARD_DISTANCES: tuple[RaceDistance, ...] = (
    RaceDistance("5k", "5 km", 5_000.0, 3.0),
    RaceDistance("10k", "10 km", 10_000.0, 3.0),
    RaceDistance("HM", "Half Marathon", 21_097.5, 2.5),
    RaceDistance("M", "Marathon", 42_195.0, 2.0),
)

DISTANCE_BY_KEY: dict[str, RaceDistance] = {d.key: d for d in STANDARD_DISTANCES}

# Extended PB distances for the records table.
EXTENDED_DISTANCES: tuple[RaceDistance, ...] = (
    RaceDistance("1k", "1 km", 1_000.0, 2.0),
    RaceDistance("3k", "3 km", 3_000.0, 2.5),
    RaceDistance("5k", "5 km", 5_000.0, 3.0),
    RaceDistance("10k", "10 km", 10_000.0, 3.0),
    RaceDistance("15k", "15 km", 15_000.0, 2.5),
    RaceDistance("HM", "Half Marathon", 21_097.5, 2.5),
    RaceDistance("M", "Marathon", 42_195.0, 2.0),
)
EXTENDED_DISTANCE_BY_KEY: dict[str, RaceDistance] = {d.key: d for d in EXTENDED_DISTANCES}

# --- Training planning (Adaptive Hybrid Periodization) -------------------------
# Physiological abilities a plan can target. Order is canonical for profiles.
ABILITIES: tuple[str, ...] = (
    "aerobic_endurance",
    "threshold",
    "vo2max",
    "anaerobic",
    "neuromuscular",
    "durability",
)


# Event -> demand profile (weights over ABILITIES, sum 1.0). SEED priors, editable;
# distances are a continuum (Kiely 2012), so these are soft, not energy-system labels.
# Keyed by (discipline, event_type); "_default" is the fallback for an unknown event.
def _prof(ae, thr, vo2, ana, nm, dur) -> dict[str, float]:
    return {
        "aerobic_endurance": ae,
        "threshold": thr,
        "vo2max": vo2,
        "anaerobic": ana,
        "neuromuscular": nm,
        "durability": dur,
    }


DEMAND_PROFILES: dict[tuple[str, str], dict[str, float]] = {
    ("road_run", "3k"): _prof(0.10, 0.20, 0.35, 0.20, 0.15, 0.00),
    ("road_run", "5k"): _prof(0.15, 0.25, 0.35, 0.10, 0.15, 0.00),
    ("road_run", "10k"): _prof(0.25, 0.30, 0.25, 0.05, 0.10, 0.05),
    ("road_run", "hm"): _prof(0.35, 0.35, 0.10, 0.00, 0.05, 0.15),
    ("road_run", "marathon"): _prof(0.45, 0.30, 0.05, 0.00, 0.05, 0.15),
    ("road_run", "_default"): _prof(0.30, 0.30, 0.20, 0.05, 0.10, 0.05),
    ("trail", "trail_short"): _prof(0.20, 0.25, 0.25, 0.05, 0.10, 0.15),
    ("trail", "trail_long"): _prof(0.40, 0.20, 0.05, 0.00, 0.05, 0.30),
    ("trail", "_default"): _prof(0.35, 0.20, 0.10, 0.00, 0.05, 0.30),
    ("cycling", "ftp"): _prof(0.25, 0.45, 0.20, 0.05, 0.00, 0.05),
    ("cycling", "long"): _prof(0.55, 0.25, 0.05, 0.00, 0.00, 0.15),
    ("cycling", "criterium"): _prof(0.15, 0.20, 0.30, 0.30, 0.05, 0.00),
    ("cycling", "climb"): _prof(0.30, 0.40, 0.20, 0.05, 0.00, 0.05),
    ("cycling", "_default"): _prof(0.30, 0.35, 0.20, 0.05, 0.00, 0.10),
}

# Issurin (2010) residual training effect durations (days), SEED values; tunable.
# vo2max not listed by Issurin — interpolated between anaerobic and aerobic.
RESIDUAL_DAYS: dict[str, int] = {
    "aerobic_endurance": 30,
    "threshold": 21,
    "vo2max": 18,
    "anaerobic": 18,
    "neuromuscular": 5,
    "durability": 30,
}

# Load governor (replaces ACWR as a guardrail; see spec L5).
CTL_RAMP_CAP_PCT = 1.5  # percentage-points: flag if CTL grows >1.5% week-over-week
TSB_FLOOR = -30.0  # don't bury form below this outside a planned overload block
MONOTONY_CAP = 0.67  # v2 mean/(std+mean), bounded [0,1]; ≈ Foster 2.0 legacy scale
# This app's CTL is TRIMP-scaled (~500), NOT TrainingPeaks TSS-scaled (30-120). The cap is a
# PERCENTAGE so it stays scale-correct; do not import absolute "5-8 TSS/wk" heuristics.
TRIMP_TO_TSS_SCALE = 1.0  # ~1h moderate TRIMP ≈ ~1h threshold TSS ≈ 100. SEED, tunable.

# Daily readiness composite (spec L6).
READINESS_SWC_K = 0.5  # smallest worthwhile change = K * baseline SD
READINESS_BASELINE_DAYS = 28
READINESS_HRV_ROLL = 7  # rolling-mean window for the HRV signal

# Seeds for the M2 generator (defined now so the schema/constants are stable).
TAPER_TSB_RANGE = (5.0, 25.0)  # race-day TSB target band
PHASE_MIN_WEEKS: dict[str, int] = {  # minimum protected base weeks by event
    "3k": 8,
    "5k": 8,
    "10k": 8,
    "hm": 10,
    "marathon": 12,
    "trail_short": 8,
    "trail_long": 12,
    "ftp": 8,
    "long": 10,
    "criterium": 8,
    "climb": 10,
}
TID_PHASE_TARGETS: dict[str, dict[str, float]] = {  # time-in-zone targets (3-zone) per phase
    "base": {"z1": 0.80, "z2": 0.15, "z3": 0.05},
    "build": {"z1": 0.80, "z2": 0.10, "z3": 0.10},
    "peak": {"z1": 0.80, "z2": 0.05, "z3": 0.15},
    "taper": {"z1": 0.80, "z2": 0.05, "z3": 0.15},  # cut volume, hold intensity
}

# --- ADR-0012: time-driven scheduling ------------------------------------------
# Trainable-time profile inference. The lookback is short enough to track a
# change in life circumstances and long enough that one quiet week does not
# rewrite the athlete's whole week shape.
PROFILE_LOOKBACK_WEEKS = 12
PROFILE_FREQUENCY_THRESHOLD = 0.35  # train here in >=35% of observed weeks to count
PROFILE_SESSION_FLOOR_MIN = 20.0  # never call anything shorter than this a session
PROFILE_SESSION_FLOOR_MAX = 45.0  # never let an inferred floor exceed this
PROFILE_DEFAULT_DAYS: tuple[tuple[int, float], ...] = (  # (weekday, minutes), Mon=0
    (1, 45.0),
    (2, 45.0),
    (3, 45.0),
    (4, 45.0),
    (5, 75.0),
)
PROFILE_DEFAULT_LONG_DAY = 5  # Saturday
PROFILE_DEFAULT_BASELINE_MIN = 180.0

# Intensity distribution is now an acceptance condition, not a label. A week may
# sit this far from its phase target in any zone before it is reported as missed.
DISTRIBUTION_TOLERANCE = 0.05

# Weekly volume growth. Distinct from CTL_RAMP_CAP_PCT, which governs realized
# CTL; this bounds what the plan is allowed to ASK for week over week.
WEEKLY_VOLUME_GROWTH_CAP = 1.08

# Deload is a policy, not a multiplier: drop the quality work and trim the long
# session. Scaling total load instead let the per-session duration floors inflate
# the week straight back to full size (ADR-0012).
DELOAD_EVERY_N_WEEKS = 4
DELOAD_LONG_SCALE = 0.7

# Taper cuts volume and keeps intensity. Index 0 is the week furthest from the
# race; the last entry is race week. Longer tapers take a longer slice.
TAPER_VOLUME_SCALE: tuple[float, ...] = (0.75, 0.60, 0.45)

# The long session as a share of the week, and the ceiling it may not pass.
LONG_SESSION_FRACTION = 0.30
LONG_SESSION_FRACTION_MAX = 0.45

# Quality sessions per week by phase, before capacity and budget cap them down.
QUALITY_SLOTS_BY_PHASE: dict[str, int] = {
    "base": 1,
    "build": 2,
    "peak": 2,
    "taper": 1,
}

# A quality session is worth doing when its MAIN SET reaches this, not when the
# whole slot reaches the athlete's easy-run floor. Judging quality work by the
# easy floor deletes every interval session an athlete with little time could do.
QUALITY_MAIN_MIN_MINUTES = 10.0

# A z3 debt smaller than a session but larger than this is delivered as strides
# on an easy day rather than dropped into z1.
STRIDES_MIN_MINUTES = 2.0

# --- Injury guardrails (see analysis/planning/injury.py) -----------------------
# A single session above this multiple of the longest session in the last 30 days
# raised overuse-injury rate in a 5205-runner cohort (Frandsen 2025). This is the
# guardrail that replaced the 10%-per-week rule, which failed its only randomised
# test, and ACWR, which is mathematically coupled to its own denominator.
SESSION_SPIKE_FACTOR = 1.10
SESSION_SPIKE_LOOKBACK_DAYS = 30

# Pain (0-10) a session may reach during, and still show the next day, and still
# count as tolerated. A CONVENTION from return-to-running practice, not a finding:
# the underlying guidance is "no pain during and for 48 h after", which as a hard
# zero would stall every real return.
PAIN_TOLERATED_MAX = 3.0

# Cross-training volume while the primary sport is suspended, as a share of the
# normal week. Cross-training does not build running performance; it maintains
# aerobic work at lower orthopaedic load, which is a smaller claim.
INJURY_ACUTE_BUDGET_SCALE = 0.5
# Largest single session while returning, as a share of that stage's week.
RETURN_SESSION_SHARE = 0.4

# --- Adaptation engine (see analysis/planning/adapt.py) ------------------------
# Today's recovery state modulates today's session hard and the day after next
# barely: 1 + (scale-1) * exp(-days/DECAY). HRV-guided training is supported as a
# reason to MODULATE a plan, not to rebuild one (evidence.hrv_guided_meta_2021),
# and a plan that rewrites a session twelve days out from one bad night is
# rebuilding.
ADAPT_DECAY_DAYS = 2.0
ADAPT_SCALE_MIN = 0.60
ADAPT_SCALE_MAX = 1.10

# Per-signal contribution to the daily deficit. They sum to 0.40 so a maximally
# bad day lands exactly on ADAPT_SCALE_MIN rather than at an arbitrary floor.
ADAPT_W_READINESS = 0.08  # per z of the readiness composite, capped at 2.5 z
ADAPT_W_HRV_TREND = 0.05  # per z of the 7-day HRV slope, capped at 2.0 z
ADAPT_W_TSB = 0.06  # full weight once TSB is twice the floor
ADAPT_W_SLEEP = 0.04  # full weight at ADAPT_SLEEP_DEBT_FULL_H
ADAPT_SLEEP_DEBT_FULL_H = 8.0
ADAPT_SURPLUS_MAX = 0.10  # the most a good day may add

# Intensity ceilings by scale. Cutting volume while keeping a VO2 session is not
# an easier day.
ADAPT_CEILING_Z2 = 0.90
ADAPT_CEILING_Z1 = 0.75

# Recovery-week trigger. HRV does NOT reflect functional overreaching
# (evidence.roete_2021_overreaching_markers), so a suppressed-readiness streak
# alone must be long before it may call one, while a supported marker may call
# one on its own.
ADAPT_SUPPRESSED_DAYS_SUPPORTED = 3
ADAPT_SUPPRESSED_DAYS_UNSUPPORTED = 6
ADAPT_EFFICIENCY_DECLINE_Z = -1.0
# Markers the evidence supports for detecting functional overreaching. Whatever
# this application cannot compute is reported, not quietly omitted.
OVERREACHING_MARKERS = (
    "efficiency_factor",
    "hr_recovery",
    "rpe",
    "mood",
    "power_output",
)

# An adjustment smaller than this is noise, and reporting it as a change makes
# every session in the horizon look modified. Below the threshold the session is
# left exactly as the plan wrote it.
ADAPT_MIN_MEANINGFUL_CHANGE = 0.05

# A plan built from a stated weekly-hours figure opens at this share of it and
# grows into the rest. Opening AT the figure leaves nowhere to progress.
PROFILE_SEED_OPENING_SHARE = 0.85
