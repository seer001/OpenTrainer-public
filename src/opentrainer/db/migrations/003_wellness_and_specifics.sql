-- 003_wellness_and_specifics.sql

CREATE TABLE IF NOT EXISTS strength_sets (
    activity_id    INTEGER NOT NULL REFERENCES activities(id) ON DELETE CASCADE,
    set_index      INTEGER NOT NULL,
    exercise_name  TEXT,
    weight_kg      REAL,
    reps           INTEGER,
    duration_s     REAL,
    rest_s         REAL,
    PRIMARY KEY (activity_id, set_index)
);

CREATE TABLE IF NOT EXISTS swim_lengths (
    activity_id   INTEGER NOT NULL REFERENCES activities(id) ON DELETE CASCADE,
    length_index  INTEGER NOT NULL,
    duration_s    REAL,
    strokes       INTEGER,
    stroke_type   TEXT,
    swolf         REAL,
    PRIMARY KEY (activity_id, length_index)
);

CREATE TABLE IF NOT EXISTS training_status_daily (
    date                       TEXT    PRIMARY KEY,
    training_status            TEXT,
    acute_load                 REAL,
    chronic_load               REAL,
    load_ratio                 REAL,
    vo2max_running             REAL,
    vo2max_cycling             REAL,
    lactate_threshold_hr       INTEGER,
    lt_pace                    REAL,
    ftp_w                      REAL,
    cycling_lt_w               REAL,
    endurance_score            REAL,
    hill_score                 REAL,
    race_predictor_5k_s        REAL,
    race_predictor_10k_s       REAL,
    race_predictor_hm_s        REAL,
    race_predictor_m_s         REAL
);

CREATE TABLE IF NOT EXISTS daily_wellness (
    date                    TEXT    PRIMARY KEY,
    resting_hr              INTEGER,
    max_hr                  INTEGER,
    min_hr                  INTEGER,
    avg_stress              REAL,
    body_battery_high       INTEGER,
    body_battery_low        INTEGER,
    steps                   INTEGER,
    floors_climbed          INTEGER,
    distance_m              REAL,
    calories_active         REAL,
    calories_bmr            REAL,
    avg_respiration         REAL,
    sleep_score             INTEGER,
    sleep_duration_s        REAL,
    sleep_deep_s            REAL,
    sleep_light_s           REAL,
    sleep_rem_s             REAL,
    sleep_awake_s           REAL,
    sleep_avg_spo2          REAL,
    skin_temp_deviation_c   REAL,
    raw_json                TEXT CHECK (raw_json IS NULL OR json_valid(raw_json))
);

CREATE TABLE IF NOT EXISTS hrv_nightly (
    date                  TEXT    PRIMARY KEY,
    status                TEXT,
    weekly_avg_ms         REAL,
    last_night_avg_ms     REAL,
    last_night_5min_high_ms  REAL
);

CREATE TABLE IF NOT EXISTS intraday_hr (
    timestamp TEXT PRIMARY KEY,
    hr        INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS intraday_stress (
    timestamp     TEXT PRIMARY KEY,
    stress_score  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS intraday_spo2 (
    timestamp TEXT PRIMARY KEY,
    spo2_pct  INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS personal_records (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    garmin_pr_id  INTEGER UNIQUE,
    type          TEXT NOT NULL,
    value         REAL NOT NULL,
    unit          TEXT,
    achieved_at   TEXT NOT NULL,
    activity_id   INTEGER REFERENCES activities(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_personal_records_type ON personal_records (type);

CREATE TABLE IF NOT EXISTS badges (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    garmin_badge_id INTEGER UNIQUE,
    name         TEXT NOT NULL,
    earned_at    TEXT NOT NULL,
    category     TEXT
);
