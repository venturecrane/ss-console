# A chronology SMD filed by hand: record it, and let the Operator tell the requester

When SMD builds and files a chronology (or an update into one) by hand while the
seat's own task for that request sits `failed` or `held`, the requester is still
owed the notice a seat delivery gives: from the Operator, as a reply in their
own request thread, copying the firm people on that request. Only the task's
completion wake can bind that reply, so record the delivery on the task and let
the daemon send its own wake. Never answer the request's ops card ("done" and
"declined" both email the requester a second, template notice), and never write
the notice yourself.

**Before:** the file is on the matter and read back by id at its exact byte
count; the independent review and the proofs passed; nothing for the task is in
the queue.

**Write the record** (`record.json`, ids and counts only, no dollar figure
anywhere a person reads; `cents` is the ledger's cost column):

```json
{
  "documents": 12,
  "pages": 400,
  "cents": 1500,
  "folder_id": "<delivered folder id>",
  "files": [
    { "file_id": "<new file id>", "name": "<file name>", "bytes": 737000, "sha256": "<hex>" }
  ],
  "replaced": { "file_id": "<old file id>" },
  "covered": { "covered": ["<doc id>"], "uncovered": ["<doc id>"], "pulled": 2 }
}
```

`covered` is required: it is what the next update reads its delta from.
`documents` and `pages` are what the delivery read, and they move the firm's
page allowance exactly as a seat run would.

**Run it as root on the seat, dry run first:**

```bash
/opt/tasks/.venv/bin/python -m tasks.medchron.deliver_by_smd <task_id> record.json --update --notify --dry-run
/opt/tasks/.venv/bin/python -m tasks.medchron.deliver_by_smd <task_id> record.json --update --notify
```

`--update` adds the wake's `Request: update into the delivered chronology.`
line, so the reply says the chronology was updated in its own folder. The dry
run prints the ledger records, the `DELIVERY_PROVEN` row, the state entry and the
wake text, and writes nothing. The live run moves the row to `running` and then
`delivered`, writes the proof row, and marks the task's daemon state `delivered`
with a pending wake. The daemon dispatches the wake on its next tick and arms the
reply watch, which pages SMD (`reply_unproven`) if the reply is not in Sent Items
within 20 minutes.

**Only `--notify` sends anything.** Without it (the default since 2026-11-24,
when a drafting record told an attorney his documents were filed more than two
hours before they were) the delivery is recorded with no wake and nobody is
emailed; the dry run says `EMAIL: no email will be sent ...`. With it the dry
run prints `EMAIL: the Operator WILL email the attorney: <subject>`, after
reading each file by id from the matter in Smokeball: it refuses, writing
nothing, unless every file is on the matter now at the record's size and was
filed or updated today in the seat's timezone, or the record carries
`"filed_at": "<ISO 8601 time>"` within the last 24 hours, and it refuses outright
where no Smokeball read is available.

**It refuses** a row already delivered, a task still queued, a task with no
envelope (no requester or request email to answer), a hold reply still to go,
a delivered reply already claimed, and a record missing its folder, files or
covered set. A refusal writes nothing.

**A confirm digest.** The dry run prints a `digest` of exactly what would be
recorded: the task, the folder, each file's id, name, size and sha256, the
exhibits, the covered set, the pages read, the pages, the documents and the
cost. A live run given `--confirm <digest>` refuses a record that differs from
the dry run's. By hand it is optional; the Document Deliverables System must give it.

## Files added by hand to a chronology already delivered

When a delivered chronology lacked files (on 2026-12-10, its exhibits) and SMD
filed them by hand, record them as an addition to that delivery, not as a new
one. The record is a JSON object: `files` (each file as read back from the
matter: `file_id`, `name`, `bytes`, `sha256`), `exhibits` (the ids among them
that are exhibits) and, optionally, `folder_id` (it must be the delivery's own):

    python -m tasks.medchron.deliver_by_smd <task_id> addition.json --addition --by <you> --dry-run
    python -m tasks.medchron.deliver_by_smd <task_id> addition.json --addition --by <you> --confirm <digest>

Only a delivered task takes one. The delivery's original record stays whole; the
files are added under its `additions`, with a `MEDCHRON_DELIVERY_ADDED` audit
row and a delivery proof row for them. Nothing else moves: no state, pages,
cost, coverage or wake, and no email. The confirm digest is required. The same
addition recorded again changes nothing; one naming a file the delivery already
holds is refused.

## The Document Deliverables System's delivery (from the firm's workspace)

A chronology the Operator finishes on the rebuilt Document Deliverables System is recorded by the
same tool, called by the Document Deliverables System (`document_deliverables/seat/calls/seat_calls.py`), never
by a person:

```bash
python -m tasks.medchron.deliver_by_smd <task_id> record.json --by workrunner --notify [--update] --dry-run
python -m tasks.medchron.deliver_by_smd <task_id> record.json --by workrunner --notify [--update] --confirm <digest>
```

Before it delivers, the workspace takes the task and reports on it with
`python -m tasks.medchron.workspace_task` (root, on the seat; one line each; exit
0 done, 4 already so and nothing written, 2 refused, 3 failed partway and the
same command again finishes it):

```bash
python -m tasks.medchron.workspace_task take <task_id> --by workrunner
python -m tasks.medchron.workspace_task progress <task_id> <marker> --by workrunner [--cents N]
python -m tasks.medchron.workspace_task hold-allowance <task_id> <pages> <left> <over> --by workrunner
python -m tasks.medchron.workspace_task release <task_id> --by workrunner
python -m tasks.medchron.workspace_task end <task_id> could-not <reason_code> --by workrunner [--cents N]
python -m tasks.medchron.workspace_task approved <task_id> --by workrunner
```

- **Take** sets the daemon state `workrunner` (the seat's own route never claims,
  resumes or wipes the task, even if its proof is re-opened), keeps the
  envelope readable at `<queue>/<task>.json` with a copy in the task dir, and
  records the row `running` with the reason
  `workrunner: taken by the firm's workspace (<kind key>)`; the kind key says new
  or update. A second take by the same workspace is already so; by another,
  refused.
- **Cost so far.** `--cents N` on `progress` and `end` keeps the task's recorded
  cost on its row, so the month's budget (every other task's limit check) counts a
  running task's spend; it replaces the earlier figure, never adds. Pages are
  debited only at delivery. A could-not or released task keeps its last figure.
- **The cycle.** The row of a task the workspace takes is dated at each record of its spend and
  at its delivery (`medchron_take.DEBIT_NOW`), so its pages and final cost debit
  the cycle it is DELIVERED in, and the reply's "remain" figure is that cycle's.
  An old-route row stays on the cycle it was created in.
- **Progress** is the row's stage (`a-z`, `0-9`, `_`, from a letter, 60 at
  most), what a status question reads, and the marker the workspace's
  `continue:` line names. It writes no audit row.
