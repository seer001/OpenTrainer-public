-- parse_api_activity used to let summaryDTO.movingDuration=0.0 win over the
-- real duration (indoor trainer rides, breathwork). The parser now skips
-- zeros; this fixes rows already written with duration_s=0 from their stored
-- raw_json. FIT-sourced rows (fit_file_path set) are authoritative and skipped.

UPDATE activities
SET duration_s = COALESCE(
        NULLIF(json_extract(raw_json, '$.summaryDTO.movingDuration'), 0.0),
        NULLIF(json_extract(raw_json, '$.summaryDTO.duration'), 0.0),
        NULLIF(json_extract(raw_json, '$.summaryDTO.elapsedDuration'), 0.0)
    )
WHERE duration_s = 0
  AND fit_file_path IS NULL
  AND raw_json IS NOT NULL
  AND COALESCE(
        NULLIF(json_extract(raw_json, '$.summaryDTO.movingDuration'), 0.0),
        NULLIF(json_extract(raw_json, '$.summaryDTO.duration'), 0.0),
        NULLIF(json_extract(raw_json, '$.summaryDTO.elapsedDuration'), 0.0)
    ) IS NOT NULL;
