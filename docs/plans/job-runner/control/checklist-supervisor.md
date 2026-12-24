# Checklist and Supervisor: design (read-only; nothing edited)

Repo root for all paths: `/Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/`. `WA` = `operator/workrunner_adapters`.

**What I could not verify**

- The 12-23 job itself (client files live on the workspace). The trace in section 1 is from code, not from that job's `check.json`.
- `borrowed.py` does not exist in `WA`.
- Whether `row_tools exhibit` leaves a build record a check could match a filed exhibit against (`WA/exhibit_tool.py` read by docstring only).
- Whether the matter listing (`case-files/listing.json`) carries a sha256 and folder per file; G2 and G3 below need both.
- How non-document acts (move, folder, send) are carried on the lead route. `result.json` has no `acts` field today; the seat's `whole_email` option is built but on no seat.
- Which exact commands the laptop monitor session uses to file by hand.
- Whether `claude -p --output-format json` exposes which files the agent read.
- The "~97 rules, 17/16/64" and "~18 checks" counts are taken from your prompt and the map, not recounted.
- The Document Starter, User Profile and Hand-off Coordinator are "not started", so I assumed their outputs: a starter record with a fingerprint, numbered profile lines, one request record.

## 1. Who touches a check result today, and the 12-23 trace

**Writers**

- `WA/result_check.py` `_written` and `crashed` write `<row home>/check.json`; `_held` writes `checked/<sha>/`.
- `WA/handover_from_worker.py:76` calls `crashed`.
- `WA/check_agent.py` and `check_bound.py` write `checked.json`, `facts-check.txt`, `check-seen.json`.
- `WA/facts_plants.py:79-93` writes `worker-runs/check-rate.jsonl`.
- `WA/reply_question.py` (its record), `result_preferences.py` (kept list), `verify_wait.py` (`verify-waiting`), `exhibit_names.py` (`exhibits.txt`).

**Readers that decide something**

- `WA/handover_finish.py:171-178` `checked()`: reads only `ok` and the sha list. This is the one gate on filing.
- `operator/ops-machine/bin/ops-monitor:300-306` `unfixable()`: a jq over three typed-in codes.
- `ops-monitor:374-384` `repeated()`: a checksum of `check.json`.
- `ops-monitor:370`: the resume sentence pointing the Lead at `check.json`.
- `WA/handover_from_worker.py:94-96`: `check_failed` versus `verify_unavailable`.
- `WA/check_refuse.py:39-45`, `result_structure.py` (`last`, `passed_over`), `look_only.py`: read the previous `check.json`.
- `WA/row_tools.py:508-513`: the Lead's own `check` prints the path and lines.

**Readers that only count or word**

- `result_replay.py`, `result_structure_replay.py`, `rehearse_lead.py`, `lead_says.py`, `lead_says_rows.py`, `tool_says.py`.
- `docs/runbooks/operator/finisher.md`, `docs/handbook/operator-platform.md`, and 41 test files.

