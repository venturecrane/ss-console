# Step 4: the console database uses the Product Definition's names

Approved by the Captain 2026-12-27. Designed against the live schema, then corrected by a fault review the same day.
**Where this section and the design below differ, this section holds.**

## The order as built

One release restarts Operators, and it goes with the settings-reader clean-up (`settings-readers.md`, groups 1 to 4).

| Change | What                                                                                                                                                                                                                              | Restarts Operators |
| ------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------ |
| 1      | Remove the unused runtime-summary endpoint and its readers; stop naming `voice_library_json`; teach the code both invoice words. No migration                                                                                     | no                 |
| 2      | Add the new columns on `operator_request_cards` and `fleet_status`, fill them, and write both sets. Readers and `heartbeat-fields.json` stay on the old names. Drop `promotion_card_dismissals`, which no code or inventory names | no                 |
| 3      | Turn the stored invoice word to `onboarding`; fill any new column an old Worker left empty                                                                                                                                        | no                 |
| 4      | Rename the two small tables, keeping the old names as views; drop `operator_runtime_summary`; every reader, the inventory, `runtime-controls.yaml` and `heartbeat-fields.json` move to the new names, no fallback                 | yes, once          |
| 5      | The Worker stops writing the old columns, once smd-ops has moved past change 4                                                                                                                                                    | no                 |
| 6      | Drop the old columns and the two views                                                                                                                                                                                            | no                 |

**Changes 5 and 6, as built (2026-12-28).** The Captain said not to wait days between them: the consoles are barely used.
The order still holds, because migrations run before the Worker deploys: change 6 merges only once change 5's Worker is
live, never in the same deploy.

- **The last catch-up runs the other way.** The one in 0157 and 0158 copies old over new. After change 5 the new column is
  the truth, so 0159 fills only an empty new column on a request card, and leaves `fleet_status` alone: there an empty new
  column means the seat could not say, and the old number beside it is stale.
- **The way back is rollback file first, then the Worker,** the reverse of the earlier ones: an older Worker writes the old
  columns.
- 0159 (change 6) also drops `customer_configs.voice_library_json`. The runtime-summary table went in change 4. The code
  forgets the old invoice word in change 6, after its migration has turned any last row.

Before change 4 merges: production shows the new columns, and the catch-up count is zero on both tables. Change 4's own migration repeats the catch-up and the count is read again after it, because a Worker put back in between recreates the gap and a request card never repairs itself. The catch-up compares every pair (`new IS NOT old`), never only looks for NULL: a report the old Worker writes leaves a stale value, not an empty one. No decommission runs during
that release.

Corrections from the review, each reproduced in a local copy of the schema:

- **Drops never share a merge with the code that stops using them.** The migration runs before the Worker deploys, so the
  live Worker would refuse every card and heartbeat until the deploy ended, and for good if it failed.
- **A view gives an omitted column NULL, not the table's default.** The insert triggers fill each default themselves
  (`created_at` on the permission changes; `status`, `spend_limit_confirmed`, `anthropic_key_status` and both times on the
  intake). The staging test runs the live Worker's own statements, not a full insert.
- **No `COALESCE(new, old)` in readers.** It fails whole where the column is missing, and shows stale counts under an old
  Worker.
- **No table rebuild.** `DROP COLUMN` works on every column here. The `kind` CHECK stays until steps 5 to 7.
- **Rollback files say "put the Worker back first",** and change 4's way back leaves a view under the new name.
- **Invoices:** change 4 waits for zero rows of the old word, and change 6 repeats the update.
- **A permission change writes its entry before the Operator is changed** (`submitted`, then `applied`). Today the entry
  comes second, so a database error loses it. Fixed in change 4, which opens that file. The activity feed lists only `applied` entries: a change the Operator refused becomes `abandoned` and is never shown to a client as made. An entry left at `submitted` means the outcome is unknown, so it raises the same error SMD sees today.
- **A seat-keyed table and the decommission inventory change together,** because a test compares the two.

## For the Captain

