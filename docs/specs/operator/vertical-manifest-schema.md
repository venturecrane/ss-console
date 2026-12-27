# Vertical Manifest Schema

**Status:** current, checked against the code 2026-12-15.

**Governing ADR:** [`docs/adr/0022-vertical-pack-architecture.md`](../../adr/0022-vertical-pack-architecture.md).
**Related issue:** [#1091](https://github.com/venturecrane/ss-console/issues/1091) (parent), [#1111](https://github.com/venturecrane/ss-console/issues/1111) (PR 1 child).

This spec is the shape of:

- `operator/verticals/<vertical-slug>/vertical.yaml`
- `operator/verticals/<vertical-slug>/addons/<addon-slug>/addon.yaml`
- The `vertical:` and `addons:` fields on `customer.yaml`

The rest of `customer.yaml` is in [`customer-yaml-schema.md`](customer-yaml-schema.md).

## What reads a pack today

The manifests are authored reference material. No code reads or checks their shape at runtime: provisioning does not materialize personas, skills or connectors from them (`src/lib/admin/provisioning.ts` says the Worker cannot read them), and the boot does not load them. What is live:

- **The vertical slug and add-on slugs** on `customer.yaml`, checked against `ACCEPTED_VERTICALS` and `ACCEPTED_ADDONS` in `src/lib/operator/customer-yaml/types.ts`.
- **Safety floors.** A pack's `compliance:` slugs name its floors, but the floors that act are encoded by vertical slug in `operator/hermes-smd-overlay/shared/action_classes.py`, read by the trust plugin and the config applier. No vertical declares a permission floor there today.
- **The pack count.** `tests/docs-facts.test.ts` counts the pack directories for the handbook's numbers.

## Filesystem layout

```
operator/verticals/
  _template/                 # reference shape, never a real vertical
    vertical.yaml
    addons/_template/addon.yaml
  <vertical>/                # slug matches ACCEPTED_VERTICALS
    vertical.yaml
    fixtures/                # most packs
    addons/<addon>/addon.yaml
```

The law-firm pack also holds its reference notes (`compliance-floor.md`, `smokeball-surface.md`, `clio-surface.md`, `data-handling-and-privilege.md`, `wedge.md`, `pitch-readiness.md`). The `skills/`, `connectors/`, `personas/` and `evals/` folders and the `operator/core/` platform layer ADR 0022 describes were not built.

## `vertical.yaml` manifest fields

| Field        | Type     | Required | Notes                                                                            |
| ------------ | -------- | -------- | -------------------------------------------------------------------------------- |
| `name`       | string   | yes      | MUST match `ACCEPTED_VERTICALS` in `types.ts`                                    |
| `version`    | string   | yes      | MAJOR.MINOR.PATCH; no pre-release or build-metadata suffixes in v1               |
| `compliance` | string[] | yes      | Free-form vertical-level constraint slugs; `[]` when none                        |
| `personas`   | object[] | yes      | Reference persona archetypes (templates, not runtime personas); `[]` when none   |
| `skills`     | string[] | yes      | Vertical-default skill identifiers; `[]` when none                               |
| `connectors` | object[] | yes      | Vertical-default connector defs (capability + adapter + backend); `[]` when none |
| `templates`  | string[] | yes      | SOP / letter / email templates the pack provides; `[]` when none                 |
| `fixtures`   | string[] | yes      | Test fixture identifiers shipped with the pack; `[]` when none                   |
| `evals`      | string[] | yes      | Certification eval identifiers; `[]` when none                                   |

All list fields must be present; empty lists are valid. Nothing enforces this table; it is the authoring convention the existing manifests follow.

## `addon.yaml` manifest fields

Identical to `vertical.yaml` except `name` must appear in `ACCEPTED_ADDONS[<parent-vertical>]` in `types.ts`.

## `customer.yaml` extension fields

### `vertical:`

| Form   | Example                    | Notes                                                                                                                                                                                                      |
| ------ | -------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Bare   | `vertical: law-firm`       | The form every seat uses.                                                                                                                                                                                  |
| Pinned | `vertical: law-firm@1.4.0` | Accepted by the admin portal's validator (`checkVerticalPinned`, `sections-vertical.ts`). The seat's boot validator (`operator/hermes-smd-overlay/bootstrap/validate.py`) refuses it, so do not author it. |

### `addons:`

Optional list of `<vertical>/<addon>@<semver>` strings, checked by `checkAddons` (`sections-addons.ts`). Cross-vertical entries are allowed; duplicates are rejected; the version is required. Only the admin portal's validator checks this field; nothing on the seat reads it.

```yaml
addons:
  - law-firm/pi@2.1.0
```

### `extends:` is reserved

The admin portal's validator rejects a top-level `extends:` on `customer.yaml` with `ExtendsReserved` (`checkExtendsReserved`). Inheritance between packs is not built (ADR 0022 §"Flat manifest in v1").

### Skill body R2 keys (`memory.r2_skill_bodies_bucket`, `memory.r2_skill_bodies_prefix`)

Optional non-empty strings, checked by the admin portal's validator (`sections-other.ts`). Nothing populates or reads them. A seat's skill-bodies bucket is the `R2_SKILL_BODIES_BUCKET` env value set by provisioning, `ss-operator-<slug>-skills` ([r2-vectorize-naming.md](r2-vectorize-naming.md)).

## Validator errors specific to this spec

| Code                  | When                                                                               |
| --------------------- | ---------------------------------------------------------------------------------- |
| `InvalidVerticalSpec` | `vertical:` pinned form is malformed (missing `@`, bad semver)                     |
| `InvalidAddonSpec`    | `addons[]` entry is malformed (missing `/`, missing `@`, bad semver, or duplicate) |
| `UnknownAddon`        | `addons[]` entry references an addon slug not in `ACCEPTED_ADDONS[<vertical>]`     |
| `ExtendsReserved`     | Top-level `extends:` field is present                                              |
| `EnumViolation`       | `vertical:` or addon entry references an unknown vertical slug                     |

## References

- ADR 0022: Vertical Pack Architecture
- ADR 0020: Connector strategy
- [`customer-yaml-schema.md`](customer-yaml-schema.md): the rest of `customer.yaml`
