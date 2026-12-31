"""Provider identity is the seam every future source depends on."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from opentrainer.sources.identity import (
    ActivityIdentity,
    UnknownSourceError,
    is_same_workout,
    normalise_identity,
    precedence,
    prefer,
)


def test_provider_ids_are_normalised_to_text():
    """Garmin hands back ints and Strava hands back much larger ints."""
    assert normalise_identity("garmin", 20348172993) == ActivityIdentity("garmin", "20348172993")
    assert normalise_identity("strava", "  14921003887 ") == ActivityIdentity(
        "strava", "14921003887"
    )


def test_a_source_without_a_provider_id_is_allowed():
    """File imports have no provider identifier at all."""
    assert normalise_identity("fit", None) == ActivityIdentity("fit", None)
    assert normalise_identity("fit", "   ") == ActivityIdentity("fit", None)


def test_source_names_are_case_and_space_insensitive():
    assert normalise_identity(" Garmin ", 1).source == "garmin"


def test_a_blank_source_is_refused():
    with pytest.raises(UnknownSourceError):
        normalise_identity("   ", 1)
    with pytest.raises(UnknownSourceError):
        ActivityIdentity("", "1")


def test_richer_providers_outrank_poorer_ones():
    # A FIT file carries streams that a Strava summary does not.
    assert prefer("strava", "fit") == "fit"
    # Strava carries no wellness context, so Garmin owns any shared column.
    assert prefer("strava", "garmin") == "garmin"
    # Manual entry is a fallback, not a measurement.
    assert prefer("manual", "strava") == "strava"


def test_an_unlisted_provider_ranks_above_unknown_but_below_everything_else():
    assert precedence("polar") > precedence("unknown")
    assert precedence("polar") <= precedence("file")


class TestCrossSourceMatching:
    """False negatives show a duplicate; false positives destroy a session."""

    start = "2026-08-25T07:00:00+08:00"

    def test_the_same_workout_from_two_providers_matches(self):
        # Strava recorded the same run two seconds later with a rounded duration.
        assert is_same_workout(
            self.start, 3600.0, "running", "2026-08-25T07:00:02+08:00", 3598.0, "running"
        )

    def test_a_different_sport_never_matches(self):
        assert not is_same_workout(self.start, 3600.0, "running", self.start, 3600.0, "cycling")

    def test_a_start_gap_beyond_the_tolerance_does_not_match(self):
        later = datetime.fromisoformat(self.start) + timedelta(minutes=5)
        assert not is_same_workout(self.start, 3600.0, "running", later, 3600.0, "running")

    def test_back_to_back_intervals_are_not_collapsed(self):
        """Same sport, starts a minute apart, but clearly different sessions."""
        later = datetime.fromisoformat(self.start) + timedelta(seconds=60)
        assert not is_same_workout(self.start, 3600.0, "running", later, 600.0, "running")

    def test_a_missing_duration_refuses_to_claim_a_match(self):
        assert not is_same_workout(self.start, None, "running", self.start, 3600.0, "running")

    def test_an_unparseable_timestamp_refuses_to_claim_a_match(self):
        assert not is_same_workout("not-a-time", 3600.0, "running", self.start, 3600.0, "running")

    def test_a_zero_duration_pair_refuses_to_claim_a_match(self):
        assert not is_same_workout(self.start, 0.0, "running", self.start, 0.0, "running")
