# Intake: design

**Recommendation:** code sorts on structural facts first, then one bounded Reasoner read decides only what structure cannot, namely "question, act on the file, work, or nothing asked" for a new firm email with no open record. `work` is never forwarded to the seat's model. This fits the Coordinator's seam as written in `docs/plans/job-runner/control/hand-off-coordinator.md` section 5 (`decide(email_facts, reasoner) -> Verdict{operator | workspace | none}`), with two differences flagged in section 5 below.

## 1. Who reads or writes "handed over / may the seat act" today

**Switch readers**

- `workspace_broker/handover.py:218,223,284`
- `job_intake.py:181,238`
- `drafting_unlisted.py:53,126`
- `seat_note.py:105,239`
- overlay `shared/lane_proofs.py:191` (a second parser), used at `hermes-smd-lanes/drafting.py:541,705` and `demand.py:265`

**Writers of the hand-over row (`smd_owed`, `taker=workspace`)**

- `job_intake.py:214,327-340`
- `handover.py:365-411,457`
- `seat_note.py:91`
- `handover_settle.py:191`
- `handover_return.py:300`
- the no-reply alarm (`shared/request_cards.py:1045`, `no_reply_handover`)
- the read bound (`whole_email.py:378`)

**Readers of the row**

- `handover.held_for` (`handover.py:297`, `smd_owed.py:288`)
- `job_intake._holds` (`:311`)
- `handover_return.py:224-451`
- `handed_cards.py:90`
- `bin/lib/work_health_owed.py:296`
- `msgraph_held.dealt_with` (`:250`)

**The seat's in-turn state, memory only**

- `whole_email._EMAILS` (`:143`) is lost on restart; the module says so at `:59`.
- `answered_messages` is read at reply plugin `:2221,2284,2398` and `turn_over.py:47`.

**Enforcement**

- Only the reply plugin's hook (`hermes-smd-reply/__init__.py:909-923`) knows about a hand-over.
- The broker's `reply_unless_bound` (`transmit_verbs.py:489`) and `thread_answered.since_request` cover late replies.
- Prose carries the rest: `whole_email.INSTRUCTION` (`:98`) and `demand.py:90`.

### One shape traced: a firm email asking for a document

1. **Poller.** `msgraph_poller.py:480` `poll_once` leads to `:676` `_handle_message`. Decisions there:
   - seen (`:687`);
   - own-mailbox echo (`:691`);
   - already answered or with a job (`:699-709`, `msgraph_held.py:250`);
   - forward (`:711`, `:724`); a non-2xx holds the cursor (`:749`).
2. **Router plugin.** `hermes-smd-webhook-router/__init__.py:797` `_dispatch`:
   - the route comes from `customer.yaml:1242` (`:881`);
   - verify (`:912`), daily limit (`:934`), sender authentication (`:981`);
   - roster and admin (`:1005-1007`); fence if not rostered (`:1046`);
   - the reply lock (`:1072`);
   - request index (`:1164`, `recovered.py:57`).
3. **The model turn** loads `matter-inbox-router/SKILL.md`. It classifies (`:104`), resolves the matter, and picks `drafting_job_submit` (table row `:76`, procedure `:118`, shortcut `:105`). This is the decision.
4. **Lane tool.** `hermes-smd-lanes/drafting.py:539-545`.
5. **Broker.**
   - `verbs.py:297` wraps the submit in `job_intake.straight_to_workspace` (`:350`).
   - `_passes` (`:176`) lets the lane's safeguards run.
   - `drafting_ledger.py:578` `at_create` rolls back and raises `Handed` (`job_intake.py:105-114`), caught at `:362`.
   - `hand` (`:184`) tries `attach` (`:259`, same lane, matter, class and thread, unclaimed only), else `smd_owed.record` (`:214`, `smd_owed.py:243`).
   - The answer is `handed_answer` (`:233`).
6. **Back on the seat.** `demand.py:78,60-76` calls `whole_email.note_handed` (`:160`); the tool says `say: none` plus prose.
7. **Rest of the turn.** `whole_email.refusal` (`:271`) refuses only a reply to the sender, code, and reads past 25.
   - "Never refused: a write of any class" (`:31-36`).
   - So `render_docx_draft` stays callable: it is `INTERNAL_WRITE` at `action_classes.py:812`, and `connectors/smokeball/smokeball_connector/server.py:1577` has no hand-over check (grep found none).
