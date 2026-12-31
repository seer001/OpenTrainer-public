import sqlite3
from datetime import date, timedelta

from opentrainer.db.migrate import apply_migrations
from opentrainer.db.quality import scan


def _conn(tmp_path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    return sqlite3.connect(db)


def _insert_activity(conn, **kw):
    if "garmin_activity_id" in kw:
        kw = {
            "source": "garmin",
            "source_activity_id": str(kw.pop("garmin_activity_id")),
            **kw,
        }
    base = {"start_time": "2026-06-01T10:00:00Z", "sport": "running"}
    base.update(kw)
    cols = ", ".join(base)
    marks = ", ".join("?" for _ in base)
    conn.execute(f"INSERT INTO activities ({cols}) VALUES ({marks})", list(base.values()))


def _checks(findings):
    return [f.check for f in findings]


def test_empty_db_has_no_findings(tmp_path):
    with _conn(tmp_path) as conn:
        assert scan(conn) == []


def test_clean_data_has_no_findings(tmp_path):
    with _conn(tmp_path) as conn:
        _insert_activity(conn, duration_s=1800, distance_m=5000, avg_hr=150, max_hr=175)
        conn.execute(
            "INSERT INTO daily_wellness (date, resting_hr, sleep_duration_s, sleep_deep_s,"
            " sleep_light_s, sleep_rem_s, sleep_score)"
            " VALUES ('2026-06-01', 45, 28800, 5000, 15000, 6000, 80)"
        )
        assert scan(conn) == []


def test_flags_nonpositive_duration_with_distance(tmp_path):
    with _conn(tmp_path) as conn:
        _insert_activity(conn, duration_s=0, distance_m=1000)
        checks = _checks(scan(conn))
        assert "activities: duration<=0 with distance>0" in checks


def test_flags_inverted_hr(tmp_path):
    with _conn(tmp_path) as conn:
        _insert_activity(conn, duration_s=1800, distance_m=5000, avg_hr=170, max_hr=150)
        checks = _checks(scan(conn))
        assert "activities: max_hr < avg_hr" in checks


def test_flags_implausible_run_pace(tmp_path):
    with _conn(tmp_path) as conn:
        # 5 km in 5 minutes: 60 s/km
        _insert_activity(conn, duration_s=300, distance_m=5000)
        checks = _checks(scan(conn))
        assert "runs: implausible pace" in checks


def test_pace_check_ignores_non_running_sports(tmp_path):
    with _conn(tmp_path) as conn:
        _insert_activity(conn, sport="cycling", duration_s=300, distance_m=5000)
        checks = _checks(scan(conn))
        assert "runs: implausible pace" not in checks


def test_flags_implausible_speed(tmp_path):
    with _conn(tmp_path) as conn:
        # 3478 km in 4.3 h — a vehicle recorded as an activity
        _insert_activity(conn, sport="other", garmin_activity_id=999,
                         duration_s=15546, distance_m=3_478_300)
        findings = scan(conn)
        f = next(f for f in findings if f.check == "activities: implausible avg speed")
        assert f.count == 1
        # The finding now names both the internal id and the provider identity.
    assert "garmin:999" in f.detail


def test_speed_check_allows_fast_cycling(tmp_path):
    with _conn(tmp_path) as conn:
        # 40 km/h ride is fine
        _insert_activity(conn, sport="road_biking", duration_s=3600, distance_m=40_000)
        checks = _checks(scan(conn))
        assert "activities: implausible avg speed" not in checks


def test_flags_unclassified_sport(tmp_path):
    with _conn(tmp_path) as conn:
        _insert_activity(conn, sport="paddleboarding", duration_s=1800, distance_m=3000)
        _insert_activity(
            conn, sport="paddleboarding", duration_s=1900, distance_m=3100,
            start_time="2026-06-02T10:00:00Z",
        )
        findings = scan(conn)
        f = next(f for f in findings if f.check == "activities: unclassified sport typeKey")
        assert f.count == 2
        assert "paddleboarding (2)" in f.detail


def test_classified_sports_not_flagged(tmp_path):
    with _conn(tmp_path) as conn:
        for i, sport in enumerate(("running", "indoor_cycling", "hiking", "breathwork")):
            _insert_activity(
                conn, sport=sport, duration_s=1800, distance_m=3000,
                start_time=f"2026-06-0{i + 1}T10:00:00Z",
            )
        checks = _checks(scan(conn))
        assert "activities: unclassified sport typeKey" not in checks


def test_flags_wellness_gaps(tmp_path):
    with _conn(tmp_path) as conn:
        for d in ("2026-06-01", "2026-06-10"):
            conn.execute(
                "INSERT INTO daily_wellness (date, resting_hr, sleep_duration_s,"
                " sleep_deep_s, sleep_light_s, sleep_rem_s, sleep_score)"
                f" VALUES ('{d}', 45, 28800, 5000, 15000, 6000, 80)"
            )
        findings = scan(conn)
        gap = next(f for f in findings if f.check.startswith("daily_wellness: gaps"))
        assert gap.count == 1
        assert "2026-06-01 -> 2026-06-10 (9d)" in gap.detail


def test_flags_missing_raw_files_absolute_only(tmp_path):
    present = tmp_path / "present.json"
    present.write_text("{}")
    with _conn(tmp_path) as conn:
        ts = "2026-06-01T00:00:00Z"
        conn.execute(
            "INSERT INTO raw_files (path, sha256, source, captured_at)"
            " VALUES (?, 'a', 'api_export', ?)",
            (str(present), ts),
        )
        conn.execute(
            "INSERT INTO raw_files (path, sha256, source, captured_at)"
            " VALUES (?, 'b', 'api_export', ?)",
            (str(tmp_path / "gone.json"), ts),
        )
        conn.execute(
            "INSERT INTO raw_files (path, sha256, source, captured_at)"
            " VALUES ('relative/skip.json', 'c', 'api_export', ?)",
            (ts,),
        )
        findings = scan(conn)
        missing = next(f for f in findings if f.check == "raw_files: path missing on disk")
        assert missing.count == 1
        assert "gone.json" in missing.detail


def test_flags_all_null_page_columns(tmp_path):
    with _conn(tmp_path) as conn:
        conn.execute(
            "INSERT INTO daily_wellness (date, resting_hr, sleep_duration_s,"
            " sleep_deep_s, sleep_light_s, sleep_rem_s)"
            " VALUES ('2026-06-01', 45, 28800, 5000, 15000, 6000)"
        )
        checks = _checks(scan(conn))
        assert "daily_wellness.sleep_score: 100% NULL" in checks
        assert "daily_wellness.resting_hr: 100% NULL" not in checks


def test_excluded_rows_skip_row_level_checks(tmp_path):
    with _conn(tmp_path) as conn:
        # the 3478-km vehicle artifact, excluded — must not be flagged anymore
        _insert_activity(conn, sport="other", duration_s=15546, distance_m=3_478_300,
                         excluded=1)
        _insert_activity(conn, sport="running", duration_s=0, distance_m=1000, excluded=1,
                         start_time="2026-06-02T10:00:00Z")
        checks = _checks(scan(conn))
        assert "activities: implausible avg speed" not in checks
        assert "activities: duration<=0 with distance>0" not in checks


def test_flags_future_active_health_event(tmp_path):
    with _conn(tmp_path) as conn:
        future = date.today() + timedelta(days=1)
        conn.execute(
            "INSERT INTO health_events "
            "(event_type, start_date, severity, title, created_at, updated_at) "
            "VALUES ('injury', ?, 2, 'Future event', ?, ?)",
            (future.isoformat(), future.isoformat(), future.isoformat()),
        )
        finding = next(f for f in scan(conn) if f.check.startswith("health_events:"))
        assert finding.count == 1


def test_flags_orphan_equipment_relation_when_fk_is_disabled(tmp_path):
    with _conn(tmp_path) as conn:
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(
            "INSERT INTO activity_equipment (activity_id, equipment_id) VALUES (?, ?)",
            (999, 999),
        )
        finding = next(f for f in scan(conn) if f.check == "equipment: orphan relation")
        assert finding.count == 1
