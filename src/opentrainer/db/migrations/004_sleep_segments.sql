-- 004_sleep_segments.sql — per-night sleep level segments from FIT

CREATE TABLE IF NOT EXISTS sleep_segments (
    start_time   TEXT PRIMARY KEY,
    sleep_level  INTEGER NOT NULL,
    label        TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_sleep_segments_label ON sleep_segments (label);
