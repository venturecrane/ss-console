# The Operator's job runner, rebuilt: the map

One page. Rewritten 2026-12-05 on the Captain's order to redesign and rebuild the job runner from the ground up. It replaces the map approved 2026-12-01, which spread the same loop one kind of work at a time on top of the runner that existed. Each piece is designed only when the one before it is running. Change this page when it proves wrong; do not write a new plan for the same goal.

## The objective, in the Captain's words

Any client, in any trade, asks for any kind of work and the Operator finishes it, correctly, with nobody at SMD involved. The runner carries no code for one client or one kind of work. When the Operator is stuck, the client's ops workspace clears the obstacle and hands the job back; the Operator finishes. Every obstacle is recorded and fixed. "My only objective is quality product": nothing already built is kept because it was built.

**The design, confirmed by the Captain 2026-12-08** (it governs where the sentences above say otherwise): the firm's seat takes the request and acknowledges it. The firm's workspace does the whole job. The work goes back through the seat, which files it on the matter and replies to the firm as the Operator. The firm only ever deals with the Operator. A job that gets stuck pauses where it is, is helped in the workspace, and the same job carries on.

## The mission, confirmed by the Captain 2026-12-06

What works today is the agent in the client's ops workspace doing the whole job. What needed a person was three things, and the runner replaces exactly those:

1. The request goes straight to that agent. The step that failed first is skipped.
2. Code starts the job on the client's always-on workspace. No laptop and no person notices it.
3. Code answers the two questions the agent used to stop for, from rules set ahead: permission to file and reply comes from the client's agreed level; cost comes from a cap, and past it the client is asked.

Code then checks the document, files it once, sends the reply and keeps the record. A failed job shows in the hourly check. Each client brings its own workspace, library and rules. A new kind of work is a written brief added one at a time, not software built ahead of a request.

This replaces the many-small-steps design this page first described: one agent does the reading and the writing; a second, separate agent checks it. Where the sections below say otherwise, this section governs.

## The library, the rules and the voice are half the product (the Captain, 2026-12-06)

The runner is how a request is finished with nobody watching. The firm's Document Library, its recorded rules and its voice are what make the result acceptable; he sees their absence as the main source of revision requests. Measured that day: the client seat's library held one base form for discovery responses and no finished example of any kind; the hand route made no library calls on two of three matters and worked from a folder of other matters' finished responses; 8 of 9 revisions on three delivered sets were prompted by the firm's own feedback; 54 recorded rules reach discovery responses.

So, as settled with him:

1. Every document starts from the library: the firm's own base and its own finished examples of that kind. Never a side folder.
2. A kind with no example in the library asks the firm to point to one. The document it points to goes into the library and the waiting job goes on from it. That is the whole of adding a new kind, apart from a short written note where a kind needs a special input (served papers, records and bills).
3. A correction from the firm is never spent once: it becomes a recorded rule, or the corrected document becomes a library example.
4. SMD stocks the library from the firm's own filed papers, and its state can be told in counts at any time.
5. The checker advises: what it finds goes into the note filed beside the draft. A job is held only on what code verifies itself.

## Why a rebuild (measured 2026-12-05)

- On the client seat since 2026-11-06: 165 requests, 84 jobs, 5 delivered first time. Of 75 real discovery requests, 73 were finished by hand.
- The runner grew from one job (the chronology). Adding a kind of work touches about 50 files; there are nine job tables, 51 separate commands to the record-keeper, about nine hand-written step runners.
- Its core is tied to one practice system, one model vendor and California injury law; one firm's demand letters are written as code.
- The top cause of failure is scripted steps misreading what the client sent or producing wrong work. Second is a check stopping the job. Third is the runner losing the job.
- A design for one set of rails with declared jobs was decided in June (ADR 0050, ADR 0051) and never used by any real kind of work.

## The design objective

**Three words.**

