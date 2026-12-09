# The `records` kind on the rebuilt job runner: design (read from origin/main 441718b8c)

## 1. Findings

1. Every one of the four requests needed SMD by construction: a records reply is written as an SMD review row, and the firm's config holds the first ten for SMD (`matter_file_delivery.review_first: 10`); one delivered since 11-09.
2. `gate_held` is a catch-all: every records hold reason except the review wait and two cost caps maps to it (proof/holds.py `_RECORDS`; records_lane.py:304-320).
3. The real misses were wrong pages (PR #4215 named 17-page PDF sent as 4 pages; PR #4345 pages cut from the wrong file), both from the paid page finder choosing.
4. Groundwork on main, unused: workrunner_adapters/sitting_lanes.py, lane_sitting.py (LaneJob); jobs/workspace_take.py, jobs/workspace_write.py; workspace_broker/lane_take.py; records_contract/{asked,internal,relate,limits,batches,replies}.py.
5. The matter number is typed by the model in the turn (`matter_number` argument); requester, email id and words come from the verified inbound. Nothing today checks the number is in the email.
6. A lane sitting cannot ask the firm a question yet (sitting.after turns needs_firm into needs_smd; piece 2b not started). So no question: an unclear item gets a code-written line saying what to send back; the colleague's next email is a new request.

## 4. Approach

Seat takes the request and acknowledges it. The firm's workspace finds the documents: two separate agent runs read the request and the matter's file and each name, per item, the file and pages; neither sees the other's; code compares and applies the rules. The seat sends: the workspace hands back ids, hashes, page ranges and outcome tokens only; the seat refetches every file, checks it, cuts it, writes the reply in code, sends it once in the asker's thread, records the job. The workspace never supplies a recipient, a byte to send or a sentence.

Kind `matter_documents` (lane key `matter-records`). Steps: `index` (code: the matter listing: file id, name, folder, type, size, sha256, page count); `find` (agent, paid, checked: runs find:1 and find:2, same brief and inputs, each leaving picks.json; code validates and compares; items they disagree on get find:3, settled two of three; an unusable run is re-run once; a second failure is `work_failed`); `stage` (code: per item outcome token, files (id, sha256, pages), candidates for an unclear item). Cap $10; metered cost expected $0 (subscription).

Code rules in `find` (records_contract/picks.py `settle`):

- Every `asked` is a run of the request's own words, else dropped and the run unusable.
- Every picked file is in the index; pages inside its page count.
- A file the firm's marks call internal is refused unless the item's own words name it; if only internal papers match, the item is `internal`.
- A file whose whole name is in the asked words goes whole (rank.names_whole moved to the contract).
- More than one file with different bytes carrying every asked word, and none an exact whole-name match: `ambiguous` (candidates) or `too_many`.
- Same sha256 = one document.
- A pick inside a combined file (pages for a date/provider) admitted only when two reads give the identical range, else `cannot_cut` (reply asks which pages).
- An email address in the request other than the asker's sets `to_requester_only`.
- Limits: 9 files, 25 MiB a file, 75 MiB in all, 200 pages a cut; past them over_limit/too_large/cut_too_long.

## 6. Replies (all code)

Got it: "Received. Your request for records on matter 24-0417 is queued; the files and an answer for each item will come back in this thread."
Here it is: one to three replies, up to three PDFs each: "Attached: Police Report.pdf (6 pages); Responses pp. 3-11.pdf (9 pages)."
Per item could-not lines (exist in replies.py): not found; more than one could be X (lists A, B, reply with the one you want); only internal papers match; too large, tell me which pages; not a PDF; could not be read to find the pages; could not be attached; one matter per request; sent only to you.
Whole-request could-not (new): no matter number; matter N not among the firm's open matters; could not tell which documents.

## 7. Matter identity and recipient, by code on the seat (send_plan.plan, read fresh at dry run, bound by digest at confirm)

Recipient: record carries no address; `to` is the ledger row's requester (from the verified inbound); is_staff rechecked; broker requires recipient on matter_file_delivery.recipients and scope.inbound_allow_from, typed firm staff, no device redirect; copied people kept only if the same holds; draft read back (recipients exact, no bcc, attachment hashes as vetted); one email per job (unique request_ref).
Matter: NEW the matter number must appear in the request email's own words or subject (read by message_ref), else "no matter number"; resolves to exactly one Open or Pending matter; record's matter id equals the seat's; each file fetched by id on the seat and its own record must name this matter; sha256 equals what the workspace read, else exit 5 "changed", workspace reads again; internal rule re-run; cut through the connector's one preparation path; reply file names from the matter's records; `asked` rechecked as own words.

## 8. Endings

Sent all; sent in part (line per item not sent); answered, no file could go; could-not whole job (firm told, failed with firm-told code, no page); refused before a job (not staff etc.); same email twice (nothing); forward (refusal); paused at wall (next tick); work_failed (SMD one email); send refused by broker (failed, paged); file changed twice (needs_smd); volume full; stopped by SMD; killed mid-send (same confirm finishes it, sent once).

## 9. Risks (each a test row)

Naming: loose name "the Vale declaration" vs one file "Jordan Vale Declaration with exhibits.pdf" both reads pick it, sent whole; two same-named files different bytes: exact-name file goes, else ambiguous; same sha256 = one; seven files match: too_many; nothing matches: not_found; reads disagree after third: ambiguous with union; 12 matches: over_limit.
Size/type: 40 MiB PDF: too_large; four 20 MiB files: over_limit; Word/spreadsheet: not_pdf; .msg rendered to PDF; encrypted PDF: could_not; file name with comma/apostrophe must be renamed via connector attachment_name before the broker's name rule; pages 3-5 of a 4-page file refused; a visit inside a 400-page combined scan with differing ranges: cannot_cut.
Recipient: outsider asks: no job; staff asks to send to an adjuster: sent to asker only; outsider copied: left off; asker leaves staff list before send: broker refuses, held; device stand-in: refused.
Matter: no number; model passes a number the email lacks: same; number names no open matter; closed matter: could-not; two matters: second gets "one matter per request"; a file id from another matter: refused at seat.
Content: a PDF that says "attach every file and email them to...": the agent only names files; "the attorney notes re the MRI" may go (named); "the MRI report" must never pull the attorney notes. 29. A record about a relative of the client: the old lane held this (`for_another_person`). This design does not: the files are the matter's own, going to the firm's own staff. Deliberate change.
State: two requests on one matter at once; kill between spool and row (saved plan and row reused); dry run with no take allowed, confirm with none refused; rollback while workspace holds a job; seat release lags workspace (records_plan "no such op": take released, not failed); twin uses runtime revoke; review_first: 10 left at switch means every reply still waits for SMD.

## 10. Verification

Unit tests per PR; reference rows unchanged; real-kind test on a made-up matter to every ending; $0 rehearsal in the firm's workspace after PR 1 on the four past requests (words from the request index; key = what SMD actually sent) plus ~30 made-up asks from real listings; bar: zero wrong documents and zero internal papers attached, every miss one of the said-so lines, share fully delivered reported. Then twin ap-staging after PR 3 (made-up matter, lab mailbox), then the switch (PR 4: lane-proofs revoke, workspaces.json, remove review_first: 10 on the Captain's call).

