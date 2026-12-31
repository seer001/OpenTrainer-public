-- 020_durable_sync_jobs.sql — resumable jobs, per-item state, domain cursors

CREATE TABLE sync_jobs (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    job_key             TEXT NOT NULL UNIQUE CHECK (trim(job_key) <> ''),
    operation           TEXT NOT NULL CHECK (trim(operation) <> ''),
    submitted_by        TEXT NOT NULL CHECK (trim(submitted_by) <> ''),
    status              TEXT NOT NULL DEFAULT 'queued'
                            CHECK (
                                status IN (
                                    'queued',
                                    'running',
                                    'success',
                                    'partial',
                                    'failed',
                                    'cancelled'
                                )
                            ),
    submitted_at        TEXT NOT NULL,
    started_at          TEXT,
    ended_at            TEXT,
    cancel_requested_at TEXT,
    requested_from      TEXT,
    requested_through   TEXT,
    parameters_json     TEXT
                            CHECK (
                                parameters_json IS NULL
                                OR json_valid(parameters_json)
                            ),
    total_items         INTEGER NOT NULL DEFAULT 0 CHECK (total_items >= 0),
    completed_items     INTEGER NOT NULL DEFAULT 0 CHECK (completed_items >= 0),
    failed_items        INTEGER NOT NULL DEFAULT 0 CHECK (failed_items >= 0),
    error_code          TEXT,
    error_message       TEXT,
    legacy_sync_run_id  INTEGER
                            REFERENCES sync_runs(id) ON DELETE SET NULL,
    CHECK (
        requested_from IS NULL
        OR requested_through IS NULL
        OR requested_from <= requested_through
    ),
    CHECK (completed_items + failed_items <= total_items)
);

CREATE TABLE sync_job_items (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id          INTEGER NOT NULL
                        REFERENCES sync_jobs(id) ON DELETE CASCADE,
    ordinal         INTEGER NOT NULL DEFAULT 0 CHECK (ordinal >= 0),
    domain          TEXT NOT NULL CHECK (trim(domain) <> ''),
    item_key        TEXT NOT NULL CHECK (trim(item_key) <> ''),
    status          TEXT NOT NULL DEFAULT 'pending'
                        CHECK (
                            status IN (
                                'pending',
                                'running',
                                'success',
                                'failed',
                                'skipped',
                                'cancelled'
                            )
                        ),
    attempts        INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    available_at    TEXT,
    started_at      TEXT,
    ended_at        TEXT,
    cursor_before   TEXT,
    cursor_after    TEXT,
    error_code      TEXT,
    error_message   TEXT,
    result_json     TEXT
                        CHECK (
                            result_json IS NULL
                            OR json_valid(result_json)
                        ),
    UNIQUE (job_id, domain, item_key)
);

CREATE TABLE sync_cursors (
    domain           TEXT NOT NULL CHECK (trim(domain) <> ''),
    cursor_key       TEXT NOT NULL DEFAULT 'default'
                        CHECK (trim(cursor_key) <> ''),
    cursor_value     TEXT,
    coverage_start   TEXT,
    coverage_through TEXT,
    last_success_at  TEXT,
    last_job_item_id INTEGER
                         REFERENCES sync_job_items(id) ON DELETE SET NULL,
    revision         INTEGER NOT NULL DEFAULT 0 CHECK (revision >= 0),
    updated_at       TEXT NOT NULL,
    PRIMARY KEY (domain, cursor_key),
    CHECK (
        coverage_start IS NULL
        OR coverage_through IS NULL
        OR coverage_start <= coverage_through
    )
);

CREATE INDEX idx_sync_jobs_status_submitted
    ON sync_jobs(status, submitted_at);
CREATE INDEX idx_sync_job_items_job_status_ordinal
    ON sync_job_items(job_id, status, ordinal);
CREATE INDEX idx_sync_job_items_retry
    ON sync_job_items(status, available_at)
    WHERE status IN ('pending', 'failed');
CREATE INDEX idx_sync_cursors_last_success
    ON sync_cursors(domain, last_success_at);