**What you and clients will notice:** nothing. Pages, emails and invoices read the same; one stray client page that could say "Implementation invoice" will say "Onboarding invoice".

**Must never happen:** a request card or heartbeat from an Operator is refused; a permission change is applied on an Operator with no entry written; an invoice or an online purchase is lost; the hourly watch stops reading how requests ended.

**Steps:** (1) note a restore point and take a private copy; (2) remove storage nothing uses; (3) add the new names beside the old on the two busy tables and write both; (4) rename the two small tables with the old name kept as an alias; (5) after every reader uses the new names, remove the old.

**Not covered:** names that wait on the settings step and the one permission scale; the word "customer"; what Operators send over the wire.

**Your call:** none.

## What is misnamed (live, read 2026-12-27 from `ss-console-db`; 73 tables, 151 migrations applied through 0155)

| Thing                                                                                                           | Rows                      | New name                                                                            | Why                                                                |
| --------------------------------------------------------------------------------------------------------------- | ------------------------- | ----------------------------------------------------------------------------------- | ------------------------------------------------------------------ |
| table `operator_entitlement_changes` + index `idx_entitlement_changes_customer`                                 | 5                         | `operator_permission_changes`, `idx_permission_changes_customer`                    | Entitlements retired                                               |
| table `hosted_agent_intake` + `idx_hosted_agent_intake_status`, `idx_hosted_agent_intake_subscription` (unique) | 1 (live)                  | `operator_onboarding_intake`, `idx_operator_onboarding_intake_status/_subscription` | Hosted agent retired; it is the onboarding answers                 |
| `hosted_agent_intake.channel_details`                                                                           | 1 filled                  | `communication_channel_details`                                                     | Channel alone retired                                              |
| `hosted_agent_intake.agent_name`                                                                                | 1                         | `operator_name`                                                                     | it names the whole Operator (grooming, free in the same migration) |
| `operator_request_cards.job_lane`                                                                               | 377 filled of 1,111       | `work_kind`                                                                         | job, lane                                                          |
| `.job_state` (CHECK delivered/failed/held)                                                                      | 285 filled                | `task_state`                                                                        | job                                                                |
| `.lane_key` (CHECK length 1..105)                                                                               | 182 filled                | `task_kind`                                                                         | lane; it holds `<skill>[.<kind>]`                                  |
| `.jobs_queued`                                                                                                  | 996 non-null (849 are '') | `tasks_queued`                                                                      | job                                                                |
| `fleet_status.jobs_running`, `.jobs_queued`                                                                     | 7 rows, 5 filled          | `tasks_running`, `tasks_queued`                                                     | job                                                                |
| `fleet_status.scheduler_job_count` (not on the named list)                                                      | 7                         | `scheduler_routine_count`                                                           | the scheduler starts routines                                      |
| `invoices.type = 'implementation'` (no CHECK since 0110)                                                        | 4 of 8                    | `'onboarding'`                                                                      | Implementation retired                                             |

