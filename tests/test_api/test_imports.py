from __future__ import annotations

from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from opentrainer.analysis import constants as analysis_constants
from opentrainer.analysis import db
from opentrainer.analysis.rebuild import run_rebuild
from opentrainer.api.app import create_app
from opentrainer.api.errors import ApiError
from opentrainer.api.services import imports as import_service
from opentrainer.api.services.imports import MAX_IMPORT_BYTES
from opentrainer.db.analysis_snapshots import snapshot_freshness
from opentrainer.db.coordination import maintenance_lock
from opentrainer.db.migrate import required_schema_version
from tests.support import assert_private_mode

GPX = b'''<?xml version="1.0"?>
<gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1">
  <trk><name>Morning</name><type>running</type><trkseg>
    <trkpt lat="25.0330" lon="121.5654"><ele>10</ele><time>2026-07-12T07:00:00Z</time>
      <hr>130</hr></trkpt>
    <trkpt lat="25.0340" lon="121.5664"><ele>12</ele><time>2026-07-12T07:01:00Z</time>
      <hr>140</hr></trkpt>
  </trkseg></trk>
</gpx>'''

TCX = b'''<?xml version="1.0"?>
<TrainingCenterDatabase xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2">
  <Activities><Activity Sport="Running"><Id>2026-07-12T08:00:00Z</Id><Lap>
    <Track><Trackpoint><Time>2026-07-12T08:00:00Z</Time><Position><LatitudeDegrees>25.033</LatitudeDegrees><LongitudeDegrees>121.565</LongitudeDegrees></Position><DistanceMeters>0</DistanceMeters><HeartRateBpm><Value>120</Value></HeartRateBpm></Trackpoint>
    <Trackpoint><Time>2026-07-12T08:01:00Z</Time><Position><LatitudeDegrees>25.034</LatitudeDegrees><LongitudeDegrees>121.566</LongitudeDegrees></Position><DistanceMeters>140</DistanceMeters><HeartRateBpm><Value>135</Value></HeartRateBpm></Trackpoint></Track></Lap>
  </Activity></Activities>
</TrainingCenterDatabase>'''


