-- Manual rollback of 0161_request_card_task_kinds.sql: narrows operator_request_cards.kind back
-- to the 0155 kinds. A row stored as `task_done` or `task_for_workspace` goes back to `job_done` or
-- `lane_unproven`, its key with it; where the same event is already stored under its old key, that
-- row stands and the other is dropped. If the console by then writes the new kinds, put its code back
-- first: on the narrowed table it answers 500 to every such card.

CREATE TABLE operator_request_cards_old (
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

INSERT INTO operator_request_cards_old (
  customer_slug, card_key, kind, received_at, event_at, minutes, tools_count, replies, refused,
  failed, status, attempts, sent_at, first_seen_at, could_not, email_skipped, work_kind,
  task_state, task_kind, tasks_queued)
SELECT
  customer_slug,
  CASE kind
    WHEN 'task_done' THEN replace(card_key, ':task_done', ':job_done')
    WHEN 'task_for_workspace' THEN replace(card_key, ':task_for_workspace', ':lane_unproven')
    ELSE card_key
  END,
  CASE kind
    WHEN 'task_done' THEN 'job_done'
    WHEN 'task_for_workspace' THEN 'lane_unproven'
    ELSE kind
  END,
  received_at, event_at, minutes, tools_count, replies, refused,
  failed, status, attempts, sent_at, first_seen_at, could_not, email_skipped, work_kind,
  task_state, task_kind, tasks_queued
FROM operator_request_cards
WHERE true
ORDER BY kind IN ('task_done', 'task_for_workspace')
ON CONFLICT (customer_slug, card_key) DO NOTHING;

DROP INDEX IF EXISTS idx_operator_request_cards_received;
DROP TABLE operator_request_cards;
ALTER TABLE operator_request_cards_old RENAME TO operator_request_cards;

CREATE INDEX idx_operator_request_cards_received
  ON operator_request_cards (received_at, customer_slug);