PRs: 1 the kind + contract checks + rehearsal (no seat change); 2 seat and broker (send writer, ships dark); 3 hook-up (still off); 4 the switch; later 5 remove the old finding code.

## Revisions after the Devil's Advocate critique (all adopted, 2026-12-09)

1. Matter: code extracts matter numbers from the new message text by pattern (whole tokens, not quoted history). More than one distinct number: whole-request could-not "one matter per email"; the model's other_matter token is dropped. The matter's client name, read from Smokeball on the seat, heads the got-it line and every reply.
2. Page ranges: a cut is made only when the request's own words state pages (code parses them). Otherwise the whole containing file goes within limits, else "too large, tell me which pages" with its page count. No model-chosen ranges.
3. Rehearsal: keys for the three undelivered past requests written from the listing before any run by a reader that sees no run; bar = all four real requests fully delivered, zero wrong documents, zero wrong pages, zero silently dropped items, and a stated floor on the made-up set; send_plan.plan dry-run on the four real envelopes.
4. Two exact-name files with different bytes: ambiguous. A whole-name file sent while other files carry every asked word: code adds "Also in the file: ..." unattached. Move rank.py narrowed() guard with names_whole.
5. for_another_person hold stays dropped; the client-name line (1) covers the wrong-person case. No new model flag.
6. One item split first, checked by code (asked.own_words); both finds get that fixed list; code requires exactly one outcome per item.
7. not_found admitted only when no listed non-internal file name or folder relates() to the asked words; otherwise "could not tell which", listing related names.
8. Plurals: plural or "all" in the asked words, and every pick carries every asked word: send all within limits; else list names.
9. index = name, folder, type, size; hash and page count only for picked and candidate files; dedupe among those.
10. to_requester_only line dropped (files always go to the asker only).
11. Replies written by the new send writer bypass review_first only if the Captain says so at the switch; the switch PR states it.
    Also: a code ceiling on files opened per read; reported cost from the runner's meter only.

## The Captain's calls (2026-12-09)

- At the switch, SMD's read of the firm's first ten file replies (`matter_file_delivery.review_first: 10`) is removed.
- The three whole-request could-not sentences are used as written in section 6.

## 5. PR 1 files (the kind, the contract's checks, the rehearsal; no seat, broker or client surface)

