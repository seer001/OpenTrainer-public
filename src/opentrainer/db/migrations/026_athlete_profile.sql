-- 026_athlete_profile.sql — athlete profile as data, not configuration
--
-- max_hr, gender, birth_year and HR zones lived only in config.toml, so they
-- could not be edited from the dashboard, were not covered by backups of the
-- database, and did not replay from the archive.
--
-- height_cm is new. It is what lets a plain bathroom scale produce a BMI: a
-- body-composition scanner reports one, a scale does not, and deriving it needs
-- a height that had nowhere to live before.
--
-- Singleton, like analysis_state: this is a local-first single-athlete app, and
-- a profile table that could hold two rows would invite a "which one?" bug with
-- no user-visible way to answer it. Values that genuinely change over time
-- (weight, body fat) belong in weight_log, which is already a time series.

CREATE TABLE athlete_profile (
    id                     INTEGER PRIMARY KEY CHECK (id = 1),
    height_cm              REAL    CHECK (height_cm IS NULL OR height_cm > 0),
    birth_date             TEXT,
    gender                 TEXT    CHECK (gender IS NULL OR gender IN ('male', 'female')),
    max_hr                 INTEGER CHECK (max_hr IS NULL OR max_hr > 0),
    resting_hr             INTEGER CHECK (resting_hr IS NULL OR resting_hr > 0),
    hr_zones_json          TEXT    CHECK (hr_zones_json IS NULL OR json_valid(hr_zones_json)),
    hr_zones_cycling_json  TEXT    CHECK (
                               hr_zones_cycling_json IS NULL
                               OR json_valid(hr_zones_cycling_json)
                           ),
    updated_at             TEXT    NOT NULL
);

-- Created empty rather than pre-filled: every column is optional and the
-- analysis layer already derives sensible values from the data. An empty
-- profile means "nothing has been stated", which config.toml can still answer.
