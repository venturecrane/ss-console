-- 0157: the onboarding invoice's stored word, and a catch-up for 0156.
--
-- Invoices: the type was stored as 'implementation' (0110). The code has read
-- both words as one type since before this ran, and issues only 'onboarding'.
--
-- Catch-up: between 0156 applying and its Worker going live, the Worker before
-- it wrote cards and heartbeats under the old names only. That leaves a new
-- column empty, or on a seat's row holding the previous beat's number, so the
-- test is "differs from the old column", not "is empty". The old column is the
-- truth. IS NOT tells '' and NULL apart, which jobs_queued needs (0156).
-- Rows that already agree are not touched, and no timestamp moves.
--
-- Manual-only rollback at
-- migrations/rollbacks/0157_product_definition_catchup_down.sql.

UPDATE invoices SET type = 'onboarding' WHERE type = 'implementation';

UPDATE operator_request_cards
   SET work_kind    = job_lane,
       task_state   = job_state,
       task_kind    = lane_key,
       tasks_queued = jobs_queued
 WHERE work_kind    IS NOT job_lane
    OR task_state   IS NOT job_state
    OR task_kind    IS NOT lane_key
    OR tasks_queued IS NOT jobs_queued;

UPDATE fleet_status
   SET tasks_running           = jobs_running,
       tasks_queued            = jobs_queued,
       scheduler_routine_count = scheduler_job_count
 WHERE tasks_running           IS NOT jobs_running
    OR tasks_queued            IS NOT jobs_queued
    OR scheduler_routine_count IS NOT scheduler_job_count;
