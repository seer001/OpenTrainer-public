-- Somewhere for the athlete to say something hurts.
--
-- `analysis/planning/injury.py` could already narrow what the scheduler may
-- prescribe — suspend the sport, cap the zone, walk a graded return — and none
-- of it was reachable, because nothing in the product could report an injury.
--
-- History rather than a single current row: a return-to-running protocol is
-- symptom-gated in both directions, so "what did I report and when" is the
-- record that decides whether a stage advances or steps back. The current
-- status is the most recent row for its plan.
--
-- Pain is stored as the athlete reported it. The 0-10 scale and the threshold
-- that counts as tolerated are a convention from return-to-running practice,
-- not a finding, and the convention lives in constants where it can be seen.

CREATE TABLE injury_reports (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
    -- NULL means "not tied to a plan": an athlete can be hurt without one.
    plan_id               INTEGER REFERENCES training_plans(id) ON DELETE CASCADE,
    reported_at           TEXT    NOT NULL,
    date                  TEXT    NOT NULL,
    state                 TEXT    NOT NULL
        CHECK (state IN ('none', 'niggle', 'acute', 'returning')),
    tissue                TEXT
        CHECK (tissue IS NULL OR tissue IN
               ('bone_stress', 'tendon', 'muscle', 'joint', 'other')),
    site                  TEXT,
    pain_during           REAL CHECK (pain_during IS NULL OR (pain_during BETWEEN 0 AND 10)),
    pain_next_day         REAL CHECK (pain_next_day IS NULL OR (pain_next_day BETWEEN 0 AND 10)),
    -- Index into injury.RETURN_STAGES while returning.
    stage                 INTEGER NOT NULL DEFAULT 0 CHECK (stage >= 0),
    pre_injury_weekly_min REAL,
    note                  TEXT
);

CREATE INDEX idx_injury_reports_date ON injury_reports(date DESC);
CREATE INDEX idx_injury_reports_plan ON injury_reports(plan_id, date DESC);
