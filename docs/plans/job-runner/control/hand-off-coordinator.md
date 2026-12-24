# Hand-off Coordinator: design (read-only, nothing edited)

Worktree: `/Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts`, branch `feat/job-runner-control`. The branch is one commit behind origin/main (#4864), so `workspace_broker/promise_owed.py` is not in this tree; rebase before building.

The lead session's instruction is folded in throughout: the control lives in `operator/control/`, takes four ports by injection, runs in-process on a scratch SQLite, and the broker hosts it live. `operator/control/` and `ports.py` do not exist in this worktree yet, so port needs are stated as what the Coordinator calls, not as the final protocol.

## 1. What touches request state today, and one traced case

### Confirmed or corrected against the code

| Item                            | Finding                                                                                                                                                                                                                                                                                                                                                   |
| ------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Switch readers                  | Confirmed: `workspace_broker/handover.py:218,223` (also read at 284), `job_intake.py:181,238`, `drafting_unlisted.py:53,126`, `seat_note.py:105,239`, overlay `shared/lane_proofs.py:191-201` (second parser).                                                                                                                                            |
| Switch readers not on your list | `ops-machine/finisher/candidates.py:416,554` reads a second switch, the workspace's own `handover.reasons` in `workspaces.json`. `runners/jobs/jobs/lane_proof.py:376,381` is a third holder of the key names. `hermes-smd-lanes/demand.py:59` reads `whole_email` off the tool answer.                                                                   |
| `Handed`                        | Class at `job_intake.py:69`, raised in `at_create` (105-114), caught at 362. Line 184 is `hand()`, not the exception.                                                                                                                                                                                                                                     |
| State stores not on your list   | `smd_owed_attempts` (`smd_owed.py:172`), `drafting_class_refusals`, the poller's `delta-state.json` seen ledger with `msgraph_held`, and on the workspace `~/state/workrunner-due-<job>`, the claim files and `~/inbox/monitor-*.md`.                                                                                                                     |
| Closers                         | `smd_owed.py:451`, `seat_note.py:120`, `ops_owed.py:332`, `rule_owed_close.py:191,222` confirmed. `handover_return.py` now has one site (405); `_cover` is deleted by #4865. `handover_settle.py` writes no close itself: the quiet endings go through line 405 with `closed_why` from `handover_settle.closed_why:87`, so those are one closer, not two. |
| Enders not on your list         | `handover.end_could_not:371` (taker moves to SMD, the row stays open). `smd_owed.open_items:479` hides a row whose lane job was delivered (`DELIVERED_SQL`), so a row can stop being open without being closed. The workspace's own close of a row the seat closed (#4853).                                                                               |
| Reply sites                     | `hermes-smd-reply/__init__.py`: calls at 1146, 1305, 1532, 1724, 1877, 2108, plus the bound sender near 408. `job_notes.py:89`, `hand_reply.py:93`, `records_reply.py:128` confirmed. `note_send.py:196` is a thirteenth, not on your list.                                                                                                               |
| Reply guard                     | `transmit_verbs.py:489` confirmed. Bound replies never carry attachments (`reply_binding._bound_body`).                                                                                                                                                                                                                                                   |
| Filing                          | Confirmed: `seat_scripts.py:74-77` creates whenever `folder_id` is empty, and `handover_from_worker.py:102` sends `"folder_id": ""`. `matter_folders.py` exists only in open PR #4863 (`find(folders, files, wanted)`).                                                                                                                                   |
| Waits                           | `verify_wait.WAIT_S` has three users: `result_verify.py:655`, `check_agent.py:391,481`. Deadlines at `handover.py:148,155,159` confirmed, swept only by `runners/jobs/jobs/handover_tick.py`.                                                                                                                                                             |
| Clock chores                    | `handover.sweep_verb` also runs `handover_mail.fill` (resolves conversation ids, without which a row is never offered) and `ops_owed.reconcile`. Both lose their clock when the lane daemons go.                                                                                                                                                          |
| "Is it answered"                | Seven homes, not four: `request_answers.broker_answered:74`, `answered_since.py`, `no_reply_handover.py`, `thread_answered.after_finish/since_request` (`reply_binding.py:479`), `bound_replies.no_reply_handover_answered:76`, `msgraph_held.dealt_with` (poller), `seat_answered_marks`.                                                                |
| Which row a lead holds          | `candidates.py:442-465` (first row in the thread only), `handover_settle.claim:131`, and ops-monitor's `~/workrunner/<row>/conversation`.                                                                                                                                                                                                                 |
| Who wakes the workspace         | Neither side of the hand-off. smd-ops's `ops-finisher-tick` (every 2 minutes) reads the seat's `smd_owed` page, starts the firm's machine and hands it candidates. The seat never calls the workspace; the workspace calls the seat over `fly ssh` (`seat_calls.py` to `jobs.handover_seat` to broker verbs).                                             |

### The 12-23 case, traced through the pre-#4865 code

1. Email 1 arrives. The seat's turn calls a lane submit, `job_intake.hand` opens row R1 (`reason=request`).
2. Email 2 arrives minutes later in the same conversation. `job_intake.attach` adds it to R1 only for the same lane, matter and class on an unclaimed row; otherwise it opens R2.
3. `candidates.handovers` offers only the first row of a thread, so R2 waits and no lead is given it.
4. The workspace claims R1 (`handover_settle.claim`) and reads the thread up to the claim. That thread includes email 2's words, but nothing makes the lead answer them.
5. `handover_return.deliver` for R1 ran `_cover`, which closed every unclaimed row in the conversation with `created_at <= R1.claimed_at` as `handover_covered:<R1>`.
6. R2 is closed, so every "answered" reader and the request cards see nothing owed. The request is closed unanswered.

The cause is that "covered" was inferred from timing, with no statement from anyone that email 2 was answered. The new design refuses a result that does not give a verdict for every email on the record (section 3).

## 2. The record: one state machine

It lives in one SQLite file handed to the Coordinator (bench: scratch; live: beside the audit database on the seat volume). No module-level state, and no clock but the Clock port.

### Tables (`operator/control/coordinator/schema.py`)

- **`requests`**: `id` (ULID), `conversation_id`, `state`, `why`, `control` (`live` or `shadow`, stamped at creation), `pass_n`, `mail_seq`, `matter_id`, `follows` (the prior request in the conversation), `due_at`, `limit_name`, `heartbeat_at`, `opened_at`, `closed_at`.
  - Partial unique index on `conversation_id WHERE closed_at IS NULL`. This index is what makes a later email attach instead of collide.
- **`request_emails`**: `graph_id` (primary key), `internet_message_id` (unique), `request_id`, `seq`, `received_at`. Every listed email has exactly one row and one record.
- **`request_events`**: `request_id`, `n`, `at`, `by`, `from_state`, `to_state`, `key`, `facts_json`, unique on `(request_id, key)`. These are the receipts, the idempotence store and the ordered history.
- **`request_results`**: `request_id` (primary key), `result_sha`, `manifest_json`, `reply_text`, `email_verdicts_json`. `reply_text` is client text, so this needs a removal-layers entry.
- **`request_filings`**: `(request_id, item_sha256, name)` primary key, `folder_id`, `folder_path`, `file_id`, `bytes`, `revises`, `state` (`claimed` or `done`).
- **`request_replies`**: `request_id` (primary key), `to_graph_id`, `text_sha256`, `sent_id`, `by` (`operator` or `coordinator`).

The holder is derived from `state` and never stored, so it cannot gain a second home.

### States and legal transitions

Every transition goes through one function, `machine.move(expect_from, to, by, key, facts)`: one `BEGIN IMMEDIATE` update conditioned on state and `pass_n`, plus one event row.

| From             | To               | Who                                                                                                           | Writes                                                             |
| ---------------- | ---------------- | ------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------ |
| (none)           | `listed`         | poller listing                                                                                                | request, email seq 1, `due_at` = INTAKE_S                          |
| open record      | same state       | poller listing a later email                                                                                  | email seq n, `mail_seq` + 1                                        |
| `listed`         | `with_operator`  | Intake                                                                                                        | event `intake:question`, `due_at` = OPERATOR_ANSWER_S              |
| `listed`         | `offered`        | Intake                                                                                                        | event `intake:work`, `pass_n` = 1, `due_at` = OFFER_TAKE_S         |
| `listed`         | `closed`         | Intake                                                                                                        | why `not_a_request`                                                |
| `with_operator`  | `replied`        | reply door, called by the Operator's own send                                                                 | `request_replies`                                                  |
| `with_operator`  | `offered`        | Coordinator: the Operator submitted a lane job, promised a follow-up, or OPERATOR_ANSWER_S passed. Once only. | event `pass:1:offer`                                               |
| `offered`        | `with_workspace` | workspace `take(pass_n)`                                                                                      | receipt `pass:n:take`, `due_at` = WORK_S, heartbeat                |
| `with_workspace` | `offered`        | clock, on HEARTBEAT_LOST_S of silence                                                                         | `pass_n` + 1, up to RETAKES_MAX                                    |
| `with_workspace` | `returned`       | workspace `result`, accepted                                                                                  | `request_results`, receipt `pass:n:result:<sha>`                   |
| `returned`       | `filed`          | file door, every item read back (no items passes straight through)                                            | `request_filings`                                                  |
| `filed`          | `replied`        | reply door                                                                                                    | `request_replies`                                                  |
| `replied`        | `closed`         | close door                                                                                                    | why `delivered`, `answered`, `nothing_asked` or `already_answered` |
| any open         | `closed`         | clock or close door                                                                                           | why = the limit's name                                             |

Holder: `with_workspace` is the workspace; every other state is the Operator. In `offered` the Operator holds but only `take` is legal.

### The read API for judging (`operator/control/coordinator/read.py`)

Read-only connection, frozen dataclasses, no ports needed.

- `requests(db) -> list[RequestView]`, in opened order (the count is its length).
- `history(db, request_id) -> list[str]`, the states in order.
- `emails(db, request_id)` and `passes(db, request_id)`.
- `filings(db, request_id) -> list[Filing(folder_id, folder_path, name, sha256, bytes, file_id, revises)]`.
- `replies(db, request_id) -> list[Reply(to_graph_id, text, text_sha256, sent_id, by)]`.
- `closed(db, request_id) -> Closed(why, at) | None`.
- `snapshot(db) -> dict`, all of the above with stable ordering and no wall-clock values, for an answer-key diff.

## 3. The pass protocol

The workspace always initiates; the seat only answers. That is how the transport already works and it tolerates a sleeping workspace.

### Messages

In bench these are direct calls on `Coordinator`. Live they are root broker verbs behind `python -m jobs.control_seat`, called through `seat_calls`.

| Message                                  | Carries                                                                                                                                                              | Answer                                                                                                                                        |
| ---------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------- |
| `offers()`                               | `speaks: [min, max]`                                                                                                                                                 | `{on, protocol, supports, limits, offers: [{request_id, pass_n, mail_seq}]}`                                                                  |
| `take(request_id, pass_n, taker)`        |                                                                                                                                                                      | `{token, emails, matter_id, follows, due_at}`. The same `(request_id, pass_n, taker)` replays the stored receipt; another taker gets `taken`. |
| `sync(request_id, token)`                | heartbeat                                                                                                                                                            | `{state, mail_seq, due_at}`. This is how a follow-up reaches a running job.                                                                   |
| `result(request_id, token, manifest)`    | `mail_seq_seen`, a verdict per email (`answered` or `nothing_asked`), `reply_text` or none, `items[{name, sha256, bytes, folder, revises?, base_sha256?}]`, `checks` | `accepted`, or refused with one code and nothing written                                                                                      |
| `blob(request_id, token, sha256, bytes)` |                                                                                                                                                                      | stored once by hash, before `result` is accepted                                                                                              |

Result refusal codes: `new_mail`, `email_not_addressed`, `bytes_missing`, `folder_ambiguous`, `empty_reply`, `reply_has_ssn`, `not_holder`, `stale_pass`.

### Idempotence keys

- The pass: `(request_id, pass_n)`.
- The result: `result_sha`, the hash of the canonical manifest. The same hash replays the receipt; a different hash after acceptance is refused `result_already_accepted`.
- A blob: its sha256.
- A filing: `(request_id, item_sha256, name)`.
- The reply: the request id (live it is also the bound-reply key).

### Version skew

- Every answer carries `protocol` and `supports`. The workspace sends `speaks`.
- A mismatch answers `protocol_mismatch` and changes nothing.
- Unknown fields are ignored. A state or code the caller does not know means "wait".
- The seat never requires a field older workspaces do not send.

### Limits (all in `operator/control/coordinator/limits.py`, served to the workspace in `offers`)

| Name                  | Value                                                 | When it passes                                              |
| --------------------- | ----------------------------------------------------- | ----------------------------------------------------------- |
| INTAKE_S              | 2 min                                                 | treated as work, moves to `offered`                         |
| OPERATOR_ANSWER_S     | 30 min (today's `NO_REPLY_AFTER`)                     | passes to the workspace, once                               |
| OFFER_TAKE_S          | 45 min                                                | close `not_taken`                                           |
| HEARTBEAT_LOST_S      | 20 min                                                | back to `offered`, `pass_n` + 1                             |
| RETAKES_MAX           | 2                                                     | close `workspace_lost`                                      |
| WORK_S                | 12 h from the first take (today's `REQUEST_DEADLINE`) | close `work_overdue`                                        |
| RESULT_REFUSALS_MAX   | 3                                                     | close `result_refused`                                      |
| FILE_TRIES / FILE_S   | 3 tries (1, 5, 15 min) / 1 h                          | close `filing_failed`, or `filed_partly` if any item landed |
| REPLY_TRIES / REPLY_S | 3 / 1 h                                               | close `filed_reply_failed`                                  |
| REQUEST_MAX_S         | 24 h                                                  | close `overdue`, whatever the state                         |

`clock.tick(now)` is the only thing that ends a wait. It selects open requests with `due_at <= now` and applies the row's `limit_name`. Each coordinator call also runs it first, so a dead ticker cannot leave a request open.

What each ending tells the firm and whether it pages is one table, `ENDINGS[why] -> {firm: none | fixed sentence, flag}`. I set every failure ending to "firm hears nothing, flagged to the Hourly Watch", which is today's rule; whether a failure should instead send the firm one fixed "I could not" sentence is a Captain decision.

### Either side down or restarting

- **Workspace asleep or dead before the take**: the record sits in `offered`; OFFER_TAKE_S ends it.
- **Workspace dies mid-work**: the heartbeat lapses and the pass is re-offered. The restarted workspace finds its saved `pass.json`, sees a newer `pass_n`, re-takes and resumes from its own home.
- **Workspace dies mid-result**: blobs are kept by hash. A re-sent `result` with the same hash completes.
- **Seat restarts mid-pass**: all state is in SQLite and every transition is one transaction. The workspace's ssh call fails, it retries with the same keys and gets the stored receipt.
- **Seat restarts mid-filing**: the `claimed` filing row is found. The door reads back by hash first, and uploads only if the file is absent.
- **Seat restarts mid-reply**: the bound-reply claim's own two-phase settle decides, with the existing Sent Items lookup.

## 4. The doors (`operator/control/coordinator/doors.py`)

- **`file(request_id, item) -> Filing`**
  - Legal only in `returned`, once per item.
  - `item.folder` is one of `{"id"}`, `{"path"}` or `{"same_as": <prior file id>}`. Code resolves it through the Practice port: an id is checked to exist on the matter; `same_as` reads that file's folder; a path goes through `matter_folders.find` (#4863) and uses an existing folder before making one. Ambiguity was already refused at `result`.
  - Then `add_file`, or `add_file_version` with `base_sha256` for a revision, then a read-back by sha256.
  - Live it wraps `seat_scripts` FILE_SCRIPT with a real folder id, `jobs/filing.py prove_one`, `seat_upload.py` for large files and #4860's `matter_copies` refusal.
- **`reply(request_id, text, files=()) -> Reply`**
  - Legal in `filed` (the Coordinator's send) and `with_operator` (the Operator's own answer). Once per request.
  - `files` are filing receipts the text may name; nothing is attached.
  - Checks: empty text, a full SSN (`note_identifiers._SSN_RE`), the recipient and the already-answered check.
  - Live it wraps `job_notes.send_verb` with kind `handover_job` and `job_id = request_id`, so `reply_binding.verify`, `thread_answered.after_finish`, the bound-reply claim and the Sent Items proof are reused unchanged.
  - This needs one in-place line: `reply_binding._marking_ledger`'s `handover_job` branch returns a ledger that reads the control store first, then falls back to `HandoverLedger`.
  - The "asks nothing" check (#4859, `reply_question.py`) stays on the workspace at result time; its outcome is recorded in `manifest.checks`.
- **`close(request_id, why) -> bool`**
  - The only writer of `closed_at`. `why` comes from the closed enum in `limits.py`.
  - `nothing_asked` and `already_answered` are accepted only with the facts `nothing_asked.refusal` and `answered_since.sent_in_thread` check today, called into and not copied.

Bench and shadow use the same doors with other ports (`ReplaySeat`, a `sent/` folder). The doors have no rehearsal branch.

## 5. The switch

- **One setting**: a key `request_control: off | shadow | on` in the seat's root-owned `lane-proofs.yaml`. It has one reader, `operator/control/live/switch.py`.
  - It needs a validator entry in `runners/jobs/jobs/lane_proof.py` and in overlay `config_applier/lane_proofs.py`.
  - The workspace has no switch of its own: `offers()` answers `on: false`.
- **Where it diverts**: `webhook_gate.py:1661` builds the poller. Pass `forward_fn=control_gate.forward` (new file `hermes-smd-overlay/shared/control_gate.py`), which calls broker verb `control_listed` for each listed message before forwarding.

| Setting | Record                                        | Forward to the gateway                                                        |
| ------- | --------------------------------------------- | ----------------------------------------------------------------------------- |
| off     | none                                          | as today                                                                      |
| shadow  | made, `control=shadow`, with null write ports | as today; the live route answers the firm                                     |
| on      | made                                          | only when Intake says `question`; `work` is never forwarded, so no model turn |

- **Old paths that must stand down for an email with a record**, each a one-line guard:
  - In `verbs.py`, where `job_intake.straight_to_workspace` wraps the lane submits: a gateway submit for a held email becomes the pass `with_operator -> offered` and answers `handed_answer()`.
  - `smd_owed.record_verb` for kind `request_no_reply` answers "already open".
  - `transmit_verbs.msgraph`, beside `reply_unless_bound`: the Operator's reply is allowed only in `with_operator`, and is recorded through the reply door.
- **Switch-back**: the setting is read once, at listing, and stamped on the record. Turning it off stops new records. An open record keeps its control to the end, and a later email in its conversation still attaches. A root-only `control_release <request>` closes `released` and opens the old `smd_owed` job-request row through `smd_owed.record`, only while nothing is filed or sent.

### The Intake seam (`operator/control/intake.py`, a separate component)

- **Signature**: `decide(email_facts, reasoner) -> Verdict{route: operator | workspace | none, why}`. The Coordinator calls it once, in `listed`.
- **Simplest correct Intake**:
  1. Facts by code. Automatic mail, or an email that answers a pending approval or a fixed question the Operator asked, gets `none` and goes to the old router. A records request stays `operator` (today's `KEPT_ON_THE_SEAT`).
  2. One bounded Reasoner step with no tools and a fixed-form answer: `work | question | nothing_asked | unsure`. `unsure`, an error or a timeout is `work`.
- **Why a misread is survivable**: a `question` that turns out to be work passes at the Operator's submit or at OPERATOR_ANSWER_S. A `work` that was a question costs latency only.
- **Thin-thread stub**: everything is `work`.

## 6. The thin thread

One email in a bench case, driven end to end:

1. `Coordinator.listed(email)` makes the record.
2. Stub Intake says `work`; the record is `offered`.
3. A stub workspace calls `offers`, `take`, `sync`, then `result` with no items and one reply sentence.
4. `advance()` moves `returned -> filed` (nothing to file), then `replied` through a Mail port that writes to `sent/`, then `closed: delivered`.
5. `read.snapshot` shows one record, the states in order, no filings, one reply and the closed reason.
6. A second test advances `ManualClock` past OFFER_TAKE_S with no workspace and gets `closed: not_taken`.

Files to create:

- `operator/control/coordinator/__init__.py`
- `operator/control/coordinator/limits.py`
- `operator/control/coordinator/schema.py`
- `operator/control/coordinator/machine.py`
- `operator/control/coordinator/coordinator.py` (`listed`, `offers`, `take`, `sync`, `result`, `advance`)
- `operator/control/coordinator/doors.py` (zero-item file, reply, close)
- `operator/control/coordinator/clock.py`
- `operator/control/coordinator/read.py`
- `operator/control/intake.py` (stub)
- `operator/control/tests/test_thin_thread.py`

The thin thread has no broker, no seat and no workspace code.

## 7. Build order after the thin thread (three builders, disjoint files)

**Step 0, before anything else: the clock.** A root `control` thread in `jobs.daemon` (registered in `runners/jobs/jobs/lanes.py`, new file `runners/jobs/jobs/control_driver.py`) calls `handover_sweep` every 60 seconds, so the old deadline, `handover_mail.fill` and `ops_owed.reconcile` no longer depend on a lane daemon.

- **Builder A, the record and the clock**
  - `machine.py`: the full transition table, with a test that every pair not in the table is refused.
  - `attach.py`: listing, the conversation index, `follows`.
  - `clock.py`: every limit.
  - `read.py`.
  - A `requests` page in overlay `shared/runtime_read.py` for the Hourly Watch.
- **Builder B, the doors and the live seat**
  - `doors.py`: folder resolution, read-back, once-only.
  - `operator/control/live/ports_live.py`: the Practice and Mail adapters.
  - `operator/control/live/switch.py`.
  - `workspace_broker/control_verbs.py`, with its `verbs.py` registration and the three guards.
  - `runners/jobs/jobs/control_seat.py`.
  - `control_driver.py`'s step loop (`control_due`, perform, `control_done`).
  - The one line in `reply_binding.py`.
  - `hermes-smd-overlay/shared/control_gate.py` and its one line in `webhook_gate.py`.
- **Builder C, the workspace and smd-ops**
  - `workrunner_adapters/seat_control.py`: the ops over `seat_calls`.
  - `workrunner_adapters/control_ws.py`: the tick, `~/workrunner/control/<request>/pass.json`, and the `work(request) -> manifest` seam to the Lead, Worker and Checker.
  - `ops-machine/bin/ops-control`: workspace cron, every minute.
  - `ops-machine/bin/ops-control-wake`: smd-ops cron; starts the firm's machine when the seat's `requests` page has an `offered` record.
  - The crontab lines and the idle-stop "open request" rule.

Intake is its own builder, later. Also needed: `removal-layers.md` entries for the store and blob spool, the broker verb registry test, and the map row.

## 8. Risks the build must handle

- **Where the Coordinator can run live.** The broker may not be able to run the connector (today filing runs as the hermes user through seat-probe). So record writes happen only inside broker verbs, and port effects are performed by the root driver, which reports back. In bench this collapses to one `advance()`.
- **Packaging.** `operator/control` must be on the import path of the seat image, the jobs venv and the workspace checkout.
- **A forged listing.** `control_listed` is callable by the agent uid, so the broker must read the email in the Inbox by id itself and take nothing from the caller but the id.
- **Poller replays.** A 410 re-list, a lost 202 and a dead-lettered item all arrive again. `request_emails.graph_id` being the primary key makes `listed` a no-op the second time.
- **An email whose conversation id is missing.** It gets its own record, keyed on its own id.
- **A long thread with a stale open record.** REQUEST_MAX_S guarantees it closes, and the next email opens a fresh record with `follows`.
- **Two matters in one conversation.** One record, one reply. Each filing item carries its own matter id, and the door refuses a matter the record's emails do not settle.
- **Version filing.** `base_sha256` changed since the work read it: refused back as a result refusal, never overwritten.
- **Some items filed, then failure.** `filed_partly` must list the file ids in its flag, and the reply door must not run.
- **An SMD note, a staff send-as approval, a records release or a hand reply sent into a held conversation.** These bypass the door today. The transmit guard must let SMD-authored kinds through, and `after_finish` then refuses the Coordinator's later reply as already answered. Decide whether that closes `already_answered`.
- **The Operator promises a follow-up (#4864).** For a held email the pass is the promise's backing: write the `offered` transition before the send and refuse the send if it cannot be written.
- **A chronology's page debit.** `handover_chron.debit` runs inside today's delivery transaction; the close door must call it or chronologies leave the page allowance.
- **Request cards.** A `work` email is never forwarded, so `request_index` is not written for it. SMD's cards and `handed_cards.py` (#4858) need the `requests` page, or the Coordinator must write the index.
- **Three machines.** If smd-ops is down nothing wakes the workspace; OFFER_TAKE_S ends it as `not_taken`. I did not add a Fly token to the seat.
- **Old and new on one seat.** In-flight `smd_owed` rows keep running on ops-monitor while new records run on ops-control. They must not share a lead for one conversation, so `listed` must attach to nothing and defer (`control=off` for that conversation) while an open `smd_owed` hand-over row holds it.
- **Blob spool on the seat volume.** Client bytes: prune at close and at two hours, as the existing spools do.

## 9. When this arrives, the reader receives that (invented values)

1. **Two emails minutes apart.** 9:02 "Draft the meet-and-confer letter on Hale"; 9:06 "Also add the deposition dates". Both are on one record (seq 1 and 2). The workspace took it at 9:05, sees `mail_seq 2` at its next sync and resumes. The firm receives one reply, filed once, covering both. A result that gives no verdict for the second email is refused `email_not_addressed`.
2. **A follow-up while the job runs.** At 11:40, during a chronology taken at 10:00: "Use the 2024 records only". It attaches as seq 2. A result built on seq 1 is refused `new_mail` with nothing filed. The firm receives one reply reflecting the change.
3. **Workspace asleep.** 7:15 pm request. smd-ops wakes the machine, which takes at 7:19. The firm notices nothing. If it is never woken, the record closes `not_taken` at 8:00 pm, the Hourly Watch flags it, and the firm hears nothing unless the Captain chooses the fixed sentence.
4. **Seat restarts mid-pass.** The result is accepted and one of two files is uploaded when the seat is released. On boot the driver finds file 1 `done` and file 2 `claimed`, reads back by hash, uploads file 2, and replies once. The firm receives one reply and two files, with no duplicate folder or file.
5. **A thank-you.** "Thanks, got it." In a conversation whose record is closed, it opens a new record with `follows`; Intake says `nothing_asked`; it closes with no reply, no page and no workspace wake.
6. **"Put it in the original folder."** The new record's `follows` names the prior request; its filing shows folder id `f-381`. The item's folder is `{"same_as": <prior file id>}`, the door files into `f-381`, and no folder is created.
7. **A plain question.** "What's the claim number on Ortiz?" Intake says `question`; the Operator's turn answers in about a minute through the reply door; the record closes `answered`. If the Operator has not replied in 30 minutes, the record passes to the workspace.

## 10. What it retires at the switch, and what moves first

**First, the clock**: section 7 step 0. Without it, removing the lane daemons stops the deadline sweep, the conversation-id fill and the ops reconcile.

Retired per firm when `on`, deleted after the agreed number of real requests:

- `job_intake.py`: `Handed`, `at_create`, `handing`, `routing`, `attach`, `straight_to_workspace` (lines 66-114, 184-372).
- `handover.py`: `switched_on`, `whole_email_on`, `ADMITS`, `reason_for`, `sweep`, `end_could_not` and the three deadlines.
- All of `handover_return.py`, `handover_settle.py`, `handover_mail.py`, `handover_reply.py`.
- `seat_note.py` and overlay `shared/whole_email.py`, including its in-memory state.
- Overlay `shared/no_reply_handover.py`; `promise_owed.py` and the `owe_reply` path in overlay `shared/smd_owed.py`.
- `drafting_unlisted.py`'s marks.
- `runners/jobs/jobs/handover_tick.py` and `handover_seat.py`.
- `candidates.py`: `handovers`, `claim_keys`, `handover_reasons` (416-465).
- ops-monitor's row, conversation and pending-ending handling, and its markers under `~/state/monitor/lead-*`.
- `workrunner_adapters`: `handover_job.py`, `handover_finish.py`, `handover_from_worker.py`'s `deliver`, `handover_staged.py`, `verify_wait.py`'s shared `WAIT_S`.
- The `smd_owed` kinds `job_request`, `request_no_reply` and `reply_not_fulfilled`; the tables `handover_deliveries` and `seat_answered_marks`.
- The "answered" readers in section 1 move to `read.py`.

Staging for SMD's check (`STAGED_DEADLINE`, 72 h) has no state in the new machine; the Proof Bench replaces it.

## Not verified

- `hermes-smd-trust/outbound_send.py:335` and `send_as_transport.py:51` as reply sites: my search pattern did not match and I did not open them.
- ops-monitor's ten loops one by one: I confirmed hour-based waits at lines 162, 318, 471 and 516 and the "three in a row" page, not all ten.
- The counts of about 35 row-home files and 16 markers.
- The `operator/control/ports.py` protocol.
- Whether the broker process can construct the connector client.
- How `jobs.daemon` threads are declared beyond `lanes.LANES` existing at `lanes.py:24`.
- The gate process's verb class.
- Who writes `request_index`.
- #4860, #4863 and #4868 are open and were read from their file lists; only `matter_folders.py`'s head was read.
- No seat or workspace was read; everything is from the repository.

### Critical Files for Implementation

- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/workspace_broker/handover_return.py
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/workspace_broker/reply_binding.py
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/hermes-smd-overlay/shared/msgraph_poller.py
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/workrunner_adapters/seat_calls.py
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/workspace_broker/job_intake.py
