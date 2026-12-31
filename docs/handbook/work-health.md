---
title: Work Health
section: running
order: 21
owner: captain
review_every: 30
last_reviewed: "2026-11-17"
summary: The hourly check of the WORK on every live seat (requests with no reply, stuck or held tasks, missed and silent scheduled runs, failing client systems, new errors), how it reaches you as the triage report and urgent sign-in emails, and what each line means.
sources:
  - label: operator/bin/work-health.py - the evaluation
    href: https://github.com/venturecrane/ss-console/blob/main/operator/bin/work-health.py
  - label: operator/bin/lib/work_health_runs.py - how many chronology runs needed nobody
    href: https://github.com/venturecrane/ss-console/blob/main/operator/bin/lib/work_health_runs.py
  - label: operator/bin/lib/work_health_waiting.py - the two-hour reminder to the Captain that a client is still waiting
    href: https://github.com/venturecrane/ss-console/blob/main/operator/bin/lib/work_health_waiting.py
  - label: operator/bin/lib/work_health_drafting.py - a drafting task's next step, by reason code
    href: https://github.com/venturecrane/ss-console/blob/main/operator/bin/lib/work_health_drafting.py
  - label: operator/bin/lib/work_health_workspace_eight.py - requests a client workspace's Document Deliverables System is working on
    href: https://github.com/venturecrane/ss-console/blob/main/operator/bin/lib/work_health_workspace_eight.py
  - label: operator/contracts/work-health.yaml - the rules (limits per kind of work, windows, the all-clear hour)
    href: https://github.com/venturecrane/ss-console/blob/main/operator/contracts/work-health.yaml
  - label: .github/workflows/work-health.yml - the ACTION-page backstop (pages only since 2026-10-16)
    href: https://github.com/venturecrane/ss-console/blob/main/.github/workflows/work-health.yml
  - label: operator/ops-machine/bin/ops-triage - the hourly triage run on smd-ops
    href: https://github.com/venturecrane/ss-console/blob/main/operator/ops-machine/bin/ops-triage
  - label: operator/ops-machine/TRIAGE.md - the triage agent's standing orders
    href: https://github.com/venturecrane/ss-console/blob/main/operator/ops-machine/TRIAGE.md
  - label: operator/skills/connector-auth-check/pre_run.py - the hourly Smokeball sign-in check
    href: https://github.com/venturecrane/ss-console/blob/main/operator/skills/connector-auth-check/pre_run.py
  - label: workers/fleet-alerts/src/selftest.ts - the seat self-test page
    href: https://github.com/venturecrane/ss-console/blob/main/workers/fleet-alerts/src/selftest.ts
---

Every hour, a check reads every live seat and lists the work that needs a person: a request nobody answered, a task stuck or held, a scheduled run that did not happen, a broken sign-in. You do not read that list raw; an AI agent works it first and emails you only what it found and what is yours to decide, and a dead sign-in emails you directly.

## Why it exists

Machine health has always paged within minutes: a seat that stops reporting, a connection that fails three calls in a row, a new Sentry error. The work itself was not watched. On 2026-10-13 the alarm inventory found that a task stuck in "running" looked like work in progress forever, that the seat's own NO REPLY card switches off the moment any task exists and had never fired in production, that the daily reconcilers' findings (silent runs, missed scheduled runs) lived only in GitHub issues nobody read, and that A&P's Smokeball authorization died on a Saturday and nothing said so for 42 hours. The Captain's decision: one hourly check of the state of the work on every seat (`.github/workflows/work-health.yml` header).

## How it reaches you

Two separate runs share one evaluation (`operator/bin/work-health.py`):

| Run | Where | What it sends |
|---|---|---|
| **The triage agent** | `smd-ops`, hourly at :47 Phoenix time (`operator/ops-machine/crontab`) | Only when the evaluation has something NEW: the agent investigates each new item with read-only tools and writes a report in three parts: NEEDS YOU, HANDLED, FIXES (`operator/ops-machine/TRIAGE.md`). Only NEEDS YOU is emailed to team@, as `[SMD Ops] Triage: <H> handled, <N> need you`, and only when N is above zero. An hour with nothing that is yours to decide sends nothing. |
| **The page backstop** | GitHub Actions, hourly at :23 (`.github/workflows/work-health.yml`) | Since 2026-10-16 (Captain) it runs with `--pages-only`: it sends only the urgent sign-in emails below, never the list, so a dead sign-in still emails you even if the ops machine is down. |

