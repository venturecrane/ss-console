**Verdict: Build with these changes.** The frame holds (code decides, one outcome per property, Supervisor after the Checklist). As written it would hold most correct large documents, still sends one reply unread, and has one loop with no ending.

Paths: `WA` = `operator/workrunner_adapters`, `MON` = `operator/ops-machine/bin/ops-monitor`, `D` = `docs/plans/job-runner/control/checklist-supervisor.md`, `A` = the addendum.

## Faults, in priority order

**1. The up-front price holds every large job, and the $9 cap does not survive.**

- Evidence: D:115 and D:198 price the whole checklist and hold if over `check_max_usd`. The only pricing that exists is worst case: `WA/check_call.py:125-135` (every input token at cache-write rate plus 6,000 output tokens) and `WA/check_spend.py:39-60` (first call twice, second round with 8 pictures twice, two confirms).
- The limit is also not $9. It is `min(9, half of what the conversation has left minus side runs)` (`check_spend.py:25-30`, `prepare_reads.py:160-179`). A Lead that spent most of the request's cap leaves about $0, which is a hold on a correct document.
- Priced job (40 pages, 60 profile lines, 12 exhibits; Opus $4/$20 per million tokens, 3 characters per token, 4,800 tokens per picture; sizes are my inference):

| Item                                                           | Calls, round 1                                   | Typical cost        |
| -------------------------------------------------------------- | ------------------------------------------------ | ------------------- |
| Facts (B3), about 10 sections                                  | 10 first, about 4 second-round, about 2 confirms | about $3            |
| Facts plants, one per section (D:109)                          | 10                                               | about $2            |
| Attachment statements (B4), with pictures                      | 12                                               | about $1.20         |
| Cross-file consistency (B5), 1 to 3 pairs, doubled by plants   | 2 to 6                                           | about $1            |
| Profile lines (D), 60 at 15 per call, each carrying every file | 4, plus 1 to 2 confirms                          | about $1.10         |
| A1, C2, F1/F3                                                  | 3 to 4                                           | about $0.30         |
| **Total**                                                      | **about 50**                                     | **about $8 to $10** |

- Worst-case reservation for B3 alone is about $1.80 per section, so $14 to $18, plus $5 to $6 for plants. That is over $9 before anything else, so the job holds at once with nothing spent.
- Each send-back round re-pays every call that carries the whole file (profile lines, B5, A1) plus changed sections and their plants: about $2 to $3, plus a Lead resume. The Supervisor is extra.
- Fix: price at `check_call.typical`. Make the cap per request across rounds. Over the cap, drop to "not verified" for the cheapest-to-lose properties, never a hold. Give profile-line calls only the paragraphs code can map to them, never every file. Send B5 only the files the Lead drafted.

**2. The reply after a late email is sent with no Checklist and no Supervisor.**

- Evidence: `WA/handover_finish.py:101-102, 231-246` files, then finds a new firm email. `WA/handover_from_worker.py:81-82, 151-175` then stages the Lead's new reply as a message only. `reply_read` (178-196) asks only the asks question and returns "" (send unread) once the check was set aside. `WA/reply_question.py:92-97, 288-293` has the "goes as written" branch.
- The design's step 11 never touches this path.
- Fix: `restage_message` goes through `control.flow` with a reply-only list (A1, F1, F2, F3, E5, one Supervisor read). Delete the unread branch.

**3. The finish gate passes on a `check.json` the Lead writes itself.**

- Evidence: `WA/handover_finish.py:171-178` reads only `ok` and the shas. The Lead's own `row_tools check` calls `result_check.run` (`WA/row_tools.py:507`), which writes `ok: true` with the same shas (`WA/result_check.py:674-684`).
- D:245 lists this as a risk. It is the normal case on every job.
- The Supervisor's input list (D:130-138) also omits the reply text, and `ready.json` (D:205) hashes files only. The reply can change after the read.
- Fix: at the switch, `checked()` requires `ready.json` over the file shas and the reply's sha. The Lead's own check runs code items only, free, and writes nothing the gate reads.

