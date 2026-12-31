"""Typed activity-intensity orchestration over complete SQLite record streams."""

from __future__ import annotations

import json
import math
import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any, cast

from opentrainer.analysis import constants as C
from opentrainer.analysis.fitness import daniels_paces
from opentrainer.analysis.intensity import (
    BasisCandidate,
    FullStreamAnalysis,
    IntensityRecord,
    ResolvedBasis,
    ZoneDefinition,
    analyse_full_stream,
    cadence_zones,
    canonical_hr_cutpoints,
    cycling_power_zones,
    hr_zones,
    pace_zones,
    resolve_basis,
    running_power_zones,
)
from opentrainer.api.errors import ApiError, ensure_json_safe
from opentrainer.config import Config
from opentrainer.parsers.activity import (
    ACTIVITY_STREAMS_PARSER_VERSION,
    GARMIN_STRIDE_CADENCE_SPORTS,
)


@dataclass(frozen=True)
class MetricBundle:
    key: str
    state: str
    unit: str
    direction: str
    basis: ResolvedBasis | None
    zones: tuple[ZoneDefinition, ...]
    missing_reason: str | None


@dataclass(frozen=True)
class ActivityIntensityBundle:
    activity_id: int
    sport: str
    start_time: datetime
    summary_duration_s: float | None
    records: tuple[IntensityRecord, ...]
    analysis: FullStreamAnalysis
    metrics: tuple[MetricBundle, ...]
    warnings: tuple[str, ...]


def _not_found(activity_id: int) -> ApiError:
    return ApiError(
        "activity_not_found",
        "Activity was not found.",
        status_code=404,
        details={"activity_id": activity_id},
    )


def _timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def _local_date(value: datetime) -> date:
    local_tz = datetime.now().astimezone().tzinfo
    assert local_tz is not None
    return value.astimezone(local_tz).date()


