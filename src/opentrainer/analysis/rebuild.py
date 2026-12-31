"""Build and atomically persist versioned derived-analysis snapshots."""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import time
from collections import Counter
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

import pandas as pd

from opentrainer.analysis import athlete, db, metrics
from opentrainer.analysis import constants as C
from opentrainer.api.repositories.athlete import resolve_athlete_config
from opentrainer.config import Config
from opentrainer.db import analysis_snapshots as snapshot_repo
from opentrainer.db.coordination import maintenance_lock
from opentrainer.db.migrate import require_current_schema


class AnalysisSourceChanged(RuntimeError):
    """Raised when source data changes after a rebuild starts."""


class HistoricalRebuildRejected(ValueError):
    """Raised when production would replace newer snapshots with an older horizon."""


class AnalysisStillStale(RuntimeError):
    """Raised when a rebuild finishes but the shared freshness check is not current."""

    def __init__(self, as_of: date, freshness: dict[str, Any]) -> None:
        self.as_of = as_of
        self.freshness = freshness
        reasons = freshness.get("reasons") or ()
        reason_text = ", ".join(str(reason) for reason in reasons) or "unknown"
        super().__init__(
            "analysis rebuild completed but freshness is still not current "
            f"(as_of={as_of.isoformat()}, status={freshness.get('status')}, "
            f"reasons={reason_text})"
        )


@dataclass(frozen=True)
class RebuildReport:
    """Machine-readable rebuild result suitable for CLI/API rendering."""

    schema_version: int
    algorithm_version: str
    dry_run: bool
    skipped: bool
    activity_count: int
    daily_count: int
    method_counts: dict[str, int] = field(default_factory=dict)
    changed_activity_count: int = 0
    new_activity_count: int = 0
    removed_activity_count: int = 0
    changed_daily_count: int = 0
    new_daily_count: int = 0
    removed_daily_count: int = 0
    duration_s: float = 0.0
    warnings: tuple[str, ...] = ()
    from_date: date | None = None


@dataclass(frozen=True)
class _BuildOutput:
    activity_rows: list[dict[str, Any]]
    daily_rows: list[dict[str, Any]]
    method_counts: dict[str, int]
    warnings: tuple[str, ...]
    from_date: date | None


@dataclass(frozen=True)
class EnsureAnalysisResult:
    """Outcome of the shared current-horizon orchestration."""

    as_of: date
    rebuilt: bool
    freshness: dict[str, Any]
    report: RebuildReport | None = None


