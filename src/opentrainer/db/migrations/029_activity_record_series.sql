-- 029_activity_record_series.sql — stream series that were fetched and dropped
--
-- The `/activity/<id>/details` payload carries 26 metric series. The parser
-- read ten of them and discarded the rest on every sync, including the four
-- below — the ones worth charting on an activity page, and which have no
-- other source.
--
-- `activities.performance_condition` has existed as a column since the schema
-- did and has never held a value, because it is not in the activity summary at
-- all: it only ever arrives here, as `directPerformanceCondition`.
--
-- This is forward-looking by necessity. Stream payloads are only kept from
-- archive v2 onward, so a reparse recovers available captures and later
-- activities accumulate from the next sync.

ALTER TABLE activity_records ADD COLUMN performance_condition REAL;
ALTER TABLE activity_records ADD COLUMN stamina_available_pct REAL;
ALTER TABLE activity_records ADD COLUMN stamina_potential_pct REAL;
ALTER TABLE activity_records ADD COLUMN body_battery          REAL;

-- Cumulative distance, which the stream reports as `sumDistance`. Without it,
-- computing even splits means integrating pace over time, and that accumulates
-- about 1% of error over a 7 km run — enough to put every split boundary in
-- the wrong place and make the last one too long. Splits fall back to
-- integration when this is absent, and say which method they used.
ALTER TABLE activity_records ADD COLUMN distance_m            REAL;

-- Garmin Connect reports an activity's performance condition as a range
-- ("-3/±0" is the minimum and the maximum of the series). Keeping both makes
-- that reading reproducible without re-scanning the series.
ALTER TABLE activities ADD COLUMN performance_condition_min REAL;
ALTER TABLE activities ADD COLUMN performance_condition_max REAL;
