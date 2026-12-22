-- Migration: flag goals-report AND Fastest Craft rows stale for characters
-- whose tool-slot count changed in the 30/50/70 re-level game update.
--
-- Game update: tool slots 4/5/6 now unlock at character level 30/50/70
-- (was 20/50/80). Only two true-level bands actually changed slot count:
--   level 20-29  lost slot 4  (4 -> 3)
--   level 70-79  gained slot 6 (5 -> 6)
-- Every other level is unchanged and must NOT be touched.
--
-- Stale detection keys on character state, not on the slot rule, so these
-- stored results would never re-optimize on their own. Two writes below:
--
--   1. stats_report_results: set optimization_version to 0 so
--      detect_stale_scopes flags every scope version_bump stale. Covers ALL
--      categories at once (xp, coins, chests, chests_recipes, new_items,
--      target_items). Next Optimize rewrites each row at the current version.
--
--   2. fastest_craft_results: Fastest Craft has NO version column (staleness
--      is computed live). Its base craft node carries a private scope key the
--      detector never emits, so it won't inherit (1). DELETE the stored rows
--      (same as db.delete_fastest_craft_results) so the craft drops into the
--      (expanded - stored) TODO set -> the "Steps per Recipe" chip shows (!)
--      and the next FC run re-solves it from scratch, slot included.
--
--      TODO IN FUTURE: DO NOT DELETE THIS AND DO A NEW WAY. Deleting the row
--      makes the chip show (!) but THROWS AWAY the stored result, so the user
--      loses the number until they re-run and we cannot tell them WHY it went
--      stale ("Optimizer was updated -- re-run for fresh scores", the way the
--      other sections do). The point of stale detection is to TELL the user,
--      not silently drop their data. The right fix is a persistent FC stale
--      signal that KEEPS the row: give fastest_craft_results its own version /
--      tool-slot-count signature (or a stale flag) that live_stale_items reads,
--      so the row stays, shows the (!) with a reason, and only re-solves on
--      demand. When that lands, change this statement back to a non-destructive
--      update and keep the stored rows.
--
-- Character level comes from character_config->>'steps'. Step bounds below
-- are the true/wiki thresholds from util.walkscape_constants
-- (character_level_from_steps, after the off-by-one fix):
--   level 20 at >= 20562 steps      level 30 at >= 61469.8 steps
--   level 70 at >= 3393084.2 steps   level 80 at >= 9135912.8 steps
--
-- Rerunnable: safe to run again. To reuse after a FUTURE tool-slot threshold
-- change, recompute the step bounds for the new changed-level bands and swap
-- the two ranges in BOTH subqueries below.

UPDATE stats_report_results
SET optimization_version = 0
WHERE optimization_version > 0
  AND session_uuid IN (
    SELECT uuid
    FROM sessions
    WHERE character_config IS JSON
      AND (character_config::jsonb ->> 'steps') ~ '^[0-9]+(\.[0-9]+)?$'
      AND (
            (   (character_config::jsonb ->> 'steps')::numeric >= 20562.0
            AND (character_config::jsonb ->> 'steps')::numeric <  61469.8 )
         OR (   (character_config::jsonb ->> 'steps')::numeric >= 3393084.2
            AND (character_config::jsonb ->> 'steps')::numeric <  9135912.8 )
          )
  );

DELETE FROM fastest_craft_results
WHERE session_uuid IN (
    SELECT uuid
    FROM sessions
    WHERE character_config IS JSON
      AND (character_config::jsonb ->> 'steps') ~ '^[0-9]+(\.[0-9]+)?$'
      AND (
            (   (character_config::jsonb ->> 'steps')::numeric >= 20562.0
            AND (character_config::jsonb ->> 'steps')::numeric <  61469.8 )
         OR (   (character_config::jsonb ->> 'steps')::numeric >= 3393084.2
            AND (character_config::jsonb ->> 'steps')::numeric <  9135912.8 )
          )
  );
