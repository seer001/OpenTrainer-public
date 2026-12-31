"""Provider-neutral activity identity.

Two things were conflated before this module existed:

*Write precedence* — how authoritative a writer is for a given column — is
owned by :class:`opentrainer.sync.upsert.Source` and is unchanged. A FIT
file still beats an API response column by column.

*Provider identity* — which service or file an activity actually came from —
is owned here. It is what deduplication and provenance need, and it is the
thing that used to be hardcoded as ``garmin_activity_id``.

Adding a provider is an entry in :data:`KNOWN_SOURCES` plus an adapter. It is
deliberately not a schema migration: the ``source`` column is open text.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

# Descriptive, not enforced by the schema. A source outside this set is
# accepted; it just has no documented semantics yet.
KNOWN_SOURCES: dict[str, str] = {
    "garmin": "Garmin Connect API",
    "strava": "Strava API",
    "fit": "FIT file (watch, USB or upload)",
    "gpx": "GPX upload",
    "tcx": "TCX upload",
    "manual": "Entered by hand",
    "demo": "Synthetic demo dataset — never a real measurement",
    "e2e": "Browser test fixture",
    "file": "File upload of an unrecorded format",
    "unknown": "Predates provider identity; provider not recoverable",
}

# Which provider wins when two of them describe the same workout. Higher is
# richer: a FIT file carries per-second streams and running dynamics that a
# Strava summary does not, and Strava carries none of the wellness context
# Garmin does. Manual entry ranks lowest because it is a fallback, not a
# measurement — but it is never *discarded*, only out-ranked for shared columns.
SOURCE_PRECEDENCE: dict[str, int] = {
    "unknown": 0,
    "demo": 0,
    "e2e": 0,
    "manual": 1,
    "file": 2,
    "gpx": 3,
    "tcx": 4,
    "strava": 5,
    "garmin": 6,
    "fit": 7,
}

# Providers disagree about the exact second a workout started: Strava and Garmin
# routinely differ by a second or two for the same file, and rounding differs
# again for uploads. Two activities of the same sport starting inside this
# window are candidates for being the same workout.
START_TIME_TOLERANCE = timedelta(seconds=90)

# ... and must also agree on how long it lasted, within this fraction, so that
# back-to-back intervals are not collapsed into one another.
DURATION_TOLERANCE_RATIO = 0.05


class UnknownSourceError(ValueError):
    """A blank or unusable provider name."""


@dataclass(frozen=True)
class ActivityIdentity:
    """How one provider names one activity."""

    source: str
    source_activity_id: str | None

    def __post_init__(self) -> None:
        if not self.source or not self.source.strip():
            raise UnknownSourceError("source must be a non-empty provider name")


def normalise_identity(source: str, raw_id: object) -> ActivityIdentity:
    """Build an identity from whatever shape a provider hands back.

    Provider ids arrive as ints (Garmin, Strava), strings, or not at all (file
    imports). They are stored as text so no provider's id range can overflow the
    column, and so the comparison is never int-vs-str.
    """
    cleaned = (source or "").strip().lower()
    if not cleaned:
        raise UnknownSourceError("source must be a non-empty provider name")
    if raw_id is None:
        return ActivityIdentity(cleaned, None)
    text = str(raw_id).strip()
    return ActivityIdentity(cleaned, text or None)


def precedence(source: str) -> int:
    """Rank a provider. Unlisted providers sort just above 'unknown'."""
    return SOURCE_PRECEDENCE.get((source or "").strip().lower(), 1)


def prefer(left: str, right: str) -> str:
    """Return whichever provider owns a column both of them supply."""
    return left if precedence(left) >= precedence(right) else right


def _as_datetime(value: str | datetime) -> datetime:
    return value if isinstance(value, datetime) else datetime.fromisoformat(value)


def is_same_workout(
    left_start: str | datetime,
    left_duration_s: float | None,
    left_sport: str | None,
    right_start: str | datetime,
    right_duration_s: float | None,
    right_sport: str | None,
) -> bool:
    """Whether two provider records plausibly describe one workout.

    Deliberately conservative. A false positive silently merges two real
    sessions and loses one of them; a false negative shows a duplicate that a
    person can see and resolve. Given the choice, show the duplicate.
    """
    if (left_sport or "").strip().lower() != (right_sport or "").strip().lower():
        return False
    try:
        start_gap = abs(_as_datetime(left_start) - _as_datetime(right_start))
    except (TypeError, ValueError):
        return False
    if start_gap > START_TIME_TOLERANCE:
        return False
    if left_duration_s is None or right_duration_s is None:
        # Without a duration there is nothing left to separate two sessions that
        # start within ninety seconds of each other, so refuse to claim a match.
        return False
    longer = max(left_duration_s, right_duration_s)
    if longer <= 0:
        return False
    return abs(left_duration_s - right_duration_s) / longer <= DURATION_TOLERANCE_RATIO


def activity_conflict_keys(row: dict[str, object]) -> list[str]:
    """The natural key to upsert an activity row on.

    A provider that assigns ids owns identity outright. A file import has no
    provider id, so it falls back to the pair that has always served that case:
    when this workout started, and what sport it was.
    """
    if row.get("source") and row.get("source_activity_id"):
        return ["source", "source_activity_id"]
    return ["start_time", "sport"]
