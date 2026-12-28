-- 0158: the two small tables get the Product Definition's names, and the unused
-- runtime summary goes.
--
--   operator_entitlement_changes -> operator_permission_changes
--   hosted_agent_intake          -> operator_onboarding_intake
--     agent_name                 -> operator_name
--     channel_details            -> communication_channel_details
--
-- Each old name stays as a view over the renamed table, with triggers that pass
-- a write through, so the Worker running while this applies, and any Worker put
-- back later, works unchanged. The views go once nothing uses them.
--
-- A view hands its trigger NULL for a column the statement left out, never the
-- table's default, so each insert trigger fills the defaults itself. A write
-- through a view reports 0 changed rows; no statement on either table reads that.
--
-- operator_runtime_summary (0052) held no rows, and nothing reads or writes it.
--
-- The column catch-up of 0157 runs again first: a Worker put back since then
-- wrote the old columns alone, and from here the readers use only the new ones.
--
-- Manual-only rollback at
-- migrations/rollbacks/0158_product_definition_tables_down.sql.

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

-- The rollback leaves a view under each new name. A first run finds neither.
DROP VIEW IF EXISTS operator_permission_changes;
DROP VIEW IF EXISTS operator_onboarding_intake;

ALTER TABLE operator_entitlement_changes RENAME TO operator_permission_changes;
DROP INDEX IF EXISTS idx_entitlement_changes_customer;
CREATE INDEX idx_permission_changes_customer
  ON operator_permission_changes (customer_slug, created_at DESC);

ALTER TABLE hosted_agent_intake RENAME TO operator_onboarding_intake;
ALTER TABLE operator_onboarding_intake RENAME COLUMN agent_name TO operator_name;
ALTER TABLE operator_onboarding_intake
  RENAME COLUMN channel_details TO communication_channel_details;
DROP INDEX IF EXISTS idx_hosted_agent_intake_status;
DROP INDEX IF EXISTS idx_hosted_agent_intake_subscription;
CREATE INDEX idx_operator_onboarding_intake_status
  ON operator_onboarding_intake (status, created_at DESC);
CREATE UNIQUE INDEX idx_operator_onboarding_intake_subscription
  ON operator_onboarding_intake (subscription_id);

CREATE VIEW operator_entitlement_changes AS
  SELECT id, entity_id, customer_slug, routine, from_tier, to_tier, delta_json,
         actor_user_id, actor_email, actor_role, source, reason, status, pr_url,
         pr_number, created_at
    FROM operator_permission_changes;

CREATE TRIGGER operator_entitlement_changes_insert
INSTEAD OF INSERT ON operator_entitlement_changes
BEGIN
  INSERT INTO operator_permission_changes
    (id, entity_id, customer_slug, routine, from_tier, to_tier, delta_json,
     actor_user_id, actor_email, actor_role, source, reason, status, pr_url,
     pr_number, created_at)
  VALUES
    (NEW.id, NEW.entity_id, NEW.customer_slug, NEW.routine, NEW.from_tier, NEW.to_tier,
     NEW.delta_json, NEW.actor_user_id, NEW.actor_email, NEW.actor_role, NEW.source,
     NEW.reason, NEW.status, NEW.pr_url, NEW.pr_number,
     COALESCE(NEW.created_at, datetime('now')));
END;

CREATE TRIGGER operator_entitlement_changes_update
INSTEAD OF UPDATE ON operator_entitlement_changes
BEGIN
  UPDATE operator_permission_changes
     SET id = NEW.id, entity_id = NEW.entity_id, customer_slug = NEW.customer_slug,
         routine = NEW.routine, from_tier = NEW.from_tier, to_tier = NEW.to_tier,
         delta_json = NEW.delta_json, actor_user_id = NEW.actor_user_id,
         actor_email = NEW.actor_email, actor_role = NEW.actor_role,
         source = NEW.source, reason = NEW.reason, status = NEW.status,
         pr_url = NEW.pr_url, pr_number = NEW.pr_number, created_at = NEW.created_at
   WHERE id = OLD.id;
END;

CREATE TRIGGER operator_entitlement_changes_delete
INSTEAD OF DELETE ON operator_entitlement_changes
BEGIN
  DELETE FROM operator_permission_changes WHERE id = OLD.id;
END;

CREATE VIEW hosted_agent_intake AS
  SELECT id, org_id, entity_id, subscription_id, status, operator_name AS agent_name,
         use_cases, telegram_handle, timezone, allowed_senders_json,
         spend_limit_confirmed, anthropic_key_status, customer_slug, submitted_at,
         created_at, updated_at, communication_channel_details AS channel_details
    FROM operator_onboarding_intake;

CREATE TRIGGER hosted_agent_intake_insert
INSTEAD OF INSERT ON hosted_agent_intake
BEGIN
  INSERT INTO operator_onboarding_intake
    (id, org_id, entity_id, subscription_id, status, operator_name, use_cases,
     telegram_handle, timezone, allowed_senders_json, spend_limit_confirmed,
     anthropic_key_status, customer_slug, submitted_at, created_at, updated_at,
     communication_channel_details)
  VALUES
    (NEW.id, NEW.org_id, NEW.entity_id, NEW.subscription_id,
     COALESCE(NEW.status, 'awaiting_intake'), NEW.agent_name, NEW.use_cases,
     NEW.telegram_handle, NEW.timezone, NEW.allowed_senders_json,
     COALESCE(NEW.spend_limit_confirmed, 0), COALESCE(NEW.anthropic_key_status, 'pending'),
     NEW.customer_slug, NEW.submitted_at, COALESCE(NEW.created_at, datetime('now')),
     COALESCE(NEW.updated_at, datetime('now')), NEW.channel_details);
END;

CREATE TRIGGER hosted_agent_intake_update
INSTEAD OF UPDATE ON hosted_agent_intake
BEGIN
  UPDATE operator_onboarding_intake
     SET id = NEW.id, org_id = NEW.org_id, entity_id = NEW.entity_id,
         subscription_id = NEW.subscription_id, status = NEW.status,
         operator_name = NEW.agent_name, use_cases = NEW.use_cases,
         telegram_handle = NEW.telegram_handle, timezone = NEW.timezone,
         allowed_senders_json = NEW.allowed_senders_json,
         spend_limit_confirmed = NEW.spend_limit_confirmed,
         anthropic_key_status = NEW.anthropic_key_status,
         customer_slug = NEW.customer_slug, submitted_at = NEW.submitted_at,
         created_at = NEW.created_at, updated_at = NEW.updated_at,
         communication_channel_details = NEW.channel_details
   WHERE id = OLD.id;
END;

CREATE TRIGGER hosted_agent_intake_delete
INSTEAD OF DELETE ON hosted_agent_intake
BEGIN
  DELETE FROM operator_onboarding_intake WHERE id = OLD.id;
END;

DROP INDEX IF EXISTS idx_operator_runtime_summary_slug;
DROP TABLE IF EXISTS operator_runtime_summary;
