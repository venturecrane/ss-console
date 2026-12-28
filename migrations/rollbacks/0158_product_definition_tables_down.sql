-- Rollback for 0158. PUT THE WORKER BACK FIRST, to a version from before 0158.
--
-- BEFORE THAT, deal with every permission change not `applied`. A Worker from
-- before 0158 lists every status, so its activity feed would show a client a
-- change that was refused, or that nobody confirmed, as one that was made:
--
--   SELECT * FROM operator_permission_changes WHERE status <> 'applied';
--
--   * Save that output; the deletes below remove the only record of those asks.
--   * `submitted`: read the level the Operator is at for that routine. If it is
--     the row's to_tier, and no later `applied` row for the same customer_slug
--     and routine put it there, set the row to 'applied'. Otherwise delete it.
--   * `abandoned`: the Operator refused it. Delete it.
--
-- Run the SELECT again once the Worker is back: the newer one could have written
-- another row in between.
--
-- Gives both tables, their columns and their indexes the old names back, with
-- every row, and leaves a view under each new name, so anything still using it
-- (a newer checkout of the operator tools, a Worker not yet put back) keeps
-- working. Running 0158 again removes those views first.
--
-- Recreates operator_runtime_summary as 0052 made it, empty; it held no rows.
-- The column catch-up has nothing to undo.

DROP VIEW IF EXISTS operator_entitlement_changes;
DROP VIEW IF EXISTS hosted_agent_intake;

ALTER TABLE operator_permission_changes RENAME TO operator_entitlement_changes;
DROP INDEX IF EXISTS idx_permission_changes_customer;
CREATE INDEX idx_entitlement_changes_customer
  ON operator_entitlement_changes (customer_slug, created_at DESC);

ALTER TABLE operator_onboarding_intake RENAME TO hosted_agent_intake;
ALTER TABLE hosted_agent_intake RENAME COLUMN operator_name TO agent_name;
ALTER TABLE hosted_agent_intake
  RENAME COLUMN communication_channel_details TO channel_details;
DROP INDEX IF EXISTS idx_operator_onboarding_intake_status;
DROP INDEX IF EXISTS idx_operator_onboarding_intake_subscription;
CREATE INDEX idx_hosted_agent_intake_status
  ON hosted_agent_intake (status, created_at DESC);
CREATE UNIQUE INDEX idx_hosted_agent_intake_subscription
  ON hosted_agent_intake (subscription_id);

CREATE VIEW operator_permission_changes AS
  SELECT id, entity_id, customer_slug, routine, from_tier, to_tier, delta_json,
         actor_user_id, actor_email, actor_role, source, reason, status, pr_url,
         pr_number, created_at
    FROM operator_entitlement_changes;

CREATE TRIGGER operator_permission_changes_insert
INSTEAD OF INSERT ON operator_permission_changes
BEGIN
  INSERT INTO operator_entitlement_changes
    (id, entity_id, customer_slug, routine, from_tier, to_tier, delta_json,
     actor_user_id, actor_email, actor_role, source, reason, status, pr_url,
     pr_number, created_at)
  VALUES
    (NEW.id, NEW.entity_id, NEW.customer_slug, NEW.routine, NEW.from_tier, NEW.to_tier,
     NEW.delta_json, NEW.actor_user_id, NEW.actor_email, NEW.actor_role, NEW.source,
     NEW.reason, NEW.status, NEW.pr_url, NEW.pr_number,
     COALESCE(NEW.created_at, datetime('now')));
END;

CREATE TRIGGER operator_permission_changes_update
INSTEAD OF UPDATE ON operator_permission_changes
BEGIN
  UPDATE operator_entitlement_changes
     SET id = NEW.id, entity_id = NEW.entity_id, customer_slug = NEW.customer_slug,
         routine = NEW.routine, from_tier = NEW.from_tier, to_tier = NEW.to_tier,
         delta_json = NEW.delta_json, actor_user_id = NEW.actor_user_id,
         actor_email = NEW.actor_email, actor_role = NEW.actor_role,
         source = NEW.source, reason = NEW.reason, status = NEW.status,
         pr_url = NEW.pr_url, pr_number = NEW.pr_number, created_at = NEW.created_at
   WHERE id = OLD.id;
