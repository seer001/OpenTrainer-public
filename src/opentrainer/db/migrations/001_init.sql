-- 001_init.sql — schema_version + metadata tables

-- Enable WAL journal mode for better concurrent reads (one-time DB setting).
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS schema_version (
    version    INTEGER PRIMARY KEY,
    applied_at TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at    TEXT    NOT NULL,
    ended_at      TEXT,
    mode          TEXT    NOT NULL CHECK (mode IN ('api', 'fit')),
    status        TEXT    NOT NULL CHECK (status IN ('running', 'success', 'failure')),
    items_synced INTEGER  NOT NULL DEFAULT 0,
    error         TEXT,
    notes         TEXT
);

CREATE INDEX IF NOT EXISTS idx_sync_runs_started_at ON sync_runs (started_at);

CREATE TABLE IF NOT EXISTS raw_files (
    path         TEXT    PRIMARY KEY,
    sha256       TEXT    NOT NULL,
    source       TEXT    NOT NULL CHECK (source IN ('fit_usb', 'api_export')),
    captured_at  TEXT    NOT NULL,
    parsed_at    TEXT
);

CREATE INDEX IF NOT EXISTS idx_raw_files_sha256 ON raw_files (sha256);
CREATE INDEX IF NOT EXISTS idx_raw_files_source ON raw_files (source);
