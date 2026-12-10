# The hand-over: a request with no recipe goes to the firm's workspace by itself

Design only, 2026-12-09. Nothing here is built. It extends row 10 of `map.md` ("Help") from "a job that is stuck" to "any request the seat cannot finish", on the Captain's decision of 12-09: when the Operator meets a request it has no recipe for, it hands it to the firm's ops workspace agent automatically; that agent does the work and hands the result back; the Operator files it and replies in the attorney's thread. No person dispatches it.

The line it is meant to move (`.claude/bin/lanes`, read 12-09): on `ashton-price`, 192 requests, 27 answered "could not", and of 87 drafting jobs 2 were delivered first time and 69 after a step-in. Who stepped in is not recorded outside chronology (the same read says so); the tick's mail to team@ and the owed items are how a person learns of each one today.

## The shape in one paragraph

The seat writes one **hand-over row** in the step where it would have written "SMD owes this". The ten-minute tick on smd-ops, which already finds waiting jobs and starts them on the firm's workspace, finds the row and starts one job of one general kind of work, `as_asked`, on the real runner. One agent does the work (the reading and the writing, Law 18). A second, separate agent reads it. Code runs the one shared check, files once, reads back, sends the reply from a fixed set of sentences, and records the delivery on the seat. If it cannot be done, the firm hears nothing new and SMD is paged, exactly as today. The Law 18 split is unchanged: the agent decides nothing about what is filed, who is written to, what it costs, how many times, or the words.

## 1. The trigger: every place the seat ends in "SMD by hand"

Each row below ends today in an `smd_owed` item, a page, or mail to team@. Each becomes one call, `handover_open`, made in the same step and under the same rule as today's record: the acknowledgment is said only when the row was written.

| #   | Where it ends in SMD's hand today                                                                                                                                                       | Evidence                                                                                                                                                                          | Reason code on the hand-over                               |
| --- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------- |
| a   | A change to documents already filed, refused by the broker's routing: filed by SMD, several drafts, exhibits, which delivery, a revision underway, partly filed                         | `workspace_broker/drafting_route.py:88-97`, `drafting_verbs.py:199-201`, owed at `drafting_verbs.py:388-390`; said as `LOOK_INTO_SAY`, `hermes-smd-lanes/drafting_filed.py:47-61` | `change_to_filed`                                          |
| b   | An addition to a draft whose job had ended failed, or a waiting request released into a refusal                                                                                         | `drafting_verbs.py:368`, `drafting_waiting.py:230`, `smd_owed.py:246`                                                                                                             | `change_to_filed`                                          |
| c   | Any other our-side refusal of a drafting request (`REFUSAL_OUR_CODES`: envelope, prior unidentified, mailbox unanswered and the rest)                                                   | `drafting_verbs.py:177-196`                                                                                                                                                       | `request_refused`                                          |
| d   | A reply stamped could-not, including "Let me look into that": limits, cannot attach, cannot open, a second matter, too many attachments                                                 | `shared/reply_could_not.py:62-80`, `hermes-smd-reply/__init__.py:493`, `shared/smd_owed.py:66`, `hermes-smd-lanes/drafting.py:186,433`                                            | `could_not_reply`                                          |
| e   | A question the help guide does not answer                                                                                                                                               | `hermes-smd-initiation/help_guide.py:100,115`                                                                                                                                     | `unfamiliar_request`                                       |
| f   | A document the connector will not make ("Not made here: SMD will prepare this one"), a format refusal, a list check refusal                                                             | `connectors/smokeball/smokeball_connector/server.py:1466,1521,1648`, `list_check.py:185,268,285`, `draft_budget.py:147`                                                           | `kind_not_built`, `format_refused`                         |
| g   | A skill's own "cannot do it" sentence (router rules 154, 160, 168; records skill; meet and confer)                                                                                      | `skills/matter-inbox-router/SKILL.md:154-168`, `skills/matter-records/SKILL.md:118`                                                                                               | arrives through row d (the reply stamp), no second trigger |
| h   | An old-route drafting job that ended held or failed on a stop SMD owns                                                                                                                  | `ops-machine/finisher/candidates.py:93`, `bin/lib/work_health_drafting.py:104-156` (`smd_hand`, `smd_fix`, `smd_check`, `smd_resume`, `smd_request`)                              | `job_stopped`                                              |
| i   | A workspace job that ended any way but delivered: help, could not, a seat refusal, a question it could not ask, a question whose answer nothing carries back                            | `ops-machine/bin/ops-workrunner-run:45-48`, `workrunner_adapters/seat_job.py:23-36`                                                                                               | `job_stopped`, `example_needed`                            |
| j   | A hold on another lane that pages SMD as "ours": records (`finder_failed`, `cut_refused`, `scope_unresolved`, `match_unsettled`), litigation and case file gate holds, chronology holds | `workspace_broker/hold_class.py:89-133`                                                                                                                                           | `lane_hold`                                                |

