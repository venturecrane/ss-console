-- 0161: a request card's kind may be said in the Product Definition's words (2026-12-30).
--
-- Two of the nine kinds carry old names: `job_done` (a task ended) and
-- `lane_unproven` (a task waits for the Document Deliverables System). The table
-- now also accepts `task_done` and `task_for_workspace`, each meaning the same as
-- its old name. Nothing writes them yet: the console still stores a card under the
-- old kind and key whichever way the seat says it
-- (src/lib/operator/request-card-wire-names.ts), so one event stays one card, and
-- the readers count both. The stored words can then change in a later release with
-- no table change of its own.
--
-- Only the kind CHECK changes. The columns, and the rule that this table holds
-- numbers and keys only (ADR 0052 s5), stay.
--
-- Manual-only rollback at migrations/rollbacks/0161_request_card_task_kinds_down.sql.

CREATE TABLE operator_request_cards_new (
  customer_slug  TEXT NOT NULL,
  card_key       TEXT NOT NULL,
  kind           TEXT NOT NULL
    CHECK (kind IN ('replied', 'no_reply', 'job_done', 'task_done', 'lane_unproven',
                    'task_for_workspace', 'held_reply', 'followup',
                    'handed', 'handed_done', 'handed_waiting')),
  received_at    TEXT NOT NULL,
  event_at       TEXT NOT NULL,
  minutes        INTEGER NOT NULL,
  tools_count    INTEGER NOT NULL DEFAULT 0,
  replies        INTEGER NOT NULL DEFAULT 0,
  refused        INTEGER NOT NULL DEFAULT 0,
  failed         INTEGER NOT NULL DEFAULT 0,
  status         TEXT NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending', 'sent')),
  attempts       INTEGER NOT NULL DEFAULT 0,
  sent_at        TEXT,
  first_seen_at  TEXT NOT NULL DEFAULT (datetime('now')),
  could_not      TEXT,
  email_skipped  INTEGER NOT NULL DEFAULT 0,
  work_kind      TEXT,
  task_state     TEXT CHECK (task_state IS NULL OR task_state IN ('delivered', 'failed', 'held')),
  task_kind      TEXT CHECK (task_kind IS NULL OR length(task_kind) BETWEEN 1 AND 105),
  tasks_queued   TEXT,
  PRIMARY KEY (customer_slug, card_key)
);

INSERT INTO operator_request_cards_new (
  customer_slug, card_key, kind, received_at, event_at, minutes, tools_count, replies, refused,
  failed, status, attempts, sent_at, first_seen_at, could_not, email_skipped, work_kind,
  task_state, task_kind, tasks_queued)
SELECT
  customer_slug, card_key, kind, received_at, event_at, minutes, tools_count, replies, refused,
  failed, status, attempts, sent_at, first_seen_at, could_not, email_skipped, work_kind,
  task_state, task_kind, tasks_queued
FROM operator_request_cards;

DROP INDEX IF EXISTS idx_operator_request_cards_received;
DROP TABLE operator_request_cards;
ALTER TABLE operator_request_cards_new RENAME TO operator_request_cards;

CREATE INDEX idx_operator_request_cards_received
  ON operator_request_cards (received_at, customer_slug);
