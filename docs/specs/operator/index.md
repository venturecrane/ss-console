# The Operator, product area by product area

**Status:** current, checked against the code 2026-12-15.

Start here before changing the Operator. Each section says what the area does today, where the code is, which decisions govern it, and which spec holds the detail. The code wins over any page. Overlay paths are under `operator/hermes-smd-overlay/`.

What the product is and who it is for: [The Operator](../../handbook/the-operator.md). How a seat is built and run: [Operator platform](../../handbook/operator-platform.md).

A spec marked **Archived** near its top describes something removed or never built. Some stay in this folder only because a file under `operator/` still cites the path.

## Doing the work a client asks for

A request arrives by email, is acknowledged, becomes a task, and ends with one filing and one reply. The kinds of task are declared in `operator/contracts/work-kinds.yaml`. The Document Deliverables System is being rebuilt, and its own page is the authority on what is built: [the Document Deliverables System's map](../../plans/document-deliverables/map.md). Decision: [ADR 0050](../../adr/0050-operator-task-execution-framework.md).

Detail: [demand drafting](demand-drafting-routine.md).

## What the Operator may do

Every tool call passes one gate before it runs, `plugins/hermes-smd-trust/enforce.py`. It is allowed only up to the limits written for that client, and anything not written is refused. Outgoing text is checked in `outbound.py` beside it. Outside material is fenced off and marks the session, which then limits what the session may send. Mail in a staff member's name goes out only when that person approves the exact draft.

Decisions: [ADR 0035](../../adr/0035-no-imposed-entitlement-defaults.md), [0056](../../adr/0056-persona-exposure-skill-initiation-entitlements.md), [0027](../../adr/0027-inbound-trust-boundary.md), [0028](../../adr/0028-outbound-integrity-gates-provenance-and-voice.md), [0071](../../adr/0071-confirm-ceiling-and-hosted-agent-tier-ladder.md), [0089](../../adr/0089-staff-send-as-on-approval.md), [0099](../../adr/0099-web-derived-trust-and-sealed-reader.md).

Detail: [inbound trust boundary](inbound-trust-boundary.md), [fabrication filter](fabrication-filter.md), [safety invariants](safety-invariants.md), [refusal handling](refusal-handling.md).

## Stopping

Each seat has one stop switch, `core/enforcer/pause.py`. Daily spend, repeated failures, a run of refusals or the client's own pause can set it. A person clears it from the admin portal or the client portal.

Decision: [ADR 0062](../../adr/0062-operator-cost-plane.md). Detail: [sticky stop](sticky-stop.md).

## The record of what it did

Every tool call writes one row to a chained ledger the Operator cannot rewrite (`operator/core/recorder/ledger.py`). It is checked and copied to locked storage daily. The portal's Activity page, the evidence packet and decommissioning all read it.

Decisions: [ADR 0007](../../adr/0007-per-customer-machine-isolation.md), [0030](../../adr/0030-control-plane-human-principal-surface.md), [0043](../../adr/0043-operator-runtime-read-path.md).

Detail: [what is written](audit-emit-points.md), [the ledger's columns](d1-schema.md), [how long it is kept](audit-retention.md), [evidence packet](compliance-evidence-packet.md).

## Client configuration

Each client's settings live in one file, `customer.yaml`, changed by PR. The admin portal's validator (`src/lib/operator/customer-yaml/`) and the seat (`bootstrap/validate.py`) each check it, and tests keep the two in step. One CI job publishes it and the seat picks up what can change live.

Decisions: [ADR 0094](../../adr/0094-customer-configuration-as-built.md), [0026](../../adr/0026-config-surface-is-a-security-boundary.md). Detail: [customer.yaml](customer-yaml-schema.md), [vertical manifest](vertical-manifest-schema.md).

## Who can do what in the portal

The client portal is where a client directs, accounts for and administers its Operator. It never shows client work. Roles are in `src/lib/portal/operator/client-rbac.ts`.

Decision: [ADR 0052](../../adr/0052-operator-portal-management-console-not-data-surface.md). Detail: [portal roles](dashboard-roles.md).

## Stored data

Everything a seat keeps sits on its own volume, plus its own skills bucket and its slice of the shared config bucket. Startup refuses a seat wired to another client's storage. Where every store is and how to purge it: `.claude/rules/removal-layers.md`.

Decisions: [ADR 0007](../../adr/0007-per-customer-machine-isolation.md), [0009](../../adr/0009-cross-machine-query-prohibition.md). Detail: [storage names](r2-vectorize-naming.md), [removing a client](decommission-customer.md).

## Connectors and sign-ins

Connectors are MCP servers in `operator/connectors/`; each `manifest.toml` says how it signs in. A firm's Smokeball sign-in happens on its own seat, Microsoft mail uses an app-only token, and Google goes through the portal's relay. SMD is emailed before a stored sign-in runs out and when a connector keeps failing.

Decisions: [ADR 0010](../../adr/0010-per-customer-oauth-token-storage.md), [0036](../../adr/0036-oauth-token-relay-fly-secret-restart.md), [0053](../../adr/0053-author-built-mcp-connectors-per-customer-installed.md), [0054](../../adr/0054-machine-hosted-oauth-callback.md), [0078](../../adr/0078-client-custody-email-channel.md), [0080](../../adr/0080-connector-outage-alerting.md). Detail: [sign-ins](oauth-lifecycle.md), [client mail](email-channel-seam.md).

## Voice and format

Each kind of output has a written spec for voice and format, listed per client in its vault. `core/knowledge_base/spec_gate.py` refuses a draft whose spec is missing. Documents start from the firm's own Document Library.

Decisions: [ADR 0083](../../adr/0083-authorship-model-output-classes.md), [0085](../../adr/0085-conversational-establishment-voice-output-shape.md). Procedure: [voice distillation](../../runbooks/operator/voice-distillation.md).

## Memory and learned skills

The seat uses Hermes' own flat files; Honcho is deferred. Skills the agent writes for itself are mirrored with their origin recorded, and the automatic curator is off.

Decisions: [ADR 0016](../../adr/0016-honcho-disposition.md), [0017](../../adr/0017-skill-curator-disposition.md). Detail: [skill body persistence](skill-body-persistence.md).

## Cost

A nightly worker (`workers/cost-telemetry`) records each seat's AI spend, a second (`workers/cost-anomaly`) flags a sudden jump, and the admin costs page sets it against what the client pays. The per-task budget and the daily stop run on the seat, separately.

Decision: [ADR 0062](../../adr/0062-operator-cost-plane.md). Detail: [cost telemetry](cost-telemetry-events.md).

## Industry packs

Only the law-firm pack is built (`operator/verticals/law-firm/`). The other briefs in `docs/specs/verticals/` are built with the first client in that trade.

Decisions: [ADR 0022](../../adr/0022-vertical-pack-architecture.md), [0037](../../adr/0037-operator-thesis.md), [0038](../../adr/0038-operator-vertical-delivery-method.md). Detail: [vertical packs](../../handbook/vertical-packs.md), [law-firm brief](../verticals/law-firm.md).

## Keeping this page true

A change to an area updates its section here and its spec in the same PR. `tests/docs-paths.test.ts` fails when a current document names a file that is gone.
