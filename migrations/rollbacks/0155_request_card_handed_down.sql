-- Manual rollback of 0155_request_card_handed.sql: narrows operator_request_cards.kind
-- back to the 0145 kinds and drops every handed, handed_done and handed_waiting row (their
-- emails were already sent; the rows are only the send ledger). Roll the console code back with
-- it: new code on the narrowed table answers 500 to every handed card, which the seat retries for a
-- day. Old code answers 400; the seat then sends one handed card per tick and holds the rest of that
-- kind, so every other card keeps going out (shared/request_cards.py send_due_cards).

CREATE TABLE operator_request_cards_old (
  customer_slug  TEXT NOT NULL,
  card_key       TEXT NOT NULL,
  kind           TEXT NOT NULL
    CHECK (kind IN ('replied', 'no_reply', 'job_done', 'lane_unproven', 'held_reply', 'followup')),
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

INSERT INTO operator_request_cards_old (
  customer_slug, card_key, kind, received_at, event_at, minutes, tools_count, replies, refused,
  failed, job_lane, job_state, status, attempts, sent_at, first_seen_at, lane_key, jobs_queued,
  could_not, email_skipped)
SELECT
  customer_slug, card_key, kind, received_at, event_at, minutes, tools_count, replies, refused,
  failed, job_lane, job_state, status, attempts, sent_at, first_seen_at, lane_key, jobs_queued,
  could_not, email_skipped
FROM operator_request_cards
WHERE kind NOT IN ('handed', 'handed_done', 'handed_waiting');

DROP INDEX IF EXISTS idx_operator_request_cards_received;
DROP TABLE operator_request_cards;
ALTER TABLE operator_request_cards_old RENAME TO operator_request_cards;

CREATE INDEX idx_operator_request_cards_received
  ON operator_request_cards (received_at, customer_slug);
