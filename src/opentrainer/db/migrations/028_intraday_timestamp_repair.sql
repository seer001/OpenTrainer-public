-- 028_intraday_timestamp_repair.sql — intraday rows keyed by a raw epoch
--
-- `_normalize_ts` assumed that a timestamp arriving as a string was already
-- ISO-8601 and returned it untouched. Garmin sometimes sends the epoch as a
-- string of digits, so those rows were stored keyed "1779465600000" alongside
-- ISO ones.
--
-- Digits sort before letters, so every affected row landed outside any
-- date range query and ahead of every real date in an ordered scan. On this
-- athlete's database that was 5,376 of 171,617 heart-rate samples and 3,066 of
-- 96,513 stress samples — three percent of each, all from 2026-05-22 onward.
-- Nothing surfaced it because no endpoint reads these tables yet. SpO2 was
-- unaffected.
--
-- Running this against a copy of production removed exactly 5,376 and 3,066
-- rows: every epoch-keyed row collided with an ISO row for the same instant,
-- so they were duplicates rather than readings that had gone missing. No
-- unique sample is lost here — OR REPLACE keeps the converted row and drops
-- the duplicate.

UPDATE OR REPLACE intraday_hr
   SET timestamp = strftime('%Y-%m-%dT%H:%M:%S+00:00', CAST(timestamp AS INTEGER) / 1000, 'unixepoch')
 WHERE timestamp GLOB '[0-9]*'
   AND timestamp NOT GLOB '[0-9][0-9][0-9][0-9]-*';

UPDATE OR REPLACE intraday_stress
   SET timestamp = strftime('%Y-%m-%dT%H:%M:%S+00:00', CAST(timestamp AS INTEGER) / 1000, 'unixepoch')
 WHERE timestamp GLOB '[0-9]*'
   AND timestamp NOT GLOB '[0-9][0-9][0-9][0-9]-*';

UPDATE OR REPLACE intraday_spo2
   SET timestamp = strftime('%Y-%m-%dT%H:%M:%S+00:00', CAST(timestamp AS INTEGER) / 1000, 'unixepoch')
 WHERE timestamp GLOB '[0-9]*'
   AND timestamp NOT GLOB '[0-9][0-9][0-9][0-9]-*';
