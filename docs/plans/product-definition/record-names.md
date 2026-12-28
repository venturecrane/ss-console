# Step 5: the names in the Record

Read from the repository on 2026-12-27. Past entries are never touched.

## The rule

`<KIND>_JOB_<REST>` becomes `<KIND>_TASK_<REST>`, and `LANE_HELD` becomes `KIND_HELD`. It is a rule and not a list, because names found only in past entries must be understood too. It lives in `operator/bin/lib/job_lanes_gen.py`, which writes it to every program that needs it as `current_action(name)` and `both_actions(name)`.

A new name follows one form: what it is about, then what happened, in the past tense and in the Product Definition's words. An entry about one task is `<KIND>_TASK_<WHAT_HAPPENED>` when one kind of work writes it, and `TASK_<WHAT_HAPPENED>` when any kind can.

## What it must never do

- **Translate a copy.** Each entry's hash covers its name. The rule is for matching and wording only, never for the download, the archive or the chain check.
- **Change a name a send rests on.** `REPLY_SENT`, `REPLY_HELD`, `INBOUND_RECEIVED`, `CONFIRM_SEND_*`, `DELIVERY_PROVEN`, `REPLY_BINDING`, `SMOKEBALL_WRITE` and `SEND_AS_*` keep their names.
- **Let a writer go before a reader.** A task submitted under the old name and delivered under the new one must read as one finished task everywhere, or finished work is offered again.

## Order

| Release | What                                                                                                                                                               | Restarts a seat           |
| ------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------- |
| A       | The rule, the console, the hourly checks on smd-ops                                                                                                                | no                        |
| B       | The ops workspace's readers: `seat_kept.py`, `readiness_finder.py`, `seat_stock_scripts.py`, `finisher/candidates.py` (the Document Deliverables System session's) | no                        |
| C       | The one reader on the seat, `medchron_take.py`                                                                                                                     | yes, with another release |
| D       | The seat writes the new names: SMD's own seats first, with no task open                                                                                            | yes                       |

The hourly checks and C are one change: both build a seat image, so they take one release. In the hourly checks one function reads the names, `work_health.task_entry`. D waits until A, B and C are live everywhere. While any seat writes the new names, a reader change is never undone; the writer is undone first.

## Left alone

`TRUST_PROMOTED` and `TRUST_DEMOTED` change with the one permission scale. `job_id` and `lane` inside an entry change with step 7. `HONCHO_*` and `CURATOR_*` have no writer and go once no Record holds one.
