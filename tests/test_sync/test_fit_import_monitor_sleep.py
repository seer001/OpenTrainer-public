"""Integration tests for the Monitor + Sleep branches of run_fit_import.

These tests build a fake `mount` directory containing empty .fit files and
patch the parser-layer helpers so we exercise the orchestrator logic without
needing a real watch dump. A separate test using real fixtures will be added
during T24 once watch data is available — known coverage gap.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from unittest.mock import patch

from opentrainer.db.migrate import apply_migrations
from opentrainer.sync.fit_import import run_fit_import


def _empty_fit_envelope(profile_version: int) -> bytes:
    """Minimal structurally valid FIT header; parser calls are mocked below."""

    return bytes((12, 16, profile_version, 0, 0, 0, 0, 0)) + b".FIT"


def _make_mount(tmp_path: Path) -> Path:
    mount = tmp_path / "GARMIN"
    (mount / "Monitor").mkdir(parents=True)
    (mount / "Sleep").mkdir(parents=True)
    (mount / "Monitor" / "m.fit").write_bytes(_empty_fit_envelope(1))
    (mount / "Sleep" / "s.fit").write_bytes(_empty_fit_envelope(2))
    return mount


def test_monitor_branch_inserts_intraday_hr_and_stress(tmp_path: Path):
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)
    mount = _make_mount(tmp_path)
    # Remove the sleep file so this test only exercises the monitor branch
    (mount / "Sleep" / "s.fit").unlink()

    hr_samples = [
        ("2026-05-01T12:00:00+00:00", 70),
        ("2026-05-01T12:01:00+00:00", 72),
    ]
    stress_samples = [("2026-05-01T12:00:00+00:00", 18)]

    with patch(
        "opentrainer.sync.fit_import.parse_monitor_hr",
        return_value=iter(hr_samples),
    ), patch(
        "opentrainer.sync.fit_import.parse_monitor_stress",
        return_value=iter(stress_samples),
    ):
        items = run_fit_import(db_path=db, raw_dir=raw_dir, mount=mount)

    assert items == 1
    with sqlite3.connect(db) as conn:
        hr = conn.execute(
            "SELECT timestamp, hr FROM intraday_hr ORDER BY timestamp"
        ).fetchall()
        assert hr == hr_samples
        stress = conn.execute(
            "SELECT timestamp, stress_score FROM intraday_stress"
        ).fetchall()
        assert stress == stress_samples
        # raw_files row should be marked parsed
        parsed_at = conn.execute(
            "SELECT parsed_at FROM raw_files WHERE source='fit_usb'"
        ).fetchone()[0]
        assert parsed_at is not None


def test_sleep_branch_inserts_segments_and_rolls_up_daily_wellness(tmp_path: Path):
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)
    mount = _make_mount(tmp_path)
    # Remove the monitor file so this test only exercises the sleep branch
    (mount / "Monitor" / "m.fit").unlink()

    segments = [
        {"start_time": "2026-05-01T22:00:00+00:00", "sleep_level": 2, "label": "light"},
        {"start_time": "2026-05-01T22:30:00+00:00", "sleep_level": 3, "label": "deep"},
        {"start_time": "2026-05-01T23:00:00+00:00", "sleep_level": 4, "label": "rem"},
        {"start_time": "2026-05-01T23:20:00+00:00", "sleep_level": 1, "label": "awake"},
    ]

    with patch(
        "opentrainer.sync.fit_import.parse_sleep_levels",
        return_value=segments,
    ):
        items = run_fit_import(db_path=db, raw_dir=raw_dir, mount=mount)

    assert items == 1
    with sqlite3.connect(db) as conn:
        rows = conn.execute(
            "SELECT start_time, sleep_level, label FROM sleep_segments "
            "ORDER BY start_time"
        ).fetchall()
        assert len(rows) == 4
        assert rows[0] == ("2026-05-01T22:00:00+00:00", 2, "light")

        dw = conn.execute(
            "SELECT date, sleep_deep_s, sleep_light_s, sleep_rem_s, "
            "sleep_duration_s FROM daily_wellness"
        ).fetchone()
        assert dw is not None
        assert dw[0] == "2026-05-01"
        assert dw[1] == 30 * 60
        assert dw[2] == 30 * 60
        assert dw[3] == 20 * 60
        assert dw[4] == (30 + 30 + 20) * 60


def test_monitor_and_sleep_idempotent(tmp_path: Path):
    """Re-running with the same files must not duplicate intraday/segments."""
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)
    mount = _make_mount(tmp_path)

    hr_samples = [("2026-05-01T12:00:00+00:00", 70)]
    stress_samples: list[tuple[str, int]] = []
    segments = [
        {"start_time": "2026-05-01T22:00:00+00:00", "sleep_level": 2, "label": "light"},
        {"start_time": "2026-05-01T23:00:00+00:00", "sleep_level": 1, "label": "awake"},
    ]

    def _run() -> int:
        with patch(
            "opentrainer.sync.fit_import.parse_monitor_hr",
            return_value=iter(hr_samples),
        ), patch(
            "opentrainer.sync.fit_import.parse_monitor_stress",
            return_value=iter(stress_samples),
        ), patch(
            "opentrainer.sync.fit_import.parse_sleep_levels",
            return_value=segments,
        ):
            return run_fit_import(db_path=db, raw_dir=raw_dir, mount=mount)

    first = _run()
    second = _run()
    assert first == 2  # one monitor + one sleep file
    # Second pass verifies the existing projections and performs no repair.
    assert second == 0

    with sqlite3.connect(db) as conn:
        n_hr = conn.execute("SELECT COUNT(*) FROM intraday_hr").fetchone()[0]
        n_seg = conn.execute("SELECT COUNT(*) FROM sleep_segments").fetchone()[0]
        n_raw = conn.execute(
            "SELECT COUNT(*) FROM raw_files WHERE source='fit_usb'"
        ).fetchone()[0]
        assert n_hr == 1
        assert n_seg == 2
        assert n_raw == 2


def test_skips_unknown_kind_silently(tmp_path: Path):
    """Stray files outside Activity/Monitor/Sleep are ignored."""
    db = tmp_path / "t.db"
    raw_dir = tmp_path / "raw"
    apply_migrations(db)
    mount = tmp_path / "GARMIN"
    mount.mkdir()
    # Use a real but empty mount: no Activity/Monitor/Sleep subdirs.
    items = run_fit_import(db_path=db, raw_dir=raw_dir, mount=mount)
    assert items == 0
    with sqlite3.connect(db) as conn:
        run = conn.execute(
            "SELECT status, items_synced FROM sync_runs ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert run == ("success", 0)