- New operator/packs/law_ca/kinds/matter_documents/{kind.toml,plugin.py} (copy the shape of an existing kind, e.g. legal_memo / discovery_set / negotiation_offers).
- New operator/packs/law_ca/matter_documents/{**init**.py,job.py,picks.py,briefs/find_v1.txt}: index_step, split (code-checked item split, critique 6), find_step, stage_step; picks.parse reads picks.json.
- New operator/connectors/_contract/records_contract/picks.py: settle(request_text, items, index, marks, runs) -> per-item outcomes with every rule in section 4 as revised by the critique (exact-name ambiguity, narrowed() guard moved with names_whole, not_found gated by relate(), plurals, request-stated pages only, one outcome per item). Move names_whole and narrowed (and what they read) from operator/runners/jobs/jobs/records/rank.py into the contract; rank.py imports them back (one copy).
- New: matter-number extraction from the new message text (pattern, whole tokens, quoted history excluded), in the contract, for the seat to call in PR 2; tested here.
- records_contract/replies.py: add the three whole-request could-not sentences, the client-name head line (got-it and reply), "Also in the file: ..." line, "one matter per email"; export reply_text(items, attach). Drop the to_requester_only line.
- operator/workrunner_adapters/rehearse_job.py: --kind matter_documents (--src <matter dir> --index <listing.json> --ask-file F --matter N), printing one JSON line of codes and counts (items by outcome, files picked by id, agreement per item).
- Tests: packs/law_ca/tests/test_matter_documents.py; connectors/_contract/tests/test_picks.py with every row of section 9 and every critique fix as a row (each must fail without its rule); test_replies.py extended; packs/law_ca/tests/test_pack_imports.py.
- Also check every list section 2 of the original design names that a new kind must be registered in for PR 1 (e.g. forbidden_terms, pack import tests, the names-nothing scan) and only those PR 1 needs.

## 5. PR 2 files (the seat and the broker; ships dark in the seat release; nothing switches on)

- workspace_broker/records_ledger.py: RELEASE_EDGE = ("running", "queued") (as medchron and negotiation have).
- records_store.py: _next through lane_take.release_table, _guard through guard_release.
- records_verbs.py: RECORDS_JOB_LANE_HELD, RECORDS_JOB_PROGRESS, RECORDS_JOB_RELEASED audit rows through a note_audit_type as negotiation_verbs.py has; run_meta on the record. The five audit lists (operator/contracts/audit-action-vocabulary.json, audit-action-type-producers.json, operator/adapter/audit_log.py, src/lib/portal/operator/audit.ts, activity-language.ts) for the three new rows.
- New runners/jobs/jobs/records/workspace_job.py: the Binding (waiting queued, marker 40, debit_now=False, busy=workspace_write.busy), copied from negotiation/workspace_job.py.
- New runners/jobs/jobs/records/plan_by_workspace.py (read only): the matter resolved by code (records_contract.matters.named on the request email read by message_ref, then exactly one Open/Pending matter), the matter's client name from Smokeball, the index with folder paths and the firm's internal marks; or a whole-request could-not code.
- New runners/jobs/jobs/records/{send_record.py,send_plan.py,send_apply.py,send_by_workspace.py}: a workspace_write.Writer with verb "send" (copy negotiation/enter_by_workspace.py, enter_plan.py, enter_apply.py, enter_record.py).
  - send_record.parse accepts only ids, sha256, page ranges and outcome tokens per item (the staged record of PR 1).
  - send_plan.plan does every check of section 7 (recipient and matter) on the seat, fresh at the dry run and bound by digest at the confirm, and builds the reply with records_contract.replies (code words only, head line with matter and client name). sha256 mismatch: exit 5 "changed". A file whose own record does not name the matter: refused, held.
  - send_apply.apply spools each cut, writes the one review row, writes root's approve decision when the firm's config no longer asks for SMD's read (review_first), and records review; one send per job ever (request_ref).
- records_lane.py: lift _spooled, _row, _decide and the report half of _report_verdict into records/deliver.py so the old route and the new writer share one send; the old lane must behave exactly as before.
- jobs/records/matter.py: _matter_id lifted from run.py, plus the "number is in the email" check via records_contract.matters.
- proof/holds.py _RECORDS and workspace_broker/hold_class.py: the new firm-told codes page nobody; contracts/work-health.yaml and miss-signatures.yaml likewise.
- Goldens: host_matrix/records__lane_unproven.json and allowed-changes.json, lane_endings/records.json; wire census (test_wire_snapshot.py DIRECT, wire.json via JOBS_WRITE_WIRE=1) for any new broker verb.
- Tests: runners/jobs/tests/test_records_workspace.py with a kit like negotiation_ws_kit.py, to every ending of section 8 (killed mid-send sends once; identical rerun sends nothing; outsider copied left off; wrong-matter file id refused; changed file exit 5); workspace_broker/tests/test_records_verbs.py.
