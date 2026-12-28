-- Rollback for 0159. RUN THIS FIRST, then put the Worker back: a Worker from
-- before the old columns stopped being written names them, so without them it
-- refuses every request card and heartbeat. The Worker running now names only
-- the new columns, so it keeps working through this.
--
-- Adds the seven old columns back, each filled from its new one, and recreates
-- the two views and their triggers exactly as 0158 made them. The columns come
-- back at the end of each table; nothing reads them by position. A card written
-- between this and the older Worker going live has its old columns empty: run
-- the first UPDATE again once that Worker is live. Heartbeats repair themselves.
--
-- customer_configs.voice_library_json comes back empty, as it was. The invoice
-- word stays; 0157's rollback turns it.

ALTER TABLE operator_request_cards ADD COLUMN job_lane TEXT;
ALTER TABLE operator_request_cards ADD COLUMN job_state TEXT
  CHECK (job_state IS NULL OR job_state IN ('delivered', 'failed', 'held'));
ALTER TABLE operator_request_cards ADD COLUMN lane_key TEXT
  CHECK (lane_key IS NULL OR length(lane_key) BETWEEN 1 AND 105);
ALTER TABLE operator_request_cards ADD COLUMN jobs_queued TEXT;

UPDATE operator_request_cards
   SET job_lane    = work_kind,
       job_state   = task_state,
       lane_key    = task_kind,
       jobs_queued = tasks_queued;

ALTER TABLE fleet_status ADD COLUMN jobs_running INTEGER;
ALTER TABLE fleet_status ADD COLUMN jobs_queued INTEGER;
ALTER TABLE fleet_status ADD COLUMN scheduler_job_count INTEGER;

UPDATE fleet_status
   SET jobs_running        = tasks_running,
       jobs_queued         = tasks_queued,
       scheduler_job_count = scheduler_routine_count;

ALTER TABLE customer_configs ADD COLUMN voice_library_json TEXT;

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
