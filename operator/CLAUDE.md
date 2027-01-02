# Operator context (auto-loads when working under operator/)

Moved from the root CLAUDE.md 2026-08-09 so non-Operator sessions do not pay
for it every turn. For Operator strategy discussions that touch no file under
operator/, load this file explicitly.

## The Operator Thesis (load first — [ADR 0037](../docs/adr/0037-operator-thesis.md))

The canonical frame for what the Operator _is_. Load this before any Operator strategy, marketing, competitive, or vertical-selection work, so it is built upon, not re-derived.

1. **Competes with a hire, not with software. (mission-critical)** Every system does a subset; the human is the connective tissue between them, and the Operator is that human. Incumbent systems (Clio, the AMS, the PSA) are **client systems to connect to, not competitors**; more disconnected systems = more value; price against a **salary**, not a software seat.
2. **A configurable substrate, not a tool with a use case.** No fixed function; authored per engagement across skills, permissions (what it may do, and what it may start on its own), Style, connectors, memory. The only hard limit is connectability — if we can connect, we can work with it.
3. **No imposed defaults.** Unconfigured is fail-closed (a safety state), not an identity. Ask "what did the engagement author?", never "what does the system assume?"
4. **The moat is the harness + the guide + the memory — never a single feature.** Not voice, not audit, not draft-for-review. Calling one feature "the moat" is a category error.
5. **Packs turn the universal into the recognizable.** "All things to all people" is the capability; "exactly your thing" is the package. Packs compose and cluster into families that compound. The magnitude is the strategy; the pack is the entry.
6. **Targeting is market-driven, on reachability × willingness-to-pay.** Pick verticals where the coordinator role is most acute/expensive, most cheaply reachable, highest-paying (vs a salary). The guide is a resource we supply, not a constraint on which market to pick.

## Operator Architecture (locked 2026-05-24)

The Operator (ADR 0004) has two systems, the Core System on the seat and the Document Deliverables System in the ops workspace; `operator/README.md` says where each component is. The seat runs as a per-customer Fly.io Machine hosting the Nous Research Hermes Agent runtime (`NousResearch/hermes-agent`, MIT). The architectural posture was substantially realigned on 2026-05-24 after six rounds of focused research. Three principles govern all Operator work:

1. **Hermes is the substrate. Trust it.** Skills, the Curator, profiles, the tool registry, the plugin hook surface, MCP integration, and approval/guardrail machinery are all native and not reinvented. Teknium's May 2026 hard rule applies: plugins MUST NOT modify Hermes core files. Our overlay is plugin code, and it lives in this repo at `operator/hermes-smd-overlay/` (ADR 0095; until 2026-10-22 it was the separate repo `venturecrane/hermes-smd-overlay`). It stays plugin-only: the fold changed where the code lives, not what it may touch. **Honcho is NOT deployed** — the 2026-05-30 revision of ADR 0016 deferred it to Phase 2 (demand-gated) after the first real boot exposed the in-container integration as fictional. Hermes' own flat files (`MEMORY.md`/`USER.md`) are off on every seat (2026-12-30): what a person tells the Operator is kept per person by `hermes-smd-peer-memory`.
2. **Build only what Hermes won't.** Authored voice and format specifications per output class (ADR 0083; the sample-driven voice transform was removed 2026-11-07), a compliance-grade Record, permissions by kind of action, configurable send-posture routing (draft-for-review among the authored options), curated vertical skill catalogs, and the customer-facing business surface are what we build on top of Hermes — none are on its roadmap. (These are capabilities, not the moat: the moat is the harness + the guide + the memory, per [ADR 0037](../docs/adr/0037-operator-thesis.md) Tenet 4. No single feature is the moat.)
3. **Mirror, don't gate.** Where Hermes' learning loop creates state (today: agent-authored skills; Honcho conclusions if/when Phase 2 activates it), our overlay captures a parallel record with provenance in Machine-local SQLite on the seat's own volume (code and older ADRs call this "per-customer D1"; the per-customer Cloudflare D1 was never built, ADR 0062 Context). Captain dismissal physically removes the state from Hermes. No approval queue stands between the agent and its work; safety is enforced by the permissions the client set (unset means no), not by an interposed gate.

Load these ADRs before any Operator architectural work:

- **ADR 0037** — The Operator Thesis (what it is / competes with a hire / configurable substrate / no defaults / moat = harness+guide+memory / packs / market-driven targeting) — load first
- **ADR 0004** — Productized Operator offering (the SKU itself)
- **ADR 0006** — Capability-adapter pattern (typed contracts as TS-side ergonomic; runtime via plugin + MCP)
- **ADR 0007** — Per-customer Machine isolation
- **ADR 0010** — Per-customer OAuth token storage on Fly volume
- **ADR 0011** — Several identities on one Operator. Retired by the Captain, 2027-01-01: "a second identity is a second Operator". One Operator runs as one Hermes profile
- **ADR 0094**: Customer configuration as built (supersedes ADR 0012, which described paths, triggers and a CLI that never ran): the authoring path, the validators and their parity test, the one writer of the R2 object a seat boots from and the signed seat spec it publishes (amended 2026-10-23: the reconciler only reads, the seat verifies the spec in shadow mode), the D1 projection, nightly reconciliation, boot adoption and the live allow-listed apply, what only reprovision applies, the portal runtime overrides, and retirement
- **ADR 0044**: Live reconfiguration, **partially reverted**: the root `config_applier` (Decision 5) and the OP-P2-1 key strip are live; R2-as-source-of-truth, reprovision-reads-R2 and the R2-to-git reconciler were ripped 2026-07-14. Read its "Status by decision" table, not its 2026-07-14 banner
- **ADR 0015** — Hermes fork posture (pin-only fork, plugin-only overlay; its separate-repo half superseded by ADR 0095)
- **ADR 0095**: One repository for the seat runtime: the overlay is built from `operator/hermes-smd-overlay/` in this tree, the version a seat reports is the ss-console commit, and there is no overlay pin
- **ADR 0016** — Honcho disposition (revised 2026-05-30: **deferred to Phase 2, demand-gated** — no Honcho on any seat, and since 2026-12-30 Hermes' own flat files are off too; the mirror/dismiss/TTL design is the Phase-2 shape, and its first plugin, `hermes-smd-memory-mirror`, was removed unused 2026-11-10, to be rebuilt with Phase 2)
- **ADR 0017** — Skill Curator disposition (disable autonomous curator per-customer; keep in-conversation `skill_manage`; mirror to the seat's local SQLite inventory, which the ADR calls D1; supervised `--dry-run` consolidation only)
- **ADR 0019** — customer.yaml → per-profile config translation
- **ADR 0020** — Connector strategy (MCP-first; BUILD only where no acceptable MCP)
- **ADR 0021** — Leverage Hermes native primitives (`execute_code`, `delegate_task`, no-agent cron, skill bundles, webhook gateway via `pre_gateway_dispatch`, MCP-first connector retirement)

Decided since, and shaping code that exists today (load the ones your change touches):

- **ADR 0050**: Task-execution framework: six execution classes (N/C/R/D/A/O); decides how any new task runs and what it may cost. Its `execution_class` skill frontmatter and the merge-gate lint that reads it (build item B5) are decided, not built: no skill under `operator/skills/` carries the field (0 of 81, 2027-01-01), and no lint checks it
- **ADR 0052**: The client portal is a management console (Direct / Account / Administer), never a data surface; no portal action touches client work
- **ADR 0053**: Author-built connectors are MCP servers in `operator/connectors/`, baked into the shared seat image and launched only on a seat whose `customer.yaml` binds them (the ADR's 2026-06-23 amendment; its title still says per-customer-installed); the overlay stays substrate-only
- **ADR 0056**: The permission model every check reads: a level for each kind of action, and whether a skill may start on its own. Its older words are on `docs/plans/product-definition/alignment.md`
- **ADR 0057**: Claude-connector access: Clerk proves who, the `mcp_issued_grants` row read per request decides whether (the kill switch)
- **ADR 0086**: Matter identity binds at the send-scan seam through provenance pairs; the control against matter-A content reaching matter-B's recipient
- **ADR 0088**: The obligation register (`client_obligations`): what SMD owes a client is derived from source systems and closed only by a probe
- **ADR 0089**: Staff send-as on approval: the broker sends as a named staff member only on that person's emailed approval of the exact draft

The complete, maintained list with every amendment is `docs/adr/index.md` (`tests/adr-integrity.test.ts` fails when a numbered ADR is missing from it); this list is the load-first subset, not the canon.

Connectors are wired by `customer.yaml.connectors{}` backend prefix: `mcp:` (vendor or vetted-community MCP server), `build:` (Python adapter we maintain), `synthetic:` (no_pm substrate), `native:` (a provider built into Hermes, for web search). Composio is dropped (ADR 0020, 2026-05-30 revision) — we connect to MCPs directly, and long-tail vendors with no first-party MCP get a `build:` adapter.

Author-built connectors we must write ourselves (no vendor/community MCP exists) are MCP servers living in `operator/connectors/` in this tree, per ADR 0053 — Smokeball is the first. The overlay (`operator/hermes-smd-overlay/`) stays substrate-only.

## What code decides in a task, and what reasoning decides

Operator design, not an agent rule (moved here from the operating doctrine on 2026-12-10; history and incidents are in `docs/doctrine/agent-operating-doctrine.md`, Law 18).

The test (Law 18): would sensible people have to read and understand something to decide this? Yes: reasoning decides and returns a value. No: code decides. Often both: reasoning reads, and code checks its answer before anything happens. So what a person meant, whether they agreed, what kind of request it is and what a document says are reasoning's, never a word list's.

Code decides, always: starting the task, the order of its steps, the limits, the cost cap and what happens at it, the permission level, what is filed or sent (one filing, read back), when to stop, the words of every reply, and the record. One exception, the reply to a request handed to the workspace: its words are the Worker's (`document_deliverables/worker/worker.md`), read by the Checker, and code passes them on as written, refusing only an empty message or a full Social Security number, after saving once and reading back (`document_deliverables/coordinator/finish.py`, `document_deliverables/delivery/reply.py`, `workspace_broker/handed_settle.py`).

The agent does the work of the task: in a step the kind of work declares, one agent reads what the client sent and writes what was asked for, choosing what to read and how many passes to make, under the cost cap of the task. Code or a second independent read checks its result before anything is filed, sent or said. A model deciding control flow outside a declared step, with no cap and no check, stays forbidden.

## Never run a second hermes runtime beside a live gateway (the one-shot rule)

**Do not run `hermes -p <profile> ...` one-shots, `hermes chat`, or any other
full hermes runtime on a seat whose gateway is up.** A seat is small: its size
is authored in `machine:` in its `customer.yaml`, from `shared-cpu-2x` with
2048 MB up to `shared-cpu-4x` with 8192 MB (2027-01-01). A second runtime loads
the same plugin set and competes for the same shared CPU and memory with the
process that is answering clients.

Use instead:

- **broker-socket calls** for anything the workspace broker already exposes, or
- **a scheduled in-gateway turn** (Hermes' own cron) for anything that needs the
  agent, so the work runs on the runtime that is already loaded.

**Why this is a rule and not a preference.** On 2026-09-01 rehearsal one-shots on
`pilot-smokeball` tipped the gateway into a crash loop that then **sustained
itself for two and a half hours with no external load at all**. The gateway's
startup resolves every platform plugin with synchronous imports on the event
loop — about four minutes at 1GB — while hermes' own in-process watchdog
hard-exits 75 after roughly two minutes of missed probes. Once startup crosses
that budget the loop is: exit 75, container replaced, colder caches, slower
startup, repeat. `oom_killed` was false throughout; the extra load only had to
push startup past the line once. Full write-up, including the captured thread
dump and the upstream ask:
`docs/runbooks/operator/incidents/2026-09-01-gateway-startup-watchdog-collision.md`.

**It also cannot act.** Since 2026-09-26 the trust plugin refuses every tool in
a hermes process the broker does not recognise as the gateway
(`shared/gateway_identity.py` in the overlay), because the broker refuses that
process's audit rows: a one-shot on 2026-09-21 ran tools on the pilot with
nothing recorded. The wall stops the unrecorded action, not the CPU cost below.

The seat cannot defend itself here. The entrypoint supervisor deliberately will
not restart a slow-starting gateway (killing one is what sustained the loop), and
the watchdog budget is not configurable at the pin we run. The only control is
not starting the second runtime.

## Probe artifacts in a tenant (ss #2403 — the 28745d01 lesson)

Any rehearsal, self-test, or kill-test that writes an artifact into a customer
or pilot tenant (a Smokeball task, memo, event, or file) follows this contract.
It exists because a rehearsal probe task outlived its test on the pilot: the
2026-08-14 digest flagged it as "a machine-authored probe task; its own note
instructs deletion after witnessing", and 37 minutes later the verification
chase cited that same task as its live tracking anchor.

1. **Stamp at creation.** The subject starts with `[SMD-PROBE <ISO-8601 UTC
creation stamp>]`, e.g. `[SMD-PROBE 2026-08-18T17:00Z] drafting prove-out`.
   The connector's `[Operator]` provenance stamp may precede it. The stamp is
   deliberately subject-visible: firm staff reading the task list are the other
   consumer that can mistake a probe for real work. (Before first use on a new
   tenant, create-and-read-back one stamped task — this vendor has form for
   munging text, e.g. names truncate at the first period.)
2. **Tear down in the same session.** A probe artifact is deleted — for tasks,
   completed via `update_task(is_completed=True, staff_id=<owner>)`; the
   connector has no task delete, and Smokeball's task PUT is a full replace
   that requires `StaffId` + `CompletedByStaffId` (proven live 2026-08-31,
   vfy_01M1CWACT2NSB1WFSZXD3KQK5F) — before the session reports its test done,
   with a negative probe (gone-means-gone rule 2). "Its note says to delete it
   later" is the anti-pattern this contract replaces.
3. **Ingestion is fenced either way.** `list_tasks` drops probe-marked rows by
   default and counts the drop (`probeArtifactsExcluded`); the tracker/chaser
   pre_run pulls exclude them too. The match is position-anchored — only a
   subject that STARTS with the marker is a probe — so real work cannot be
   hidden by quoting it. Never widen the match.

## Medical chronologies: the short form and the bar

Before any work on a medical chronology (the kind, a hand build, a review), read
[docs/runbooks/operator/chronology-short-form.md](../docs/runbooks/operator/chronology-short-form.md):
what the firm's short form is, the bar every chronology meets (under 1% of key facts missing, under 1% of
sentences wrong) and how it is scored. The Captain settled both on 2026-12-08.
