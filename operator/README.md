# operator/

The v1 Operator SKU — a single product configured per customer for any vertical we sell into. Initial vertical is law-firm (personal injury); the product itself is vertical-agnostic.

## Multi-vertical doctrine

One product, many configurations. Vertical-specific content lives only in:

- `skills/`: recipes the agent runs (some are vertical-tagged, e.g. `medical-records-chaser`; others horizontal, e.g. `inbox-triage`)
- `connectors/` — author-built connectors (MCP servers, ADR 0053) where no acceptable MCP exists (see "Where connector code lives" below)
- `fixtures/` — synthetic data per vertical, structured `fixtures/<vertical>/<sub-vertical>/<type>/`
- `customers/<slug>/customer.yaml` — per-customer configuration

Substrate components — agent runtime, voice layer, memory system, trust ceiling, dashboard, identity & access, operations, audit & compliance — are vertical-agnostic.

## Where connector code lives

ADR 0020 (Connector Strategy, locked 2026-05-24) and ADR 0053 govern this. Three rules:

1. **`mcp:<server>` bindings have no in-tree code.** The MCP server boots as a child process of Hermes from `mcp_servers.*` config in the per-profile `config.yaml`. M365 Mail/Calendar/Teams, QuickBooks, Xero, Stripe, HubSpot, Salesforce, Slack, ShipStation, CourtListener, Clio (`oktopeak/clio-mcp`), Twilio — all hosted or local MCPs, zero adapter code in this tree.
2. **Author-built connectors are MCP servers in `operator/connectors/<vendor>/`** (ADR 0053), baked into the seat image and launched only on a seat whose `customer.yaml` binds them. Currently: `smokeball/`, `msgraph-mail/`, `ga4/`, `wordpress/`, `youtube-public/`, with the shared kit in `_sdk/`.
3. **SMD's plugin code lives in the overlay, `operator/hermes-smd-overlay/`, in this tree** (ADR 0095; until 2026-10-22 the separate repo `venturecrane/hermes-smd-overlay`). Per ADR 0015, the Hermes fork itself carries no SMD code.

## 10 product components

1. **Agent** — Hermes runtime per-customer Machine
2. **Skills** — recipes the agent runs
3. **Connectors** — how the agent reaches the customer's tools
4. **Voice** — how the agent communicates in the customer's writing style
5. **Memory** — what the agent knows about the customer's business
6. **Trust Ceiling** — autonomy per skill, plus calibration
7. **Dashboard** — human interface for configure / monitor / interact
8. **Identity & Access** — accounts, OAuth, role-gating, send-as identity
9. **Operations** — Captain-side infra (provisioning, fleet, cost, decommission)
10. **Audit & Compliance** — actions, evidence packets, immutability

## Directory layout

```
operator/
├── README.md                       # this file
├── adapter/                        # Hermes hook surface — Operator.register()
├── safety_substrate/               # citation refusal, fabrication filter, adversarial tests
├── skills/                         # canonical SKILL.md library
├── connectors/                     # author-built MCP connectors (ADR 0053): smokeball/, msgraph-mail/, ga4/, wordpress/, youtube-public/
├── hermes-smd-overlay/             # the seat runtime overlay: plugins, gates, bootstrap (ADR 0095)
├── workspace_broker/               # the seat's broker: mail, ledgers, the hand-over to the firm's workspace
├── workrunner/                     # the rebuilt job runner (ADR 0108): records, the negotiation watch and any job queued on a seat run on it
├── workrunner_adapters/            # the job runner's doors to a seat, and the workspace lead's tools (row_tools)
├── control/                        # the control of a client's request, rebuilt beside the live route (docs/plans/job-runner/map.md)
├── bench/                          # the Proof Bench: saved requests run through control/, nothing filed or sent
├── packs/                          # kinds of work by trade (law_ca, general), each a declaration and a plug-in
├── runners/                        # the seat's older jobs code (runners/jobs), still imported by the new route
├── ops-machine/                    # smd-ops and the firm workspaces: image, crontab, ops-monitor, the lead's briefs
├── templates/                      # Dockerfile, fly.toml.template, bootstrap.sh
├── bin/                            # provision-customer.sh, pause-customer.sh, fleet (releases; skill rollback = fleet release --skills <previous>)
├── fixtures/                       # synthetic data per vertical
├── grading/                        # per-skill / per-customer test result tracking
└── customers/<slug>/
    └── customer.yaml               # per-customer config (skills enabled, connectors, trust ceiling)
```

## Provisioning a customer

```bash
operator/bin/provision-customer.sh <slug>
```

Given a populated `customers/<slug>/customer.yaml`, the script:

1. Creates the Fly app (`hermes-<slug>`)
2. Provisions persistent volume for state
3. Sets per-customer Fly secrets from the vault (`fly secrets import`; values never reach a terminal)
4. Deploys the Hermes image with the customer's enabled skills and connectors
5. Smoke-tests the agent loop

## Customer config

`customer.yaml` is the single source of truth for one customer. Formal schema: `docs/specs/operator/customer-yaml-schema.md`. Never contains literal secret values.

## Trust ceiling

Enforced in code via the `adapter/`'s integration with Hermes' tool dispatch. Per-skill ceiling lives in `SKILL.md` frontmatter; per-customer overrides live in `customer.yaml`. Customer-level overrides win.

Ceiling values: `autonomous` (executes), `draft_for_review` (writes to drafts queue + notifies), `refused` (returns error, logs attempt).

See `docs/specs/operator/dashboard-roles.md` for the role/ceiling matrix.

## Where to look next

- Specs: `docs/specs/operator/` (capability contracts, schemas, OAuth, telemetry, decommission)
- ADRs: `docs/adr/0004-productized-operator-offering.md` and follow-ons
