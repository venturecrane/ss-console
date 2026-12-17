# First boot — standing up a customer Machine

**Status:** current, checked against the code 2026-12-15.

How a new seat's Fly Machine is created and booted for the first time ([ADR 0007](../../adr/0007-per-customer-machine-isolation.md), [ADR 0024](../../adr/0024-hermes-consumption-and-update-cadence.md)). The steps before the first boot (the Fly app named in `seat.yaml`, the release-tick token, the first `customer_configs` row, the mail inbox and keys) are in [deployment-release.md](../../handbook/deployment-release.md), "Status, provisioning, reprovisioning" ("A new seat"). This page covers the boot itself and the credentials it reads.

The first boot is **Captain-gated**: it creates a Fly app and volume, stages real credentials and uses a real Anthropic key.

## The command

From the repo root of a clean checkout at `origin/main`:

```bash
operator/bin/reprovision.sh <slug>
```

The wrapper waits until the seat is idle, injects the credentials from Infisical `/ss` (prod), takes the seat's release lease and runs `operator/bin/provision-customer.sh <slug>`. That validates `customer.yaml`, uploads it to R2, renders `fly.toml`, creates the app (`--org personal`) and a 10 GB volume, stages the Fly secrets, deploys the fleet's current image (`fleet latest-image` for a new seat) and ends with `operator/bin/boot-smoke-test.sh <slug>`. It is idempotent. `--build` builds from this checkout instead of deploying the fleet image. A release twin (`twin.yaml`) is refused here and uses `operator/bin/reprovision-staging.sh`.

Secrets are staged from the environment first; the script prompts (paste from the clipboard, never echoed) only for a value the environment does not hold. The model key comes from `ANTHROPIC_API_KEY__<CUSTOMER_ID>` in `/ss` when it is set. Otherwise any plain `ANTHROPIC_API_KEY` in the environment is staged without a prompt, so vault the seat's own key under its per-seat name before the first boot, above all on a self-serve seat, whose key must be the customer's. Optional inputs warn and skip when unset: `CF_API_TOKEN` and `CF_ACCOUNT_ID` (the skill-bodies bucket), `SENTRY_DSN_OPERATOR`, `HEALTHCHECKS_API_KEY`. `MACHINE_HEARTBEAT_KEY` is not an input: the provisioner mints it per seat and the console keeps only its hash.

## R2 credentials

There are two kinds, and only one of them is ever minted.

**The config pair** (`R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_ENDPOINT_URL`, `R2_BUCKET_CONFIG`) is in `/ss` and is injected by the wrapper. Never mint it. It is derivable from `CLOUDFLARE_API_TOKEN` (also in `/ss`), because R2's S3 API accepts a Cloudflare API token:

- `R2_ACCESS_KEY_ID` = the token's id (`GET /user/tokens/verify` → `result.id`)
- `R2_SECRET_ACCESS_KEY` = `sha256_hex(<token value>)`
- `R2_ENDPOINT_URL` = `https://<account_id>.r2.cloudflarestorage.com`
- `R2_BUCKET_CONFIG` = `smd-customer-config`

That pair can read and write every bucket in the account, so it is used only to fetch `customer.yaml` at boot, and `bootstrap.sh` unsets it before the gateway starts.

**The skill-bodies pair** (`R2_SKILL_BODIES_ACCESS_KEY_ID`, `R2_SKILL_BODIES_SECRET_ACCESS_KEY`) lets the agent keep skills it writes for itself (`plugins/hermes-smd-audit/skill_capture.py`). It is optional and has no fallback. Absent is the normal posture: the agent keeps no self-written skills and boots normally. To turn it on, mint one token scoped to `ss-operator-<slug>-skills` only (Cloudflare dashboard → R2 → Manage R2 API Tokens → Object Read & Write → Apply to specific buckets only) and store it in `/ss`. Never reuse the config pair here: it would sit in the agent's environment with access to every tenant (OP-P0-2, [operator-threat-model.md](../../security/operator-threat-model.md)).

Check presence without values: `crane_secret_check({ path: '/ss', env: 'prod', names: [...] })`.

## Overlay plugins are volume-shadowed

`${HERMES_HOME}` is the volume mount, so anything the build put there is hidden on a persisted volume. The image copies the overlay to `/app/overlay-pack`, and `bootstrap.sh` refreshes the volume's copy from it on every boot. If the pack is missing, bootstrap stops rather than boot a seat without its safety plugins. The smoke check `hermes-plugins-installed` proves it on the seat.

## What the smoke test proves

It proves the startup chain came up: the Machine started, `customer.yaml` is on the volume, the profiles exist, staged cron scripts match their skills, the overlay plugins are registered and the curator is off. It does not run an agent turn, a model call or a connector write. The checks are listed in `operator/bin/boot-smoke-test.sh`.

## Teardown

Retiring a seat is `operator/bin/decommission-customer.sh` ([decommission-customer.md](../../specs/operator/decommission-customer.md)). To stop the agent and keep its state, use `operator/bin/pause-customer.sh <slug> --reason "<why>"`.