**4. A send-back with nothing changed loops until the money runs out.**

- Evidence: D:200 advances the counter "only when the bytes changed". A Lead that ends READY again unchanged (or cannot fix a false finding) is sent back forever. `MON:374-384` `repeated()` only pages and resumes. The only ending is `runaway_stop` (MON:386-398) after the whole cap is burned.
- `check_bound` uses that rule for the Lead's idle re-checks (`WA/check_bound.py:5-11`), not for filing attempts.
- There is also no total round bound: 2 rounds times about 30 properties plus 60 lines.
- Fix: count every READY TO FILE attempt. Unchanged bytes after a send-back end the property at once. Cap total send-backs per request (4, say).

**5. The counter is per property, so facts and profile lines hold correct documents.**

- Evidence: D:200 ("a third failure of the same property is a hold"). B3 is one property over about 60 statements; three rounds each flagging a different sentence is a hold. `check_bound` keys by dispute for this reason (`WA/check_bound.py:4-8`).
- No reasoning "broken" is confirmed before it goes back, except facts "wrong" (`WA/facts_question.py:399-418`). D:105 confirms only "does not apply", the passing direction.
- The Lead has no rebuttal for a Checker finding. "kept" exists only for Supervisor findings, and only with a thread or profile quote (D:170).
- Fix: count per (property, item or dispute key). Confirm every "broken" on the other model before sending back. Allow a rebuttal with any quote code can verify (file, example, matter page), settled by one tie-break read.

**6. Supervisor read 2 will hold correct work.**

- Evidence: D:150-151, 171-172.
  - The question is open and "yes" is allowed only with zero findings. A cold second read of the whole job can raise a new nit on unchanged text, which is a hold.
  - A "missing" finding has no quote in the file, so "every quote verbatim at its place" drops it. More than half dropped voids the answer, then retry, then hold.
  - F2 requires the reply to name all 13 files by substring (`WA/result_check.py:663-671`). A Supervisor that calls that reply "not the firm's way" disagrees with the Checklist for good.
- Fix: read 2 answers only "is each read-1 finding resolved" plus the changed paragraphs. A new finding on unchanged text is not a hold. "Missing" is validated by its `against` quote. F2 names the drafted documents and counts the exhibits.

**7. No property outside B3 and B5 can fail its own check, and the plant gate is unmeasured as a hold.**

