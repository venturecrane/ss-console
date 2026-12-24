# Decisions on the designs (the lead's, 2026-12-23)

Builders follow this page where it differs from a design page.

## Checklist and Supervisor (from checklist-supervisor-critique.md; all fifteen faults accepted)

1. Price each read at its typical cost. The cap is per request across rounds. Over the cap, the cheapest-to-lose properties end "not verified"; the cap never makes a hold. A profile-line read gets only the paragraphs code maps to it; the cross-file read gets only files the Lead drafted.
2. A reply staged after a late email goes through the same flow with a reply-only list. There is no "goes as written" branch.
3. The gate reads only `ready.json`, written by the flow, over every file's sha and the reply's sha. The Lead's own check runs code items only and writes nothing the gate reads.
4. Every READY attempt counts. Unchanged bytes after a send-back end that property at once. At most four send-backs per request.
5. Counters are per (property, item). Every reasoning "broken" is confirmed on the other model before it goes back. The Lead may rebut any finding with a quote code can verify; one tie-break read settles it.
6. The Supervisor's second read answers only "is each first-read finding resolved" plus changed paragraphs. A new finding on unchanged text is not a hold. A "missing" finding is validated by its `against` quote. The reply names the drafted documents and counts the exhibits.
7. Every reasoning property has a plant (decoy profile lines, one mismatched exhibit sentence). Plants are judged per document. A second miss makes the section "not verified", not a hold. The check for our own marks runs before its scrub.
8. Hidden values are overwritten by code at staging: no hold, no Lead. Another person's page is a send-back. A time-out is a retry from the cache; hold only after 40 minutes with no new answer. Layout differences that code cannot settle go to the Supervisor as "not verified". A copy asked for by the thread is allowed; the thread's named folder wins. Exhibits are never compared with each other. A correction resets the counters.
9. "Not verified" for a fact only when the matter has no readable page at all; one unsupported fact is a send-back. An authored file with no readable units is "not verified", never a pass. Authored versus exhibit comes from the build record, never the file name.
10. A new runner is written for reasoning items. Reused from today: `check_call`, `Unit`, `Material`, the cache. Not imported: `check_agent.check`, `ask_question`, `verify_gate`, `check_refuse`, `check_bound`, `verify_wait`, `verify_statements.statements` as is. Fact leads are seeded by code's own search of the matter. Revisions are read like any document.
11. The Supervisor is given: the reply, the target folder and matter listing, the typed matter fields, for a revision the base file and the diff, the matter's papers and saved emails (supervisor-review-loop.md step 4), and the last delivered rows for this matter and sender. It is not given the whole profile, only lines the Checker answered "does not apply" or "not verified". Each finding is marked W (wrong or false) or B (judgment); only W goes back.
12. Supervisor memory holds only `miss` and `sibling`, as pointers plus one sentence, on the client's volume, purged by matter, written under a lock. Habits are proposed User Profile lines, never memory. A firm revision of a delivered file writes a `miss`.
13. The flow owns the wait: one mark per step with an attempt count; a "same result, still waiting" return before anything is cleared; the Checklist runs detached from the tick lock; endings are read from `outcome.json`, never a typed list in the monitor. Supervisor spend counts toward the request's ceiling.
14. No pack name, lane name or kind is typed into the control. Models and "is this an exhibit" come through the pack interface and the build record.
15. No counters, weekly counts, or rate notes. The Proof Bench scoreboard is the only measure.

## Intake (intake.md accepted, with these)

- The verdict carries `intake_class` and `act`; the Coordinator stores both on the record and on a small ids-only projection file the gate reads without a socket.
- "The seat outgrew its class" has one home: the gate's blocked-call signal to the Coordinator (`outgrew`).
- A new conversation that carries the same ask as an open record: decided after the Coordinator critic answers.
- Automatic mail is dropped by one function shared with the seat-side drop.
- A work request typed in the administrators' chat stays on today's submit tools until chat has its own record; outside this build.

## Corrections and the switch (corrections-switch-over.md accepted, with these)

- The switch: git holds a ceiling; "on" needs a deliberate runtime act on the seat. A merge never flips it. One switch per firm; the workspace learns it from the seat.
- The clock lives in the root config applier loop, which runs on every seat.
- `filed -> closed` with why `corrected` is added for correction records.
- A corrected file the firm has changed since is never overwritten.
- Captain's calls, not yet asked: whether a correction ever sends a message; the count that retires the old route.

## Later the same evening

- Supervisor: supervisor-critique.md is accepted whole and replaces items 6 and 11 above where they differ. Findings carry `mark` W or B; code accepts a W only with a quote it can verify; `accept` is derived by code (no verified W remains); the read continues while the W set shrinks, holding when the same W survives two fixes or at four send-backs. Code diffs between reads and sends back any change outside the faulted paragraphs. The Supervisor is given the matter's papers as text, its saved emails, rendered pages and a resolved-style dump of both the finished files and the examples. Its spend and wall limits are priced on the Proof Bench before any number is set.
- Intake: intake-addendum.md is accepted. Form is `intake/2` with `joins` and `relation`. The Coordinator keeps a conversation id on each email so a joined conversation resolves to its record, carries a `related` fact, and the reply door answers in the thread of the requester's latest email.
- Proof Bench: row homes carry no document kind, so the save tool classifies each kept row on the workspace by reading its own task text there; nothing leaves the workspace but the kind key and the row code. Oldest kept rows are swept about 01-08, so the first save runs before then.

## Hand-off Coordinator (hand-off-coordinator-critique.md; all fifteen faults accepted)

