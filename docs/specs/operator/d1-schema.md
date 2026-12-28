# The seat audit log (and the per-customer D1 that was never built)

**Status:** current, checked against the code 2026-12-15.

**Spec for issue #800.** This spec first designed one Cloudflare D1 database per customer, `hermes-{slug}-d1`, with eleven tables. That database was never provisioned: nothing creates it, nothing applies `operator/migrations/` to it, and no seat binds one (`operator/migrations/README.md`, verified 2026-07-31, #2091). A seat keeps its state in SQLite files on its own Fly volume ([ADR 0062](../../adr/0062-operator-cost-plane.md) Context; [the data model page](../../handbook/data-model.md)). The cost tables moved to the console D1 (`migrations/0083_central_cost_telemetry.sql`, ADR 0062; see [cost-telemetry-events.md](cost-telemetry-events.md)).

Code still calls the seat's SQLite "D1" in places (`shared/d1_client.py`, `SMD_D1_AUDIT_BINDING`). It is a local file.

One table from the design runs today: `audit_log`. This page is its contract.

## `audit_log`

The seat's audit ledger is `/opt/data/audit/audit.db` (`SMD_D1_AUDIT_BINDING`, resolved by `shared/d1_client.py` in the overlay). One `CREATE TABLE IF NOT EXISTS` defines it, in two byte-identical copies: `operator/hermes-smd-overlay/shared/audit_contract.py` (`CREATE_TABLE_SQL`, used by writers) and `operator/workspace_broker/audit_ledger.py` (the broker, the one process that holds the ledger read-write).

```sql
CREATE TABLE IF NOT EXISTS audit_log (
  id            TEXT PRIMARY KEY,   -- ULID
  ts            TEXT NOT NULL,      -- ISO 8601 UTC
  action_type   TEXT NOT NULL,
  actor         TEXT NOT NULL,
  actor_role    TEXT,
  skill_name    TEXT,
  matter_ref    TEXT,
  input_digest  TEXT,               -- SHA-256
  output_digest TEXT,
  diff_digest   TEXT,
  trust_ceiling TEXT,               -- name kept from before ADR 0056
  metadata      TEXT,               -- JSON; digests and identifiers, never content
  prev_hash     TEXT,               -- hash chain (#1686), stamped by the broker
  row_hash      TEXT
);
```

- **Column order is the contract.** Writers build rows with `INSERT_SQL` and the parameter builders (`build_audit_params`, `agent_event_params`) in `shared/audit_contract.py`, which cover the first twelve columns. They never supply `prev_hash` or `row_hash`; the broker stamps both when it appends (`shared/audit_chain.py`, twin of the broker's `chain.py`). `operator/hermes-smd-overlay/tests/test_audit_contract.py` pins the column names.
- **Immutability is structural.** The broker has no update or delete verb, and other processes append only through its socket verbs. There are no triggers. See [audit-log-immutability.md](audit-log-immutability.md).
- **Accepted `action_type` values** are code, not this page:
  - the seat runtime's set: `ACCEPTED_ACTION_TYPES` in `operator/hermes-smd-overlay/plugins/hermes-smd-audit/schemas.py`, snapshotted in `operator/contracts/audit-action-vocabulary.json` (with the broker-only and overlay-only types) and held to the source by `tests/audit-vocabulary-parity.test.ts`;
  - the adapter layer's set: `ACCEPTED_ACTION_TYPES` in `operator/adapter/audit_log.py`, which raises before writing a type outside it.

  A new action type goes into the code set in the same PR as its first writer. The console renders a seat's ledger through `src/lib/portal/operator/audit.ts`.

## The rest of the original design

Tables 2 to 11 of the first design (`memory_rules`, `person_mappings`, `skill_state`, `draft_queue`, `cost_telemetry`, `captain_time_events`, `invariant_boot_checks`, `voice_samples`, `recipient_cohorts`, `sent_folder_state`, `escalation_events`) exist only as SQL in `operator/migrations/0001_per_customer_schema.sql` and later files, which nothing applies. Do not design against them. Where a seat needs that kind of state today, it keeps its own SQLite file on the volume under the code that owns it (for example `shared/sticky_stop.py` and `shared/gate_inbound_cap.py`).

The binding-layer isolation check, the `PRAGMA user_version` migration check, the 50 ms write batching and the tests this page once named (`tests/operator/d1-*.test.ts`) were never built. Isolation between clients is one Machine and one volume per seat (ADR 0007), not a database binding.
