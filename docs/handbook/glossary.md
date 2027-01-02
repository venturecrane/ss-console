---
title: Glossary
section: running
order: 25
owner: captain
review_every: 30
last_reviewed: "2026-12-15"
summary: The venture's vocabulary, defined for a newcomer with zero context
sources:
  - label: CLAUDE.md (project instructions)
    href: https://github.com/venturecrane/ss-console/blob/main/CLAUDE.md
  - label: ADR 0037 (Operator Thesis)
    href: https://github.com/venturecrane/ss-console/blob/main/docs/adr/0037-operator-thesis.md
  - label: ADR 0064 (severity ladder)
    href: https://github.com/venturecrane/ss-console/blob/main/docs/adr/0064-operator-service-commitments.md
  - label: ADR 0071 (confirm and draft-for-review)
    href: https://github.com/venturecrane/ss-console/blob/main/docs/adr/0071-confirm-ceiling-and-hosted-agent-tier-ladder.md
  - label: ADR 0075 (routine levels)
    href: https://github.com/venturecrane/ss-console/blob/main/docs/adr/0075-routine-grid-compositional-enforcement.md
  - label: Ops triage agent orders
    href: https://github.com/venturecrane/ss-console/blob/main/operator/ops-machine/TRIAGE.md
  - label: Proof runbook, for a kind of task a seat has never done
    href: https://github.com/venturecrane/ss-console/blob/main/docs/runbooks/operator/work-kind-proof.md
  - label: Routine promotion checklist (rungs)
    href: https://github.com/venturecrane/ss-console/blob/main/docs/runbooks/operator/enable-gate-checklist.md
  - label: Invoice actions (send and present)
    href: https://github.com/venturecrane/ss-console/blob/main/src/pages/api/admin/invoices/[id].ts
  - label: Release rings
    href: https://github.com/venturecrane/ss-console/blob/main/operator/fleet/rings.yaml
  - label: ADR 0107 (seat purpose and the twin gate)
    href: https://github.com/venturecrane/ss-console/blob/main/docs/adr/0107-seat-purpose-and-the-twin-gate.md
---

Every term an agent's report or a Playbook page is likely to use, defined in plain words. When a word in a report is not here, ask the agent to explain it and to add it to this page.

## How to use this page

Definitions are short on purpose - one to three sentences each. Where a term carries more weight than a definition can hold, the entry points at the page or ADR that owns it. Terms are grouped: the business, running SMD day to day, the Operator's vocabulary, the technology under it, governance, infrastructure, and the two-layer taxonomy.

## The business and the people

**Captain.** The person who authorizes decisions. In this venture the Captain is Scott Durgan, the founder. A decision becomes canon only when the Captain authorizes it; the agent can propose but never self-govern (ADR 0030).

**The fleet.** Two uses. In agent tooling, the set of machines and agent sessions that do the venture's work; tasks can be dispatched to fleet machines (`crane_fleet_dispatch`) and run in parallel. In Operator operations (a "fleet release", the "fleet dashboard"), the set of all client and SMD seats (`operator/fleet/rings.yaml`).

**VCMS.** The enterprise memory and notes system (the "venture content management system") reached through the crane MCP. Agents never auto-save to VCMS without explicit Captain approval (CLAUDE.md, content-policy).

**crane MCP.** The shared enterprise tooling server (tools prefixed `crane_`) that loads session context, documentation, secrets verification, notifications, and memory. Every session starts by calling `crane_preflight` then `crane_sos` (CLAUDE.md, Session Start).

**A&P.** Short for Ashton & Price, the first client running an Operator in production. Handbook pages that cite the first live engagement use the abbreviation.

**obligation register.** The single list of every piece of work SMD owes a client, held in the D1 table `client_obligations` and read from a terminal with `.claude/bin/register list`. Most rows are imported nightly; obligations stated in client emails are recorded by the session that reads them (ADR 0088). See [What We Owe Clients](/admin/playbook/obligation-register).

## Running SMD day to day

**dossier.** The private file an agent must read before touching a client's engagement: what the client asked for, what SMD has agreed, and how to talk to them. It lives at `operator/customers/<slug>/dossier.md` in the private engagements repository, and a safety check blocks writes about a client whose dossier was not read first ([Handoff Companion](/admin/playbook/handoff-companion)).

