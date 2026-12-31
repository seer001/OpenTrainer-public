"""TDD tests for the derived-analysis rebuild service and CLI."""

from __future__ import annotations

import sqlite3
from datetime import date, datetime

import pytest
from typer.testing import CliRunner

import opentrainer.cli as cli
from opentrainer.analysis import rebuild as rebuild_module
from opentrainer.analysis.constants import CURRENT_ALGORITHM_VERSION
from opentrainer.analysis.rebuild import (
    AnalysisSourceChanged,
    AnalysisStillStale,
    HistoricalRebuildRejected,
    ensure_analysis_current,
    run_rebuild,
)
from opentrainer.cli import app
from opentrainer.db.analysis_snapshots import mark_source_data_changed, snapshot_freshness
from opentrainer.db.migrate import (
    SchemaUpgradeRequired,
    current_version,
    required_schema_version,
)
from tests.support import plain_output

runner = CliRunner()


def _seed(cfg) -> None:
    with sqlite3.connect(cfg.db_path) as conn:
        conn.executemany(
            "INSERT INTO activities (source, source_activity_id, start_time, sport, "
            "duration_s, distance_m, avg_hr, max_hr) "
            "VALUES ('garmin', ?, ?, ?, ?, ?, ?, ?)",
            [
                (1, "2026-06-01T06:00:00+00:00", "running", 2700, 10_000, 160, 180),
                (2, "2026-06-02T06:00:00+00:00", "running", 3600, 12_000, 165, 182),
                (3, "2026-06-02T18:00:00+00:00", "cycling", 3600, 30_000, 140, 165),
            ],
        )
        conn.executemany(
            "INSERT INTO daily_wellness (date, resting_hr, sleep_score) VALUES (?, ?, ?)",
            [("2026-06-01", 50, 80), ("2026-06-02", 51, 82), ("2026-06-03", 50, 84)],
        )
        conn.executemany(
            "INSERT INTO hrv_nightly (date, weekly_avg_ms, last_night_avg_ms) VALUES (?, ?, ?)",
            [("2026-06-01", 60, 62), ("2026-06-02", 60, 61), ("2026-06-03", 60, 63)],
        )
        conn.commit()


def test_dry_run_reports_methods_and_does_not_write(cfg) -> None:
    _seed(cfg)
    report = run_rebuild(cfg, dry_run=True, as_of=date(2026, 6, 3))

    assert report.dry_run is True
    assert report.skipped is False
    assert report.activity_count == 3
    assert report.daily_count == 3
    assert report.method_counts["average_hr_fallback"] == 3
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM activity_analysis").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM daily_analysis").fetchone()[0] == 0


@pytest.mark.parametrize("dry_run", [False, True])
def test_rebuild_never_migrates_an_old_schema(cfg, dry_run: bool) -> None:
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.execute("PRAGMA journal_mode = DELETE")
        conn.execute(
            "DELETE FROM schema_version WHERE version = ?",
            (required_schema_version(),),
        )
    before = current_version(cfg.db_path)

    with pytest.raises(SchemaUpgradeRequired) as error:
        run_rebuild(cfg, dry_run=dry_run, as_of=date(2026, 6, 3))

    assert error.value.current_schema_version == required_schema_version() - 1
    assert error.value.required_schema_version == required_schema_version()
    assert current_version(cfg.db_path) == before == required_schema_version() - 1


def test_production_rebuild_is_atomic_and_second_same_inputs_skips(cfg) -> None:
    _seed(cfg)
    first = run_rebuild(cfg, as_of=date(2026, 6, 3))
    assert first.skipped is False
    assert first.changed_activity_count == 0
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM activity_analysis").fetchone()[0] == 3
        assert conn.execute("SELECT COUNT(*) FROM daily_analysis").fetchone()[0] == 3

    second = run_rebuild(cfg, as_of=date(2026, 6, 3))
    assert second.skipped is True
    assert second.changed_activity_count == 0


def test_rebuild_to_next_day_writes_a_current_next_day_snapshot(cfg) -> None:
    _seed(cfg)
    run_rebuild(cfg, as_of=date(2026, 6, 3))

    report = run_rebuild(cfg, as_of=date(2026, 6, 4))

    assert report.skipped is False
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute("SELECT MAX(date) FROM daily_analysis").fetchone() == (
            "2026-06-04",
        )


