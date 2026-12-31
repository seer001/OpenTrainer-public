-- Normalize historical Garmin PR timestamps that were stored as Unix epoch
-- milliseconds.  ISO timestamps already in the column are left untouched.
UPDATE personal_records
SET achieved_at =
    strftime(
        '%Y-%m-%dT%H:%M:%f',
        CAST(trim(achieved_at) AS REAL) / 1000.0,
        'unixepoch'
    ) || '+00:00'
WHERE trim(achieved_at) NOT GLOB '*[^0-9]*'
  AND CAST(trim(achieved_at) AS INTEGER) >= 100000000000
  AND CAST(trim(achieved_at) AS INTEGER) <= 253402300799999;
