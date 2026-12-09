# Design: the `note` lane on the rebuilt runner (from origin/main 911ecfd3c)

A note stops being a lane with a wake and a model turn. It becomes one root-only, idempotent broker call on the seat, `note_send` (operator/workspace_broker/note_verbs.py), which runs today's `note_preview` checks fresh, compares the digest, records the row and sends the recorded words itself through the existing bound-reply path (reply_binding.reply_verb, as job_notes.send_verb already does for drafting). The new runner reaches it from the firm's workspace through one seat op. SMD's hand notes use the same op from a small command in workrunner_adapters (note_by_hand). Then the old command, lane, job dir, wake, skill and overlay tool are deleted.

Findings: (1) On ashton-price a model can change a note's words today: reply_text.refuses() holds a reply to fixed wording only for code-sent kinds, held replies, or fixed_wording: enforce; note_job is none, and the seat has no fixed_wording key (observe), so the model's words are sent and recorded wording_differs. (2) note_by_smd.run calls note_record then writes the job dir carrying the wake; if ssh dies between, retry gets "already recorded", seat_calls._note maps to asked: already, the job ends asked_firm and waits a week with nothing sent (inferred from code order).

note_send, ROOT only:

1. Look up an existing row by (request_ref, text digest); if one exists skip to 4.
2. Else run preview() unchanged and require confirm == digest.
3. Run the _unproven filed check, ledger.create, write NOTE_JOB_RECORDED, unchanged.
4. Send delivered_matter.stored(row) (words plus "Thanks,") through reply_verb with an HTML body built in the broker (escaped paragraphs with <br>, a twin of the overlay's job_reply.plain_html; a bare comment collapses newlines, ss#2489).
5. Answer sent (with located) | already_sent | unknown | refused | failed, always with job_id; for a claimed key read bound_replies.outcome so unknown or still-claimed is never reported as sent.
   note_preview stays. The hand-filing gate (jobs/hand_filing_gate.py) moves into the broker's check.

Words locked on every seat in PR 1: reply_text.refuses() gains kind == "note_job". In the removal PR, gateway verbs msgraph_reply_bind/msgraph_reply_bound refuse kind note_job outright.

Runner ask: seat_calls.op_ask keeps its signature; body becomes Graph id lookup then a stdlib script run as root on the seat speaking one JSON line to the broker socket (note_preview, then note_send), long socket timeout (BrokerClient defaults to 5 s). The retry-confirm step becomes calling note_send again. ask_firm maps sent/already_sent to asked_firm:<code>; unknown/refused/failed to needs_firm:<code>. A new nullable `origin` column on note_jobs holds workrunner:<seat job>:<wait id>:<code>; an existing row whose origin names a different wait ends needs_firm.

Hand note: python -m workrunner_adapters.note_by_hand --seat-app hermes-<slug> with --recent, --dry-run, --confirm, same printed dry run as today; reads filed documents in the workspace; looks up matter numbers through the connector on the seat (CLIENT_NAMES_SCRIPT pattern).

What the firm sees: same words, "Thanks,", thread, copies, new-email rules; arrives in seconds; a numbered/bulleted list arrives as plain lines (Captain's default: accepted).

Endings: refused at preview/confirm (nothing recorded); sent located; sent not located (reply_not_in_sent_items page); already_sent; unknown (never resend); refused at send (recorded, can call again); failed before POST (safe to call again); no answer (call again, converges).

Risks: outside address (broker checks unchanged; note_send passes no `to`); root-sent NEW email via dispatch_transmit with the skill:smd-note fence lane unproven from root (prove on ap-staging before PR 2); lost answer (idempotent repeat); seat release mid-send (claim at POST; repeat answers unknown, no resend); workspace release mid-ask (next run sends the recorded row); two notes on one thread (different words send twice as today; same words once ever; origin check); workspace ahead of seat (broker verb ships first, runner switches only after seats report it); pending wake at removal (PR 3 gate: no note-jobs/*/daemon.json with wake.pending on any seat; leftovers sent by note_send by id); delivery_proof.LANES and DELIVERY_PROOF_LANES come from job-lanes.yaml, so "note" must stay an alert lane explicitly after the note: entry goes; question older than 14 days refused, needs_firm.

PRs: 1 the broker (note_send, HTML body, origin column, hand-filing gate in broker, words locked for note_job, note_by_hand and its seat op, tests against the ledger goldens; prove both modes on ap-staging; old path untouched). 2 the callers (op_ask/ask_firm switch; runbook docs/runbooks/operator/smd-note.md rewritten; gate: note-authoring seats report PR 1's commit). 3 the deletion with a probe of every layer (job-lanes note: entry and six generated copies; note_by_smd.py, note_lane.py, lanes.py entry, templates/jobs-runtime.sh import check, hand_filing_gate.py, host-matrix note cells/goldens, test_note_by_smd.py; entrypoint-lanes.sh note-jobs dir and seat-checks.sh note-jobs-dir-root-only; broker note_record, gateway half of note_job_status, note branch of _verify_scheduled; overlay hermes-smd-lanes/note.py and entries in action_classes.py, provenance.py, capabilities.py, turn_sources.py, jobs_client.py, relay_checks.py; operator/skills/smd-note/ and rows in output-classes.yaml, skill-text-blocks.yaml, skill-summaries.ts; settings.scheduled_recipients moves from the skill entry to a seat-level authored key in ashton-price and ap-staging (validator + parity, ADR 0094)). Kept: note_jobs table, NOTE_JOB_RECORDED, note_job reply kind, note_preview, note_identifiers, note_filed.

## Revisions after the Devil's Advocate critique (all adopted, 2026-12-09)

1. Keep the note branch of _verify_scheduled. The seat-level recipients key ships in PR 1 with all three readers (note_verbs.note_recipients, reply_scheduled._authored_recipients, participant_fence facts.lanes["skill:smd-note"]) reading either home; the skill entry is removed only after every note-authoring seat reports that commit.
2. PR 3 gate is on the ledger: every note_jobs row has a bound_replies outcome of sent or unknown, or a recorded disposition; list the rest for a person. No send-by-id entry.
3. One lock per note row inside note_send: a repeat waits behind the first call and reads its settled outcome. already_sent only from outcome sent.
4. Skip preview only when the key already has an outcome. A recorded-but-unsent row runs preview and confirm again; store the digest on the row beside origin.
5. The word lock for note_job moves to PR 2 with the caller switch (or the bind carries the text for note_job in PR 1); PR 1 leaves the old path's behaviour unchanged.
6. ask_firm decides on the send outcome: sent (whatever the origin) is asked_firm. origin is used only for the unsent case in 4. NULL origin (hand notes, pre-PR-1 rows): treated as no wait to match; sent is asked_firm.
7. The hand-filing gate goes in note_send step 3 only; preview returns it as a field (the dry run is not refused). A failed read of requests.db refuses, never passes silently; prove the broker's read on ap-staging.
8. Refuse the template tokens <name> and <file name> at preview, or compare note text by equality, not the slot matcher.
   Also: note_by_hand extracts filed text from the bytes it hashes (code owns that the text came from the file). PR 2 refuses gateway note_job binds once the ledger gate is clean.
