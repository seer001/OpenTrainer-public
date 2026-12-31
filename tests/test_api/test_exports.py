from fastapi.testclient import TestClient

from opentrainer.analysis import db
from opentrainer.api.app import create_app


def test_activity_exports_are_explicit_and_do_not_include_raw_json(cfg) -> None:
    with db.connect(cfg) as conn:
        conn.execute(
            "INSERT INTO activities "
            "(start_time, sport, duration_s, distance_m, raw_json) VALUES (?, ?, ?, ?, ?)",
            ("2026-07-12T07:00:00+00:00", "running", 60, 1000, '{"secret": "no"}'),
        )
        conn.executemany(
            "INSERT INTO activity_records "
            "(activity_id, timestamp, lat, lon, hr, pace_s_per_km, power_w, "
            "cadence_spm, altitude_m, temperature_c) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    1,
                    "2026-07-12T07:00:00+00:00",
                    25.0330,
                    121.5654,
                    145,
                    300,
                    250,
                    176,
                    12.5,
                    28,
                ),
                (
                    1,
                    "2026-07-12T07:01:00+00:00",
                    25.0340,
                    121.5664,
                    150,
                    295,
                    270,
                    178,
                    14.2,
                    29,
                ),
            ],
        )
        conn.commit()
    client = TestClient(create_app(cfg), base_url="http://localhost")
    csv_response = client.get("/api/v1/activities/export.csv")
    assert csv_response.status_code == 200
    assert "raw_json" not in csv_response.text
    assert "running" in csv_response.text
    gpx = client.get("/api/v1/activities/1/export/gpx")
    assert gpx.status_code == 200
    assert "opentrainer" in gpx.text
    assert "secret" not in gpx.text
    assert gpx.text.count("<trkpt ") == 2
    assert "<ele>12.500</ele>" in gpx.text
    assert "<gpxtpx:hr>145</gpxtpx:hr>" in gpx.text
    assert "<gpxtpx:cad>176.00</gpxtpx:cad>" in gpx.text
    assert "<gtr:power_w>250.00</gtr:power_w>" in gpx.text
    assert "<gtr:pace_s_per_km>300.000</gtr:pace_s_per_km>" in gpx.text
    assert gpx.headers["content-disposition"].endswith('activity-1.gpx"')
    tcx = client.get("/api/v1/activities/1/export/tcx")
    assert tcx.status_code == 200
    assert tcx.text.count("<Trackpoint>") == 2
    assert "<AltitudeMeters>12.500</AltitudeMeters>" in tcx.text
    assert "<HeartRateBpm><Value>145</Value></HeartRateBpm>" in tcx.text
    assert "<Cadence>176</Cadence>" in tcx.text
    assert "<Watts>250.00</Watts>" in tcx.text
    assert "<RunCadence>176.00</RunCadence>" in tcx.text
    assert "<DistanceMeters>60.0</DistanceMeters>" not in tcx.text
    assert tcx.text.count("<DistanceMeters>") >= 3
    from opentrainer.api.services.imports import _parse_tcx

    round_trip = _parse_tcx(tcx.content)
    assert round_trip.row["distance_m"] > 100
    assert round_trip.row["distance_m"] != 60
    assert client.get("/api/v1/activities/1/export/json").status_code == 400


def test_activity_exports_do_not_apply_ui_route_downsampling(cfg) -> None:
    with db.connect(cfg) as conn:
        conn.execute(
            "INSERT INTO activities "
            "(start_time, sport, duration_s, distance_m) VALUES (?, ?, ?, ?)",
            ("2026-07-12T07:00:00+00:00", "running", 2400, 10_000),
        )
        conn.executemany(
            "INSERT INTO activity_records "
            "(activity_id, timestamp, lat, lon, hr) VALUES (?, ?, ?, ?, ?)",
            [
                (
                    1,
                    f"2026-07-12T07:{index // 60:02d}:{index % 60:02d}+00:00",
                    25.0 + index / 1_000_000,
                    121.5 + index / 1_000_000,
                    140 + index % 20,
                )
                for index in range(2_001)
            ],
        )
        conn.commit()

    client = TestClient(create_app(cfg), base_url="http://localhost")
    gpx = client.get("/api/v1/activities/1/export/gpx")
    tcx = client.get("/api/v1/activities/1/export/tcx")

    assert gpx.status_code == 200
    assert tcx.status_code == 200
    assert gpx.text.count("<trkpt ") == 2_001
    assert tcx.text.count("<Trackpoint>") == 2_001


def test_health_export_contains_context_but_no_gps_or_raw_json(cfg) -> None:
    with db.connect(cfg) as conn:
        conn.execute(
            "INSERT INTO daily_wellness (date, resting_hr, sleep_score) VALUES (?, ?, ?)",
            ("2026-07-12", 48, 82),
        )
        conn.execute(
            "INSERT INTO daily_notes (date, note, updated_at) VALUES (?, ?, ?)",
            ("2026-07-12", "felt good", "2026-07-12T09:00:00+00:00"),
        )
        conn.commit()
    client = TestClient(create_app(cfg), base_url="http://localhost")
    response = client.get("/api/v1/health/export.csv")
    assert response.status_code == 200
    assert "wellness" in response.text
    assert "felt good" in response.text
    assert "lat" not in response.text
    assert "raw_json" not in response.text
