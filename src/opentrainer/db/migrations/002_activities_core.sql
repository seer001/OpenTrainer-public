-- 002_activities_core.sql — activities, records, laps, splits, zones, best_efforts

CREATE TABLE IF NOT EXISTS activities (
    id                              INTEGER PRIMARY KEY AUTOINCREMENT,
    garmin_activity_id              INTEGER UNIQUE,
    start_time                      TEXT NOT NULL,
    end_time                        TEXT,
    sport                           TEXT NOT NULL,
    sub_sport                       TEXT,
    duration_s                      REAL,
    distance_m                      REAL,
    calories                        REAL,
    elevation_gain_m                REAL,
    total_descent_m                 REAL,
    avg_hr                          INTEGER,
    max_hr                          INTEGER,
    min_hr                          INTEGER,

    -- intensity / load
    training_load_focus             TEXT,
    training_effect_aerobic         REAL,
    training_effect_anaerobic       REAL,
    aerobic_te_label                TEXT,
    anaerobic_te_label              TEXT,
    primary_benefit                 TEXT,
    epoc_ml_kg                      REAL,
    exercise_load                   REAL,
    recovery_time_h                 REAL,
    performance_condition           INTEGER,
    hr_drift_pct                    REAL,
    body_battery_delta              INTEGER,
    vo2max_after                    REAL,

    -- running dynamics
    avg_cadence_spm                 REAL,
    max_cadence_spm                 REAL,
    avg_stride_length_m             REAL,
    avg_vertical_oscillation_cm     REAL,
    avg_vertical_ratio_pct          REAL,
    avg_ground_contact_time_ms      REAL,
    avg_gct_balance_pct             REAL,
    avg_running_power_w             REAL,
    np_running_power_w              REAL,
    grade_adjusted_pace_s_per_km    REAL,

    -- cycling
    avg_power_w                     REAL,
    np_power_w                      REAL,
    intensity_factor                REAL,
    tss                             REAL,
    ftp_at_activity                 REAL,
    left_right_balance_pct          REAL,
    torque_effectiveness_pct        REAL,
    pedal_smoothness_pct            REAL,

    -- swim
    pool_length_m                   REAL,
    total_strokes                   INTEGER,
    avg_swolf                       REAL,
    avg_stroke_rate                 REAL,
    stroke_type                     TEXT,

    -- strength
    total_sets                      INTEGER,
    total_reps                      INTEGER,
    total_volume_kg                 REAL,

    -- ascent / off-road
    avg_ascent_rate_m_per_h         REAL,

    -- environment / misc
    weather_temp_c                  REAL,
    weather_humidity_pct            REAL,
    weather_conditions              TEXT,
    hr_recovery_2min_bpm            INTEGER,
    sweat_loss_ml                   REAL,

    fit_file_path                   TEXT,
    raw_json                        TEXT,
    CHECK (raw_json IS NULL OR json_valid(raw_json))
);

CREATE INDEX IF NOT EXISTS idx_activities_start_time ON activities (start_time);
CREATE INDEX IF NOT EXISTS idx_activities_sport ON activities (sport);

CREATE TABLE IF NOT EXISTS activity_records (
    activity_id      INTEGER NOT NULL REFERENCES activities(id) ON DELETE CASCADE,
    timestamp        TEXT    NOT NULL,
    hr               INTEGER,
    pace_s_per_km    REAL,
    power_w          REAL,
    cadence_spm      REAL,
    altitude_m       REAL,
    lat              REAL,
    lon              REAL,
    temperature_c    REAL,
    PRIMARY KEY (activity_id, timestamp)
);

CREATE TABLE IF NOT EXISTS activity_laps (
    activity_id   INTEGER NOT NULL REFERENCES activities(id) ON DELETE CASCADE,
    lap_index     INTEGER NOT NULL,
    duration_s    REAL,
    distance_m    REAL,
    avg_hr        INTEGER,
    avg_pace_s_per_km REAL,
    avg_power_w   REAL,
    PRIMARY KEY (activity_id, lap_index)
);

CREATE TABLE IF NOT EXISTS activity_splits_auto (
    activity_id      INTEGER NOT NULL REFERENCES activities(id) ON DELETE CASCADE,
    split_index      INTEGER NOT NULL,
    distance_m       REAL,
    duration_s       REAL,
    avg_hr           INTEGER,
    avg_pace_s_per_km REAL,
    elevation_gain_m REAL,
    PRIMARY KEY (activity_id, split_index)
);

CREATE TABLE IF NOT EXISTS activity_zones (
    activity_id   INTEGER NOT NULL REFERENCES activities(id) ON DELETE CASCADE,
    zone_type     TEXT    NOT NULL CHECK (zone_type IN ('hr', 'power', 'pace')),
    zone_index    INTEGER NOT NULL,
    time_s        REAL,
    low_bound     REAL,
    high_bound    REAL,
    PRIMARY KEY (activity_id, zone_type, zone_index)
);

CREATE TABLE IF NOT EXISTS activity_best_efforts (
    activity_id        INTEGER NOT NULL REFERENCES activities(id) ON DELETE CASCADE,
    distance_m         REAL    NOT NULL,
    duration_s         REAL,
    avg_pace_s_per_km  REAL,
    PRIMARY KEY (activity_id, distance_m)
);