**SOW.** Statement of Work: the signed scope, price and payment schedule for a consulting engagement. Signing it through SignWell creates and sends the deposit invoice ([Money](/admin/playbook/money)).

**DPA.** Data Processing Addendum: the contract terms on how SMD handles a client's data, signed alongside an Operator service agreement (`docs/legal/operator-dpa-template.md`).

**verify ID.** An id starting `vfy_` that names a recorded check of the live system: what was probed and what came back. A claim that something works on a real seat is accepted only with one, and the merge gate refuses runtime claims without it ([Building the Platform](/admin/playbook/building-the-platform)).

**projection drift.** When the copy of a client's configuration the console shows (`customer_configs`) or the copy a seat reads no longer matches what was approved in the repository. A nightly check opens an issue when it happens ([The Administrator's Week](/admin/playbook/administrators-week)).

**wake row.** The record a seat writes each time a scheduled routine is due: one saying it ran, or one saying it deliberately did not. A due time with neither means the schedule silently failed, and a nightly check reports it ([The Administrator's Week](/admin/playbook/administrators-week)).

**attested.** Evidence SMD can show exists but cannot check itself, such as a filing inside a client's own system where SMD's checks hold no credential. Different from evidence a check can probe directly ([What We Owe Clients](/admin/playbook/obligation-register)).

**`/eos` Check I.** The end-of-session step that asks whether the session read client email and, if so, whether every promise in it was recorded in the obligation register. It records; it never blocks ([What We Owe Clients](/admin/playbook/obligation-register)).

**team@.** `team@smd.services`, the shared inbox where SMD's systems send every alert and report, from "SMD Services Ops". Reading it is the first step of the daily routine ([The Administrator's Week](/admin/playbook/administrators-week)).

**healthchecks.io.** An outside service that expects a regular "still running" signal from each of SMD's watchers (the 2-minute alerter, the triage agent, each ops workspace) and emails when one goes silent. It is what makes an empty inbox trustworthy ([The Administrator's Week](/admin/playbook/administrators-week)).

**triage agent.** The AI agent that runs every hour on `smd-ops`, investigates each new work-health item with read-only tools, and emails team@ only when something needs a person's decision. What it handled stays on `smd-ops`, and the fixes it proposes wait in `~/state/fixes/` for the next agent session, with no approval asked. It may not change code, restart anything or message a client (`operator/ops-machine/TRIAGE.md`; [Work Health](/admin/playbook/work-health)).

**work health.** The hourly check of the work on every live seat: unanswered requests, stuck or held tasks, missed scheduled runs, dead sign-ins ([Work Health](/admin/playbook/work-health)).

**Urgent sign-in email.** An email sent every hour while a client sign-in is dead or a client system keeps failing to answer, because that seat's work in that client system has stopped until it is fixed ([Work Health](/admin/playbook/work-health)).

**smd-ops.** SMD's own operations machine. It runs the hourly triage agent, looks every two minutes for a client request handed to an ops workspace and wakes that workspace to take it (`operator/ops-machine/crontab`), and keeps archived agent transcripts for 30 days; it holds no client documents ([Client Ops Workspaces](/admin/playbook/ops-machine)).

**break-glass.** Doing something the normal rules forbid because a client is waiting and the normal path is down, such as opening client documents on a laptop when the workspace is broken. It must name a reason, and it is recorded ([Client Ops Workspaces](/admin/playbook/ops-machine)).

**SEV1, SEV2, SEV3.** The three severity levels of an incident. SEV1: the Operator is down or acted outside what the client authorized; work starts at once and the client hears within 24 hours. SEV2: degraded, worked the same business day. SEV3: a question or small request, answered the next business day (ADR 0064; [Incident Response](/admin/playbook/incident-response)).

**NO REPLY.** The alarm kind of **request card** (defined below): a person at the client asked the Operator something and had no answer: a minute or two after the Operator's turn on it ended, or 30 minutes after it last did anything on it.

**SHORTFALL.** The older name of the team@ email about a **shortfall** (below). Since 2026-11-02 it reads `[SMD Ops] <seat>: a reply did not go out` or `a limit stopped the work`, and other shortfalls go to the triage agent without an email.

**kind of work (once called a lane).** One sort of task the Operator has settings for, such as a medical chronology, a demand letter, or drafting one class of document. The list is `operator/contracts/work-kinds.yaml`, and each seat's switches for them are in its `kind-proofs.yaml` (`docs/runbooks/operator/work-kind-proof.md`).

