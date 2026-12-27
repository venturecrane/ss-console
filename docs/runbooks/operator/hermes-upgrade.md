# Upgrading the Hermes runtime on the seats

**Status:** current, checked against the code 2026-12-15.

How a new upstream Hermes release is evaluated, built, rolled onto the seats and
blessed ([ADR 0024](../../adr/0024-hermes-consumption-and-update-cadence.md)). The
weekly watcher (`.github/workflows/hermes-release-watch.yml`) opens an issue when
upstream ships a tag the fleet is not pinned to and sends you here. The issue is a
signal, not an upgrade: promotion is a deliberate change, one PR.

The record of each past promotion (target, defaults table, what moved, what it
found) is in `docs/archive/runbooks/hermes-v*-upgrade-plan.md`. A new promotion
writes its record in its PR description, not in a new file here.

## The pin

Three `ARG` lines at the top of `operator/templates/Dockerfile`: `HERMES_REF`
(the full `tag@commit` string), `HERMES_UPSTREAM_TAG` (what the watcher compares)
and `HERMES_UPSTREAM_SHA` (the build asserts the cloned HEAD equals it). Pin the
commit, never an annotated tag's tag object. `customer.yaml` carries no pin.
Everything else reads the pin from there: the boot harness, boot smoke
(`hermes-sha-matches-pin`), the in-image self-test (`operator/templates/selftest.sh`) and
the pip-audit gate.

## 1. Read the new release against what the overlay uses

**Hook surface.** `operator/hermes-smd-overlay/docs/hook-surface.md` lists every
hook the overlay registers, where Hermes fires it, and its kwargs and return
semantics, at the current pin. For the new tag, confirm each hook is still in
`VALID_HOOKS`, still fires with the same return semantics and a superset of the
kwargs the plugins read, and that what reaches `transform_tool_result` and
`transform_llm_output` is still the raw content (a firing site that now wraps,
quarantines or rewrites content is green on signatures and broken in meaning).
Update the file's pinned ref and line citations in the same PR.

**Moved internals.** Search the overlay for every Hermes module it imports or
patches (`bootstrap/`, `shared/`, `plugins/`) and confirm each still exists at the
new tag. A moved import is a port, never a removal, unless the behaviour it
served is gone upstream too.

**Defaults diff.** Diff Hermes' config defaults and migrations between the two
tags. For every changed key a seat reads, decide: pin today's value, or accept
the new one, with the reason. Pins are written into every persona profile by
`bootstrap/translate.py` `_persona_config`, the upstream ones through
`bootstrap/upstream_pins.py`; `tests/test_bootstrap_translate.py` pins the
values and their order. Do not pin a key a Hermes config migration rewrites on
every boot; accept it and say why (v0.20 accepted `delegation.max_iterations`
this way). `translate.py` writes no `_config_version`, so a version-stamped
migration does not rewrite a translated file.

## 2. Build changes

- Move the three `ARG` lines.
- `operator/requirements/compile.sh`, then commit any change; CI fails on a diff.
  Security overrides for the Hermes venv go in `operator/requirements/hermes-security.in`;
  `operator/requirements/hermes_pip_check.py` tolerates exactly the mismatches
  Hermes' own lock records.
- `operator/bin/pip_audit_gate.py` on the Hermes venv's Python: it audits Hermes'
  own lock at the pin and exits 2 on an audit too small to be real. Exceptions go in
  `.github/pip-audit-allowlist.json` with an issue and an expiry.
- **State that cannot go back.** When the new Hermes migrates `state.db` (or any
  volume state) in a way the old one cannot read, move `operator/fleet/volume-epoch`
  up by one in the same PR. The deploy workflow then builds the release
  `--not-volume-forward-compatible` (`.github/workflows/deploy.yml`): a seat that
  fails its smoke halts with its volume snapshot kept instead of rolling back
  onto migrated state, and no later release can put a seat back on a lower epoch.

## 3. Prove it before merge, at $0

1. `operator-substrate.yml` dispatched by hand with `hermes_sha=<candidate>`: the
   `overlay-e2e` job drives the overlay through the candidate Hermes. The overlay
   suite, `operator/bin` tests, ruff and `npm run verify` pass.
2. CI builds the image (the frontend, browser and overlay install steps run there).
3. `operator/bin/boot-harness run --image <candidate image>` boots the image whole
   on a throwaway Machine off every seat and prints one line per act a seat must
   perform. Every line passes; the table goes in the PR.

## 4. Merge and roll out

A merge is a release: the release tick rolls the new image through
`operator/fleet/rings.yaml` within the hour (ring 1 `ashton-price`,
ring 2 the rest, the release twin `ap-staging` included; read the file for today's rings and bake).
Each seat's rollout snapshots its volume, deploys, runs the self-test (which
checks the running Hermes commit against the pin) and rolls back on a failure.
So before merging:

- `operator/bin/fleet hold <slug> --reason "<why>" --until "<what ends it>"` on each
  client seat you want to soak behind the twin. A held seat is skipped and
  recorded `skipped_held`.
- Tell peer sessions that client-seat releases pause, and what their rollback is.

Then, on the twin, as a client would, each recorded with `crane_verify`: real mail
with an attachment gets a reply; an MCP tool turn; a connector that reads a Fly
secret; a managed cron fires; `hermes -p <slug> config get <key>` as the hermes
user returns each pinned value; the webhook toolset list equals the authored one;
a signed webhook is admitted and an unsigned one refused; a dry run of one kind of task at
$0; the migration time from the boot log. Any failure: revert the PR.

Then `operator/bin/fleet unhold <slug>` one seat at a time. `fleet busy <slug>`
must say idle before a client seat takes it. Read back `operator/bin/fleet status`
(image, overlay ref, heartbeat) and a cron firing on each.

## 5. Bless

The pin on main is the bless. `gh workflow run hermes-release-watch.yml` should
report the fleet current. Close the tracking issue citing the verify ids.

## Rollback

- **Forward-compatible release:** revert the PR; the next release rolls the old
  image. `operator/bin/fleet releases` lists earlier releases.
- **After a volume-epoch move:** an image swap is not enough. Hold the seat,
  restore the volume snapshot taken before the release, then start the old image
  on it by hand. Work written after the snapshot is lost on that seat. Never
  `provision-customer.sh --build` a seat from a checkout of a lower epoch;
  `fleet build-epoch <slug>` refuses it.