- A **routine** is the standing agreement with a client: what work, what sets it off (an email, a schedule, a change in a system, a person's chosen minute), and the level it runs at (surfaces it, prepares it, handles it).
- A **kind of work** is declared once, as data plus one plug-in: its inputs, its steps, what it needs from the client's systems, its cost cap, whether it produces a document.
- A **job** is one run of a kind of work under a routine. Every request gets a job, including one answered in conversation and one the Operator could not do. Running a job again with refinements, new inputs or updated sources is the same job run again: it keeps what is still valid and redoes what the change touches.

**What every job gets from the runner, the same way for every kind and every client.**

1. One record and one set of states, read by the request card, the hourly check, the client's audit record and the obligation register.
2. Steps whose finished results are saved once and never paid for twice, across a crash, a restart or a release.
3. The level from its routine, checked at every act; a person's check and a wait that lasts days when the level calls for one.
4. A cost cap per job and the client's allowance, enforced in one place. Reaching a limit never ends in a flat refusal: the job pauses and asks an authorized person at the client whether to go over, saying there will be an added cost without quoting one, and continues on their yes. A no ends it as "I could not, and why". The pause is what keeps spend from running wild.
5. The Operator's responses, written by code, once each, in the right place: got it; I need something from you; here it is; I could not, and why.
6. A question to the client and a wait for the answer, with the job shown as waiting on the client.
7. For any step that produces a document: the client's own starting document from their Document Library, and the right voice, both checked before delivery. No library example for the document asked for: the job stops and asks the client for one.
8. The client's standing corrections and rules, read by every kind of work, and a revision recorded against the job it corrects.
9. The client's systems behind one doorway, so a second system is an adapter; anything filed or sent happens exactly once and is read back.
10. Help. A blocked job asks the client's ops workspace by itself. The workspace clears that one obstacle and hands the job back at the step it stopped; the Operator finishes, files and replies. After repeated or uncleared obstacles, or a time limit, the workspace finishes the job and that is recorded as a full step-in. No person and no laptop takes part.
11. An obstacle record for every round trip: the step, what stopped it, what cleared it. It is the list of things to fix.
12. Stop, pause and release without losing work; client documents only on the seat or the sealed workspace.

**What the runner never contains.** A client's name or slug, a practice system's name, a model vendor's name, a trade's rules, or the name of a kind of work. A test fails the build when one appears.

**Where the intelligence sits.** Reading what the client sent and writing the work are steps the agent does with judgment, inside the limits above. Code decides the order of steps, the limits, the cost, what is filed and sent, and the words of every response. Each agent step's result is checked by code where code can check it, and by a second independent read where it cannot.

**A trade's knowledge is a pack.** California injury law (forms, discovery rules, document kinds) lives in a law pack that the law kinds of work belong to, not in the runner.

**Proof before clients.** The runner is proven on made-up jobs of every shape with no client data (ADR 0050's reference suite) before any real kind runs on it. A kind of work is proven for a client at no cost on that client's saved inputs before a real request.

## Status: every document and every component (the one status page)

Every status report on the job runner is read from these two tables, every row, and nothing else (the Captain, 2026-12-11: components kept dropping out of reports, the request planner among them). A change that adds, switches on, switches off or removes a document or a component updates its row in the same PR. States: **running** (merged and switched on for the firm), **built, off** (merged, switched off), **partly built** (says what is missing), **in review** (an open PR), **not built**, **removed**. "Running" means merged and switched on in this repository; the seat and workspace pick up a merge within about an hour.

Last read against main: 2026-12-11, 12:39 PM MST.

**Hold, 2026-12-11 (the Captain):** every firm request is held until he says run. The workspace takes no kind (`workrunner.enabled_kinds` is empty, #4550) and the seat's request lanes are closed with no taker. "Running" below means built and switched on before the hold; it resumes when the hold is reverted.

### The documents (each with its revisions)

| #   | Document                                       | Route                           | State                                                                                                                                                                                                                                   |
| --- | ---------------------------------------------- | ------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | Responses to special interrogatories           | Operator → workspace → Operator | running                                                                                                                                                                                                                                 |
| 2   | Responses to form interrogatories              | Operator → workspace → Operator | running                                                                                                                                                                                                                                 |
| 3   | Responses to requests for production, exhibits | Operator → workspace → Operator | running                                                                                                                                                                                                                                 |
| 4   | Responses to requests for admission            | Operator → workspace → Operator | running                                                                                                                                                                                                                                 |
| 5   | Special interrogatories sent out               | Operator → workspace → Operator | running                                                                                                                                                                                                                                 |
| 6   | Requests for admission sent out                | Operator → workspace → Operator | running                                                                                                                                                                                                                                 |
| 7   | Requests for production sent out               | Operator → workspace → Operator | running                                                                                                                                                                                                                                 |
| 8   | Mediation brief                                | Operator → workspace → Operator | running                                                                                                                                                                                                                                 |
| 9   | Memo                                           | Operator → workspace → Operator | running                                                                                                                                                                                                                                 |
| 10  | Deposition outline                             | Operator → workspace → Operator | running                                                                                                                                                                                                                                 |
| 11  | Medical chronology                             | Operator → workspace → Operator | running since 2026-12-11 (#4540); each one measured against the bar, a miss held for SMD                                                                                                                                                |
| 12  | Demand letter                                  | Operator → workspace → Operator | running on the workspace since 2026-12-11 11:30 AM (#4545); a miss is held for SMD                                                                                                                                                      |
| 13  | Litigation status list                         | Operator only, to move          | running on the Operator; its one request of 11-27..12-11 failed at a check (cause not read); discovery, depositions and due dates (asked 2026-09-24) in review (#4360); planned to move to the workspace                                |
| 14  | File Status (case file review)                 | none                            | removed 2026-12-09/11 (#4498), never ran for a client; rebuilt only if the firm asks                                                                                                                                                    |
| 15  | Negotiation Details                            | Operator only                   | running on the Operator; the workspace route is built, off (#4470), kept until the Operator's route shows a fault                                                                                                                       |
| 16  | Documents sent to a colleague from a matter    | Operator only, to move          | running on the Operator but both requests of 11-27..12-11 were held for SMD's review and expired; the workspace route is built, off (#4489, #4493, #4552). Switching it on needs the firm's `matter_file_delivery.review_first` settled |
| 17  | SMD's note, word for word                      | Operator only (stays)           | running; its send step on the new runner is partly built (#4492)                                                                                                                                                                        |
| 18  | Pleadings chart                                | Operator → workspace → Operator | not built: the firm asked once (2026-12-03, made by hand); to be built as a law-pack kind with the 12-03 copy as the answer key                                                                                                         |
| 19  | Response to an Order to Show Cause             | Operator → workspace → Operator | not built: the firm asked once (2026-12-03, made by hand); to be built as a law-pack kind with the 12-03 copy as the answer key                                                                                                         |

### The job runner's components

| Component                                           | State                                                                                                                                       |
| --------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| The job frame (one record, every ending)            | running (#4400)                                                                                                                             |
| Reading the request                                 | running                                                                                                                                     |
| Request planner (parties and sets, before drafting) | built, off: only its first, dry PR is merged (#4502); nothing submits it and no job reads it                                                |
| Reading the matter file                             | running                                                                                                                                     |
| The Document Library: stocked and read              | running                                                                                                                                     |
| Asking the firm for a missing example               | running (the Captain's 12-05 call: a fixed-list question written by code, asked once; restored by #4546)                                    |
| The firm's rulebook                                 | running; the workspace's check reports each broken rule into the note (a second rule check after drafting is not needed, triage 2026-12-11) |
| The drafter                                         | running                                                                                                                                     |
| Changing a delivered document                       | running                                                                                                                                     |
| The firm's format                                   | running                                                                                                                                     |
| The firm's voice, per attorney                      | running (#4531)                                                                                                                             |
| The quality check                                   | running                                                                                                                                     |
| The exhibit builder                                 | running                                                                                                                                     |
| Chronology accuracy bar                             | running                                                                                                                                     |
| Filing and reply                                    | running                                                                                                                                     |
| Cost limit                                          | running with limits lifted (recorded, none stops a job; the Captain's order of 2026-12-08); demand cap to $60 in review (#4539)             |
| Cost and usage recording                            | running                                                                                                                                     |
| Pause and resume                                    | running                                                                                                                                     |
| Help when stuck (a second look)                     | partly built: drafting kinds get a second look; a chronology gets none, and anything else mails SMD                                         |
| The firm's answer back into the job                 | partly built: only an example added to the library restarts a job; other answers wait for SMD                                               |
| Workspace handover (the Operator's own stops)       | built, off (#4510, #4512): no seat lists `handover_reasons`                                                                                 |
| The stuck-draft finisher                            | not needed: the workspace route replaced it (triage 2026-12-11); off (#4305)                                                                |
| Two-switch kind control                             | running                                                                                                                                     |
| The firm's workspace and its agent                  | running                                                                                                                                     |
| Learning from misses                                | running (hourly sorting); the finer sub-cause pick is off and not needed                                                                    |
| The hourly watch                                    | running                                                                                                                                     |
| Every request recorded and answered by code         | not built                                                                                                                                   |
| The old runner gone                                 | partly built: only the case file lane is removed                                                                                            |

The table that follows is the build history by piece.

## The pieces

| #   | Piece                                         | Once it exists...                                                                                                                                                                                                                                                                                                                                                            | State                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| --- | --------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | The frame                                     | made-up jobs of every shape run to every ending: finished, waiting on the client, waiting on a person's check, helped, could not, stopped, restarted mid-step, released mid-step, cap reached. No client is touched yet.                                                                                                                                                     | running: merged 12-06 (#4400), used by every document job below                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| 2   | Discovery responses, first drafts and changes | a firm asks for responses to served discovery, or a change to ones delivered, and gets them from its own library, in its voice and rules, filed once, with help from the workspace when stuck. Four steps: rehearsed in the client's workspace (reading first); on the twin; help with nobody involved; the client seat switched on. Plan: `piece-2-discovery-responses.md`. | running for the firm: first drafts since 2026-12-07 (#4410, #4417, #4420), revisions since 2026-12-09 (#4475): a request waits on the seat and is finished in the firm's workspace; no real request has run on either yet, and the hourly check watches the first. Help with nobody involved: a second agent looks at a failed run and sends it back with a note (built 12-08); otherwise a stuck job emails SMD                                                                                  |
| 2a  | The library stocked, and read by every job    | the firm's own finished responses are in its library for each set type, stocked from its filed papers, and the job reads its base and examples from the library only; then the other document kinds the same way.                                                                                                                                                            | done for the firm 12-07: 18 of its own finished documents accepted as examples across five kinds, each kind has a base                                                                                                                                                                                                                                                                                                                                                                            |
| 2b  | The firm's answer goes back into the job      | a firm's reply to a question (the example it points to, which set, where the served paper is) restarts the waiting job; an example it points to is put in the library; a correction it gives becomes a rule or an example.                                                                                                                                                   | not started                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| 3   | Every request recorded and answered by code   | every request on a seat is a job with its routine and ending, and requests answered in conversation get the same responses without a second answer.                                                                                                                                                                                                                          | not started                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| 4   | The other document kinds, most-asked first    | propounded sets, mediation briefs, memos and outlines run the same way, each a declaration and a plug-in in the law pack.                                                                                                                                                                                                                                                    | running for the firm: mediation briefs and memos since 12-07; propounded sets and deposition outlines, with their revisions, since 2026-12-09 (#4475). No real request has run on the last two yet                                                                                                                                                                                                                                                                                                |
| 5   | The other law kinds, most-asked first         | chronology, records, demand, litigation list, negotiation and note each run on the new runner. Each old lane is removed when its replacement is running.                                                                                                                                                                                                                     | chronology: the firm's short form composed and checked by code (#4474), measured against the bar before filing (#4473); switched on again for the firm 2026-12-11 (#4540), a miss held for SMD. Negotiation: built (#4470), off until the check on the held emails. Every job records its usage and cost (#4478). The case file manager was removed from the old runner on 2026-12-09, never having run for a client; it is rebuilt here only if a client asks. The other four kinds: not started |
| 6   | Self-serve seats and roles                    | a couple's written message, a reminder and the other role routines run as jobs on the same runner.                                                                                                                                                                                                                                                                           | not started                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| 7   | The old runner is gone                        | nothing of the old runner is left in the repository or on any seat, proven by a probe of every layer.                                                                                                                                                                                                                                                                        | not started                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |

The order changed on 2026-12-05 (the Captain: real work first): a piece that only recorded requests would have been felt by no client, so the first real kind of work comes next and carries the shipping, the responses and the help with it.

Until a kind of work is running on the new runner, its requests are finished as they are today. Work on the old runner is limited to fixes that stop a client request; no new steps are built on it.

## Carried forward as lessons, not as code

File once and read back. Pause at a safe point when a release lands. A job with no record is never run. The $0 rehearsal on real inputs. The neutral library interface in the connector kit. The record of rules a firm has stated. The automatic hand-off's rehearsal result of 2026-12-02: it accepted between 7 and 15 of 22 wrong attempts, so piece 3 starts from knowing when work is right.

## The Captain's calls on file (2026-12-05)

Rebuild from the ground up. Library and voice for every document. No library example: stop and ask the client. Create and revise are one job. A job is not only a document. Every request is a job. Self-serve seats use the same runner. Responses are built in. The workspace helps and hands back; the fallback finishes.

Also settled that day:

- A stopped job tells the firm nothing while the workspace is helping. "I could not, and why" goes out only at a true end, after help and the fallback have both failed. This narrows his rule of 2026-11-06.
- A job may ask the firm a question written by code from a fixed list (a missing example, a missing input, going over a cost limit). Nothing free-form.
- Inside a declared reading or writing step the agent chooses what to read and how many passes to make, within the job's cost cap (Law 18, amended the same day).
- A firm's past requests and finished documents are kept as standing test cases for a rolling 30 days, inside that client's workspace only.
- Going over a cost limit is the client's choice, asked for and acknowledged, never a refusal (after the chronology allowance refusal of 2026-12-05).

## Not on this map

New measuring tools or dashboards. Anything for a kind of request no client has made.
