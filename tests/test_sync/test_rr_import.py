import io
import sqlite3
import zipfile

import pytest

from opentrainer.db.migrate import apply_migrations
from opentrainer.sync import rr_import


def _zip_with_fit(name="activity.fit", content=b"FITBYTES"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(name, content)
    return buf.getvalue()


def test_original_fit_unzip_rejects_oversized_download(monkeypatch):
    monkeypatch.setattr(rr_import, "_MAX_FIT_BYTES", 3)

    with pytest.raises(ValueError, match="512 MiB"):
        rr_import._unzip_fit(b"four")


class _FakeAPI:
    def get_activity_original_fit(self, gid):
        return _zip_with_fit()


def test_import_one_stores_rr_and_estimate(tmp_path, monkeypatch):
    db = tmp_path / "t.db"
    raw = tmp_path / "raw"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO activities (id, source, source_activity_id, start_time, sport)"
            "VALUES (1, 'garmin', 555, '2026-06-02T00:00:00+00:00', 'running')"
        )
        conn.commit()

    rr = [600.0] * 40
    monkeypatch.setattr(rr_import, "parse_fit_rr", lambda p: rr)
    monkeypatch.setattr(
        rr_import, "parse_fit_records",
        lambda p: iter([
            {"timestamp": "2026-06-02T00:00:00+00:00", "hr": 150, "pace_s_per_km": 300.0},
        ]),
    )

    n = rr_import.run_rr_import(db_path=db, raw_dir=raw, api=_FakeAPI())
    assert n == 1
    with sqlite3.connect(db) as conn:
        rr_rows = conn.execute("SELECT COUNT(*) FROM activity_rr WHERE activity_id=1").fetchone()[0]
        est = conn.execute(
            "SELECT method, artifact_pct FROM lt_estimates WHERE activity_id=1 AND method='dfa_a1'"
        ).fetchone()
        capture = conn.execute(
            "SELECT parse_status, source_key FROM archive_captures "
            "WHERE domain = 'activity_original_fit'"
        ).fetchone()
    assert rr_rows == 40
    assert est is not None and est[0] == "dfa_a1"
    assert capture == ("parsed", "activity:555")
    assert not (raw / "fit" / "2026" / "06" / "activity-555.fit").exists()


def test_import_skips_activity_without_rr(tmp_path, monkeypatch):
    db = tmp_path / "t.db"
    raw = tmp_path / "raw"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO activities (id, source, source_activity_id, start_time, sport)"
            "VALUES (1, 'garmin', 555, '2026-06-02T00:00:00+00:00', 'running')"
        )
        conn.commit()
    monkeypatch.setattr(rr_import, "parse_fit_rr", lambda p: [])
    monkeypatch.setattr(rr_import, "parse_fit_records", lambda p: iter([]))
    rr_import.run_rr_import(db_path=db, raw_dir=raw, api=_FakeAPI())
    with sqlite3.connect(db) as conn:
        rr_rows = conn.execute("SELECT COUNT(*) FROM activity_rr").fetchone()[0]
        marker = conn.execute(
            "SELECT quality FROM lt_estimates WHERE activity_id=1 AND method='dfa_a1'"
        ).fetchone()
        # second pass must NOT re-target the already-checked activity
        from opentrainer.sync.rr_import import _activities_missing_rr
        remaining = _activities_missing_rr(conn)
    assert rr_rows == 0
    assert marker is not None and marker[0] == "insufficient"  # checked sentinel
    assert remaining == []  # not re-downloaded next run


def test_rr_parse_failure_keeps_original_download_evidence(tmp_path, monkeypatch):
    db = tmp_path / "t.db"
    raw = tmp_path / "raw"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO activities (id, source, source_activity_id, start_time, sport)"
            "VALUES (1, 'garmin', 555, '2026-06-02T00:00:00+00:00', 'running')"
        )
        conn.commit()

    monkeypatch.setattr(
        rr_import,
        "parse_fit_rr",
        lambda _path: (_ for _ in ()).throw(ValueError("malformed RR FIT")),
    )

    assert rr_import.run_rr_import(
        db_path=db,
        raw_dir=raw,
        api=_FakeAPI(),
        sleeper=lambda _seconds: None,
    ) == 0
    with sqlite3.connect(db) as conn:
        capture = conn.execute(
            """
            SELECT c.parse_status, c.parse_error, b.relative_path
            FROM archive_captures c
            JOIN archive_blobs b ON b.sha256 = c.blob_sha256
            WHERE c.domain = 'activity_original_fit'
            """
        ).fetchone()
        assert conn.execute("SELECT COUNT(*) FROM activity_rr").fetchone() == (0,)

    assert capture is not None
    assert capture[:2] == ("failed", "malformed RR FIT")
    assert (raw / capture[2]).read_bytes() == _zip_with_fit()