def test_ensure_current_extends_yesterdays_snapshot_on_d_plus_one(cfg) -> None:
    _seed(cfg)
    run_rebuild(cfg, as_of=date(2026, 6, 3))

    result = ensure_analysis_current(cfg, as_of=date(2026, 6, 4))

    assert result.rebuilt is True
    assert result.freshness["status"] == "current"
    assert result.freshness["latest_snapshot_date"] == "2026-06-04"


def test_ensure_current_skips_same_day_without_building(
    cfg, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(cfg)
    run_rebuild(cfg, as_of=date(2026, 6, 3))

    monkeypatch.setattr(
        rebuild_module,
        "_run_rebuild_locked",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("current snapshot must not rebuild")
        ),
    )

    result = ensure_analysis_current(cfg, as_of=date(2026, 6, 3))

    assert result.rebuilt is False
    assert result.freshness["status"] == "current"


def test_ensure_current_raises_when_rebuild_finishes_still_stale(
    cfg, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(cfg)
    stale = {
        "status": "stale",
        "reasons": ["unresolved_invalidations"],
        "latest_snapshot_date": "2026-06-02",
    }
    monkeypatch.setattr(rebuild_module, "_freshness", lambda *_args, **_kwargs: stale)

    with pytest.raises(AnalysisStillStale) as error:
        ensure_analysis_current(cfg, as_of=date(2026, 6, 3))

    assert error.value.as_of == date(2026, 6, 3)
    assert error.value.freshness == stale
    assert "unresolved_invalidations" in str(error.value)


def test_default_rebuild_uses_local_today_instead_of_latest_activity(cfg) -> None:
    _seed(cfg)

    report = run_rebuild(cfg)
    local_today = datetime.now().astimezone().date()

    assert report.daily_count == (local_today - date(2026, 6, 1)).days + 1
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute("SELECT MAX(date) FROM daily_analysis").fetchone() == (
            local_today.isoformat(),
        )
        assert conn.execute(
            "SELECT COUNT(*) FROM daily_analysis WHERE date > ?", (local_today.isoformat(),)
        ).fetchone() == (0,)


def test_from_date_rebuild_preserves_snapshots_before_window(cfg) -> None:
    _seed(cfg)
    run_rebuild(cfg, as_of=date(2026, 6, 3))
    report = run_rebuild(cfg, from_date=date(2026, 6, 2), as_of=date(2026, 6, 3), force=True)
    assert report.activity_count == 2
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute(
            "SELECT activity_id FROM activity_analysis ORDER BY activity_id"
        ).fetchall() == [(1,), (2,), (3,)]
        assert conn.execute(
            "SELECT date FROM daily_analysis ORDER BY date"
        ).fetchall() == [("2026-06-01",), ("2026-06-02",), ("2026-06-03",)]


def test_exception_rolls_back_partial_snapshot_write(cfg, monkeypatch) -> None:
    _seed(cfg)

    def partial_then_fail(conn, activity_rows, daily_rows, preserve_before=None):
        del daily_rows, preserve_before
        first = next(iter(activity_rows))
        conn.execute(
            "INSERT INTO activity_analysis "
            "(activity_id, algorithm_version, inputs_hash, computed_at) VALUES (?, ?, ?, ?)",
            (
                first["activity_id"],
                first["algorithm_version"],
                first["inputs_hash"],
                first["computed_at"],
            ),
        )
        raise RuntimeError("synthetic rebuild failure")

    monkeypatch.setattr(rebuild_module.snapshot_repo, "rebuild_analysis", partial_then_fail)
    with pytest.raises(RuntimeError, match="synthetic rebuild failure"):
        run_rebuild(cfg, as_of=date(2026, 6, 3), force=True)
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM activity_analysis").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM daily_analysis").fetchone()[0] == 0


