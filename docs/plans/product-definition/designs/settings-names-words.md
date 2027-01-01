# Design: settings, stored names and words

Tree `dd0c332fa`. Counts are non-test uses, from `git grep` today or `word-audit-rest.md`.

## 1. The target settings file (`customer.yaml`, shape 3)

```yaml
customer_id, customer_name, firm_identity, limits, machine, connectors, scope, ...   # unchanged
seat: {...}                 # `product` is gone: nothing reads it (types.ts:1146)
users: [{email, role}]      # role: administrator | staff   (no `principal`)
people: [{..., communication_channel}]
operator:                   # the Operator's own identity; was personas[0]
  name:
  title:
  signature: {firm_line, closing}
  send_as: {...}
  profile:                  # internal: the runtime's profile folder. Set on day one, never changed, never shown
style:
  tone: [...]               # was personas[0].tone
handbook:
  skills: [{name, version, enabled, starts: {manual, scheduled, webhook}, settings: {per_task_cap_usd}}]
  skills_disabled: [...]
  bundles: [...]
routines: [{skill, schedule, ...}]     # was personas[0].cron
permissions:
  set:   {<kind of action>: handles_it | asks_first | prepares_it | refused}   # unset means no
  limit: {<kind of action>: ...}       # the most it may be raised to; absent means what is set
```

No `personas:` level, no `slug`/`status` (an Operator that is off is paused). `initiation` becomes `starts`, sub-keys unchanged. The profile value is each seat's existing persona slug, so the profile home on the volume (`$HERMES_HOME/profiles/<profile>/`) and every stored row keyed by it are found as before.

