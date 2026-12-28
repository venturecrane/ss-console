-- 0159: the console's database holds only the Product Definition's names.
--
-- Drops what 0156 and 0158 left beside the new names: four old columns on
-- operator_request_cards, three on fleet_status, and the two views with the old
-- table names. Also drops customer_configs.voice_library_json, NULL on every row
-- and named by no code since the mechanism behind it was removed (ADR 0083).
--
-- THE WORKER MUST ALREADY HAVE STOPPED NAMING THESE. This runs before the Worker
-- that ships with it is live, so a Worker that still writes an old column would
-- refuse every request card and heartbeat. The one before this file does not.
--
-- The catch-up fills only an EMPTY new column. 0157 and 0158 could copy the old
-- column over the new one because both were still written; since then the new
-- column is the truth and the old one is empty (a card) or stale (a heartbeat),
-- so that copy would now erase good values. An empty new column beside a filled
-- old one means a Worker from before 0156 was put back and wrote that card. In
-- tasks_queued '' means "the turn queued none", so only NULL counts as empty.
--
-- fleet_status gets no catch-up. There an empty new column is an answer (the
-- seat could not say), the old number beside it is stale, and the next heartbeat
-- rewrites the row.
--
-- Manual-only rollback at
-- migrations/rollbacks/0159_product_definition_drop_old_names_down.sql.

UPDATE operator_request_cards
   SET work_kind    = COALESCE(work_kind, job_lane),
       task_state   = COALESCE(task_state, job_state),
       task_kind    = COALESCE(task_kind, lane_key),
       tasks_queued = COALESCE(tasks_queued, jobs_queued)
 WHERE (work_kind    IS NULL AND job_lane    IS NOT NULL)
    OR (task_state   IS NULL AND job_state   IS NOT NULL)
    OR (task_kind    IS NULL AND lane_key    IS NOT NULL)
    OR (tasks_queued IS NULL AND jobs_queued IS NOT NULL);

UPDATE invoices SET type = 'onboarding' WHERE type = 'implementation';

-- Dropping a view drops its triggers.
DROP VIEW IF EXISTS operator_entitlement_changes;
DROP VIEW IF EXISTS hosted_agent_intake;

ALTER TABLE operator_request_cards DROP COLUMN job_lane;
ALTER TABLE operator_request_cards DROP COLUMN job_state;
ALTER TABLE operator_request_cards DROP COLUMN lane_key;
ALTER TABLE operator_request_cards DROP COLUMN jobs_queued;

ALTER TABLE fleet_status DROP COLUMN jobs_running;
ALTER TABLE fleet_status DROP COLUMN jobs_queued;
ALTER TABLE fleet_status DROP COLUMN scheduler_job_count;

ALTER TABLE customer_configs DROP COLUMN voice_library_json;
