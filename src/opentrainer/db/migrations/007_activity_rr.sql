-- src/opentrainer/db/migrations/007_activity_rr.sql
-- Beat-to-beat R-R intervals (artifact-corrected) for DFA-α1 (Phase B).

CREATE TABLE IF NOT EXISTS activity_rr (
    activity_id INTEGER NOT NULL REFERENCES activities(id) ON DELETE CASCADE,
    seq         INTEGER NOT NULL,   -- beat index, 0-based
    rr_ms       REAL    NOT NULL,   -- artifact-corrected R-R interval (milliseconds)
    PRIMARY KEY (activity_id, seq)
);
