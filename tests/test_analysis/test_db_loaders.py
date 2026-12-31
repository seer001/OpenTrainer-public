"""Tests for SQLite loaders + timezone-correct local_date."""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta, timezone

import pandas as pd

from opentrainer.analysis import db
from opentrainer.db.preferences import AnalysisPreferences, canonical_json


def _insert_activity(conn, **kw):
    # Call sites still speak in Garmin ids; the schema stores the provider pair.
    if "garmin_activity_id" in kw:
        kw = {
            "source": "garmin",
            "source_activity_id": str(kw.pop("garmin_activity_id")),
            **kw,
        }
    cols = ", ".join(kw)
    ph = ", ".join("?" * len(kw))
    conn.execute(f"INSERT INTO activities ({cols}) VALUES ({ph})", tuple(kw.values()))
    conn.commit()


def test_to_local_date_crosses_midnight():
    # 22:30 on the 7th at UTC+8 is stored as 14:30Z; must bucket to the 7th local.
    s = pd.Series(["2026-06-07T14:30:00+00:00"])
    tz8 = timezone(timedelta(hours=8))
    assert db._to_local_date(s, tz=tz8).iloc[0] == date(2026, 6, 7)
    # And a 23:30Z run at UTC+8 rolls into the next local day.
    s2 = pd.Series(["2026-06-07T23:30:00+00:00"])
    assert db._to_local_date(s2, tz=tz8).iloc[0] == date(2026, 6, 8)


def test_load_activities_adds_local_date_and_keeps_nulls(cfg):
    with sqlite3.connect(cfg.db_path) as conn:
        _insert_activity(
            conn, garmin_activity_id=1, start_time="2026-06-01T06:00:00+00:00",
            sport="running", duration_s=1800, distance_m=5000, avg_hr=150, max_hr=170,
        )
        # null distance + null avg_hr must survive the load
        _insert_activity(
            conn, garmin_activity_id=2, start_time="2026-06-02T06:00:00+00:00",
            sport="indoor_cycling", duration_s=0,
        )
    df = db.load_activities(cfg)
    assert len(df) == 2
    assert "local_date" in df
    assert all(isinstance(d, date) for d in df["local_date"])
    assert "activity_id" in df  # id renamed
    row2 = df[df.source_activity_id == "2"].iloc[0]
    assert pd.isna(row2["distance_m"])
    assert pd.isna(row2["avg_hr"])


def test_load_activities_merges_local_vo2_annotation_flag(cfg):
    with sqlite3.connect(cfg.db_path) as conn:
        _insert_activity(
            conn,
            garmin_activity_id=1,
            start_time="2026-06-01T06:00:00+00:00",
            sport="running",
            duration_s=1800,
            distance_m=5000,
        )
        _insert_activity(
            conn,
            garmin_activity_id=2,
            start_time="2026-06-02T06:00:00+00:00",
            sport="running",
            duration_s=1800,
            distance_m=5000,
        )
        conn.execute(
            "INSERT INTO activity_annotations "
            "(activity_id, include_in_vo2max, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (1, 0, "2026-06-01T00:00:00+00:00", "2026-06-01T00:00:00+00:00"),
        )
        conn.commit()
    annotations = db.load_activity_annotations(cfg)
    assert annotations.loc[0, "include_in_vo2max"] == 0
    activities = db.load_activities(cfg)
    assert activities.set_index("source_activity_id")["include_in_vo2max"].to_dict() == {
        "1": 0,
        "2": 1,
    }


def test_load_analysis_preferences_reads_bounded_correction_factor(cfg):
    assert db.load_analysis_preferences(cfg) == AnalysisPreferences()
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            "INSERT INTO app_preferences (key, value_json, updated_at) VALUES (?, ?, ?)",
            (
                "analysis",
                canonical_json(AnalysisPreferences(vo2max_correction_factor=1.1)),
                "2026-06-01T00:00:00+00:00",
            ),
        )
        conn.commit()
    assert db.load_analysis_preferences(cfg).vo2max_correction_factor == 1.1


def test_daily_notes_are_separate_from_garmin_wellness_source(cfg):
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            "INSERT INTO daily_wellness (date, resting_hr, sleep_score) VALUES (?, ?, ?)",
            ("2026-06-10", 48, 82),
        )
        conn.commit()
    db.upsert_daily_note(
        cfg,
        {
            "date": "2026-06-10",
            "mental_state": 4,
            "fatigue": 2,
            "stress": None,
            "soreness": 1,
            "note": "good",
        },
    )
    notes = db.load_daily_notes(cfg)
    assert notes.iloc[0]["mental_state"] == 4
    assert notes.iloc[0]["note"] == "good"
    with sqlite3.connect(cfg.db_path) as conn:
        assert conn.execute(
            "SELECT resting_hr, sleep_score FROM daily_wellness WHERE date = ?",
            ("2026-06-10",),
        ).fetchone() == (48, 82)


