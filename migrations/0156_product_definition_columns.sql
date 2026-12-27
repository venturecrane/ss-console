-- 0156: request cards and seat status get the Product Definition's column names.
--
-- Adds each new column beside its old one and copies the old value in. The old
-- columns stay and every reader still uses them; the Worker writes both from
-- here on (src/lib/db/renamed-columns.ts). Nothing is renamed or rebuilt, so the
-- Worker running while this applies, which names only the old columns, works
-- unchanged.
--
-- The copy is plain on purpose: in jobs_queued '' means "the turn queued none"
-- and NULL means "the seat was too old to say", and both must survive.
--
-- Also drops promotion_card_dismissals (migration 0040). The card and all code
-- that used the table were deleted in #2732.
--
-- Manual-only rollback at
-- migrations/rollbacks/0156_product_definition_columns_down.sql.

ALTER TABLE operator_request_cards ADD COLUMN work_kind TEXT;
ALTER TABLE operator_request_cards ADD COLUMN task_state TEXT
  CHECK (task_state IS NULL OR task_state IN ('delivered', 'failed', 'held'));
ALTER TABLE operator_request_cards ADD COLUMN task_kind TEXT
  CHECK (task_kind IS NULL OR length(task_kind) BETWEEN 1 AND 105);
ALTER TABLE operator_request_cards ADD COLUMN tasks_queued TEXT;

UPDATE operator_request_cards
   SET work_kind    = job_lane,
       task_state   = job_state,
       task_kind    = lane_key,
       tasks_queued = jobs_queued;

ALTER TABLE fleet_status ADD COLUMN tasks_running INTEGER;
ALTER TABLE fleet_status ADD COLUMN tasks_queued INTEGER;
ALTER TABLE fleet_status ADD COLUMN scheduler_routine_count INTEGER;

UPDATE fleet_status
   SET tasks_running           = jobs_running,
       tasks_queued            = jobs_queued,
       scheduler_routine_count = scheduler_job_count;

DROP INDEX IF EXISTS idx_promotion_card_dismissals_entity;
DROP TABLE IF EXISTS promotion_card_dismissals;