- **Hold-allowance** keeps the row `running` with the reason
  `workrunner: waiting on page allowance approval: ...` and the figures; the ops
  machine sends the one email to team@ and the seat pages nobody; the firm is
  told nothing. SMD runs `python -m tasks.medchron.allowance approve <task_id> --by
NAME`: the approval file and the billable approval row the old route writes,
  the row still `running` in the workspace (`workrunner: allowance overage
approved by SMD: ...`), no daemon woken and no queue marker. `decline <task_id>
--by NAME` ends it `failed` (run code `allowance_declined`), nothing to the
  firm. `approved` prints the pages approved, as an integer.
- **Approve-standing** (`approve-standing <task_id> <need> <pages> <left>`), on a
  seat whose customer.yaml sets `limits.mode: proceed` only (refused
  elsewhere): the same approval file and billable row as
  `approve`, for the task's pages past the allowance in all, attributed to
  `standing setting limits.mode: proceed`, never a person.
  The wait is recorded first and left at once (the broker admits an approval
  only from it). Already so when the approvals on file cover the pages.
- **Take at every sitting.** A take of a task in the allowance wait puts it back
  running (exit 0): a new cycle or a raised allowance may have freed it. The
  delivery command still refuses a delivery whose pages exceed the cycle's pages left
  plus SMD's approved pages, read from the ledger at delivery
  (`over_allowance_unapproved`).
