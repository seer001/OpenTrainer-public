-- 017_plan_adherence_uniqueness.sql — one confirmed adherence per plan/activity

CREATE UNIQUE INDEX IF NOT EXISTS uq_plan_adherence_workout_confirmed
ON plan_adherence(plan_workout_id)
WHERE plan_workout_id IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS uq_plan_adherence_activity_confirmed
ON plan_adherence(activity_id)
WHERE activity_id IS NOT NULL;