- Evidence: D:108-112 plants only B3 and B5. A1, B4, C2, every profile line, F1 and F3 pass if the reader answers "met" to everything; Z1's "quote verbatim" is satisfied by any quote. `structure_question.plants` exists (`WA/structure_question.py:481`) but the design does not use it.
- E4 checks for our marks after its own scrub (D:83), so it cannot fail.
- Plant gate estimate (I'm inferring, not measured): at a 90% catch rate per plant, 2 plants per section and 10 sections, about 19% of sections void. A re-read on the weaker model that misses again is `read_not_trusted`: roughly one document in three held.
- Fix: plant decoy profile lines the document provably breaks, and one mismatched exhibit sentence. Judge plants per document. A second miss makes the section "not verified", not a hold, until the real rate is read from `worker-runs/check-rate.jsonl` on the seat.

**8. Holds where code or one more attempt would finish the request.**

- E3, hidden values (D:82): code can strip or overwrite inherited properties at staging. The scrub seam exists (`filing_check.ready`, `WA/result_check.py:490`). No hold, no Lead.
- E1, another person's page (D:80): the Lead can remove it. Send back.
- Z3 (D:96): the 480-second wall (`WA/check_agent.py:72`) will be passed by about 50 calls at four at a time. The cache resumes, so this is a retry. Hold only after 40 minutes with no new section answered.
- C1 and C3 (D:75, 77): today these pass on the second try (`result_format`), presumably because they misfire. Fix the misfire, or end as "not verified" with the layout differences given to the Supervisor (it already gets them, D:133).
- G2 (D:90): an exhibit is a copy of a matter file by design (`WA/result_check.py:633`), and "copy this into folder Y" is a legitimate ask.
- G3 (D:91): conflicts with a thread that names another folder.
- B5: must not compare exhibits with each other; records disagree, and the Lead cannot fix records.
- A hold has no way back. D:189-191 offers only `ops-correct`, which reruns the same gates with counters already at their maximum. Fix: a correction resets counters and counts as a verified kept-reason.

**9. "Not verified: no page exists" files an invented fact.**

- Evidence: D:72. A fabricated fact is exactly one no page states. Today it goes back once (`WA/facts_question.py:69-73`).
- Fix: "not verified" only when the matter has no readable page at all (`WA/check_agent.py:423-427`). A single unsupported fact is a send-back, then a hold.
- Second gap: units exist only for Word files (`facts_question` units; `WA/structure_question.py:239-247`). A deliverable the Lead made as PDF, sheet or text has no units and passes B3 and C2 unread. Fix: no units on an authored file is "not verified", never a pass. Take "authored versus exhibit" from the build record, not from the file name (`exhibits.number_of(name)`).

**10. Existing checks the design imports that are unsound and should be rewritten clean.**

- `verify_statements.statements` (`WA/verify_statements.py:123-132`): a paragraph the firm's examples hold whole is "no statement". Another matter's facts copied in from the example are never fact-checked. Exclude only the blank base form.
- Facts leads are the pages the Lead's own claims cite (`facts_question.py:10-12`); the writer picks the evidence. Seed leads from code's own search of the matter.
- `check_agent.check` swallows every fault as a note "never blocks the filing" (`WA/check_agent.py:353-356`). `ask_question` hard-wires six plants, the rate note and partial reads (278-332). `verify_gate`, `check_refuse` and `check_bound.bound` carry pass-after-two. D:217 runs the new items "through `check_agent.ask_question`". Write a new runner; reuse only `check_call`, `Unit`, `Material` and the cache.
- `verify_wait.over` (`WA/verify_wait.py:26-37`): `permanent=True` returns at once (today: file). It clears the mark on return, and `check_agent.py:487` clears it on any completed read. A crashing Supervisor would have its wait mark cleared by each cached Checklist pass and never reach 40 minutes. D:173 also says both "one retry" and "40 minutes". Fix: the flow owns one mark per step plus an attempt count.
- `result_cites` (B1): checks only what the Lead listed. Keep it as a free pre-check, not as a property.
- `reply_question.unread` set-aside branch: see fault 2.
- Structure units exclude revisions (`base is None`), so C2 passes every revision unread.

**11. The Supervisor is starved of continuity and duplicates the Checker.**

- Not given (D:130-139):
  - the reply text;
  - the target folder and the matter listing, so it cannot see "missing" or a misfiled result;
  - the typed matter fields, so it cannot see a wrong caption or party;
  - for a revision, the base file and what changed;
  - earlier deliveries on this matter or to this sender, and the firm's answers to them.
- `siblings.txt` is "id, kind, state, no text" (D:137), and every read is cold (D:128). So the only continuity is 24 KB of text-free memory. That is not what the laptop reviewer has.
- It is given `profile.txt` and the examples, so it re-answers the profile lines and C1/C2.
- Fix: lay out the last few delivered rows for this matter and sender (reply, file names, thread; row homes are kept 30 days) and the siblings' threads. Add the reply, listing, typed fields and revision diff. Drop `profile.txt`; give only lines the Checker returned "does not apply" or "not verified".

**12. The memory rules cannot hold a firm habit and still admit client names.**

- Evidence: D:162. A firm habit is usually a stock phrase of six or more words that appears in the finished file, so it is refused. The number and id refusals block "CCP 2031.310" and "28-line paper". A two-word client name passes every refusal.
- `habit` is a second home for "how this person wants it" (map.md row 6, and "a test fails the build when a decision gains a second home"). "A newer profile line on the same point removes the entry" (D:163) needs reasoning, and none is specified.
- `correction` stores every nit the Lead complied with, so the Supervisor reinforces its own false findings.
- `uses` and least-recently-used eviction drop entries that prevent findings, since those are never cited.
- `miss` is written only by `ops-correct`; a firm revision request after delivery writes nothing.
- No lock for two Supervisors finishing at once.
- Restart: it survives. `/home/ops` is the volume (`operator/ops-machine/fly.toml:12`). It dies with the workspace.
- Fix: memory holds only `miss` and `sibling`, as pointers (row, sha, place) plus the Supervisor's sentence. It is client text on the client's own volume like `checked.json`, purged by matter. Habits go to the User Profile as proposed lines. Write under a lock. A later firm email that revises a delivered file writes the `miss`.

**13. Seams the design assumed without reading.**

- `MON:108-116` `unreached()` is a typed-in list. The new "waiting" ending is not in it, so `act` (MON:346) resumes the Lead every 5 minutes while the Supervisor reads, with a sentence pointing at `check.json`. `repeated()` checksums `check.json` (MON:377). At 60 minutes it pages `pending_over_an_hour`.
- `MON:300-306, 341`: `unfixable` fires only when the code is `check_failed` and the finding is one of three codes. Fix: read a generic `hold` from the outcome.
- `WA/handover_from_worker.py:83-85` deletes `staged/` and `checked/` on every call, and `MON:270` calls it every tick. A multi-tick wait needs a "same result, still waiting" return before those lines.
- `handover_from_worker.py:76`: `result_check.crashed` writes `check.json` on any raise.
- The Checklist runs inside the tick lock (MON:89), blocking every other conversation for its whole length. Fix: detach it too; the addendum's `start`/`result` port already allows that.
- `operator/ops-machine/bin/workrunner-agent:125, 310-345` fixes the settings file and tools (Bash and Edit included) and takes no settings argument. D:128 and D:225 need a root-owned wrapper change. That changes the canary key (`KEYED`, line 149), and `ops-workrunner-run` takes no job until the canary passes again.
- `WA/prepare_reads.py:184` `BESIDE = ("prepare", "recipe", "verify")`: Supervisor spend is invisible to the side ceiling and the runaway stop unless added.

**14. Typed-in names, kinds and lists the control would inherit.**

- `MON:108-116` and `MON:300-306` (above).
- `result_check.py:113` `UNFIXABLE`; `handover_from_worker.py:51` `UNREAD`; `prepare_reads.py:184` `BESIDE`.
- `pack: str = "law_ca"` defaults (`result_check.py:509`, `handover_from_worker.py:54, 208`).
- `check_agent.py:434` imports `packs.law_ca.documents.models` in the generic checker.
- `structure_question.py:241-246` imports `packs.law_ca.discovery.companion` and decides "exhibit" by file-name pattern.
- `result_check.py:112, 117, 633`: the `lane == DEMAND_LANE` branch and `LANE_TITLES`.
- D:105 "scoped to this signer and this kind" depends on a Kinds List that is not built.
- Fix: the model table and the "is an exhibit or note" answer come through the pack interface (`flow.checks_for`) and the build record. Ending classes come from `outcome.json`, not code lists.

**15. Counters, gauges and reports to strike.**

- D:186: "Accepted findings are counted by `kind` each week."
- D:151: dropped findings "counted".
- D:243: "the count shows on the Hourly Watch."
- D:156: memory `uses` and `last_used`.
- `facts_plants.record` writing `worker-runs/check-rate.jsonl` and the `checker_catch_rate` note (`WA/facts_plants.py:79-93`), and `check_tally.rate`: the gate replaces them.
- Keep only the Proof Bench scoreboard.

## Could not verify

- The real catch rate of plants, and why format and structure were made pass-on-second. Both are on the workspace; nothing was connected to.
- Actual section, lead-page and picture counts for a real 40-page response. The cost figures are from code constants and my size assumptions, not a ledger.
- Whether the exhibit cover line (A section 6) can match "same rendered page" after a PDF merge. The addendum flags the same.
- `exhibit_check`, `result_format`, `attorney_marks`, `look_only` and `result_bar` internals. I read their call sites only.
- Whether a person's hand finish from a task still reaches `finish_handover` by another caller. Only the monitor's call was read.
- `proof-bench.md` was not reviewed.
