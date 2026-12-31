-- Somewhere to keep the ONE routine session the athlete decided to do.
--
-- `analysis/planning/routine.py` produces a fourteen-day menu for an athlete
-- with no goal race, recomputed from scratch every day. That menu is a forecast
-- and deliberately owns no rows: it is how the next fortnight is trending, not a
-- commitment. What does deserve a row is the moment the athlete adopts one day's
-- session, because from then on there is something to compare an activity to.
--
-- One row per date. Adoption is per session — "I am doing this today" — so a
-- second adoption of the same date replaces the first rather than accumulating
-- versions of a decision that was never made twice.
--
-- Deliberately NOT a training plan. A plan carries a race date, phases and a
-- single-active invariant (ADR-0005); none of that is true here, and synthesising
-- a fake race date to reuse the table would put a fiction in the data to save a
-- table. `injury_reports.plan_id` being nullable is the same admission: planning
-- artefacts exist that no plan owns.
--
-- Completion is NOT stored. It is recomputed from the matched activity's current
-- normalized load, so rebuilding the analysis cannot leave a stale percentage
-- behind. The readiness band IS stored, because it is a fact about the moment of
-- adoption that later data cannot reconstruct.

CREATE TABLE routine_workouts (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    date              TEXT    NOT NULL,
    adopted_at        TEXT    NOT NULL,
    sport             TEXT    NOT NULL,
    workout_type      TEXT    NOT NULL,
    prescription_json TEXT    CHECK (prescription_json IS NULL OR json_valid(prescription_json)),
    target_load       REAL,
    target_duration_s REAL,
    -- green|amber|red|unknown at the moment of adoption.
    readiness_band    TEXT,
    activity_id       INTEGER REFERENCES activities(id) ON DELETE SET NULL,
    match_confirmed   INTEGER NOT NULL DEFAULT 0 CHECK (match_confirmed IN (0, 1)),
    note              TEXT
);

CREATE UNIQUE INDEX uq_routine_workouts_date ON routine_workouts(date);
CREATE INDEX idx_routine_workouts_activity ON routine_workouts(activity_id);
