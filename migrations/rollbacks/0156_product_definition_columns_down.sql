-- Rollback for 0156. PUT THE WORKER BACK FIRST, to a version from before 0156:
-- the later one writes the new columns, so with them gone it refuses every
-- request card and every heartbeat.
--
-- Drops the seven new columns. Nothing is lost: each held a copy of its old
-- column, which 0156 left in place. Recreates promotion_card_dismissals as 0040
-- made it, empty; it held no rows when 0156 dropped it.

ALTER TABLE operator_request_cards DROP COLUMN tasks_queued;
ALTER TABLE operator_request_cards DROP COLUMN task_kind;
ALTER TABLE operator_request_cards DROP COLUMN task_state;
ALTER TABLE operator_request_cards DROP COLUMN work_kind;

ALTER TABLE fleet_status DROP COLUMN scheduler_routine_count;
ALTER TABLE fleet_status DROP COLUMN tasks_queued;
ALTER TABLE fleet_status DROP COLUMN tasks_running;

CREATE TABLE IF NOT EXISTS promotion_card_dismissals (
  entity_id     TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,

  -- Skill name as it appears in customer.yaml's persona.skills[].name.
  -- Free-form TEXT to track the canonical-config vocabulary without a
  -- portal-side enum (the vocabulary lives in customer.yaml, not here).
  skill         TEXT NOT NULL,

  -- The user who dismissed the card. Recorded for audit; the resolver does
  -- not key off this — the cooldown is per (entity, skill), not per user.
  dismissed_by  TEXT NOT NULL REFERENCES users(id),

  -- ISO 8601 UTC timestamp. The resolver compares this against the
  -- cooldown window (7 days at v1) to decide whether to suppress the card.
  dismissed_at  TEXT NOT NULL DEFAULT (datetime('now')),

  PRIMARY KEY (entity_id, skill)
);

CREATE INDEX IF NOT EXISTS idx_promotion_card_dismissals_entity
  ON promotion_card_dismissals(entity_id);
