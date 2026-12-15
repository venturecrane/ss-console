# Audit log retention policy

**Status:** current, checked against the code 2026-12-15.

How long a customer's audit record is kept, how a seat may raise that, and how the record is kept after the seat is gone (issue #893). Siblings: [memory-retention.md](../../archive/specs/memory-retention.md) and [decommission-customer.md](./decommission-customer.md).

## Per-vertical defaults

The default window is set per vertical in `VERTICAL_AUDIT_LOG_DAYS_DEFAULTS` in `src/lib/operator/customer-yaml/types.ts`. That table is the source of truth. Law firms default to 2555 days (seven years), the state-bar client-records norm.

The decommission runner has its own copy, `VERTICAL_AUDIT_LOG_DAYS_DEFAULTS` in `operator/bin/lib/decommission.py`. It covers six verticals; any other vertical falls back to 2555 days.

## Override-up-only enforcement

`memory.retention.audit_log_days` in `customer.yaml` may raise the window, never lower it. `checkAuditLogDays` in `src/lib/operator/customer-yaml/sections-other.ts` rejects:

- a value below the vertical's default: `RetentionOverrideBelowDefault`;
- a value above 36500 days (`AUDIT_LOG_DAYS_MAX`), almost always a typo: `RetentionOverrideUnreasonable`;
- anything that is not a positive whole number: `TypeMismatch`.

A shorter window is a change to the engagement, not a `customer.yaml` edit.

## While the seat runs

Nothing deletes audit rows on a live seat. The ledger is append-only sqlite owned by the broker on the seat's volume (`operator/workspace_broker/audit_ledger.py`, which has no update or delete verb), with daily off-seat chain checks ([What the audit record can and cannot prove](../../handbook/security-trust.md#what-the-audit-record-can-and-cannot-prove)). The same daily job (`.github/workflows/audit-chain-verify.yml`) writes a copy to the object-locked `audit/<slug>/` prefix in the `smd-audit-archive` bucket, which decommission never deletes (`operator/bin/lib/decommission_inventory.py`). The retention window governs what happens at decommission.

The portal's compliance view shows the vertical default (`src/lib/portal/operator/compliance.ts`). It does not yet show an authored override.

## Decommission carve-out

`operator/bin/decommission-customer.sh` runs `operator/bin/lib/decommission.py`. The seat's ledger is destroyed with its Fly app (step 06), so the audit record is pulled off first:

1. Step `02_preserve_machine_data` resolves the window (`resolve_audit_log_days`: the authored override, else the vertical default, else 2555).
2. `SeamAuditLogPreserver` (`operator/bin/lib/seam_pull.py`) pulls the ledger and the memory tables through the runtime-read seam (`audit_export`, `memory_export`) and writes `audit-log-<date>.csv`, a manifest with the window, row count and `preserve_until`, and `machine-snapshot-<date>.sqlite`, which is the evidence packet's `--read-db` input.
3. The tombstone (`DECOMMISSIONED.md`, step 08) gains an `audit_log_preserve_until:` line.
4. The step writes one `DECOMMISSION_DRAIN_COMPLETE` row with `metadata.step = "02_preserve_machine_data/audit_log_preserved"`, the window, the deadline, the archive path and the row count.

A `--live` run refuses (exit 5) while the preserver is the in-memory stub, so a seat is never destroyed without a real pull. A failed pull halts before any destructive step; a rerun on the same day reuses that day's manifest. `--dry-run` prints the plan with `audit_log_days` and `audit_log_preserve_until`.

## Not built

- Removing an archived export once `preserve_until` has passed. The manifest records the date; no sweep acts on it.
- A retention clause generated into the engagement letter. The window is set in `customer.yaml`; what a client signs is authored per engagement.
