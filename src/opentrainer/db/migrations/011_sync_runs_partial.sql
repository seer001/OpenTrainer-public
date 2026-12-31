-- 011_sync_runs_partial.sql — allow honest partial-success sync outcomes

-- SQLite cannot alter a CHECK constraint in place, so rebuild the table while
-- retaining every existing column, row, primary key, and supporting index.
CREATE TABLE sync_runs_v11 (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at    TEXT    NOT NULL,
    ended_at      TEXT,
    mode          TEXT    NOT NULL CHECK (mode IN ('api', 'fit')),
    status        TEXT    NOT NULL
                              CHECK (status IN ('running', 'success', 'partial', 'failure')),
    items_synced INTEGER  NOT NULL DEFAULT 0,
    error         TEXT,
    notes         TEXT
);

INSERT INTO sync_runs_v11 (
    id, started_at, ended_at, mode, status, items_synced, error, notes
)
SELECT id, started_at, ended_at, mode, status, items_synced, error, notes
FROM sync_runs;

DROP TABLE sync_runs;
ALTER TABLE sync_runs_v11 RENAME TO sync_runs;

CREATE INDEX idx_sync_runs_started_at ON sync_runs (started_at);
