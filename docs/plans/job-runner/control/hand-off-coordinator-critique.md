**Verdict: Build with these changes.** The record, receipts and doors are the right shape. Faults 1-4 change the state table and the index, so they must land before the thin thread; fault 5 needs the Captain's yes before any seat is switched on.

Design = `docs/plans/job-runner/control/hand-off-coordinator.md` (HC) as amended by `hand-off-coordinator-amendment.md` (AM). Code paths are under `operator/`.

**1. Every failure ending closes a request the firm is still owed, and "closed" is what every reader takes as "nothing owed".**

- Evidence: HC:71, HC:121-128, HC:132. HC:132 calls this "today's rule", but today a missed deadline leaves the row open with SMD (`workspace_broker/handover.py:353-355`, "stays open and listed").
- Failing case: once closed, the next email opens a fresh record (HC:248) and the first ask is gone. That is the 12-23 failure with a different cause.
- Fix: `closed` takes only `delivered`, `answered`, `nothing_asked`, `already_answered`, `not_a_request`, `released`. Add one open state `stuck` (holder: code, flagged once) where code keeps retrying. Per ending:
  - **`not_taken` (45 min)**: the cause is the wake or the workspace, never the request. Stay `offered`, re-wake on backoff, flag "workspace not taking" once. Never ends on time.
  - **`workspace_lost`**: do not bump `pass_n` on a timer. A stale heartbeat makes the record takeable again in `offers()`; the old token stays valid until someone else takes. Bound by WORK_S only.
  - **`work_overdue` (12 h)**: with a live heartbeat, extend once. Otherwise one fresh pass (`pass_n`+1) that resumes from the workspace home, then `stuck`.
  - **`result_refused` (3)**: `new_mail` and `bytes_missing` must not count (the lead did nothing wrong). After 3 real refusals, one fresh pass carrying the refusal codes, then `stuck`.
  - **`filing_failed`, `filed_partly`, `filed_reply_failed`**: both doors are idempotent by design, so retry on a capped backoff with no end, and flag at 1 h. Closing here throws away checked, finished work over a connector outage.
  - **`overdue` (24 h)**: age only flags, never closes.
  - **Last resort**: `stuck` stays open and owed, and any new email in the conversation re-arms one more offer. Any fixed "I could not" sentence to the firm is the Captain's call.

**2. All limits are wall-clock on the seat, but the seat itself goes down, and the heartbeat travels through the seat.**

- Evidence: HC:130 runs the tick first in every call. A merge restarts seats within the hour, and `workrunner_adapters/seat_calls.py:147` already allows 330 s per restart.
- Failing case: after a 50-minute seat outage, the first `offers()` closes every `offered` record `not_taken`, and a live workspace that could not reach the seat burns its retakes.
- Fix: store `last_tick_at`; when the gap exceeds a few ticks, push every open `due_at` and `heartbeat_at` forward by the gap.
- Also: the clock must never move a record that has a `claimed` filing or reply row. Otherwise a tick during a door call closes it and the file lands on the matter with no reply.

**3. An email that lists after the result is accepted attaches to a record that then closes `delivered` with no verdict for it.**

