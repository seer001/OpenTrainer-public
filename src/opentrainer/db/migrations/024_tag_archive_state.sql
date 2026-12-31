-- 024_tag_archive_state.sql — make tag lifecycle an explicit projection state

ALTER TABLE tags
ADD COLUMN active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1));

CREATE INDEX idx_tags_active_name
ON tags(active, name COLLATE NOCASE);
