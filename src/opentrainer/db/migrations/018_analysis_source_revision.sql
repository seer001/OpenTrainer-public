-- 018_analysis_source_revision.sql — generation guard for atomic analysis publish

CREATE TABLE analysis_state (
    id                  INTEGER PRIMARY KEY CHECK (id = 1),
    source_revision     INTEGER NOT NULL DEFAULT 0 CHECK (source_revision >= 0),
    built_revision      INTEGER NOT NULL DEFAULT 0 CHECK (built_revision >= 0),
    last_built_as_of    TEXT
);

INSERT INTO analysis_state (
    id, source_revision, built_revision, last_built_as_of
) VALUES (1, 0, 0, NULL);
