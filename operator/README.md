# operator/

The SMD Operator: an AI employee, the same product for every client, set up for each one in a settings file. What it is, and the word for every part, is in the [Product Definition](../docs/handbook/product-definition.md), which governs this page.

It is built as two systems with fifteen components. The homes below are where each one is in the tree today. Most have more than one; giving each a single home is [the realignment build](../docs/plans/product-definition/map.md). A file is named here only when it is the place to start reading, and a path is written in full so that `scripts/move-paths.ts` can rewrite it.

## The Core System

Every Operator has it. It runs in the seat workspace, the client's own machine.

| Component      | What it does                                                                                        | Home today                                                                                                                                                                                                                                                                                                                                         |
| -------------- | --------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Operator Agent | Reads requests, talks with people, does the smaller tasks, hands the bigger ones to the Coordinator | The Hermes runtime, pinned in `operator/templates/Dockerfile`; our plug-ins for it in `operator/hermes-smd-overlay/plugins`, among them `operator/hermes-smd-overlay/plugins/hermes-smd-reply` and `operator/hermes-smd-overlay/plugins/hermes-smd-tasks`                                                                                          |
| Gatekeeper     | Checks that a message is genuine and who sent it                                                    | `operator/core/gatekeeper`; Hermes loads it through `operator/hermes-smd-overlay/plugins/hermes-smd-webhook-router` and two more plug-ins                                                                                                                                                                                                          |
| Scheduler      | Starts the routines on time                                                                         | `operator/core/scheduler`, which puts the routines on Hermes' own clock; `operator/templates/pre_run_gate.py`; the seat's task queue, `operator/runners/tasks/tasks/daemon.py`                                                                                                                                                                     |
| Knowledge Base | Holds the handbook, the standards and the memory                                                    | `operator/core/knowledge_base`; the Broker's verbs and the plug-ins `operator/hermes-smd-overlay/plugins/hermes-smd-peer-memory` and `operator/hermes-smd-overlay/plugins/hermes-smd-corrections` call it; the firm's forms and wording come in through `operator/hermes-smd-overlay/establish_intake`; the handbook's skills in `operator/skills` |
| Connectors     | The links to the client's systems                                                                   | `operator/connectors`, and two that others make, pinned in `operator/npm`                                                                                                                                                                                                                                                                          |
| Broker         | Holds credentials and acts for the Operator Agent                                                   | `operator/workspace_broker`, which also holds code of several other components                                                                                                                                                                                                                                                                     |
| Enforcer       | Checks permissions before the Operator acts                                                         | `operator/core/enforcer`; Hermes loads it through `operator/hermes-smd-overlay/plugins/hermes-smd-trust`; eight other plug-ins register checks of their own                                                                                                                                                                                        |
| Recorder       | Writes down everything the Operator did                                                             | `operator/core/recorder`; the hooks that call it, `operator/hermes-smd-overlay/plugins/hermes-smd-audit`                                                                                                                                                                                                                                           |
| Caretaker      | Picks up changes to the settings and tells SMD the Operator is healthy                              | `operator/core/caretaker`                                                                                                                                                                                                                                                                                                                          |

## The Document Deliverables System

Added when a client needs documents made. It does most of its work in the ops workspace, and reaches the client's systems only through the seat. Its design is `operator/document_deliverables/README.md`.

