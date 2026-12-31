import sqlite3

from opentrainer.db.migrate import apply_migrations
from opentrainer.sync.rr_store import write_activity_rr


def _activity(conn, aid=1):
    conn.execute(
        "INSERT INTO activities (id, start_time, sport) "
        f"VALUES ({aid}, '2026-06-02T00:00:00+00:00', 'running')"
    )


def test_write_activity_rr_round_trip(tmp_path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        _activity(conn)
        n = write_activity_rr(conn, 1, [800.0, 790.0, 810.0])
        conn.commit()
        rows = conn.execute(
            "SELECT seq, rr_ms FROM activity_rr WHERE activity_id=1 ORDER BY seq"
        ).fetchall()
    assert n == 3
    assert rows == [(0, 800.0), (1, 790.0), (2, 810.0)]


def test_write_activity_rr_replaces(tmp_path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        _activity(conn)
        write_activity_rr(conn, 1, [800.0, 790.0, 810.0])
        write_activity_rr(conn, 1, [600.0])  # replace
        conn.commit()
        rows = conn.execute("SELECT seq, rr_ms FROM activity_rr WHERE activity_id=1").fetchall()
    assert rows == [(0, 600.0)]
