---
title: The Administrator's Week
section: running
order: 2
owner: captain
review_every: 30
last_reviewed: "2026-12-15"
summary: Everything that arrives in the team inbox or the GitHub issue list, what each means, who acts, and what a quiet day really looks like.
sources:
  - label: Fleet alerts worker (2-minute and Monday crons)
    href: workers/fleet-alerts/wrangler.toml
  - label: Work-health workflow (hourly urgent sign-in emails)
    href: .github/workflows/work-health.yml
  - label: Ops triage agent orders
    href: operator/ops-machine/TRIAGE.md
  - label: Ops machine crontab
    href: operator/ops-machine/crontab
  - label: Request cards (NO REPLY, NEW KIND OF ASK)
    href: src/lib/operator/request-card.ts
  - label: Retainer payment webhook
    href: src/lib/webhooks/stripe-subscription-handler.ts
  - label: Cost anomaly worker
    href: workers/cost-anomaly/wrangler.toml
---

Almost everything SMD's systems want you to know arrives as an email to **team@smd.services**, from "SMD Services Ops". The rest arrives as a GitHub issue that no email announces, which is why reading the issue list is part of the routine.

## What a quiet day looks like

There is **no daily "all clear" email**. On a quiet day the team inbox is simply empty. An empty inbox is trustworthy only because the watchers are themselves watched: if the 2-minute alerter, the hourly triage agent, or a client's ops workspace stops running, healthchecks.io emails a failure notice. So a quiet day is an empty inbox **and** no healthchecks.io notice **and** no new open P0 or P1 issue.

## The daily routine