| Component   | What it does                                                                                        | Home today                                                                                                                                                                                                                                                                                                                                                                                      |
| ----------- | --------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Coordinator | Code: takes each request, passes it along, holds the cost limit, saves once and sends the one reply | `operator/document_deliverables/coordinator/coordinator.py`, `operator/document_deliverables/coordinator/finish.py`, `operator/document_deliverables/delivery/save.py`, `operator/document_deliverables/delivery/reply.py`; the pickup in `operator/document_deliverables/pickup` and `operator/ops-machine/bin/ops-coordinator-tick`; the seat's side in `operator/workspace_broker/handed.py` |
| Lead        | Works out what is asked for and writes the plan                                                     | `operator/document_deliverables/lead/lead.md`                                                                                                                                                                                                                                                                                                                                                   |
| Worker      | Makes the deliverable from the plan                                                                 | `operator/document_deliverables/worker/worker.md`, `operator/document_deliverables/tool.py`; the ready-made runs it can start from in `operator/document_deliverables/runs` and `operator/packs`, on code still in `operator/runners/tasks`                                                                                                                                                     |
| Checker     | Checks it before it goes out                                                                        | `operator/document_deliverables/checker/checker.md`, `operator/document_deliverables/checker/changes.py`                                                                                                                                                                                                                                                                                        |
| Supervisor  | Keeps every request moving and tells SMD when one is stuck                                          | `operator/document_deliverables/supervisor.py`, `operator/document_deliverables/supervisor/supervisor.md`, `operator/ops-machine/bin/ops-supervisor`                                                                                                                                                                                                                                            |
| Library     | The client's own finished examples. Standards owns it; this system uses it                          | `operator/document_deliverables/library/reading.py`, `operator/document_deliverables/library/keeper/stock_keeper.py`; the seat's side in `operator/core/caretaker/firm_library.py` and `operator/runners/tasks/tasks/library_setup`                                                                                                                                                             |

`operator/document_deliverables/support` holds what these share, and the tools SMD uses to finish a request by hand.

## The rest of the tree

| Folder                                 | What is in it                                                                                                    |
| -------------------------------------- | ---------------------------------------------------------------------------------------------------------------- |
| `operator/customers`                   | One folder for each Operator, with its `customer.yaml`; `operator/customers/_template` is where a new one starts |
| `operator/contracts`                   | The lists programs are held to: kinds of work, kinds of document, settings names, retired words                  |
| `operator/templates`                   | The seat's image, its boot and its checks                                                                        |
| `operator/ops-machine`                 | The image and timers of the ops workspaces and of SMD's own machine, `smd-ops`                                   |
| `operator/bin`                         | SMD's own tools: set up, pause, close, release (`operator/bin/fleet`), health                                    |
| `operator/fleet`                       | Which Operators take a release together, and in what order                                                       |
| `operator/roles`, `operator/verticals` | Starting points, by role and by trade                                                                            |
| `operator/rehearsal`                   | The shadow firm: a hostile practice client, played against a test seat                                           |
| `operator/fixtures`                    | Made-up client data for tests                                                                                    |
| `operator/requirements`                | Pinned Python packages                                                                                           |

A folder not named on this page belongs to no component. The map says what becomes of it.

## What belongs to one client or trade

One product, many settings. Anything true of one client only is in that client's folder under `operator/customers`. Anything true of one trade only is in a pack, a skill, a connector, a trade's starting point or made-up data. Everything else works for any business.

## Where connector code lives

ADR 0020 and ADR 0053 govern this.

1. **A vendor's or a vetted community MCP server comes first.** It has no code here beyond its pinned package. A settings file binds it as `mcp:<server>`.
2. **Where there is none, we write one**, in `operator/connectors`, on the shared kit in `operator/connectors/_sdk`. It is in every seat's image and starts only on a seat whose `customer.yaml` binds it.
3. **The Hermes fork carries no SMD code** (ADR 0015). Ours is plug-ins, in `operator/hermes-smd-overlay` (ADR 0095).

## Setting up an Operator

```bash
operator/bin/reprovision.sh <slug>
```

It runs `operator/bin/provision-customer.sh` with the vault's credentials: checks `customer.yaml`, publishes it, makes the machine and its volume, sets its secrets, deploys a released image, and runs the boot checks. Moving an Operator to newer software is `fleet release`, not this.

`customer.yaml` is the one home of a client's settings, and never holds a secret. Its fields: `docs/specs/operator/customer-yaml-schema.md`.

## Permissions

One scale, set for each kind of action: Surfaces it, Prepares it, Asks first, Handles it. Unset means no. The words and how they are stored: `operator/contracts/client-settings-names.yaml`. The Enforcer checks them in code before each act, and the client changes them in the client portal, up to the most the agreement allows.

## Where to look next

- What does not match the Product Definition yet: `docs/plans/product-definition/alignment.md`
- Specs: `docs/specs/operator/`
- Decisions: `docs/adr/index.md`
- Before changing anything here: `operator/CLAUDE.md`