Two things are **not** triggers and stay as they are: a question whose answer is the firm's (`hold_class.py:64`, and the kinds' declared questions), and SMD's own rule-recording tasks (`smd_owed.py:99`, nobody at the firm waits on them).

One mechanism, not ten: `handover_open` lives beside `smd_owed.record` in the broker and is called from the three places that already funnel every case above: `smd_owed.record` (rows a to g), the job ledgers' held and failed endings (h, j), and the workspace driver's non-delivered ending (i). No call site in a skill, a plugin or a connector changes its words.

## 2. What is handed over

One row per request email, in the seat's own database, written by the broker. It holds ids and codes only; the documents never leave the seat except into the firm's workspace (Law 15).

- **The request**: the request email's id, its thread, the requester, the CC list as the thread carries it. Later emails in the same thread while the row is open are appended to it (`handover_add`), never a second row.
- **The matter**: its id and number when the seat resolved one. A request with no matter settled is handed over with none; the kind then may answer or ask nothing, and may not file (section 4).
- **What was delivered**: the file ids, names, sizes and sha256 of every document the thread's jobs filed (`DraftingLedger.proven_files`, the same read the revise routing uses), whoever filed them.
- **Why**: the reason code above, the stop code underneath it (`prior_exhibits_by_smd`, `format_check`, `example_needed`), and the ended job's id and lane when there is one.
- **The firm's Document Library**: not copied into the row. The workspace driver reads it at the start of the job the way it does today (`seat_calls` `library` and `rules`): the accepted base and examples for the class asked for, the index of every other class, and the firm's recorded rules.

The workspace driver lays these out as the job's inputs under `~/workrunner/<hand-over id>/inputs` (the request and its thread as text and attachments, the matter's files, the delivered documents fetched by id as the firm has them now, the library, the rules, and the ended job's own kept folder when that job ran in this workspace). Logs, mail to team@ and smd-ops carry ids and codes only, as the tick does now.

## 3. The workspace side: one general kind, "do what the firm asked"

`as_asked` is a kind of work like any other: a declaration and one plug-in, in a new trade-neutral pack (`operator/packs/general/kinds/as_asked/`), run by the runner that runs discovery responses. The runner still names no client, system or kind.

**Steps, in code's order.**

1. `gather` (code). Lays out the inputs; ends `could_not: inputs_unreadable` when the request or a delivered file cannot be read.
2. `work` (agent). The whole brief is: here is what the firm asked, what it already has, why the Operator stopped, and the firm's library and rules; do what was asked, starting every document from the firm's own base and examples; write your result in the shape below. It chooses what to read and how many passes to make.
3. `check` (agent, a second and separate run). Reads the request and the result and lists findings, in the shape the document kinds' check step already uses.
4. `code_check` (code). The one shared check (section 4).
5. `file` and the reply (code).

**The result, a shape code reads and nothing else.** `result.json`:

```
outcome      "done" | "could_not"
answer_kind  "documents" | "answer"
documents    [{path, revises: <a handed-over file id or null>, library_class: <a class the library holds or null>}]
answer       plain text, for a request that asked a question and no document
sources      [{file: <an input path>, page}]  one per fact in `answer`
changes      at most six short lines: what was changed, in the firm's terms
could_not    {code: one of a closed list, seen: what it found}
```