1. A request is closed only as delivered, answered, nothing asked, already answered, not a request, or released. No wait running out ever closes one. A new open state `stuck` (holder: code, flagged once) keeps the request owed while code retries; a new email in the conversation re-arms an offer. Per-ending rules are the critic's fault 1 list.
2. The seat's own downtime does not count against any wait: the clock stores its last tick and pushes open deadlines forward by any gap. The clock never moves a record with a filing or reply in flight.
3. A later email attaches only up to `with_workspace`. At close, any email not covered by the result moves to a new record that follows this one.
4. One ask, one reply, across conversations: a record can hold more than one conversation (`request_conversations`); Intake's join read (intake-addendum.md) attaches or marks `related`; a related record is not offered until the first ends; the reply door refuses a send when the same person was already answered on the same matter after this record's first email. The one reply goes to the thread of the latest answered email.
5. No safeguard is dropped at the switch. The Coordinator checks the seat's hard stop and daily cap at listing, and who may ask and the allowance as code before offering. Filing with no staged hold rests on the Captain's 12-15 words and carries his line in the PR.
6. Shadow records never act: guards read `control = live` only. One guard at the single site that opens an old row. Turning the switch back releases, in code, every record with nothing filed or sent.
7. A forwarded email's record stays `with_operator`. A route answer `operator_job` covers kinds kept on the seat, read from the lanes contract. A duplicate message id is a no-op. The poller does the forward; `listed_fn` answers hold until Intake answers. The validator refuses `on` for a seat not on this mail path.
8. The reply door's two-phase claim wraps the existing audited send (`dispatch_transmit`), so there is one writer of the send record. A closing reason `asked_firm` exists.
9. The file door has three phases: claimed, begun (file id written before bytes move), done. Files are streamed from a path. Connector settings come from the seat's config. The driver registers with the release drain.
10. The seat wakes the workspace itself where it can reach it; the smd-ops wake stays as the second path. A failed wake delays, never drops.
11. No new process: the driver is one more loop in the existing root pollers. It imports no hermes, plugin, model client, `jobs.*` or broker internals. The store and its file spool are root- or broker-owned and outside the ownership sweep.
12. Intake runs on every listed email. `same_as` resolves only on the same matter. A `matter` message settles the matter through the connector on the seat.
13. One token per pass (taker = workspace machine id plus the pass nonce). Blobs are pruned only at close.
14. Each limit that restates an old one is pinned to it by a test until the old one is retired. The SSN pattern moves into `control/`. The tick period lives in `limits.py`. The count that retires the old route is a list of request ids in the seat's proofs file.
15. A seam test runs the real broker verbs on a scratch store with a fake Practice and a kill at every step.

## Corrections, as built (deciding half)

Accepted from the builder: a proposal carries `whose` (own, firm, another), default own, and the Lead's brief must say so; SMD's own addresses are passed separately so SMD's words never count as the firm's administrator; a rule from a matter's saved email stays in that matter unless its sender was confirmed from the file; a withdrawal must come from a message sent after the rule was stated; "not verified" counts as an answer. Owed by the User Profile: the active entries with their created times, read apart from `served()`, and `served()` taking a matter. Owed by the Checklist's profile-line read: a way to answer that two lines cannot both be met.

## Hand-off Coordinator, as built (thin thread)

- A stuck request is re-offered only by a new email, a correction, or when its cause was the workspace not taking it. It is never re-offered on a timer after work failed, because each offer is a paid pass.
- Mail that stays on the older path (outsiders, SMD's own people, answers to the Operator) is closed `released` on the record: accepted.
- A plain question arriving in a conversation with open work gets its own record and Operator turn (decision 12 stands; the built behaviour is to be changed).
- Close reasons gain `corrected` and `asked_firm`.
- Code must parse on Python 3.11.

## Requirements carried from the old route's fixes (2026-12-23, 7:20 PM MST)

Each was a miss a real request hit on the old route, fixed there small. The control must hold the same rule, and the Proof Bench needs a case for each.

- A reply that delivers asks nothing (old fix #4859). Checklist reply row; the one exception is the `asked_firm` closing.
- A check that cannot catch its plant does not pass (#4861). Already a Checklist decision: second miss is "not verified".
- A promise of a follow-up is sent only with its request record written (#4864). Reply door: refuses a promising reply with no open record.
- A delivery closes only the asks it says it answered (#4865). Coordinator close.
- A Lead that cannot finish ends once: a bound on resumes, and a crashed run never counts as an attempt (#4868). Workspace tick limits; "needs a person" is never an ending the Lead may choose, the Supervisor and code decide a hold.
- The Operator's own email turn cannot make a whole document, and never promises without a record (#4867). Intake: a document ask is work for the workspace; the gate plugin denies document-making tools in an email turn.
- Automatic mail is never a request (#4873). Intake's code row, using the one shared function (file:line owed by Codebase Consolidation).
- Filing goes into the folder the matter already has (#4863); a filed document carries no other matter's hidden properties (#4869). Checklist code rows and staging.
- After a delivery, a signer's standing rule is recorded: the control's finish calls `result_preferences.after_delivery(home, seat, ...)` (owned by the Document Library session, signature kept stable; old fix #4866). Without it nothing records the rule.
- The signer's own emails (old fix #4870; `signer_said.py`, `signer_read.py`, `signer_share.py` stay): the Checklist waits while the scan is alive, states a partial read as "not verified", and puts every line of signer-said.txt to the reader as its own numbered question (the User Profile piece).
