-- 012_activity_annotations_and_tags.sql — local metadata that Garmin sync cannot overwrite

CREATE TABLE activity_types (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL COLLATE NOCASE UNIQUE,
    sport       TEXT,
    color       TEXT,
    active      INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    sort_order  INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);

CREATE TABLE activity_annotations (
    activity_id        INTEGER PRIMARY KEY REFERENCES activities(id) ON DELETE CASCADE,
    title              TEXT,
    notes              TEXT,
    activity_type_id   INTEGER REFERENCES activity_types(id),
    route_name         TEXT,
    include_in_vo2max  INTEGER NOT NULL DEFAULT 1 CHECK (include_in_vo2max IN (0, 1)),
    version            INTEGER NOT NULL DEFAULT 1,
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);

CREATE TABLE tags (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL COLLATE NOCASE UNIQUE,
    color       TEXT,
    created_at  TEXT NOT NULL
);

CREATE TABLE activity_tags (
    activity_id INTEGER NOT NULL REFERENCES activities(id) ON DELETE CASCADE,
    tag_id      INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (activity_id, tag_id)
);

CREATE INDEX idx_activity_tags_tag ON activity_tags(tag_id, activity_id);
