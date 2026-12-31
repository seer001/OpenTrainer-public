-- 013_equipment_and_health_events.sql — equipment and local recovery context

CREATE TABLE equipment_categories (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL COLLATE NOCASE UNIQUE,
    selection_mode  TEXT NOT NULL DEFAULT 'single'
                    CHECK (selection_mode IN ('single', 'multiple')),
    created_at      TEXT NOT NULL
);

CREATE TABLE equipment_category_sports (
    category_id INTEGER NOT NULL REFERENCES equipment_categories(id) ON DELETE CASCADE,
    sport       TEXT NOT NULL,
    PRIMARY KEY (category_id, sport)
);

CREATE TABLE equipment_items (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    category_id         INTEGER NOT NULL REFERENCES equipment_categories(id),
    name                TEXT NOT NULL,
    brand               TEXT,
    active              INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    initial_distance_m  REAL NOT NULL DEFAULT 0,
    max_distance_m      REAL,
    max_duration_s      REAL,
    purchased_at        TEXT,
    retired_at          TEXT,
    notes               TEXT,
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL,
    UNIQUE (category_id, name)
);

CREATE TABLE equipment_defaults (
    category_id   INTEGER NOT NULL REFERENCES equipment_categories(id) ON DELETE CASCADE,
    sport         TEXT NOT NULL,
    equipment_id  INTEGER NOT NULL REFERENCES equipment_items(id),
    PRIMARY KEY (category_id, sport)
);

CREATE TABLE activity_equipment (
    activity_id   INTEGER NOT NULL REFERENCES activities(id) ON DELETE CASCADE,
    equipment_id  INTEGER NOT NULL REFERENCES equipment_items(id),
    PRIMARY KEY (activity_id, equipment_id)
);

CREATE INDEX idx_activity_equipment_item
ON activity_equipment(equipment_id, activity_id);

CREATE TABLE daily_notes (
    date          TEXT PRIMARY KEY,
    mental_state  INTEGER CHECK (mental_state BETWEEN 1 AND 5),
    fatigue       INTEGER CHECK (fatigue BETWEEN 1 AND 5),
    stress        INTEGER CHECK (stress BETWEEN 1 AND 5),
    soreness      INTEGER CHECK (soreness BETWEEN 1 AND 5),
    note          TEXT,
    updated_at    TEXT NOT NULL
);

CREATE TABLE health_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    event_type  TEXT NOT NULL CHECK (event_type IN ('injury', 'illness')),
    start_date  TEXT NOT NULL,
    end_date    TEXT,
    severity    INTEGER CHECK (severity BETWEEN 1 AND 5),
    body_part   TEXT,
    title       TEXT NOT NULL,
    notes       TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    CHECK (end_date IS NULL OR end_date >= start_date)
);

CREATE INDEX idx_health_events_dates ON health_events(start_date, end_date);