8. **Workspace.** `ops-finisher-tick` runs every 2 minutes (`ops-machine/crontab:25`); `ops-monitor` every 5 (`crontab-workspace:17`).

## 2. Measured (counts only; the client seat, 14 days, read 2026-12-23)

`.claude/bin/requests --since 14d` gave 104 cards under 74 keys. I removed 20 scheduled negotiation cards and 11 keys that hold only later replies, leaving **43 person-opened requests**.

| Outcome                                                                                                         | Count | Share |
| --------------------------------------------------------------------------------------------------------------- | ----- | ----- |
| Seat answered, no job, no "could not" stamp                                                                     | 6     | 14%   |
| Seat sent a "looking into it" line, no job                                                                      | 12    | 28%   |
| Seat reply plus a seat job (11 drafting and 1 demand as the pre-12-15 route, 3 with the "looking into it" line) | 15    | 35%   |
| `handed` card (the card kind appears only from 12-23)                                                           | 6     | 14%   |
| No reply                                                                                                        | 4     | 9%    |

- `.claude/bin/lanes --since 14d` agrees: 62 requests including scheduled, 18 answered with no job (the 6 plus the 12), 17 said it could not.
- **About 1 in 7 is truly finished by the seat alone.** At least 5 in 7 were work or became work.
- The 6 plain answers took 0 to 2 minutes (median 1) and 1 to 4 tool calls. They may include thank-you acknowledgements and file acts; I could not tell without client text.

**Time**

- The routing turn before a hand: 0, 0, 0, 2, 2 and 28 minutes.
- Workspace pickup: 0 to 7 minutes before a lead starts (the 2 and 5 minute ticks).
- Handed to done: 40, 54, 64 and 143 minutes (n=4, all document work).
- No plain question has ever been timed on the workspace.