**The scale, one home.** New `operator/contracts/permission-scale.yaml` (lifted out of `client-settings-names.yaml`, which is deleted at the end): the levels in order, `no < surfaces_it < prepares_it < asks_first < handles_it`; for each, every spelling ever stored (`refused`, `draft_for_review`, `confirm`, `autonomous`, `flag-only`, `prepare-and-route`, `auto-handle`); and `older_levels` (a save set to prepare is read as handled). Generated into `shared/permissions.py` (stamped copies, as `seat_config.py`'s 9 are) and `src/lib/operator/permission-scale.ts`. `surfaces_it` and `no` both refuse the act, as today (`surfaces_it` has the value `refused`); a settings file still cannot say `surfaces_it`.

**Interface the Enforcer gets** (its layout is the other designer's):

- `permissions.level(kind) -> Level`: the settings, the client's saved change on top, held to the limit. Unset is `NO`. A store that is there and cannot be read raises, never answers.
- `permissions.limit(kind) -> Level`; `permissions.all()` for seat facts and the portal.
- `permissions.save_change(kind, level, by, why)`: the gate's writer; refuses above the limit.
- `Level.stored(text)`: any spelling in, one `Level` out. The only place an old spelling is known.

Vertical floors, hard limits and this-turn approval stay the Enforcer's. Access level needs no code: the client system enforces it, so the tighter one already wins.

Programs hold the definition's words. Today the reader hands every program the OLD words (`seat_config.canonical`); that direction flips: one `settings.read()` per language returns shape 3 from a file in any shape.

## 2. Pieces, in build order

**P0. The answer key.** Delivers the proof every later piece runs. New, small: extends `operator/bin/tests/test_settings_names_readers.py` (`test_the_gate_and_the_save_outside_it_agree_whatever_the_client_changed`) and `test_seat_limit_parity.py`, which already run all real settings files against each saved change. Captured once at `dd0c332fa` into one fixture: for each of the 13 files (10 seats, 3 presets) × each kind of action × saved change (none and the 4 levels): the Enforcer's level and decision, whether the gate accepts that change, the outside-the-gate reader's answer, the portal's level and offered picks; plus per file the bytes of the Hermes config, `SOUL.md`, the materialised routines and the enabled-skill list. About 520 rows. Follows nothing. Restarts none. Way back: delete the fixture. **Every piece below must reproduce it byte for byte, in every file shape.**

**P1. The one check, in "may only fall" mode.** Section C below. New. Follows nothing; parallel (owns `tests/retired-words.test.ts`, `operator/contracts/retired-words.yaml`). Restarts none.

**P2. The status page made true.** Rewrite the seven false rows of `alignment.md` (word-audit B) and the three dead links to `docs/plans/job-runner/`. Docs only.

**P3. Everything outside the seat hears both.** Console, workspace, smd-ops, laptop tools read a settings file in shape 3 or older, take the seat's replies in old or new words, and the console keeps saying the old gate route. Rewrite of `src/lib/operator/customer-yaml/` (40 files; `sections-personas*.ts` fold into operator/style/handbook/permissions sections), `entitlement-compiler.ts` becomes `permission-levels.ts`. D1 migration A, additive only: `customer_configs` gains `operator_json`, `handbook_json`, `routines_json`, `permissions_json` (a projection of git, so filled by re-projecting and compared by running `levelsOf` on both, 7 rows); `config_change_audit` (0 rows) rebuilt with no CHECK on `change_type` and `persona_slug` left unwritten; one `isAdministrator()` replaces the 55 `'principal'` comparisons and reads both. Follows P0. Parallel with P4 to P7 (owns `src/`, `migrations/`, `scripts/`). Restarts: console deploy, D1 migration. Proof: P0's portal columns equal; backup bookmark first; migration rehearsed on staging. Way back: Worker first, then the down file.

**P4. The settings reader and the scale, in the image.** Rewrite (direction flips). `seat_config.py` (330 lines × 9 copies), `customer_config.py` (924), `bootstrap/` (one profile from `operator:`), the config applier. 1,042 uses of `personas`, 219 of `persona_slug`. Follows P0. Owns `operator/contracts/`, `hermes-smd-overlay/shared/{seat_config,customer_config,permissions}.py`, `bootstrap/`. Proof: P0, over each file written three ways.

**P5. The permission model at the seat.** Rewrite, with the Enforcer's designer: `exposure_override.py` (325 lines) becomes `permissions.py`; `enforce.py`'s `Ceiling` becomes `Level`; the refusal texts the model reads say permissions. About 2,500 uses of ceiling, exposure, entitlement; `initiation` 645; `trust_ceiling` 92. Stores: the code uses **whichever name is there** (`exposure_override(persona, ceiling)` or `permission_changes(profile, level)`; `skill_state.trust_ceiling`), creates the old one if neither, and moves nothing. The gate answers `/permissions/set` and `/entitlement/set`. `TRUST_PROMOTED`/`TRUST_DEMOTED` get new names for new entries. Follows P4. Proof: P0.

**P6. Persona out of the seat's code.** Rename: 1,751 uses in operator Python, 210 in skills. The three other stores with a `persona` column (`cost_breaker`, peer memory, the audit plugin's table at `schemas.py:280`) are read under whichever column name is there. `SMD_ACTIVE_PERSONA` goes; `HERMES_ACTIVE_PROFILE` is enough. `persona-operator.md` becomes `operator-style.md`. Follows P4; parallel with P5 by folder.

**P7. Every other old word inside the image, bundle, skills and workspace checkout.** Plain renames (table in C). Follows P4; parallel by folder. Proof: the existing replay of saved requests and `test_workspace_cross_version.py`; P1's counts fall.

**R1: one release** of P4 to P7 (image, tasks bundle, skills), declaring `settings_names: 3`. Test Operator first, forward, back, forward; then the client's Operator, idle. Way back: the release before; nothing stored or published has moved.

**P8. The flips, no seat restart.** (a) All 13 settings files to shape 3 in one PR; the publisher already keeps a file from a seat whose software cannot read it. (b) `kind-proofs.yaml`: `lanes:` to `kinds:`, `taken_by: workrunner` to `coordinator`, 11 files. (c) The console says `/permissions/set`. (d) D1 migration B: readers move to the new columns; `UPDATE product_roles` (5 rows); past audit rows stay. (e) Portal and admin pages (word-audit C). Follows R1 read back from both running seats. Restarts: console deploy, D1 migration. Proof: P0 on the shape-3 files; `fleet settings-names <seat> --published` for each running seat; the applier test "applies live and changes nothing" on shape 3. Way back: the old file first, as today.

**R2: the second release.** At boot, once, in one transaction: the four stores take their new names; counts before and after go in the boot report. The image reads only shape 3 and only new names, bar the history readers (D). The workspace and smd-ops images update once (`workspaces.json` keys, `~/requests`, `~/walled`, `state/supervisor`). Way back: R1, which uses whichever name is there. The release tool refuses anything older than R1 (existing `fleet/stored_names.py`).

**P9. Close.** D1 migration C drops `personas_json` and `persona_slug`; both-name files deleted (D); P1's numbers are zero and removed; alignment rows closed; ADR 0011 and 0056 marked superseded. Console deploy only.

## C. The remaining words

| Word                           | Left (non-test; est. wrong)                                                             | Kind                                                                                                                                                                                                                                                    |
| ------------------------------ | --------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| persona                        | 3,798                                                                                   | P3 to P6, P8; seam: settings file, gate payload, 4 seat stores, 2 D1 columns                                                                                                                                                                            |
| ceiling, exposure, entitlement | 2,325 / 1,046 / 700 (~2,500)                                                            | P5; seam: gate route, seat stores, `config_change_audit`                                                                                                                                                                                                |
| job                            | 4,452 (~2,900)                                                                          | plain, but for: the workspace store `CREATE TABLE jobs` (`runs/core/schema.py:27`), seat-to-workspace answers (`job_state`, `job_ids`...), alert kinds held by open issues (`job_failed`...), the bundle key `fleet/bundles/jobs/`, `jobs-pointer.json` |
| lane                           | 1,596 (~1,200)                                                                          | plain, but for `lanes:` in 11 `kind-proofs.yaml` (P8) and the miss queue's `lane` on smd-ops                                                                                                                                                            |
| work runner                    | 710 (~600)                                                                              | plain, but for `workrunner_queued` (`pickup/candidates.py:113`), `~/workrunner`, the `workrunner` settings key                                                                                                                                          |
| channel, bare                  | 1,554 (~850)                                                                            | plain in code names and model-read text; prose is read line by line                                                                                                                                                                                     |
| principal                      | 695 (~350)                                                                              | seam: settings files (P8), `product_roles` (P8)                                                                                                                                                                                                         |
| handover                       | 488 (~340)                                                                              | plain, but the workspace's 11 `handover_*` calls change in one commit with the deny rules in `document_deliverables/settings.json`                                                                                                                      |
| monitor, finisher, eight       | 237 / 150 / few                                                                         | plain, but `~/finisher`, `state/monitor/eight` and their keys (R2's workspace image)                                                                                                                                                                    |
| the roles                      | 2 files                                                                                 | plain (`document-kinds.yaml:163`, `work_health_workspace_eight.py`)                                                                                                                                                                                     |
| admin console                  | 4 files under `operator/`                                                               | plain                                                                                                                                                                                                                                                   |
| hosted agent, self-serve       | `SEAT_PRODUCTS`, `source_pipeline: 'hosted-agent-self-serve'`, handbook, ADRs 0067/0090 | plain; `seat.product` is deleted, not renamed. Stripe ids and old redirects stay                                                                                                                                                                        |
| implementation                 | `implementation-playbook.md`, operator/README                                           | plain                                                                                                                                                                                                                                                   |
| connection                     | not counted                                                                             | plain; "Connection state" on the admin page                                                                                                                                                                                                             |

Also: `user_profile_enabled` and `memory_enabled` leave three stopped seats' files in P8; `operator/README.md:24` and `operator/CLAUDE.md` are rewritten in P5.

Order across seams: hearers outside the seat (P3), then the seat (R1), then the sayers flip (P8), then the old goes (R2, P9).

**The one check** (`tests/retired-words.test.ts`, in `npm run verify` and CI). One table, `operator/contracts/retired-words.yaml`: each retired word and old stored name, with what to say. It reads every tracked file, the schema replayed from `migrations/`, and every settings file. In identifiers, keys, table and column names and strings it fails on the word itself; in prose it fails on the unambiguous forms only (trust ceiling, job runner, work runner, hosted agent, admin console, persona, entitlement, the roles, user profile). Exemptions, all in that one file, by path:

1. `migrations/` up to today's number, and `rollbacks/`.
2. Dated records: `docs/adr/`, `docs/reviews/`, `.design/audits/`, `*.decommissioned.*`, closed plans.
3. The definition's retired table and the glossary.
4. The history readers: `operator/history/` and `src/lib/operator/history/`, the only folders where an old spelling may be written (D).
5. Ordinary uses, by phrase: a size or complexity ceiling, "principal" in court-form text, a named third-party channel, "monitor" as a verb, "job" for the whole role.

It absorbs `operator-entitlement-naming-guard.test.ts` and `test_seat_stores_new_names.py`. Until P9 each word carries a number that may only fall.

## D. When each both-name reader comes out

| Reader                                                                                        | Condition, read from the machines                                                                                   |
| --------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| `requestFromRoutineForm`                                                                      | a console deploy since 2026-12-30: now                                                                              |
| `allowance_remaining_documents`, `defendants[<name>]`                                         | now                                                                                                                 |
| `heartbeat-wire-names.ts`; `/run/smd-jobs` names and `runners/jobs` layout in the fleet tools | `fleet status`: every running seat's image is built since 2026-12-31. Stopped seats are covered by the resume guard |
| `_older`, the `knowledge_for` fallback, `_as_a_rule`                                          | both running seats report R1                                                                                        |
| `EARLIER`, `_SAYS`                                                                            | 2 days after both workspace checkouts contain R1's merge commit (`git merge-base --is-ancestor`)                    |
| `request-card-wire-names.ts`, `seat_names.py`                                                 | both running seats on R1 for 24 hours (a seat retries a card that long), and smd-ops' checkout past P8              |
| `both_names.py`, the seat's settings translation, `client-settings-names.yaml`                | R2: every published settings file is shape 3 and every seat store has its new name                                  |

**What stays, as history only, in the two history folders:** the scale's older spellings (a client's saved changes and past permission changes are never rewritten), past Record action names and the column name `audit_log.trust_ceiling` (hashed by the chain), card kinds stored before 2027-01-01, smd-ops' kept hash keys, Stripe identifiers and the redirects for sent emails, and one lift of an older settings file for showing a client's file as written (evidence, decommission).

**Stopped Operators** (brokery, captain-mark, smd-guide, smd-office, pilot-smokeball, ashton-price-marketing). Their files change in P8 with the rest. Made true by: the publisher holds a shape-3 file from a seat whose image declares less than 3; `pause-customer.sh --resume` and `provision-customer.sh` already refuse software that cannot read the published file (`assert_settings_names_read`); P8 adds that a resume takes the current release and publishes before it starts. Proof at $0: each stopped seat's shape-3 file goes through `bootstrap` validate and translate on R1's tree and matches P0.

## 3. Restarts of the client's Operator: two

- **R1:** the new reader, scale and permission model; persona and every old word out of the code; hears and uses both stored names; moves nothing.
- **R2:** the stores take their new names; every both-name reader is gone. It can ride any later release.

One is not possible: the release that moves a stored name must be able to go back to one that reads both. Between them the settings files, the console and the database change with no restart. Each restart needs the Captain's yes naming it.

## 4. For the Captain

1. **Rows for "Words we've retired"** (draft): Persona → The Operator, or its name, Style, Handbook or Permissions, whichever is meant. Principal → Administrator. Lane → Kind of work. Work runner → Document Deliverables System. Handover → Handed to the Document Deliverables System. Finisher → Coordinator. Monitor, for the agent → Supervisor. Trust ceiling, tier → Permissions, level.
2. **The client portal's "Persona" heading** becomes "Your Operator", showing its name and title, and "Contact Captain" becomes "Contact SMD". Recommend yes.
3. **An explicit "no"** has no word in the definition. Recommend the file keeps `refused` and pages show what they show today.
4. **The public terms page** says "channels configured for your subscription". Recommend "communication channels" on the page for new buyers; signed terms stay.
5. **The Stripe coupon's display name** "Hosted Agent founding seat": recommend "Operator founding seat"; its id stays so the count of 25 holds.
6. **`operator-online`** stays as the stored answer to "how was it bought", because it also decides who opens which page. Recommend keep.
7. **"Surfaces it" in a settings file** stays out until the product enforces it. Recommend keep.

No safeguard is removed. The rule "one persona only" disappears because the file can no longer express a second.

## 5. Assumed

- **assumed:** the publisher holds, and does not fail, a Deploy for a stopped seat whose image cannot read the file (read in `fleet/settings_names.py`'s header, not in `seat-spec-compile.ts`).
- **assumed:** skills releases are covered by the same settings-version guard as the image and bundle (`pointed_skills` is imported there; not read).
- **assumed:** `personas[0].status` is `active` everywhere and nothing else depends on `inactive`.
- **assumed:** the portal's saved edits to a settings file (`scripts/lib/pending-config.ts`) are not stored whole in an old shape; if they are, the lift in the history folder serves them.
- **assumed:** the config applier can apply a shape change live; if not, P8(a) lands with R2's boot instead.
- Not read: `enforce.py` beyond its level resolution (lines 139-232, 565-702); `customer_config.py` beyond its outline; `code-names.md` after "Piece 4"; no live seat, workspace or database. "Connection", "system" for a client's software and "Operator" for the seat part were not counted.
- The 0-row counts for `config_change_audit` and the 5 rows of `product_roles` are from `console-database.md` (2026-12-27), not re-read.