def test_source_write_during_build_aborts_publish_and_preserves_marker(
    cfg, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(cfg)
    run_rebuild(cfg, as_of=date(2026, 6, 3))
    with sqlite3.connect(cfg.db_path) as conn:
        before_activity = conn.execute(
            "SELECT activity_id, inputs_hash FROM activity_analysis ORDER BY activity_id"
        ).fetchall()
        before_daily = conn.execute(
            "SELECT date, ctl, atl, tsb FROM daily_analysis ORDER BY date"
        ).fetchall()

    original_build = rebuild_module._build_rows
    raced = False

    def build_then_race(*args, **kwargs):
        nonlocal raced
        output = original_build(*args, **kwargs)
        if not raced:
            raced = True
            with sqlite3.connect(cfg.db_path) as writer:
                writer.execute("UPDATE activities SET avg_hr = 170 WHERE id = 1")
                mark_source_data_changed(writer, reason="deterministic_race_write")
        return output

    monkeypatch.setattr(rebuild_module, "_build_rows", build_then_race)

    with pytest.raises(AnalysisSourceChanged):
        run_rebuild(cfg, as_of=date(2026, 6, 3), force=True)

    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute(
            "SELECT activity_id, inputs_hash FROM activity_analysis ORDER BY activity_id"
        ).fetchall() == before_activity
        assert conn.execute(
            "SELECT date, ctl, atl, tsb FROM daily_analysis ORDER BY date"
        ).fetchall() == before_daily
        assert conn.execute(
            "SELECT reason FROM analysis_invalidations ORDER BY id"
        ).fetchall() == [("deterministic_race_write",)]
        assert conn.execute(
            "SELECT source_revision, built_revision FROM analysis_state WHERE id = 1"
        ).fetchone() == (1, 0)
        freshness = snapshot_freshness(
            conn,
            algorithm_version=CURRENT_ALGORITHM_VERSION,
            to_date=date(2026, 6, 3),
            include_daily=True,
        )
    assert freshness["status"] == "stale"
    assert "deterministic_race_write" in freshness["reasons"]


def test_production_rebuild_refuses_to_rewind_snapshot_or_source_horizon(cfg) -> None:
    _seed(cfg)
    run_rebuild(cfg, as_of=date(2026, 6, 4))
    with sqlite3.connect(cfg.db_path) as conn:
        mark_source_data_changed(conn, reason="pending_new_source")
        before_activity = conn.execute(
            "SELECT * FROM activity_analysis ORDER BY activity_id"
        ).fetchall()
        before_daily = conn.execute("SELECT * FROM daily_analysis ORDER BY date").fetchall()
        before_invalidations = conn.execute(
            "SELECT * FROM analysis_invalidations ORDER BY id"
        ).fetchall()
        before_generation = conn.execute(
            "SELECT source_revision, built_revision, last_built_as_of "
            "FROM analysis_state WHERE id = 1"
        ).fetchone()

    with pytest.raises(HistoricalRebuildRejected):
        run_rebuild(cfg, as_of=date(2026, 6, 2), force=True)

    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute(
            "SELECT * FROM activity_analysis ORDER BY activity_id"
        ).fetchall() == before_activity
        assert conn.execute(
            "SELECT * FROM daily_analysis ORDER BY date"
        ).fetchall() == before_daily
        assert conn.execute(
            "SELECT * FROM analysis_invalidations ORDER BY id"
        ).fetchall() == before_invalidations
        assert conn.execute(
            "SELECT source_revision, built_revision, last_built_as_of "
            "FROM analysis_state WHERE id = 1"
        ).fetchone() == before_generation


def test_activity_subjective_fields_are_not_snapshot_inputs(cfg) -> None:
    from opentrainer.analysis import db as analysis_db

    _seed(cfg)
    run_rebuild(cfg, as_of=date(2026, 6, 3))
    with sqlite3.connect(cfg.db_path) as conn:
        before_hashes = conn.execute(
            "SELECT activity_id, inputs_hash FROM activity_analysis ORDER BY activity_id"
        ).fetchall()
        before_revision = conn.execute(
            "SELECT source_revision FROM analysis_state WHERE id = 1"
        ).fetchone()[0]

    analysis_db.set_activity_subjective(cfg, 1, rpe=8, feeling=2)
    report = run_rebuild(cfg, dry_run=True, as_of=date(2026, 6, 3))

    assert report.changed_activity_count == 0
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute(
            "SELECT activity_id, inputs_hash FROM activity_analysis ORDER BY activity_id"
        ).fetchall() == before_hashes
        assert conn.execute(
            "SELECT source_revision FROM analysis_state WHERE id = 1"
        ).fetchone()[0] == before_revision


def test_cli_analysis_rebuild_dry_run(cfg) -> None:
    _seed(cfg)
    cli._state["config"] = None
    cli._state["config_path"] = None
    result = runner.invoke(
        app,
        ["--config", str(cfg.config_path), "analysis", "rebuild", "--dry-run"],
    )
    assert result.exit_code == 0, result.output
    output = plain_output(result.output)
    assert "dry-run" in output
    assert "3" in output
