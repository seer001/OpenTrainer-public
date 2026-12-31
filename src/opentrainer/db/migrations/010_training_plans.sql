-- src/opentrainer/db/migrations/010_training_plans.sql
-- Training-planning subsystem (Adaptive Hybrid Periodization). See
-- Adaptive Hybrid Periodization; see ADR index and analysis/planning/.

-- Future targets (distinct from `races`, which stores post-race results).
CREATE TABLE IF NOT EXISTS training_goals (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at    TEXT NOT NULL,
    discipline    TEXT NOT NULL,                 -- 'road_run' | 'trail' | 'cycling'
    event_type    TEXT NOT NULL,                 -- '5k' | '10k' | 'hm' | 'marathon' | 'trail_long' | 'ftp' | ...
    target_date   TEXT NOT NULL,                 -- A-race date (ISO)
    priority      TEXT NOT NULL DEFAULT 'A',     -- 'A' | 'B' | 'C'
    target_value  REAL,                          -- optional goal time (s) / power (W)
    notes         TEXT,
    active        INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS training_plans (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    goal_id            INTEGER REFERENCES training_goals(id) ON DELETE SET NULL,
    created_at         TEXT NOT NULL,
    model              TEXT NOT NULL DEFAULT 'ahp',
    periodization_mode TEXT NOT NULL DEFAULT 'hybrid',  -- 'hybrid' | 'traditional' | 'block'
    start_date         TEXT NOT NULL,
    race_date          TEXT NOT NULL,
    weekly_hours       REAL,
    status             TEXT NOT NULL DEFAULT 'draft',   -- 'draft' | 'active' | 'archived'
    params_json        TEXT CHECK (params_json IS NULL OR json_valid(params_json))
);

CREATE TABLE IF NOT EXISTS plan_phases (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id             INTEGER NOT NULL REFERENCES training_plans(id) ON DELETE CASCADE,
    phase_index         INTEGER NOT NULL,
    phase_type          TEXT NOT NULL,           -- base|build|peak|taper or accumulation|transmutation|realization
    ability_focus       TEXT,
    start_date          TEXT NOT NULL,
    end_date            TEXT NOT NULL,
    target_weekly_load  REAL,
    intensity_dist_json TEXT CHECK (intensity_dist_json IS NULL OR json_valid(intensity_dist_json)),
    notes               TEXT
);

CREATE TABLE IF NOT EXISTS plan_workouts (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id           INTEGER NOT NULL REFERENCES training_plans(id) ON DELETE CASCADE,
    phase_id          INTEGER REFERENCES plan_phases(id) ON DELETE CASCADE,
    date              TEXT NOT NULL,
    sport             TEXT NOT NULL,
    workout_type      TEXT NOT NULL,             -- easy|long|tempo|cruise|vo2|reps|sweetspot|threshold|recovery|rest
    prescription_json TEXT CHECK (prescription_json IS NULL OR json_valid(prescription_json)),
    target_load       REAL,
    target_duration_s REAL,
    status            TEXT NOT NULL DEFAULT 'planned',  -- planned|done|modified|skipped
    notes             TEXT
);

CREATE TABLE IF NOT EXISTS plan_adherence (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_workout_id INTEGER REFERENCES plan_workouts(id) ON DELETE SET NULL,
    activity_id     INTEGER REFERENCES activities(id) ON DELETE SET NULL,
    date            TEXT NOT NULL,
    prescribed_load REAL,
    actual_load     REAL,
    match_score     REAL,                        -- 0..1 prescribed-vs-actual similarity
    readiness_band  TEXT,                         -- green|amber|red at time of session
    notes           TEXT
);

CREATE INDEX IF NOT EXISTS idx_plan_workouts_plan_date ON plan_workouts(plan_id, date);
CREATE INDEX IF NOT EXISTS idx_plan_phases_plan ON plan_phases(plan_id);
CREATE INDEX IF NOT EXISTS idx_plan_adherence_date ON plan_adherence(date);