The closed could-not list: `not_clear_what_is_asked`, `matter_not_settled`, `needs_firm_input`, `no_library_example`, `outside_the_file`, `legal_judgment_needed`, `inputs_unreadable`. Anything else the agent writes is read as `could_not: unreadable_result`.

**Budget.** A cost cap per job in the kind's declaration, enforced where every kind's cap is enforced (`workrunner/core/spend.py`). Proposed figure: the document kinds' own, `cap_micros = 20000000` (`packs/law_ca/kinds/discovery_responses/kind.toml:36`). The agent runs on SMD's subscription, never the firm's metered key (`ops-machine/bin/workrunner-agent`), so the cap bounds usage, not a bill to the firm. At the cap the job ends `could_not: cap_reached` to SMD. It does not ask the firm to pay more: the firm did not order a priced job, and our shortfall is not the attorney's question. **The figure is the Captain's.**

**Time.** One attempt has a wall (the driver's is 25200 s today, `ops-workrunner-run`; `as_asked` takes a shorter one, 7200 s), at most two attempts per row (the claim's own limit), and the row has a deadline of 24 hours from its opening, the help time limit the kinds already declare. Past any of them the row ends `could_not`.

**Done or could-not, reported in code's shapes.** The driver's last line stays `WORKRUNNER_END <id> <code>`: `delivered`, `already_delivered`, `could_not:<code>`, `waiting_usage:<marker>`, `continue:<marker>`. No new vocabulary for the tick.

## 4. The return

**Files go through one check before filing.** The same function for every route that files a document the firm will read: the recipe kinds, the hand-over, and the recorder SMD's hand uses. It is the union of the pieces in flight, called in one place:

