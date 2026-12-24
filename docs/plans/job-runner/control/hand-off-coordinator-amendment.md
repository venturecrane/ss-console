# Hand-off Coordinator: amendment to my delivered design

This applies the owner's "nothing already written is precious" and the non-blocking Reasoner port. It supersedes the matching parts of my first report; sections 1, 2 (states and tables), 3 (messages and limits) and 9 stand unless changed below. Nothing was edited. `operator/control/` still does not exist in this worktree; I read the Reasoner port from `docs/plans/job-runner/control/checklist-supervisor-addendum.md` section 2.

## What I got wrong the first time

Three choices in my first report took the smallest diff and inherited the old control's shape. They are withdrawn:

- **The reply door riding `job_note_send` as kind `handover_job`**, with a one-line chained ledger in `reply_binding.py`. That kept lane kinds, `attempt:state` keys, `stop_note` classes, `fixed_wording` by lane and the `thread_answered` heuristic in the path of every reply.
- **The file door wrapping `seat_scripts` and `jobs/filing.py`.** `jobs/filing.py` is lane-shaped (`SendRecord`, `file_into_new_folder`, `_free_name`, a `records_contract` import), and `seat_scripts` is Python-in-strings run from the workspace over ssh.
- **The driver and clock as a thread in `jobs.daemon`**, and root's half as `jobs.control_seat`. Both put the new clock inside machinery slated for removal.

## Kept, because each is sound as a single door