**Same file name, other route** (not opened; probably the recipe route's own file): `operator/packs/law_ca/documents/{briefs,job,verdicts}.py`, `revise/flow.py`, `demand/{job,briefs}.py`, `discovery/briefs.py`.

**Confirmed by search:** nothing outside the check reads `notes` or `skipped` at filing. The Hourly Watch (`bin/ops-triage`, `bin/lib/work_health_drafting.py`) reads no `check.json`. So a note raised by the pre-filing check reaches nobody.

**The declaration that swore to a certified copy when the exhibit was a photo, with no cover sheet**

| Check today                                       | Could it have caught it                                | Why it did not                                                                                                                                                                                                                                                                                            |
| ------------------------------------------------- | ------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `result_cites` (claims and bills)                 | No                                                     | Reads only what the Lead listed; "certified" is not a value in a quote.                                                                                                                                                                                                                                   |
| `result_sweep`                                    | No                                                     | Refuses only a date or amount no source gives; skipped entirely if `prepare` never ran (`result_check.py:567-571`).                                                                                                                                                                                       |
| `facts_question`                                  | Closest                                                | The brief's facts are "an amount, a date, a name, a code, a quoted run, an action taken". Material is the pages the Lead cited, never the filed exhibit. "Wrong" needs a page printing another value, and a photo prints none. The most it can say is "unsupported": one send-back per file, then a note. |
| `facts_plants`                                    | No                                                     | A unit with picture material is never planted (`facts_plants.py:49-50`), and the rate is a note.                                                                                                                                                                                                          |
| `structure_question`                              | Cover sheet, in principle                              | Units are new Word papers only; exhibit copies are excluded (`structure_question.py:240-247`). A refusal passes after two rounds.                                                                                                                                                                         |
| `exhibit_check`                                   | No                                                     | Looks only for another person's labelled page.                                                                                                                                                                                                                                                            |
| `exhibit_names`                                   | Yes; it lists every place a paper speaks of an exhibit | Never a refusal; `exhibits.txt` is for the Lead to settle, and only at the Lead's own check.                                                                                                                                                                                                              |
| `result_format`                                   | No                                                     | Compares the Word file with its example; refuses once, passes the second time.                                                                                                                                                                                                                            |
| Lead-brief rules helper (`lead-brief.md:122-126`) | Yes                                                    | Prose only; nothing proves it ran.                                                                                                                                                                                                                                                                        |
| `reply_question`, `attorney_marks`, `file_marks`  | No                                                     | Reply only; visible attorney details only; our own marks only.                                                                                                                                                                                                                                            |

No check today takes a document's statement about its attachment as input together with the attachment.

## 2. The Checklist

**Outcomes**

- **Send back**: the Lead can fix it. Two rounds per property, then it becomes a hold. It never "stands as a note".
- **Hold**: nothing is filed; one task and one page for SMD.
- **Not verified**: allowed only where the input does not exist (marked NV below). The job files, and item F3 forces the reply to state it.

| #      | Property                                                                      | Check                       | Input                                                                                                           | On fail                        | Replaces                                                                                          |
| ------ | ----------------------------------------------------------------------------- | --------------------------- | --------------------------------------------------------------------------------------------------------------- | ------------------------------ | ------------------------------------------------------------------------------------------------- |
| A1     | The result does what the thread asks now, and only that                       | Reasoning                   | Thread; file list; reply                                                                                        | Send back                      | Brief "request is met, and only that"                                                             |
| A2     | No new firm email since the Lead read                                         | Code                        | `row_tools new`                                                                                                 | Send back                      | Same, kept                                                                                        |
| B1     | Every cited quote is on its page                                              | Code                        | `result_cites`                                                                                                  | Send back                      | Same                                                                                              |
| B2     | Every total adds up                                                           | Code                        | `result_sums`, pack amount checks                                                                               | Send back                      | Same                                                                                              |
| B3     | Every stated fact is what the matter file says                                | Reasoning + plants          | `facts_question` units, pages read on demand                                                                    | Send back (NV: no page exists) | `result_sweep` refusals, `result_verify`, `unsourced`, `facts_question` posture, `verify_not_run` |
| B4     | What a paper says about an attachment is true of the attachment               | Reasoning                   | Each exhibit sentence (`exhibit_names` places) with that exhibit's type, page count and first pages as pictures | Send back                      | New (the certified-copy defect)                                                                   |
| B5     | One fact reads the same in every file and the reply                           | Reasoning + plants          | Valued statements of each file pair (`verify_statements`)                                                       | Send back                      | Brief prose (notes contradicting the complaint)                                                   |
| C1     | Started from the recorded starting example, layout kept                       | Code                        | Starter record and fingerprint versus the file's layout parts                                                   | Send back (NV: empty shelf)    | `format_differs`, `voice_not_held`, `result_structure`                                            |
| C2     | Sections and tables are this kind's                                           | Reasoning                   | `structure_question` outlines                                                                                   | Send back                      | Same question, without pass-after-two                                                             |
| C3     | Every table row is on the rendered pages                                      | Code                        | `result_format` page read                                                                                       | Send back                      | Same, without pass-on-second                                                                      |
| C4     | Each exhibit is marked and covered the firm's way                             | Code                        | Exhibit build record; cover page present                                                                        | Send back                      | Brief prose (missing cover sheet)                                                                 |
| D1..Dn | Each User Profile line, one item per numbered line                            | Reasoning                   | Numbered lines; the finished files with paragraph numbers                                                       | Send back                      | Brief rules helper, `result_preferences` notes, `whose_findings`                                  |
| E1     | No other person's labelled page                                               | Code                        | `exhibit_check`                                                                                                 | Hold                           | Same                                                                                              |
| E2     | No other attorney's or matter's details in the words                          | Code                        | `attorney_marks`; names found only in the example                                                               | Send back                      | Two note-only checks                                                                              |
| E3     | No hidden value inherited from the example                                    | Code                        | Core, app and custom properties, document variables and custom XML of the file versus the starting example's    | Hold                           | New (hidden docx ids)                                                                             |
| E4     | Nothing of ours in the file                                                   | Code                        | `file_marks` after scrub                                                                                        | Hold                           | Same                                                                                              |
| E5     | No full Social Security number in a Word file or the reply                    | Code                        | Existing pattern                                                                                                | Send back                      | Same                                                                                              |
| E6     | Nothing from a walled file                                                    | Code                        | Pack `walled_findings`                                                                                          | Send back                      | Same                                                                                              |
| F1     | The reply asks the sender for nothing                                         | Reasoning                   | `reply_question`                                                                                                | Send back                      | Same                                                                                              |
| F2     | The reply names every file filed                                              | Code                        | `message_findings`                                                                                              | Send back                      | Same                                                                                              |
| F3     | The reply states each "not verified" item as a fact                           | Reasoning (same reply read) | Reply sentences; the NV list                                                                                    | Send back                      | The notes nobody reads                                                                            |
| G1     | A revision is a version of the live file, base still live                     | Code                        | `result_check.resolve`, `look_only`                                                                             | Send back                      | Same                                                                                              |
| G2     | No new file is a copy of one the matter holds                                 | Code                        | sha256 and `draft_key` against listing and fetched files, marked or not                                         | Send back                      | `filed_as_new` (catches only names marked "rev")                                                  |
| G3     | A new file goes in the folder its earlier copy or the thread's delivery is in | Code                        | Listing folders; the row's delivered files                                                                      | Send back                      | New (new folder when one exists)                                                                  |
| G4     | Form valid, matter set, files readable                                        | Code                        | `result_check.run` head                                                                                         | Send back                      | Same                                                                                              |
| K*     | The pack's own properties for the kind                                        | Code                        | `flow.checks_for(pack, …)`, `result_bar`                                                                        | Hold where unfixable           | Same; no kind name in the control                                                                 |
| Z1     | Every reasoning item answered in form, evidence verbatim                      | Code                        | Answers                                                                                                         | Re-ask once, then hold         | Malformed answer counted as `checker_partial`                                                     |
| Z2     | Every planted error caught                                                    | Code                        | Plants                                                                                                          | See below                      | Note `checker_catch_rate`                                                                         |
| Z3     | Checklist finished inside its bound                                           | Code                        | Clock, purse                                                                                                    | Hold                           | `verify_unreached`, `verify_crashed`, `checker_partial` filing with a note                        |

**Reasoning answer form.** Per item: `{"item", "answer": "met" | "broken" | "does_not_apply", "quote", "place", "why"}`. Code requires an answer for every item and requires the quote to be verbatim at that place. A missing or invented quote voids the item (Z1).

**User Profile lines.**

- A new `profile_lines.py` reads the lines as served (today `rules.txt` from `firm_rules.py` and `voice.txt` from `voice_inputs.py`; later the User Profile's one home).
- It gives each line a stable id: scope plus a hash of its text.
- Order is firm rule, then signer rule, then voice point. Where a written rule and an example disagree, the written rule's item governs and C1 is told so.
- Lines are packed about 15 to a call, with every finished file. Code rejects an answer set that is short one id.
- "Does not apply" on a line scoped to this signer and this kind is read once more by the confirm model; disagreement counts as broken.
- This is the item that catches the cause of action the signer's rule forbids.

**Planted errors.**

- B3 and B5 units get a planted copy (`facts_plants.plant_units`). A unit code cannot plant (picture material) gets one control sentence carrying an amount no page could print.
- A missed plant voids that unit's real answer, whatever it said.
- The unit is read again once, on the other model, with new plants. A second miss is a hold, `read_not_trusted`.
- Plant spend is reserved up front, not "from what is left".

**Fail closed, and its bound.**

- Before any call, code prices the whole checklist. Over `monitor.check_max_usd`: hold at once, nothing spent.
- Crash, unreachable model, or wall passed: nothing filed, retried each tick.
- At 40 minutes from the first failed attempt (`verify_wait.over`, imported): hold. No path files unread.

**Second checklist: work that is not a document.**

- Before the act: the thread asks for it (A1); the target exists and is exactly one (listing); the reply claims no more than the acts listed.
- After code does the act: read back from the matter. A moved file is at the destination with the same sha and gone from the source; a folder exists once; a sent record is in Sent Items with the attachment shas.
- A failed read-back is a hold, and the reply is not sent.

## 3. The Supervisor

**Started by code** only after the Checklist passed these exact bytes.

- It runs as `claude -p` through `operator/ops-machine/bin/workrunner-agent` as unix user `finisher`, which cannot read `/home/ops`. It therefore sees only what code lays out; it cannot see the Lead's session, the Worker's notes, the claims or the check quotes.
- Tools: Read, Glob, Grep; Write only in its out folder. No web, no agents, no session kept, so every read is cold.

**Given** (`<row home>/control/supervisor/in/`):

- The finished files, each with a numbered-paragraph text, page pictures and a dump of hidden parts.
- `thread.txt`, including the seat's note and any SMD correction.
- The starting example, its fingerprint record, and code's list of layout differences.
- Up to three other finished examples from the same shelf.
- `profile.txt`, the numbered lines.
- `memory.md`.
- `siblings.txt`: this client's other open jobs by id, kind and state, no text.
- `covered.txt`: checklist property names with pass or not verified. No findings.
- It is not given matter pages. Fact against source is the Checker's.

**Answer** (`out/verdict.json`):

```
{"accept": "yes"|"no",
 "findings": [{"kind": "wrong"|"missing"|"inconsistent"|"not_the_firms_way",
               "file", "place", "quote",
               "against": {"source": "example"|"profile"|"thread"|"other_file"|"memory", "ref", "quote"},
               "why"}],
 "remember": [{"type": "habit"|"sibling", "text"}]}
```

- Code requires strict JSON, and "yes" exactly when findings is empty.
- Every quote must be verbatim at its place. A finding that fails is dropped and counted; more than half dropped voids the answer.

**Memory.**

- Lives at `~ops/state/supervisor/memory.jsonl` on the workspace volume: one workspace per client, never in the repo.
- Written only by code. The walled user cannot reach it.
- Entry: `{id, at, type, slot, signer, text (200 chars at most), evidence: {row, sha, place}, uses, last_used}`.
- Types:
  - `correction`: a finding the Lead changed the work for.
  - `habit`: a finding the Lead kept with a verified thread or profile quote, or a validated `remember` item.
  - `sibling`: dropped when that request's record closes.
  - `miss`: what a firm or SMD correction showed the Supervisor let through.
- Code refuses an entry holding an id-shaped token, a full number, a dollar amount, a date, or any six-word run found in the finished files or thread. Memory is the habit, not client text.
- Bound: 200 entries and 24 KB rendered. Render order is siblings in flight, then this slot and signer, then firm-wide by use and recency. Eviction is least-recently-used. A newer profile line on the same point removes the entry.
- Add the store to `.claude/rules/removal-layers.md` with a purge and a probe.

**Limits** (new keys in `workspaces.json`, named and never defaulted): `monitor.supervisor_model`, `monitor.supervisor_max_usd`, a 20-minute wall, two reads per request.

**Rounds and ending.**

- Read 1 "no": code writes each finding to the Lead in a fixed template.
- The Lead changes the work, or answers a finding in `result.json` as `"kept": [{"finding", "because": {"source": "thread"|"profile", "ref", "quote"}}]`. Code verifies the quote.
- The Checklist runs again (unchanged units come from the cache). Read 2 gets the files plus `round.txt`: its earlier findings, the changed paragraph numbers, and the verified kept-reasons.
- Read 2 "yes": ready to file. Read 2 "no": hold, `supervisor_not_accepted`, findings attached.
- Crash, timeout or void answer: one retry, then hold at 40 minutes.

**Why it is not a sixth check.**

|              | Checker                        | Supervisor                                                                        |
| ------------ | ------------------------------ | --------------------------------------------------------------------------------- |
| Question     | Closed, one property at a time | Open: would this firm accept this, and is anything wrong, missing or inconsistent |
| Scope        | One unit                       | The whole job                                                                     |
| Read against | Matter pages                   | Examples, profile, memory, the other files                                        |
| Memory       | None                           | Kept per client                                                                   |
| Proven by    | Plants                         | Proof Bench answer keys                                                           |
| Outcome      | One per property               | One: send back, then hold                                                         |

Code drops a Supervisor finding at a place already listed as not verified. Accepted findings are counted by `kind` each week; a recurring kind is the evidence for a new Checklist property, added by a build and never by the Supervisor.

**SMD's corrections.**

- A new `ops-correct <row> --text-file F` attaches the correction to the request's record, shows it in the thread as an SMD correction line, and reopens the row for the Lead.
- It then runs Lead, Checklist, Supervisor and files as a revision.
- It writes a `miss` entry to memory. There is no other route.

## 4. Control flow, "Worker says done" to "ready to file"

1. The Worker ends; the Lead judges and writes `result.json` and `OUTCOME: READY TO FILE`. Bound: the conversation's runaway stop.
2. Code checks A2. A new email resumes the Lead.
3. The Checklist's code items run. Any hold item failing: hold. Any send-back item failing: the Lead is resumed with only those, each with its `say`. Reasoning is not paid for while code items fail.
4. Code prices the reasoning items. Over the cap: hold.
5. Reasoning items run with plants: 480 seconds a pass, four calls at once. Z1 and Z2 are applied.
6. Any failure sends back. Each property carries a counter (as `check_bound` does), advanced only when the bytes changed. A third failure of the same property is a hold, `property_not_met`.
7. Not-verified items are collected. If F3 fails, send back.
8. All pass: `checklist.json` records the sha set. The Supervisor is started detached; the tick returns "waiting".
9. The verdict is validated. "Yes" goes to step 11. "No" on read 1 resumes the Lead with the findings, then back to step 2. "No" on read 2: hold.
10. Any step that cannot run: retried each tick, hold at 40 minutes.
11. Ready to file: code writes `ready.json` (sha set, checklist digest, verdict id) and the `ok` and sha fields the existing finish gate reads. Staging, A2 once more, one filing with read-back, the act read-backs, one reply.

Overall bounds: at most 2 Lead rounds per property, at most 2 Supervisor reads, 40 minutes of unavailability, the request's dollar stop. Every ending is one of: filed, hold with a code, or closed elsewhere.

## 5. The thin slice and files to create

**Slice.** One saved request passes with four properties (G4, B3 with plants, one profile-lines call, F1), one Supervisor read with an empty memory, and `ready.json` reaching the existing finish.

**New files under `operator/workrunner_adapters/control/`:**

- `properties.py`: the table as data.
- `run.py`: steps 3 to 7.
- `code_items.py`: imports the existing checks.
- `ask_items.py`: `check_questions.Question` instances run through `check_agent.ask_question`.
- `profile_lines.py`, `plants_gate.py`, `acts.py`.
- `supervisor.py`, `supervisor_memory.py`.
- `flow.py`: steps 2 to 11 and the state under `<row home>/control/`.
- `switch.py`: reads `monitor.control`.
- `tests/`.

**Elsewhere:**

- `operator/ops-machine/finisher/supervisor-brief.md` and `supervisor-settings.json`. The brief describes the work only.
- `operator/ops-machine/bin/ops-correct`.
- Keys in `workspaces.json`: `control`, `supervisor_model`, `supervisor_max_usd`.

**Two seams in files peers hold or share:**

- `WA/handover_from_worker.py` (not on the frozen list) needs `_stage_locked` to take the check as a parameter, so `control.flow` replaces `result_check.run` at the switch. Its `deliver` closure is not importable otherwise.
- `ops-monitor` `unfixable()` is a typed-in list of three codes, so a new hold code would resume the Lead forever. Either the peer adds one generic code, or until then the control marks the row held (`still_ours`) and writes the pending-person task and page itself. I recommend the peer's one-line change.

## 6. Build order (up to three builders, disjoint files)

- **Round 0, lead:** `properties.py`, `switch.py`, the `flow.py` skeleton with stubs, the state layout, and the two seams. The slice runs end to end with stubs.
- **Builder A:** `code_items.py`, `acts.py`; G2, G3, E3 and C4 are the new code.
- **Builder B:** `ask_items.py`, `profile_lines.py`, `plants_gate.py` (B4, B5, D lines, F3).
- **Builder C:** `supervisor.py`, `supervisor_memory.py`, the brief, the settings, `ops-correct`.
- **Lead, last:** `flow.py` bounds and endings, Proof Bench cases, the map's rows, the removal-layers entry.

## 7. Risks

- **Checklist and Supervisor disagree for good:** a correct document is held twice a week. The verified kept-reason is the only release, and the count shows on the Hourly Watch.
- **Hold volume on day one:** properties that are notes today become holds. Run on the Proof Bench until the hold rate is known.
- **`handover_finish.checked()`** reads only `ok` and the shas. A stale `check.json` from the old route with the same shas would pass. `ready.json` must be required at the switch, which is an edit to `handover_finish.py`.
- **The tick lock:** `ops-monitor` holds one flock per tick. The checklist already runs minutes inside it; the Supervisor must be detached.
- **No measured chronology possible:** the pack's hold stays a hold with its own code.
- **Profile lines over about 60:** several calls each carrying every file; cost grows with lines times document size. Price it in step 4.
- **Empty shelf:** C1 and C2 are not verified, and the Supervisor has no example. The reply sentence is forced by F3.
- **Photo-only matter:** B3 units all get control sentences, which are weaker than real plants.
- **Memory poisoning:** a finding the Lead wrongly accepted becomes a `correction`. The profile overrides it, and it is evicted when unused.
- **Two rows of one conversation finishing together:** the Supervisor sees the sibling only by id. A contradiction across two requests is not caught.
- **`finisher` user and the model key:** the Supervisor runs on the firm's key through the wrapper; a missing sudoers entry on a new workspace would hold every job. Add a canary to `ops-selftest`.
- **E3 false holds:** the firm's own automation writes ids into properties (`file_marks.py` docstring). The comparison must be "equal to the starting example's value and different in another example", not "looks like an id".

## 8. Examples (invented values)

1. A declaration says "a certified copy is attached as Exhibit 2"; Exhibit 2 is a phone photo. The Lead receives: B4 broken, declaration paragraph 6, quote "certified copy", against "Exhibit 2: one image page, no certification"; send back 1 of 2.
2. The signer's line 14 says "never plead negligence per se"; the complaint's third cause of action does. The Lead receives: D14 broken, with the heading quoted.
3. The notes say the collision was March 3; the complaint says March 8. The Lead receives: B5, both quotes and places.
4. A new letter's custom property holds the example matter's number. Nothing is filed; SMD gets a task with `hidden_value_inherited` and the row. The firm gets nothing yet.
5. The model is unreachable for 41 minutes. Nothing is filed; SMD is paged `checklist_unfinished`.
6. The Checker returns no findings, but its planted $4,117.20 went unflagged. The read is void, run again on the other model, plant caught, flow continues. Nobody is told.
7. The Supervisor says the demand closes "Very truly yours" and this signer's three examples close "Sincerely". The Lead keeps it, quoting the thread: "use my new closing from now on". Read 2 accepts, and memory gains a habit entry.

## 9. Retired at the switch

- In `result_check.run`: pass-on-second for format; the `document_sweep` skip; the note outcomes for attorney marks, preferences and `ssn_in_file`.
- `verify_gate` and `check_refuse.not_read` (`verify_not_run`).
- `check_exits`' unread notes.
- `verify_wait`'s "set aside and file".
- `check_bound`'s `stands` notes: `fact_stands_after_review`, `structure_passed_over`.
- The `facts_plants` note-only rate.
- `result_structure.py`, `result_structure_replay.py` and `result_verify.py`: the two switched-off checks, removed per the Captain's call.
- `result_sweep`'s refusing role.
- `exhibits.txt` as a Lead chore.
- `ops-monitor`'s `unfixable` list.
- `lead-brief.md` lines 116 to 153 (the judging rules, the rules helper, the planted-copy instruction): the peer deletes them; no sentence replaces them.
- The laptop monitor's post-filing review and hand filing.

### Critical Files for Implementation

- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/workrunner_adapters/result_check.py
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/workrunner_adapters/check_agent.py
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/workrunner_adapters/check_questions.py
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/workrunner_adapters/handover_from_worker.py
- /Users/scottdurgan/dev/ss-console/.claude/worktrees/main-alerts/operator/ops-machine/bin/ops-monitor