Found beyond the list, and what each waits on (not built in this step's first four PRs):

| Thing                                                                                                                                                                                                                                                                   | Rows       | Waits on                                                                                                                                                                                                                                                       |
| ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `product_slug = 'hosted-agent'` in `subscriptions` (1 active), `product_roles` (1), `stripe_checkout_orders` (1); Stripe product metadata `smd_product=hosted-agent`, checkout and subscription metadata `product_slug=hosted-agent`, coupon id `hosted-agent-founding` | 3 + Stripe | step 3 has no `seat.product` entry yet in `operator/contracts/client-settings-names.yaml` (v2, this branch). It is a routing value, not a label: `stripe.ts:243` and both checkout handlers branch on it, and two unique indexes on `subscriptions` include it |
| `product_roles.role = 'principal'` (5 live grants), and `actor_role = 'principal'` written by 9 routes into `operator_entitlement_changes`, `operator_pause_events`, `portal_action_events`, `config_change_audit`                                                      | 5 live     | step 3 ends (`administrator: principal` is its value map). About 50 `'principal'` comparisons in `src/`                                                                                                                                                        |
| `operator_entitlement_changes.from_tier/to_tier` values `auto-handle`, `prepare-and-route`, `flag-only`                                                                                                                                                                 | 5          | map piece 14 (one scale). Past rows stay as written; nothing writes these words now, and `src/lib/operator/permission-scale.ts` reads them                                                                                                                     |
| `config_change_audit.change_type` CHECK `trust_ceiling`, `action_ceiling`; `.persona_slug`                                                                                                                                                                              | 0          | piece 14, and a word for "persona"                                                                                                                                                                                                                             |
| `operator_voice_corrections` (table, 2 indexes, `spec_property` CHECK `'voice'`)                                                                                                                                                                                        | 0          | a settings name for Style; nothing in the step 3 contract                                                                                                                                                                                                      |
| `customer_configs.personas_json`, `.compliance_enabled`                                                                                                                                                                                                                 | 7          | no new word for persona; item 25 (three portal roles)                                                                                                                                                                                                          |
| `operator_request_cards.kind` values `job_done` (278), `lane_unproven` (100), `handed*` (12), and `card_key`, which embeds the kind                                                                                                                                     | 1,111      | the seat makes these (`shared/request_cards.py`); steps 5 to 7                                                                                                                                                                                                 |

Not misnamed, checked: `outreach_events.channel` (marketing outreach, not a communication channel with the Operator), `outbox_jobs` (SOW signing queue, not Operator work), `operator_mcp_audit.profile` (MCP grant profile), `services.type = 'operator'`.

## Removal candidates, proven

| Thing                                                             | Proof                                                                                                                                                                                                                                                                                                                                                                                      |
| ----------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| table `promotion_card_dismissals`                                 | 0 rows; `git grep -w promotion_card_dismissals origin/main -- src workers scripts operator tests .github` = 0 files; `docs/handbook/data-model.md:124` already calls it orphaned (readers deleted in #2732)                                                                                                                                                                                |
| `customer_configs.voice_library_json`                             | 7 of 7 rows NULL; only writer writes the literal `null` (`src/lib/portal/customer-config-projection.ts:109`); `tests/voice-mechanism-b-gone.test.ts:8` says it stays "until a later migration drops it"                                                                                                                                                                                    |
| `operator_runtime_summary` + `POST /api/internal/runtime-summary` | 0 rows; no poster anywhere under `operator/` (only a comment in `operator/bin/lib/machine_credential.py:4`). Three pages read it and always get nothing (`src/lib/portal/operator/home.ts:30`, `src/lib/admin/runtime-summary.ts`, `src/pages/admin/operator/index.astro`). Remove endpoint, readers and table together in PR 1; if the build finds a poster I missed, leave it and say so |

Empty but live code paths, keep: `config_change_audit`, `operator_authority_audit`, `operator_provisioning_intent`, `operator_voice_corrections`, `portal_action_events` and the consulting tables (quotes, engagements, milestones and so on).

Duplicated storage of one fact: `operator_request_cards.lane_key` holds two things (an unproven card's key and an ended task's kind; both are `<skill>[.<kind>]`, so one column `task_kind` is right, documented once). `jobs_queued` is derived from tool names at insert (`request-card.ts jobsQueued`), not sent by the seat. `job_lane` JOB_LANES already has one home (0145). Nothing else is stored twice.

## Who reads, writes or lists each name

- **`operator_request_cards` columns.** Writer: `src/lib/operator/request-card.ts:570` (`recordCard`, insert-only; `markCardAttempt`; `request-card-quiet.ts:79`). Readers by column name: `scripts/lanes.ts:499` (`.claude/bin/lanes`), `scripts/request-cards.ts:250`, `operator/bin/work-health.py:182` with `operator/bin/lib/work_health_revoked.py:117` (the hourly triage on smd-ops, READY condition 5). Listers: `operator/bin/lib/decommission_inventory.py:145`, `docs/handbook/data-model.md`, `incident-response.md`, `readiness-sweep.md`. Tests: `tests/operator-request-card*.test.ts`, `request-cards-reader.test.ts`, `lanes.test.ts`, `operator/bin/tests/test_work_health.py`. The many other `lane_key`/`job_state` hits under `operator/` are the seat's own stores, not this table.
- **`fleet_status` columns.** Writer: `src/lib/db/fleet-status.ts:100-148` from `parseFleetRelease` (`heartbeat-parsers.ts:761`). Readers: `operator/bin/lib/fleet/status.py:132-165` over `SELECT *` (`fleet/d1.py:184`); `src/lib/admin/fleet-status.ts:113` reads `scheduler_job_count`. Contract: `operator/observability/heartbeat-fields.json` maps wire name to column and already allows them to differ (`heartbeat_ts` to `last_heartbeat_ts`); `tests/heartbeat-field-parity.test.ts` posts each sample and fails on a NULL column. No sub-worker reads the three columns.
- **`operator_entitlement_changes`.** Writer `src/lib/portal/operator/entitlement-change.ts:201`, reader `:343` and `activity-read.ts:225`; listers `decommission_inventory.py:141`, `operator/contracts/runtime-controls.yaml:684`, data-model.
- **`hosted_agent_intake`.** `src/lib/db/hosted-agent-intake.ts` (every statement), `hosted-agent-checkout-handler.ts:217`, `api/admin/hosted-agent/[id]/activate.ts:85`, `HostedAgentQueueCard.astro:100` (form field `channel_details`), `portal/products/operator/setup/index.astro:304`; listers `decommission_inventory.py`, ADR 0067, data-model.
- **Invoice type.** `src/lib/db/invoices.ts:49-59`, written only by the admin issue form (`api/admin/invoices/index.ts:100`). Shown raw at `src/components/portal/InvoiceDetail.astro:124`, `src/pages/admin/entities/[id].astro:305`, `src/lib/webhooks/stripe-handler.ts:208`. Not sent to Stripe: invoice metadata is `invoice_id` and `engagement_id` only (`src/lib/stripe/client.test.ts:178`).
- **Dashboards.** None read these names; the admin fleet page reads other columns.

## Method, per table

`deploy.yml` applies migrations as its own job and only then builds and deploys the Worker, so for some minutes (longer if the deploy job fails, and again on any Worker rollback) the old Worker runs on the new schema. A plain `ALTER TABLE RENAME` in that window breaks every statement naming the old name.

- **Busy tables (`operator_request_cards`, `fleet_status`): new columns beside the old, as approved.** Seats post to them all day. `ADD COLUMN` is backward compatible; the Worker writes both; readers use `COALESCE(new, old)`; the last PR removes the old.
- **Small tables (`operator_entitlement_changes` 5 rows, `hosted_agent_intake` 1 row): rename in place, with the old name kept as a view over the new table plus `INSTEAD OF INSERT/UPDATE/DELETE` triggers, in one migration.** I recommend this over a second copy: one transaction, one copy of the data so nothing to fill, compare or drift, the view can alias the renamed columns, the old Worker keeps working through the view, and the way back is one migration. It does depend on one unproven thing (Premise 6), which is the first test run. If that fails, fall back to a second table written by both.
- **Invoice type:** no CHECK, so teach the code both words first, then `UPDATE` four rows in the next PR.

## The PRs

**Before any: backup.** `wrangler d1 time-travel info ss-console-db` (bookmark recorded in the PR), and `wrangler d1 export ss-console-db --remote` to a file kept off the repo (it holds client names and emails), deleted once PR 5 has baked. Rehearse every migration on `ss-console-db-staging` first.

**PR 1, remove what nothing uses and stop naming what will go.** Migration: `DROP TABLE promotion_card_dismissals`. Code: stop naming `voice_library_json` in `customer-config-projection.ts` and `customer-config.ts` (column dropped in PR 5); remove the runtime-summary endpoint, its three readers and (PR 5) its table; `InvoiceDetail.astro:124` uses `invoiceTypeLabel`; `invoices.ts` accepts `'onboarding'` and `'implementation'`, both labelled Onboarding, and the form offers `onboarding`. Update `decommission_inventory.py`, data-model, `removal-layers.md`, a rollback file each.

**PR 2, the busy tables.** Migration: `ALTER TABLE operator_request_cards ADD COLUMN work_kind TEXT`, `task_state TEXT` (same CHECK), `task_kind TEXT` (same CHECK), `tasks_queued TEXT`, then `UPDATE ... SET new = old`; `ALTER TABLE fleet_status ADD COLUMN tasks_running`, `tasks_queued`, `scheduler_routine_count`, then the same fill. Code: `recordCard` and `upsertFleetStatus` write both; `heartbeat-fields.json` points the three wire names at the new columns (wire names unchanged) and the parity test checks both columns while both exist; `scripts/lanes.ts`, `scripts/request-cards.ts`, `work-health.py` select `COALESCE(new, old) AS new` and rename their row fields; `fleet/status.py` reads `st.get("tasks_running", st.get("jobs_running"))`; `src/lib/admin/fleet-status.ts` likewise.

**PR 3, the small tables.** One migration: rename each table, rename `channel_details` and `agent_name`, drop and recreate the three indexes under new names, create the two views and their triggers. Code: `entitlement-change.ts` becomes `permission-change.ts` reading `operator_permission_changes`; `hosted-agent-intake.ts` statements and row type; the activate route and setup page; the admin form field name with the route accepting both field names for one release. Listers as above.

**PR 4, the invoice rows.** Migration: `UPDATE invoices SET type='onboarding' WHERE type='implementation'`. Lands only after PR 1's Worker is live.

**PR 5, remove the old.** Gate, each with output in the PR: (a) `git grep` for each old column and table name outside `migrations/` returns only the COALESCE fallbacks being deleted here; (b) smd-ops's checkout is at or past PR 2 (it moves itself to `origin/main` hourly, `ops-triage:67`); (c) compare queries return 0. Migration: catch-up `UPDATE` for any row where new is NULL and old is not; rebuild `operator_request_cards` in the 0155 shape without the four old columns and without the `kind` CHECK (seven rebuilds, 0123 to 0155, existed only to widen CHECKs; the parser is the gate, as 0110 and 0145 decided); `ALTER TABLE fleet_status DROP COLUMN` three times; drop the two views; `DROP COLUMN voice_library_json`; `DROP TABLE operator_runtime_summary`. Code: delete fallbacks and the both-words invoice entry.

**Later PRs, each when its dependency lands:** `'principal'` to `'administrator'` (one `isAdministrator(roles)` helper replacing the ~50 comparisons, reads both, then `UPDATE product_roles`; audit rows already written stay); the tier values with piece 14; `hosted-agent` product slug with step 3's `seat.product`.

**What can start before the settings step ends:** PRs 1 to 5 all can. None reads a settings name. They only need migration numbers that do not collide with step 3's (`tests/migration-numbering.test.ts`). Dependency on step 7: none inward; step 7 later renames files and functions such as `HostedAgentQueueCard`, `/api/admin/hosted-agent/`, `JOB_LANES`, `jobsQueued`, and the wire fields `job`, `lane`, `jobs_running`, which this step deliberately leaves.

## What the reader will see

`.claude/bin/lanes` and the request-card reader print the same lines (their words come from code, not column names). `fleet status` prints the same column. The portal activity feed still shows permission changes; past rows read as written. Onboarding invoices keep the title "Onboarding". The admin queue for online purchases is unchanged.

## How to verify

- PR 2: `SELECT COUNT(*) FROM operator_request_cards WHERE work_kind IS NOT job_lane OR task_state IS NOT job_state OR task_kind IS NOT lane_key OR tasks_queued IS NOT jobs_queued` is 0 after the first new card lands; same shape on `fleet_status` after one heartbeat per live seat; a card inserted after deploy has both sets filled; `.claude/bin/lanes` output before and after is identical for the same window; next hourly triage exits 0.
- PR 3: `SELECT COUNT(*)` through the view and the table both 5 and 1; on staging, an INSERT through the view lands in the table; `SELECT type,name FROM sqlite_master WHERE name LIKE '%entitlement%' OR name LIKE '%hosted_agent%'` shows only the two views and their triggers.
- PR 4: `SELECT type, COUNT(*) FROM invoices GROUP BY 1` shows onboarding 4, retainer 4.
- PR 5: the `sqlite_master` and `pragma_table_info` probes show no old name; each recorded with `crane_verify` (runtime layer, per "gone means gone").

## Risks the build must handle

1. **A request card posted between PR 2's migration and its Worker deploy** is written by the old Worker with the new columns NULL. Readers use COALESCE; PR 5 starts with the catch-up UPDATE. Without both, that card vanishes from `lanes`.
2. **A Worker rollback after PR 2** recreates risk 1 for as long as it lasts; same handling. After PR 5 a rollback to a pre-PR 2 Worker fails every card and heartbeat. PR 5 therefore lands only when PR 2 to 4 have run clean for days, and its PR body says rollback past it needs the down migration first.
3. **`tasks_queued = ''` versus NULL.** '' means "the turn queued none", NULL means "seat too old to say" (849 and 115 rows). The fill and the rebuild must copy, never `NULLIF` or default.
4. **A permission change during PR 3's window.** `applyTierChange` changes the seat first and inserts second (`entitlement-change.ts:187-216`); if the insert fails, the level changed with no entry. The view's INSERT trigger is what prevents it. Test: with the migration applied and the old code, run the insert.
5. **`meta.changes` through a view is 0.** I found no check of it on these two tables (`git grep -E "changes|RETURNING|ON CONFLICT"` over their six files: none on a statement). The build re-greps at its own base; any such statement means that table uses a second table instead.
6. **An online purchase during PR 3's window.** `hosted-agent-checkout-handler.ts:217` selects, then `createHostedAgentIntake` inserts by old name: both go through the view. Stripe retries a failed webhook, so a miss is delayed, not lost, but the buyer's welcome email would be late.
7. **The admin "go live" form open in a browser across the PR 3 deploy** posts `channel_details`; the route reads both field names for one release.
8. **Old checkouts.** A laptop or peer worktree older than PR 2 running `lanes`, `request-cards` or `fleet status` after PR 5 gets a SQL error (loud) or, for `fleet status`, `?` and the busy gate's live probe (`heartbeat-parsers.ts:753`, NULL = unknown). Acceptable; say so in the PR.
9. **Seats on an older image.** Their payloads are unchanged by this step: `jobs_running`, `jobs_queued`, `scheduler_job_count`, `job.lane`, `job.state`, `lane.job_lane` all stay accepted. Paused seats (2 of 7 have NULL counts) need nothing. The parity test must keep failing if a wire field lands in no column.
10. **Decommission.** `decommission_console.py` deletes by table name from the inventory; the DELETE trigger covers an old checkout, and the inventory test (`test_decommission_inventory.py`) must list the new names in the same PR.
11. **Foreign keys on rename.** `hosted_agent_intake` has outbound keys to `entities` and `subscriptions` and no inbound ones (0128 dropped the three couples tables). The build confirms with `SELECT name FROM sqlite_master WHERE sql LIKE '%REFERENCES hosted_agent_intake%'`.
12. **The founding coupon.** `hosted-agent-founding` is a fixed Stripe id that caps founding seats at 25 (`checkout.ts:53`). Renaming it resets the count. It stays, in every later PR.
13. **Peers.** Step 3's session has `src/lib/operator/customer-yaml/*`, `scripts/lib/seat-spec*.ts` and `operator/` files open in this tree. PRs 1 to 5 touch none of those except `operator/bin/work-health.py`, `work_health_revoked.py`, `fleet/status.py`, `decommission_inventory.py` and `heartbeat-fields.json`: agree those with the Product session before PR 2.
14. **Sprawl baselines.** Dual names briefly raise the restated-literal count; do not raise `scripts/sprawl/*-baseline.json`; keep the old-to-new column pairs in one small module the readers import, deleted in PR 5.

## Premises

| #   | Premise                                                  | Evidence                                                                                                                                                                                                              |
| --- | -------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | Live schema is as listed                                 | `wrangler d1 execute ss-console-db --remote --json --command "SELECT name,sql FROM sqlite_master"`, read 2026-12-27; last applied `0155_request_card_handed.sql`                                                      |
| 2   | Row counts and stored values                             | per-table `COUNT(*)` and `GROUP BY` queries, same route; no client content selected                                                                                                                                   |
| 3   | Migrations run before, and apart from, the Worker deploy | `.github/workflows/deploy.yml`: job `migrate`, then `deploy` with `needs: migrate`; comment "Migrations must be backward-compatible with the currently deployed application"                                          |
| 4   | smd-ops follows main without a workspace update          | `operator/ops-machine/bin/ops-triage:67` fetches and detaches at `origin/main` each run                                                                                                                               |
| 5   | Seats retry a refused card, and send no new field names  | `shared/request_cards.py:62,110` (retry each tick, 24 hours); wire parsed at `request-card.ts:316-360`                                                                                                                |
| 6   | D1 accepts a view with INSTEAD OF triggers               | **not proven.** Prod has 2 triggers and 0 views (`SELECT type,name FROM sqlite_master WHERE type IN ('view','trigger')`). First act of PR 3: run the migration on `ss-console-db-staging` and insert through the view |
| 7   | Restore point exists                                     | `wrangler d1 time-travel info ss-console-db` returned a bookmark. Retention length not read                                                                                                                           |
| 8   | Invoice type is not in Stripe                            | `src/lib/stripe/client.test.ts:178-179`                                                                                                                                                                               |
| 9   | Step 3's names                                           | `operator/contracts/client-settings-names.yaml` version 2 on this branch (not on main): `permissions`, `per_task_cap_usd`, `work_memory_mb`, `administrator`                                                          |
| 10  | No peer has started this                                 | `git grep -E "work_kind                                                                                                                                                                                               | tasks_queued | tasks_running" origin/main -- docs/plans operator/contracts src` = nothing |
| 11  | `DROP COLUMN` works on a column carrying its own CHECK   | SQLite rule as I recall it, not run. PR 5 rebuilds `operator_request_cards` anyway; the `fleet_status` columns have no CHECK                                                                                          |

## Examples

1. **Old Worker, new schema, card arrives.** PR 2's migration has run, deploy is still building. A seat posts a `job_done` drafting card. Old `recordCard` fills `job_lane='drafting'`, `job_state='delivered'`; `work_kind` is NULL. `lanes` reads `COALESCE(work_kind, job_lane)` and counts it. PR 5's catch-up fills it before the rebuild.
2. **Administrator lowers a routine during PR 3's window.** Old Worker changes the seat, then `INSERT INTO operator_entitlement_changes`. The view's trigger writes the row into `operator_permission_changes`; the activity feed (new or old Worker) shows it.
3. **A paused seat.** `brokery` has not sent a heartbeat for weeks; its `jobs_running` is NULL. The fill copies NULL to `tasks_running`. `fleet status` shows `?` before and after.
4. **A seat on last month's image** sends `jobs_running: 0, jobs_queued: 1` and no `selftest`. The parser reads the same wire names; the upsert writes `tasks_running=0, tasks_queued=1` (and the old pair until PR 5).
5. **A turn that queued nothing.** A `replied` card: `jobs_queued=''`. After fill `tasks_queued=''`, not NULL, and `request-cards` still prints "queued none", not "queued ?".
6. **An onboarding invoice** (type `implementation`). After PR 1 the label table knows both words; after PR 4 the row says `onboarding`; the portal title was "Onboarding" throughout, and the design-preview detail page stops saying "Implementation invoice".
7. **A new online buyer after PR 5.** Checkout webhook inserts into `operator_onboarding_intake`; Stripe metadata still says `product_slug=hosted-agent`, the subscription row still says `hosted-agent`, and routing works, because that value was left for the later PR.