def test_gpx_import_preserves_raw_and_is_sha_idempotent(cfg) -> None:
    client = TestClient(create_app(cfg), base_url="http://localhost")
    response = client.post(
        "/api/v1/import/gpx?filename=renamed.fit",
        content=GPX,
        headers={"Content-Type": "application/octet-stream"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["format"] == "gpx"
    assert body["status"] == "imported"
    assert body["raw_preserved"] is True
    assert body["activity_id"] == 1
    with db.connect(cfg) as conn:
        raw = conn.execute(
            """
            SELECT b.relative_path, c.parse_status
            FROM archive_captures c
            JOIN archive_blobs b ON b.sha256 = c.blob_sha256
            WHERE c.domain = 'gpx_activity'
            """
        ).fetchone()
        assert raw is not None
        raw_file = cfg.raw_dir / raw[0]
        assert raw[1] == "parsed"
        assert raw_file.read_bytes() == GPX
        assert_private_mode(raw_file, 0o600)
        assert conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM activity_records").fetchone()[0] == 2

    duplicate = client.post("/api/v1/import/gpx", content=GPX)
    assert duplicate.status_code == 200
    assert duplicate.json()["status"] == "duplicate"
    with db.connect(cfg) as conn:
        assert conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0] == 1


def test_tcx_import_uses_natural_key_for_a_different_payload(cfg) -> None:
    client = TestClient(create_app(cfg), base_url="http://localhost")
    response = client.post("/api/v1/import/tcx", content=TCX)
    assert response.status_code == 200
    assert response.json()["activity_id"] == 1
    assert response.json()["duplicate_activity"] is False
    with db.connect(cfg) as conn:
        row = conn.execute("SELECT sport, distance_m, avg_hr FROM activities").fetchone()
    assert row == ("running", 140.0, 128)


def test_import_rejects_mismatched_content_and_oversized_body(cfg) -> None:
    client = TestClient(create_app(cfg), base_url="http://localhost")
    mismatch = client.post("/api/v1/import/tcx", content=GPX)
    assert mismatch.status_code == 415
    assert "trackpoint" not in mismatch.text.lower()
    oversized = client.post("/api/v1/import/gpx", content=b"x" * (MAX_IMPORT_BYTES + 1))
    assert oversized.status_code == 413
    assert not (cfg.raw_dir / "manual_imports").exists()


@pytest.mark.parametrize(
    ("operation", "message"),
    [
        (lambda: import_service._float("not-a-number", "distance"), "invalid distance"),
        (lambda: import_service._float("nan", "distance"), "invalid distance"),
        (
            lambda: import_service._valid_coordinate(91.0, "latitude", -90, 90),
            "invalid latitude coordinate",
        ),
        (lambda: import_service._timestamp("not-a-date"), "invalid timestamp"),
    ],
)
def test_import_scalar_validation_rejects_malformed_values(operation, message: str) -> None:
    with pytest.raises(ApiError, match=message):
        operation()


def test_invalid_fit_is_422_and_preserves_failed_raw_capture(cfg) -> None:
    client = TestClient(create_app(cfg), base_url="http://localhost")
    invalid_fit = b"\x0c" + b"\x00" * 7 + b".FIT" + b"not-a-fit"
    response = client.post("/api/v1/import/fit", content=invalid_fit)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "malformed_fit"
    with db.connect(cfg) as conn:
        capture = conn.execute(
            """
            SELECT c.parse_status, c.parse_error_code, b.relative_path
            FROM archive_captures c
            JOIN archive_blobs b ON b.sha256 = c.blob_sha256
            WHERE c.domain = 'fit_activity' AND c.source = 'manual_upload'
            """
        ).fetchone()
    assert capture is not None
    assert capture[:2] == ("failed", "parse_failed")
    assert (cfg.raw_dir / capture[2]).read_bytes() == invalid_fit


def test_manual_import_invalidates_analysis_until_rebuild(cfg) -> None:
    client = TestClient(create_app(cfg), base_url="http://localhost")
    response = client.post("/api/v1/import/gpx", content=GPX)
    assert response.status_code == 200

    with db.connect(cfg) as conn:
        stale = snapshot_freshness(
            conn,
            algorithm_version=analysis_constants.CURRENT_ALGORITHM_VERSION,
            include_daily=True,
            include_activity=True,
        )
    assert stale["status"] == "stale"
    assert "source_data_changed" in stale["reasons"]

    run_rebuild(cfg, as_of=datetime.now().astimezone().date())
    with db.connect(cfg) as conn:
        current = snapshot_freshness(
            conn,
            algorithm_version=analysis_constants.CURRENT_ALGORITHM_VERSION,
            include_daily=True,
            include_activity=True,
        )
    assert current["status"] == "current"


def test_duplicate_raw_repairs_a_missing_activity_projection(cfg) -> None:
    client = TestClient(create_app(cfg), base_url="http://localhost")
    first = client.post("/api/v1/import/gpx", content=GPX)
    assert first.status_code == 200
    with db.connect(cfg) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("DELETE FROM activities")

    repaired = client.post("/api/v1/import/gpx", content=GPX)
    assert repaired.status_code == 200
    assert repaired.json()["status"] == "repaired"
    assert repaired.json()["activity_id"] is not None
    with db.connect(cfg) as conn:
        assert conn.execute("SELECT COUNT(*) FROM activities").fetchone() == (1,)
        assert conn.execute("SELECT COUNT(*) FROM activity_records").fetchone() == (2,)
        assert conn.execute(
            "SELECT COUNT(*), MIN(parse_status) FROM archive_captures "
            "WHERE domain = 'gpx_activity'"
        ).fetchone() == (1, "parsed")


def test_gpx_summary_and_records_share_manual_fill_only_precedence(cfg) -> None:
    with db.connect(cfg) as conn:
        activity_id = conn.execute(
            """
            INSERT INTO activities (
                start_time, sport, distance_m, avg_hr, elevation_gain_m
            ) VALUES ('2026-07-12T07:00:00+00:00', 'running', 999, 111, NULL)
            """
        ).lastrowid
        assert activity_id is not None
        conn.execute(
            """
            INSERT INTO activity_records (
                activity_id, timestamp, hr, altitude_m, lat
            ) VALUES (?, '2026-07-12T07:00:00+00:00', 99, NULL, 1.0)
            """,
            (activity_id,),
        )

    client = TestClient(create_app(cfg), base_url="http://localhost")
    response = client.post("/api/v1/import/gpx", content=GPX)
    assert response.status_code == 200
    assert response.json()["duplicate_activity"] is True
    with db.connect(cfg) as conn:
        summary = conn.execute(
            "SELECT distance_m, avg_hr, elevation_gain_m FROM activities"
        ).fetchone()
        first_record = conn.execute(
            """
            SELECT hr, altitude_m, lat
            FROM activity_records
            WHERE timestamp = '2026-07-12T07:00:00+00:00'
            """
        ).fetchone()
    assert summary == (999.0, 111, 2.0)
    assert first_record == (99, 10.0, 1.0)


@pytest.mark.parametrize("version_delta", [-1, 1])
def test_import_rejects_old_and_new_schema_without_archiving(
    cfg,
    version_delta: int,
) -> None:
    head = required_schema_version()
    with db.connect(cfg) as conn:
        if version_delta < 0:
            conn.execute("DELETE FROM schema_version WHERE version = ?", (head,))
        else:
            conn.execute(
                "INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
                (head + 1, "2026-07-25T00:00:00+00:00"),
            )

    response = TestClient(create_app(cfg), base_url="http://localhost").post(
        "/api/v1/import/gpx",
        content=GPX,
    )
    assert response.status_code == 409
    expected_code = (
        "schema_upgrade_required"
        if version_delta < 0
        else "application_upgrade_required"
    )
    assert response.json()["error"]["code"] == expected_code
    assert not cfg.raw_dir.exists()


def test_import_reports_concurrent_maintenance_lock(cfg) -> None:
    client = TestClient(create_app(cfg), base_url="http://localhost")
    with maintenance_lock(cfg.db_path):
        response = client.post("/api/v1/import/gpx", content=GPX)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "maintenance_busy"
    assert not cfg.raw_dir.exists()
