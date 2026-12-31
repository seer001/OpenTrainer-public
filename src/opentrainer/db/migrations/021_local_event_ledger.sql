-- 021_local_event_ledger.sql — immutable local writes and export outbox

CREATE TABLE local_events (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    event_key            TEXT NOT NULL UNIQUE CHECK (trim(event_key) <> ''),
    aggregate_type       TEXT NOT NULL CHECK (trim(aggregate_type) <> ''),
    aggregate_key        TEXT NOT NULL CHECK (trim(aggregate_key) <> ''),
    event_type           TEXT NOT NULL CHECK (trim(event_type) <> ''),
    event_schema_version INTEGER NOT NULL DEFAULT 1
                             CHECK (event_schema_version >= 1),
    occurred_at          TEXT NOT NULL,
    recorded_at          TEXT NOT NULL,
    origin               TEXT NOT NULL DEFAULT 'local'
                             CHECK (trim(origin) <> ''),
    correlation_key      TEXT,
    causation_key        TEXT,
    payload_json         TEXT NOT NULL CHECK (json_valid(payload_json))
);

CREATE TRIGGER local_events_immutable_update
BEFORE UPDATE ON local_events
BEGIN
    SELECT RAISE(ABORT, 'local event ledger is immutable');
END;

CREATE TRIGGER local_events_immutable_delete
BEFORE DELETE ON local_events
BEGIN
    SELECT RAISE(ABORT, 'local event ledger is immutable');
END;

CREATE TABLE export_outbox (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    local_event_id  INTEGER NOT NULL
                        REFERENCES local_events(id) ON DELETE RESTRICT,
    destination     TEXT NOT NULL CHECK (trim(destination) <> ''),
    status          TEXT NOT NULL DEFAULT 'pending'
                        CHECK (
                            status IN (
                                'pending',
                                'inflight',
                                'sent',
                                'failed',
                                'dead_letter'
                            )
                        ),
    attempts        INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    created_at      TEXT NOT NULL,
    available_at    TEXT NOT NULL,
    locked_at       TEXT,
    locked_by       TEXT,
    sent_at         TEXT,
    last_error      TEXT,
    envelope_json   TEXT
                        CHECK (
                            envelope_json IS NULL
                            OR json_valid(envelope_json)
                        ),
    UNIQUE (local_event_id, destination)
);

CREATE INDEX idx_local_events_aggregate
    ON local_events(aggregate_type, aggregate_key, id);
CREATE INDEX idx_local_events_occurred_at
    ON local_events(occurred_at);
CREATE INDEX idx_export_outbox_dispatch
    ON export_outbox(status, available_at, id)
    WHERE status IN ('pending', 'failed');