def test_health_event_loader_returns_local_context(cfg):
    db.insert_health_event(
        cfg,
        {
            "event_type": "injury",
            "start_date": "2026-06-08",
            "severity": 2,
            "title": "Calf",
        },
    )
    events = db.load_health_events(cfg)
    assert events.iloc[0]["event_type"] == "injury"
    assert events.iloc[0]["start_date"] == date(2026, 6, 8)


def test_load_runs_filters_to_run_sports(cfg):
    with sqlite3.connect(cfg.db_path) as conn:
        _insert_activity(conn, garmin_activity_id=1, start_time="2026-06-01T06:00:00+00:00",
                         sport="running", duration_s=1800)
        _insert_activity(conn, garmin_activity_id=2, start_time="2026-06-01T06:00:00+00:00",
                         sport="trail_running", duration_s=1800)
        _insert_activity(conn, garmin_activity_id=3, start_time="2026-06-01T06:00:00+00:00",
                         sport="indoor_cycling", duration_s=1800)
    runs = db.load_runs(cfg)
    assert set(runs["sport"]) == {"running", "trail_running"}


def test_load_wellness_parses_date(cfg):
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            "INSERT INTO daily_wellness (date, resting_hr, sleep_score) VALUES (?,?,?)",
            ("2026-06-01", 48, 80),
        )
        conn.commit()
    w = db.load_wellness(cfg)
    assert w["date"].iloc[0] == date(2026, 6, 1)
    assert w["resting_hr"].iloc[0] == 48


def test_weight_round_trip(cfg):
    db.upsert_weight(cfg, {"date": "2026-06-01", "weight_kg": 70.5, "body_fat_pct": 14.0})
    db.upsert_weight(cfg, {"date": "2026-06-01", "weight_kg": 70.2})  # replace same date
    w = db.load_weight(cfg)
    assert len(w) == 1
    assert w["date"].iloc[0] == date(2026, 6, 1)
    assert w["weight_kg"].iloc[0] == 70.2


def test_races_round_trip_and_delete(cfg):
    rid = db.insert_race(
        cfg, {"date": "2026-05-01", "distance_m": 10000, "duration_s": 2700, "name": "City 10k"}
    )
    r = db.load_races(cfg)
    assert r["name"].iloc[0] == "City 10k"
    assert r["date"].iloc[0] == date(2026, 5, 1)
    db.delete_race(cfg, rid)
    assert db.load_races(cfg).empty


def test_set_activity_subjective_round_trip(cfg):
    with sqlite3.connect(cfg.db_path) as conn:
        cur = conn.execute(
            "INSERT INTO activities (source, source_activity_id, start_time, sport, duration_s)"
            "VALUES ('garmin', 1, '2026-06-01T06:00:00+00:00', 'running', 1800)"
        )
        aid = cur.lastrowid
        conn.commit()
    db.set_activity_subjective(cfg, aid, rpe=7, feeling=4)
    acts = db.load_activities(cfg)
    row = acts[acts["source_activity_id"] == "1"].iloc[0]
    assert row["rpe"] == 7
    assert row["feeling"] == 4


def test_activity_stream_loaders(cfg):
    with sqlite3.connect(cfg.db_path) as conn:
        cur = conn.execute(
            "INSERT INTO activities (source, source_activity_id, start_time, sport, duration_s)"
            "VALUES ('garmin', 1, '2026-06-01T06:00:00+00:00', 'running', 1800)"
        )
        aid = cur.lastrowid
        conn.execute(
            "INSERT INTO activity_records (activity_id, timestamp, hr, pace_s_per_km) "
            "VALUES (?, '2026-06-01T06:00:00+00:00', 150, 300.0), "
            "(?, '2026-06-01T06:00:10+00:00', 152, 295.0)",
            (aid, aid),
        )
        conn.execute(
            "INSERT INTO activity_laps (activity_id, lap_index, duration_s, distance_m) "
            "VALUES (?, 0, 600, 2000)",
            (aid,),
        )
        conn.commit()
    recs = db.load_activity_records(cfg, aid)
    assert len(recs) == 2
    assert "elapsed_s" in recs and recs["elapsed_s"].iloc[1] == 10.0
    assert len(db.load_activity_laps(cfg, aid)) == 1
    assert list(db.activities_with_streams(cfg)["activity_id"]) == [aid]


