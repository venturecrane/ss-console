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
