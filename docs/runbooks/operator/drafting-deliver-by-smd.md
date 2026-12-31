# A document SMD drafted and filed by hand: record it as the task's delivery

**When to use it.** A drafting task (a brief, a discovery set, discovery
responses, a memo, a deposition outline) did not finish, and SMD drafted the
document and filed it into the matter by hand. Until it is recorded, the seat's
task store holds no delivered draft of that class on the matter, so the
attorney's next "please change X" queues a brand-new full draft instead of
revising what he has. After it, that request revises the filed document in
place, and the attorney is never told how the draft was made.

**A change request becomes a revision only in the original thread.** The broker
matches by email conversation: the attorney's change request must arrive in the
same Operator email thread as the request that started the task (a reply to it,
or to the Operator's answer in it). A change asked in a new email, or sent to
someone at SMD directly, is a fresh draft request.

**Before filing a hand-drafted discovery document, read it as the firm's own
attorney would.** A fresh reader, briefed only as a senior practitioner at the
firm on the client's side of the case, gets the served requests, the draft, any
index and exhibit list, and the firm's recorded rules. For each response it
answers one question: would that attorney serve this as written? It flags
anything that harms the client or that ordinary practice on the client's side
would not do. That includes producing correspondence with insurers, adjusters
or opposing counsel, settlement demands, work product, admissions, producing
too much or objecting too little, and wording the firm's rules forbid. Apply
every finding that does not conflict with the firm's rules, and list the rest,
with the reason, in the attorney notes. Applying a firm rule literally is not
enough. On 2026-11-20 a hand draft produced the claim correspondence and two
settlement demands, and then put the insurer's letters in the incident exhibit
because they were "about the incident". The attorney caught both. In a blind test
the same evening, a reader briefed this way, with neither of the later rules,
flagged both defects among its top findings, and on the corrected version as a
control it flagged neither. The same check runs on the Operator's own drafts
as an audit finding class in each firm's `audit-discovery-response` prompt.

**Removing a file SMD filed in error.** Smokeball's delete is soft: the file
leaves the matter listing, but its id stays readable (`isDeleted`), a Delete
history row names who did it, and its bytes still download. The connector has
no restore call, so undoing it means the firm restores it in Smokeball or SMD
re-uploads it. When the attorney asks for a file SMD filed to be removed, or
the file is plainly wrong (a superseded exhibit, a file filed twice), delete it
in the same filing step and read the deletion back. Don't leave it for the firm.

**Before:**

- Every document is on the matter and was read back by id when it was filed
  (its file id, exact byte count and sha256). This tool checks nothing against
  Smokeball itself: it records what that read-back said.
- The task has ended `failed`, or it was withdrawn. A task that is `held`, or
  still waiting in the queue for a proof, is withdrawn first:
  `operator/bin/work-kind-proof.sh <seat> withdraw drafting <task_id> --by <you> --why "answered by hand"`
  ([work-kind-proof](work-kind-proof.md), "Withdraw a held task"). The tool refuses a held
  task and says so.
- The task dir still keeps its envelope (a finished task's dir is wiped after 72
  hours; past that the tool refuses).

**Write the record** (`record.json`, ids, names, sizes and set keys only):

```json
{
  "folder_id": "<folder the documents were filed in>",
  "files": [
    {
      "file_id": "<file id>",
      "name": "<file name as filed>",
      "bytes": 41000,
      "sha256": "<64 hex>",
      "unit": "<the served set it answers, as the dry run lists them>",
      "path": "/tmp/<the local copy you filed>.docx"
    },
    {
      "file_id": "<file id>",
      "name": "<file name as filed>",
      "bytes": 9000,
      "sha256": "<64 hex>",
      "unit": "none",
      "none_reason": "index"
    }
  ],
  "not_filed": [{ "unit": "<a served set filed by no one>", "reason": "withdrawn" }]
}
```

One entry per document: a discovery request yields one document per set. Each
entry's `role` is `draft` unless given (`attorney_notes` for a notes file).

**The answers are counted before anything is written.** When the task read the
served sets (a discovery response task), each draft names:

- `unit`: the served set it answers. A wrong or missing unit is refused, and the
  refusal lists the valid ones.
- `path`: the copy you filed, copied onto the seat beside `record.json`. Its
  sha256 must be the read-back one. The tool reads its text, tables included,
  and refuses a document that leaves an asked number unanswered or answers one
  the set does not ask. The refusal names the numbers only.
- A draft that answers no served set (an index, a cover letter) says
  `"unit": "none"` and a `none_reason`: `index`, `cover_letter`, or `other`
  with a `none_note` saying what it is (the note is printed, never stored).

Every served set of the task is answered by a draft, or listed in `not_filed`
with a reason: `withdrawn`, `answered_by_email` or `redone_by_operator`. A set
left out of both is refused, so a filing never drops a set silently.

Each run prints one `ANSWERS` line after the plan. `ANSWERS: checked` means
every response was counted. `ANSWERS NOT CHECKED (<codes>)` names what was
not, and the record keeps it (`answers_checked: false` with the codes):
`no_served_plan` (the task never read its served sets), `asked_numbers_unknown`
(the set's numbers are not known), `answers_no_set_other`. A form
interrogatory set whose checked boxes are not on record is refused: count its
answers against the form by hand, then add
`--unchecked-reason "<what you checked>"`, which the record keeps.

**Run it as root on the seat, dry run first.** The tool needs no environment
from the shell: it reads what it needs (the broker socket, the seat slug, the
run and queue dirs) from the running task daemon's environment, by name only,
the same way it runs from `env -i` in the withdraw command. Copy `record.json`
onto the seat first.

```bash
fly ssh console -a hermes-<slug> --pty=false -C "env -i PATH=/usr/bin:/bin /opt/tasks/.venv/bin/python -m tasks.drafting.deliver_by_smd <task_id> /tmp/record.json --by <you> --dry-run"
fly ssh console -a hermes-<slug> --pty=false -C "env -i PATH=/usr/bin:/bin /opt/tasks/.venv/bin/python -m tasks.drafting.deliver_by_smd <task_id> /tmp/record.json --by <you> --confirm <digest>"
```

The dry run prints the proof row, the ledger records, the task's state entry, the
reply's wake text and a digest, and writes nothing. The live run must repeat
that digest; anything changed since is refused, so dry-run again. It writes the
`DELIVERY_PROVEN` row first, then moves the ledger row `failed` to `running` to
`delivered` with the folder and files, then marks the task `delivered` in its
daemon state. A run that stops part way exits 3 (`FAILED PARTWAY`): dry-run and
confirm again, and it finishes from where it stopped.

**What the firm's portal shows.** The activity feed lists the task's audit rows.
A withdrawn task already shows "Could not finish drafting a document" from the
withdrawal, which is true. Recording the delivery adds "Is drafting a document"
(the ledger's move through `running`) and then "Filed a drafted document on the
matter". The tool writes no "Could not finish" row of its own.

**What the attorney receives.** By default, nothing: recording a delivery sends
no email (`--quiet` is still accepted and changes nothing). The dry run says so
in one line, `EMAIL: no email will be sent ...`. Tell him yourself, as an SMD
note in his request's thread ([smd-note](smd-note.md)), once the files are on
his matter. Dry-run that note before filing, with `--filed` naming each
document's local copy so the numbers and dates they state may appear in it: a
note refused after the filing leaves the attorney with files and no word.

With `--notify`, the kind's own delivered reply goes from the Operator in his
request thread, naming the recorded files; the daemon dispatches it on its next
tick and pages SMD (`reply_unproven`) if it is not in Sent Items within 20
minutes. The dry run prints `EMAIL: the Operator WILL email the attorney: <subject>`.
`--notify` reads each file by its id from the matter in Smokeball first, and
refuses (writing nothing) unless every file is on the matter now, at the
record's size, and was filed or updated today in the seat's timezone, or the
record carries `"filed_at": "<ISO 8601 time>"` within the last 24 hours. Where
no Smokeball read is available it refuses outright. Run `--notify` only after
the files are filed: on 2026-11-24 a record made without `--quiet` (then the
default was to email) told an attorney at 6:02 PM that his responses were
filed; they were filed about 8:40 PM.

The reply never says the document was checked against the firm's rules unless
the record says a check ran: add `"firm_rules_checked": true` only when one did.

**It refuses** (exit 2, nothing written): a held task (withdraw it first), a task
still running or queued, a task already delivered, a task with a wake still to go
or a delivered reply already claimed, another live task for the same request
email and document class (it names that task), a task dir with no envelope, a
record missing its folder, or any file's id, name, size or sha256, a record
whose answers do not match its served sets (above), and a seat where the answer
check cannot be loaded.

**A stopped task that gets no hand filing at all.** An SMD note in the thread
of a task SMD stopped is refused until that task's hand filing is recorded,
because the attorney's next change would otherwise find nothing to revise. When
the task gets no filing (the attorney withdrew it, it was answered by email, or
the Operator redid it as a new task), record that instead, dry run first:

```bash
fly ssh console -a hermes-<slug> --pty=false -C "env -i PATH=/usr/bin:/bin /opt/tasks/.venv/bin/python -m tasks.drafting.deliver_by_smd <task_id> --no-hand-filing withdrawn --dry-run"
fly ssh console -a hermes-<slug> --pty=false -C "env -i PATH=/usr/bin:/bin /opt/tasks/.venv/bin/python -m tasks.drafting.deliver_by_smd <task_id> --no-hand-filing withdrawn --confirm <digest>"
```

The reason is one of `withdrawn`, `answered_by_email`, `redone_by_operator`. It
writes one `HAND_FILING_NONE` audit row (the task id and the reason) and nothing
else: the task stays failed and the firm's activity feed shows nothing for it.
Notes in that thread then go out. Code:
`operator/runners/tasks/tasks/drafting/no_hand_filing.py` and the note gate,
`operator/workspace_broker/note_hand_filing.py`.

**Read it back.** `operator/bin/work-kind-proof.sh <seat> status` shows nothing
waiting for this task; the request index shows the request delivered. Record a
`crane_verify` of that read-back.

**The attorney's next change request.** In the original thread it is queued as
a revision of these files. A revise task waits on its own kind key,
`document-drafter.revise_<class>` (`lane_unproven` on its row), until that kind of task
is proven, which is the intended route to SMD: the request card pages SMD and
the attorney hears only the acknowledgment. SMD then either proves the kind of task
([work-kind-proof](work-kind-proof.md)), or revises by hand, withdraws the waiting revise
task, and records the revised files on it with this tool.

**SMD's own redo of a delivered draft.** A `drafting_task_submit` sent as root
with `revise_of` in its envelope must carry `by` beside the envelope (who at SMD
started it); without it the broker refuses and nothing is queued. The task's
`DRAFTING_TASK_SUBMITTED` audit row names that person as `started_by: smd:<by>`.

**A served set SMD owed on a delivered response task.** When a response task
delivers the sets the Operator drafted, the attorney's reply lists the others
as "being prepared by us", SMD is paged `served_owed`, and the hourly
work-health triage lists each owed set, from the task's own ledger row with no
time limit, until it is filed AND the attorney has been told. Three steps, in
this order, on the same task:

1. Draft the set and file it on the matter.
2. Record it (dry run first; `record.json` holds only that set's filed
   documents, role `draft`):

   ```bash
   fly ssh console -a hermes-<slug> --pty=false -C "env -i PATH=/usr/bin:/bin /opt/tasks/.venv/bin/python -m tasks.drafting.deliver_by_smd <task_id> /tmp/record.json --set '<set as the reply names it>' --dry-run"
   fly ssh console -a hermes-<slug> --pty=false -C "env -i PATH=/usr/bin:/bin /opt/tasks/.venv/bin/python -m tasks.drafting.deliver_by_smd <task_id> /tmp/record.json --set '<set>' --confirm <digest>"
   ```

   It writes the proof row first (every file of the task, this one added), adds
   the files to the task's delivery, marks the set filed, and prints the one
   line to tell the attorney (`<set>: filed as "<name>".`). It refuses a task
   that is not delivered, a set the task does not owe, a file id already on the
   task, and a task whose filed files cannot be paired with their proof. A run
   that stopped part way is finished by running it again.

3. Tell the attorney: send that line as an SMD note in his request's thread
   ([smd-note](smd-note.md)), then mark it told:

   ```bash
   fly ssh console -a hermes-<slug> --pty=false -C "env -i PATH=/usr/bin:/bin /opt/tasks/.venv/bin/python -m tasks.drafting.deliver_by_smd <task_id> --set '<set>' --told --dry-run"
   fly ssh console -a hermes-<slug> --pty=false -C "env -i PATH=/usr/bin:/bin /opt/tasks/.venv/bin/python -m tasks.drafting.deliver_by_smd <task_id> --set '<set>' --told --confirm <digest>"
   ```

   Until then the set stays listed ("tell the attorney: <set> filed as
   <name>"), unless a reply in his request's thread went out after the set was
   recorded.

**A request refused on our side, which never became a task.** When the broker
refuses a drafting request for a cause on SMD's side (`filing_target`,
`lane_not_enabled`, `admins_unreadable` and the rest of
`REFUSAL_OUR_CODES`), it records the request as work SMD owes in the same step,
and the attorney gets the normal acknowledgment. The hourly work-health triage
lists it (the broker's `smd_owed` row, by its owed id) until it is closed. There
is no task, so this tool has nothing to record on until one is opened from that
record: as root on the seat, open it, then record the hand delivery as above.

```bash
PYTHONPATH=/opt/workspace-broker /opt/workspace-broker/.venv/bin/python \
  -m workspace_broker.smd_owed open-task <owed id> \
  --db /run/smd-audit/audit.db --tasks-dir /run/smd-tasks/drafting-tasks
```

An Operator still on an image from before 2026-12-31 takes the same command as
`open-job` with `--jobs-dir`.

It writes the broker's database directly, as root (the ledger row, `failed`,
under the owed id), then the task dir's envelope and a daemon state of `failed`.
A run that stops part way is finished by running it again; it refuses an id
with no record, or one whose task has already moved past `failed`. The triage
line closes when the task is delivered; a request answered another way is
closed in `work-health-closed.yaml` (`job: <owed id>`). A task accepted later for
the same request email and class closes the owed item by itself. Code:
`operator/workspace_broker/smd_owed.py`.

Code: `operator/runners/tasks/tasks/drafting/deliver_by_smd.py` (the answer
check: `drafting/filed_answers.py`, tests `test_drafting_deliver_answers.py`),
sharing
`operator/runners/tasks/tasks/hand_delivery.py` with the chronology's
[medchron-deliver-by-smd](medchron-deliver-by-smd.md) (tests:
`operator/runners/tasks/tests/test_drafting_deliver_by_smd.py`). The revise
routing it feeds is `DraftingVerbs._route` in
`operator/workspace_broker/drafting_verbs.py`.
