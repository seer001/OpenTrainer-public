"""Parse Garmin training status JSON into training_status_daily row dict."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def is_empty_training_status_row(row: Mapping[str, Any]) -> bool:
    """Return whether a parsed response contains no training-status observation.

    Garmin can return the normal outer response envelope before the current
    day's status is available.  In that case every projected field, including
    the date, is ``None``.  Zero and ``False`` remain real observations.
    """

    return all(
        value is None
        for field, value in row.items()
        if field != "date"
    )


def parse_training_status(data: dict[str, Any]) -> dict[str, Any]:
    """Map Garmin training-status payload to a `training_status_daily` row.

    Real payload structure:

      data['mostRecentTrainingStatus']['latestTrainingStatusData'][<deviceId>] =
          {calendarDate, trainingStatusFeedbackPhrase, acuteTrainingLoadDTO, ...}
      data['mostRecentVO2Max']['generic']['vo2MaxValue']  -> running
      data['mostRecentVO2Max']['cycling']['vo2MaxValue']  -> cycling

    `latestTrainingStatusData` is a dict keyed by device ID. We take the first
    device entry — normally there's only one primary device per user, and if
    there are several Garmin still returns one as the "latest".

    Older flat fixtures (top-level `trainingStatus`, `acuteLoad`, etc.) are
    still supported as a fallback.
    """
    mts = (data.get("mostRecentTrainingStatus") or {}).get("latestTrainingStatusData") or {}
    device_data: dict[str, Any] = next(iter(mts.values()), {}) if mts else {}
    acwr = device_data.get("acuteTrainingLoadDTO") or {}
    vo2 = data.get("mostRecentVO2Max") or {}

    return {
        "date": (
            device_data.get("calendarDate")
            or data.get("calendarDate")
        ),
        "training_status": (
            device_data.get("trainingStatusFeedbackPhrase")
            or data.get("trainingStatus")
        ),
        "acute_load": (
            acwr.get("dailyTrainingLoadAcute")
            if acwr else data.get("acuteLoad")
        ),
        "chronic_load": (
            acwr.get("dailyTrainingLoadChronic")
            if acwr else data.get("chronicLoad")
        ),
        "load_ratio": (
            acwr.get("dailyAcuteChronicWorkloadRatio")
            if acwr else data.get("loadRatio")
        ),
        "vo2max_running": (
            (vo2.get("generic") or {}).get("vo2MaxValue")
            or data.get("vO2MaxRunning")
        ),
        "vo2max_cycling": (
            (vo2.get("cycling") or {}).get("vo2MaxValue")
            or data.get("vO2MaxCycling")
        ),
        # The /trainingstatus endpoint doesn't return LT, FTP, endurance,
        # hill, or race-predictor fields. Leave None — they come from other
        # endpoints we don't sync yet.
        "lactate_threshold_hr": data.get("lactateThresholdHeartRate"),
        "lt_pace": data.get("lactateThresholdSpeed"),
        "ftp_w": data.get("ftpAutoDetected"),
        "cycling_lt_w": data.get("cyclingLactateThresholdPower"),
        "endurance_score": data.get("enduranceScore"),
        "hill_score": data.get("hillScore"),
        "race_predictor_5k_s": (data.get("racePredictor") or {}).get("time5K"),
        "race_predictor_10k_s": (data.get("racePredictor") or {}).get("time10K"),
        "race_predictor_hm_s": (data.get("racePredictor") or {}).get("timeHM"),
        "race_predictor_m_s": (data.get("racePredictor") or {}).get("timeM"),
    }
