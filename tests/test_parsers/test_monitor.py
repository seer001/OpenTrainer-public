"""Unit tests for monitor FIT parsing helpers.

We have no real Monitor FIT fixture yet, so these tests stub `fitparse.FitFile`
with hand-crafted messages. Full I/O coverage will land via a real watch dump
during T24. See docs for the known coverage gap.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from opentrainer.parsers.monitor import (
    parse_monitor_hr,
    parse_monitor_respiration,
    parse_monitor_stress,
)


@dataclass
class _FakeField:
    name: str | None
    value: object
    def_num: int = 0


class _FakeMsg:
    def __init__(self, fields: dict):
        self.fields = [_FakeField(name=k, value=v) for k, v in fields.items()]


class _FakeFitFile:
    def __init__(self, by_name: dict[str, list[dict]]):
        self._by_name = by_name

    def parse(self) -> None:
        return None

    def get_messages(self, name: str):
        for fields in self._by_name.get(name, []):
            yield _FakeMsg(fields)


def _make_fitfile_factory(by_name: dict[str, list[dict]]):
    def _factory(_path: str):
        return _FakeFitFile(by_name)
    return _factory


def test_parse_monitor_hr_yields_monitoring_samples():
    msgs = {
        "monitoring": [
            {
                "timestamp": datetime(2026, 5, 1, 12, 0, tzinfo=UTC),
                "heart_rate": 72,
            },
            {
                "timestamp": datetime(2026, 5, 1, 12, 1, tzinfo=UTC),
                "heart_rate": 75,
            },
            {
                # missing timestamp — should be dropped
                "heart_rate": 80,
            },
            {
                # missing HR — should be dropped
                "timestamp": datetime(2026, 5, 1, 12, 2, tzinfo=UTC),
            },
        ],
    }
    with patch(
        "opentrainer.parsers.monitor.fitparse.FitFile",
        side_effect=_make_fitfile_factory(msgs),
    ):
        out = list(parse_monitor_hr(Path("dummy.fit")))
    assert out == [
        ("2026-05-01T12:00:00+00:00", 72),
        ("2026-05-01T12:01:00+00:00", 75),
    ]


def test_parse_monitor_hr_includes_monitoring_hr_data():
    msgs = {
        "monitoring": [],
        "monitoring_hr_data": [
            {
                "timestamp": datetime(2026, 5, 1, 12, 0, tzinfo=UTC),
                "heart_rate": 60,
            },
        ],
    }
    with patch(
        "opentrainer.parsers.monitor.fitparse.FitFile",
        side_effect=_make_fitfile_factory(msgs),
    ):
        out = list(parse_monitor_hr(Path("dummy.fit")))
    assert out == [("2026-05-01T12:00:00+00:00", 60)]


def test_parse_monitor_stress_drops_negative_values():
    msgs = {
        "stress_level": [
            {
                "stress_level_time": datetime(2026, 5, 1, 12, 0, tzinfo=UTC),
                "stress_level_value": 42,
            },
            {
                "stress_level_time": datetime(2026, 5, 1, 12, 3, tzinfo=UTC),
                "stress_level_value": -1,  # invalid sample
            },
            {
                # falls back to `timestamp` field
                "timestamp": datetime(2026, 5, 1, 12, 6, tzinfo=UTC),
                "stress_level_value": 30,
            },
        ],
    }
    with patch(
        "opentrainer.parsers.monitor.fitparse.FitFile",
        side_effect=_make_fitfile_factory(msgs),
    ):
        out = list(parse_monitor_stress(Path("dummy.fit")))
    assert out == [
        ("2026-05-01T12:00:00+00:00", 42),
        ("2026-05-01T12:06:00+00:00", 30),
    ]


def test_parse_monitor_respiration_drops_non_positive():
    msgs = {
        "respiration_rate": [
            {
                "timestamp": datetime(2026, 5, 1, 7, 0, tzinfo=UTC),
                "respiration_rate": 14.2,
            },
            {
                "timestamp": datetime(2026, 5, 1, 7, 1, tzinfo=UTC),
                "respiration_rate": 0,  # invalid
            },
        ],
    }
    with patch(
        "opentrainer.parsers.monitor.fitparse.FitFile",
        side_effect=_make_fitfile_factory(msgs),
    ):
        out = list(parse_monitor_respiration(Path("dummy.fit")))
    assert out == [("2026-05-01T07:00:00+00:00", 14.2)]