END;

CREATE TRIGGER operator_permission_changes_delete
INSTEAD OF DELETE ON operator_permission_changes
BEGIN
  DELETE FROM operator_entitlement_changes WHERE id = OLD.id;
END;

CREATE VIEW operator_onboarding_intake AS
  SELECT id, org_id, entity_id, subscription_id, status, agent_name AS operator_name,
         use_cases, telegram_handle, timezone, allowed_senders_json,
         spend_limit_confirmed, anthropic_key_status, customer_slug, submitted_at,
         created_at, updated_at, channel_details AS communication_channel_details
    FROM hosted_agent_intake;

CREATE TRIGGER operator_onboarding_intake_insert
INSTEAD OF INSERT ON operator_onboarding_intake
BEGIN
  INSERT INTO hosted_agent_intake
    (id, org_id, entity_id, subscription_id, status, agent_name, use_cases,
     telegram_handle, timezone, allowed_senders_json, spend_limit_confirmed,
     anthropic_key_status, customer_slug, submitted_at, created_at, updated_at,
     channel_details)
  VALUES
    (NEW.id, NEW.org_id, NEW.entity_id, NEW.subscription_id,
     COALESCE(NEW.status, 'awaiting_intake'), NEW.operator_name, NEW.use_cases,
     NEW.telegram_handle, NEW.timezone, NEW.allowed_senders_json,
     COALESCE(NEW.spend_limit_confirmed, 0), COALESCE(NEW.anthropic_key_status, 'pending'),
     NEW.customer_slug, NEW.submitted_at, COALESCE(NEW.created_at, datetime('now')),
     COALESCE(NEW.updated_at, datetime('now')), NEW.communication_channel_details);
END;

CREATE TRIGGER operator_onboarding_intake_update
INSTEAD OF UPDATE ON operator_onboarding_intake
BEGIN
  UPDATE hosted_agent_intake
     SET id = NEW.id, org_id = NEW.org_id, entity_id = NEW.entity_id,
         subscription_id = NEW.subscription_id, status = NEW.status,
         agent_name = NEW.operator_name, use_cases = NEW.use_cases,
         telegram_handle = NEW.telegram_handle, timezone = NEW.timezone,
         allowed_senders_json = NEW.allowed_senders_json,
         spend_limit_confirmed = NEW.spend_limit_confirmed,
         anthropic_key_status = NEW.anthropic_key_status,
         customer_slug = NEW.customer_slug, submitted_at = NEW.submitted_at,
         created_at = NEW.created_at, updated_at = NEW.updated_at,
         channel_details = NEW.communication_channel_details
   WHERE id = OLD.id;
END;

CREATE TRIGGER operator_onboarding_intake_delete
INSTEAD OF DELETE ON operator_onboarding_intake
BEGIN
  DELETE FROM hosted_agent_intake WHERE id = OLD.id;
END;

CREATE TABLE IF NOT EXISTS operator_runtime_summary (
  entity_id          TEXT PRIMARY KEY REFERENCES entities(id) ON DELETE CASCADE,
  customer_slug      TEXT NOT NULL UNIQUE,
  summary_status     TEXT NOT NULL DEFAULT 'unknown'
                       CHECK (summary_status IN ('green', 'yellow', 'red', 'unknown')),
  open_alerts        INTEGER NOT NULL DEFAULT 0,
  draft_queue_depth  INTEGER,
  last_activity_ts   TEXT,
  pushed_at          TEXT NOT NULL,
  updated_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_operator_runtime_summary_slug
  ON operator_runtime_summary (customer_slug);
