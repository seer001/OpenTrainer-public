import sqlite3
from pathlib import Path

from opentrainer.db.migrate import apply_migrations
from opentrainer.sync.upsert import Source, upsert_row


def test_upsert_inserts_new_row(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        upsert_row(
            conn,
            table="activities",
            row={
                "source": "garmin",
                "source_activity_id": "1",
                "start_time": "2026-05-01T06:00:00Z",
                "sport": "running",
                "avg_hr": 150,
            },
            conflict_keys=["source", "source_activity_id"],
            source=Source.API,
        )
        row = conn.execute(
            "SELECT avg_hr FROM activities WHERE source_activity_id='1'"
        ).fetchone()
        assert row == (150,)


def test_api_does_not_overwrite_fit(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        upsert_row(
            conn,
            table="activities",
            row={
                "source": "garmin",
                "source_activity_id": "1",
                "start_time": "2026-05-01T06:00:00Z",
                "sport": "running",
                "avg_hr": 160,
            },
            conflict_keys=["source", "source_activity_id"],
            source=Source.FIT,
        )
        upsert_row(
            conn,
            table="activities",
            row={
                "source": "garmin",
                "source_activity_id": "1",
                "start_time": "2026-05-01T06:00:00Z",
                "sport": "running",
                "avg_hr": 150,
            },
            conflict_keys=["source", "source_activity_id"],
            source=Source.API,
        )
        row = conn.execute(
            "SELECT avg_hr FROM activities WHERE source_activity_id='1'"
        ).fetchone()
        assert row == (160,), "FIT must win over later API write"


def test_fit_overwrites_api(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        upsert_row(
            conn,
            table="activities",
            row={
                "source": "garmin",
                "source_activity_id": "1",
                "start_time": "2026-05-01T06:00:00Z",
                "sport": "running",
                "avg_hr": 150,
            },
            conflict_keys=["source", "source_activity_id"],
            source=Source.API,
        )
        upsert_row(
            conn,
            table="activities",
            row={
                "source": "garmin",
                "source_activity_id": "1",
                "start_time": "2026-05-01T06:00:00Z",
                "sport": "running",
                "avg_hr": 160,
            },
            conflict_keys=["source", "source_activity_id"],
            source=Source.FIT,
        )
        row = conn.execute(
            "SELECT avg_hr FROM activities WHERE source_activity_id='1'"
        ).fetchone()
        assert row == (160,)


def test_upsert_audit_captures_api_dropped_fields(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        upsert_row(
            conn,
            "activities",
            {
                "source": "garmin",
                "source_activity_id": "1",
                "start_time": "2026-05-01T06:00:00Z",
                "sport": "running",
                "avg_hr": 160,
            },
            ["source", "source_activity_id"],
            Source.FIT,
        )
        audit: list[dict] = []
        upsert_row(
            conn,
            "activities",
            {
                "source": "garmin",
                "source_activity_id": "1",
                "start_time": "2026-05-01T06:00:00Z",
                "sport": "running",
                "avg_hr": 150,
                "vo2max_after": 51.0,
            },
            ["source", "source_activity_id"],
            Source.API,
            audit=audit,
        )
        assert len(audit) == 1
        entry = audit[0]
        assert entry["table"] == "activities"
        assert entry["key"] == {"source": "garmin", "source_activity_id": "1"}
        assert "avg_hr" in entry["dropped"]
        assert "vo2max_after" not in entry["dropped"]  # was NULL, accepted


def test_upsert_audit_skips_when_no_conflict(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        audit: list[dict] = []
        upsert_row(
            conn,
            "activities",
            {
                "source": "garmin",
                "source_activity_id": "1",
                "start_time": "2026-05-01T06:00:00Z",
                "sport": "running",
            },
            ["source", "source_activity_id"],
            Source.API,
            audit=audit,
        )
        # API into empty row: no drops
        upsert_row(
            conn,
            "activities",
            {
                "source": "garmin",
                "source_activity_id": "1",
                "start_time": "2026-05-01T06:00:00Z",
                "sport": "running",
                "avg_hr": 150,
            },
            ["source", "source_activity_id"],
            Source.API,
            audit=audit,
        )
        # API filling NULLs: no drops
        assert audit == []


def test_api_only_field_preserved_when_fit_omits(tmp_path: Path):
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        upsert_row(
            conn,
            table="activities",
            row={
                "source": "garmin",
                "source_activity_id": "1",
                "start_time": "2026-05-01T06:00:00Z",
                "sport": "running",
                "vo2max_after": 52.0,
                "avg_hr": 150,
            },
            conflict_keys=["source", "source_activity_id"],
            source=Source.API,
        )
        upsert_row(
            conn,
            table="activities",
            row={
                "source": "garmin",
                "source_activity_id": "1",
                "start_time": "2026-05-01T06:00:00Z",
                "sport": "running",
                "avg_hr": 155,
            },
            conflict_keys=["source", "source_activity_id"],
            source=Source.FIT,
        )
        row = conn.execute(
            "SELECT avg_hr, vo2max_after FROM activities WHERE source_activity_id='1'"
        ).fetchone()
        assert row == (155, 52.0), "FIT updates avg_hr; vo2max preserved (FIT omitted it)"


def test_fit_none_does_not_clear_api_identity_or_values(tmp_path: Path):
    """A FIT parser's missing fields are not authoritative NULL values."""
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        upsert_row(
            conn,
            table="activities",
            row={
                "source": "garmin",
                "source_activity_id": "42",
                "start_time": "2026-05-01T06:00:00Z",
                "sport": "running",
                "avg_hr": 150,
                "vo2max_after": 52.0,
            },
            conflict_keys=["source", "source_activity_id"],
            source=Source.API,
        )
        # Activity FIT files use start_time/sport as their natural key and
        # commonly include None for API-only fields.
        upsert_row(
            conn,
            table="activities",
            row={
                "source": "fit",
                "source_activity_id": None,
                "start_time": "2026-05-01T06:00:00Z",
                "sport": "running",
                "avg_hr": 155,
                "vo2max_after": None,
            },
            conflict_keys=["start_time", "sport"],
            source=Source.FIT,
        )
        row = conn.execute(
            "SELECT source, source_activity_id, avg_hr, vo2max_after FROM activities"
        ).fetchone()

    # The FIT write updates avg_hr but must not relabel the activity: a file
    # with no provider id cannot claim to be the source that issued id 42.
    assert row == ("garmin", "42", 155, 52.0)


def test_a_second_provider_does_not_steal_an_existing_identity(tmp_path: Path):
    """Strava matching a Garmin activity must keep Garmin's identity coherent."""
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        upsert_row(
            conn,
            table="activities",
            row={
                "source": "garmin",
                "source_activity_id": "42",
                "start_time": "2026-05-01T06:00:00Z",
                "sport": "running",
                "avg_hr": 150,
            },
            conflict_keys=["source", "source_activity_id"],
            source=Source.API,
        )
        # A GPX upload of the same run: no provider id, matched on start/sport.
        upsert_row(
            conn,
            table="activities",
            row={
                "source": "gpx",
                "source_activity_id": None,
                "start_time": "2026-05-01T06:00:00Z",
                "sport": "running",
                "distance_m": 10000.0,
            },
            conflict_keys=["start_time", "sport"],
            source=Source.MANUAL,
        )
        row = conn.execute(
            "SELECT source, source_activity_id, distance_m FROM activities"
        ).fetchone()

    # The upload's new column still lands; only the identity is protected.
    assert row == ("garmin", "42", 10000.0)


def test_a_provider_with_its_own_id_may_claim_an_unattributed_row(tmp_path: Path):
    """Rows migrated as 'unknown' can still be adopted by a real provider."""
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO activities (source, start_time, sport) "
            "VALUES ('unknown', '2026-05-01T06:00:00Z', 'running')"
        )
        upsert_row(
            conn,
            table="activities",
            row={
                "source": "garmin",
                "source_activity_id": "42",
                "start_time": "2026-05-01T06:00:00Z",
                "sport": "running",
            },
            conflict_keys=["start_time", "sport"],
            source=Source.API,
        )
        row = conn.execute("SELECT source, source_activity_id FROM activities").fetchone()

    assert row == ("garmin", "42")


def test_two_providers_claiming_one_row_keep_the_first_identity(tmp_path: Path):
    """A cross-source duplicate is left visible rather than silently relabelled."""
    db = tmp_path / "t.db"
    apply_migrations(db)
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO activities (source, source_activity_id, start_time, sport) "
            "VALUES ('garmin', '42', '2026-05-01T06:00:00Z', 'running')"
        )
        upsert_row(
            conn,
            table="activities",
            row={
                "source": "strava",
                "source_activity_id": "99999",
                "start_time": "2026-05-01T06:00:00Z",
                "sport": "running",
                "distance_m": 10000.0,
            },
            conflict_keys=["start_time", "sport"],
            source=Source.API,
        )
        row = conn.execute(
            "SELECT source, source_activity_id, distance_m FROM activities"
        ).fetchone()

    assert row == ("garmin", "42", 10000.0)
