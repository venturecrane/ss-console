# Manual rollback migrations

Files in this directory are **NOT auto-applied** by `wrangler d1 migrations apply`. Wrangler scans only the top-level `migrations/` directory; subdirectories are excluded.

## When to invoke

Only when reversing a specific schema change in production after the corresponding up migration has caused a verified regression. Coordinated with Captain.

## How to invoke

    npx wrangler d1 execute ss-console-db --remote \
      --file migrations/rollbacks/<file>.sql

For local D1 (testing):

    npx wrangler d1 execute ss-console-db --local \
      --file migrations/rollbacks/<file>.sql

## Per-file safety notes

- `0033_add_prospect_role_down.sql` — restores the original narrow `users.role CHECK (role IN ('admin', 'client'))`. The INSERT into `users_old` will fail if any `users.role = 'prospect'` rows exist (intentional safeguard). Cleanup or migrate prospect rows to `'client'` before invoking.
- `0155_request_card_handed_down.sql`: narrows `operator_request_cards.kind` back to the 0145 kinds and drops every `handed`, `handed_done` and `handed_waiting` row (their emails were already sent; the rows are only the send ledger). Roll the overlay back first: a seat that still posts handed cards gets a 500 on every one.
- `0152_enrollment_guessing_condition_down.sql`: narrows the `fleet_alert_state` CHECK back to the 0140 vocabulary and drops any `enrollment_guessing` rows. Roll the fleet-alerts Worker back first: a deployed Worker that still emits it pages on every tick with nothing recorded.
- `0151_fleet_status_sender_enrollment_down.sql`: drops `fleet_status.sender_enrollment_json`. Roll the web Worker and the fleet-alerts Worker back first (and 0152): the heartbeat upsert and the worker's SELECT both name the column. Seats keep enrolling and auditing; only the console's copy is lost.
- `0150_fleet_releases_volume_epoch_down.sql`: drops `fleet_releases.volume_epoch`. Roll the code back first: `fleet build` inserts the column. Every release then reads as epoch 1, so a release built on epoch 2 loses its guard against a rollback onto an older layout: put holds on the seats before running it.
- `0149_fleet_status_firm_inputs_down.sql`: drops `fleet_status.firm_inputs_json`. Roll the web Worker back first (its heartbeat upsert names the column). Seats keep adopting firm inputs and writing their state file; only the console's copy is lost.
- `0148_fleet_releases_merged_at_down.sql`: drops `fleet_releases.merged_at`. Roll the code back first: `fleet build` inserts the column and the admin Fleet page selects it. The merge times recorded so far are lost; the rollouts are untouched.
- `0144_fleet_bundle_releases_down.sql`: narrows `fleet_releases.kind` back to `('image', 'skills')`, drops `artifact_name` / `artifact_version` and `fleet_status.bundles_json`, and deletes every `bundle` release row with its `fleet_rollouts` rows (export them first). Roll the web Worker back first (its heartbeat upsert names `bundles_json`) and stop CI's publish-bundle job and the controller's bundle step. Seats keep their pointers and installed bundles.
- `0142_request_card_casefile_lane_down.sql`: narrows `operator_request_cards.job_lane` back to the 0141 lanes and drops every `casefile` row (their emails were already sent; the rows are only the send ledger). Roll the overlay's casefile lane back first: a seat that still posts casefile cards gets a 500 on every one.
- `0140_spec_unverified_condition_down.sql`: narrows the `fleet_alert_state` CHECK back to the 0138 vocabulary and drops any `spec_unverified` rows. Roll the fleet-alerts Worker back first: a deployed Worker that still emits it pages on every tick with nothing recorded.
- `0139_fleet_status_spec_down.sql`: drops `fleet_status.spec_json`. Roll the web Worker and the fleet-alerts Worker back first: the heartbeat upsert and the worker's SELECT both name the column. The seats keep their state files.
- `0138_selftest_failing_condition_down.sql`: narrows the `fleet_alert_state` CHECK back to the 0135 vocabulary and drops any `selftest_failing` rows. Roll the fleet-alerts Worker back first: a deployed Worker that still emits it pages on every tick with nothing recorded.
- `0137_fleet_status_selftest_down.sql`: drops `fleet_status.selftest_json`. Roll the web Worker and the fleet-alerts Worker back first: the heartbeat upsert and the worker's SELECT both name the column. The seats keep their results files.
- `0161_request_card_task_kinds_down.sql`: narrows `operator_request_cards.kind` back to the 0155 kinds. A row stored as `task_done` or `task_for_workspace` goes back to its old kind and key; where the same event is already stored under the old key, that row stands. The console of 0161 writes neither kind, so its code can stay; put a later console that does write them back first, or it answers 500 to those cards.
- `0160_online_product_slug_down.sql`: stores an Operator bought online as `hosted-agent` again. Needed only to put back a web Worker from before the code read both values; put it back first, then run this at once. Run it before 0159's.
- `0159_product_definition_drop_old_names_down.sql`: adds the old columns back on `operator_request_cards` and `fleet_status`, filled from the new ones, recreates the views `operator_entitlement_changes` and `hosted_agent_intake`, and adds `customer_configs.voice_library_json` back empty. Run it BEFORE putting the web Worker back, the reverse of its neighbours: an older Worker writes the old columns, and the current one works with or without them. Run it before 0158's.
- `0158_product_definition_tables_down.sql`: gives `operator_entitlement_changes` and `hosted_agent_intake` their names, columns and indexes back with every row, leaves a view under each new name, and recreates the empty `operator_runtime_summary`. Put the web Worker back first. The operator tools from after 0158 keep working through the views.
- `0157_product_definition_catchup_down.sql`: turns the invoice type `onboarding` back to `implementation`, including invoices issued as `onboarding`, which it cannot tell apart; the code reads both words as one type. The column catch-up has nothing to undo.
- `0156_product_definition_columns_down.sql`: drops the seven new columns on `operator_request_cards` and `fleet_status` and recreates the empty `promotion_card_dismissals` table. Put the web Worker back first: the later one writes the new columns, so without them it refuses every request card and heartbeat. No data is lost; the old columns hold the same values.
- `0135_drift_conditions_down.sql`: narrows the `fleet_alert_state` CHECK back to the 0133 vocabulary and drops any `image_drift`, `image_unknown`, `config_drift` or `skills_drift` rows. Roll the fleet-alerts Worker back first: a deployed Worker that still emits them pages on every tick with nothing recorded.
- `0131_audit_write_failure_reasons_down.sql` — drops `fleet_status.audit_write_failure_reasons_json`. Roll the web Worker back first: its heartbeat upsert names the column and fails on its absence. The seat-side reasons file is unaffected.
- `0130_customer_configs_schedule_changed_at_down.sql` — drops `customer_configs.schedule_changed_at`. Roll the code back first: the customer.yaml projection SQL and work-health both name the column.
- `0129_fleet_release_system_down.sql` — drops `fleet_releases`, `fleet_rollouts`, `fleet_holds`, `fleet_lease` and the six fleet-release columns on `fleet_status`. Roll the web Worker back first: its heartbeat upsert names those columns and fails on their absence. Release and rollout history is lost; export it first.
- `0128_drop_couples_onboarding_down.sql` — recreates the empty couples onboarding tables and the three `hosted_agent_intake` columns that 0128 dropped (the schema exactly as 0127 created it). Rows are not restored. Only for rolling the code back to a commit before 0128.
- `0127_couples_onboarding_down.sql` — drops the couples onboarding tables and the three `hosted_agent_intake` columns. Destroys recorded consents, Telegram bindings and joint confirmations; export them first (queries in the file header).
- `0126_operator_service_per_seat_down.sql` — recreates the one-operator-service-per-entity unique index and drops `services.label`. The index creation fails if any entity holds two operator services (intentional safeguard). Merge each such entity onto one service first; the file header gives the query and the steps.
- `0110_invoices_implementation_type_down.sql` — restores the original `invoices.type CHECK` (five consulting/retainer types). The INSERT into `invoices_old` will fail if any `invoices.type = 'implementation'` rows exist (intentional safeguard). Void or reclassify those rows before invoking. Runs the same invoice_line_items FK ceremony as the up migration.

## Why down migrations live here, not next to up migrations

If a `*_down.sql` file lives in `migrations/`, wrangler will auto-apply it right after the corresponding `*_up.sql`, instantly reverting it. The original migration 0033 had this exact bug: its companion `0033_add_prospect_role_down.sql` would have run sequentially after a successful up, leaving the prod schema unchanged. This directory exists to prevent that class of bug.