1. **Read the team inbox.** For each email, the table below says what it means and who acts.
2. **Read the open P0 and P1 issues** at [github.com/venturecrane/ss-console/issues](https://github.com/venturecrane/ss-console/issues?q=is%3Aopen+label%3Aprio%3AP0%2Cprio%3AP1). The nightly safety checks report here, and all but one of them nowhere else (listed below). If an issue is new, ask an AI agent to investigate it and report back in plain words.
3. **Act on the triage report's "NEEDS YOU" items.** Decide what is yours under [Who Does What](/admin/playbook/who-does-what); forward the rest to the Captain with the triage agent's own options and pick.
4. **Check for anything a client is waiting on:** a NO REPLY card, a held task, or a sign-in that is about to expire.

## Weekly

- **Monday morning:** "Weekly: what a check stopped the Operator from doing", client seats only. Nothing to do unless something on it is work the client should be getting; then an agent finds out why it was stopped, and whether to change what the client gets is your decision. An empty week sends nothing.
- **Monday:** a "Hermes upstream ... available" issue when the Operator's runtime has a new release. Upgrading is a deliberate, staged release with its own plan (the Hermes upgrade plans in [Disaster Recovery](/admin/playbook/disaster-recovery)); ask an agent whether this one matters and what it would take.
- **Monday:** the "Handbook: pages due for review" issue, when it is open. It lists pages whose sources changed after they were last checked, and pages past their review window; ask an agent to re-check each against its sources.
- **Once a week, ask an agent to read you the obligation register** ([Clients & Commitments](/admin/playbook/clients-and-commitments)), so nothing we owe goes stale without you noticing.

## Monthly

- **Costs:** open `/admin/operator/costs` and check each Operator against the bands ([Money](/admin/playbook/money)). A seat in the watch band for a month is worth a word with the Captain; the kill line is the Captain's call.
- **What we owe:** ask an agent for the obligation register again, oldest first, and check nothing has sat without movement since last month ([Clients & Commitments](/admin/playbook/clients-and-commitments)).
- **Renewals coming up:** the domain and insurance dates in the private companion (`admin/domains.md`, `admin/insurance.md`); renewals spend SMD money, so flag anything coming up to the Captain.
- **The Playbook:** if the weekly handbook review issue has pages waiting, clear them or hand them to an agent.

## What arrives in the inbox

"You" means the administrator. "An agent" means you ask an AI agent to do it and report back.

| Email subject starts with | When | What it means | Who acts |
|---|---|---|---|
| `[SMD Ops] <seat>: <what happened>`, then `Re: ...` when it clears | Checked every 2 minutes; one email when a problem starts, one when it clears | A client seat stopped heartbeating, stopped answering, stopped itself, stopped running scheduled work, or a client system or a tool it uses is failing, or the website is down from outside. SMD's own seats are never emailed about, and a seat running something other than what was published for it goes to the triage agent, not the inbox | You: ask an agent to investigate and fix; see [When Something Goes Wrong](/admin/playbook/when-something-goes-wrong) |
| `[SMD Ops] <seat>: the <name> sign-in is about to expire`, then a daily reminder | Before a client sign-in expires | The client must sign in again or that work stops | You: email the client to re-consent |
| `[SMD Ops] <seat>: the ... sign-in is dead` | Hourly, repeating until fixed | A sign-in already failed; that seat's work in that system has stopped | You: get the client to sign in again; an agent fixes anything on our side |
| `[SMD Ops] Triage: N handled, M need you` | Hourly, only when something new needs a person's decision | The triage agent already investigated each item. It cannot change anything itself, and work for an agent never comes here: it waits for the next agent session | You: decide the "NEEDS YOU" items that are yours |
| `[SMD Ops] <seat>: a reply did not go out`, `... a reply went out but its record broke`, `... a limit stopped the work` | At most every 30 minutes per seat | The Operator could not give a client what they asked for | You: learn of it before the client complains; an agent finds out why |
| `Client waiting: <seat>: <who> asked: ...` | When the Operator's reply told a client it could not do what they asked, or that it is looking into it | A client is waiting on SMD for the answer. This one also goes to the Captain | You: make sure it is answered; an agent finds out why |
| `[SMD Ops] <seat>: Task waiting for the Document Deliverables System: ...` | When a task of a kind that system does is left waiting on the seat instead of being handed to it as it arrived | The system picks it up by itself and replies in the thread | Nobody, unless it is still waiting after 30 minutes; then an agent |
| `[SMD Ops] <seat>: NO REPLY after N m: ...` | A minute or two after the Operator finishes with a client request it left unanswered, or 30 minutes after it last did anything on it | A client is waiting | You: make sure it is answered |
| `[SMD Ops] <seat>: handed to the Document Deliverables System: ...`, then `delivered by the Document Deliverables System` or `COULD NOT be finished by the Document Deliverables System` | When the Operator passes a client request to that system, and when its work on it ends | The system does the request and sends the one reply | Nobody, unless it could not finish or no reply is recorded as sent; then an agent |
| `[SMD Ops] <seat>: NO REPLY after N m, the Document Deliverables System has not started: ...` | 30 minutes after a request was handed to the Document Deliverables System, when the system has not picked it up and nothing has answered the client | A client is waiting and nobody is working on it | You: make sure it is answered; an agent looks on the client's ops workspace, where the system runs |
| `[SMD Ops] <seat>: NEW KIND OF ASK, task waiting: ...` | Only for the few kinds of work still done on the seat itself, when a client asks for one that seat has never done. A request handed to the client's ops workspace never waits this way | The task is held on the seat and the client is waiting | An agent runs the proof where one can still run, or finishes the task in the workspace; you read a proof's result and accept it or say no ([proof runbook](https://github.com/venturecrane/ss-console/blob/main/docs/runbooks/operator/work-kind-proof.md)) |
| `[SMD Ops] <seat>: answered in N m: <who>: <subject>`, `[SMD Ops] <seat>: <task> delivered / failed / held: ...` | Every request and task on a client's seat. A test seat emails only when something went wrong | A trail of the Operator's work | You: only failed and held need action |
| `[SMD Ops] <seat>: a scheduled message did not go out` | When a safety gate stopped an outgoing email | A routine could not reach a person, on purpose | An agent investigates; you decide whether the client needs telling |
| `<seat>: a monitor stopped reporting` / `the audit record may be incomplete` / `obligation alert` | When it happens | A stopped watcher, a tampered record, or overdue client work | You: ask an agent to investigate and report |
| `Retainer payment failed - <client>` | When a monthly charge fails | No automatic action was taken | The Captain: the steps that follow are in [Money](/admin/playbook/money) |
| `Online purchase ...`, `Stripe webhook: unreadable ...` | On a purchase or a billing record that could not be matched | A new customer who bought online, or billing data to reconcile by hand | You |
| `New inquiry`, `Contact form`, `New booking`, `Rescheduled`, `Cancelled`, `Operator change request`, `Setup questionnaire submitted` | When someone acts on the website or portal | Business, not alarms | You: reply, schedule, or route a change request ([Changing a Client's Operator](/admin/playbook/changing-a-clients-operator)) |
| `[SMD] Booking system alert` | When calendar sync or booking email breaks | Prospects may not be able to book | You: ask an agent |
| A healthchecks.io failure notice | When a watcher stops | One of the watchers above went silent; until fixed, an empty inbox means nothing | You: ask an agent at once |

The daily cost-anomaly digest goes to the Captain's own inbox, not team@.

## What reports only as a GitHub issue

These nightly checks open or update a `prio:P0` or `prio:P1` issue and send no email (the obligation check is the one exception; it also emails).

| Issue title | What it means |
|---|---|
| Audit chain head missing from a seat export | A seat's audit record may have been cut or rewritten (P0, the most serious kind) |
| Runtime control probe suite exit ... | A safety control stopped refusing what it should refuse, or could not be tested |
| Routine runs with no terminal state | A scheduled routine ended without delivering, refusing or escalating |
| Cron slots with neither wake row | A scheduled slot passed and the seat recorded nothing |
| Obligation register: overdue or unverifiable work | Work we owe a client is late or cannot be proven done |
| customer_configs projection drift / R2 seat config drift | What is running differs from what was approved |
| Unaudited send detected / AgentMail lists suppressing rostered recipients | An email left a seat without an audit record, or a list is blocking someone it should reach |

Every scheduled job, wherever it runs, is listed on [Scheduled Jobs](/admin/playbook/scheduled-jobs).

When one of these checks cannot run at all, its GitHub Actions run turns red but opens no issue. An agent reviewing the Actions page once a day catches that; ask for it as part of the daily issue read.
