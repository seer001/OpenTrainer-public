import json
import sqlite3
from datetime import date
from pathlib import Path

from opentrainer.db.migrate import apply_migrations
from opentrainer.sync.raw_store import register_fit_file, save_api_json


def test_save_api_json_writes_and_registers(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    raw_dir = tmp_path / "raw"

    with sqlite3.connect(db) as conn:
        saved = save_api_json(
            conn, raw_dir,
            endpoint="daily_wellness",
            day=date(2026, 5, 1),
            payload={"calendarDate": "2026-05-01"},
        )

    assert saved.exists()
    assert json.loads(saved.read_text(encoding="utf-8")) == {"calendarDate": "2026-05-01"}

    with sqlite3.connect(db) as conn:
        row = conn.execute(
            "SELECT source FROM raw_files WHERE path=?", (str(saved),)
        ).fetchone()
        assert row == ("api_export",)


def test_register_fit_file_dedupes_by_sha256(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    src1 = tmp_path / "1.fit"
    src2 = tmp_path / "2.fit"
    src1.write_bytes(b"same")
    src2.write_bytes(b"same")

    with sqlite3.connect(db) as conn:
        dest1 = register_fit_file(conn, raw_dir, src1)
        dest2 = register_fit_file(conn, raw_dir, src2)

    assert dest1 is not None
    assert dest2 is None