- **Approvals add, never twice.** As on the old route, each approval appends to
  the task's approval file and bills its own pages. On a workspace task, `approve`
  takes the pages over IN ALL (the wait's `over`, or `--pages`): an approval the
  file already covers is already so (no file, no billing row; the task goes back
  running), and a larger one bills only the difference.
- **Release** keeps SMD's approval file and the attempts, decision and cost in
  the task dir (a later take restores them), removes the rest, and puts the row
  back `submitted` with its `lane_unproven:` note, audited as its own
  `MEDCHRON_TASK_RELEASED` row (never a second `MEDCHRON_TASK_SUBMITTED`, which
  read as a new submission). **End** records `failed` with the workspace's code and
  sets the envelope aside.
- The delivery command below requires the take and closes it.

What differs from SMD's hand delivery:

- **Who.** The run block is `event: workrunner_delivery, by: code` and the
  daemon state says `delivered_by: workrunner`, so the hourly triage
  (`work-health.py --runs`) and the miss collector count it delivered by the
  Operator with nobody stepping in. A hand delivery stays `hand_delivery, by: smd`.
- **Read back, never dated.** With `--notify`, every filed file is read back from
  the matter by id, at its size, and its sha256 compared; the hand route's
  filed-today rule does not apply, so a delivery recorded the day after its
  filing is accepted. A file that does not read back is refused.
- **From which state.** Only an open take: the daemon state `workrunner`, the
  row `running` with a `workrunner` reason (not the allowance wait), the
  envelope still in the queue (set aside at delivery). Anything else is refused.
- **The reply is code's words.** The delivery's record says `by: workrunner`, so
  the broker words the one reply in code and the seat sends exactly those words,
  never a model's, whatever the seat's `fixed_wording` mode
  (`medchron_take.reply_in_code`): the usual chronology sentences, then how many
  files were filed, the chronology's file name, and each count the record
  carries, pointing to the review notes. The counts are optional whole numbers
  at the record's top level (`rows_unconfirmed`, `rows_from_images`,
  `files_not_read`) or as `notes: {"unconfirmed": N, "from_image": M}`;
  `files_not_read`. An old-route or hand delivery's reply is unchanged.
- **Pages, and what debits the cycle.** The record adds `read`, one entry per
  covered file: `{"file_id": "<id>", "pages": [1, 2, 3]}`. A covered file with
  no pages, a page listed twice, or a file read that is not covered is refused.
  The one exception is a covered file none of whose pages the workspace could
  render: the record names it in `covered_unread` (a list of file ids, none of
  them in `read`), it is recorded covered so no later update reads it again,
  and it debits nothing. The review notes name each of its pages to be read by
  hand.
  The row's `pages` is the total of `read` (a `pages` given must agree), and
  `documents`, when absent, is the number of files read. The row's pages are
  what move the firm's cycle allowance: they count against the cycle the task
  was created in: every delivery this records carries `pages_debit`, so its pages count at any cents (a
  row recorded before 2026-12-07 counts by its cents, as it always did), and one piece of work counts once
  (`medchron_ledger._DEBITS_SQL`). An update lists only the files it read; one
  an earlier delivery on the matter already covers is refused, because its
  pages would be debited twice.
- **Cost.** `cents` is the run's own metered cost, written once as the row's
  cost (set, never added), and counted against the firm's month budget. A task
  that already carries a cost from the seat's own run is refused. The
  workspace's agent runs on SMD's Claude subscription, so its cost is 0 and the
  month budget is untouched; its pages debit the cycle all the same. The record's
  `metered` says how the agent ran (true, the default, on the firm's key; false
  on the subscription) and is kept on the delivery; a metered record with pages
  read at 0 cents is still refused, because its cost went unreported.
- **Once.** `--confirm` is required, and the digest is of the record, not of the
  row's state. If the answer to the confirm is lost and the same confirm is
  sent again, a delivery cut short is finished (the proof row and the daemon
  state, never a second ledger record) and one that fully landed prints
  `Nothing was written: ... already recorded` and exits 0. No second wake is
  written, so the firm gets one reply.

Exit codes: 0 recorded, dry run, or already recorded; 2 refused, nothing
written; 3 a write failed partway, and the same confirm run again finishes it.

**After:** confirm the reply in the requester's thread (Sent Items) and record a
`crane_verify` for it. Then close the request's ops card with that `vfy_` id
([ops-close-by-smd](ops-close-by-smd.md)); left open, it lapses after seven days
into a "lapsed unanswered" letter to the requester.

Code: `operator/runners/tasks/tasks/medchron/deliver_by_smd.py`, with its
half every kind of work shares, in `operator/runners/tasks/tasks/hand_delivery.py`, shared with
[drafting-deliver-by-smd](drafting-deliver-by-smd.md) (tests:
`operator/runners/tasks/tests/test_deliver_by_smd.py`, and for the Document Deliverables System
`operator/runners/tasks/tests/test_medchron_deliver_workrunner.py`). The reply binds when
the task's request reference is a mailbox Graph id as well as an RFC Message-ID
(`operator/workspace_broker/reply_binding.py`, 2026-10-14).