The triage agent may not change code, deploy, rebuild or restart a seat, or message a client: every fix it proposes is saved on `smd-ops` for the next agent session, which sees it in `/sos` and reads it with `.claude/bin/ops-fixes list` ([Who Does What](/admin/playbook/who-does-what)). If it stops running, the healthchecks.io check `smd-ops-triage` (hourly, 30 minutes grace, `operator/ops-machine/bin/ops-triage`) emails a failure notice; until that is fixed, an empty inbox means nothing. A run whose agent fails before writing its report is a failed run too: it pings that check as failed and leaves the new items for the next hour, rather than counting them as triaged (2026-12-04). So is a run that finds the previous one still going: only one triage runs at a time, and a run that finds the lock taken does nothing, writes one line in its log and pings the check as failed, naming the process that holds the lock and since when, and calling it stuck once it has held the lock for over 3 hours. Until 2026-12-09 that run exited quietly: a background process that fly starts had kept the lock since 2026-12-07, and no triage ran for two days with nobody told. The lock is now held only by the triage run itself (`bin/ops-lock-run`), so nothing it starts can keep it. The same hourly run checks the step that starts waiting client requests on the workspaces (`bin/ops-coordinator-tick`, every 2 minutes) and emails `team@` once when a run of it has been stuck for over 45 minutes. On 2026-12-16 that step sat stuck for hours on one connection that never answered, with only its own log saying so; every such connection is now stopped after a set time (`bin/ops-bounded`).