**Why not candidate 1 (the seat's model never turns on firm mail)**

- It turns a 1-minute answer into a wait of pickup plus a lead, for 14% of requests.
- The workspace has no tool for acts on the file (`whole_email.py:31-34`; `row_tools.py` has none). Email filing, folder moves, invoice and post intake, form letters and list acknowledgements would fail there.

**Why not candidate 2 alone**

- Structure cannot tell a plain question from work: both are a rostered sender, a new thread and no file. It collapses to candidate 1 or to today.

**Scheduled work and the administrators' chat**

- Neither is mail. Neither passes the poller, and neither has a turn email (`inbound.turn_session`, `inbound.py:1000`: "a cron session is never an email's").
- Under any candidate they are untouched, provided the gate keys on the turn's email.

## 3. The decision procedure

Order matters: the first match wins. All firm facts come from `customer.yaml` (`scope.inbound_allow_from`, `scope.admins`, `customer_config.OPS_REPLY_DOMAINS`).

| #   | Input facts (code)                                                                                                       | Class                                              | Holder                                 | Model turn on the seat                   |
| --- | ------------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------- | -------------------------------------- | ---------------------------------------- |
| 1   | From the Operator's own mailbox                                                                                          | (echo, as `:691`)                                  | none                                   | no                                       |
| 2   | Automated (rules below)                                                                                                  | `automated`, closed `not_a_request`                | none                                   | no                                       |
| 3   | Sender unauthenticated or not on the roster                                                                              | `outside`, route `none`                            | Operator, old router                   | yes, fenced as today                     |
| 4   | SMD address on the seat's admins                                                                                         | `smd`, route `none`                                | Operator, today's SMD paths            | as today                                 |
| 5   | The conversation has an open record                                                                                      | `attach`                                           | whoever holds it                       | no new turn; the Coordinator delivers it |
| 6   | Answers something the Operator asked in this thread (pending-act tag, rule read-back, send-as approval, numbered digest) | `answer_to_operator`, route `none`                 | Operator, existing code handlers       | yes                                      |
| 7   | Rostered, no open record, own words empty, carries a file                                                                | `seat_act`                                         | Operator                               | yes                                      |
| 8   | Rostered, no open record, has own words: one Reasoner read                                                               | `question` / `seat_act` / `work` / `nothing_asked` | Operator / Operator / workspace / none | yes / yes / no / no                      |

**The Reasoner read (row 8)**

- An `Ask` with `step="intake"`, `form="intake/1"` and one item.
- Material: the sender's own words (capped at 4,000 characters), the subject, attachment names, and whether the Operator wrote earlier in the thread. Quoted and forwarded text is labelled as data.
- No tools. Limit: one round, 20 seconds, a few cents.
- The answer is exactly `{"asks": "question|act|work|nothing", "act": "<slug or empty>"}`.
- Code validates `act` against the seat's enabled act skills from `customer.yaml`.
- `unreached`, `over_limit`, `malformed`, an unknown slug, or the Coordinator's INTAKE_S passing is `work`.

**Code overrides after the read**

- `nothing` stands only if every fact in `workspace_broker/nothing_asked.py` holds (the Operator already wrote in the thread, no file, no question mark, words readable) and the own words are under 200 characters. Otherwise it is `work`.
- `question` with a non-signature file or a forwarded message is `work`.
- The port is non-blocking, so Intake is two calls: `begin(facts) -> Verdict | Pending(ask)` and `finish(facts, answered) -> Verdict`. The Coordinator holds the handle.

**How the named shapes are classified**

- **Thank-you:** row 5 if a record is open (attached; the lead sees it, nothing is sent). Otherwise row 8 gives `nothing_asked`: no reply, no filing.
- **Auto-reply or bounce:** row 2. `Auto-Submitted` not `no`, `X-Auto-Response-Suppress`, `Precedence` bulk/list/junk, `List-Id`, an empty `Return-Path`, `multipart/report`, or a local part of `mailer-daemon` or `postmaster`.
  - On Graph this needs one header read through the Mail port. Today `auto_submitted` is never set on Graph (`msgraph_client.py:231-234`), so a rostered person's out-of-office is treated as a request.
  - A failed header read counts as not automated.
- **SMD's own mail:** row 4. Never the workspace, never a firm request.
- **Forward:** the forwarder is the sender. Only their own words initiate. No own words plus a file is row 7.
- **Second email minutes later:** row 5 by conversation id, else by the References chain to any email on an open record. It attaches even while the job runs; today a claimed row refuses it (`job_intake.py:261`).

**Cost to the client in reply time**

- Work: none, and usually faster. The routing turn of 0 to 28 minutes goes; the read should take seconds (unmeasured).
- A plain question read correctly: a few seconds more on a 1-minute answer.
- A plain question misread as work: about 1 minute becomes workspace time. That is at least the 0 to 7 minute pickup plus a lead, unmeasured for this shape.

**What the seat's model still does**

- Answers plain questions from the record, in one reply.
- Runs the one named act (file an email, move files, stage an invoice, split the post, fill a firm form, acknowledge a list).
- Handles outside mail and answers to its own questions on today's path.
- Runs scheduled routines and chat.
- It no longer classifies firm mail, chooses a lane, drafts, or decides a hand-over.

## 4. The gate

One new plugin, `hermes-smd-control`, with one `pre_tool_call`.

**Reading the record**

- It resolves the turn's email (`inbound.turn_session`, `SESSION_INBOUND_ORIGIN.turn_prompt_id`). No email means return at once: cron, wakes and chat.
- It reads that email's record state and Intake class from the Coordinator's store on disk. Read-only, no socket: a slow hook fails closed in Hermes (`whole_email.py:64`).
- Nothing is held in memory, so it survives restart. A resumed turn recovers its email through `recovered.resolver`.

**Verdict by state and class**

| Record                                                                  | Allowed                                                                                                                 |
| ----------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------- |
| Not `with_operator` (`offered`, `with_workspace`, `returned` and later) | Metadata reads only. Every write, draft, reply, code run and lane submit is refused.                                    |
| `with_operator`, `question`                                             | Reads and one reply through the reply door. No writes.                                                                  |
| `with_operator`, `seat_act`                                             | Reads, one reply, and internal writes of the act family.                                                                |
| Any email turn                                                          | Never the producers (`render_docx_draft`, `render_docx_template`, `add_workbook`, `smd_deliver_draft`) or a job submit. |
| `outside`, `smd`, `answer_to_operator`                                  | Today's trust rules, minus the producers.                                                                               |
| An email turn with no record, received after the switch instant         | Writes and replies refused (fail closed). Received before it: passes as legacy, counted.                                |

**One home for the allowance**

- `operator/control/seat_allowance.py` maps class to allowed `ActionClass`es and holds the producer set.
- A test places every `INTERNAL_WRITE` tool in `action_classes.py` in exactly one of "act" or "producer", so a new tool fails the build until placed.

**When the seat outgrows its class**

- The refused call shows at `post_tool_call` with `status: blocked`.
- An off-hook worker tells the Coordinator `outgrew(request)`, which moves `with_operator -> offered`.
- The gate then refuses the reply too, because it reads state on every call.

## 5. The seam with the Coordinator

**What Intake is**

- A pure function in `operator/control/intake/`. It takes `EmailFacts` plus the Reasoner, Mail and Clock ports.
- It has no broker and no store, so the Proof Bench drives it from `mail.json`.

**What it returns, when**

- Once per email, while the record is `listed`.
- `Verdict{route, intake_class, act, why, facts}`.
- The Coordinator writes it as the event `intake:<class>` with `facts_json`. Intake writes nothing itself.

**Two differences from the Coordinator's document, to reconcile**

1. **The class must be on the record.** The verdict needs `intake_class` and `act`, not only the route: the gate's allowance and the turn's skill pointer read them.
2. **One home for "the seat outgrew its class".** The document's guard in `verbs.py` turns a lane submit into a pass. I recommend the gate's signal instead, since the lane submits go at the switch. Pick one.

**One requirement on the Coordinator**

- The gateway uid must be able to read `holding(graph_id) -> state, pass_n, intake_class, act` without a socket.
- `runtime_read.py:156` says the audit ledger is broker-owned. So this is likely a small ids-only projection written at every transition.

## 6. Thin thread and files to create

**Slice**

1. Structural rows 1 to 5, a scripted Reasoner, and verdicts `work`, `question` and `nothing_asked`.
2. The gate in its two coarsest modes: not held means refuse; `question` means reads plus one reply.
3. Bench cases:
   - two emails, one record;
   - a follow-up while a job runs attaches;
   - a plain question stays with the Operator;
   - a thank-you closes with no reply and no filing.

**New files**

- `operator/control/intake/facts.py`, `sort.py`, `automated.py`, `read.py`, `decide.py`
- `operator/control/seat_allowance.py`
- `operator/control/tests/test_intake_sort.py`, `test_intake_read.py`, `test_seat_allowance.py`
- `operator/hermes-smd-overlay/plugins/hermes-smd-control/__init__.py` and `plugin.yaml` (gate, blocked-call signal, per-email skill pointer at `pre_llm_call`)
- `operator/hermes-smd-overlay/shared/control_holding.py` (the read-only reader)
- `operator/skills/seat-desk/SKILL.md` (about one page: answer from the record, or do the named act; nothing else)

## 7. Build order (two builders, disjoint files)

- **Builder A, `operator/control/intake/*`:** facts and sort, then automated, then read and decide with the scripted Reasoner, then bench cases, then the live Reasoner adapter and the header read on the Mail port.
- **Builder B, overlay:** `control_holding.py`, then the gate with the two coarse modes, then `seat_allowance.py` and its placement test, then the blocked-call signal, then `seat-desk` and the `pre_llm_call` pointer.
- They join on the fixed `Verdict` and `holding` shapes, agreed first.
- `seat_act` with a Reasoner-named act comes after the thin thread passes.

## 8. Risks, each as a concrete case

- **"Thanks, and please add the invoice" read as `nothing`:** the request is dropped silently. Guards: the code facts and the 200-character cap above, plus the Hourly Watch counting `nothing_asked` closes.
- **A rostered person's out-of-office with no headers readable:** it goes to the read, should come back `nothing` or `work`, and the Operator may reply to a robot. The header read failing must be counted.
- **An approved step from a date-prep brief ("yes on 1")** runs trial-binder skills today (`SKILL.md:109`). If those skills come off the seat, row 6 must send that step to the workspace as `work`.
- **"Build a list of documents in folder X"** uses `render_docx_draft` in a general turn today. It becomes `work`.
- **A work request typed in the administrators' chat:** no record, no Intake, and the submit tools are gone. Chat needs its own record before the switch, or the three submits must stay for non-email turns only.
- **Mail never forwarded never reaches `recovered.index_request` (`:1164`):** request cards, the no-reply alarm and `.claude/bin/requests` go blind to workspace-class mail unless the Coordinator's record feeds them.
- **`handover_options: whole_email` and reasons `request` / `no_reply` left on:** the read bound and the 30-minute alarm open `smd_owed` rows beside the record, a second home.
- **A gateway restart mid-turn on a `question`:** the gate holds because it reads disk. The turn's email must re-resolve; if it does not, the turn has no email and passes. A resumed session with a webhook origin and no resolved email should be refused.
- **The Reasoner down for an hour:** everything new becomes `work`. That is correct but slow, and should show as a count.
- **AgentMail seats:** they do not pass the poller's `forward_fn`. This design covers Graph seats only until the webhook gate calls the same listing.
- **A rostered sender who is also adverse on another matter:** the conflict halt is the old router's. A `question` turn under `seat-desk` must still carry that check, or such mail goes `none`.

## 9. When this arrives, the reader receives that (invented values)

1. **"Draft the mediation brief on 2291."** No seat turn. The record is `offered` within the poll. The firm hears nothing until the brief is filed and one reply arrives.
2. **Four minutes later, same thread: "Use the March MRI too."** It attaches to the same record. One filing, one reply.
3. **"What's the adjuster's phone on Okafor?"** The Operator answers in about a minute. The record closes `answered`.
4. **"Thanks, perfect."** in a thread whose record is closed. No reply, nothing filed, closed `nothing_asked`.
5. **"Automatic reply: out until Jan 4"** from a paralegal. Closed `not_a_request`, no turn.
6. **A forward with no words and one scanned PDF.** The Operator runs the one named intake act and replies once. `render_docx_draft` is refused if tried.
7. **"Can you look at whether we should supplement?"** read as `question`. The Operator's turn reaches for a producer and is refused. The record passes to the workspace, and the seat sends nothing.

## 10. Retired at the switch

**Replaced for firm mail**

- `matter-inbox-router` and its rubric (kept only for `outside` mail until that is rebuilt).

**Removed**

- The three job submits on email turns (`drafting_job_submit`, `demand_job_submit`, `medchron_job_submit`).
- `job_intake.py`'s `Handed`, `at_create`, `handing`, `routing`, `attach` and `straight_to_workspace`.
- `drafting_unlisted.py`.
- `shared/whole_email.py`, with the reply plugin's calls to it (`:890,923,2251,2321,2391`).
- `seat_note.py`'s open mark and answered marks.
- `lane_proofs.hands_over_requests`.
- `handover_options: whole_email` and reason `request`.
- `demand.handed` / `whole_handed`.
- `no_reply_handover` for email with a record.

**Skills off the seat's list**

- `document-drafter`, `demand-letter-drafter` and the request mode of `medical-chronology-maintainer`.
- The in-turn drafters: `meet-and-confer-drafter`, `separate-statement-assembler`, `discovery-response-staging`, `motion-package-assembler`, `minors-compromise-packet`, `trial-binder-assembler`.

**Hooks**

- The other ten plugins' hooks stay. They guard other things, and after the switch only the new gate knows ownership.

## Not verified

- **Which six skills you count** as the in-turn drafters: `settlement-statement-feeder` is a seventh candidate.
- **The other hooks:** I did not read their bodies for hand-over logic; this rests on grep. Note that `register_hook("pre_tool_call")` shows twelve registrations across nine plugins, not ten (one is the `hermes-smd-hook-probe`).
- **Store access:** whether the gateway uid can read the Coordinator's store, and whether `operator/control` is importable in the overlay image.
- **Skill loading:** whether a route with `skills: []` plus a `pre_llm_call` pointer loads one skill reliably on the pinned Hermes.
- **Graph headers:** whether `internetMessageHeaders` is readable per message on this tenant.
- **Row 6 stores:** the modules behind `answer_to_operator` (`pending_acts`, `rule_confirm`, `digest_reply_ref`, `staged_send`) were not read.
- **Before 12-23:** how many of the 12 "looking into it" requests ended at the workspace versus by hand. The rows live on the seat, which I did not connect to.
- **Reasoner latency.**
- **`ports.py`** did not exist when I looked. The `Ask` shape is from `checklist-supervisor-addendum.md` section 2.

### Critical Files for Implementation

- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/docs/plans/job-runner/control/hand-off-coordinator.md
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/hermes-smd-overlay/shared/msgraph_poller.py
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/hermes-smd-overlay/shared/whole_email.py
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/workspace_broker/job_intake.py
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/hermes-smd-overlay/shared/action_classes.py
