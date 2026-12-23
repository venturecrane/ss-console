-- 0155: a request the seat hands to the firm's workspace is carded again (2026-12-23).
--
-- The seat's request cards learned that a request was answered from the seat's
-- own sent replies, and that its work ended from the seat's job tables. A
-- request handed to the firm's workspace has neither, so from 2026-12-15 it sent
-- SMD no job-ending card and from 2026-12-23 no card at all. The seat now reads
-- the hand-over row (overlay shared/handed_cards.py) and posts three new kinds:
--
--   handed          the request is with the workspace, and why
--   handed_done     the workspace's work on it ended (delivered, or could not)
--   handed_waiting  NO REPLY: nobody on the workspace picked it up in 30 minutes
--
-- Only the kind CHECK changes; the columns, and the rule that this table holds
-- numbers and keys only (ADR 0052 s5), stay. A handed_done card for a job
-- request fills job_lane and job_state as a job_done card does, so the lane
-- table counts its ending.
--
-- Manual-only rollback at migrations/rollbacks/0155_request_card_handed_down.sql.

CREATE TABLE operator_request_cards_new (
  customer_slug  TEXT NOT NULL,
  card_key       TEXT NOT NULL,
  kind           TEXT NOT NULL
    CHECK (kind IN ('replied', 'no_reply', 'job_done', 'lane_unproven', 'held_reply', 'followup',
                    'handed', 'handed_done', 'handed_waiting')),
  received_at    TEXT NOT NULL,
  event_at       TEXT NOT NULL,
  minutes        INTEGER NOT NULL,
  tools_count    INTEGER NOT NULL DEFAULT 0,
  replies        INTEGER NOT NULL DEFAULT 0,
  refused        INTEGER NOT NULL DEFAULT 0,
  failed         INTEGER NOT NULL DEFAULT 0,
  job_lane       TEXT,
  job_state      TEXT CHECK (job_state IS NULL OR job_state IN ('delivered', 'failed', 'held')),
  status         TEXT NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending', 'sent')),
  attempts       INTEGER NOT NULL DEFAULT 0,
  sent_at        TEXT,
  first_seen_at  TEXT NOT NULL DEFAULT (datetime('now')),
  lane_key       TEXT CHECK (lane_key IS NULL OR length(lane_key) BETWEEN 1 AND 105),
  jobs_queued    TEXT,
  could_not      TEXT,
  email_skipped  INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (customer_slug, card_key)
);

INSERT INTO operator_request_cards_new (
  customer_slug, card_key, kind, received_at, event_at, minutes, tools_count, replies, refused,
  failed, job_lane, job_state, status, attempts, sent_at, first_seen_at, lane_key, jobs_queued,
  could_not, email_skipped)
SELECT
  customer_slug, card_key, kind, received_at, event_at, minutes, tools_count, replies, refused,
  failed, job_lane, job_state, status, attempts, sent_at, first_seen_at, lane_key, jobs_queued,
  could_not, email_skipped
FROM operator_request_cards;

DROP INDEX IF EXISTS idx_operator_request_cards_received;
DROP TABLE operator_request_cards;
ALTER TABLE operator_request_cards_new RENAME TO operator_request_cards;

CREATE INDEX idx_operator_request_cards_received
  ON operator_request_cards (received_at, customer_slug);
