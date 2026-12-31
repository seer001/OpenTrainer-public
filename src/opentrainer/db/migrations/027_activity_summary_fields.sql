-- 027_activity_summary_fields.sql — columns for what the archive already holds
--
-- Garmin's activity summary carries 57 keys; the parser read about half. The
-- rest were captured, stored on this machine, and then discarded on the way
-- into the database — so a reparse can backfill every one of them without a
-- single new request. The migration keeps each optional field nullable because
-- source coverage varies by device, activity type, and recording settings.
--
-- garmin_rpe and garmin_feel are deliberately NOT the existing rpe/feeling
-- columns. Those hold what the athlete typed in this application, and the
-- archive replay path writes activities with replace_source=True — so parsing
-- Garmin's value into the same column would silently overwrite an athlete's
-- own answer the next time the archive replayed. Two columns keep the question
-- "who said this?" answerable; the read path prefers the athlete's.

ALTER TABLE activities ADD COLUMN moving_duration_s           REAL;
ALTER TABLE activities ADD COLUMN moderate_intensity_min      INTEGER;
ALTER TABLE activities ADD COLUMN vigorous_intensity_min      INTEGER;
-- Garmin reports two different stamina measures and they are not
-- interchangeable: potential is the ceiling the athlete could still reach,
-- available is what was left at the worst moment. The column names keep them
-- apart so the two can never be conflated.
ALTER TABLE activities ADD COLUMN stamina_potential_begin_pct REAL;
ALTER TABLE activities ADD COLUMN stamina_potential_end_pct   REAL;
ALTER TABLE activities ADD COLUMN stamina_min_available_pct   REAL;
ALTER TABLE activities ADD COLUMN weather_temp_max_c          REAL;
ALTER TABLE activities ADD COLUMN weather_temp_min_c          REAL;
ALTER TABLE activities ADD COLUMN total_steps                 INTEGER;
ALTER TABLE activities ADD COLUMN max_power_w                 REAL;
ALTER TABLE activities ADD COLUMN min_power_w                 REAL;
ALTER TABLE activities ADD COLUMN total_work_kj               REAL;

-- Garmin Connect records these on a 0–100 scale in fixed steps: RPE arrives as
-- {10, 20, … 100} and feel as {0, 25, 50, 75, 100}. Both are stored here on
-- the same 1–10 and 1–5 scales the athlete's own columns use, so the two are
-- directly comparable and the read path can fall back without converting.
ALTER TABLE activities ADD COLUMN garmin_rpe  INTEGER CHECK (garmin_rpe  IS NULL OR garmin_rpe  BETWEEN 1 AND 10);
ALTER TABLE activities ADD COLUMN garmin_feel INTEGER CHECK (garmin_feel IS NULL OR garmin_feel BETWEEN 1 AND 5);
