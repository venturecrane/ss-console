# Demand on the rebuilt runner: revised design (after critique; every point adopted)

The demand lane stays one lane: one row of sitting_lanes.LANE_JOBS on the shared driver; its runner job is the document kind `demand_letter`. Every content decision the old lane makes in code crosses as code. The model reads and writes prose; it never decides fit, variant, privilege, a figure, a record field or an absence.

## Order (copied from the old lane: demand/run.py:568-571, :515-528)

Lay-out (code, $0, in the workspace; the seat's plan read supplies the matter record, the firm's premise phrase lists, its domains, the client's addresses, the roster; the workspace runs the old lane's own modules, imported from the jobs runner as the negotiation sitting does):

1. Pull the matter; the pull's date is the gap audit's "as of" date; a sitting that resumes more than a day after the pull pulls again.
2. Extract each file's text and wall by sender and recipient.
3. premise.decide: carrier identified, coverage denied in writing, settled or filed.
4. premise.variant: defense counsel of record or a court paper -> litigation. Its third answer `unclear` (premise.py:199-204) is a declared stop for SMD, `demand_kind_unclear`.
5. signers.who_signs: the attorney the request names first, else the responsible attorney.
6. The demand figure from the request's words only.

Kind steps:
| library | code | skipped for gap-audit-only and coverage report; else the variant's slot must hold a base and a finished example, or ask `example_needed` |
| transcribe | agent, paid | pages with no text layer become text; nothing judged |
| wall | code | preflight.wall_printed_emails on transcribed header addresses; a file with no text and no readable header is held out and listed "Held out, not read" |
| bills | agent, paid | two independent reads per batch (provider, dates, amount, file, page); code admits an amount only where both agree; a disagreed amount is a highlighted blank and a note line; code computes the total |
| notes | agent, paid | cited fact notes per batch, only for a matter over ~400,000 characters; batches grouped by folder, at most 30 documents (gapaudit.BATCH_DOCS) |
| draft | agent, paid | prose on the firm's base after its example; handed code's admitted bills table; puts code-given tokens where client, date of loss, claim number, carrier, addressee, signer and demand figure go |
| fill | code | writes each token's value from the seat read; a blank record field or unstated figure becomes a highlighted blank |
| gap | code + reads | for every provider the reads named, code searches every file's text for the name and prints "named in <file>, no records found" or "N files have no readable text"; refuses a not-found row for any provider in the letter's bills table |
| check | agent | advice only, filed as the note |
| file | code | files once, read back |

Coverage path: when premise.decide fails, code writes the Coverage Posture Report (premise.coverage_report), no demand drafted; one independent check run reads the report against its quoted sources and can only stop the filing (`coverage_disputed`, for SMD), never writes a fact; a filed report is a delivery in the coverage_* sentences.

## PR 1 (this build): the kind and its practice run; no seat change, nothing switchable

- New packs/law_ca/kinds/demand_letter/{kind.toml, notes.toml, plugin.py} (copy the shape of mediation_brief/legal_memo/discovery_set).
- New packs/law_ca/demand/{job.py, briefs.py, bills.py, gap.py, fill.py}.
- packs/law_ca/documents/job.py: Spec.hold_codes joined with code_checks.HOLD.
- New runners/jobs/jobs/demand/workspace_layout.py: the lay-out above over a folder, lifted from run.py's free stages so both routes share it (the old lane must behave exactly as before).
- workrunner_adapters/rehearse_job.py: --kind demand_letter on its default subscription worker (rehearse_job.py:280).
- Code checks before filing: every token placed, none remains; every bills amount admitted and total is code's sum; no run of 8+ words from a walled file appears unless the same run also appears in an unwalled source (gate.py:75-88 class); no markup, placeholder, PROTO tag or system word as text; every asked deliverable exists under its code-given name; no gap row contradicts the bills table.
- Unit tests: lay-out on made-up folders (each premise gate, each variant answer, the wall, held-out files), bills agreement, gap sentences, fill, the exempted run.

## Later PRs (not this build)

PR 2 seat hand-over: demand_ledger release edge ("running","submitted") and _used also counts state='delivered'; demand_verbs DEMAND_JOB_{LANE_HELD,PROGRESS,RELEASED}; reply_text sends a demand delivered by workrunner in code; jobs/demand/{workspace_job,plan_by_workspace,deliver_by_workspace}.py (coverage_report: true for the coverage path); workrunner_adapters/{seat_demand,demand_sitting}.py and the sitting_lanes row; lane_sitting asks_firm; seat_job open_wait and picked_up take the lane's state path and key (home/state/<lane>/state.db, key job:unit); SeatDoorway files on file_to; lane_python NEEDED["demand"]; dry_sitting --demand; candidates DEMAND WaitingLane and open takes of any age; audit vocabulary, producers, portal language, goldens. Stopped-demand notice to the firm: the Captain's call.
PR 3 switch: lane-proofs.yaml and workspaces.json, gated on a seat probe (counts only) that each variant's library slot holds a base and a finished example.

Firm sees (by code): ack as today; "I need something from you: " + example_needed once (gap-audit-only never asks); no answer in 7 days: the runner's tick ends the job, seat row failed question_unanswered, SMD paged, nothing more to the firm; delivered: delivered_matter.demand(row) (figure reserved to the attorney, :87-90); coverage report delivered: coverage_client or coverage_library sentence.

Risks: a demand slot with a prototypes file and no finished example (switch probe blocks); a premise phrase list with a new false case (10-07 denial gate read the Operator's own draft; 10-09 settlement gate read a med-pay notice); a scanned email whose transcribed header is garbled (held out, listed); gap-audit-only and filing to the library matter need their own tests; two reads disagreeing on many amounts (many blanks, long note).

## Captain's call (2026-12-09): a stopped demand says nothing to the firm while SMD helps.
