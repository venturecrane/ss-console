---
title: Changing a Client's Operator
section: running
order: 6
owner: captain
review_every: 30
last_reviewed: "2026-12-15"
summary: How a client asks for a change, who approves it, how it is made, how you confirm it landed, and how to pause or stop a seat.
sources:
  - label: Portal change requests
    href: src/lib/portal/operator/change-request.ts
  - label: Admin change-request inbox
    href: src/pages/admin/operator/requests.astro
  - label: Routine lifecycle runbook
    href: docs/runbooks/operator/routine-lifecycle.md
  - label: Proof runbook, for a kind of task a seat has never done
    href: docs/runbooks/operator/work-kind-proof.md
  - label: Config publish on merge
    href: scripts/ci-publish-customer-configs.sh
  - label: Nightly config reconcile
    href: scripts/ci-reconcile-r2-customer-configs.sh
  - label: Seat-spec compiler (the image guard)
    href: scripts/compile-seat-spec.ts
  - label: Firm-inputs publisher (provisioning and the engagements merge workflow)
    href: operator/bin/lib/publish-firm-inputs.sh
  - label: The engagements repo's publish workflow, as prepared here
    href: docs/handbook/firm-inputs-publish-workflow.yml.example
  - label: Pause script
    href: operator/bin/pause-customer.sh
  - label: Sticky-stop clear runbook
    href: docs/runbooks/operator/sticky-stop-clear.md
  - label: Decommission script
    href: operator/bin/decommission-customer.sh
---

A client's Operator does exactly what its configuration says, and that configuration is a reviewed file in the repository, not a setting someone flips. Some changes the client makes themselves in their portal; everything else comes to SMD, is approved by the right person, and is made by an agent through a pull request.

## 1. How a change is asked for

| The client... | What happens |
|---|---|
| Clicks **Request a change** in their portal | It is recorded and emailed to team@ ("Operator change request"). It appears in the admin inbox at `/admin/operator/requests`. |
| Emails their Operator with a request | The Operator answers it if it is allowed to, and a request card tells team@ what happened. |
| Asks for a kind of work it has never done | The request goes to the client's ops workspace, where it is planned, made, checked and answered like any other; nothing waits on a proof. If it cannot be finished, SMD is told once and an agent finishes it ([Client Ops Workspaces](/admin/playbook/ops-machine)). Only a new kind of work done on the seat itself still waits: team@ gets "NEW KIND OF ASK", an agent runs a proof, and you read the result and accept it or decline. |
| Wants a routine itself changed (what it does, its limits) | That is a change to the agreement's list of routines, made in writing with the client. Work the agreement does not cover is new work, scoped and priced by the Captain. |

## 2. What the client changes alone

In the portal, the client's administrator can, without SMD:

