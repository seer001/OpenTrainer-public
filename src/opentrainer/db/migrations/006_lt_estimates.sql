-- src/opentrainer/db/migrations/006_lt_estimates.sql
-- Unified lactate-threshold estimates from multiple methods.
-- Phase A populates method='garmin'. Phases B/C add 'dfa_a1' / 'hr_deflection' / 'friel_tt'.

CREATE TABLE IF NOT EXISTS lt_estimates (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    date          TEXT NOT NULL,        -- estimate's calendar date (YYYY-MM-DD)
    activity_id   INTEGER REFERENCES activities(id) ON DELETE CASCADE,  -- NULL for Garmin daily snapshot
    method        TEXT NOT NULL CHECK (method IN ('garmin','dfa_a1','hr_deflection','friel_tt')),
    sport         TEXT,
    lthr_bpm            REAL,   -- single LT heart rate (garmin / C)
    lt_speed_mps        REAL,   -- true m/s (Garmin lactateThresholdSpeed x10; see parsers/lactate_threshold.py)
    lt_pace_s_per_km    REAL,   -- derived from lt_speed_mps, guarded to a plausible running band
    lt_power_w          REAL,   -- FTP (garmin)
    hrvt1_bpm           REAL,   -- DFA aerobic threshold (alpha1=0.75)
    hrvt1_pace_s_per_km REAL,
    hrvt2_bpm           REAL,   -- DFA anaerobic threshold (alpha1=0.5)
    hrvt2_pace_s_per_km REAL,
    alpha1_mean   REAL,         -- DFA mean alpha1
    artifact_pct  REAL,         -- DFA artifact ratio
    quality       TEXT,         -- 'ok' | 'low' | 'insufficient'
    raw_json      TEXT CHECK (raw_json IS NULL OR json_valid(raw_json)),
    -- NB: NULL activity_id rows are NOT deduped by this UNIQUE (SQLite treats NULLs as
    -- distinct); idempotency for Garmin snapshots relies on replace_lt_estimate.
    UNIQUE(date, method, activity_id)
);

CREATE INDEX IF NOT EXISTS idx_lt_estimates_method_date ON lt_estimates(method, date);
