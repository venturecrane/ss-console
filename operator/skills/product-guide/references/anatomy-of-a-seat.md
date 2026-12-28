# Anatomy of a Seat

A seat is the workspace where one client's Operator works. This document describes what it is made of: the machine, the software on it, the control layer, where it keeps its data, where its configuration comes from, and what SMD authors for each client.

Labels used here, as defined in [INDEX.md](INDEX.md): running for a client today; built, set up per client; configured per engagement. Every capability described is one SMD can set up for a client.

## The machine

Each client seat is its own dedicated machine. There is no shared runtime between clients. Running for a client today.

- **Size.** The seat configuration sets the machine's region and size. Seats today use one of three memory tiers: 2 GB, 4 GB or 8 GB, on shared processor cores. A seat that runs heavy queued tasks can also set a separate memory limit for each kind of task.
- **Storage.** Each seat has one 10 GB storage volume of its own.
- **Region.** Set per seat in its configuration.
- **Who changes it.** SMD, by a reviewed change followed by a rebuild of the seat.

## The software image

Every seat runs the same software image. SMD changes it by a reviewed change, then builds and releases it to seats in order. The image holds three things.

- **An open-source agent runtime.** It runs the model loop, skills, memory files, the tool registry, schedules and the links to communication channels. It runs unmodified. The whole fleet is pinned to one exact version, and the build fails if the version does not match.
- **SMD's control layer.** This is where SMD's rules live. It is built as plug-ins to the runtime and must not modify the runtime's core. The version a seat reports is the SMD release it was built from.
- **Connectors.** Connectors, one for each client system, are built into the shared image, each in its own isolated environment. A connector does nothing until a seat's configuration binds it. Connectors are not installed separately for each client.

## Separate system users

Three separate system users run on each seat: one for the Operator Agent (the agent, below), one for the Broker, and one for queued tasks. Because they are separate, the agent cannot read the Broker's send credentials and cannot rewrite the audit record. Running for a client today.

## Start-up and self-checks

- **Start-up.** A privileged start-up step fetches and validates the seat's configuration, sets file ownership, gives the send credentials to the Broker, runs boot checks, and then starts the agent as the less privileged user.
- **Boot checks.** The seat may only bind its own storage area. If its configuration points anywhere else, the seat refuses to start. The authored rules on disk cannot be written by the agent. Running for a client today.
- **Liveness supervisor.** If the agent's process hangs, a supervisor stops it so the machine is replaced cleanly. Restarts are counted and bounded.
- **Self-test.** A list of checks runs at boot and every hour. The result is reported in the seat's heartbeat.

## The control layer by capability group

The control layer is a set of plug-ins. They fall into five groups.

| Group                      | What it does                                                                                                                                                                                                                                                                                                                                                                               |
| -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Governance                 | Checks every tool call against the client's written permissions and the outbound content gates. Tells the agent who the sender is and what standing they have. Fences off untrusted content so it cannot pose as instructions. Writes audit entries. Proves that the runtime's checkpoints actually fire.                                                                                  |
| Communication and delivery | Routes inbound messages and records where they came from. Sends replies only to the recorded sender. Sends calendar invitations through the audited send path. Handles attachments without the agent holding the bytes or the credentials. Transcribes voice notes from listed senders. Answers through connected assistant apps. Provides brokered access to a client's Google Workspace. |
| Memory and authoring       | Keeps per-person working preferences. Keeps a ledger of corrections from the client's administrators. Sets voice and output shape through conversation. Keeps records inside authored folders.                                                                                                                                                                                             |
| Work execution             | Queues tasks and lets the agent submit and check them. Applies a final check on drafted documents. Keeps an escalation ledger. Reads the web through a sealed reader. Attributes model usage to each person. Tracks failures per connector.                                                                                                                                                |
| Multi-person seats         | Supports seats shared by several people with different roles. These do nothing on a seat that does not author more than one person.                                                                                                                                                                                                                                                        |