What you do with the report is in [The Administrator's Week](/admin/playbook/administrators-week): decide the NEEDS YOU items that are yours, and bring the Captain the rest and the fixes to approve.

## What no longer emails

Since 2026-11-02 (Captain: "mostly noise") a machine reporting on itself is recorded for the triage agent and not emailed: rollouts that did not land, drift, self-test results, gateway restarts, Sentry errors, and anything at all from a seat that is not a client's unless a person is left unanswered. The list is `workers/fleet-alerts/src/mail-policy.ts`. A client seat that is down, a failing connection or sign-in, scheduled work not firing and a refused send still email.

## How the list is built

The list below is what the evaluation produces and what the triage agent reads. You see it only through the agent's report, or if you ask an agent to run the evaluation for you.

- **Subject:** `[SMD Ops] Work health: N need attention (M new)`. Then each client seat (A&P first) with its items. Times are Phoenix time, marked MST.
- **NEW** lines carry a "To do". Items already reported are one line each with their age and, where the line does not already say it, the id that closes them, "(open 2d; job <id>)", so an unchanged problem never repeats at full volume.
- **One line per problem, never per occurrence.** A send refused every few seconds for a day is one line with the attempt count, first and last time. A task that failed is one line, not one per signal about it.
- **Test seats are a count, not a list.** Seats whose `customer.yaml` says `seat.kind` is not `customer` (today `ap-staging`, `pilot-smokeball` and `smd-guide`) are counted on one "Test seats, not listed" line. A seat that could not be read, or a missed hourly run, is listed wherever it happens, because it usually means something every seat shares is broken.
- **Open work only.** A refusal or failure followed by delivered work is counted on one "Answered by later work" line, never listed.
- **A seat that could not be read is an item**, never silence: "Could not read this seat's work ledger" means nothing about that seat is known. A read that times out or cannot connect waits up to 7 minutes for the Machine's health check to pass and reads once more, because a seat mid-restart is slow, not broken; only a read that fails again is listed, saying how long the Machine had been down. Its refusals are left off that run, since nothing can grade them, and what was already reported about the seat is remembered for up to 72 hours, so the next readable run does not send it all again as NEW.
- **Client workspaces are read too**, by the triage agent's run only, while the workspace is already running (never woken; a stopped one keeps its last reading): hand work nobody took or finished, drafts held on the firm's format, a signer's voice or preference not kept, the library keeper, disk space, and every request the Document Deliverables System is working or have ended (`operator/bin/lib/work_health_workspace_*.py`). It reads ids, codes and times, never a client's words. A reading that did not run is named under "Not checked", never taken as "none".
- **Not checked** names what the run could not vouch for: a seat that has never reported a heartbeat (being built, not broken), and a seat stopped on purpose, whose `seat.yaml` carries a `paused:` line saying why (named with that reason, never read, so a stopped Machine is not woken and its chosen silence is not an alarm). Every other seat gets the same checks, Operators bought online included (ADR 0100 W6, 2026-10-31); each check grades only what the seat authors, so a seat with no Smokeball connector, no Graph mailbox or no schedule is never graded on one.
- **The daily all-clear** (`[SMD Ops] Work health: all clear` at 08:00 Phoenix) still exists in the evaluation but has not been emailed since 2026-10-16: neither run sends the list or the all-clear. A silent triage agent is caught by its healthchecks.io check instead.

## Urgent sign-in emails

A dead sign-in gets its own email on every hourly run while it stays dead, from the page backstop. Each opens with WHAT HAPPENED and WHAT YOU NEED TO DO, with the machine's detail below a fold. A test seat's are on the triage list and not emailed:

| Subject | What it means | Who acts |
|---|---|---|
| `[SMD Ops] <seat>: the Smokeball sign-in is dead` | Smokeball refused the seat's token; that seat's Smokeball work has stopped | You: get the client to sign in again; an agent fixes anything on SMD's side |
| `[SMD Ops] <seat>: the Smokeball sign-in will die at the next restart` | A renewed token was not saved on the seat: it works until the seat restarts, then every Smokeball call fails | An agent fixes the saving before the seat restarts; the fix may still need the client to sign in again, which is yours to arrange |
| `[SMD Ops] <seat>: the mailbox sign-in check is failing` | SMD's hourly sign-in check of the seat's mailbox failed; if the seat's own connection is healthy, SMD's copy of the secret is stale | An agent checks the mailbox's app credentials |
| `[SMD Ops] <seat>: the <connection> connection is failing` | A connection failed twice in a row, or the mail reader has not succeeded for 15 minutes | An agent checks the credentials and the vendor |

## A client still waiting: the two-hour reminder

Since 2026-11-25 a firm person left waiting reaches the Captain at scott@smd.services, not only team@. It happens twice. First, the request card of a reply that did not give them what they asked (it told them the Operator could not do it, or said "Let me look into that. I'll reply in this thread.") goes to team@ and the Captain, with the subject `Client waiting: <seat>: <who> asked: <their subject>` (`src/lib/operator/request-card-email.ts`). Second, the page backstop sends `Still waiting <N>h: <seat>: ...` to the Captain alone, once, when that request, or any other work SMD owes a firm person, is still listed two hours after the reply (`operator/bin/lib/work_health_waiting.py`). The run's saved state remembers each reminder sent for 72 hours, so it is never sent twice, and an item older than 72 hours is not reminded. A test seat's are not sent. `CAPTAIN_ALERT_EMAIL` changes the address for both.

The reply also writes an owed item in the same step (the "Answered without what they asked" line, below), so the request stays listed until SMD answers it and closes the item in `operator/contracts/work-health-closed.yaml` (`job: <owed id>`).

### The seat self-test page

Separately from this list, every seat checks ITSELF every hour: the image runs the same check list the release verify runs (`operator/templates/seat-checks.sh`, by `operator/templates/selftest.sh`) and reports the result on its heartbeat. When it finds a failed check, the fleet-alerts worker opens the condition `selftest_failing` (`workers/fleet-alerts/src/selftest.ts`), naming the failed checks, for the triage agent. It is not emailed (`mail-policy.ts`, 2026-11-02). Each seat also checks the signed spec its configuration is published as: when the seat cannot verify it, or is still holding an older one 15 minutes after a newer one was published, the worker opens a condition for the triage agent, not an email (condition `spec_unverified`, `workers/fleet-alerts/src/spec.ts`). While this runs in shadow mode the seat keeps applying its configuration as before, so the email is about the check, not about a seat that stopped.

| When it opens | When it closes |
|---|---|
| A boot run with a failed check: on the first report, because a seat that boots wrong must not stay quiet for an hour. A seat whose self-test stopped reporting for three hours (`selftest-loop-dead`) or whose results cannot be read: on the first report. An hourly run: when two runs in a row failed, because one hourly red is a race as often as a fault. | The next run with no failed check (a `RECOVERED` reply in the same thread). |

Who acts: an agent. The email names the checks; each check's own detail is on the seat in `/run/smd-selftest/results.json`, and what each check proves is in `seat-checks.sh` beside it. A warning (a busy task worker, a vendor that did not answer, the identifier-gate lever) is never a page.

The hourly Smokeball check is the only detector of a dead Smokeball token: the connector-health ledger never sees the scheduled jobs' Smokeball calls (PR #3144). A Smokeball seat whose hourly check is not scheduled, or a check that could not run, is an ACTION line in the list, not a page.

## What each line means

"Agent" in the last column means the triage agent has usually already investigated, and any further action is work you direct an AI agent to do. The few calls that are yours are marked "You".

| Line | What went wrong | What to do |
| --- | --- | --- |
| NO reply | A firm person's request has had no reply for 30 minutes or more (5 on a release twin, the seat whose `seat.yaml` says `purpose: release-twin`, so a test of this line proves it in minutes; `no_reply_minutes_by_purpose` in the contract, ADR 0107). A task starting does not excuse it: the acknowledgement is owed either way. | Agent: find the request by its card id (`.claude/bin/requests`) and find out why. You: make sure the person is answered. |
| Answered without what they asked | A reply told a firm person the Operator could not do what they asked, or that it would look into it and reply in the thread (since 2026-12-30 it is told to send nothing instead, and the email is handed over with its note; on a seat with no workspace that is SMD's own item, `email_handed`, listed the same way). The reply plugin records it as work SMD owes (`reply_not_fulfilled`, `operator/workspace_broker/smd_owed.py`), once per request email, and it is listed with no time limit until closed; if that record did not land, the reply's own `could_not` stamp lists it instead. Two hours after the reply the Captain is reminded once (above). | Agent: do what they asked and answer in that thread through an SMD note, then close the item in `work-health-closed.yaml` (`job: <owed id>`). |
| Reply held | The Operator wrote a reply and a gate held it; nothing was sent. | Agent reads the held reply and proposes release or rewrite. Releasing words to a client follows [Who Does What](/admin/playbook/who-does-what). |
| Task queued / running too long | A task has not started, or has run past the limit for its kind of work (drafting 2h, demand 6h, chronology 12h, litigation 3h, negotiation 1h). A task queued behind a running task of its own kind (each kind runs one task at a time) or of a kind it waits for (`waits_for` in `operator/contracts/work-kinds.yaml`) is waiting, not stuck, while that task is inside its own limit. | Agent: check the task on the seat; a hung runner looks like progress forever. |
| Task held / failed | A task ended without delivering. The reason's first word is shown (`review_held`, `request_incomplete`); the rest stays on the seat. Drops off after 72 hours, or as soon as a later task of the same kind on the same matter delivers. A task a person ended on purpose (`superseded`, `cancelled`, SMD's stop command's `stopped_by_smd`) is not listed. One task is one line: its proof notice, its held reply and the heartbeat's copy of its failure are not listed again, and when SMD's review rejected the task's reply the line says so. A task whose first row in the window is its ending shows "ended", never a start it did not have. A drafting task's line carries the next step for its reason code from one table, kept complete by a test against every code drafting writes (`operator/bin/lib/work_health_drafting.py`); every other kind's line says rerun, release, or tell the requester why. | You decide, on the agent's findings: rerun, release, or tell the requester why. |
| Request given to SMD, or failed, on a workspace | The Document Deliverables System (`operator/document_deliverables/README.md`) could not finish a request: it was given to SMD or failed, with the reason's code, or it is closed and its record cannot be read. A scheduled run (a Routine) that did not finish is listed here too. One line per request; drops off after 72 hours, or once its row is closed in `work-health-closed.yaml`. | Agent: read the request's task and record on the workspace, finish the request if nobody has, and fix what stopped it. |
| Request on a workspace not moving | A request, or a scheduled run (a Routine, such as the negotiation watch), that the Document Deliverables System has open has not moved for two hours. A scheduled run the seat also lists is one line, this one. A chronology's measured run in progress is not listed: those take hours. A request its seat holds for a reason of the seat's own (a limit that refuses saves, a file it cannot read) is listed at once, with that reason's code. | Agent: read the request's record and `~/logs/monitor.log` on the workspace, get it going again or finish it, and fix what stopped it. One its seat holds: mend the seat, and it goes on by itself. |
| Task delivered only after a person stepped in | A task delivered, but only after it was held or failed and a person released or resumed it, or after it waited on SMD's proof. Each step is listed with its reason's first word and time. Read from any seat's ledger (`*_TASK_RESUME_REQUESTED` rows and the bad endings before the delivery). Drops off 72 hours after the delivery. | Agent: find why each step was needed and make it code, proven at $0 on the task's saved inputs. Close it in `work-health-closed.yaml` when the fix has merged. |
| A task's record shows $0 while its usage shows spend | A task that ended after the seat's spend check was installed has usage that prices above $0 and a row that records $0, so the firm's allowance and SMD's cost read low. The seat's task program checks every ended task once an hour and pages once per task and ending (`operator/runners/tasks/tasks/spend.py`); tasks that ended before the check was installed are never flagged. | Agent: correct the row's spend from the task's usage ledger before the month's figures are used. |
| A chronology's ending is not in its record | The broker did not take a chronology's ending (delivered, held or failed) within its retry bound, 10 tries or 30 minutes, or still had not when its workdir was wiped. The line quotes the seat's page, which says which ending, whether a message was owed to the firm for it and whether that message went. The firm's message is never held for the record. Until the record lands the row says running, and a new request for the same work is refused as already running. The chronology keeps trying the record every minute while the workdir lives. At the wipe it tries once more, then pages once with the true ending and wipes the workdir with it; nothing is retried after that, and no row is ever closed with an ending that did not happen (the seat's own chronology run raised it until that run was removed, 2026-12-12; only a past page carries it now). The line closes when an ending record for the task lands. | Agent: fix what the broker answered (the line names it); the next try then lands the record. After a wipe page (it begins "true ending"), correct the row by hand to the ending it names. |
| Smokeball refusing sign-in | The hourly sign-in check, the sign-in tool, or a task failed on authorization, and nothing has succeeded since. | You: get the client to sign in to Smokeball again for the seat. |
| Connection failing / mailbox not read | The seat's own counters show repeated failures, or the mail poller has not succeeded for 15 minutes. An open alert for the same connection is folded into this line. SMD's mailbox sign-in check failing with a server error while the seat's own connection is healthy is one vendor line, never a page. | Agent: check the credentials and the vendor. |
| Open alert | A pager condition opened earlier and has not closed. | Agent: work the alert ([When Something Goes Wrong](/admin/playbook/when-something-goes-wrong)). |
| Scheduled run has not run since T: N missed | Slots of a schedule the seat was PROVISIONED with (D1 `customer_configs`, not git) passed with no run and no recorded skip. | Agent: check the seat's scheduler. |
| Schedule drift | The repository authors a different schedule than the seat runs; that routine is not graded until a rebuild makes them agree. | Agent: rebuild the seat, or revert the authoring. |
| Run ended with nothing delivered / held and nobody told | A scheduled or held run ended silently (the terminal-state reconciler's finding), with a count when it repeats. A scheduled run whose own wake row says it owes nobody a message and whose turn answered with Hermes' silence (the daily operator-help review on a day with no note) is finished, not silent (`nothing_owed` in `operator/contracts/terminal-states.yaml`). | Agent: check whether the work it owed was done. |
| A message the Operator tried to send on its own was blocked by the safety check | An out-of-turn send (an outcome letter, an alert) was refused by the outbound scan, N times. Nobody it was for has heard. | Agent: find what it was sending (the seat's `agent.log` names it). You: decide how that person is told. |
| A call was refused / failed / hit a limit | Refused, limit, failed or partial tool results in the last 24 hours, one line per tool and reason with a count. Once reported it is NEW again only when a newer failure lands. | Agent: check whether a person was waiting and got an answer. |
| New Operator error | A Sentry error reported in the last 24 hours. | Agent: triage it in Sentry. |

## How many chronologies needed nobody

`python3 operator/bin/work-health.py --runs` (with `--slug <seat>` for one seat, `--runs-days N` for the window, 30 by default) prints, per seat and across seats: chronology runs, unaided, aided, held now, failed, unrecorded, and the unaided rate. It sends nothing and nothing reaches a firm. It splits stops by cause: a stop at a check (a gate, a proof, a review: the product doing its job) is counted apart from a stop at plumbing (the pull, the reads, the render, the upload), so a new check that holds runs is never read as a plumbing regression. Infrastructure retries and blocks whose reason had no code (`uncoded`) are counted too. The hourly digest carries one line of the same counts, only when it is already being sent.

Each chronology transition's audit row carries a `run` record (codes and counts, never matter text: `operator/workspace_broker/run_meta.py`), written by the seat's task programs at every site that ends, stops, restarts or hands on a task (`operator/runners/tasks/tasks/run_record.py`). A run is **unaided** only when all of these hold (`operator/bin/lib/work_health_runs.py`):

1. it delivered;
2. every step on its rows was the runner's own (`by: code`);
3. no later task replaced it and it replaced none;
4. no running row follows a held or failed row, whatever the records say;
5. no other chronology on the same matter was submitted within 7 days while either was not delivered.

An infrastructure retry is the runner's own and does not make a run aided, and neither is an ending recorded on a later try inside its bound (the broker away for a minute, or answering an error once). A run whose ending was still not recorded at the bound, so SMD was paged, carries `record_late` when the record lands and is aided.

Only a run whose submission is inside the window is graded. A run that started before it (a hold and a resume older than the window, a delivery inside it) shows only its clean last rows, so it is counted as "started before the window" and in neither the unaided count nor the rate. The read starts 7 days before the window, so the same-matter rule can see the task before. `--runs` therefore reads `--runs-days` plus 7 days of audit rows, 50 rows per seam request (a few hundred requests for 30 days on a busy seat); the hourly line grades the runs submitted in the last day of its usual 8-day read.

There is no backfill. Rows written before the record existed carry none, so those runs show as `unrecorded` and are never counted unaided; history cannot be rebuilt from what the seats kept.

## What the list never carries

Only what team@ alert mail already carries: kinds of work, matter numbers, a reason's first word, times, card ids. Never a sender, a subject line or a document name. The GitHub Actions log prints counts only, and the saved state holds hashes only, because ss-console is a public repository (`operator/bin/work-health.py`).

## Closing a held or failed task

The seat's ledgers have no cancel state. When a held or failed task needs no rerun, release or note (for example SMD's own test request), an agent adds it to `operator/contracts/work-health-closed.yaml` with a reason, in a pull request. That changes nothing on the seat; it stops the task being listed. The repository is public: the entry carries the task id and a reason that names no client.

## Changing it

All of these are agent work through a pull request.

- **The interval** of the page backstop is the `cron:` line of `.github/workflows/work-health.yml`. The triage agent's schedule is `operator/ops-machine/crontab` on `smd-ops` ([Client Ops Workspaces](/admin/playbook/ops-machine)).
- **Limits for each kind of work, windows and the all-clear hour** are in `operator/contracts/work-health.yaml`.
- **The Smokeball sign-in check** runs on a seat when its `customer.yaml` authors a `connector-auth-check` cron row with `pre_run: pre_run.py`; it takes effect at that seat's next rebuild.
