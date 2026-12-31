"""Shared test fixtures that materialize synthetic binary inputs at runtime."""

import os
import struct
from datetime import UTC, datetime
from pathlib import Path

import pytest

# Rich decides whether to emit colour when its Console is constructed, which
# happens at import time in opentrainer.cli — before any fixture could run. CI
# runners advertise a terminal and a local shell usually does not, so escapes
# appear only on CI, landing *inside* words (`--dry-run` becomes
# `-\x1b[0m\x1b[1;36m-dry`) and breaking assertions that read fine locally.
# Setting this before the first import keeps command output plain everywhere.
os.environ.setdefault("NO_COLOR", "1")
os.environ.setdefault("TERM", "dumb")

_FIT_EPOCH_UNIX = 631_065_600
_FIT_CRC_TABLE = (
    0x0000,
    0xCC01,
    0xD801,
    0x1400,
    0xF001,
    0x3C00,
    0x2800,
    0xE401,
    0xA001,
    0x6C00,
    0x7800,
    0xB401,
    0x5000,
    0x9C01,
    0x8801,
    0x4400,
)

def _fit_crc(data: bytes, value: int = 0) -> int:
    for byte in data:
        low = _FIT_CRC_TABLE[value & 0xF]
        value = (value >> 4) & 0x0FFF
        value ^= low ^ _FIT_CRC_TABLE[byte & 0xF]
        high = _FIT_CRC_TABLE[value & 0xF]
        value = (value >> 4) & 0x0FFF
        value ^= high ^ _FIT_CRC_TABLE[(byte >> 4) & 0xF]
    return value

def _fit_definition(
    local_message: int,
    global_message: int,
    fields: tuple[tuple[int, int, int], ...],
) -> bytes:
    header = bytes((0x40 | local_message, 0, 0))
    field_definitions = b"".join(bytes(field) for field in fields)
    return (
        header
        + struct.pack("<H", global_message)
        + bytes((len(fields),))
        + field_definitions
    )

def _fit_data(local_message: int, format_string: str, *values: int) -> bytes:
    return bytes((local_message,)) + struct.pack(format_string, *values)

def _synthetic_activity_fit() -> bytes:
    """Build a transparent, location-free FIT activity with fictional values."""

    timestamp = (
        int(datetime(2020, 1, 1, tzinfo=UTC).timestamp()) - _FIT_EPOCH_UNIX
    )
    data = b""

    # file_id: activity, fictional Garmin product 1.
    data += _fit_definition(
        0,
        0,
        ((0, 1, 0x00), (1, 2, 0x84), (2, 2, 0x84), (4, 4, 0x86)),
    )
    data += _fit_data(0, "<BHHI", 4, 1, 1, timestamp)

    # Two location-free record messages: timestamp, altitude, HR, cadence,
    # distance, speed, power, and temperature.
    data += _fit_definition(
        1,
        20,
        (
            (253, 4, 0x86),
            (2, 2, 0x84),
            (3, 1, 0x02),
            (4, 1, 0x02),
            (5, 4, 0x86),
            (6, 2, 0x84),
            (7, 2, 0x84),
            (13, 1, 0x01),
        ),
    )
    data += _fit_data(1, "<IHBBIHHb", timestamp, 2500, 140, 82, 0, 3000, 210, 20)
    data += _fit_data(
        1,
        "<IHBBIHHb",
        timestamp + 60,
        2505,
        145,
        84,
        30_000,
        3100,
        220,
        21,
    )

    data += _fit_definition(
        2,
        19,
        (
            (253, 4, 0x86),
            (2, 4, 0x86),
            (7, 4, 0x86),
            (8, 4, 0x86),
            (9, 4, 0x86),
            (13, 2, 0x84),
            (15, 1, 0x02),
            (16, 1, 0x02),
            (25, 1, 0x00),
        ),
    )
    data += _fit_data(
        2,
        "<IIIIIHBBB",
        timestamp + 60,
        timestamp,
        60_000,
        60_000,
        30_000,
        3000,
        142,
        150,
        1,
    )

    data += _fit_definition(
        3,
        18,
        (
            (253, 4, 0x86),
            (2, 4, 0x86),
            (5, 1, 0x00),
            (6, 1, 0x00),
            (7, 4, 0x86),
            (8, 4, 0x86),
            (9, 4, 0x86),
            (11, 2, 0x84),
            (14, 2, 0x84),
            (16, 1, 0x02),
            (17, 1, 0x02),
            (18, 1, 0x02),
        ),
    )
    data += _fit_data(
        3,
        "<IIBBIIIHHBBB",
        timestamp + 60,
        timestamp,
        1,
        0,
        60_000,
        60_000,
        30_000,
        25,
        3000,
        142,
        150,
        83,
    )

    header = (
        bytes((12, 0x10))
        + struct.pack("<H", 2132)
        + struct.pack("<I", len(data))
        + b".FIT"
    )
    body = header + data
    payload = body + struct.pack("<H", _fit_crc(body))
    assert _fit_crc(payload) == 0
    return payload

@pytest.fixture
def synthetic_fit_file(tmp_path: Path) -> Path:
    """Materialize a fully synthetic FIT input outside the Git worktree."""

    destination = tmp_path / "sample_activity.fit"
    destination.write_bytes(_synthetic_activity_fit())
    return destination
