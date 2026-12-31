-- Persist an accepted adaptation instead of recomputing it on every request.
--
-- The adaptation endpoint has always been read-only: it recomputed the revised
-- menu from the athlete's current state each time it was called, so the menu
-- moved under the athlete whenever a night of HRV arrived, and adherence was
-- measured against a prescription nobody had ever been shown.
--
-- This table stores the adjustment the athlete ACCEPTED, per plan and date. It
-- is an override layer, not a rewrite: `plan_workouts` keeps what the plan
-- originally prescribed, so "what was I told to do" and "what did the plan
-- originally say" stay separately answerable. Deleting a row restores the
-- original session.
--
-- Accepting is deliberately an action rather than something that happens
-- automatically. A plan is a hypothesis about how this athlete will respond
-- (Kiely 2018); the athlete decides whether to act on the revision, and until
-- they do the preview stays live and keeps tracking their current state.

CREATE TABLE plan_workout_adjustments (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id            INTEGER NOT NULL REFERENCES training_plans(id) ON DELETE CASCADE,
    workout_id         INTEGER NOT NULL REFERENCES plan_workouts(id) ON DELETE CASCADE,
    -- The day this override applies to. Denormalised so the menu can join on a
    -- date range without walking plan_workouts first.
    date               TEXT    NOT NULL,
    accepted_at        TEXT    NOT NULL,
    -- What the engine decided and why, kept so an accepted change can still be
    -- explained months later when the state that produced it is long gone.
    action             TEXT    NOT NULL,
    reason             TEXT    NOT NULL,
    scale              REAL,
    from_type          TEXT    NOT NULL,
    -- The revised session. NULL workout_type means "rest".
    workout_type       TEXT,
    target_duration_s  REAL,
    target_load        REAL,
    prescription_json  TEXT CHECK (prescription_json IS NULL OR json_valid(prescription_json)),
    -- The readiness snapshot behind the decision, for the same reason.
    state_json         TEXT CHECK (state_json IS NULL OR json_valid(state_json)),

    UNIQUE (plan_id, workout_id)
);

CREATE INDEX idx_plan_workout_adjustments_plan_date
    ON plan_workout_adjustments(plan_id, date);
