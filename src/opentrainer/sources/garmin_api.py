"""Garmin Connect API wrapper using `python-garminconnect`.

Thin wrapper that:
- Pulls password from Keychain.
- Persists garth tokens on disk so subsequent runs skip the login flow
  (avoids Garmin's aggressive 429 rate limit on repeated SSO logins).
- Supports MFA via a caller-supplied prompt callback.
- Paginates activities list.
- Returns raw dicts (caller does parsing).
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime
from pathlib import Path

from garminconnect import Garmin, GarminConnectAuthenticationError

from opentrainer.auth import get_password

DEFAULT_TOKEN_DIR = Path.home() / ".opentrainer" / "garth_tokens"


class GarminAPI:
    def __init__(self, client: Garmin) -> None:
        self.client = client

    @classmethod
    def login(
        cls,
        email: str,
        *,
        prompt_mfa: Callable[[], str] | None = None,
        token_dir: Path = DEFAULT_TOKEN_DIR,
    ) -> GarminAPI:
        token_dir = Path(token_dir)
        token_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Token files grant account access. POSIX honours directory modes, so
        # also repair an existing directory that may have been created under a
        # permissive umask. Windows ACLs are inherited and chmod cannot express
        # an equivalent owner-only ACL portably, so leave them to the OS.
        if os.name == "posix":
            token_dir.chmod(0o700)

        # A scheduled launchd sync can run during macOS dark wake, when Keychain
        # refuses any access that might require UI.  Resume a valid cached Garmin
        # session without touching Keychain; only request the password when the
        # token store is absent or Garmin rejects the cached session.
        has_cached_token = any(
            not entry.is_symlink() and entry.is_file()
            for entry in token_dir.iterdir()
        )
        client: Garmin
        if has_cached_token:
            token_client = Garmin(email, None, prompt_mfa=prompt_mfa)
            try:
                token_client.login(tokenstore=str(token_dir))
            except GarminConnectAuthenticationError:
                client = cls._login_with_password(
                    email,
                    prompt_mfa=prompt_mfa,
                    token_dir=token_dir,
                )
            else:
                client = token_client
        else:
            client = cls._login_with_password(
                email,
                prompt_mfa=prompt_mfa,
                token_dir=token_dir,
            )
        if os.name == "posix":
            # garth currently writes token JSON files directly in token_dir.
            # Secure those exact files without recursively changing user data.
            for token_file in token_dir.iterdir():
                if token_file.is_file() and not token_file.is_symlink():
                    token_file.chmod(0o600)
        return cls(client)

    @staticmethod
    def _login_with_password(
        email: str,
        *,
        prompt_mfa: Callable[[], str] | None,
        token_dir: Path,
    ) -> Garmin:
        """Use Keychain only when a cached token cannot authenticate."""

        password = get_password(email)
        if password is None:
            raise RuntimeError(
                f"No password in Keychain for {email}. Run `opentrainer init`."
            )
        client = Garmin(email, password, prompt_mfa=prompt_mfa)
        client.login(tokenstore=str(token_dir))
        return client

    # ----- activities -----

    def get_activities_since(self, since: date, page_size: int = 50) -> Iterator[dict]:
        start = 0
        while True:
            batch = self.client.get_activities(start, page_size)
            if not batch:
                return
            for a in batch:
                # Garmin returns newest first; stop once we hit `since`.
                start_iso = a.get("startTimeGMT") or a.get("startTimeLocal", "")
                if start_iso and start_iso[:10] < since.isoformat():
                    return
                yield a
            start += page_size

    def get_activity_details(self, activity_id: int) -> dict:
        return self.client.get_activity(activity_id)

    # ----- per-activity streams (Phase B) -----

    def get_activity_streams(
        self, activity_id: int, maxchart: int = 2000, maxpoly: int = 4000
    ) -> dict:
        """Per-second metric streams (/activity/<id>/details).

        Distinct from get_activity_details above, which hits the summary endpoint.
        Returns metricDescriptors + activityDetailMetrics.
        """
        return self.client.get_activity_details(activity_id, maxchart, maxpoly)

    def get_activity_typed_splits(self, activity_id: int) -> dict:
        return self.client.get_activity_typed_splits(activity_id)

    def get_activity_hr_zones(self, activity_id: int) -> dict:
        return self.client.get_activity_hr_in_timezones(activity_id)

    # ----- lactate threshold (Phase A) -----

    def get_lactate_threshold_latest(self) -> dict | None:
        """Current LT snapshot: speed_and_heart_rate{heartRate, speed} + power{FTP}."""
        return self.client.get_lactate_threshold(latest=True)

    def get_lactate_threshold_range(self, start: date, end: date) -> dict | None:
        """LT-speed history over [start, end] (<=366 days; caller enforces the cap).

        Returns {"speed": [{updatedDate, value, series}, ...]}.
        """
        return self.client.get_lactate_threshold(
            latest=False,
            start_date=start.isoformat(),
            end_date=end.isoformat(),
            aggregation="daily",
        )

    def get_activity_original_fit(self, activity_id: int) -> bytes:
        """Original uploaded activity file (a .zip containing the .fit).

        Raises on download failure so the caller's with_backoff can retry transient
        errors (e.g. 429); the caller isolates a final per-activity failure.
        """
        return self.client.download_activity(
            activity_id, dl_fmt=Garmin.ActivityDownloadFormat.ORIGINAL
        )

    # ----- daily metrics -----

    def get_daily_wellness(self, day: date) -> dict:
        return self.client.get_user_summary(day.isoformat())

    def get_sleep(self, day: date) -> dict:
        return self.client.get_sleep_data(day.isoformat())

    def get_hrv(self, day: date) -> dict | None:
        return self.client.get_hrv_data(day.isoformat())

    def get_training_status(self, day: date) -> dict | None:
        return self.client.get_training_status(day.isoformat())

    def get_intraday_hr(self, day: date) -> dict:
        return self.client.get_heart_rates(day.isoformat())

    def get_intraday_stress(self, day: date) -> dict:
        return self.client.get_stress_data(day.isoformat())

    def get_intraday_spo2(self, day: date) -> dict:
        return self.client.get_spo2_data(day.isoformat())

    def get_personal_records(self) -> list[dict]:
        return self.client.get_personal_record() or []

    def get_badges(self) -> list[dict]:
        return self.client.get_earned_badges() or []


# ----- intraday payload extractors -----
#
# Kept as module-level pure functions so they can be reused by the daily-sync
# orchestrator AND by the reparse path (which only has the raw JSON on disk).
#
# Real Garmin intraday payloads encode the timestamp as Unix milliseconds
# (e.g. `[1780070400000, 59]`). Older fixtures and tests pass already-ISO
# strings; we accept either so we don't break those callers.


def _normalize_ts(ts: int | float | str | None) -> str | None:
    """Coerce a timestamp into ISO-8601 UTC.

    Real payloads use integer Unix milliseconds. Some hand-crafted fixtures
    already pass an ISO string. We return None for missing/invalid input so
    the row is dropped upstream.
    """
    if ts is None:
        return None
    if isinstance(ts, str):
        candidate = ts.strip()
        # Garmin sometimes sends the epoch as a *string* of digits. Returning
        # it unchanged wrote 8,442 rows keyed "1779465600000" alongside ISO
        # ones, where they sort before every real date and fall outside every
        # range query — the data was present and unreachable.
        if not candidate.lstrip("-").isdigit():
            return candidate
        ts = candidate
    try:
        return datetime.fromtimestamp(int(ts) / 1000, tz=UTC).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def extract_hr_values(payload: dict) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    for entry in (payload.get("heartRateValues") or []):
        if not entry or len(entry) < 2 or entry[1] is None:
            continue
        # Garmin uses 0 to mean "no reading"; drop it.
        try:
            hr = int(entry[1])
        except (TypeError, ValueError):
            continue
        if hr <= 0:
            continue
        iso = _normalize_ts(entry[0])
        if iso is not None:
            out.append((iso, hr))
    return out


def extract_stress_values(payload: dict) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    for entry in (payload.get("stressValuesArray") or []):
        if not entry or len(entry) < 2 or entry[1] is None:
            continue
        try:
            v = int(entry[1])
        except (TypeError, ValueError):
            continue
        # Garmin uses -1 / -2 to encode "no data" / "device off"; 0 is unusable.
        if v <= 0:
            continue
        iso = _normalize_ts(entry[0])
        if iso is not None:
            out.append((iso, v))
    return out


def extract_spo2_values(payload: dict) -> list[tuple[str, int]]:
    # Real key is `spO2HourlyAverages` (capital O). Older fixtures and the
    # initial draft used lowercase `spo2HourlyAverages`. Accept both, and fall
    # back to `spO2SingleValues` for higher-resolution data when hourly is
    # absent.
    values = (
        payload.get("spO2HourlyAverages")
        or payload.get("spo2HourlyAverages")
        or payload.get("spO2SingleValues")
        or payload.get("spo2SingleValues")
        or []
    )
    out: list[tuple[str, int]] = []
    for entry in values:
        if not entry or len(entry) < 2 or entry[1] is None:
            continue
        try:
            v = int(entry[1])
        except (TypeError, ValueError):
            continue
        if v <= 0:
            continue
        iso = _normalize_ts(entry[0])
        if iso is not None:
            out.append((iso, v))
    return out