def _finite_or_none(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _json_safe(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, (str, int, float, bool)):
        if isinstance(value, float) and not math.isfinite(value):
            return None
        return value
    if pd.isna(value):
        return None
    item = getattr(value, "item", None)
    if callable(item):
        return _json_safe(item())
    return str(value)


def _inputs_hash(payload: dict[str, Any]) -> str:
    encoded = json.dumps(
        {key: _json_safe(value) for key, value in payload.items()},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _stream_provider(cfg: Config):
    cache: dict[int, list[tuple[float, float | None]] | None] = {}

    def provider(activity_id: int) -> list[tuple[float, float | None]] | None:
        if activity_id in cache:
            return cache[activity_id]
        records = db.load_activity_records(cfg, activity_id)
        if records.empty or not {"elapsed_s", "hr"}.issubset(records.columns):
            cache[activity_id] = None
            return None
        samples: list[tuple[float, float | None]] = []
        for elapsed_s, heart_rate in records[["elapsed_s", "hr"]].itertuples(
            index=False, name=None
        ):
            if elapsed_s is None or pd.isna(elapsed_s):
                continue
            samples.append(
                (
                    float(elapsed_s),
                    None if heart_rate is None or pd.isna(heart_rate) else float(heart_rate),
                )
            )
        cache[activity_id] = samples or None
        return cache[activity_id]

    return provider


def _build_rows(
    cfg: Config,
    *,
    as_of: date,
    from_date: date | None,
) -> _BuildOutput:
    activities = db.load_activities(cfg)
    wellness = db.load_wellness(cfg)
    hrv = db.load_hrv(cfg)
    notes = db.load_daily_notes(cfg)
    health_events = db.load_health_events(cfg)
    preferences = db.load_analysis_preferences(cfg)
    if activities.empty:
        return _BuildOutput([], [], {}, ("no active activities",), from_date)

    activity_dates = pd.to_datetime(activities["local_date"], errors="coerce").dt.date
    source_mask = activity_dates.notna() & activity_dates.le(as_of)
    activities = activities.loc[source_mask].copy()
    activity_dates = activity_dates.loc[source_mask]
    if activities.empty:
        return _BuildOutput([], [], {}, ("no activities on or before as_of",), from_date)

    profile = athlete.resolve_profile(
        activities, wellness, resolve_athlete_config(cfg), today=as_of
    )
    rest = athlete.derive_resting_hr_series(wellness)
    trimp_rows = metrics.trimp_per_activity(
        activities,
        rest,
        profile.max_hr,
        profile.gender,
        stream_provider=_stream_provider(cfg),
    )
    method_counts = {
        str(method): int(count)
        for method, count in Counter(trimp_rows.get("trimp_method", pd.Series(dtype=str))).items()
    }
    daily = metrics.daily_trimp_series(trimp_rows, end=as_of)
    if daily.empty:
        return _BuildOutput([], [], method_counts, ("no daily load range",), from_date)
    load = metrics.training_load_series(daily)
    monotony = metrics.monotony_strain(daily)
    ac = metrics.ac_ratio(load)
    runs = activities[activities["sport"].isin(C.RUN_SPORTS)].reset_index(drop=True)
    vo2_rows = metrics.effective_vo2max(
        runs,
        profile.max_hr,
        rest,
        correction_factor=preferences.vo2max_correction_factor,
        gap_col="grade_adjusted_pace_s_per_km",
    )
    vo2_by_id = vo2_rows.set_index("activity_id")["vo2max"].to_dict()
    trimp_by_id = trimp_rows.set_index("activity_id").to_dict(orient="index")
    computed_at = datetime.now(UTC).isoformat()
    activity_rows: list[dict[str, Any]] = []
    warnings: list[str] = []

    for index, activity in activities.iterrows():
        activity_id = int(activity["activity_id"])
        local_date = activity_dates.loc[index]
        if from_date is not None and local_date < from_date:
            continue
        trimp_row = trimp_by_id.get(activity_id, {})
        vo2_value = _finite_or_none(vo2_by_id.get(activity_id))
        trimp_method = str(trimp_row.get("trimp_method", "invalid_inputs"))
        activity_inputs = activity.to_dict()
        # RPE/feeling are display-only subjective annotations in the current
        # calculation bundle. They must not create provenance drift.
        activity_inputs.pop("rpe", None)
        activity_inputs.pop("feeling", None)
        payload = {
            "activity": activity_inputs,
            "rest_hr": rest.get(local_date),
            "max_hr": profile.max_hr,
            "gender": profile.gender,
            "vo2_correction_factor": preferences.vo2max_correction_factor,
            "trimp_method": trimp_method,
            "trimp_coverage": trimp_row.get("coverage"),
            "vo2max": vo2_value,
            "algorithm_version": C.CURRENT_ALGORITHM_VERSION,
        }
        activity_rows.append(
            {
                "activity_id": activity_id,
                "trimp": _finite_or_none(trimp_row.get("trimp")),
                "trimp_method": trimp_method,
                "effective_vo2max": vo2_value,
                "vo2max_method": "hrr" if vo2_value is not None else "insufficient_or_excluded",
                "aerobic_decoupling": None,
                "algorithm_version": C.CURRENT_ALGORITHM_VERSION,
                "inputs_hash": _inputs_hash(payload),
                "computed_at": computed_at,
            }
        )

    daily_rows: list[dict[str, Any]] = []
    latest_vo2_shape: metrics.EffectiveVo2maxShape | None = None
    for timestamp, load_row in load.iterrows():
        day = pd.Timestamp(timestamp).date()
        if from_date is not None and day < from_date:
            continue
        vo2_shape = metrics.effective_vo2max_shape(
            runs,
            profile.max_hr,
            rest,
            as_of=day,
            correction_factor=preferences.vo2max_correction_factor,
            gap_col="grade_adjusted_pace_s_per_km",
        )
        latest_vo2_shape = vo2_shape
        marathon = metrics.marathon_shape(
            runs,
            day,
            mileage_window_weeks=preferences.marathon_mileage_weeks,
            long_run_window_weeks=preferences.marathon_long_run_weeks,
            mileage_weight=preferences.marathon_mileage_weight,
        )
        recovery = metrics.recovery_status(
            wellness,
            hrv,
            load,
            as_of=day,
            daily_notes=notes,
            health_events=health_events,
        )
        monotony_value = monotony.get("monotony", pd.Series(dtype="float64")).get(timestamp)
        strain_value = monotony.get("strain", pd.Series(dtype="float64")).get(timestamp)
        daily_rows.append(
            {
                "date": day.isoformat(),
                "ctl": _finite_or_none(load_row.get("ctl")),
                "atl": _finite_or_none(load_row.get("atl")),
                "tsb": _finite_or_none(load_row.get("tsb")),
                "ctl_pct_all_time_max": _finite_or_none(load_row.get("ctl_pct_all_time_max")),
                "atl_pct_all_time_max": _finite_or_none(load_row.get("atl_pct_all_time_max")),
                "ac_ratio": _finite_or_none(ac.get(timestamp)),
                "monotony": _finite_or_none(monotony_value),
                "training_strain": _finite_or_none(strain_value),
                "effective_vo2max_shape": vo2_shape.shape,
                "marathon_shape": _finite_or_none(marathon.shape_pct),
                "recovery_score": _finite_or_none(recovery.score),
                "recovery_band": recovery.light,
                "algorithm_version": C.CURRENT_ALGORITHM_VERSION,
                "computed_at": computed_at,
            }
        )

    if method_counts.get("invalid_inputs"):
        warnings.append(f"{method_counts['invalid_inputs']} activities had invalid TRIMP inputs")
    if latest_vo2_shape is not None and latest_vo2_shape.freshness != "current":
        warnings.append("latest Effective VO₂max shape is not current")
    return _BuildOutput(activity_rows, daily_rows, method_counts, tuple(warnings), from_date)


def _same_number(left: Any, right: Any) -> bool:
    left_value, right_value = _finite_or_none(left), _finite_or_none(right)
    return left_value == right_value


def _diff_counts(
    conn: sqlite3.Connection,
    output: _BuildOutput,
) -> tuple[int, int, int, int, int, int]:
    old_activity = {
        int(row[0]): row[1:]
        for row in conn.execute(
            "SELECT activity_id, trimp, effective_vo2max, algorithm_version, inputs_hash "
            "FROM activity_analysis"
        ).fetchall()
    }
    old_daily = {
        str(row[0]): row[1:]
        for row in conn.execute(
            "SELECT date, ctl, atl, tsb, algorithm_version FROM daily_analysis"
        ).fetchall()
    }
    new_activity = {int(row["activity_id"]): row for row in output.activity_rows}
    new_daily = {str(row["date"]): row for row in output.daily_rows}
    changed_activity = 0
    for activity_id, row in new_activity.items():
        old = old_activity.get(activity_id)
        if old is not None and not (
            _same_number(old[0], row["trimp"])
            and _same_number(old[1], row["effective_vo2max"])
            and old[2] == row["algorithm_version"]
            and old[3] == row["inputs_hash"]
        ):
            changed_activity += 1
    changed_daily = 0
    for day, row in new_daily.items():
        old = old_daily.get(day)
        if old is not None and not (
            _same_number(old[0], row["ctl"])
            and _same_number(old[1], row["atl"])
            and _same_number(old[2], row["tsb"])
            and old[3] == row["algorithm_version"]
        ):
            changed_daily += 1
    if output.from_date is None:
        removed_activity = len(set(old_activity) - set(new_activity))
        removed_daily = len(set(old_daily) - set(new_daily))
    else:
        removed_activity = 0
        removed_daily = 0
    return (
        changed_activity,
        len(set(new_activity) - set(old_activity)),
        removed_activity,
        changed_daily,
        len(set(new_daily) - set(old_daily)),
        removed_daily,
    )


def _is_current(conn: sqlite3.Connection, output: _BuildOutput) -> bool:
    generation = snapshot_repo.analysis_generation(conn)
    if generation["source_revision"] != generation["built_revision"]:
        return False
    if snapshot_repo.has_unresolved_invalidations(conn, output.from_date):
        return False
    activity_rows = conn.execute(
        "SELECT activity_id, algorithm_version, inputs_hash FROM activity_analysis"
    ).fetchall()
    existing_activity = {int(row[0]): (row[1], row[2]) for row in activity_rows}
    target_activity = {
        int(row["activity_id"]): (row["algorithm_version"], row["inputs_hash"])
        for row in output.activity_rows
    }
    if output.from_date is None and set(existing_activity) != set(target_activity):
        return False
    if any(existing_activity.get(key) != value for key, value in target_activity.items()):
        return False
    existing_daily = {
        str(row[0]): str(row[1])
        for row in conn.execute("SELECT date, algorithm_version FROM daily_analysis").fetchall()
    }
    target_daily = {
        str(row["date"]): str(row["algorithm_version"]) for row in output.daily_rows
    }
    if output.from_date is None and set(existing_daily) != set(target_daily):
        return False
    return all(existing_daily.get(key) == value for key, value in target_daily.items())


def _latest_protected_horizon(conn: sqlite3.Connection) -> date | None:
    candidates: list[date] = []

    def add_iso(value: Any) -> None:
        if value is None:
            return
        try:
            candidates.append(date.fromisoformat(str(value)[:10]))
        except ValueError:
            return

    for table, column in (
        ("daily_analysis", "date"),
        ("daily_wellness", "date"),
        ("hrv_nightly", "date"),
        ("training_status_daily", "date"),
        ("daily_notes", "date"),
        ("health_events", "start_date"),
    ):
        row = conn.execute(f"SELECT MAX({column}) FROM {table}").fetchone()
        if row is not None:
            add_iso(row[0])

    activity = conn.execute("SELECT MAX(start_time) FROM activities").fetchone()
    if activity is not None and activity[0] is not None:
        timestamp = pd.to_datetime(activity[0], utc=True, errors="coerce")
        if not pd.isna(timestamp):
            candidates.append(timestamp.tz_convert(datetime.now().astimezone().tzinfo).date())
    return max(candidates) if candidates else None


def _freshness(cfg: Config, as_of: date) -> dict[str, Any]:
    with closing(sqlite3.connect(cfg.db_path)) as conn, conn:
        return snapshot_repo.snapshot_freshness(
            conn,
            algorithm_version=C.CURRENT_ALGORITHM_VERSION,
            to_date=as_of,
            include_daily=True,
            include_activity=True,
        )


def _run_rebuild_locked(
    cfg: Config,
    *,
    dry_run: bool = False,
    from_date: date | None = None,
    as_of: date | None = None,
    force: bool = False,
) -> RebuildReport:
    """Build snapshots and optionally persist them atomically.

    Neither mode applies migrations. Both require the packaged schema head;
    production validates all rows before the transaction and rolls back the
    complete snapshot set on any exception or interruption.
    """
    started = time.perf_counter()
    schema = require_current_schema(cfg.db_path)

    with closing(sqlite3.connect(cfg.db_path)) as observation_conn, observation_conn:
        observed = snapshot_repo.analysis_generation(observation_conn)
    with closing(sqlite3.connect(cfg.db_path)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        resolved_as_of = as_of if as_of is not None else datetime.now().astimezone().date()
        if from_date is not None and from_date > resolved_as_of:
            raise ValueError("from_date cannot be after as_of")
        if not dry_run:
            latest_horizon = _latest_protected_horizon(conn)
            if latest_horizon is not None and resolved_as_of < latest_horizon:
                raise HistoricalRebuildRejected(
                    "production analysis rebuild cannot rewind the current horizon "
                    f"(as_of={resolved_as_of}, latest={latest_horizon})"
                )
        output = _build_rows(cfg, as_of=resolved_as_of, from_date=from_date)
        (
            changed_activity,
            new_activity,
            removed_activity,
            changed_daily,
            new_daily,
            removed_daily,
        ) = _diff_counts(conn, output)
        skipped = False
        if not dry_run and not force and _is_current(conn, output):
            skipped = True
        elif not dry_run:
            conn.execute("BEGIN IMMEDIATE")
            try:
                current_generation = snapshot_repo.analysis_generation(conn)
                if current_generation["source_revision"] != observed["source_revision"]:
                    raise AnalysisSourceChanged(
                        "analysis source revision changed during rebuild "
                        f"(observed={observed['source_revision']}, "
                        f"current={current_generation['source_revision']})"
                    )
                snapshot_repo.rebuild_analysis(
                    conn,
                    output.activity_rows,
                    output.daily_rows,
                    preserve_before=from_date,
                )
                snapshot_repo.clear_invalidations(
                    conn,
                    from_date=from_date,
                    through_id=observed["observed_invalidation_id"],
                )
                snapshot_repo.mark_analysis_built(
                    conn,
                    source_revision=observed["source_revision"],
                    as_of=resolved_as_of,
                )
                conn.commit()
            except BaseException:
                conn.rollback()
                raise
    return RebuildReport(
        schema_version=schema,
        algorithm_version=C.CURRENT_ALGORITHM_VERSION,
        dry_run=dry_run,
        skipped=skipped,
        activity_count=len(output.activity_rows),
        daily_count=len(output.daily_rows),
        method_counts=output.method_counts,
        changed_activity_count=changed_activity,
        new_activity_count=new_activity,
        removed_activity_count=removed_activity,
        changed_daily_count=changed_daily,
        new_daily_count=new_daily,
        removed_daily_count=removed_daily,
        duration_s=time.perf_counter() - started,
        warnings=output.warnings,
        from_date=from_date,
    )


def run_rebuild(
    cfg: Config,
    *,
    dry_run: bool = False,
    from_date: date | None = None,
    as_of: date | None = None,
    force: bool = False,
) -> RebuildReport:
    """Run a rebuild while excluding other coordinated sync/rebuild processes."""

    require_current_schema(cfg.db_path)
    with maintenance_lock(cfg.db_path):
        return _run_rebuild_locked(
            cfg,
            dry_run=dry_run,
            from_date=from_date,
            as_of=as_of,
            force=force,
        )


def ensure_analysis_current(
    cfg: Config,
    *,
    as_of: date | None = None,
) -> EnsureAnalysisResult:
    """Ensure persisted analysis covers the requested process-local date."""

    require_current_schema(cfg.db_path)
    resolved_as_of = as_of or datetime.now().astimezone().date()
    with maintenance_lock(cfg.db_path):
        before = _freshness(cfg, resolved_as_of)
        if before["status"] == "current":
            return EnsureAnalysisResult(
                as_of=resolved_as_of,
                rebuilt=False,
                freshness=before,
            )
        report = _run_rebuild_locked(cfg, as_of=resolved_as_of)
        after = _freshness(cfg, resolved_as_of)
        if after["status"] != "current":
            raise AnalysisStillStale(resolved_as_of, after)
        return EnsureAnalysisResult(
            as_of=resolved_as_of,
            rebuilt=not report.skipped,
            freshness=after,
            report=report,
        )
