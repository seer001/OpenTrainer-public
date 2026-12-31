-- 008_activity_exclude.sql
-- Manual analysis-exclusion flag (e.g. a vehicle ride recorded as an activity).
-- The raw row and its raw_json stay untouched; analysis loaders and doctor
-- row-level checks filter on it. Toggle via `opentrainer exclude <id>`.

ALTER TABLE activities ADD COLUMN excluded INTEGER NOT NULL DEFAULT 0;