| Piece                                                             | Why it stays                                                                                     | What of it is used                                              |
| ----------------------------------------------------------------- | ------------------------------------------------------------------------------------------------ | --------------------------------------------------------------- |
| Broker socket and verb registry                                   | One authenticated host on the seat; it holds the mail credential                                 | New verbs only                                                  |
| Mailbox poller                                                    | Delta cursor, seen ledger, dead-letter and echo guard are right and unrelated to the old control | Listing. Its forward decision moves out (below).                |
| `MsGraphOps.reply` with `_locate_sent`                            | One send with an audit-token header and a Sent Items proof                                       | The Mail-out adapter                                            |
| `msgraph_lookup.received_by_graph_id`, `received_in_conversation` | Plain reads by id                                                                                | Mail-in adapter                                                 |
| `recipient_policy.reply_refusal`                                  | The one rule for who the seat may answer                                                         | The reply door's recipient check                                |
| The Smokeball connector client                                    | The practice system's doorway                                                                    | The Practice adapter                                            |
| `seat_calls`' ssh transport function                              | One bounded call path, workspace to seat, with restart waits                                     | A new op module on it                                           |
| `matter_folders.find` (when #4863 merges)                         | Pure function over folders and files, no old shape                                               | Folder resolution; move it to `operator/control/` at retirement |

## Designed clean in `operator/control/`, with what each deletes

### The reply door

- **New**: broker verb `control_reply`, hosting `doors.reply`. It reads the email in the Inbox by id, checks the recipient rule, claims `request_replies` in two phases (`claimed`, then `sent` or `unknown`), calls `MsGraphOps.reply`, and settles `unknown` by the Sent Items lookup. The record's reply row is the only once-only.
- **The Operator's own replies** to a held email go through the same door: broker `msgraph_reply` and `msgraph_reply_bound` route a held email to `doors.reply(by=operator)`. The seven call sites in `hermes-smd-reply/__init__.py` all end at those two verbs, so this is one choke point.
- **Deleted at retirement**: `job_notes.py`'s hand-over path, the `handover_job` kind in `reply_binding.py` (lines 105-120, 290, 463, 485), `HandoverLedger`, `handover_reply.py`, `answered_since.py`, `bound_replies.no_reply_handover_answered`, `transmit_verbs.reply_unless_bound` for held emails, `hand_reply.py` and `records_reply.py`'s `for_job` branch for request kinds.
- `bound_replies` stays only for the scheduled lanes outside this rebuild.

### The file door

- **New**: `operator/control/live/practice.py`, a Practice adapter that runs on the seat: `folders(matter)`, `files(matter)`, `make_folder(matter, name, parent_id)`, `add_file(matter, folder_id, name, bytes)`, `add_version(file_id, base_version, bytes)`, `read_back(file_id) -> (sha256, bytes, folder_id)`.
- The door is: resolve the folder to an id, claim, upload, read back by hash, mark done. Read-back comes first on re-entry.
- I would rewrite the read-back in the adapter (about 15 lines) instead of importing `jobs/proof/readback`, which I did not read.
- **Deleted at retirement**: `seat_scripts.py`'s `FOLDER_HEAD`, `FILE_SCRIPT` and `BEGIN_FILE_SCRIPT`; `seat_calls`' `file` and `file_version` ops; `handover_from_worker.py`'s `deliver`; `finish_from.py`; `jobs/filing.py`'s use by the request path (it stays only if a scheduled lane still files through it).

### The driver and the clock

- **New**: `python -m control.live.driver`, one small root process under the seat entrypoint's respawn loop. It is plain Python, not a hermes runtime.
- Every `TICK_S` (15 s) it asks the broker `control_due`, performs each due effect through the Practice adapter, and reports `control_done`. Record writes stay inside broker verbs, so there is one writer.
- While old rows exist it also calls `handover_sweep` once a minute. That is the "clock moves first" step, and it no longer touches `jobs.daemon` or `lanes.py`.
- Root's half for the workspace is `python -m control.live.seat_cmd`, not a `jobs.*` module.
- **Deleted at retirement**: `runners/jobs/jobs/handover_tick.py`, `handover_seat.py`, and the sweep call in each lane daemon.

### The listing

- **New**: the poller takes a `listed_fn(dto) -> "forward" | "hold"` constructor parameter and calls it in `_handle_message` in place of forwarding unconditionally. The default forwards, which is today's behaviour.
- Live, `listed_fn` is `control.live.listing.listed`, which calls broker `control_listed`. Starting the Operator's turn becomes the Coordinator's act (`mail.start_operator_turn(email)`), taken only when Intake says `question`.
- This replaces my `forward_fn` wrapper, which hid a routing decision inside a transport hook.
- **Deleted at retirement**: `msgraph_held.dealt_with`'s "is anyone waiting" read for held emails.

### The store

- Its own file, `/opt/data/control/requests.db`, not tables inside the audit database. Audit rows are still appended through the ledger, ids and codes only.
- One removal-layers entry: the file, and the blob spool at `/opt/data/control/blobs/`.

### Unchanged from my first report

The wake (`ops-control-wake` on smd-ops), the workspace tick (`control_ws` and `ops-control`), the switch key, the three stand-down guards minus the reply-binding line, the limits, the state machine and the read API.

## Intake on the non-blocking Reasoner

- At `listed`, after the code facts, the Coordinator builds `Ask(step="intake", form="route/1", items=[one item: the route], material=[the email], limit=Limit(usd, wall_s=INTAKE_S, rounds=1))` and calls `reasoner.start(ask)`.
- It stores the handle and `ask_id` on the record (new columns `ask_id`, `ask_handle`) in the same transaction as an event `intake:asked`.
- Every `advance()` calls `reasoner.result(handle)`:
  - `None`: keep waiting until `due_at`.
  - `answered`: code maps the one answer to `with_operator`, `offered` or `closed: nothing_asked`.
  - `unreached`, `over_limit` or `malformed`, or `due_at` passed: `offered` (treated as work).
- After a restart, an unknown handle means `start` again with the same `ask_id`. The limit still counts from the first `intake:asked` event, so a restart cannot extend the wait.
- The port's `Ask.step` currently documents only `checker` and `supervisor`; the Proof Bench builder needs to admit `intake` and a `route/1` form.
- The thin thread uses the scripted reasoner with one saved `Answered` for the case, so the intake path is exercised from the first slice.

## Thin thread and build order, as amended

- **Thin thread files** are as listed before, plus `ask_id` and `ask_handle` in `schema.py`. It still has no broker, seat or workspace code.
- **Builder B's list changes** to:
  - `doors.py`
  - `operator/control/live/practice.py`
  - `operator/control/live/mail.py`
  - `operator/control/live/listing.py`
  - `operator/control/live/driver.py`
  - `operator/control/live/seat_cmd.py`
  - `operator/control/live/switch.py`
  - `workspace_broker/control_verbs.py`
  - the poller's `listed_fn` parameter
  - the entrypoint's respawn line for the driver
- Builders A and C are unchanged.

## Added risks

- **A second root process on a small seat.** Measure the driver's memory before a client seat gets it, and confirm the entrypoint supervises it the way it supervises `jobs.daemon`. I did not read the entrypoint.
- **Two reply mechanisms during the overlap.** A scheduled lane's bound reply and the control's reply door can both target one conversation. The door must read Sent Items since the request before sending, and decide whether a found reply closes the request `already_answered` or holds.
- **The audit trail changes shape.** Readers of `REPLY_BINDING` and `CONFIRM_SEND_DISPATCHED` rows (request cards, `request_answers.broker_answered`, the Hourly Watch) will not see a `control_reply`. Either the door writes the same dispatch row, or those readers move to `read.py` first.
- **The chronology page debit** (`handover_chron.debit`) is tied to the old delivery transaction; the clean close door needs its own call or the allowance is never debited.

## Not verified in this amendment

- `jobs/proof/readback`, the seat entrypoint's respawn loop, and the final `ports.py` (not written yet in this worktree).

### Critical Files for Implementation

- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/hermes-smd-overlay/shared/msgraph_poller.py
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/workspace_broker/msgraph_ops.py
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/workspace_broker/transmit_verbs.py
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/workrunner_adapters/seat_calls.py
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/docs/plans/job-runner/control/checklist-supervisor-addendum.md