- Evidence: HC:59 attaches in any open state; `new_mail` is checked only at `result` (HC:100); filing and reply can take up to 2 h (HC:126-127).
- Same hole in `with_operator`: the Operator answers email 1, email 2 attached a minute earlier, and the record closes `answered`.
- Fix: attach only up to `with_workspace`. In the close door's own transaction, any email with `seq` above the result's `mail_seq_seen` (or above the Operator reply's `to_graph_id`) is moved to a new record with `follows`, opened in `listed`.

**4. Two conversations, one ask, two replies 40 seconds apart (the 6:13 PM defect): one record per conversation cannot stop it, and the design removes the only guard that exists.**

- Evidence: `ops-machine/finisher/candidates.py:428-440` holds a hand-over back from another on the same matter; HC:282 retires it with no replacement.
- Right design:
  - **Where "already answered about this ask" lives**: one home, the control store. `request_replies` joined to `requests`, read by recipient and matter. No other reader.
  - **Whether Intake attaches a new conversation**: move the unique index off `requests.conversation_id` onto a `request_conversations` table, so a record can hold more than one conversation. At `listed`, code picks candidates: open records, or ones replied in the same business day, with the same sender or the same settled matter. No candidate means a new record, with no reasoning. With candidates, one bounded read in fixed form, `same_ask:<id> | new`. `same_ask` attaches. `unsure`, an error or a timeout means a new record carrying `related:[ids]`.
  - **Before the take**: a record with `related` or the same settled matter as one in `with_workspace` through `replied` is not offered until that one ends. Then it is offered with `follows`, so its lead sees the first reply and filings.
  - **At the reply door**: inside the claim transaction, by code, look for a reply sent to the same recipient on the same matter (or on a `related` record) after this record's first email. If one exists, do not send. Refuse the result `answered_elsewhere:<request>` with that reply's id. The lead then ends `already_answered` (code checks the reply postdates the email) or resubmits only what is new.
  - **Which thread gets the one reply**: the latest email with verdict `answered`. Write this down; it also settles a reply-all with a second sender.

**5. Under `on`, a `work` email skips four safeguards that run today. Removing a safeguard or a spend limit is the Captain's decision; the design does not ask.**

- Evidence: HC:173 says `work` is "never forwarded, so no model turn".
  - The gate's hard stop and daily wake cap run only on the forward (`hermes-smd-overlay/webhook_gate.py:1483-1487`, `shared/gate_inbound_cap.py:141-147`).
  - Who may ask, the kind switched on, the allowance and the filing target run only in the lane submit (`workspace_broker/job_intake.py:5-6`).
  - The staged hold before filing is dropped (HC:288).
- Failing case: a hard-stopped seat, or a sender who is not a Named Administrator, still gets work done, filed and answered.
- Fix: the Coordinator checks the breaker level and cap at `listed`, and runs who-may-ask and the allowance as code before `offered`. Staging matches his 12-15 "no SMD review" words but still needs his line in the PR.

**6. The switch: shadow drops requests, old rows still open beside a record, the defer rule both sticks forever and misses, and switch-back strands open work.**

- **Shadow**: the stand-down guards fire "for an email with a record" (HC:175-178), and shadow emails have records. The Operator's lane submit is turned into a pass nobody takes, and the old route never runs. Fix: guards act only on `control = live`; shadow records never flag and never wake.
- **Old-row openers not covered by the three guards**: `reply_not_fulfilled`, `help_question`, `drafting_refused`, `drafting_addition` (`handover.py:121-140`), `on_job_ended` (`handover.py:320`) and `open_stop` (`handover_return.py:454`) each open an old row for a held email, giving two leads. Fix: one guard at the single opening site, `smd_owed.record` when the reason is set.
- **Defer rule (HC:257)**: a row sent back to SMD stays open with no end, so that conversation never switches. A row whose `conversation_id` is not yet filled (`candidates.py:457`) is missed, giving two leads. Fix: defer only while the taker is the workspace, and resolve the thread from `request_ref` at listing, as `job_intake.py:303` does.
- **Switch-back**: open records "keep control to the end" (HC:179) on a control that was turned off because it is broken, with only a hand-run release. Fix: turning off makes the driver release every record with nothing filed or sent to the old route, in code.

**7. Intake seam: paths with no record, or a record and an old-route turn too.**

- **`none` closes then forwards** (HC:184, HC:62): if that turn submits a job, the guard finds a closed record and `straight_to_workspace` opens an old row. Fix: a forwarded email's record stays `with_operator`, never closed at intake.
- **A submit names a different email than the turn's** (`job_intake.py:236-237`): no record for that ref, so it takes the old route. Fix: key the guard on the turn's conversation, and open a record if none exists.
- **Records requests**: the route form has no answer for them (HC:185), and the workspace cannot send files (`job_intake.py:53-55`; "nothing is attached", HC:151). Fix: a route answer `operator_job`, with the kept-on-seat lanes read from `contracts/job-lanes.yaml`.
- **`internet_message_id` unique** (HC:45): the same message arriving twice (direct and via a list) has two graph ids. The second insert fails and the poller holds it forever. Fix: treat it as a no-op.
- **`mail.start_operator_turn`** (AM:53) is not on the Mail port (`control/ports.py:114-121`). It needs the gate's signing secret in the broker, and it loses the poller's retry, release-wait and dead-letter handling (`msgraph_poller.py:579-581, 599-643`). Fix: `listed_fn` answers `hold` until Intake answers, the poller re-asks each cycle, and the poller does the forward.
- **Seats not on Graph mail**: the validator must refuse `on` for them.

**8. The clean reply door (AM:30) calls `MsGraphOps.reply` directly, becoming a second writer of the send record.**

- Evidence: `transmit_verbs.py:379-381` says the row is "the only evidence that a send happened" and is shared on purpose. The fence (`:409`) and the intent and confirm rows (`:417-431`) are skipped. AM:98 offers writing a look-alike row.
- Fix: `control_reply` runs its two-phase claim around `dispatch_transmit(action="msgraph_reply", reply=<the claimed send>)`. The door is still written clean (no `job_notes`, no `reply_binding`), and the send reconciler keeps working.
- Missing: there is no ending for "the client is asked past the cost cap" (map.md:54), given one reply per request and the asks-nothing rule. Add a closing reason `asked_firm`, with the answer opening a `follows` record.

**9. File door and driver: the record stays single-writer, but the driver can double-file.**

- **The double-file window**: the connector files in two halves (`handover_settle.py:28-30`). A crash after the first half leaves a `claimed` row with no file id, and "read back by hash first" (HC:139) has nothing to read by, since `ports.py:34` needs a file id. Fix: three phases, `claimed`, `begun(file_id)`, `done`. The id is written through a broker verb before any bytes move, and re-entry reads back that id.
- **Memory**: `add_file(..., bytes)` (AM:37) holds whole files in memory on a 1-2 GB seat, and removes today's direct upload for large files. Fix: take a path and stream it; keep direct upload.
- **Gateway dependency**: root's connector settings come from the running gateway's environment (`runners/jobs/jobs/handover_seat.py:99-115`). A gateway restart would count as filing tries. Fix: read settings from the seat's config.
- **Release drain**: the driver must register with it (`seat_calls.py:287`).

**10. The wake depends on a third machine, and its failure is the `not_taken` ending.**

- Evidence: HC:256; smd-ops holds the Fly tokens (`ops-machine/bin/ops-finisher-tick:102-107, 147`).
- Right design if nothing is precious: the seat wakes the workspace itself. The driver, on `offered`, calls one private address on the workspace app that Fly starts on demand. This needs a small always-defined service on the workspace Machine with auto-start, and the seat able to reach that app's private address. No Fly token goes on the seat.
- Keep `ops-control-wake` on smd-ops as the second path. With fault 1, a failed wake delays and never drops.

**11. The second root process, and where the store lives.**

- **Is a plain Python driver safe?** Yes under the one-shot rule: the harm there is a second plugin set and the startup watchdog (`operator/CLAUDE.md:69-95`), and a plain process is neither.
- **But do not add a process.** Each extra interpreter cost 55-67 MB on a 1 GB seat where the gateway holds about 400 MB (`hermes-smd-overlay/root_pollers/__init__.py:5-9`). Run the driver as one more loop in `root_pollers` (`__main__.py:61-67`), which already has restart, exit 130 on stop, and is not slated for removal.
- **It must not import**: hermes or any plugin; the trust plugin; any model client; `jobs.*`; `workspace_broker` internals (it speaks over the socket only).
- **Store**: `/opt/data/control/` (AM:59-60) sits under a tree the agent user owns (`templates/entrypoint-lanes.sh`, the jobs-volume note). The store and the blob spool hold records and client documents waiting to be filed. They must be root- or broker-owned, left out of the entrypoint's ownership sweep, and bound like the audit ledger.

**12. One open record per conversation: remaining faults.**

- **Intake runs once** (HC:182): a plain question sent into a thread with a 12-hour chronology attaches, forces `new_mail` on a finished result and waits hours. Fix: run Intake on every listed email; a `question` gets its own record and Operator turn (the index change in fault 4 allows this).
- **Forwarded thread**: it keeps or changes its conversation by subject, so `follows` can point at an unrelated request and "same folder as" (HC:267) files into the wrong folder. Fix: resolve `same_as` only when the prior file is on the same matter.
- **No way to settle the matter**: today's `handover_matter` (`handover_settle.py:144`) has no message in HC:92-98, and with no Operator turn nothing sets `matter_id`. "A matter the record's emails do not settle" (HC:249) has no home. Fix: a `matter` message, resolved through the connector on the seat.

**13. Races.**

- **Take replay** is keyed on `(request_id, pass_n, taker)` (HC:95) with `taker` undefined. Two workspace ticks (the cron and a resumed lead) can each be given the token, and both work. Fix: the taker is the workspace's machine id plus the saved `pass.json` nonce; one token per pass.
- **`result` and its blobs**: blobs are "pruned at two hours" (HC:258), but an accepted result can wait on filing retries longer than that. Fix: prune only at close.
- **Listing while a take is in flight**: safe as designed (one `BEGIN IMMEDIATE`), provided the take's answer returns the `mail_seq` it read.

**14. Typed-in values and second homes.**

- OPERATOR_ANSWER_S and WORK_S restate `NO_REPLY_AFTER` and `REQUEST_DEADLINE` (HC:120, 124; `handover.py:155`) for the whole overlap. Pin each pair with one test until retirement.
- "A records request stays operator" (HC:184) is a lane name typed into Intake; read it from the contract (fault 7).
- `note_identifiers._SSN_RE` is a private import from a module on the old route; move it to `control/`.
- TICK_S (AM:45) sits outside `limits.py`.
- New counters: `pass_n`, the refusal count, and "the agreed number of real requests" before deletion (HC:274). The last is a tally with no home; make it a list of request ids in the seat's proofs file.
- The `requests` page is a new read surface; keep it to what the Hourly Watch reads.

**15. What the Proof Bench cannot exercise in-process.**

- The driver and broker split: bench collapses it to one `advance()` (HC:243), so the crash windows in fault 9 never run. Add a seam test: the real `control_verbs` on a scratch store, a fake Practice, and a kill at every step.
- Also untested there: the ssh transport and restart waits; the broker's caller checks (the forged listing, HC:245); two processes on one SQLite file; the poller's hold, seen and cursor behaviour; the Sent Items settle of an `unknown` reply; how Graph assigns conversations to forwards; the two-half upload and version conflicts; wake and idle-stop; seat downtime against the limits (fault 2); the switch with old rows present; seat-image and workspace version skew.

**Could not verify**

- No seat, workspace or mailbox was read; everything is from the repository.
- Whether the broker user can hold the gate's signing secret or construct the connector.
- How the connector locks its token rotation when a third process uses it.
- Whether a client seat can reach its workspace app's private address (fault 10 rests on this).
- Whether staging and the `verify` check are on for the client seat today beyond what `workspaces.json` shows.
- Where the Intake reasoning call runs on the seat and on whose key; neither document says.
- `reply_binding.py`, `whole_email.py`, both `smd_owed.py` files, `handover_finish.py`, `daemon.py` and `ops-monitor` were searched, not read in full.
- The 6:13 PM defect itself: I worked from the description given to me, not from its records.