def test_load_activity_summary_full_row_and_none(cfg):
    with sqlite3.connect(cfg.db_path) as conn:
        cur = conn.execute(
            "INSERT INTO activities (source, source_activity_id, start_time, sport, "
            "duration_s, calories, aerobic_te_label, weather_temp_c, raw_json) "
            "VALUES ('garmin', '7', '2026-06-01T06:00:00+00:00', 'running', 1800, 320, "
            "'TEMPO', 18.0, '{\"big\": 1}')"
        )
        aid = cur.lastrowid
        conn.commit()
    row = db.load_activity_summary(cfg, aid)
    assert row is not None
    # columns absent from the bundle's _ACTIVITY_COLS still come through
    assert row["calories"] == 320
    assert row["aerobic_te_label"] == "TEMPO"
    assert row["weather_temp_c"] == 18.0
    assert "raw_json" not in row  # stripped — large/unneeded
    assert db.load_activity_summary(cfg, 999999) is None


def test_load_lt_estimates_returns_rows(cfg):
    import sqlite3

    from opentrainer.analysis.db import load_lt_estimates
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            "INSERT INTO lt_estimates (date, method, sport, lthr_bpm, lt_speed_mps) "
            "VALUES ('2026-03-02', 'garmin', 'running', 170, 0.35)"
        )
        conn.commit()
    df = load_lt_estimates(cfg)
    assert not df.empty
    assert {"date", "method", "lthr_bpm", "lt_speed_mps"} <= set(df.columns)
    assert df["lthr_bpm"].iloc[0] == 170


def test_load_activity_rr_returns_series(cfg):
    import sqlite3

    from opentrainer.analysis.db import load_activity_rr
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            "INSERT INTO activities (id, start_time, sport) "
            "VALUES (7, '2026-06-02T00:00:00+00:00', 'running')"
        )
        conn.executemany(
            "INSERT INTO activity_rr (activity_id, seq, rr_ms) VALUES (7, ?, ?)",
            [(0, 800.0), (1, 790.0)],
        )
        conn.commit()
    df = load_activity_rr(cfg, 7)
    assert list(df["rr_ms"]) == [800.0, 790.0]


def test_load_last_sync_reports_latest_run_and_coverage(cfg):
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            "INSERT INTO sync_runs (started_at, mode, status, items_synced) "
            "VALUES ('2026-06-10T08:00:00+00:00', 'api', 'success', 42)"
        )
        conn.execute(
            "INSERT INTO activities (start_time, sport) "
            "VALUES ('2026-06-09T06:00:00+00:00', 'running')"
        )
        conn.commit()
    info = db.load_last_sync(cfg)
    assert info["last"]["status"] == "success"
    assert info["last"]["items_synced"] == 42
    assert info["n_activities"] == 1
    assert info["latest_activity"] == "2026-06-09T06:00:00+00:00"


def test_load_last_sync_empty_db(cfg):
    info = db.load_last_sync(cfg)
    assert info["last"] is None
    assert info["n_activities"] == 0
    assert info["latest_activity"] is None


def test_load_last_sync_survives_missing_daily_analysis(cfg):
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute("DROP TABLE daily_analysis")
        conn.commit()
    info = db.load_last_sync(cfg)
    assert info["coverage"]["snapshot"] == {"latest_date": None, "age_days": None}


def test_load_last_sync_activity_age_uses_local_date(cfg):
    from datetime import datetime

    # Late at night in UTC is already the next local morning in UTC+8; without
    # timezone conversion, UTC-positive locales report the previous date.
    stamp = "2026-06-07T23:30:00+00:00"
    with sqlite3.connect(cfg.db_path) as conn:
        _insert_activity(
            conn,
            garmin_activity_id=9,
            start_time=stamp,
            sport="running",
        )
    info = db.load_last_sync(cfg)
    expected = datetime.fromisoformat(stamp).astimezone().date().isoformat()
    assert info["coverage"]["activity"]["latest_date"] == expected


def test_load_activities_filters_excluded(cfg):
    with sqlite3.connect(cfg.db_path) as conn:
        _insert_activity(conn, garmin_activity_id=1, start_time="2026-06-01T06:00:00+00:00",
                         sport="running", duration_s=1800, distance_m=5000)
        _insert_activity(conn, garmin_activity_id=2, start_time="2026-06-02T06:00:00+00:00",
                         sport="other", duration_s=15546, distance_m=3_478_300, excluded=1)
    acts = db.load_activities(cfg)
    assert acts["source_activity_id"].tolist() == ["1"]
