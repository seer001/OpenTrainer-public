-- 016_analysis_invalidations.sql — explicit freshness state for derived snapshots

CREATE TABLE analysis_invalidations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    scope       TEXT NOT NULL CHECK (scope IN ('all', 'daily', 'activity')),
    activity_id INTEGER REFERENCES activities(id) ON DELETE CASCADE,
    from_date   TEXT,
    reason      TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    CHECK (
        (scope = 'all' AND activity_id IS NULL AND from_date IS NULL)
        OR (scope = 'daily' AND activity_id IS NULL AND from_date IS NOT NULL)
        OR (scope = 'activity' AND activity_id IS NOT NULL AND from_date IS NOT NULL)
    )
);

CREATE INDEX idx_analysis_invalidations_scope_date
ON analysis_invalidations(scope, from_date);

CREATE INDEX idx_analysis_invalidations_activity
ON analysis_invalidations(activity_id);
