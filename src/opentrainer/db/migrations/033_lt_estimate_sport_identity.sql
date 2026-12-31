-- 033_lt_estimate_sport_identity.sql
--
-- Garmin's latest lactate-threshold envelope can contain running and cycling
-- observations on the same date. Sport therefore belongs to an estimate's
-- identity; the old (date, method, activity_id) key made the second sport
-- overwrite the first in the repository and could not enforce NULL-safe daily
-- snapshot uniqueness.

CREATE TABLE lt_estimates_v33 (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    date                TEXT NOT NULL,
    activity_id         INTEGER REFERENCES activities(id) ON DELETE CASCADE,
    method              TEXT NOT NULL CHECK (
        method IN ('garmin','dfa_a1','hr_deflection','friel_tt')
    ),
    sport               TEXT CHECK (sport IS NULL OR trim(sport) <> ''),
    lthr_bpm             REAL,
    lt_speed_mps         REAL,
    lt_pace_s_per_km     REAL,
    lt_power_w           REAL,
    hrvt1_bpm            REAL,
    hrvt1_pace_s_per_km  REAL,
    hrvt2_bpm            REAL,
    hrvt2_pace_s_per_km  REAL,
    alpha1_mean          REAL,
    artifact_pct         REAL,
    quality              TEXT,
    raw_json             TEXT CHECK (raw_json IS NULL OR json_valid(raw_json))
);

INSERT INTO lt_estimates_v33 (
    id, date, activity_id, method, sport, lthr_bpm, lt_speed_mps,
    lt_pace_s_per_km, lt_power_w, hrvt1_bpm, hrvt1_pace_s_per_km,
    hrvt2_bpm, hrvt2_pace_s_per_km, alpha1_mean, artifact_pct,
    quality, raw_json
)
SELECT
    id, date, activity_id, method, sport, lthr_bpm, lt_speed_mps,
    lt_pace_s_per_km, lt_power_w, hrvt1_bpm, hrvt1_pace_s_per_km,
    hrvt2_bpm, hrvt2_pace_s_per_km, alpha1_mean, artifact_pct,
    quality, raw_json
FROM lt_estimates;

DROP TABLE lt_estimates;
ALTER TABLE lt_estimates_v33 RENAME TO lt_estimates;

CREATE UNIQUE INDEX ux_lt_estimates_identity
ON lt_estimates (
    date,
    method,
    COALESCE(sport, ''),
    COALESCE(activity_id, -1)
);

CREATE INDEX idx_lt_estimates_method_date
ON lt_estimates(method, date);
