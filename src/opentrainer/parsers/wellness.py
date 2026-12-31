"""Parse Garmin daily wellness JSON into daily_wellness row dict."""

from __future__ import annotations

import json
from typing import Any


def parse_daily_wellness(data: dict[str, Any]) -> dict[str, Any]:
    """Project only the Garmin API-owned daily wellness fields.

    Sleep stages and duration are owned by Sleep FIT captures. Garmin's API
    payload is still preserved verbatim in ``raw_json`` and the raw archive,
    but replaying it must not manufacture a second owner for those columns.
    """

    return {
        "date": data.get("calendarDate"),
        "resting_hr": data.get("restingHeartRate"),
        "max_hr": data.get("maxHeartRate"),
        "min_hr": data.get("minHeartRate"),
        "avg_stress": data.get("averageStressLevel"),
        "body_battery_high": data.get("bodyBatteryHighestValue"),
        "body_battery_low": data.get("bodyBatteryLowestValue"),
        "steps": data.get("totalSteps"),
        "floors_climbed": data.get("floorsAscended"),
        "distance_m": data.get("totalDistanceMeters"),
        "calories_active": data.get("activeKilocalories"),
        "calories_bmr": data.get("bmrKilocalories"),
        "avg_respiration": data.get("avgWakingRespirationValue"),
        "sleep_score": data.get("sleepScore"),
        "sleep_avg_spo2": data.get("averageSpo2"),
        "skin_temp_deviation_c": data.get("skinTempDeviationCelsius"),
        "raw_json": json.dumps(data, ensure_ascii=False),
    }


def parse_api_sleep(data: dict[str, Any]) -> dict[str, Any]:
    """Project Garmin's sleep API response, stages and duration included.

    Garmin Connect has returned both a flat response and a response wrapped in
    ``dailySleepDTO``.

    Sleep FIT is still the better source for stages — it carries per-minute
    segments where the API carries rounded totals — and a night FIT covers
    keeps its FIT values; :func:`project_sleep_payload` drops these fields when
    ``sleep_segments`` already holds that night. But FIT was briefly treated as
    the *sole* owner, and on a watch that cannot be mounted for FIT export
    (macOS sees an MTP device, not a disk) that left the columns permanently
    null while this payload carried the values every single night. A better
    source that is unobtainable is not a source.
    """

    daily = data.get("dailySleepDTO")
    if not isinstance(daily, dict):
        daily = data

    scores = daily.get("sleepScores")
    if not isinstance(scores, dict):
        scores = data.get("sleepScores")
    overall = scores.get("overall") if isinstance(scores, dict) else None
    score = overall.get("value") if isinstance(overall, dict) else None
    if score is None:
        score = daily.get("sleepScore")
    if score is None:
        score = data.get("sleepScore")

    average_spo2 = daily.get("averageSpO2Value")
    if average_spo2 is None:
        average_spo2 = daily.get("averageSpo2")
    if average_spo2 is None:
        average_spo2 = data.get("averageSpO2Value")
    if average_spo2 is None:
        average_spo2 = data.get("averageSpo2")

    skin_temperature = daily.get("skinTempDeviationCelsius")
    if skin_temperature is None:
        skin_temperature = daily.get("skinTempDeviationC")
    if skin_temperature is None:
        skin_temperature = data.get("skinTempDeviationCelsius")
    if skin_temperature is None:
        skin_temperature = data.get("skinTempDeviationC")

    def seconds(*names: str) -> int | None:
        for name in names:
            for source in (daily, data):
                value = source.get(name)
                if isinstance(value, int | float) and not isinstance(value, bool):
                    return int(value)
        return None

    # sleepTimeSeconds is Garmin's measured total and already excludes awake
    # time; the stage columns are reported separately and may be absent on
    # devices that do not stage sleep.
    duration = seconds("sleepTimeSeconds", "sleepingSeconds")

    return {
        "date": daily.get("calendarDate") or data.get("calendarDate"),
        "sleep_score": score,
        "sleep_avg_spo2": average_spo2,
        "sleep_duration_s": duration,
        "sleep_deep_s": seconds("deepSleepSeconds"),
        "sleep_light_s": seconds("lightSleepSeconds"),
        "sleep_rem_s": seconds("remSleepSeconds"),
        "sleep_awake_s": seconds("awakeSleepSeconds"),
        "skin_temp_deviation_c": skin_temperature,
    }
