# Per-seat storage naming (R2, the volume, and the Vectorize indexes that were never built)

**Status:** current, checked against the code 2026-12-15.

**Spec for issue #801.** One seat's storage must be findable by its slug, so decommission can remove it and the boot check can refuse a seat wired to another client's storage (invariant #7, [ADR 0009](../../adr/0009-cross-machine-query-prohibition.md)). This spec first planned a bucket per customer (`hermes-{slug}-r2`), two Vectorize indexes per customer (`hermes-{slug}-vault`, `hermes-{slug}-corrections`), a per-customer D1 and Cloudflare bindings in a Fly template. None of that was built: provisioning creates no such bucket, index or database, and no seat has Cloudflare bindings. This page describes what is named today.

## What a seat's storage is

The one list is `operator/bin/lib/decommission_inventory.py`, built as the inverse of `operator/bin/provision-customer.sh`. In short:

| Store                 | Name                                                                                                           | Holds                                                                                                                                                                                                                                                                                                    |
| --------------------- | -------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Shared config bucket  | `smd-customer-config` (`R2_BUCKET_CONFIG`), keys under `vaults/<slug>/` and `customers/<slug>/`                | the seat's `customer.yaml`, its signed seat spec pointer, firm inputs for each kind of task, the kinds proven on that seat, the attorney roster and the portal-written `output-classes.json` ([ADR 0094](../../adr/0094-customer-configuration-as-built.md)). Isolation is the key path, not the bucket. |
| Skill-bodies bucket   | `ss-operator-<slug>-skills` (`R2_SKILL_BODIES_BUCKET`; `ss-ai-employee-<slug>-skills` before the #1189 rename) | the seat's skill bodies. Created by provisioning step 5b; one bucket per seat.                                                                                                                                                                                                                           |
| Audit archive         | `smd-audit-archive`, keys under `audit/<slug>/`                                                                | the object-locked audit export, the retention copy. Decommission never deletes it ([audit-retention.md](audit-retention.md)).                                                                                                                                                                            |
| The seat's Fly volume | `/opt/data` on the Machine of app `hermes-<slug>`                                                              | everything the running seat keeps: the audit ledger (`SMD_D1_AUDIT_BINDING`), agent state (`SMD_D1_AGENT_STATE_BINDING`), OAuth tokens (ADR 0010), profile homes and task state. The volume is the client boundary (ADR 0007).                                                                           |

There is no per-seat Vectorize index. The `memory.vectorize_index` value in `customer.yaml` (`hermes-<slug>-vault`) is still required and checked against the slug, and no runtime reads it. `operator/adapter/namespace_assertion.py` still carries a Vectorize client that accepts only those two index names; nothing creates the indexes.

## Invariant #7 boot check

`operator/safety_substrate/invariants/invariant_7.py`, run by `operator/templates/entrypoint.sh` before any skill loads or connector signs in. It derives every expected name from `CUSTOMER_SLUG` and refuses to boot (exit 3) when:

- `R2_SKILL_BODIES_BUCKET` is not `ss-operator-<slug>-skills`;
- `R2_BUCKET_CONFIG` names another seat's skill-bodies bucket;
- a SQLite path escapes `/opt/data` or names another customer's slug;
- `SMD_CUSTOMER_SLUG` and `CUSTOMER_SLUG` disagree;
- the module is missing or will not import.

A failure prints the offending binding to stderr and writes an `INVARIANT_BOOT_CHECK_FAILED` row through the broker's audit socket, best effort. The exit code is the refusal.

## Decommissioning

Step 03 of [decommission-customer.md](decommission-customer.md) empties the two shared-bucket prefixes, empties and deletes the skill-bodies bucket, re-lists all of them and fails if anything is left. It never touches `smd-audit-archive`. Step 06 destroys the Fly app, which takes the volume. The decommission archive stays on the operator's disk under `--archive-root`; there is no `smd-decommission-archive` bucket and no cleanup Worker.
