---
title: Clients & Commitments
section: running
order: 3
owner: captain
review_every: 30
last_reviewed: "2026-12-15"
summary: Which seats exist, which are clients and which are SMD's own, what we owe each client, and where the commercial detail lives.
sources:
  - label: Seat definitions (customer-yaml types)
    href: src/lib/operator/customer-yaml/types.ts
  - label: Seat directories (operator/customers)
    href: operator/customers
  - label: Fleet seat rule (rings.py)
    href: operator/bin/lib/fleet/rings.py
  - label: Obligation register CLI
    href: .claude/bin/register
  - label: Operator alerts page
    href: src/pages/admin/operator/alerts.astro
---

Every client the Operator serves runs on its own **seat**: an isolated machine with its own configuration, credentials and records. This page lists the seats, says which ones serve clients and which are SMD's own, and shows you where to read what we owe each client.

## The seats

The table below is generated from the seat folders in the repository, so it cannot fall out of date without the build failing. It shows what each seat is. It deliberately does not show who pays or on what terms; that is commercial detail and lives in the private engagements repository (see [Handoff Companion](/admin/playbook/handoff-companion)).

<!-- BEGIN GENERATED: seat roster. Regenerate with `npm run handbook:roster -- --write`; tests/handbook-integrity.test.ts fails while it is stale. -->

Seats declared in the repository (`operator/customers/`). Whether each one is running right now is on the Operator fleet page in the admin portal (`/admin/operator`), not here. A seat marked "stopped on purpose" has a `paused:` line in its `seat.yaml` saying why: its Machine is off by choice, and every monitor skips it by name until the line is removed.

**Client seats**

| Seat | Purpose | Product | Role | Vertical |
|---|---|---|---|---|
| `ashton-price` | client | operator | none | law-firm |
| `ashton-price-marketing` | client | operator | marketing | law-firm |
| `brokery` | client, stopped on purpose | hosted-agent | none | real-estate |
| `captain-mark` | client, stopped on purpose | hosted-agent | couples | mixed |

**SMD's own: pre-production**

| Seat | Purpose | Product | Role | Vertical |
|---|---|---|---|---|
| `ap-staging` | release-twin of `ashton-price` | operator | none | law-firm |

**SMD's own: demo**

| Seat | Purpose | Product | Role | Vertical |
|---|---|---|---|---|
| `pilot-smokeball` | demo, stopped on purpose | operator | none | law-firm |

**SMD's own: internal**

| Seat | Purpose | Product | Role | Vertical |
|---|---|---|---|---|
| `smd-guide` | internal, stopped on purpose | operator | guide | mixed |
| `smd-office` | internal, stopped on purpose | hosted-agent | none | mixed |

<!-- END GENERATED: seat roster -->

## What the kinds mean

Every seat declares a kind, and the kind never changes over the seat's life (`src/lib/operator/customer-yaml/types.ts`).

| Kind | What it is | Real client data? |
|---|---|---|
| customer | A real client's seat, doing their real work | Yes |
| proving | SMD's own seat connected to real systems with fictional matters, used to prove new work before a client sees it | No |
| preprod | The permanent pre-production gate every release passes through first | No |
| internal | A seat that works on SMD itself rather than in a client's business | No |
| sandbox | Disposable, realistic, no real data | No |
| demo | SMD's demo seat: a fictional firm on SMD's own test systems, shown to a prospect | No |

The **product** column says which commercial terms the seat is on: `operator` (built with the client) or `hosted-agent` (the stored value for an Operator bought online). Both are the one Operator; nothing on a seat branches on this column (ADR 0100). A **role** is a packaged job, such as `couples` ([ADR 0090](https://github.com/venturecrane/ss-console/blob/main/docs/adr/0090-hosted-agent-roles.md)).

Only `customer` seats appear in the hourly work-health checks as individual lines; SMD's own seats are counted together, so a problem on a client seat is never buried under test noise.

## Kinds and purposes

A seat carries two labels that answer different questions. Its **kind** (above, in `customer.yaml`) says whose records are on it. Its **purpose** (in the seat's `seat.yaml`, [ADR 0107](https://github.com/venturecrane/ss-console/blob/main/docs/adr/0107-seat-purpose-and-the-twin-gate.md)) says what it is for when SMD changes the Operator:

| Purpose | What it is for |
|---|---|
| client | Serves a client. Every client seat here is also kind `customer`. |
| release-twin | An exact copy of one client seat, named in its `twin_of`. It takes every release after its client seat; since 2026-12-15 the client no longer waits for it (ADR 0107). |
| demo | Shows the product on SMD's own test data. It gates nothing. |
| internal | SMD's own work. |

Every tool that used to name a seat now asks for a purpose instead, so renaming a seat or adding one is an edit to its `seat.yaml` and `npm run gen:seat-registries`, nothing else. Today the one twin is `ap-staging`, the exact twin of `ashton-price`. It replaced `smd-staging`, which was not an exact copy and was decommissioned 2026-11-11.

## What we owe

Every piece of work SMD owes a client is a row in the obligation register (see [What We Owe Clients](/admin/playbook/obligation-register) for how it works).

- **To read it,** ask an AI agent to run `.claude/bin/register list` (all clients) or `.claude/bin/register list --client <slug>` and summarize it for you. It is read from a terminal on purpose; there is no page for it. The agent needs a working copy of the repository and a signed-in Cloudflare tool, which the agent's own setup provides.
- **Anything overdue or unprovable** is flagged every night and shows on the Operator alerts page in the admin portal (`/admin/operator/alerts`), which also emails team@smd.services. You do not have to run anything to learn that something is late.
- **When an email promises a client something,** the session that read it records the promise before it closes. If you read a client's email yourself, tell an agent what was promised so it is recorded.

## Where the commercial detail is

Agreements, proposals and each client's dossier live in the private `venturecrane/engagements` repository under `operator/customers/<slug>/`, the same folder name as the seat. Pricing records live there under `pricing/`. Emails stay in the mailbox: read one there and cite its sender, date and subject; no copy is kept. This public handbook names the client and the seat, never the terms. See [Handoff Companion](/admin/playbook/handoff-companion) for how to get access.
