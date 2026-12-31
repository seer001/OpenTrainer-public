-- 014_preferences_and_saved_views.sql — versioned local UI configuration

CREATE TABLE app_preferences (
    key             TEXT PRIMARY KEY,
    value_json      TEXT NOT NULL,
    schema_version  INTEGER NOT NULL DEFAULT 1,
    updated_at      TEXT NOT NULL
);

CREATE TABLE saved_views (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    view_type       TEXT NOT NULL CHECK (view_type IN ('activities', 'report')),
    name            TEXT NOT NULL,
    config_json     TEXT NOT NULL,
    schema_version  INTEGER NOT NULL DEFAULT 1,
    is_default      INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    UNIQUE (view_type, name)
);

CREATE UNIQUE INDEX idx_saved_views_default_per_type
ON saved_views(view_type)
WHERE is_default = 1;

CREATE TABLE dashboard_layouts (
    id              INTEGER PRIMARY KEY CHECK (id = 1),
    layout_json     TEXT NOT NULL,
    schema_version  INTEGER NOT NULL DEFAULT 1,
    updated_at      TEXT NOT NULL
);