def _finite(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _sport_family(sport: str | None) -> str | None:
    if sport in C.CYCLE_SPORTS or sport == "cycling":
        return "cycling"
    if sport in C.RUN_WALK_SPORTS or sport == "running":
        return "running"
    return None


def _cadence_semantics_reliable(
    *,
    activity_source: object,
    sport: str,
    coverage_source: object,
    parser_version: object,
) -> bool:
    """Whether stored cadence has canonical semantics for movement analysis."""

    if activity_source != "garmin" or sport not in GARMIN_STRIDE_CADENCE_SPORTS:
        return True
    if (
        coverage_source in {"fit_usb", "manual_fit"}
        and parser_version == "fit_activity:v1"
    ):
        return True
    return str(parser_version or "") == ACTIVITY_STREAMS_PARSER_VERSION


def _profile_event_as_of(
    conn: sqlite3.Connection,
    *,
    as_of: datetime,
) -> tuple[int, datetime, dict[str, Any]] | None:
    rows = conn.execute(
        """
        SELECT id, occurred_at, payload_json
        FROM local_events
        WHERE aggregate_type = 'athlete_profile'
          AND event_type = 'athlete_profile.updated'
        ORDER BY occurred_at DESC, id DESC
        """
    ).fetchall()
    for row in rows:
        try:
            occurred_at = _timestamp(str(row["occurred_at"]))
            if occurred_at > as_of:
                continue
            payload = json.loads(str(row["payload_json"]))
            values = payload.get("projection", {}).get("values", {})
            if isinstance(values, dict):
                return int(row["id"]), occurred_at, values
        except (json.JSONDecodeError, TypeError, ValueError):
            continue
    return None


def _profile_candidates(
    conn: sqlite3.Connection,
    *,
    as_of: datetime,
    sport: str,
) -> tuple[list[BasisCandidate], list[BasisCandidate], list[str]]:
    event = _profile_event_as_of(conn, as_of=as_of)
    if event is None:
        return [], [], []
    event_id, occurred_at, values = event
    warnings: list[str] = []
    zone_column = "hr_zones_cycling_json" if _sport_family(sport) == "cycling" else "hr_zones_json"
    raw_zones = values.get(zone_column)
    hr: list[BasisCandidate] = []
    if raw_zones:
        try:
            parsed = json.loads(raw_zones) if isinstance(raw_zones, str) else raw_zones
            cutpoints, legacy = canonical_hr_cutpoints(parsed)
            if legacy:
                warnings.append(f"legacy_terminal_cap_dropped:{zone_column}")
            hr.append(
                BasisCandidate(
                    kind="manual_hr_cutpoints",
                    sport=_sport_family(sport),
                    value=None,
                    unit="bpm",
                    source_date=_local_date(occurred_at),
                    method="athlete_profile_event",
                    quality="manual",
                    priority=10,
                    source_id=event_id,
                    cutpoints=cutpoints,
                    normalized_legacy_input=legacy,
                )
            )
        except (json.JSONDecodeError, TypeError, ValueError):
            warnings.append(f"invalid_profile_cutpoints_ignored:{zone_column}")
    max_hr = _finite(values.get("max_hr"))
    max_hr_candidates = (
        [
            BasisCandidate(
                kind="max_hr",
                sport=None,
                value=max_hr,
                unit="bpm",
                source_date=_local_date(occurred_at),
                method="athlete_profile_event",
                quality="manual",
                priority=40,
                source_id=event_id,
            )
        ]
        if max_hr is not None
        else []
    )
    return hr, max_hr_candidates, warnings


def _source_hr_candidate(
    conn: sqlite3.Connection,
    *,
    activity_id: int,
    sport: str,
    as_of: date,
) -> tuple[list[BasisCandidate], list[str]]:
    rows = conn.execute(
        """
        SELECT zone_index, low_bound, high_bound
        FROM activity_zones
        WHERE activity_id = ? AND zone_type = 'hr'
        ORDER BY zone_index
        """,
        (activity_id,),
    ).fetchall()
    if not rows:
        return [], []
    highs = [_finite(row["high_bound"]) for row in rows[:4]]
    if len(highs) != 4 or any(value is None for value in highs):
        return [], ["source_hr_bounds_invalid"]
    try:
        cutpoints, _legacy = canonical_hr_cutpoints(highs)
    except ValueError:
        return [], ["source_hr_bounds_invalid"]
    return [
        BasisCandidate(
            kind="source_hr_cutpoints",
            sport=_sport_family(sport),
            value=None,
            unit="bpm",
            source_date=as_of,
            method="activity_source_zones",
            quality="source_reported",
            priority=20,
            source_id=activity_id,
            cutpoints=cutpoints,
        )
    ], []


def _threshold_rows(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT id, date, activity_id, method, sport, lthr_bpm,
               lt_pace_s_per_km, lt_power_w, quality
        FROM lt_estimates
        ORDER BY date, id
        """
    ).fetchall()


def _threshold_candidates(
    rows: list[sqlite3.Row],
    *,
    sport: str,
    field: str,
    kind: str,
    unit: str,
    max_age_days: int,
    priority: int,
    methods: frozenset[str] | None = None,
) -> list[BasisCandidate]:
    family = _sport_family(sport)
    output: list[BasisCandidate] = []
    for row in rows:
        if _sport_family(row["sport"]) != family:
            continue
        method = str(row["method"])
        if methods is not None and method not in methods:
            continue
        try:
            source_date = date.fromisoformat(str(row["date"])[:10])
        except ValueError:
            continue
        output.append(
            BasisCandidate(
                kind=kind,
                sport=family,
                value=_finite(row[field]),
                unit=unit,
                source_date=source_date,
                method=method,
                quality=str(row["quality"]) if row["quality"] is not None else None,
                max_age_days=max_age_days,
                priority=priority,
                source_id=int(row["id"]),
            )
        )
    return output


def _historical_max_hr_candidate(
    conn: sqlite3.Connection,
    *,
    before: datetime,
) -> list[BasisCandidate]:
    rows = conn.execute(
        """
        SELECT id, start_time, max_hr
        FROM activities
        WHERE max_hr IS NOT NULL
        ORDER BY start_time, id
        """
    ).fetchall()
    eligible: list[tuple[float, sqlite3.Row, datetime]] = []
    for row in rows:
        try:
            timestamp = _timestamp(str(row["start_time"]))
        except ValueError:
            continue
        value = _finite(row["max_hr"])
        if timestamp < before and value is not None and value > 0:
            eligible.append((value, row, timestamp))
    if not eligible:
        return []
    value, row, timestamp = max(eligible, key=lambda item: (item[0], item[2]))
    return [
        BasisCandidate(
            kind="max_hr",
            sport=None,
            value=value,
            unit="bpm",
            source_date=_local_date(timestamp),
            method="observed_prior_activity_max_hr",
            quality="observed",
            priority=50,
            source_id=int(row["id"]),
        )
    ]


def _vdot_pace_candidates(
    conn: sqlite3.Connection,
    *,
    before: datetime,
) -> list[BasisCandidate]:
    rows = conn.execute(
        """
        SELECT a.id, a.start_time, aa.effective_vo2max
        FROM activity_analysis aa
        JOIN activities a ON a.id = aa.activity_id
        WHERE aa.effective_vo2max IS NOT NULL
        ORDER BY a.start_time, a.id
        """
    ).fetchall()
    output: list[BasisCandidate] = []
    for row in rows:
        try:
            timestamp = _timestamp(str(row["start_time"]))
        except ValueError:
            continue
        vdot = _finite(row["effective_vo2max"])
        if timestamp >= before or vdot is None or vdot <= 0:
            continue
        threshold_pace = _finite(daniels_paces(vdot).get("T"))
        output.append(
            BasisCandidate(
                kind="vdot_threshold_pace",
                sport="running",
                value=threshold_pace,
                unit="s_per_km",
                source_date=_local_date(timestamp),
                method="daniels_t_pace_from_prior_activity_vdot",
                quality="derived",
                max_age_days=C.ACTIVITY_INTENSITY_VDOT_MAX_AGE_DAYS,
                priority=30,
                source_id=int(row["id"]),
            )
        )
    return output


def _cycling_rolling_candidate(
    rows: list[sqlite3.Row],
    *,
    sport: str,
    as_of: date,
) -> list[BasisCandidate]:
    family = _sport_family(sport)
    window_start = date.fromordinal(
        as_of.toordinal() - C.ACTIVITY_INTENSITY_CYCLING_FTP_MAX_AGE_DAYS + 1
    )
    eligible: list[tuple[float, sqlite3.Row, date]] = []
    for row in rows:
        if _sport_family(row["sport"]) != family or row["method"] != "friel_tt":
            continue
        try:
            source_date = date.fromisoformat(str(row["date"])[:10])
        except ValueError:
            continue
        value = _finite(row["lt_power_w"])
        quality = str(row["quality"]).lower() if row["quality"] is not None else ""
        if (
            window_start <= source_date <= as_of
            and value is not None
            and value > 0
            and quality not in {"low", "insufficient", "invalid", "stale", "failed"}
        ):
            eligible.append((value, row, source_date))
    if not eligible:
        return []
    value, row, source_date = max(
        eligible,
        key=lambda item: (item[0], item[2], int(item[1]["id"])),
    )
    return [
        BasisCandidate(
            kind="cycling_ftp",
            sport="cycling",
            value=value,
            unit="w",
            source_date=source_date,
            method="friel_tt_rolling_max_42d",
            quality=str(row["quality"]) if row["quality"] is not None else None,
            max_age_days=C.ACTIVITY_INTENSITY_CYCLING_FTP_MAX_AGE_DAYS,
            priority=40,
            source_id=int(row["id"]),
        )
    ]


def _activity_ftp_candidate(
    *,
    activity_id: int,
    sport: str,
    as_of: date,
    ftp_at_activity: Any,
) -> list[BasisCandidate]:
    value = _finite(ftp_at_activity)
    if _sport_family(sport) != "cycling" or value is None:
        return []
    return [
        BasisCandidate(
            kind="cycling_ftp",
            sport="cycling",
            value=value,
            unit="w",
            source_date=as_of,
            method="activity_ftp_at_activity",
            quality="source_reported",
            priority=10,
            source_id=activity_id,
        )
    ]


def _resolve_metric(
    *,
    key: str,
    supported: bool,
    unit: str,
    direction: str,
    candidates: list[BasisCandidate],
    as_of: date,
    zone_builder: Any,
    unsupported_reason: str,
) -> MetricBundle:
    if not supported:
        return MetricBundle(key, "unsupported", unit, direction, None, (), unsupported_reason)
    resolved = resolve_basis(candidates, as_of=as_of)
    zones: tuple[ZoneDefinition, ...] = ()
    if resolved.state == "available" and resolved.candidate is not None:
        zones = tuple(zone_builder(resolved.candidate))
    state = resolved.state if zones or resolved.state != "available" else "missing"
    reason = resolved.reason if state != "available" else None
    if resolved.state == "available" and not zones:
        reason = "basis_could_not_define_zones"
    return MetricBundle(key, state, unit, direction, resolved, zones, reason)


def load_activity_intensity(config: Config, activity_id: int) -> ActivityIntensityBundle:
    """Load and analyse one activity from complete source rows."""

    with sqlite3.connect(config.db_path) as conn:
        conn.row_factory = sqlite3.Row
        activity = conn.execute(
            """
            SELECT a.id, a.start_time, a.sport, a.duration_s,
                   a.ftp_at_activity, a.source AS activity_source,
                   coverage.source AS records_source,
                   coverage.parser_version AS records_parser_version
            FROM activities a
            LEFT JOIN activity_data_coverage coverage
              ON coverage.activity_id = a.id
             AND coverage.domain = 'records'
            WHERE a.id = ?
            """,
            (activity_id,),
        ).fetchone()
        if activity is None:
            raise _not_found(activity_id)
        start_time = _timestamp(str(activity["start_time"]))
        activity_date = _local_date(start_time)
        sport = str(activity["sport"])
        rows = conn.execute(
            """
            SELECT timestamp, hr, pace_s_per_km, power_w, cadence_spm, distance_m
            FROM activity_records
            WHERE activity_id = ?
            ORDER BY timestamp
            """,
            (activity_id,),
        ).fetchall()
        records = tuple(
            IntensityRecord(
                timestamp=_timestamp(str(row["timestamp"])),
                hr=_finite(row["hr"]),
                pace_s_per_km=_finite(row["pace_s_per_km"]),
                power_w=_finite(row["power_w"]),
                cadence_spm=_finite(row["cadence_spm"]),
                distance_m=_finite(row["distance_m"]),
            )
            for row in rows
        )

        profile_hr, profile_max_hr, warnings = _profile_candidates(
            conn, as_of=start_time, sport=sport
        )
        source_hr, source_warnings = _source_hr_candidate(
            conn,
            activity_id=activity_id,
            sport=sport,
            as_of=activity_date,
        )
        warnings.extend(source_warnings)
        threshold_rows = _threshold_rows(conn)
        family = _sport_family(sport)
        lthr = (
            _threshold_candidates(
                threshold_rows,
                sport=sport,
                field="lthr_bpm",
                kind="lthr",
                unit="bpm",
                max_age_days=C.ACTIVITY_INTENSITY_LTHR_MAX_AGE_DAYS,
                priority=30,
                methods=frozenset({"garmin"}),
            )
            if family is not None
            else []
        )
        if family == "cycling":
            lthr += _threshold_candidates(
                threshold_rows,
                sport=sport,
                field="lthr_bpm",
                kind="lthr",
                unit="bpm",
                max_age_days=C.ACTIVITY_INTENSITY_LTHR_MAX_AGE_DAYS,
                priority=35,
                methods=frozenset({"hr_deflection"}),
            )
        hr_candidates = profile_hr + source_hr + lthr + profile_max_hr
        hr_candidates.extend(_historical_max_hr_candidate(conn, before=start_time))

        run_supported = family == "running"
        cycle_supported = family == "cycling"
        pace_candidates = (
            _threshold_candidates(
                threshold_rows,
                sport=sport,
                field="lt_pace_s_per_km",
                kind="threshold_pace",
                unit="s_per_km",
                max_age_days=C.ACTIVITY_INTENSITY_LT_PACE_MAX_AGE_DAYS,
                priority=20,
                methods=frozenset({"garmin"}),
            )
            + _vdot_pace_candidates(conn, before=start_time)
            if run_supported
            else []
        )
        running_power_candidates = (
            _threshold_candidates(
                threshold_rows,
                sport=sport,
                field="lt_power_w",
                kind="running_threshold_power",
                unit="w",
                max_age_days=C.ACTIVITY_INTENSITY_RUN_POWER_MAX_AGE_DAYS,
                priority=20,
            )
            if run_supported
            else []
        )
        cycling_power_candidates = _activity_ftp_candidate(
            activity_id=activity_id,
            sport=sport,
            as_of=activity_date,
            ftp_at_activity=activity["ftp_at_activity"],
        )
        if cycle_supported:
            cycling_power_candidates += _threshold_candidates(
                threshold_rows,
                sport=sport,
                field="lt_power_w",
                kind="cycling_ftp",
                unit="w",
                max_age_days=C.ACTIVITY_INTENSITY_CYCLING_FTP_MAX_AGE_DAYS,
                priority=20,
                methods=frozenset({"garmin"}),
            )
            cycling_power_candidates += _threshold_candidates(
                threshold_rows,
                sport=sport,
                field="lt_power_w",
                kind="cycling_ftp",
                unit="w",
                max_age_days=C.ACTIVITY_INTENSITY_CYCLING_FTP_MAX_AGE_DAYS,
                priority=30,
                methods=frozenset({"hr_deflection"}),
            )
            cycling_power_candidates += _cycling_rolling_candidate(
                threshold_rows,
                sport=sport,
                as_of=activity_date,
            )

    metrics: tuple[MetricBundle, ...] = (
        _resolve_metric(
            key="hr",
            supported=True,
            unit="bpm",
            direction="higher",
            candidates=hr_candidates,
            as_of=activity_date,
            zone_builder=lambda basis: hr_zones(basis, cycling=cycle_supported),
            unsupported_reason="",
        ),
        _resolve_metric(
            key="pace",
            supported=run_supported,
            unit="s_per_km",
            direction="lower",
            candidates=pace_candidates,
            as_of=activity_date,
            zone_builder=pace_zones,
            unsupported_reason="running_pace_not_supported_for_sport",
        ),
        _resolve_metric(
            key="running_power",
            supported=run_supported,
            unit="w",
            direction="higher",
            candidates=running_power_candidates,
            as_of=activity_date,
            zone_builder=running_power_zones,
            unsupported_reason="running_power_not_supported_for_sport",
        ),
        _resolve_metric(
            key="cycling_power",
            supported=cycle_supported,
            unit="w",
            direction="higher",
            candidates=cycling_power_candidates,
            as_of=activity_date,
            zone_builder=cycling_power_zones,
            unsupported_reason="cycling_power_not_supported_for_sport",
        ),
    )
    cadence_present = any(record.cadence_spm is not None for record in records)
    cadence_semantics_reliable = _cadence_semantics_reliable(
        activity_source=activity["activity_source"],
        sport=sport,
        coverage_source=activity["records_source"],
        parser_version=activity["records_parser_version"],
    )
    cadence_usable = cadence_present and cadence_semantics_reliable
    cadence_missing_reason = (
        None
        if run_supported and cadence_usable
        else "cadence_semantics_unverified"
        if run_supported and cadence_present
        else "cadence_not_provided"
        if run_supported
        else "running_cadence_bands_not_applicable"
    )
    metrics += (
        MetricBundle(
            "cadence",
            "available"
            if run_supported and cadence_usable
            else ("missing" if run_supported else "unsupported"),
            "spm" if run_supported else "rpm" if cycle_supported else "spm",
            "higher",
            None,
            cadence_zones() if run_supported and cadence_usable else (),
            cadence_missing_reason,
        ),
    )
    metric_by_key = {metric.key: metric for metric in metrics}
    power_metric = (
        metric_by_key["cycling_power"] if cycle_supported else metric_by_key["running_power"]
    )
    full = analyse_full_stream(
        records,
        sport=sport,
        hr=metric_by_key["hr"].zones,
        pace=metric_by_key["pace"].zones,
        power=power_metric.zones,
        cadence_reliable=cadence_usable,
        cadence_unavailable_reason=(
            "cadence_semantics_unverified"
            if cadence_present
            else "cadence_not_provided"
        ),
    )
    warnings.extend(full.warnings)
    for metric in metrics:
        if metric.state == "stale_basis":
            warnings.append(f"stale_basis:{metric.key}")
    return ActivityIntensityBundle(
        activity_id=activity_id,
        sport=sport,
        start_time=start_time,
        summary_duration_s=_finite(activity["duration_s"]),
        records=records,
        analysis=full,
        metrics=metrics,
        warnings=tuple(dict.fromkeys(warnings)),
    )


def _basis_resource(resolved: ResolvedBasis | None) -> dict[str, Any] | None:
    if resolved is None or resolved.candidate is None:
        return None
    candidate = resolved.candidate
    return {
        "kind": candidate.kind,
        "sport": candidate.sport,
        "value": candidate.value,
        "unit": candidate.unit,
        "cutpoints": list(candidate.cutpoints),
        "source_date": candidate.source_date.isoformat(),
        "method": candidate.method,
        "quality": candidate.quality,
        "max_age_days": candidate.max_age_days,
        "age_days": resolved.age_days,
        "source_id": candidate.source_id,
        "normalized_legacy_input": candidate.normalized_legacy_input,
    }


def _zone_resource(zone: ZoneDefinition) -> dict[str, Any]:
    return {
        "key": zone.key,
        "label": zone.label,
        "semantic_token": zone.semantic_token,
        "lower_bound": zone.lower_bound,
        "upper_bound": zone.upper_bound,
        "lower_inclusive": zone.lower_inclusive,
        "upper_inclusive": zone.upper_inclusive,
    }


def _point_changed(previous: Any, current: Any) -> bool:
    return any(
        getattr(previous, field) != getattr(current, field)
        for field in (
            "hr_zone",
            "pace_zone",
            "power_zone",
            "cadence_band",
            "movement_state",
        )
    ) or bool(current.segment_break_before)


def transition_preserving_indices(
    points: tuple[Any, ...] | list[Any],
    max_points: int,
) -> list[int]:
    """Bound presentation points while prioritising semantic transitions."""

    count = len(points)
    if count <= max_points:
        return list(range(count))
    endpoints = [0, count - 1]
    transitions = [
        index for index in range(1, count) if _point_changed(points[index - 1], points[index])
    ]
    neighbors: list[int] = []
    for index in transitions:
        neighbors.extend([index - 1, index + 1])
    selected: list[int] = []
    for index in (*endpoints, *transitions, *neighbors):
        if 0 <= index < count and index not in selected:
            selected.append(index)
        if len(selected) >= max_points:
            return sorted(selected)
    remaining = max_points - len(selected)
    if remaining > 0:
        for step in range(remaining * 2 + 1):
            index = round(step * (count - 1) / max(remaining * 2, 1))
            if index not in selected:
                selected.append(index)
            if len(selected) >= max_points:
                break
    return sorted(selected)


def intensity_resource(
    bundle: ActivityIntensityBundle,
    *,
    max_points: int = 2000,
) -> dict[str, Any]:
    analysis = bundle.analysis
    point_indices = transition_preserving_indices(analysis.points, max_points)
    selected_points = [analysis.points[index] for index in point_indices]
    eligible = analysis.timeline.eligible_duration_s
    summary_duration = bundle.summary_duration_s
    timeline_coverage = (
        min(eligible / summary_duration, 1.0)
        if summary_duration is not None and summary_duration > 0
        else None
    )
    metric_resources: list[dict[str, Any]] = []
    for metric in bundle.metrics:
        duration_key = "power" if metric.key in ("running_power", "cycling_power") else metric.key
        durations = analysis.metrics[duration_key]
        coverage = durations.observed_s / eligible if eligible > 0 else None
        metric_resources.append(
            {
                "key": metric.key,
                "state": metric.state,
                "unit": metric.unit,
                "direction": metric.direction,
                "basis": _basis_resource(metric.basis),
                "zones": [_zone_resource(zone) for zone in metric.zones],
                "time_in_zone": [
                    {
                        "zone_key": zone.key,
                        "duration_s": durations.zone_seconds.get(zone.key, 0.0),
                        "ratio": (
                            durations.zone_seconds.get(zone.key, 0.0) / durations.observed_s
                            if durations.observed_s > 0
                            else None
                        ),
                    }
                    for zone in metric.zones
                ],
                "data_coverage": coverage,
                "observed_duration_s": durations.observed_s,
                "unclassified_duration_s": durations.unclassified_s,
                "missing_reason": metric.missing_reason,
            }
        )

    run_walk = analysis.run_walk
    return cast(
        dict[str, Any],
        ensure_json_safe(
            {
                "activity_id": bundle.activity_id,
                "sport": bundle.sport,
                "algorithm_version": C.ACTIVITY_INTENSITY_ALGORITHM_VERSION,
                "timeline": {
                    "source_point_count": analysis.timeline.source_point_count,
                    "returned_point_count": len(selected_points),
                    "downsampled": len(selected_points) < len(analysis.points),
                    "elapsed_span_s": analysis.timeline.elapsed_span_s,
                    "eligible_duration_s": eligible,
                    "summary_duration_s": summary_duration,
                    "coverage": timeline_coverage,
                    "gap_s": analysis.timeline.gap_s,
                    "invalid_interval_count": analysis.timeline.invalid_interval_count,
                    "max_gap_s": C.ACTIVITY_INTENSITY_MAX_GAP_S,
                },
                "metrics": metric_resources,
                "run_walk": {
                    "state": run_walk.state,
                    "classifier_version": C.RUN_WALK_CLASSIFIER_VERSION,
                    "running_s": run_walk.running_s,
                    "walking_s": run_walk.walking_s,
                    "stopped_s": run_walk.stopped_s,
                    "unknown_s": run_walk.unknown_s,
                    "gap_s": run_walk.gap_s,
                    "denominator_s": run_walk.denominator_s,
                    "running_ratio": run_walk.running_ratio,
                    "walking_ratio": run_walk.walking_ratio,
                    "transition_count": run_walk.transition_count,
                    "classified_coverage": run_walk.classified_coverage,
                    "quality": (
                        "unsupported"
                        if run_walk.state == "unsupported"
                        else "partial"
                        if (
                            run_walk.classified_coverage is not None
                            and run_walk.classified_coverage
                            < C.ACTIVITY_INTENSITY_PARTIAL_COVERAGE
                        )
                        or run_walk.reason
                        in {
                            "cadence_not_provided",
                            "cadence_semantics_unverified",
                            "classified_coverage_below_threshold",
                        }
                        else "current"
                        if run_walk.classified_coverage is not None
                        else "missing"
                    ),
                    "reason": run_walk.reason,
                },
                "points": [
                    {
                        "timestamp": point.timestamp.isoformat(),
                        "elapsed_s": point.elapsed_s,
                        "hr_zone": point.hr_zone,
                        "pace_zone": point.pace_zone,
                        "power_zone": point.power_zone,
                        "cadence_band": point.cadence_band,
                        "movement_state": point.movement_state,
                        "segment_break_before": point.segment_break_before,
                    }
                    for point in selected_points
                ],
                "warnings": list(bundle.warnings),
                "provenance": {
                    "source_owner": "canonical activity_records and dated source evidence",
                    "formula_owner": "opentrainer.analysis.intensity",
                    "as_of": _local_date(bundle.start_time).isoformat(),
                },
            }
        ),
    )


def get_activity_intensity(
    config: Config,
    activity_id: int,
    *,
    max_points: int = 2000,
) -> dict[str, Any]:
    return intensity_resource(
        load_activity_intensity(config, activity_id),
        max_points=max_points,
    )
