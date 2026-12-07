# Piece 2 of the job-runner rebuild: discovery responses, start to finish

## For the Captain

- They will be able to: email the matter number, ask for responses to served discovery, and get a Word draft filed on the matter in their own format, every request answered in order.
- Why now: it is the most-asked work; of 75 real discovery requests, 73 were finished by hand and none was delivered clean.
- Requests covered:
  - First-draft responses to special interrogatories, production requests and admission requests: yes
  - Responses to form interrogatories: yes
  - In the attorney's own format and the firm's stated rules: yes
  - Caption from the court's filings, with differences from the record listed: yes
  - Client and attorney answers highlighted, verification and proof of service left blank: yes
  - A change to responses already delivered: yes
- Steps: four. The first, in the firm's own workspace: see what saved real requests exist, have the new runner read the served discovery on each (where the old one failed most), then draft and compare with what was delivered. Nothing is filed or sent.
- Not covered: serving, sending to the other side, and signing. A small share; the firm does these today.
- Your call: none now. What happens at a cost limit for this firm comes with step two, with real numbers.

## Context

The Captain chose "real work first" (2026-12-05): the next piece is the first real kind of work run start to finish on the new runner. The frame is piece 1 (`operator/workrunner`, ADR 0108, PR #4400, built and reviewed, merge held for a client job). This piece replaces map rows 2a, 2b, 3 and 4 with one row and moves "every request recorded and answered by code" after it.

Why this kind: on the client seat since 2026-11-06, drafting ran 66 jobs with 2 delivered first time. In 49 triage reports the largest cause was scripted reading of the served set and party matching (33 lines); the second was a check stopping the job. The client's ops workspace, an agent reading with judgment, finishes the same work. So reading and writing are declared agent steps, and everything a firm reads verbatim, and everything filed or sent, stays in code. The critique's main warning shapes the order: a rehearsal that ran on the old reader's leftovers, or behind brittle checks, would prove nothing, so the reading is tested alone and first.

## The contract (from /wired)

Sentence: a firm administrator emails the Operator the matter number and asks for responses to discovery served on it. In that thread they receive, once each, "Got it." and "Here it is."; the draft is a Word file filed on the matter, made in the firm's own library file, following its finished responses and stated rules; every request is answered in order with its text as served; answers the client or attorney must supply are highlighted; verification and proof of service are blank; differences between the court's caption and the practice-system record are listed. Nobody at SMD touches it; nothing goes to the other side.

Terminal seam: the response file on the matter in the firm's practice system (filed once, read back) and the code-written reply in the requester's own thread on the client seat.

What the firm was told (cited, never pasted; under `~/dev/engagements/operator/customers/ashton-price/`): the Word file in the attorney's format, asked by email with the matter number (`correspondence/332_*.md:23`); who may ask (`:25`); the caption from the court's filings and the differences listed (`:27`); built only from the file, unsupported answers highlighted, verification and proof of service blank (`correspondence/127_*.md:14`, `:29-34`); nothing to opposing counsel without a person (`agreements/service-agreement.md:125`); prepare-and-route (`:370`); all usage included (`:137`) and work past an allowance never carried on unasked (`:139`); no copy of matter files kept (`correspondence/10_*.md:60`).

Gates, backwards from the seam (owner agent unless said):

| #   | Gate                                                                                          | Closable                                                                 | Step   |
| --- | --------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------ | ------ |
| G1  | Reply in the requester's thread, once, code-worded, bound                                     | yes                                                                      | 2      |
| G2  | "Here it is." carries the file name and the count of highlighted answers as fields code fills | yes                                                                      | 2      |
| G3  | Filed once on the matter, read back                                                           | yes                                                                      | 2      |
| G4  | Filing a draft on the matter is preparing, so it needs no approver at this routine's level    | yes: the act is declared `prepare`                                       | 1c     |
| G5  | Document made in the firm's library base with no blank slot                                   | yes                                                                      | 1c     |
| G6  | The library holds an accepted base and example for this kind                                  | read in 1a (the workspace's read-only reach); if none, the firm is asked | 1a     |
| G7  | The firm's recorded rules are read by the kind                                                | port in 1c, adapter in 2                                                 | 1c, 2  |
| G8  | Every served request answered once, in order, text as served                                  | yes                                                                      | 1b, 1c |
| G9  | The served set is found by reading the matter's own files, never guessed                      | yes                                                                      | 1b     |
| G10 | Agent steps run under the cap, the memo and kill-and-resume                                   | yes (token counts recorded; dollars proven in step 2)                    | 1b     |
| G11 | Model key, per-job cap and a model adapter on the seat                                        | yes                                                                      | 2      |
| G12 | Cost limit for a kind the firm was told is not metered                                        | Captain's call, taken in step 2 with the token counts from step 1        | 2      |
| G13 | A request becomes a job of this kind, not an old drafting job                                 | yes                                                                      | 2      |
| G14 | No double answer beside the conversational or the old code-sent reply                         | yes                                                                      | 2      |
| G15 | Runner shipped and launched behind a per-seat switch, twin first                              | yes                                                                      | 2      |
| G16 | Release gate, drain and Machine stop know the new runner                                      | yes                                                                      | 2      |
| G17 | The "new kind" proof gate accepts this kind for the client seat                               | the Captain accepts the proof                                            | 4      |
| G18 | A seat can ask the workspace for help unattended                                              | built in step 3                                                          | 3      |
| G19 | Saved real cases hold the matter's ORIGINAL files, not only the old reader's extract          | unknown until probed                                                     | 1a     |

Endings: finished; waiting on the firm for an example, for which set, or for the served paper (the fixed question); waiting on help (the firm hears nothing new); could not after an unanswered question or help that did not come back; stopped by a person.

## Design

Four steps. Revisions are not a step: the frame re-runs a job keeping valid work.

1. **The kind, rehearsed in the client's ops workspace**, in three parts with a gate between each (below).
2. **On the twin.** Shipping inside the jobs tarball, a launch block behind a switch on only at `enforce`, the door from the existing request path, adapters (practice-system Doorway, Library over the SDK `LibraryStore`, Rules over the seat's rule store, Model on the seat's key), filing with read-back, replies through the broker's bound-reply verb, the step child's uid drop and memory cap, the cost-limit decision. One fictional request on the staging tenant end to end, and a re-run.
3. **Help with nobody involved.** The Helper adapter: a seat-to-workspace channel and credential, an unattended session with no permission prompt, hand-back and step-in result.
4. **The client seat switched on.** Config and gate probes; the next real request is the paid run under the hourly triage.

### Step 1a: the probe (one handoff, counts and codes only)

`ops-handoff ashton-price "<task>"`, run under `ops-job`, with its commands allow-listed beforehand so no permission question stalls it. It reports, per saved drafting case under the workspace's case folder (`operator/ops-machine/bin/ops-case-save:9`): whether the matter's original files are present (PDFs with their pages) and a full file listing, or only the old lane's extract; whether the delivered final is present; the set type by file name only. And, read-only through the workspace's own reach to the seat: what the firm's Document Library holds for responses (accepted base and examples by set type, counts only).

Gate to 1b: at least five cases with original files. If fewer, the cases are re-saved from the matters inside the workspace (documents never leave it) before anything is built, and the Captain is told the count in one line.

### Step 1b: reading the served set, alone

The smallest thing that tests the riskiest premise.

**Frame additions (each with a made-up scenario row first).** `workrunner/agent.py`, exported from `api`: `run_agent(ctx, *, brief, tools, max_turns)`, the one shared loop; each turn is one `ctx.model("t<N>", request)`, so every turn reserves first (`operator/workrunner/core/spend.py:60`), a settled turn replays free after a kill, and `ctx.should_pause()` runs between turns. The request is a neutral dictionary in the shape of a native tool-call exchange (messages, tool definitions, tool results), so the seat's adapter in step 2 passes it through and only the rehearsal's adapter translates. Kept files: `Ctx.keep(name, data)` and `Ctx.kept(ref)` under the state directory; tools return kept-file references, never page images inline, so a transcript stays small and a re-read does not re-pay later turns.

**The pack.** `operator/packs/law_ca/` (package `packs.law_ca`); it may import the standard library, `workrunner.api` and itself; never `workrunner.core`, a connector, `workspace_broker` or `runners.*` (a pack import-rule test). In 1b the kind `discovery_responses` has two steps:

- `survey` (code, fresh): the matter's fields, parties and file listing. It returns to later steps only what they should hash: the files that are not the runner's own output.
- `read_served` (agent, paid, checked). Tools over `ctx.read` only: `list_files`, `open_pages`, `page_image`, `search`. The agent returns VALUES; code decides.
  - Candidates: every discovery paper it found, each with who propounded it, on whom, its type, set number, date served and whether a response to it is already on the matter. Code applies the rules for which sets are owed (not ones our client propounded, not ones already answered, not the other side's responses); more than one owed set when the ask names none becomes the question `which_set`; none becomes `served_missing`.
  - For each owed set, per request: its number and start and end anchors on its page. Code copies the span from the page's text layer and strips margin tokens (pleading line numbers, footers, page-break hyphenation). There is no equality check against a model transcription.
  - A scanned page with no text layer: the agent transcribes it; code cannot verify it, so each such request is carried with a `read_from_scan` flag that code writes into the draft's notes. It is not sent to help for that alone.
  - A form set: the agent returns only the checked item numbers from the page image; code takes each item's text from a pack table of the public form.
  - The caption comes from a court filing the agent names (file and page); code copies it and lists every difference from the practice-system record.
  - Code checks: numbers form the sequence the set type allows (a plain run, or the form's own numbering) and match any count the paper states; the set type is on the pack's closed list, else help with `set_type_unknown`; the propounding party matches the caption read from the court filing, else help with `party_unmatched`.
  - A failed check retries once with the findings saved; the second failure opens help (`operator/workrunner/core/steps.py:236`).

**The rehearsal for 1b.** In the workspace, `python -m workrunner_adapters.rehearse --step read_served` over every saved case with originals: the real runner with a case-folder Doorway (read-only), the file stand-in responder, and a Model adapter that calls the workspace's own agent program in print mode with its tools off, translating the tool-call shape. Run under `ops-job` on the account last in the workspace's order, so it does not draw down the account hand-finishing depends on. Token usage per case is recorded in the reply's usage; no dollars are claimed.

Answer key for 1b: per case, the owed set(s), their type, number and parties, the request count and each request's text, written from the served paper by a key author that is an independent workspace session, not a builder and not derived from the delivered final.

Gate to 1c: on every case, the owed sets match the key; request count and numbers match; request text matches the key after the same margin stripping, with scans listed apart; no case ends by a guess. The result says plainly that it proves the reading and its checks, not the cost cap.

### Step 1c: facts, writing, the document (designed in outline; detailed after 1b runs)

Adds the steps `find_library`, `read_matter`, `write`, `render`, `file`; the Rules port (`ports/rules.py`, raising on "could not look") and `LibraryPort.base` and `fetch`.

- `find_library` (code): the firm's base and its examples of this set type; none asks the firm for one (`example_needed`).
- `read_matter` (agent): per request, the facts that answer it, each with file, page and quote. Code looks for each quote on its cited page; a miss does not fail the step, it leaves that answer unsupported.
- `write` (agent): the answer's words, and for objections a CHOICE from the objections found in the firm's own library examples, whose wording code inserts. Code highlights (yellow, as the firm was told) every answer with no supported fact, and the agent cannot remove a highlight. Then one independent read returns closed codes per response (`unsupported_statement`, `rule_broken:<id>`, `ok`); code highlights an unsupported statement and retries a broken rule once.
- `render` (code): builds the Word file in the firm's base; inserts request text, caption, parties, set title and numbering from `read_served`; the notes list caption differences and requests read from a scan. Checks: the file opens, no unfilled slot, request count and order.
- `file` (code): stages `file_document`, declared as preparing. In the rehearsal the case-folder Doorway writes to an out folder and adds the file to the listing, so a re-run behaves as it will on a seat.

Rehearsal for 1c: the same cases, plus one re-run with an instruction and one case with the ask stripped of its set name. Judging: code judges the document's fixed parts against the 1b key; one independent workspace session per case reads the draft beside what was actually delivered (the document finished by hand in the workspace, described as that) and returns per response one of four codes: same substance; highlighted where the delivered one answered; different substance; states something not in the file. Pass line: every code-judged item on every case; zero "states something not in the file"; the re-run redoes `write` and `render` only; and a limit on "highlighted where the delivered one answered" that is fixed in writing before the run, once 1a has shown the delivered documents. "Different substance" responses are listed for the Captain in plain words.

No new measuring tool: the key and the four codes are the whole of it, and the set is fixed.

### Named risks the build must handle

1. A saved case holding only the old lane's extract: not used; re-saved from the matter in the workspace (gate 1a).
2. Pleading-paper line numbers, footers and hyphenation in a page's text layer: stripped by code when it copies the anchored span.
3. A scan with no text layer: transcribed, flagged in the notes, listed apart in the result; never an automatic stop.
4. A form set (drawn checkboxes, items numbered 1.1, 2.1): the agent returns checked numbers; the text comes from the pack's table.
5. Two owed sets in one request: both read; in 1c drafted as separate documents with one filing act each.
6. Our client's own propounded set, or a set already answered, among the candidates: dropped by code's rules, not by the agent.
7. A practice-system party record that is misspelled: the caption from the court filing governs and the difference is listed.
8. A matter with 600 files: listing only at `survey`; the agent searches; `max_turns` and the cap bound it.
9. A kill mid-loop: settled turns replay free; at most one turn is redone.
10. Print mode returning a malformed tool call: the adapter retries once, then the case is reported as could-not-run, never as clean.
11. The subscription limit hit mid-run: the run stops and restarts later; replay is free. Print-mode runs are not covered by account failover (`docs/handbook/ops-machine.md:113`), which is why they run on the last account.
12. Document text inside the runner's state file and kept files: on the workspace volume for the rehearsal; its retention on a seat is settled in step 2 and added to the removal layers there.
13. Peer sessions fixing the old drafting lane (#4256, #4257, #4291, #4369, #4370, #4376, #4377, #4378): they touch nothing under `operator/workrunner`, `operator/packs` or `operator/workrunner_adapters`.

## Examples

Invented values.

1. Step 1b on a matter with one served set of 22 special interrogatories on pleading paper: the result lists one owed set, 22 requests numbered 1 to 22, each text copied from its page without line numbers, and the caption with no difference from the record.
2. A matter holding the other side's set, our own propounded set and our earlier responses to a different set, and an ask that says only "the discovery": code drops our own set and the answered one; one owed set remains, so no question is asked.
3. Two owed sets and an ask that names neither: the job waits on the firm with "I need something from you: which discovery to answer...".
4. A form set served as a scan: the result lists the checked items 1.1, 2.1, 2.2 and 6.1 with text from the public form's table.
5. A 9-page scanned set: 31 requests transcribed and flagged `read_from_scan`; listed apart in the result.
6. Step 1c, after delivery in rehearsal: "make the objections to 7 and 9 shorter": the same job, a new generation; the reading is kept; `write` and `render` run again.
7. What works today still works: `git diff --stat <base> -- operator/runners operator/templates operator/customers operator/hermes-smd-overlay operator/workspace_broker` is empty on every PR of step 1.

Before code, an Opus agent that is not a builder writes the made-up scenario rows for the frame additions and a fictional case folder (invented served text on pleading-style pages, a form set, a scan) with its key, for the pack's tests.

## The bill

Step 1b: two PRs (frame additions; the pack's reading with the rehearsal adapters). Step 1c: two PRs. Each waits one run of the operator checks, 22 to 35 minutes on recent main runs (`gh run list --workflow operator-substrate.yml`). Releases: none in step 1. Rehearsal cost: no added dollars; it uses subscription usage on the workspace's last account, bounded by the saved cases.

## Premises

| Premise                                                                                                                                                                                      | Evidence                                                                                                           |
| -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| Off-seat rehearsal: step 1 is a $0 rehearsal in the client's ops workspace on saved real requests against an answer key; the send path is proven afterwards on the release twin `ap-staging` | `docs/doctrine/agent-operating-doctrine.md:505`; probe `fly status -a hermes-ap-staging`: started, 1 check passing |
| Measured on real requests: 66 drafting jobs on the client seat since 2026-11-06, 2 delivered first time                                                                                      | `.claude/bin/lanes`, measured 2026-12-05                                                                           |
| Measured: of 75 real discovery requests, 73 were finished by hand and none delivered clean                                                                                                   | `operator/bin/miss-collect.py:5`                                                                                   |
| A saved case is a copy of the old job's directory plus the hand-filed final; whether it holds original files is NOT verified and is step 1a                                                  | `operator/ops-machine/bin/ops-case-save:9`                                                                         |
| Delivered work in a workspace is deleted after 30 days, so the usable set may be small                                                                                                       | `docs/handbook/ops-machine.md:119`                                                                                 |
| The frame reserves before every model call and replays a settled one at no cost                                                                                                              | `operator/workrunner/core/spend.py:60`                                                                             |
| The second failed check opens help; attempts default to 2                                                                                                                                    | `operator/workrunner/core/steps.py:236`; `operator/workrunner/core/declaration.py:225`                             |
| A fresh step's result feeds the hashes of the steps after it                                                                                                                                 | `operator/workrunner/core/steps.py:60`                                                                             |
| A pack outside the runner loads with no runner change                                                                                                                                        | `operator/workrunner/core/registry.py:60`                                                                          |
| The workspace's agent runs on the subscription accounts; print-mode runs do not fail over                                                                                                    | `docs/handbook/ops-machine.md:64`, `docs/handbook/ops-machine.md:113`                                              |
| An unattended workspace session at a permission question waits for a person                                                                                                                  | `docs/handbook/ops-machine.md:76`                                                                                  |
| Nothing of this kind exists on the new runner                                                                                                                                                | probe: `ls operator/workrunner/reference/kinds` shows paper, posting, quick_answer, scripted                       |
| The frame is unmerged; step 1 stacks on its branch                                                                                                                                           | probe: `gh pr view 4400 --json state` shows OPEN                                                                   |

Builders for 1b: an Opus answer-key author first; then the lead path (the fictional case folder through `survey` and `read_served` in the real runner with stand-in model replies); then two Opus builders.

Files each owns: A, the frame additions and their scenario rows (`operator/workrunner/agent.py`, `api.py`, the kept-file store, `core/child.py` and `core/executor.py` for the two new Ctx calls, the names-nothing test covering `agent.py`). B, the pack's reading (`operator/packs/law_ca/discovery/served.py`, `owed.py`, `margins.py`, `set_types.toml`, the public form's table) and the rehearsal adapters (`operator/workrunner_adapters/case_folder.py`, `model_cli.py`, `rehearse.py`). The lead owns `kind.toml`, `plugin.py`, the list edits (`operator/pyproject.toml`, `.github/workflows/operator-substrate.yml`, the pack import-rule test), the handoff task texts and the map.

The bill: 2 PRs for 1b, 2 for 1c, 0 releases, no added dollars.

## Verification

- `cd operator && uvx --with pytest-xdist --with pyyaml pytest workrunner/tests packs/law_ca/tests -q --numprocesses=4`: the frame's table with its new rows, and the fictional case folder against its key.
- The lead path: `python -m workrunner_adapters.rehearse --case <fictional case folder> --step read_served --state <tmp>` ends with the owed set and its requests equal to the key.
- Step 1a and the rehearsals: the handoff's results file, read with `ops-handoff ashton-price --results`, lists counts and codes only.
- The protected-path diff in example 7 is empty; the release classifier (`operator/bin/substrate-paths-changed.py`) says the changed files build no image and no bundle.

## Critic findings not adopted

| Critic           | Verdict (the critic's own line)                                                                                              | Top issues                                                                                                                                                                                                                                                                      | Not adopted, and why                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| ---------------- | ---------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Devil's Advocate | Proceed with fixes. Issues 1, 3 and 5 first: as written, a pass would not show the new runner reads better than the old one. | 1. The rehearsal's inputs are probably the old reader's leftovers, so the hardest question is dodged. 2. The Model stand-in is a third thing: neither the workspace's strength nor the seat's adapter. 3. Several checks will stop correct work, the second-largest past cause. | Issue 3, in part: for a scanned page the critic offered code OCR or declaring scans not covered; neither is taken. Scans are transcribed by the agent, flagged in the draft's notes by code and listed apart in the result, because the firm's served papers are often scans and leaving them out would narrow the main ask. Issue 4, in part: form sets stay on the Captain's list as covered, by the critic's second fix (checked numbers from the image, text from a table of the public form). Everything else in all ten issues is adopted: the probe for original files and the real library, the native tool-call shape with token counts, anchors and margin stripping in place of equality, unsupported answers highlighted instead of failing, the caption from the court filing, the page-setup check removed, the key written from the served paper, code owning which sets are owed and the highlights, objections chosen from the firm's examples, closed codes from the second read, the cost-limit key dropped from step 1, the corrected frame claims, kept-file references in transcripts, reading built and run alone first, and the workspace run under the job wrapper on the last account. |
