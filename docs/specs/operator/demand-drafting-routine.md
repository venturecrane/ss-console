# Demand drafting routine (on request)

> **Replaced.** This describes the first design, a task queued on the seat. A demand request is now handed at intake to the firm's ops workspace, where the Document Deliverables System makes and checks it (`operator/document_deliverables/README.md`). The act and the scope below still hold; "How it runs" does not. The firm's voice, skeleton and reference files named below left the repositories on 2026-12-31; its formats live in its Document Library.

**Status:** the runner is built, not yet deployed (2026-10-06): `operator/runners/tasks/tasks/demand/` (stages 1 to 8), the daemon's demand queue (`demand_work_kind.py`, its own slot beside the chronology), and the firm inputs in engagements `operator/customers/ashton-price/demand/` (voice, skeleton, prompts, house reference, `demand-firm.yaml` pinning each by sha256). The request edge (broker verbs, overlay tool, the skill's REQUEST and DELIVER modes) is built separately. The Captain decided on 2026-10-06 that the firm's own request is the go-ahead. Every figure below was measured on real matters between 2026-09-01 and 2026-09-24. Nothing is estimated unless it says so.

**What it replaces:** today a session drives the laptop drafting pipeline (archive: `ashton-price/tools/drafting`, `tools/medchron`) by hand. On 2026-09-24 that took 5 h 14 min for four matters, because the drafting stages themselves (about 25 minutes per demand) sat inside queue waits, seat-transport failures and rework. Why, and the evidence: `docs/runbooks/operator/incidents/2026-09-24-demand-batch-took-five-hours.md`.

## The act

A firm administrator asks the Operator, by email or through Claude, for a demand on a file. A time-limited demand to the at-fault driver's liability carrier, in the firm's own demand format and signed as the firm directs, lands in a folder on that matter, and the administrator gets a short reply pointing at it. When the file is not ready for a demand, a short coverage report lands there instead, and the reply says why.

**Terminal seam:** the document is in the practice-management system on the matter, read back by name and size (not an email attachment; the email only points at the folder).

## Scope

