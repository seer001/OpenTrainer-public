-- 005_runalyze_manual_and_meta.sql
-- Manual-input tables (weight, races) + subjective fields on activities.
-- Additive only; existing rows untouched.

ALTER TABLE activities ADD COLUMN rpe INTEGER;       -- 1..10 perceived effort (manual)
ALTER TABLE activities ADD COLUMN feeling INTEGER;   -- 1..5 subjective feeling (manual)

CREATE TABLE IF NOT EXISTS weight_log (
    date            TEXT    PRIMARY KEY,             -- ISO local date
    weight_kg       REAL    NOT NULL,
    body_fat_pct    REAL,
    muscle_mass_kg  REAL,
    body_water_pct  REAL,
    bmi             REAL,
    source          TEXT    NOT NULL DEFAULT 'manual',  -- 'manual' | 'garmin'
    note            TEXT
);

CREATE TABLE IF NOT EXISTS races (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    date            TEXT    NOT NULL,                -- ISO local date
    distance_m      REAL    NOT NULL,
    duration_s      REAL    NOT NULL,
    name            TEXT,
    placement       INTEGER,
    field_size      INTEGER,
    activity_id     INTEGER REFERENCES activities(id) ON DELETE SET NULL,
    note            TEXT
);

CREATE INDEX IF NOT EXISTS idx_races_date ON races (date);
CREATE INDEX IF NOT EXISTS idx_races_distance ON races (distance_m);