**job runner, work runner.** Two old names for the **Document Deliverables System** (below). Some code, file names and alert emails still carry them.

**hand work.** Work on a client's request done by a person's Claude session in the client's ops workspace, because the Operator could not finish it. It is a stopgap and a defect to close, never the normal way a request ends (CLAUDE.md).

**handed (once called a hand-over).** Said of a request passed from the Operator Agent to the client's ops workspace, to be made there. Every request for a chronology, a demand, a drafted document, papers from a file or a litigation list goes this way as it arrives, on a seat switched for it; so does a request the seat has no recipe for or has not answered 30 minutes after it last did anything on it. The work is checked, saved and answered from there with nobody at SMD reading it first; SMD is told when it cannot be finished ([Client Ops Workspaces](/admin/playbook/ops-machine)).

**READY.** The word for a feature that is truly done: built and merged, rehearsed at no cost on real saved inputs, running on the seat, with every gate open for the client's request, and watched by the hourly triage. Merged or tested alone is not READY (CLAUDE.md, "Done means the client can do it").

**NEW KIND OF ASK / proof run.** The older route for a kind of work a seat has never done: the seat holds the task and emails team@ "NEW KIND OF ASK", an agent does the whole task on the client's real matter with nothing saved or sent, and you read the result before it runs for real. It now applies only to the few kinds still done on the seat itself. A request handed to the client's ops workspace never waits on a proof run, whatever kind it is (`docs/runbooks/operator/work-kind-proof.md`).

**held task.** A task that stopped before delivering, because a check failed or it could not go on. SMD is told once, with the reason, and an agent finishes it or explains. For a request in the ops workspace, SMD is told by a page and a note in the workspace's inbox; for work still done the older way, by the "[SMD Ops] Coordinator held" email ([Client Ops Workspaces](/admin/playbook/ops-machine)).

**staged send.** A message SMD needs a client's seat to send with exact words and files SMD made. The Captain approves the words, recipient and files, and an agent sends it through the seat's own safety checks and record (`docs/runbooks/operator/staged-send.md`).

**SMD note.** A message in which the Operator tells a person at the client, in words the Captain approved, something SMD did for them (`docs/runbooks/operator/smd-note.md`).

**change request.** A client's request to change their Operator, made with the **Request a change** button in their portal; it emails team@ and appears at `/admin/operator/requests` ([Changing a Client's Operator](/admin/playbook/changing-a-clients-operator)).

**Pause.** Stops the Operator. The seat's machine keeps running so an agent can look at it. A pause also holds what the ops workspace was doing for the client: nothing new is saved or sent until the resume, and the work then carries on by itself. An agent runs `operator/bin/pause-customer.sh`, and the same script resumes it ([Changing a Client's Operator](/admin/playbook/changing-a-clients-operator)).

**decommission.** Ending a client's seat for good with `operator/bin/decommission-customer.sh`, which also destroys its ops workspace. The Captain decides; an agent runs it ([Customer Lifecycle](/admin/playbook/customer-lifecycle)).

**present vs send (invoice).** **Present** makes an invoice payable in the client's portal without emailing anyone. **Send** has Stripe email the invoice and the system send its own notice (`src/pages/api/admin/invoices/[id].ts`; [Money](/admin/playbook/money)).

**onboarding fee (stand-up fee).** The one-time fee for **Onboarding** (below), billed as its own invoice (stored as type `onboarding`), separate from the monthly retainer ([Money](/admin/playbook/money)).

**ACH (bank debit).** Paying straight from a bank account. It is each seat's default payment method and carries no fee; a card adds a 3% processing fee ([Money](/admin/playbook/money)).

**P0, P1 (issue priority).** Labels on GitHub issues (`prio:P0`, `prio:P1`); P0 is the most serious. The nightly safety checks report as P0 or P1 issues, and reading them is part of the daily routine ([The Administrator's Week](/admin/playbook/administrators-week)).

**rolling issue.** One GitHub issue that a scheduled check keeps updating run after run, instead of opening a new one each time, and closes when there is nothing to report. "Handbook: pages due for review" and "Obligation register: overdue or unverifiable work" are rolling issues.

**pull request (PR) and required checks.** Every change to SMD's code and configuration is proposed as a pull request; it merges only when every required automated check passes, with no person's approval needed ([Who Does What](/admin/playbook/who-does-what)).

**live-apply vs rebuild.** A merged change to a client's configuration either takes effect on the running seat within about 15 seconds (routine levels, permissions, who may email the Operator, and similar), or needs the seat rebuilt (client systems and communication channels, the AI model, memory and more), which an agent does and reports ([Changing a Client's Operator](/admin/playbook/changing-a-clients-operator)).