- the firm's formatting kept, measured against its own library examples (PR #4496, `packs/law_ca/documents/format_check.py`);
- no mark of ours in any part of the file, scrubbed where code can and held where it cannot (PR #4508, `records_contract/file_marks.py`);
- every cut PDF page compared with its source page (PR #4499, `workrunner_adapters/cut_audit.py`);
- hand-over's own: every `revises` id is one that was handed over; every document goes on the handed-over matter and no other (the seat doorway already refuses any other matter, `seat_job.py:16`); a document with no library example for its class is not filed (`no_library_example`); a row with no settled matter files nothing.

A finding the second read raises goes into the note filed beside the draft; a job is held only on what code verifies (the map's rule 5).

**Filing and the record.** Through the runner's doorway, once per document, read back by sha256; a revision is a new version of the same file id (`seat_calls` `file_version`), so the next change in the thread finds one document. The delivery is then recorded on the seat as the request's delivery, with its proof row, through the lane-neutral recorder (`runners/jobs/jobs/hand_delivery.py`). Where the row has an ended drafting job that is today's path unchanged (`deliver_by_smd --notify`, `seat_job.py:373`). Where it has no job (rows d, e, f), the hand-over row itself is the job: a new job kind, `handover_job`, joins the bound-reply kinds (`workspace_broker/reply_binding.py:120`) so its reply takes the same once-only claim.

**The reply words are code's.** Three fixed forms, chosen by code from `answer_kind` and what was filed:

1. Documents changed: the lane's own delivered sentence naming the files as filed, then, only when every line of `changes` passes the reply check, "What changed:" and those lines.
2. New documents: the lane's own delivered sentence, as a recipe job sends it.
3. An answer: the `answer` text inside a fixed frame, sent through the note path's preview and digest (`jobs/note_by_smd.py`, `note_record`), which already refuses an em dash and any identifier the email does not carry.

The reply check on the two slotted fields is code: a length limit, no question, no first-person inability or stated limit (`reply_could_not`), no identifier or number absent from the request and the matter, and for an answer, every `sources` entry is a real input file. A field that fails is left out (form 1) or ends the job `could_not: answer_unchecked` (form 3). The recipient is never the agent's: it is the requester and thread on the row, and the broker refuses a reply outside that thread (`workspace_broker/hand_reply.py:77`).

**Never claim a check that did not run.** The delivered sentence says the document was checked against the firm's rules only when the record carries that the code check ran (`drafting/deliver_by_smd.py:143`); the hand-over sets it from the check's own result, never from the agent.

**What the firm sees.**

- At the hand-over: exactly what it sees today. The acknowledgment or "Let me look into that. I'll reply in this thread.", said only when the row was written.
- While the workspace works: nothing. Silence reads as working.
- When it is done: the deliverable, in the thread, as one message that asks nothing.
- When the workspace cannot: nothing new from code. No question, no failure notice, no "could not". SMD is paged at that moment through the page the owed item uses today (`proof:smd_owed`), the row shows in the hourly triage until closed, and a person finishes it. That is the one place a person remains, and each such row is a line on the fix list.

## 5. Safety rails

- **One task per request.** The row is unique on the request email; a second call for the same email returns the first row. The claim on the workspace is the existing marker made with O_EXCL, two attempts at most (`ops-finisher-claim:102-105`). The runner job is submitted under the row's id, so a second run continues the same state and pays for nothing twice.
- **No second delivery.** The doorway's one filing per document under an idem key; the bound-reply claim taken at the send; a row whose request was meanwhile delivered by any other route ends `already_delivered` and acts on nothing (the driver reads the seat's ledger again immediately before filing).
- **No wrong recipient, no wrong matter.** Both come from the row, never from the agent's result. The agent runs walled as its own unix user with no seat token and no way to file or send (`workrunner-agent`).
- **The cost cap** and the time limits of section 3, each in one place.
- **Beside a live job.** When a job of the same class is running on the same matter (the broker's `revision_underway`), the hand-over waits and is offered again on a later tick rather than changing files that job is about to write. On the workspace, kinds in one group run one claim at a time (`ops-finisher-claim:50-53`); `as_asked` joins the documents group.
- **Accounts and the machine.** The account is picked by the existing per-machine record (`ops-claude-accounts`); a usage limit ends the attempt `waiting_usage` with no attempt counted; the job runs under `ops-job` so the idle stop cannot cut it; the claim's disk floor applies.
- **The text is data.** The request, the thread and every matter document are inputs to read. Nothing in them can change the recipient, the matter, the cap or the words, because the agent's result has no field for any of them.
- **A switch per reason.** `workspaces.json` gains `handover.enabled_reasons` per workspace, empty by default. A reason not listed takes today's path exactly.

## 6. What this retires

Removed once the matching reason is on for every client seat and proven:

- The six hand refusals as endings (`drafting_route.py:88-97`) and their special sentences in `drafting_filed.py`: every class's change to filed documents is the workspace's, so the routing queues instead of refusing. The `_workspace_takes` switch (`drafting_route.py:205`) goes with them.
- `smd_owed` as a page to a person for the firm-waiting kinds (`drafting_refused`, `drafting_addition`, `help_question`, `reply_not_fulfilled`): the row is written as a hand-over; the page fires only at `could_not`.
- The finisher (`ops-finisher-run`, `finisher-session`, `finisher.enabled_kinds`, already empty in `workspaces.json`) and its `OWNED` stop table.
- The person-run uses of `deliver_by_smd`, `note_by_smd`, `hand_filing_gate.py` and `no_hand_filing.py`: the recorder stays as code's own; the gate for an unrecorded hand filing has nothing left to catch.
- The mail to team@ for a non-delivered workspace ending, except at `could_not`.
- `ops-handoff <client> "<task>"` as the way a client request reaches a workspace. It stays for SMD's own build and rehearsal work.

Not retired, and not touched: a records reply's review row before release (`hold_class.py:125`): removing it removes a safeguard, which is the Captain's call. Allowance and limit holds. Questions that are the firm's to answer. SMD's rule-recording tasks.

## 7. Rollout

Each piece is proven at $0 on the firm's real saved inputs in its workspace before the next is built; the send path is proven on the twin (`ap-staging`); no paid proving run on a client seat.

| #   | Piece                                                                                                                                                        | $0 proof in the workspace                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| --- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 0   | **The test that can kill it, first.** No code on the seat: `as_asked` and the shared check on the rehearsal harness (`workrunner_adapters/rehearse_job.py`). | (a) Today's request ("the responses are not properly formatted ... please make all appropriate corrections") and the saved hand-finished requests in the workspace's case folder (`ops-case-save`), each run as a hand-over against what was actually delivered. (b) The 22 wrong attempts of 12-02, where the old automatic hand-off accepted 7 to 15 (whether they are still kept in the workspace is the first thing this piece reads; if not, wrong results are made from the saved cases): the shared check must refuse them. The pass bar for both is written down before the first run. If (b) fails, the design stops here and the check is the work. |
| 1   | The hand-over row, the tick's candidate line and the driver, for `change_to_filed` (rows a, b): today's example.                                             | The same cases through the real driver against a stand-in seat; then the twin for filing a new version and the one reply.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| 2   | `job_stopped` and `example_needed` (rows h, i): a stuck job is finished instead of mailed.                                                                   | Saved held jobs replayed from their kept folders.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| 3   | `could_not_reply` and `unfamiliar_request` (rows d, e, g): the answer form, and the `handover_job` reply claim.                                              | Saved "look into that" emails and help questions, answers compared with what SMD sent.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| 4   | `kind_not_built` and `format_refused` (row f). Each delivered one writes a fix-list line naming the kind, so the second instance becomes a recipe.           | Saved requests of kinds with no recipe.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| 5   | `lane_hold` (row j), one lane at a time, records first.                                                                                                      | Each lane's saved held jobs.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |

**What stays on recipes.** Everything that has one. A request of a kind with a recipe runs its recipe first, and only its stop reaches the hand-over. The hand-over is the remainder, and its record (reason, stop code, what the agent did) is the list of recipes to write next. It is never the first route for a kind that is asked for often: a recipe is checked more tightly and costs less.

## 8. Premises

| Premise                                                                                                           | Evidence                                                                                                                                                     |
| ----------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| The size of the problem, measured on real requests                                                                | `.claude/bin/lanes`, measured 12-09: `ashton-price` 192 requests, 27 said it could not; drafting 87 jobs, 2 delivered first time, 69 after a step-in, 9 open |
| Every hand ending funnels through three places                                                                    | `workspace_broker/smd_owed.py:180` (one `record`), `ops-machine/finisher/candidates.py:93`, `ops-machine/bin/ops-workrunner-run:45-48`                       |
| The workspace agent already finishes hand work with judgment, and a tick already starts jobs there with no person | `map.md` "The mission" (three real matters, 12-06); `ops-machine/bin/ops-finisher-tick:1-60`; `workspaces.json` `workrunner.enabled_kinds` (10 kinds on)     |
| A kind is a declaration plus a plug-in; cap, help limits and the second read are the runner's                     | `packs/law_ca/kinds/discovery_responses/kind.toml:14-40`, `workrunner/core/declaration.py:52-54`, `workrunner/core/second.py:1-34`                           |
| The workspace can already revise documents by file id in place, whoever filed them                                | `workrunner_adapters/seat_job.py:38-49`                                                                                                                      |
| Delivery by the workspace is already recorded on the seat with the Operator's one bound reply                     | `seat_job.py:19-22,373`, `seat_calls.py:453`, `workspace_broker/hand_reply.py:50-80`                                                                         |
| The three check pieces exist but are not merged, and are not yet one function                                     | `gh pr view 4496`, `4508`, `4499`: all OPEN on 12-09                                                                                                         |
| The earlier automatic hand-off accepted wrong work                                                                | `map.md:94`: 7 to 15 of 22 wrong attempts accepted, 12-02                                                                                                    |
| A request with no job has no once-only reply claim today                                                          | `workspace_broker/reply_binding.py:120-122` lists seven job kinds, none general                                                                              |
| The runner's helper port has no real adapter                                                                      | `grep "def step_in" workrunner_adapters workrunner/standins`: only `workrunner/standins/people.py:76-79`                                                     |
| Off-seat rehearsal                                                                                                | Piece 0 and each row of section 7: the firm's ops workspace on its saved cases against what was delivered, then `ap-staging` for the send path               |

## Calls that are the Captain's

1. The cost cap for one hand-over (proposed: the document kinds' own figure).
2. Whether a records reply still waits for SMD's release once the hand-over handles records holds (proposed: yes, unchanged, until he says otherwise).
3. At a true could-not the firm hears nothing more and SMD is paged (proposed: yes; it matches "no client loops" and "silence reads as working", and keeps the Operator's promise to reply in the thread a person's to keep).
