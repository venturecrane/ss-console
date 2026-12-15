# Skill Body Persistence

**Status:** current, checked against the code 2026-12-15. Built, and off on every seat unless a bucket-scoped R2 token is authored (see "When it runs").
**Governing ADR:** [`docs/adr/0022-vertical-pack-architecture.md`](../../adr/0022-vertical-pack-architecture.md) §"Time-machine substrate commitment"; [ADR 0017](../../adr/0017-skill-curator-disposition.md) for the inventory table.
**Related issues:** [#1091](https://github.com/venturecrane/ss-console/issues/1091) (parent), [#1112](https://github.com/venturecrane/ss-console/issues/1112).

## Purpose

When the Hermes `skill_manage` tool creates a skill at runtime, the audit plugin emits `AGENT_SKILL_CREATED`. This feature also keeps the skill's SKILL.md body, so an agent-authored skill can be recovered after the seat's volume is gone.

## Code

| Part                       | Where                                                                                                                                                                             |
| -------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Writer and boot reconciler | `operator/hermes-smd-overlay/plugins/hermes-smd-audit/skill_capture.py`                                                                                                           |
| Hook and boot wiring       | `operator/hermes-smd-overlay/plugins/hermes-smd-audit/__init__.py` (`_maybe_capture_skill_body`, registration)                                                                    |
| Table shape                | `operator/hermes-smd-overlay/plugins/hermes-smd-audit/schemas.py` (`agent_skills_inventory`); column history in `operator/migrations/0009_skill_inventory_r2_capture.sql`         |
| Contract                   | `operator/contracts/skill_capture_v1.json`                                                                                                                                        |
| Bucket and secrets         | `operator/bin/provision-customer.sh` (bucket create, secret staging), `operator/bin/lib/render-fly-toml.sh` and `operator/templates/fly.toml.template` (`R2_SKILL_BODIES_BUCKET`) |
| Removal                    | `operator/bin/lib/decommission.py`, `decommission_inventory.py`, `decommission_backends.py`                                                                                       |

The inventory table is Machine-local SQLite on the seat's own volume. Older text and the code's client class call it "D1"; no per-customer Cloudflare D1 exists (ADR 0062 Context).

## Isolation

One R2 bucket per customer: `ss-operator-<slug>-skills`. The bucket is the trust boundary, so the key carries no customer slug. The credentials must be scoped to that one bucket, never the account-wide R2 pair (`provision-customer.sh`, OP-P0-2).

## Key shape

```
skills/<persona_slug>/<skill_name>/<sha256 of the body>.md
```

Content-addressed: identical bodies land on the same key, and a rename leaves the old object in place.

## Write order (write-ahead)

1. `skill_manage` creates a skill; the `post_tool_call` hook reads the body from the profile's skills directory on the volume and hashes it.
2. A row is inserted in `agent_skills_inventory` with `r2_status='pending'` and the computed `r2_key`.
3. The body is PUT to R2.
4. The row becomes `persisted`, or `failed` with `r2_write_error`.

The row is written before the PUT, so a crash or an R2 outage leaves a `pending` or `failed` row rather than nothing. The audit row carries the R2 key, never the body.

`r2_status` values: `unknown` (rows from before the column existed), `pending`, `persisted`, `failed`.

## Boot reconciler

At plugin registration, when the R2 settings are present, `reconcile_pending_bodies` re-reads each `pending` or `failed` row's body from the volume, checks the hash and retries the PUT. A body no longer on the volume leaves the row `failed`. Nothing raises an alert on a `failed` row today.

## When it runs

`provision-customer.sh` stages `R2_SKILL_BODIES_ACCESS_KEY_ID` and `R2_SKILL_BODIES_SECRET_ACCESS_KEY` only when a bucket-scoped token is authored in Infisical `/ss`; otherwise it unsets them. Without them the hook still writes the `pending` row, skips the PUT, and the reconciler does not run; the body stays only on the volume. Turning it on for a seat is minting one bucket-scoped token and adding it to `/ss`, no code change.

## Not built

- No admin page or endpoint reads a stored body. The planned `GET /admin/operator/<slug>/skills/<hash>/body` does not exist.
- No backfill of bodies from before this feature; those are lost.