## The components on a seat

| Component                    | What it does                                                                                                                                                                                                                                                                                                                                       | Today                      |
| ---------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------- |
| Broker                       | A separate process under its own user. It holds the send credentials, and grants single-use permission for each call. It decides who a reply goes to and enforces the participant fence (see [request-lifecycle.md](request-lifecycle.md)).                                                                                                        | Running for a client today |
| Gatekeeper                   | The seat's only public web address. It verifies that each incoming message is signed by the sending service, then passes it to the agent on the machine. It also hosts the sign-in callback for connected accounts, the read endpoint the Admin portal uses, the endpoints for changing a routine's permission and for pausing, and the heartbeat. | Running for a client today |
| Enforcer                     | Checks the client's written permissions before every tool call (see [permission-model.md](permission-model.md)).                                                                                                                                                                                                                                   | Running for a client today |
| Recorder                     | Writes the audit record, inside the Broker's process. One audit entry per tool call, each chained to the one before by a cryptographic hash. It is the only writer. There is no way to update or delete an entry. The agent can read it only.                                                                                                      | Running for a client today |
| Document Deliverables System | Takes each queued task the seat hands off and makes the deliverable, in the client's ops workspace, a separate machine that reaches the client's systems only through the seat. Added when a client needs documents made. See [jobs.md](jobs.md).                                                                                                  | Running for a client today |
| Scheduler                    | Starts routines on time. Routines that run on a schedule are authored in the seat configuration and loaded into the runtime's scheduler at every boot. A check that runs first can decide not to wake the agent at all when there is nothing to do.                                                                                                | Running for a client today |

## Where a seat keeps its data

All of a seat's working data lives on the seat's own storage volume. Each seat has its own local database files. There is no shared per-client database in the cloud.

| Store             | What it holds                                         | Notes                                                                                                            |
| ----------------- | ----------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------- |
| Profile home      | The worker's identity, configuration and skills       | Rebuilt from authored configuration at boot                                                                      |
| Flat-file memory  | Notes the runtime keeps                               | Can be switched off per seat, for example on a seat shared by several people                                     |
| Agent-state store | Learned preferences                                   | Written by the agent through its tools                                                                           |
| Permissions       | A client's changes to a routine's permission          | Always held at or below the highest step agreed with SMD, checked when written and when read. Survives a rebuild |
| Stop state        | Pause and safety-stop state                           |                                                                                                                  |
| Request index     | One entry per request                                 | Message text is cleared after 7 days; rows are deleted after 30 days                                             |
| Task state        | Queued tasks and their working folders                | A task's working folder is deleted 72 hours after the task ends                                                  |
| Task caches       | Extracted text and per-task state reused between runs | Survive a rebuild by design. Removed on request for a given record                                               |

## Where configuration comes from

| Source                                            | What it is                                                                                                                                                                                                                  | Who writes it                                                                                                                                                   | Today                      |
| ------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------- |
| The seat configuration file                       | The seat's authored configuration                                                                                                                                                                                           | SMD only, by a reviewed change. No path in the Client portal or the Admin portal writes it. It is published to the seat automatically when the change is merged | Running for a client today |
| Live configuration applier, part of the Caretaker | A privileged process on the seat that checks for a new configuration every 15 seconds. It applies a change live only if every changed setting is on its allow-list. Otherwise the change waits for the next boot or release | Running for a client today                                                                                                                                      |
| Signed seat specification                         | A signed, compiled copy of the configuration that the seat verifies and reports on                                                                                                                                          | Built, set up per client (it is checked and reported alongside the configuration the seat applies)                                                              |
| Admin portal copy                                 | A read copy of each seat's configuration and its history, kept for the Admin portal                                                                                                                                         | Running for a client today                                                                                                                                      |
| Runtime overrides                                 | A routine's permission (never above that highest step), pause, and voice and format specifications                                                                                                                          | Client administrators, where the agreement allows. Running for a client today                                                                                   |
| Task inputs                                       | Per-task limits, model choice, house style and examples                                                                                                                                                                     | SMD, in a private repository, published to the seat                                                                                                             | Running for a client today |
| Skills release                                    | A versioned bundle of skills, swapped in without a restart                                                                                                                                                                  | SMD                                                                                                                                                             | Running for a client today |