| In                                                                                                                                                                                           | Out (for now)                                                                                              |
| -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------- |
| The pre-suit time-limited demand to the liability carrier, in the firm's own house demand format (for the first firm: the in-house demand writer's `Demand.<Client>.docx`, see Format below) | UIM demands (a different instrument, sent to the client's own carrier). The first addition to offer.       |
| One demand per claimant; a multi-plaintiff matter produces one per client                                                                                                                    | Property-damage demands                                                                                    |
| A coverage report instead of a demand when the premise check fails                                                                                                                           | A litigation-stage demand in any format whose litigation variant the firm has not authored: the task holds |
| The settlement statement, which belongs to the settlement-statement routine: on request at any stage, built by script from the firm's own entries                                            | Sending anything to a carrier. The Operator drafts, and an attorney reviews and sends.                     |

**Signature:** by default the responsible attorney on the file, unless the request names another. Each firm authors its default.

## How it runs

A queued task on the seat's broker path, the same shape as the medical chronology (routine 11), **not** a turn inside the gateway. A demand reads the whole file and runs several model stages. The seat is 1 vCPU, and its gateway is answering the firm's staff (the one-shot rule, `operator/CLAUDE.md`). The task carries its own spend cap and a durable ledger, and it resumes after a failure (the chronology task's resume and hold fixes apply unchanged).

Stages, in order. Nothing paid runs before stage 3 passes.

1. **Pull.** List the matter's documents and fetch them by presigned link. The pull must include the bodies of email documents as well as their attachments: carrier letters often sit only in email bodies.
2. **Free preflight** (no model calls):
   - Extract text; detect pages that read as blank or junk (glyph-index text layers **and** control-character layers) and route them to page transcription now, not after a summary exists.
   - **Premise scan by name and subject:** acceptance, release, prior demand, policy-limits letter, denial, "lawsuit", litigation funding. Any hit is surfaced to the drafter as a premise fact before stage 4.
   - Read the Medicals tab and the insurer fields; flag a disagreement with the bills in the file.
3. **Premise gate** (the skeleton's Section 0: an identified carrier, coverage not affirmatively denied, no conditional limit stated, the right addressee). A failure produces the coverage report, and the task ends there.
4. **Summarise the record** in parallel, **streamed live** (not Batch), in chunks of about 120K characters.
5. **Compose** the demand (streamed).
6. **Audit** every factual sentence against the summary (live), then **repair** the flagged sections, then **re-audit**. The auditor receives the skeleton, so the firm's standing boilerplate is not flagged as invented.
7. **Render** into the firm's own demand file and **check the format** before filing: `house_docx.py` renders into the content-free copy of a firm demand, and `format_check.py` must pass (archive: `ashton-price/tools/drafting/`; in the runner, `tasks/demand/house.py` and `tasks/drafting/format_check.py`). The connector's generic `render_docx_draft` is not the demand renderer: its layout is not the firm's and it refuses the em dashes the firm's demands use.
8. **File and read back:** create the matter folder, register each file and upload its bytes, then poll until the stored name and size match.
9. **Reply** to the requester with the folder name and the items that need the attorney.

## Measured cost and time

|                            | Measured                                                                                                             | Source                                                 |
| -------------------------- | -------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------ |
| AI cost per demand         | $2.57 to $10, typically $5 to $9                                                                                     | drafting ledger, six real matters, 2026-09-01 to 09-24 |
| Compose                    | 5 to 7 min                                                                                                           | stage logs 2026-09-24                                  |
| Audit / re-audit           | 6.6 to 8.2 min each                                                                                                  | same                                                   |
| Repair                     | 1.5 to 3 min                                                                                                         | same                                                   |
| Filing and read-back       | about 1 min per matter                                                                                               | filing read-backs 2026-09-24                           |
| Summary, live and streamed | **not yet measured**: the live path failed on 2026-09-24 and every summary ran through Batch (4 to 43 min per round) | incident note                                          |

Target, to be verified on the first run of the built task: under an hour for four matters, with matters in parallel.

## What a large file costs (2026-11-06)

A demand's model cost follows the size of the matter file, and one file of about ten thousand pages was estimated above the per-task cap before anything was paid. Three things lower that cost without changing what the letter says:

- **A page the file holds more than once is read once** (on the seat's own demand run; its code was deleted on 2027-01-01). A file in suit carries the same records in several productions. Two scanned pages whose image is byte for byte the same are transcribed once, always. A text page whose words match an earlier page's is replaced, in the summarizer's input only, by one line naming where it was first read, when the firm sets `levers.fold_repeated_pages`. Every repeated page and its first location are kept in the task's `repeated-pages.json`; the extracted text files are not changed, so the quotation check and the review still read every page.
- **A firm may send the per-page and per-chunk stages through the provider's batch queue** at half the price (`batching.py`): `levers.batch_stages` names them (`vision`, `digest`, `condense`), and `levers.batch_over_usd` limits the queue to tasks whose pre-paid estimate reaches that figure, so an ordinary demand stays as fast as it was. A round in the queue usually ends within the hour and can take a day. The cap and the month's budget are checked against each batch's projected cost before it is submitted. A batch still in the queue when the wait ends stops the task as failed and resumable; the resume collects the same batch and pays nothing twice. The drafting stages are never queued.
- **An audit pass writes the cache of the digest once.** The first section is audited alone and the rest read its cache; before, each of the first calls in a pass wrote its own.

Not adopted: a cheaper model for transcription or summarizing. A capped sample on 2026-11-06 found it equal on typed pages and worse on handwriting and forms, where no later check can catch the difference.

## Commercial shape (first firm, decided 2026-09-24, pending the firm's acceptance)

Included in the monthly fee up to 25 demands per billing cycle; anything beyond that in a cycle is quoted before it starts. A coverage report counts as one. The firm's own volume, counted from its document names across all matters: about 26 a month over the last year, 16 to 35 a month. That count is an upper bound; the client file holds the detail.

## The low-limit watch (companion routine)

A list of the firm's files where the other side's carrier is on a client-authored low-limit list and billed medicals exceed a client-authored threshold, sent weekly to the administrator. It drafts only on the administrator's reply, never automatically at the threshold, because an attorney decides when a demand is timely. It reads fields only, with no model calls. Running weekly makes it a scheduled routine, so it runs only once the firm approves it; until then it runs on request.

## Format (2026-09-28)

The first firm's demands are its in-house demand writer's Word files, `Demand.<Client>.docx`: date, Attn block, RE block (Our Client / Your Insured / Claim Number / Date of Loss), a navy two-row "Time-Limited Policy Limits Demand" banner with the expiry, then Summary of Injuries (ICD-10 table), Liability, Damages (provider sub-heads, a specials table), Prior Records, Unique Pain and Suffering Analysis, Demand (Category / Description / Amount), "Cordially," and Exhibits, with a "Confidential / Settlement Communication" footer. Every demand SMD produced from 9/1 to 9/28 followed the single exemplar the firm named on 9/1 instead (rendered from `demand-999.1.md`), and on 9/28 the firm said "The format isn't similar to what we do." The firm was asked the same day to confirm that format as the standard.

An attorney may have a format of his own (2026-10-14: the firm sent one of its attorneys' signed demands, "Please use this as an example demand for all of Craig's cases"). The format follows the matter's responsible attorney: `demand-firm.yaml` `attorneys.<name>.format` names an entry in `formats`, which carries that attorney's own skeleton, reference `.docx` and shape (`layout: numbered`, rendered by `house_numbered.py`: a RE table, centered banner lines, a CASE DISTILLED heading, roman-numbered sections, bold-lead demand terms, an exhibit index table, and a footer naming the client and claim). An attorney with no `format` keeps the firm's default, byte for byte; an attorney with no row still holds; a variant the attorney's format does not author (litigation, for now) holds and says whose format lacks it. The title may read `Attorney for {client}`, filled by code from the matter record's client name, and an empty `initials` prints no typist line.

A demand in a filed action is the same house letter addressed to defense counsel (2026-11-06, read off the first firm's own letters on four cases in suit). The task reads the posture off the file (a court document's own words, or defense counsel of record) and selects the `litigation` variant, which a firm authors beside `pre_suit` with its own skeleton and shape. The variant's `re_vs` key makes `house.py` write the RE block as the action's caption over its court and case number, with the date of loss under them, in place of Our Client / Your Insured / Claim Number; there is no CERTIFIED MAIL line, the address block is counsel's, and the banner reads "Time-Limited Settlement Demand". The draft's front matter carries `caption` and `court` in place of `insured` and `claim`. The matter fields the task reads carry no court and no case number, so the attorney notes say those two were not checked against the matter record. A file in suit with no authored litigation variant still holds and says so.

The format is enforced, not remembered: the laptop pipeline renders through `house_docx.py`, and its filing script refuses any demand `.docx` that fails `format_check.py` before it writes anything (engagements #159). This routine inherits both: the seat task renders the same way, and the runtime acceptance test (build item 7) asserts `format_check.py` passes on the filed file, read back from the matter.

## Build items (from the 2026-09-24 incident)

1. `llm.py`: the `batch_call` live path streams (`llm.py:441` calls without `stream=True`, and the SDK refuses a 64K-output non-streaming request). Drafting requests use Batch for nothing.
2. Digest chunks of about 120K characters, in parallel.
3. One committed task entry point per demand, stages 1 to 9, replacing hand-assembly.
4. The free preflight, stage 2, including the control-character detector.
5. Seat helpers installed on the image, so no seat call sends a long command (`fly ssh -C` commands of about 3 KB hung repeatedly; ~500 bytes returned in seconds).
6. Batch ids carry a content hash (resume keyed only on a positional id served stale answers after the input changed); scoped repair can repair the letterhead block.
7. A runtime acceptance test: an administrator's email request on a rehearsal matter produces a filed demand, read back from the matter, that passes `format_check.py`.
8. The house renderer and format check on the seat image (the reference `.docx` and both scripts), with python-docx in the task's venv.

## Pitfalls already paid for

- Stopping an agent does not stop the background shells it started. Kill the process tree.
- A shared hand-rolled lock between two agents on one seat cost more than it saved. One owner per matter.
- A file's structured fields can lag its documents: a settlement accepted in writing months earlier, and bills never entered on the Medicals tab. The premise scan and the bill reconciliation exist because of both.
- The pre-delivery review holds on the system's own words in anything the firm reads, and the gap audit is something the firm reads. On 2026-11-06 a 10,590-page demand ran every paid stage and was held at the review on five findings, all in the gap audit's cells: "digest shows", "the digest", "in digest" for the record, the system's name for the summaries the model reads. The letter's repairs were already rewritten into the firm's words; the list was not. Now one rule (`gapaudit.firm_words`) rewrites both: every cell at render, and the list again as it is filed, so a list cached before the rule is corrected on resume rather than bought again; the output contract asks for the firm's words first; and the review's banned list also names the bill reconciliation's system name ("preflight").
- A review hold on the letter's content has a third road beside redo and release: SMD writes the findings in the audit's own shape at `data/repair-request-v<n>.md` for the draft the review read (`asked.py`), and the next attempt repairs exactly those sections, audits the new draft with every unchanged section's audit kept, settles and gates it again, renders and reviews afresh. Three more rules from the same night (2026-11-07): a marker the final pass writes never carries a cut-off sentence, a quotation or a cite (`finalpass.marker_why`; the whole reason goes to the attorney notes); and the system never calls itself "a model" in anything the firm reads.
