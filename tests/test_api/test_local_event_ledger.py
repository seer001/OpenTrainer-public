"""Local writes append replayable events in the same transaction."""

from __future__ import annotations

import json
import sqlite3

from opentrainer.analysis import db as analysis_db
from opentrainer.api.repositories import analysis, equipment, settings
from opentrainer.config import Config


def _event_types(cfg: Config) -> list[str]:
    with sqlite3.connect(cfg.db_path) as conn:
        return [
            str(row[0])
            for row in conn.execute("SELECT event_type FROM local_events ORDER BY id")
        ]


def test_local_write_domains_append_json_safe_replay_envelopes(cfg: Config) -> None:
    with sqlite3.connect(cfg.db_path) as conn:
        conn.execute(
            "INSERT INTO activities "
            "(id, start_time, sport, duration_s, distance_m) VALUES (?, ?, ?, ?, ?)",
            (1, "2026-07-25T06:00:00+00:00", "running", 1800, 5000),
        )
        conn.commit()

    settings.put_preference(cfg, "display", {"theme": "dark", "density": "compact"})
    preference_count = len(_event_types(cfg))
    settings.put_preference(cfg, "display", {"theme": "dark", "density": "compact"})
    assert len(_event_types(cfg)) == preference_count
    settings.put_layout(cfg, {"panels": []})

    analysis_db.upsert_weight(
        cfg,
        {"date": "2026-07-25", "weight_kg": 70.2, "source": "manual"},
    )
    assert analysis_db.upsert_daily_note(
        cfg,
        {
            "date": "2026-07-25",
            "mental_state": 4,
            "fatigue": 2,
            "stress": 2,
            "soreness": 1,
            "note": "ready",
        },
    )
    note_count = len(_event_types(cfg))
    assert not analysis_db.upsert_daily_note(
        cfg,
        {
            "date": "2026-07-25",
            "mental_state": 4,
            "fatigue": 2,
            "stress": 2,
            "soreness": 1,
            "note": "ready",
        },
    )
    assert len(_event_types(cfg)) == note_count

    health = analysis.create_health_event(
        cfg,
        {
            "event_type": "injury",
            "start_date": "2026-07-25",
            "title": "calf",
            "severity": 2,
        },
    )
    analysis.update_health_event(cfg, health["id"], {"severity": 3})
    analysis.delete_health_event(cfg, health["id"])

    category = equipment.create_category(
        cfg,
        {"name": "Shoes", "selection_mode": "single", "sports": ["running"]},
    )
    item = equipment.create_item(
        cfg,
        {
            "category_id": category["id"],
            "name": "Daily trainer",
            "initial_distance_m": 0,
        },
    )
    equipment.patch_item(cfg, item["id"], {"default_sports": ["running"]})
    equipment.patch_category(
        cfg,
        category["id"],
        {"sports": ["running", "trail_running"]},
    )

    analysis_db.set_activity_subjective(cfg, 1, rpe=7, feeling=4)
    race_id = analysis_db.insert_race(
        cfg,
        {
            "date": "2026-07-25",
            "distance_m": 5000,
            "duration_s": 1200,
            "name": "Local 5K",
        },
    )
    analysis_db.delete_race(cfg, race_id)

    expected = {
        "preference.created",
        "dashboard_layout.created",
        "weight.upserted",
        "daily_note.created",
        "health_event.created",
        "health_event.updated",
        "health_event.deleted",
        "equipment_category.created",
        "equipment_category.sport_added",
        "equipment_item.created",
        "equipment_default.set",
        "equipment_category.updated",
        "activity.subjective_updated",
        "race.created",
        "race.deleted",
    }
    assert expected <= set(_event_types(cfg))

    with sqlite3.connect(cfg.db_path) as conn:
        payloads = [
            json.loads(str(row[0]))
            for row in conn.execute("SELECT payload_json FROM local_events ORDER BY id")
        ]
    assert payloads
    assert all(
        isinstance(payload.get("projection"), dict)
        and payload["projection"].get("table")
        and isinstance(payload["projection"].get("key"), dict)
        for payload in payloads
    )
