"""Unit tests for sleep FIT parsing helpers.

We don't (yet) have a real Sleep FIT fixture, so these tests cover the
pure-Python aggregation helper and the level enum mapping. Full I/O coverage
will land via a real watch dump during T24.
"""

from opentrainer.parsers.sleep import (
    _LEVEL_LABEL,
    aggregate_sleep_durations,
)


def test_aggregate_durations_sums_per_label():
    segments = [
        {"start_time": "2026-05-01T22:00:00+00:00", "sleep_level": 2, "label": "light"},
        {"start_time": "2026-05-01T22:30:00+00:00", "sleep_level": 3, "label": "deep"},
        {"start_time": "2026-05-01T23:00:00+00:00", "sleep_level": 4, "label": "rem"},
        {"start_time": "2026-05-01T23:20:00+00:00", "sleep_level": 1, "label": "awake"},
    ]
    totals = aggregate_sleep_durations(segments)
    assert totals["light"] == 30 * 60
    assert totals["deep"] == 30 * 60
    assert totals["rem"] == 20 * 60
    # last segment has no duration boundary, so awake contributes 0
    assert totals["awake"] == 0


def test_aggregate_empty_returns_empty():
    assert aggregate_sleep_durations([]) == {}


def test_aggregate_sums_repeated_labels():
    """Two non-adjacent 'light' segments should both count toward the total."""
    segments = [
        {"start_time": "2026-05-01T22:00:00+00:00", "sleep_level": 2, "label": "light"},
        {"start_time": "2026-05-01T22:20:00+00:00", "sleep_level": 3, "label": "deep"},
        {"start_time": "2026-05-01T22:50:00+00:00", "sleep_level": 2, "label": "light"},
        {"start_time": "2026-05-01T23:30:00+00:00", "sleep_level": 1, "label": "awake"},
    ]
    totals = aggregate_sleep_durations(segments)
    assert totals["light"] == (20 + 40) * 60
    assert totals["deep"] == 30 * 60
    assert totals["awake"] == 0


def test_level_label_enum_complete():
    assert _LEVEL_LABEL[0] == "unmeasurable"
    assert _LEVEL_LABEL[1] == "awake"
    assert _LEVEL_LABEL[2] == "light"
    assert _LEVEL_LABEL[3] == "deep"
    assert _LEVEL_LABEL[4] == "rem"
