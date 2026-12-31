-- 022_lap_provenance_active_plan.sql — lap evidence, domain coverage,
-- and the database-level invariant that only one plan may be active.

ALTER TABLE activity_laps
    ADD COLUMN source TEXT NOT NULL DEFAULT 'legacy_db'
        CHECK (trim(source) <> '');
ALTER TABLE activity_laps
    ADD COLUMN source_lap_key TEXT;
ALTER TABLE activity_laps
    ADD COLUMN archive_capture_id INTEGER
        REFERENCES archive_captures(id) ON DELETE SET NULL;
ALTER TABLE activity_laps
    ADD COLUMN lap_kind TEXT NOT NULL DEFAULT 'unknown'
        CHECK (lap_kind IN ('lap', 'event', 'unknown'));
ALTER TABLE activity_laps
    ADD COLUMN quality_flag TEXT NOT NULL DEFAULT 'legacy_unclassified'
        CHECK (
            quality_flag IN (
                'ok',
                'zero_distance',
                'short_event',
                'missing_distance',
                'legacy_unclassified'
            )
        );
ALTER TABLE activity_laps
    ADD COLUMN is_canonical INTEGER NOT NULL DEFAULT 1
        CHECK (is_canonical IN (0, 1));

CREATE INDEX idx_activity_laps_capture
    ON activity_laps(archive_capture_id);
CREATE INDEX idx_activity_laps_canonical
    ON activity_laps(activity_id, is_canonical, lap_index);

CREATE TABLE activity_data_coverage (
    activity_id        INTEGER NOT NULL
                           REFERENCES activities(id) ON DELETE CASCADE,
    domain             TEXT NOT NULL
                           CHECK (domain IN ('records', 'laps', 'zones')),
    state              TEXT NOT NULL
                           CHECK (
                               state IN (
                                   'unknown',
                                   'pending',
                                   'present',
                                   'complete',
                                   'partial',
                                   'failed',
                                   'not_provided'
                               )
                           ),
    source             TEXT NOT NULL CHECK (trim(source) <> ''),
    archive_capture_id INTEGER
                           REFERENCES archive_captures(id) ON DELETE SET NULL,
    parser_version     TEXT,
    item_count         INTEGER NOT NULL DEFAULT 0 CHECK (item_count >= 0),
    checked_at         TEXT,
    last_success_at    TEXT,
    error_code         TEXT,
    error_message      TEXT,
    details_json       TEXT
                           CHECK (
                               details_json IS NULL
                               OR json_valid(details_json)
                           ),
    PRIMARY KEY (activity_id, domain)
);

-- Existing projections prove that rows are present, not that a source fetch was
-- complete.  Keeping this distinction allows missing laps to be retried even
-- when records already exist.
INSERT INTO activity_data_coverage (
    activity_id, domain, state, source, item_count
)
SELECT activity_id, 'records', 'present', 'legacy_db_seed', COUNT(*)
FROM activity_records
GROUP BY activity_id;

INSERT INTO activity_data_coverage (
    activity_id, domain, state, source, item_count
)
SELECT activity_id, 'laps', 'present', 'legacy_db_seed', COUNT(*)
FROM activity_laps
GROUP BY activity_id;

INSERT INTO activity_data_coverage (
    activity_id, domain, state, source, item_count
)
SELECT activity_id, 'zones', 'present', 'legacy_db_seed', COUNT(*)
FROM activity_zones
GROUP BY activity_id;

CREATE INDEX idx_activity_data_coverage_state
    ON activity_data_coverage(domain, state);
CREATE INDEX idx_activity_data_coverage_capture
    ON activity_data_coverage(archive_capture_id);

CREATE UNIQUE INDEX uq_training_plans_single_active
    ON training_plans(status)
    WHERE status = 'active';