- move the level of a kind of action up or down, and with it every routine that depends on that kind (the page lists them), but never above the highest permission the agreement allows for any of them; it applies right away and is logged. That limit is the client's permission to climb, not a schedule: SMD's own rule is that a routine moves up only once the evidence for the next rung exists (dated review observations, then the Captain's sign-off for acting on its own; [promotion checklist](https://github.com/venturecrane/ss-console/blob/main/docs/runbooks/operator/enable-gate-checklist.md)). When a client raises a routine before that evidence exists, tell the Captain; it is the client's call within the agreement, and SMD's job is to say what the evidence shows;
- pause and resume their Operator, where the agreement gives them that control;
- add and remove the people who can use the portal, but only where the seat's `customer.yaml` gives the client that control (`authority.overrides.people_access: client`). No seat authors it on 2026-11-09, so the portal refuses the change and SMD makes it on request (`src/pages/api/portal/products/operator/role-action.ts`);
- teach the Operator their firm's voice and output style by instructing it directly, if they are listed as one of its administrators.

A routine's level is one of the permission scale's four: Surfaces it (it reads and tells someone), Prepares it (it drafts for a person to send), Asks first (it acts once a person says yes; no routine is set there today) and Handles it (it acts on its own). Anything touching deadlines or money, or sending to opposing counsel or a court, is never set to Handles it (ADR 0075).

## 3. Who approves a change that comes to SMD

| Change | Approves |
|---|---|
| Fixing something so it works as already agreed | You |
| A new kind of work the agreement already covers | Nobody, when the client's ops workspace makes it; you, after the proof run, when the seat itself does it |
| SMD raising a routine to acting on its own (a client may raise it themselves up to the agreed limit; see section 2) | The Captain |
| Anything that adds scope, changes price or terms, or commits SMD to something new | The Captain |

Record the decision on the request in `/admin/operator/requests`: acknowledge, resolve ("SMD made the change") or decline. The resolver's name and time are stamped on it.

## 4. How the change is made

You ask an agent; the agent edits the client's configuration file (`operator/customers/<slug>/customer.yaml`), opens a pull request, and merges it when the checks pass. What happens next depends on what changed:

- **Some settings apply within about 15 seconds of the merge**, with no restart: routine levels and permissions, who may email the Operator, the Operator's administrators, escalation contacts, and similar. The exact list is `operator/core/caretaker/settings_safety.py`; if a change mixes live and non-live settings, none of it applies live.
- **Everything else needs a rebuild of the seat**: which client systems it connects to, the AI model, memory, the seat's role, people and spaces, and more. The agent rebuilds the seat and reports the result; it first checks that no task is running or held.
- **A new or changed skill** goes out as a skills release, with no restart. **A change to the Operator's code** goes out as a release, ring by ring across the fleet ([Deployment & Release](/admin/playbook/deployment-release)).

### Changing a firm's configuration

A firm's own working settings (the spend caps and models for its chronology, demand, drafting and litigation work, the patterns its litigation status reads, and its attorney roster: who its attorneys are and how each signs, in `attorneys/attorneys.json`) are not in `customer.yaml`. They live in the private client repository, `venturecrane/engagements`, under `operator/customers/<slug>/<kind>/`, because they are the firm's material and this repository is public. The firm's document formats, examples and writing style are not settings and are never kept in either repository: they live in the firm's own Document Library, in its case system, and that repository's checks refuse them.

- **To change one**, ask an agent to edit the file there and open a pull request in that repository. Merging it is the act: within a few minutes of the merge, the repository's "Publish firm inputs" workflow checks the new settings against the exact version of the Operator that firm's seat is running, and only then puts them where the seat reads them. Nobody runs a rebuild and no laptop is involved.
- **The seat picks the change up within about a minute** of the publish, without a restart, once the seat's live applier is running on it. A seat without it picks the change up at its next restart, and nothing else changes for that seat in the meantime.
- **To see that it landed**, ask the agent for `fleet status`: each seat's `firm_inputs` field names the version it holds. The workflow's own run also says, for each changed firm and area, `published` (with a short version tag), `refused`, `unreachable`, or `could-not-validate` (the check itself could not run, so nothing was published and the seat keeps the settings it had).
- **A refusal** means the new settings do not pass the checks for the version of the Operator the seat runs, so nothing was published and the seat keeps the settings it had. The run shows the check's first line. The usual causes are a typo or a missing required value (fix the file and merge again), or a setting the seat's version does not understand yet (the seat needs a release first). One firm's refusal never holds up another firm.
- A first-time setup still happens when a seat is first built, from the same files the same way.

## 5. Confirming it landed

Ask the agent for proof that it landed, not just that it merged. It can show the configuration-change record on the seat, the change in the seat's config history (`/admin/operator/config-history/<slug>`), or a live read from the seat. A nightly check also compares what is running with what was approved. When they differ it opens an issue, and the next change merged to main brings the seat back in line. The one exception is a change that needs a newer build of the Operator than the seat is running (a skill or routine its build does not carry yet): then the seat is left as it is, because adopting that change would stop it at its next restart, and one standing issue says so every night until the seat is rebuilt. The same rule holds the change back at merge time, so a change like this is not live until the agent rebuilds the seat ([Deployment & Release](/admin/playbook/deployment-release)).

## 6. Pausing and stopping

| Need | How | Who |
|---|---|---|
| Pause a seat (it stops working but stays reachable for diagnosis) | An agent runs `operator/bin/pause-customer.sh <slug> --reason "..."`, and `--resume` to undo | You decide; an agent does it |
| After any serious incident | Pause first, then lower the routines involved to Surfaces it ([promotion checklist](https://github.com/venturecrane/ss-console/blob/main/docs/runbooks/operator/enable-gate-checklist.md)) | You decide; an agent does it |
| What a pause holds | While a seat is paused, or stopped by its own cost or safety limit, nothing new is saved into the client's systems and no email goes to the client's people, for work in the ops workspace as well as on the seat, scheduled emails and replies held for later included (a note a person at SMD sends by hand still goes): a request being made there waits, a routine that comes due is not started, and a negotiation or litigation run waits where it is. A file whose upload had already begun finishes. Held work carries on by itself after the resume, saved once and answered once. A person at SMD filing by hand on that seat is refused too until the resume. The hourly triage lists held work as "paused, waiting on resume"; if the seat cannot read whether it is paused, work is held the same way and SMD gets one task, `seat_stop_unread` | Nobody: it is automatic |
| What a refusing limit holds | The seat's limit for saving into the client's systems (`internal_write` in its `customer.yaml`) covers the ops workspace too, as it covers the seat. Where that limit does not allow a save, or cannot be read, nothing new is saved and no reply goes for a request being made in the workspace, and a person at SMD filing by hand on that seat is refused at the same place. A file whose upload had already begun finishes. The client is sent nothing about it. SMD gets one task for the request, by its code: `seat_not_permitted` (the limit does not allow a save) or `seat_limit_unread` (the seat's settings, or its record of the client's own changes, could not be read), or `seat_held` (the seat holds it for a reason the workspace's own code has no name for yet: read the seat's own word on it). Mend the seat, then end that task; the request then carries on by itself, saved once and answered once | Holding is automatic. An agent mends the seat; what the limit should be is what the agreement says |
| A seat stopped itself (cost or safety limit) | Investigate first, then clear it with the **Clear stop** form in the admin portal, with a reason. Nothing resumes it on its own | Cost stop: the Captain. Other stops: you, after the investigation ([sticky-stop runbook](https://github.com/venturecrane/ss-console/blob/main/docs/runbooks/operator/sticky-stop-clear.md)) |
| Cut a client's Claude-connector access immediately | Revoke the grant; it takes effect on the next call, and only an admin can issue it again (ADR 0057) | You |
| End a client's seat for good | `operator/bin/decommission-customer.sh`, which rehearses by default and asks for the name twice before it destroys anything | The Captain decides; an agent runs it ([Customer Lifecycle](/admin/playbook/customer-lifecycle), section 11) |
