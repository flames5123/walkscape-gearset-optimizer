-- Register the `xp_per_recipe_goals` feature flag (per-session FAC gate).
-- Enablement is via the admin FAC panel or the hardcoded allowlist in
-- database.py (_XP_PER_RECIPE_GOALS_ALWAYS_ENABLED). No schema change.
SELECT 1 WHERE 1 = 0;