**fleet release, skills release.** How a change to the Operator itself reaches the seats. A fleet release ships new Operator code ring by ring (see **ring** below) and rolls a seat back on its own if it fails its checks; a skills release ships new or changed skills with no restart ([Deployment & Release](/admin/playbook/deployment-release)).

**Claude-connector grant.** Permission for a person at a client to reach their Operator from their own Claude app. SMD can revoke it at once, and only an admin can issue it again (ADR 0057; [Changing a Client's Operator](/admin/playbook/changing-a-clients-operator)).

**private companion.** The `admin/` pages in the private engagements repository that hold what cannot be public: accounts, recovery contacts, vendor bills, and each client's commercial detail ([Handoff Companion](/admin/playbook/handoff-companion)).

**Max login.** The Captain's personal Claude subscription login. Agents, `smd-ops` and hand work on an ops workspace run Claude on it today, which is one of the single-person dependencies on [Continuity](/admin/playbook/continuity); everything code starts on a client's workspace runs on that client's own Anthropic key instead. He has three subscriptions (accounts A, B and C); the ops machines run on them through a long-lived token per account and move a session to the next account when one reaches its usage limit ([Client Ops Workspaces](/admin/playbook/ops-machine)).

## The Operator's vocabulary

The Captain set these words on 2026-12-26, in the [Product Definition](/admin/playbook/product-definition), which governs. Each definition says how the product should work; where the product does not do that yet, the entry says what it does today. Names stored in code, files, settings and databases are being changed to these words, and are translated where a person reads them, so until [that work](https://github.com/venturecrane/ss-console/blob/main/docs/plans/product-definition/alignment.md) is done a file may still say `job`, `lane` or `entitlements`.

### What it is and how it is built

**The Operator.** Short for the SMD Operator. It always means the whole employee, never one part of it. The SMD Operator is an AI employee, positioned like a remote employee. It isn't specific to law firms, to email or to text. The part that thinks and talks with people is the Operator Agent, always both words. SMD trains the Operator, and the client directs its work. When a new kind of request comes in, SMD helps fulfil it by hand, then trains the Operator to do it alone. It competes with a hire, not with software (ADR 0037). See [The Operator Thesis](/admin/playbook/operator-thesis).

**Workspace.** A place where work is done. There are two today, and there could be more: the seat workspace and the ops workspace. Not Google Workspace, which is always written with "Google".

**seat workspace (the seat).** The client's own machine, where the Operator deals with people and does smaller tasks. "The seat" for short. Each seat is named by its slug (for example `ap-staging`) and has its own `operator/customers/<slug>/customer.yaml`, its own Fly Machine, and one row in `fleet_status`; one client may hold several seats (migrations 0089, 0093).

**ops workspace.** The separate machine where deliverables are made. It reaches the client's systems only through the seat. Each client has its own (`ops-<slug>`), and it is the only place that client's documents are opened and worked on; never a laptop ([Client Ops Workspaces](/admin/playbook/ops-machine)).

**System.** A set of components that work together to do one kind of work. It can span any number of workspaces. Name a system for what it produces. The Core System is the one exception. The client's own software is a **client system**, always both words.

**Component.** One part with one role. More than one system can use it. Name it for what it does, and keep that name different from the thing it looks after: the Recorder keeps the Record.

**Agent.** A component that thinks for itself. The rest are plain code or stores. (SMD's own Claude sessions are also called agents on these pages: build agents, the triage agent.)

### The Core System

**Core System.** Every Operator has it, and every request goes through it. It lives in the seat workspace and has one agent, the Operator Agent. Its nine components follow.

**Operator Agent.** The agent that reads requests, thinks, talks with people and does the smaller tasks. It hands the bigger ones to the Coordinator. The Document Deliverables System's code saves the checked document once and sends the one checked reply, acting through the seat; the Operator Agent doesn't write it again. Always both words. In the names of some finished documents "Operator Agent" is an older stamp that means the whole product.

**Gatekeeper.** Checks that each incoming message is genuine and who sent it.

**Scheduler.** Starts the routines on time. Today the seat queues a routine and, for the ones made in the ops workspace, the Coordinator starts its program there.

**Knowledge Base.** Holds the handbook, the standards and the memory.

**Connectors.** The links to the client's systems, one for each system. In `customer.yaml` a connector's prefix says how it is made: `mcp:` is a vendor or vetted-community MCP server (preferred); `build:` is an adapter SMD maintains for work that is not tool calls (when no acceptable MCP server exists, SMD writes its own MCP server first); `synthetic:` is a stand-in for a client with no practice-management system (ADR 0020).

**Broker.** Holds credentials and acts on the Operator Agent's behalf. It checks each act against what the client authorized, so the agent never holds those credentials (ADR 0045). Today it does not hold every credential: some client systems' sign-ins stay with the seat's gateway process. Not a real-estate broker.

**Enforcer.** Checks permissions before the Operator acts. Today it checks what the Operator Agent does on the seat; what the ops workspace saves first asks the seat for the client's own limit, and what it sends goes through that work's own checks.

**Recorder.** Writes down everything the Operator did. The step that records one delivery or one rule is not this component: call it the delivery record step or the rule record step.

**Caretaker.** Picks up changes to the settings and tells SMD the Operator is healthy.

### The Document Deliverables System

**Document Deliverables System.** This is what used to be called the job runner. It is added when a client needs documents made, and it does most of its work in the ops workspace. Its six components follow (`operator/document_deliverables/README.md`).

**Coordinator.** Takes each request from the Operator Agent, passes it from one role to the next, and holds the cost limit. It is code, not an agent.

**Lead.** The agent that works out what is being asked for and writes the plan.

**Worker.** The agent that makes the deliverable from that plan.

**Checker.** The agent that checks it before it goes out, with proof for anything it calls wrong.

**Supervisor.** The agent that keeps every request moving and tells SMD when one is stuck. It doesn't judge the work. Today it is code that starts each request and restarts a stopped one, and it asks an agent only when a request has stopped, or once an hour.

**Library.** The client's own finished examples, which the Worker starts from. It is also part of Standards, below, where it is the client's own finished examples, in any medium. Today it holds Word documents only, and files and settings call it the Document Library: a folder of the client's own forms, bases and finished examples in its own matter system.

### Access: what can it get into?

**client system.** One of the client's own systems. Always use both words, because "system" alone means one of the Operator's.

**Credentials.** What lets the Operator into a client system.

**Access level.** What those credentials let it see and do in each part of a client system. That system sets and enforces it, so it's what is possible.

### Communication: how do we talk with it?

**communication channel.** A way people and the Operator talk, such as email, messaging or phone. Always use both words. Email is both a communication channel and a client system it has access to.

**Contacts.** The people it talks with. Today they are several lists in `customer.yaml`, not one.

### Knowledge: what does it know?

**Handbook.** How the work gets done here. It holds house rules and skills. This is the client's handbook inside its Operator; the one you are reading is SMD's own.

**Standards.** What good looks like at this client. There is a baseline for the whole client, and a person can have their own. Standards are Format, Style and the Library.

**Format.** The fixed parts, which can be checked.

**Style.** The character of the work, which is judged. Voice is style in writing. Writing as someone is Style. Writing to someone is a Relationship.

**Memory.** What it learns by working here. Memory is Relationships and Experience.

**Relationships.** Knowing the people, such as how they like to work, the words they use and how much help they want. The Operator Agent uses what it has learned about a person, and the Lead, Worker and Checker read what it has noted about the person who asked.

**Experience.** Knowing the job from having done it here. Today it has no home of its own in the product.

### Authority: what is it allowed to do?

**Permissions.** What the client allows the Operator to do. Our product sets and enforces them. Access level and permissions must both allow an act, and the tighter one wins. Unset means no. If nobody has set a permission, the answer is no. The settings store them as `permissions`, or as `entitlements` in a file not yet changed.

**the permission scale: Surfaces it, Prepares it, Asks first, Handles it.** One scale for everything it does. Surfaces it: tells you about it. Prepares it: gets it ready for you. Asks first: does it once you say yes. Handles it: does it. The client portal shows this one scale, set per kind of action, and a routine shows the level of the kind it depends on. A routine list uses the same four words, or an older spelling that is read as one of them; the settings the Operator's machine enforces still use older ones for them (see **draft-for-review and confirm**).

### Work: what does it do?

**Job.** Everything it is responsible for at a client. Never one piece of work, though code and alert emails still use it that way.

**Task.** Any one piece of work.

**Deliverable.** The finished product of a task, when there is one.

**Routine.** A standing task that starts without anyone asking. Its definition lives in six artifacts, from the agreement's schedule to `routine-grid.yaml` and the skill body (`docs/runbooks/operator/routine-lifecycle.md`, ADR 0075).

**Request.** One message asking for work. It holds one or more tasks.

### Accountability: how do I know what it did?

**Record.** Everything it did, which it can't change. Each entry is chained to the one before it, so a change made any other way shows.

**Updates.** What it tells you without being asked.

### Onboarding and day one

**Onboarding.** Everything SMD does to get the Operator ready before it starts. This replaces "implementation".

**Day one.** Its first day in the seat, once onboarding is done. It is effective from that day, like a trained and experienced new hire, and keeps learning from there.

### Words we've retired

| Don't say | Say |
|---|---|
| Implementation | Onboarding |
| Job runner | Document Deliverables System |
| User Profile | Style or Relationships, whichever is meant |
| Entitlements, ceilings, exposure | Permissions |
| Channel, on its own | Communication channel |
| Connection | Client system, credentials or communication channel |
| Job, for one piece of work | Task |
| System, for the client's software | Client system |
| Operator, for only the part at the seat | Operator Agent |
| Admin console | Admin portal |
| Hosted agent, or a self-serve version | The Operator |
| The roles | The Document Deliverables System, or the component by name |
| Persona | The Operator; a second identity is a second Operator |
| Principal | Administrator |
| Lane | Kind of work |
| Work runner | Document Deliverables System |
| Handover | Handed to the Document Deliverables System |
| Finisher | Coordinator |
| Monitor, for the agent | Supervisor |
| Trust ceiling, tier | Permissions, level |

## The technology under the Operator

**harness / guide / memory.** The three things that together form the Operator's moat, per ADR 0037 Tenet 4. The harness is the runtime and its governance; the guide is the operational expertise SMD supplies; the memory is what the Operator learns about the customer's business. No single feature is the moat - calling one feature "the moat" is a category error.

**Hermes (the substrate).** The third-party agent runtime the Operator is built on: `NousResearch/hermes-agent` (MIT-licensed). The architectural posture is "Hermes is the substrate, trust it" - skills, memory, the tool registry, MCP integration, and approval machinery are native and not reinvented (CLAUDE.md, Operator Architecture; ADR 0015).

**the overlay (hermes-smd-overlay).** SMD's own code that runs on top of Hermes, at `operator/hermes-smd-overlay/` in this repo and baked into every seat image. Until 2026-10-22 it was the separate repo `venturecrane/hermes-smd-overlay`, pinned by `OVERLAY_REF` (ADR 0095). It is plugin-only: it MUST NOT modify Hermes core files. We build only what Hermes won't (CLAUDE.md, Operator Architecture; ADR 0015).

**customer.yaml.** The file that holds everything set for one client's Operator: its name, skills, permissions, voice, connectors, memory and schedules. Git is its source of truth, with portal D1 and per-customer R2 as materialized replicas (ADR 0094, which superseded ADR 0012). It is also a security boundary (ADR 0026).

**vertical pack.** A quick-start template that configures an Operator for a specific industry (law, marketing, insurance, etc.). Packs turn the universal capability into something recognizable to a customer (ADR 0037 Tenet 5; architecture in ADR 0022). A pack is a starting point, not a claim of expertise in the client's business. See [Vertical Packs](/admin/playbook/vertical-packs).

**role (`seat.role`).** A packaged Operator offering: persona and safety rules, skills, default routines, privacy model, required client systems and seat template, kept at `operator/roles/<role>/` and selected by `seat.role` (ADR 0090). It is a different axis from `seat.product` (how a seat is sold and governed), a surface (the interface, ADR 0084) and a vertical pack (an industry). The roles are couples, marketing and guide (ADR 0090, ADR 0098, ADR 0105). It is not the roles of the Document Deliverables System (Lead, Worker, Checker and the rest), and it never means a permission role.

**space.** On a seat shared by several people, the privacy partition a turn runs in: `shared`, or one person's own space. A person sees the shared space plus their own; the shared space sees only itself (ADR 0091).

**seat purpose.** What a seat is for, written as `purpose:` in its `operator/customers/<slug>/seat.yaml`: `client`, `release-twin`, `demo` or `internal`. Every tool that once named a seat asks for a purpose instead, so a seat is renamed or added by editing that one file (ADR 0107; [Clients & Commitments](/admin/playbook/clients-and-commitments)). Different from a seat's kind, which says whose records are on it.

**release twin.** A seat that is an exact copy of one client seat (named in its `twin_of`) and takes every Operator release after that client seat. Since 2026-12-15 a release goes straight to the client seat and the twin follows (ADR 0107). Today `ap-staging` is the twin of `ashton-price` (ADR 0107).

**Named Administrator.** The client's person, named in the signed agreement, who may administer their Operator: apply client-wide rules, establish its voice, and change what it may do, by kind of action. In configuration these people are `scope.admins` (ADR 0085). A rule about how documents are written needs no administrator: anyone on the client's staff states it in their own words, the Operator says it back, does it, and they take it back the same way; an administrator can take back anyone's. Corrections and permissions are still an administrator's.

**hosted agent.** Retired name for the Operator bought online: a published-price personal agent subscription bought at `/agent` and set up by SMD from the online-purchase preset (ADR 0067). It is the same Operator, not a second product (ADR 0100); only its commercial terms differ. Its rows carry the product slug `operator-online` (migration 0160); the old value survives as a `seat.product` value, read as an Operator, and in where a buyer came from (`hosted-agent-self-serve`).

**heartbeat.** The status report each seat posts to `POST /api/internal/heartbeat` about every 60 seconds. The console upserts it into `fleet_status`, and the `ss-fleet-alerts` pager pages when it goes stale (ADR 0023; `src/pages/api/internal/heartbeat.ts`).

**request card.** A one-line record the seat posts for every request a person sends it (`replied`, `no_reply`, `job_done`, `lane_unproven` for a kind of work not yet proven on the seat, `held_reply` when the requester writes again on a held task, or, for a request handed to the client's ops workspace, `handed`, `handed_done` and `handed_waiting`, the NO REPLY of a handed request nobody there picked up in 30 minutes), which the console emails to SMD ops, so an unanswered request does not look like a quiet day (migrations 0122, 0125, 0136, 0155). A seat may also say `task_done` for `job_done` and `task_for_workspace` for `lane_unproven`; the console reads each pair as one kind (migration 0161). A `job_done` card may name the request kind (`document-drafter.discovery_response`); the console stores it in `task_kind`, never in the email.

**shortfall.** A time the Operator could not give a person what they asked: refused, hit a limit, failed, or did only part of it. The seat reports shortfalls on its heartbeat and SMD is paged (migration 0120).

**persona.** Retired (the Captain, 2027-01-01): say the Operator; a second identity is a second Operator. It was a distinct identity one Operator could present (ADR 0011); every Operator has had exactly one. Settings, stored names and pages still carry the word until the alignment list's row 34 is closed.

## Governance and safety

**action class.** A coarse grouping of operations (for example read, send, destructive, code-execution) used to set permissions at a manageable grain. A permission is set per action class per identity, which keeps the policy linear rather than per-operation exponential (ADR 0025).

**autonomy ceiling, exposure.** Older words for **Permissions**, still used in ADR 0025 and in the settings. They split a permission in two: may the Operator start this on its own, and may its output reach the outside world? Set per action class, enforced by code and recorded; the agent can never raise its own (ADR 0025, companion ADR 0026).

**fail-closed.** The default safety state: an act with no permission set for it is refused - no send, no draft, nothing (ADR 0035). It is how "unset means no" is enforced. Unconfigured is a safety state, not an identity; the harness imposes no defaults (ADR 0037 Tenet 3).

**taint gate.** An injection defense: a turn that has been fed untrusted external content is marked (a sticky session taint) and cannot then autonomously send, destroy, or execute. It is an integrity control, not a permission - authoring it off opens a hole and grants no capability (ADR 0027).

**sticky stop / HARD_STOP / cost stop.** The seat's automated circuit breaker. It moves from `OK` to `HARD_STOP` on recorded conditions such as cost spend or repeated tool failures, and the stopped seat stays stopped until someone investigates and uses the **Clear stop** form in the admin portal. A stop caused by spending is a cost stop, and only the Captain clears it (ADR 0062; `docs/runbooks/operator/sticky-stop-clear.md`).

**routine level.** How far one routine may go, on the permission scale. An agreement may use the older words: flag-only is Surfaces it, prepare-and-route is Prepares it and auto-handle is Handles it. A routine's level in force is the level of the kind of action it sends under. Anything touching deadlines or money, or sending to opposing counsel or a court, is never set to Handles it (ADR 0075). Surfaces it is a rule the skill follows and the audit record checks; the hard enforcement is the limit check at every tool call.

**draft-for-review and confirm.** Two settings for an outside email. Under draft-for-review the Operator drafts and a person at the client sends it themselves; under confirm the Operator asks a person yes or no in the same conversation and, on a yes, sends it itself (ADR 0071).

**promotion ladder and rung (the exposure ladder).** The three steps a routine climbs before it may act on its own: rehearsed against a fake firm (rung 1), drafting on the client's seat under review (rung 2), acting on its own with the Captain's signed approval (rung 3). Each rung needs its own written evidence, and after a SEV1 the routine drops to the bottom and climbs again (`docs/runbooks/operator/enable-gate-checklist.md`).

**shadow firm.** A standing rehearsal in which a fake, hostile client is played against a test seat to replay every kind of incident SMD has had; a routine's first rung is a passing shadow-firm run (`docs/runbooks/operator/shadow-firm.md`).

**demotion rule.** The rule, decided in advance, that any SEV1 pauses the seat and drops every routine involved to the bottom rung until the root cause is fixed and the incident has been rehearsed against the fix ([Incident Response](/admin/playbook/incident-response)).

**DWD (domain-wide delegation).** A Google Workspace (Google's office suite, not one of the Operator's workspaces) mechanism that lets a service account act as a specific user for a specific operation. The Operator uses per-operation DWD subjects, validated by the broker against the authored managed-mailbox list, to manage a person's mailbox.

## Infrastructure and connectivity

**MCP.** Model Context Protocol - the standard interface by which the Operator connects to external tools and services. The connector strategy is MCP-first: use a vendor or vetted-community MCP server where one exists (ADR 0020).

**Honcho.** A memory subsystem within Hermes that draws conclusions about people the Operator interacts with. SMD's disposition is "mirror, don't gate": when SMD configures it for an engagement, conclusions are mirrored to the seat's Machine-local `persona_observations` store with provenance, and Captain dismissal deletes the conclusion from Honcho (ADR 0016; the per-customer D1 first named here was never built, ADR 0062).

**D1.** Cloudflare's SQLite database service. The console's database is the D1 `ss-console-db`; see [Data Model](/admin/playbook/data-model).

**R2.** Cloudflare's object storage. It holds documents, SOW PDFs, and each seat's published config under `vaults/<slug>/` (`wrangler.toml`).

**Fly Machine.** The Fly.io virtual machine a seat runs on, one per customer, named `hermes-<slug>` (ADR 0007).

**reprovision.** Rebuilding or redeploying one seat's Machine from its authored config with `operator/bin/reprovision.sh <slug>`, which wraps `provision-customer.sh` under Infisical credentials.

**ring (rollout).** A group of seats that takes a fleet release together. `operator/fleet/rings.yaml` orders them: the client seats first, then SMD's own seats and the release twins, and a failure in one ring halts the rollout before the next. No seat waits on its twin (ADR 0107, 2026-12-15). See [Deployment & Release](/admin/playbook/deployment-release).

**Infisical.** The one secrets vault for SMD; every credential is stored at the `/ss` path and pushed from there to the runtime stores. See [Secrets & Access](/admin/playbook/secrets-access).

**Clerk.** The identity service behind sign-in for both the admin portal and the client portal (`src/middleware.ts`).

## The two-layer taxonomy

**The delivery taxonomy.** The six categories of what SMD does (process design, custom internal tools, systems integration, operational visibility, vendor/platform selection, AI & automation), the source of truth for marketing and doctrine (ADR 0001). That ADR set a second, five-item list beside it for what the assessment call captures; its code was removed on 2027-01-01, so the six categories stand alone.

## Related

- The decisions these terms come from: [The Decision Stack](/admin/playbook/decision-stack) and the [ADR Index](/admin/playbook/adr-index)
- Where the documents live: [Docs Map](/admin/playbook/docs-map)
