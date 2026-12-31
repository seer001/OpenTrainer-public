PRAGMA foreign_keys = OFF;

-- 025_activity_source_identity.sql — provider-neutral activity identity
--
-- `garmin_activity_id INTEGER UNIQUE` made one vendor's primary key the natural
-- key for every activity: a second provider had nowhere to record its own id,
-- and the UNIQUE constraint would collide the moment one arrived.
--
-- Replace it with an explicit (source, source_activity_id) pair. `source` is
-- deliberately open text, matching `activity_laps.source` and
-- `activity_data_coverage.source`, so adding Strava, Polar or Suunto is an
-- adapter rather than a schema migration. `source_activity_id` is TEXT because
-- provider ids are not all comfortably-sized integers.
--
-- The old column is dropped rather than deprecated in place: SQLite cannot drop
-- a UNIQUE column's index without rebuilding the table anyway, and leaving two
-- independently-enforced identities for one activity is the exact bug this
-- migration exists to remove.
--
-- The rebuild runs with foreign keys disabled. `defer_foreign_keys` is NOT
-- sufficient: it defers constraint *checking* but still fires ON DELETE CASCADE
-- when the parent table is dropped, which silently deletes every record, lap,
-- zone, analysis snapshot, tag and equipment link. Row ids are preserved, so
-- the eighteen child tables stay valid across the swap.

CREATE TABLE activities_new (
    id                              INTEGER PRIMARY KEY AUTOINCREMENT,
    source                          TEXT NOT NULL DEFAULT 'unknown'
                                        CHECK (trim(source) <> ''),
    source_activity_id              TEXT,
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
    rpe                             INTEGER,
    feeling                         INTEGER,
    excluded                        INTEGER NOT NULL DEFAULT 0,
    CHECK (raw_json IS NULL OR json_valid(raw_json))
);

INSERT INTO activities_new (
    id, source, source_activity_id,
    start_time, end_time, sport, sub_sport, duration_s, distance_m, calories,
    elevation_gain_m, total_descent_m, avg_hr, max_hr, min_hr,
    training_load_focus, training_effect_aerobic, training_effect_anaerobic,
    aerobic_te_label, anaerobic_te_label, primary_benefit, epoc_ml_kg,
    exercise_load, recovery_time_h, performance_condition, hr_drift_pct,
    body_battery_delta, vo2max_after,
    avg_cadence_spm, max_cadence_spm, avg_stride_length_m,
    avg_vertical_oscillation_cm, avg_vertical_ratio_pct,
    avg_ground_contact_time_ms, avg_gct_balance_pct, avg_running_power_w,
    np_running_power_w, grade_adjusted_pace_s_per_km,
    avg_power_w, np_power_w, intensity_factor, tss, ftp_at_activity,
    left_right_balance_pct, torque_effectiveness_pct, pedal_smoothness_pct,
    pool_length_m, total_strokes, avg_swolf, avg_stroke_rate, stroke_type,
    total_sets, total_reps, total_volume_kg,
    avg_ascent_rate_m_per_h,
    weather_temp_c, weather_humidity_pct, weather_conditions,
    hr_recovery_2min_bpm, sweat_loss_ml,
    fit_file_path, raw_json, rpe, feeling, excluded
)
SELECT
    id,
    -- Classify by the evidence actually on the row. Anything unattributable
    -- stays 'unknown' rather than being assigned a provider that may never
    -- have been involved.
    CASE
        WHEN garmin_activity_id IS NOT NULL   THEN 'garmin'
        WHEN fit_file_path LIKE '%.fit'       THEN 'fit'
        WHEN fit_file_path LIKE '%.fit.gz'    THEN 'fit'
        WHEN fit_file_path LIKE '%.gpx'       THEN 'gpx'
        WHEN fit_file_path LIKE '%.gpx.gz'    THEN 'gpx'
        WHEN fit_file_path LIKE '%.tcx'       THEN 'tcx'
        WHEN fit_file_path LIKE '%.tcx.gz'    THEN 'tcx'
        WHEN fit_file_path IS NOT NULL        THEN 'file'
        ELSE 'unknown'
    END,
    CASE WHEN garmin_activity_id IS NOT NULL
         THEN CAST(garmin_activity_id AS TEXT) END,
    start_time, end_time, sport, sub_sport, duration_s, distance_m, calories,
    elevation_gain_m, total_descent_m, avg_hr, max_hr, min_hr,
    training_load_focus, training_effect_aerobic, training_effect_anaerobic,
    aerobic_te_label, anaerobic_te_label, primary_benefit, epoc_ml_kg,
    exercise_load, recovery_time_h, performance_condition, hr_drift_pct,
    body_battery_delta, vo2max_after,
    avg_cadence_spm, max_cadence_spm, avg_stride_length_m,
    avg_vertical_oscillation_cm, avg_vertical_ratio_pct,
    avg_ground_contact_time_ms, avg_gct_balance_pct, avg_running_power_w,
    np_running_power_w, grade_adjusted_pace_s_per_km,
    avg_power_w, np_power_w, intensity_factor, tss, ftp_at_activity,
    left_right_balance_pct, torque_effectiveness_pct, pedal_smoothness_pct,
    pool_length_m, total_strokes, avg_swolf, avg_stroke_rate, stroke_type,
    total_sets, total_reps, total_volume_kg,
    avg_ascent_rate_m_per_h,
    weather_temp_c, weather_humidity_pct, weather_conditions,
    hr_recovery_2min_bpm, sweat_loss_ml,
    fit_file_path, raw_json, rpe, feeling, excluded
FROM activities;

DROP TABLE activities;

ALTER TABLE activities_new RENAME TO activities;

CREATE INDEX idx_activities_start_time ON activities (start_time);
CREATE INDEX idx_activities_sport ON activities (sport);
CREATE INDEX idx_activities_source ON activities (source);

-- Partial: file imports and manual entries share a NULL provider id and must
-- not collide with one another because of it.
CREATE UNIQUE INDEX idx_activities_source_identity
ON activities (source, source_activity_id)
WHERE source_activity_id IS NOT NULL;
