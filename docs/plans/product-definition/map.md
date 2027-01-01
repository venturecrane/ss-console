# The realignment build: one map

Goal: the product is built and named exactly as the [Product Definition](../../handbook/product-definition.md) says, each thing in one home, and nothing a client is allowed or delivered changes. What does not match yet is listed in [alignment.md](alignment.md); this page is the order it is built in. Started 2027-01-01.

The Captain, 2027-01-01: any part may be rewritten from scratch ("do not be precious with the code as written"); the testing bar is a reliable employee, not perfection; "a second identity is a second Operator", so the persona layer goes.

The four designs this map joins are in [designs/](designs/): [the Core System](designs/core-system.md), [the Document Deliverables System](designs/document-deliverables.md), [settings, names and words](designs/settings-names-words.md), [clean-up](designs/clean-up.md). A piece's detail lives there, not here.

## Never

1. A client is allowed something it was refused before, or refused something it was allowed.
2. A request is lost, answered twice, or its document filed twice.
3. The Record loses an entry or its chain breaks.
4. A spend limit changes its amount.

## The proof, the same for every piece

Taken once, before anything moves, from today's code: what every settings file allows and refuses for every kind of action and saved client change; the Record rows those decisions write; and how the saved past requests end. A piece is good when it reproduces that and causes none of the four above.

## Stages

A stage's pieces are built side by side, each builder on files no other touches. A stage starts when the one before it has merged.

| Stage         | What                                                                                                                                                                                                                                                                                                                                                                                                                                             | What exists once it is done                                    | Restarts                                       | State       |
| ------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------- | ---------------------------------------------- | ----------- |
| 0             | **Rails and answer keys.** The three captures above; a check that fails when a retired word comes back, counting down to zero; a check that every path a guard names exists                                                                                                                                                                                                                                                                      | Every later piece is judged by code, not by reading            | none                                           | built       |
| 1             | **Out with what nothing uses.** Unused code in the document trees and the image trees (about 17,400 lines), sixteen web routes nothing calls, the folders that belong to no component. The alignment list made true; the two instruction pages that teach the old product rewritten                                                                                                                                                              | Builders move and rename only code that runs                   | console deploy                                 | not started |
| 2             | **The structure.** Core System: one Recorder, one reader of the pause, one Enforcer every act asks, one Gatekeeper, one Caretaker, one Scheduler, the Broker cut down to credentials and acting. Document Deliverables System: seat access and the matter file, one cost limit held by the Coordinator, the five agents' homes, one folder per kind of work, one Library, hand-finish tools fenced and kept. One kit for the skills' shared code | Each of the fifteen components has one home under its own name | workspace takes its part by itself             | not started |
| 3             | **The words, over the new structure.** The settings file with no persona level; one permission scale with one home; persona, ceiling, exposure, entitlement, job, lane and the rest out of the code. Everything outside the Operator learns to hear both first                                                                                                                                                                                   | Programs say the definition's words                            | console deploy, database (additive)            | not started |
| **Restart 1** | Stages 1 to 3 go to the test Operator, then the firm's Operator. Nothing stored, no name said between machines and no secret has moved, so the way back is the release before                                                                                                                                                                                                                                                                    |                                                                | **the firm's Operator**                        |             |
| 4             | **The flips, no restart.** All thirteen settings files to the new shape; the proof files' keys; the console says the new words; the portal and admin pages lose "persona". The workspace's pickup rewritten and its own folders renamed                                                                                                                                                                                                          | What people read and what is published say today's words       | console deploy, database, one workspace update | not started |
| **Restart 2** | Every credential behind the Broker, and one Microsoft mail connector. Alone, so a fault here reads as what it is                                                                                                                                                                                                                                                                                                                                 |                                                                | **the firm's Operator**                        |             |
| 5             | **The last moves.** Folders to their final tree; the seat's stores take their new names at boot; values typed into many files read from one home; trade and role starting points in one folder                                                                                                                                                                                                                                                   | `operator/` is twelve folders, two of them the two systems     |                                                | not started |
| **Restart 3** | Stage 5. The release tool refuses anything older than Restart 1 from here                                                                                                                                                                                                                                                                                                                                                                        |                                                                | **the firm's Operator**                        |             |
| 6             | **Close.** Every reader of an old name comes out, but for the two folders that read history; old database columns dropped; the retired-word check reads zero; alignment list closed                                                                                                                                                                                                                                                              | A retired word or a second home fails a check                  | console deploy                                 | not started |

## Found while building

- Stage 0 (2027-01-01): the files an Operator's tasks are delivered in carry only the task runner and the connectors, so code the Operator runs cannot move into the Document Deliverables System's folder until that delivery is widened. That widening is the first piece of stage 2, before anything moves.
- Stage 0: a change that reshapes a settings file fails publishing for any Operator whose software cannot read the new shape. Stage 4's flip of all thirteen files therefore follows Restart 1, as ordered, and stage 3 adds the version guard the new shape needs.
- Stage 0: today the Broker does not see a permission a client lowered in the portal (the Enforcer's own check does, and stops the act), and 16 kinds of refused act are written to the Record with one field reading "allow". Both are pinned in the answer keys as they are today and are corrected on purpose in stage 2, each shown to the Captain before and after.

## Not in this build

What the alignment list marks "not built until a client needs it" (rows 4, 5, 32, 33, and "Asks first" in the portal). Hand-finish tools stay until the Operator is reliable.

## Decided by the Captain

| Date       | Decision                                                                                                    |
| ---------- | ----------------------------------------------------------------------------------------------------------- |
| 2027-01-01 | "a second identity is a second Operator"                                                                    |
| 2027-01-01 | Standing yes, through 2027-01-03, to restart the firm's Operator when idle, test Operator first, told after |
