-- 019_archive_v2.sql — content-addressed raw archive contract
--
-- `raw_files` remains available as a compatibility ledger until archive
-- reindex/replay has verified every legacy file.  These tables are the v2
-- source of truth and intentionally do not guess the configured raw root
-- during a schema-only migration.

CREATE TABLE archive_blobs (
    sha256          TEXT PRIMARY KEY
                        CHECK (
                            length(sha256) = 64
                            AND sha256 = lower(sha256)
                            AND sha256 NOT GLOB '*[^0-9a-f]*'
                        ),
    relative_path   TEXT NOT NULL UNIQUE
                        CHECK (
                            relative_path <> ''
                            AND relative_path NOT LIKE '/%'
                            AND relative_path NOT LIKE '../%'
                            AND relative_path NOT LIKE '%/../%'
                            AND relative_path NOT LIKE '%/..'
                            AND relative_path NOT LIKE '%\%'
                        ),
    byte_size       INTEGER NOT NULL CHECK (byte_size >= 0),
    stored_at       TEXT NOT NULL,
    media_type      TEXT,
    compression     TEXT,
    storage_version INTEGER NOT NULL DEFAULT 1 CHECK (storage_version >= 1)
);

CREATE TABLE archive_captures (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    blob_sha256         TEXT NOT NULL
                            REFERENCES archive_blobs(sha256) ON DELETE RESTRICT,
    domain              TEXT NOT NULL CHECK (trim(domain) <> ''),
    source              TEXT NOT NULL CHECK (trim(source) <> ''),
    source_key          TEXT NOT NULL CHECK (trim(source_key) <> ''),
    captured_at         TEXT NOT NULL,
    parser_name         TEXT,
    parser_version      TEXT,
    parse_status        TEXT NOT NULL DEFAULT 'stored'
                            CHECK (
                                parse_status IN (
                                    'stored', 'parsed', 'failed', 'repair_needed'
                                )
                            ),
    parsed_at           TEXT,
    parse_error_code    TEXT,
    parse_error         TEXT,
    coverage_provenance TEXT NOT NULL DEFAULT 'original_payload'
                            CHECK (
                                coverage_provenance IN (
                                    'original_payload',
                                    'legacy_db_seed',
                                    'imported_file',
                                    'local_event'
                                )
                            ),
    coverage_start      TEXT,
    coverage_end        TEXT,
    metadata_json       TEXT
                            CHECK (
                                metadata_json IS NULL
                                OR json_valid(metadata_json)
                            ),
    CHECK (
        parse_status <> 'failed'
        OR (parse_error IS NOT NULL AND trim(parse_error) <> '')
    ),
    CHECK (
        coverage_start IS NULL
        OR coverage_end IS NULL
        OR coverage_start <= coverage_end
    ),
    UNIQUE (domain, source, source_key, captured_at, blob_sha256)
);

CREATE INDEX idx_archive_captures_domain_source_key
    ON archive_captures(domain, source, source_key);
CREATE INDEX idx_archive_captures_captured_at
    ON archive_captures(captured_at);
CREATE INDEX idx_archive_captures_parse_status
    ON archive_captures(parse_status);
CREATE INDEX idx_archive_captures_blob
    ON archive_captures(blob_sha256);