Settings that can change live include: what each routine may do on its own; whether a skill is on, how it starts and its settings; the roster of people and administrators; escalation routing; inbound triggers; output-class settings. Settings that never change live include: the industry label, the model, memory settings, the seat's identity, its region, its connectors, the worker's identity, and the people on a shared seat. If one setting in a change cannot be applied live, the whole change waits.

## Secrets and monitoring

- **Infrastructure secrets.** SMD keeps them in a secrets vault and places them on the seat when it is provisioned. Each secret is classified as SMD's or the client's. An unclassified secret stops provisioning.
- **Send credentials.** These are available only at start-up. They are handed to the Broker in files only the Broker can read, then removed before any agent process starts. The agent's own mail credentials cannot send. A delegated sign-in for a client's system of record is readable by the agent's account; see isolation-and-data-custody.md, Credential custody.
- **Credentials never sit in a configuration file.** The client can provide a client system's credential through a write-only field.
- **Heartbeat.** Every 60 seconds the seat, through its Caretaker, reports its health to the Admin portal. It also checks in with an outside service that pages SMD if the seat goes silent. A seat that has not reported for 5 minutes shows red.
- **Pager.** A background service reviews heartbeats every 2 minutes and pages SMD, by email to its operations address, when something is wrong.

## What SMD authors for each client

SMD authors each seat. The client describes the work; SMD writes it down as configuration, reviews it, and publishes it. Every seat starts from a preset. Two validators check the configuration: one before the change is merged and one on the seat. Both must agree.

## The seat configuration file

The seat configuration file is the main authored artifact. One per seat. Its main parts are:

| Part                       | What it sets                                                                                                                                                                                                                                                                    |
| -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Identity                   | The seat's identifier and the client's name                                                                                                                                                                                                                                     |
| Seat kind                  | Whether it is a client seat, a proving seat, a sandbox, an internal seat or a pre-production seat, and which product it is                                                                                                                                                      |
| Industry label             | Which pack it started from. Nothing at runtime depends on it                                                                                                                                                                                                                    |
| Machine and models         | Region, machine size, the model, and the model used for escalation                                                                                                                                                                                                              |
| Users                      | People with access to the Client portal, as an administrator or staff (some older grants are for compliance review only)                                                                                                                                                        |
| Worker identity            | The worker's name, tone, signature, whom it may send as, what each kind of action may do (its permissions and the highest step agreed), its skills and how each starts (by request, on a schedule, or on an event), and its schedules. Every seat today has one worker identity |
| Connectors                 | Which kind of capability goes to which client system, and who holds the credential (the client or SMD)                                                                                                                                                                          |
| Google Workspace access    | Brokered access mode, permissions and managed mailboxes, where used                                                                                                                                                                                                             |
| Scope                      | Who the worker answers (the roster), who its administrators are, listed outside contacts (the client's customers, vendors, staff), and who it may send as                                                                                                                       |
| Escalation                 | Who is paged for urgent problems and failures                                                                                                                                                                                                                                   |
| Send policy                | Rate limits on replies and release of held replies                                                                                                                                                                                                                              |
| Safety                     | SMD's daily cost limit and daily limits on how often it can be woken and how much it can search                                                                                                                                                                                 |
| Authority                  | Which control areas the client may operate in the Client portal. The client can be given configuration, permissions, connectors, pause, memory, people access, compliance and observability. Provisioning and cost are never handed over                                        |
| Connected assistant access | Whether the client can reach the worker through a connected assistant app, and for how long access lasts (1 to 90 days)                                                                                                                                                         |
| Output classes             | For each kind of output, whether a voice or format specification is expected                                                                                                                                                                                                    |
| Working preferences        | Authored per-person preferences                                                                                                                                                                                                                                                 |
| Inbound triggers           | Which events from client systems start which skill, with exclusions and cooldowns                                                                                                                                                                                               |
| Other parts                | Records folders, staff mailbox reads, who may receive files, start-up steps, routine names, observe-or-enforce switches, business hours, digests, pause, health reporting, compliance view opt-in, memory isolation and retention, and multi-person settings                    |

Parts that belong to a connector are refused unless the seat binds that connector.

## The routine grid

The routine grid lists each routine the client's agreement names, in the agreement's own words and order. Running for a client today. Each row holds:

- the routine's name, the agreement section, and the agreement's own words for where it starts and how far it may go
- the skills that carry it out
- a starting permission and a highest one, each exactly one of three steps. A start above the highest is refused. SMD's practice is to start a new routine at "Prepares it", so its sends are drafts for a person, and move it up as the client chooses. A kind of action with no permission written is still refused.
- how each setting is actually enforced

The three steps a routine uses today, of the four on the permission scale ("Asks first" is set on a kind of action, not on a routine):

| Agreement's name  | Client-facing words | What it means in code                                                                                 |
| ----------------- | ------------------- | ----------------------------------------------------------------------------------------------------- |
| Flag only         | "Surfaces it"       | No authored permission to send. This is a rule the skill follows and audit checks, not a gate in code |
| Prepare and route | "Prepares it"       | Sends become drafts for a person to review                                                            |
| Auto-handle       | "Handles it"        | Sends may go out on their own, after every gate passes                                                |

## Other authored artifacts and how each reaches the seat

| Artifact                                                                                          | Who authors it                                                                       | How it reaches the seat                                                                                                                               | Today                      |
| ------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------- |
| Seat configuration, routine grid, seat record, list of the requests it hands to the ops workspace | SMD, by reviewed change                                                              | Published when merged. Applied live within about 15 seconds if the changed settings are on the allow-list; otherwise at the next boot or release      | Running for a client today |
| Task inputs (limits, models, house style, examples)                                               | SMD, in a private repository                                                         | Published when merged; picked up live or at the next boot                                                                                             | Running for a client today |
| Voice and format specifications per kind of output                                                | A client administrator, by instructing the Operator in conversation                  | Installed on the seat by a privileged process, read-only to the agent                                                                                 | Running for a client today |
| Per-person preferences                                                                            | Any listed person, for their own work                                                | Installed on the seat; no gate reads them                                                                                                             | Running for a client today |
| Accepted document library (the client's blank house templates)                                    | A client administrator accepts each one. A file that contains client text is refused | Installed on the seat                                                                                                                                 | Running for a client today |
| Skills                                                                                            | SMD                                                                                  | One shared library; a seat selects skills in its configuration. There is no per-client skill folder. Delivered by a skills release, without a restart | Running for a client today |
| A routine's permission                                                                            | A client administrator, where the agreement hands this over                          | From the Client portal to the seat; takes effect on the next tool call; never above the highest in the grid                                           | Built, set up per client   |
| Pause and resume                                                                                  | A client administrator, where the agreement hands over pause                         | From the Client portal to the seat; recorded only once the seat confirms it                                                                           | Running for a client today |
| Credentials for client systems, and other secrets                                                 | SMD at provisioning, or the client through a write-only field                        | Kept in the hosting platform's secret store; never in a configuration file                                                                            | Running for a client today |

A client's change to a routine's permission, or a pause, is a runtime override. It does not rewrite the seat configuration file. The Operator drafts in the firm's voice. The voice is written per kind of document from the firm's own examples, and past letters can be the source. It sharpens as the firm's people correct drafts and as administrators confirm standing rules.
