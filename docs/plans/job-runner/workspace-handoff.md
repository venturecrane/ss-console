# The hand-over: a request with no recipe goes to the firm's workspace by itself (v3)

Design only, 2026-12-09, revised the same day after critique. Nothing here is built. It extends row 10 of `map.md` ("Help") from "a job that is stuck" to "a request the seat cannot finish", on the Captain's decision of 12-09: when the Operator meets a request it has no recipe for, it hands it to the firm's ops workspace agent automatically; that agent does the work and hands the result back; the Operator files it and replies in the attorney's thread. No person dispatches it.

The line it is meant to move (`.claude/bin/lanes`, read 12-09): on `ashton-price`, 192 requests, 27 answered "could not"; of 87 drafting jobs, 2 delivered first time and 69 after a step-in.

## Changes from v1 and v2

1. The trigger is an allow-list of stop codes in code, shut by default. Entitlement, permission, allowance, leak, parity, gate, cut, read-back and cap stops never hand over (section 1).
2. The check blocks on content. Documents: a closed list of blocking findings that code acts on, and a revision is only what code can prove (the named file changed, nothing else in it). Answers: code finds every quoted fact on the cited page or the answer is not sent. (Corrected by the Captain 12-09: a checked answer needs no person's approval; see 15.) (section 4).
3. The seat owns the deadline and the page: a broker sweep over open rows, in hours. The switch is on the seat beside `lane_takers`. Open rows show in the hourly triage from the minute they open (sections 2 and 5).
4. The runner hold of #4500 is a dependency. `as_asked` is never a way around it (section 5).
5. Piece 0 has a written pass bar, a named scorer, reads what the 22 were wrong about first, uses real wrong results from job history only, and waits for #4496, #4508 and #4499 to merge (section 7).
6. A later email after the claim opens its own row, queued behind the first, and the route that owns it is stated (section 2).
7. The scheduled lanes and records are out of the trigger until each has a recipient and a reply form (section 1).
8. A documents group on the workspace: a hand-over waits while any recipe job is live or waiting on usage (section 5).
9. A could-not row is final for that email, and an `as_asked` ending never opens another hand-over, in code (section 5).
10. What the agent saw when it could not stays in the workspace; only the code leaves (section 3).
11. The shared check has a trade-neutral home, the wall is declared per kind, and the little that "kind not built" delivers without library examples is stated plainly (sections 3, 4 and 7).
12. (v3) A second code-proven revision mode, **conform format**, so the request that started this ("not properly formatted, please make all appropriate corrections") can be done: the existing proof refuses every formatting change (section 3).
13. (v3) The pattern lists of `revise/named.py` are not a gate. The agent decides what the attorney meant and which units change, with quotes from the email; code proves only those units moved, all or none (sections 3 and 4).
14. (v3) What share of today's SMD-owed endings this hands over is stated plainly, with what would have to be true to widen it (section 7).
15. (v3, the Captain's correction) The `note_by_smd` approval is not a safeguard on the Operator's answers. It belongs to the hand path only (SMD sending words it typed), which the hand-over replaces; the Operator's own answers already go to the firm with nobody reading them. A checked answer goes out the way those do, through the reply-once binding. No answer waits for a person, and that call is removed (section 4).

## The shape in one paragraph

Where the seat would have written "SMD owes this" for a stop on the allow-list, the broker marks that same record as a **hand-over row**. The ten-minute tick on smd-ops finds it and starts one job of one general kind of work, `as_asked`, on the firm's workspace, on the real runner. One agent does the work. A second, separate agent reads it. Code runs the one shared check, files once, reads back, sends a reply from fixed sentences and records the delivery on the seat. The seat keeps the clock: a row not delivered by its deadline is ended and paged by the broker, whatever the workspace is doing. The Law 18 split holds: the agent decides nothing about what is filed, who is written to, the cost, how many times, or the words.

## 1. The trigger: an allow-list, shut by default

One table in code, `workspace_broker/handover.py` `ADMITS`, maps `(source, stop code)` to a hand-over reason. A stop not in the table takes today's path exactly. A test fails the build when any admitted code matches a never-list word.

**Never handed over, by class** (each stays as it is today): entitlement and permission (`not_admin`, `class_not_enabled`, `lane_not_enabled`, `admins_unreadable`, `revise_of_root_only`, `cap_root_only`, `not_permitted`, `attorney_not_rostered`); allowance and caps (`allowance_spent`, `allowance_unauthored`, `limit`, `per_job_cap_usd`, `monthly_budget_usd`, `list_allowance`, `cap_reached`); leak, parity and gate (`leak_found`, `parity_hold`, `gate_refused`, `gate_held`, `review_held`, `matter_files_review`); cut (`cut_refused`); read-back and filing state (`readback_mismatch`, `readback_unproven`, `filing_refused`, `revision_partly_filed`, `effect_unknown`); a question that is the firm's (`hold_class.py:64`); SMD's own rule tasks (`smd_owed.py:100`); and machinery faults a rerun fixes (`envelope_invalid`, `mailbox_unanswered`, `unexpected`).

**Admitted.**

| #   | Where it ends in SMD's hand today                                                              | Evidence                                                                                                                                                                  | Admitted stop codes                                                                                                                                                                                     | Reason                             |
| --- | ---------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------- |
| a   | A change to documents already filed, refused by the broker's routing                           | `workspace_broker/drafting_route.py:88-97`, `drafting_verbs.py:199`, owed at `drafting_verbs.py:390`; said as `LOOK_INTO_SAY`, `hermes-smd-lanes/drafting_filed.py:50-61` | `prior_filed_by_smd`, `prior_several_drafts`, `prior_exhibits_by_smd`. `revision_underway` is admitted as a wait (section 5). `prior_which_delivery` is not: code cannot prove which delivery was meant | `change_to_filed`                  |
| b   | An addition to a draft whose job had ended failed                                              | `drafting_verbs.py:368`, `smd_owed.py:246`                                                                                                                                | `drafting_addition`                                                                                                                                                                                     | `change_to_filed`                  |
| c   | A reply stamped could-not: "Let me look into that", a stated limit, cannot attach, cannot open | `shared/reply_could_not.py:62-80`, `hermes-smd-reply/__init__.py:494`, `hermes-smd-lanes/drafting.py:186,433`                                                             | `looking_into`, `product_limit`, `cannot_attach`, `cannot_access`, `cannot_complete`. Skills' own "cannot" sentences arrive here (`skills/matter-inbox-router/SKILL.md:154-168`)                        | `could_not_reply`                  |
| d   | A question the help guide does not answer                                                      | `hermes-smd-initiation/help_guide.py:100,115`                                                                                                                             | `help_question`                                                                                                                                                                                         | `unfamiliar_request`               |
| e   | A document the connector will not make, or a format refusal                                    | `connectors/smokeball/smokeball_connector/server.py:1466,1521,1648`, `list_check.py:268`                                                                                  | `format_refused`, "not made here"                                                                                                                                                                       | `kind_not_built`, `format_refused` |
| f   | An old-route drafting job stopped as outside what the Operator drafts                          | `bin/lib/work_health_drafting.py:104-160` (`smd_hand`, `smd_request`)                                                                                                     | `served_prior_draft`, `served_amended`, `rule_uncoded`, `rule_unmet`, `revise_scope_unclear`, `revise_set_unsupported`, `revise_declaration`                                                            | `job_stopped`                      |
| g   | A workspace recipe job that ended asking for help or could not                                 | `ops-machine/bin/ops-workrunner-run:45-48`, `workrunner_adapters/seat_job.py:23-36`                                                                                       | the kinds' own declared stops marked `handover = true` in `kind.toml`; never a runner stop code, and never a job whose kind is `as_asked`                                                               | `job_stopped`                      |

**Out until each has a recipient and a reply form:** the scheduled lanes (litigation list, case file, negotiation: a scheduled run has no requester's thread) and records (every records reply waits in a review row and has no delivered form of its own, `hold_class.py:124`). v1's row j is removed.

No skill, plugin or connector changes its words. The acknowledgment is said only when the row was written, as today.

## 2. What is handed over, and who owns the row

The row is the seat's `smd_owed` record with three more columns (`taker`, `reason`, `deadline_at`), so one table holds everything SMD owes and the hourly triage lists a hand-over **from the minute it opens**, labelled as with the workspace (`bin/lib/work_health_owed.py`, the read with no lookback). It holds ids and codes only (Law 15).

- **The request**: the email's id, its thread, the requester, the thread's CC list.
- **The matter**: id and number when the seat settled one. A row with no settled matter may be answered, never filed to.
- **What was delivered**: file ids, names, sizes and sha256 of each document the thread's jobs filed (`DraftingLedger.proven_files`).
- **Why**: the reason, the stop code, the ended job's id and lane.
- **The Document Library and rules**: read by the workspace driver at the start, as it does today (`seat_calls` `library`, `rules`).

**Later emails.** Before the workspace claims the row, a later email in the thread is added to it. After the claim, a later email goes through the seat's ordinary routing first, and that route owns it: an email about a document already delivered is a revision of that document on the recipe route. Only when its own stop is admitted does it open **its own row, queued**: it is not offered to the workspace until the row ahead of it in the thread has ended. Nothing is ever added to a claimed row.

The workspace lays the inputs out under `~/workrunner/<row id>/inputs`. Logs, mail and smd-ops carry ids and codes only.

## 3. The workspace side: one general kind, "do what the firm asked"

`as_asked` is a declaration and one plug-in in a trade-neutral pack (`operator/packs/general/kinds/as_asked/`), run by the runner that runs the document kinds.

**Steps, in code's order:** `gather` (code) lays out inputs; `work` (agent) does what was asked from the firm's own base and examples; `check` (agent, a separate run) gives findings from the closed list in section 4; `code_check` (code); `file` and the reply (code).

**The result code reads**, `result.json`:

```
outcome      "done" | "could_not"
form         "revision" | "new_document" | "answer"
changes      revision: [{quote: <the email's own words>, file, target: <a unit of that file>, part, kind, text, cites}]
documents    new_document: [{path, library_class: <a class the library holds>}]
answer       [{sentence, quote, file, page}]  each sentence beside the words it rests on
could_not    {code: one of a closed list}
```

A revision is **never a Word file the agent wrote from nothing**. There are two modes, each proven by code, all or none: one change that fails its proof and nothing is filed.

- **Change words** (`kind` of `replace`, `shorten`, `add_sentence`, `caption_field`, `append_item`, `exhibit_add`). The agent reads the email and decides what the attorney meant and which units of which delivered file change. It returns each change with the email's own words it answers (`quote`). Code checks each quote is in the email word for word, writes the changes into the firm's own file (`packs/law_ca/documents/revise/apply.py`) and proves nothing outside the units those changes name moved (`prove.py`). The pattern lists of `named.py` (lead words, number runs, correction words) do not decide what may change and hold nothing: reading the email is the agent's work, and whether it read it rightly is the second read's finding (`not_what_was_asked`, `left_undone`), which blocks.
- **Conform format** (`kind` of `conform_format`). The agent restyles paragraphs of the delivered file toward the firm's library examples and returns the restyled file. Today's proof refuses any such change (`formatting_changed`, `prove.py:121,248,251`), so this is a new proof beside it, `prove_conform`: every text run (`w:t`) of `word/document.xml` is the same words in the same order, paragraph by paragraph, tables included; the only elements that differ are paragraph properties and run properties (`w:pPr`, `w:rPr`); every other part of the package is byte for byte the same; and the format check of #4496 then passes against the firm's examples, where it failed before. A file whose words moved, or that still fails the format check, is not filed.

One request may carry both modes; each file is proven under each mode it uses.

Could-not codes: `not_clear_what_is_asked`, `matter_not_settled`, `needs_firm_input`, `no_library_example`, `outside_the_file`, `legal_judgment_needed`, `inputs_unreadable`. What the agent saw (`seen.txt`) is kept in the workspace beside the job and never leaves it: only the code reaches the seat, the mail and the triage.

**Budget.** A cap per job in the declaration, enforced in `workrunner/core/spend.py`. Proposed: the document kinds' figure (`cap_micros = 20000000`, `discovery_responses/kind.toml:36`). The agent runs on SMD's subscription (`ops-machine/bin/workrunner-agent`). At the cap the job ends `could_not`; the firm is not asked. **The figure is the Captain's.**

**Time.** The wall is declared per kind (`[limits] wall_s` in `kind.toml`), read by `ops-workrunner-run` in place of its one global 25200 s; `as_asked` declares 3600 s. Two attempts at most (the claim's limit). The deadline is the seat's (section 5).

The driver's last line stays `WORKRUNNER_END <id> <code>` with the codes the tick already knows.

## 4. The return

**One shared check before filing**, in a trade-neutral home (`operator/connectors/_contract/records_contract/filing_check.py`, beside `file_marks.py`, standard library only). A pack passes in its own patterns; the check names no trade. Every route that files a document the firm will read calls it: the recipe kinds, the hand-over, and SMD's recorder. It is:

- the firm's formatting kept, measured against its own library examples (PR #4496, moved out of `packs/law_ca/documents/format_check.py`);
- no mark of ours in any part of the file (PR #4508, `file_marks.py`);
- every cut PDF page compared with its source page (PR #4499, `cut_audit.py`);
- the row's own: the document is on the handed-over matter (`seat_job.py:16`); a revision names only handed-over file ids.

**Documents: what blocks.** Code blocks on any of these, with no judgment of its own:

1. A shared-check failure.
2. For a revision, a failed proof under its mode (section 3): a change whose quote is not in the email, anything moved outside the units the changes name, a change code could not apply exactly (`ApplyError`), a word moved under conform format, or the format check still failing after it. All or none.
3. A blocking finding from the second read. The closed list: `not_what_was_asked`, `left_undone`, `fact_not_in_file`, `wrong_party_or_matter`, `firm_rule_broken`. The checker must give each finding one of these codes or `advisory`; any other word is read as blocking.

A block gets one re-ask of the work step with the finding, then the job ends `could_not`. Advisory findings go into the note filed beside the draft.

**A new document** is filed only when the library holds a base and a finished example of its class; otherwise `no_library_example` and nothing is drafted. Its content rests on the second read's blocking list plus the shared check, which is less than a recipe proves; section 7 says what follows from that.

**Answers: what blocks.** Each sentence of an answer carries the words it rests on, the input file and the page. Code opens that page and finds the quote, exactly, after whitespace is normalized. One quote not found, a sentence with no quote, a question, a stated limit (`reply_could_not`), or a number or name absent from the request and the quoted words: the answer is not sent.

**A checked answer is sent by code, with no person reading it** (the Captain, 12-09). The Operator's own replies already reach the firm that way. The approval on `jobs/note_by_smd.py` belongs to the hand path, where SMD sends words a person typed; the hand-over replaces that path and does not inherit its approval. An answer whose every quoted fact code found on its cited page goes out as the Operator's reply in the thread, once, under the bound-reply claim (`workspace_broker/reply_binding.py`, the `handover_job` kind below). An answer that fails the check is not sent and the row ends `could_not`.

**Filing and the record.** Once per document through the runner's doorway, read back by sha256; a revision is a new version of the same file id. The delivery is recorded on the seat by the lane-neutral recorder (`runners/jobs/jobs/hand_delivery.py`); with an ended drafting job that is today's path (`deliver_by_smd --notify`, `seat_job.py:373`). A row with no job needs a new bound-reply kind, `handover_job` (`workspace_broker/reply_binding.py:120`).

**The reply words are code's.** A revision or a new document: the lane's own delivered sentence naming the files. No agent text is slotted into a document reply (v1's "what changed" lines are dropped: nothing checked them against the file). An answer: its checked sentences inside a fixed frame. The recipient and thread come from the row; the broker refuses a reply outside that thread (`hand_reply.py:77`). The reply says a rules check ran only when the record says code ran it (`drafting/deliver_by_smd.py:143`).

**What the firm sees.** At the hand-over, what it sees today. While the workspace works, nothing. When done, the deliverable in the thread, one message that asks nothing. When it cannot, nothing new: SMD is paged and a person finishes it.

## 5. Safety rails

- **The seat owns the clock and the page.** A broker sweep (the daemon's own tick, beside `drafting_waiting.py`) reads open hand-over rows. A row past `deadline_at` (proposed: 3 hours from opening, room for two walls) is ended `could_not: deadline` by the broker and paged at once through today's page (`proof:smd_owed`), whether or not the workspace, the tick or smd-ops is alive. A row the workspace ends `could_not` pages the same way, at that moment.
- **The switch is on the seat.** `handover_reasons` in the seat's root-owned lane-proof files, read by the broker the way `lane_takers.py` reads `taken_by`. A reason not listed there never opens a row. `workspaces.json` carries the workspace's matching list, and a test keeps the two in step (as `finisher/tests/test_workrunner_kinds_built.py` does for kinds).
- **The runner hold is a dependency.** The workspace runner is held for `ashton-price` (#4500: `workrunner.enabled_kinds` is empty; `_RUNNER_HELD` in that test). While a firm's runner is held, no hand-over reason may be on for it: the same test refuses the merge. `as_asked` files only through the shared check that carries #4496, and is never switched on to route around a hold.
- **One task per request; a could-not is final.** The row is unique on the request email. A row ended `could_not` is terminal for that email: a second call for it returns the ended row and opens nothing. An `as_asked` job's ending is excluded from row g in code, so a hand-over can never hand over again.
- **No second delivery.** One filing per document under an idem key; the bound-reply claim at the send; the claim marker made with O_EXCL (`ops-finisher-claim:103`); a row whose request another route delivered meanwhile ends `already_delivered` (the seat's ledger is read again just before filing).
- **No wrong recipient, no wrong matter.** Both come from the row. The agent runs walled, with no seat token and no way to file or send.
- **Beside other work.** `ops-finisher-claim` `ONE_AT_A_TIME` (line 152) gains a `documents` group holding every drafting kind and `as_asked`. A hand-over waits while any recipe job on that workspace is live, retrying, or waiting on a usage limit, so it never takes an account or a file from a job a firm ordered. `revision_underway` waits for that revision to end, then is read again.
- **The text is data.** The request and every document are inputs. The result has no field for a recipient, a matter, a cap or reply words.

## 6. What this retires

Once the matching reason is on for every client seat and proven: the three admitted hand refusals as endings (`drafting_route.py:88-94`) and `_workspace_takes` (`:205`); the page to a person at the opening of an admitted row (it fires at could-not or deadline instead); the finisher (`ops-finisher-run`, `finisher.enabled_kinds`, already empty); `hand_filing_gate.py` and `no_hand_filing.py` for admitted rows; `ops-handoff <client> "<task>"` as the way an admitted request reaches a workspace.

Kept: everything on the never-list, `prior_which_delivery`, the records review row, the scheduled lanes' holds, and `deliver_by_smd` and `note_by_smd` for what a person still finishes.

## 7. Rollout

Each piece is proven at $0 on the firm's real saved inputs in its workspace; the send path on the twin (`ap-staging`); no paid proving run on a client seat.

**Piece 0, the test that can kill it. Blocked until #4496, #4508 and #4499 are merged**, because the shared check is made of them.

- _Read first._ The 22 were **revisions known to be wrong** that the finisher's gate accepted, 7 to 15 of them: it proved mechanics and that no fact was made up, and judged nothing a delivery is held to (`runners/jobs/tests/test_finisher_lane.py:4-10`, #4305). Before any run, each of the 22 is read in the workspace and labelled with what was wrong, using the blocking codes of section 4. A wrong revision that fits no code means the list is short, and the list is fixed first.
- _Inputs._ Real results only: the 22, plus every other wrong or returned result in the firm's job history (the first live responses the attorney sent back on 12-09 among them), each with its prior, its request and the document finally delivered. No made-up wrong result is used, ever. If the 22 are not all still kept in the workspace, the piece says how many are and stops for a decision; it does not fill the gap.
- _The scorer is code_: `python -m workrunner_adapters.handover_score <cases dir>`, built on the finisher's replay (`jobs.drafting.finisher.replay --prior --final --wrong --request`, `docs/runbooks/operator/finisher.md:53`). It prints one line of counts and exits non-zero on a miss. No agent and no person scores.
- _The pass bar, written now:_ the check **refuses all 22** (and every other real wrong result), and **accepts every delivered original**. One wrong result accepted, or one delivered original refused, is a fail. On a fail the hand-over is not built; the check is the work.

| #   | Piece                                                                                                             | $0 proof                                                                                                                                                         |
| --- | ----------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | The row, the seat's sweep and switch, the tick's candidate line, the driver; reason `change_to_filed` (rows a, b) | The saved cases through the real driver on a stand-in seat; the deadline and page by stopping the stand-in workspace; the twin for one new version and one reply |
| 2   | `job_stopped` (rows f, g)                                                                                         | Saved held jobs replayed from their kept folders                                                                                                                 |
| 3   | `could_not_reply`, `unfamiliar_request` (rows c, d): the answer form, sent by code under the reply-once claim     | Saved "look into that" emails and help questions; every quote found by code on its page                                                                          |
| 4   | `kind_not_built`, `format_refused` (row e)                                                                        | Saved requests of kinds with no recipe                                                                                                                           |

**How little piece 4 delivers.** A kind not built usually has no finished example in the firm's library, and without one nothing is drafted (the Document Library rule). The library held examples for five kinds on 12-07 (`map.md`, piece 2a). So for most "not built" requests the hand-over ends `no_library_example` and SMD finishes it, as today; what it adds is the record of which kind and which example to stock. It delivers by itself only a document whose class the library already holds.

**What share of today's SMD-owed endings this hands over: a small one, and not measured by stop code.** The lane table gives no stop codes (`.claude/bin/lanes --json`, 12-09: it carries one top failure per lane). What it does show: of 87 drafting jobs, 69 ended `proof:job_stopped`, a job stopped and finished by SMD's hand. Those are first drafts and revisions of kinds that have a recipe, held or stopped, and v3 hands over none of them: the recipe's kinds are held (#4500), and a hold is never routed around. What v3 can reach is the remainder: changes to documents SMD filed, and at most the 27 requests answered "could not" (an upper bound for rows c and d). So most of today's SMD-owed endings stay with SMD, and **as designed this does not yet meet the decision.** What would have to be true to widen it, most first:

1. The runner hold lifted: #4496 merged and proven on real inputs, so recipe kinds run in the workspace again. Then row g hands over a recipe job's stop, which is where the 69 are.
2. Old-route job stops beyond row f admitted, once piece 0 shows the check refuses real wrong results for them.
3. Document Library examples for the kinds asked for and not built (row e): without one nothing is drafted.
4. A recipient and a reply form for records and the scheduled lanes.

The first step of piece 0 is therefore a count, in the firm's workspace, codes only: every open and closed `smd_owed` row and every held or stopped job since 11-06, by stop code, against the `ADMITS` table. That number goes in this section before anything is built.

**What stays on recipes.** Everything that has one. A recipe runs first and only its admitted stop reaches the hand-over. A recipe is checked more tightly; the hand-over's record is the list of recipes to write next.

## 8. Premises (each re-read on `origin/main` f2d3bc806, 12-09)

| Premise                                                                     | Evidence                                                                                                                                                                                                                                                   |
| --------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| The size of the problem, measured on real requests                          | `.claude/bin/lanes`, measured 12-09: 192 requests, 27 said it could not; drafting 87 jobs, 2 first time, 69 after a step-in, 9 open                                                                                                                        |
| Admitted stops reach one record                                             | `workspace_broker/smd_owed.py:180` (`record`); `ops-machine/finisher/candidates.py:93`; `ops-machine/bin/ops-workrunner-run:45`                                                                                                                            |
| The workspace runner is held for the firm today                             | `workspaces.json`: `ashton-price` `workrunner.enabled_kinds` is `[]` (read with python 12-09); PR #4500 MERGED 12-09; `finisher/tests/test_workrunner_kinds_built.py:48-50`                                                                                |
| A words revision can be made and proven by code; a format change cannot yet | `packs/law_ca/documents/revise/__init__.py:1-8`, `apply.py`, `prove.py:1-14`; `prove.py:121,248,251` raise `formatting_changed`. The verdict to drop `named.py`'s pattern lists as a gate is the audit's, relayed by the lead 12-09; it is not in the repo |
| The three check pieces are not merged                                       | `gh pr view 4496`, `4508`, `4499`: each OPEN, 12-09                                                                                                                                                                                                        |
| What the 22 were                                                            | `runners/jobs/tests/test_finisher_lane.py:4-10`; `map.md:94`. Whether all 22 are still kept in the workspace: **not measured** (piece 0 reads it first)                                                                                                    |
| The approval on SMD's notes is the hand path's, not the Operator's answers' | `runners/jobs/jobs/note_by_smd.py:5-7` (`--approved-by`); the Captain's correction, 12-09                                                                                                                                                                  |
| The seat has a root-owned switch the broker already reads                   | `workspace_broker/lane_takers.py:1-23,81`                                                                                                                                                                                                                  |
| A request with no job has no once-only reply claim                          | `workspace_broker/reply_binding.py:120` lists seven job kinds, none general                                                                                                                                                                                |
| The workspace has two one-at-a-time groups and none for documents           | `ops-machine/bin/ops-finisher-claim:152`                                                                                                                                                                                                                   |
| The wall is one global figure today                                         | `ops-machine/bin/ops-workrunner-run:59`, `workrunner_adapters/seat_job.py:105`                                                                                                                                                                             |
| Delivery by the workspace is recorded on the seat with one bound reply      | `seat_job.py:19-22,373`, `workspace_broker/hand_reply.py:77`                                                                                                                                                                                               |
| Off-seat rehearsal                                                          | Piece 0 and each row of section 7: the firm's ops workspace on real saved cases against what was delivered, then `ap-staging` for the send path                                                                                                            |

## Calls that are the Captain's

1. The cost cap for one hand-over (proposed: the document kinds' figure).
2. At a could-not or a missed deadline the firm hears nothing more and SMD is paged (proposed: yes).
