# Cost Telemetry: what is collected, where it lands, how it is read

**Status:** current, checked against the code 2026-12-15.

**Spec for issues #804 (collection) and #884 (rollup).** How SMD's own spend per seat is collected and read, so the cost of serving a client can be set against what the client pays. The monthly rollup spec, [cost-attribution-rollup.md](cost-attribution-rollup.md), is merged into this page.

The first version of this spec planned a per-customer D1 for these tables, a 60-second buffer wrapping every model call, and nightly pulls from Fly, D1, R2, Vectorize, AgentMail, LawPay, DocuSign and CourtListener. Only the Anthropic usage pull was built. [ADR 0062](../../adr/0062-operator-cost-plane.md) moved the tables to the central console database.

## Storage

The central `ss-console-db`, migration `migrations/0083_central_cost_telemetry.sql`:

- `cost_telemetry`, keyed `(customer_slug, date, driver)`, with `amount_cents`, `units`, `unit_type` and `updated_at`. `date` is a UTC day.
- `captain_time_events`, one row per logged block of Captain time, with `customer_slug`, `activity`, `minutes` and `amount_cents` at $200 an hour. Nothing in this repo writes it; the logging command was planned for the `crane` CLI.
- `customer_configs.anthropic_workspace_id`, the authored link from an Anthropic workspace to a seat.

Reserved slugs: `_org` holds the org-wide totals as a cross-check against the invoice, under drivers `anthropic.org_total.input_tokens` and `anthropic.org_total.output_tokens`; `_unmapped` holds usage from a workspace no seat claims. Cost rows are SMD's spend, not client content, so they sit outside the per-seat boundary under ADR 0009's billing carve-out.

## Collection

`workers/cost-telemetry` (`ss-cost-telemetry`), cron `0 2 * * *` UTC. It pulls the previous day's usage from the Anthropic Admin usage-report API, grouped by workspace and model, prices it (`workers/cost-telemetry/src/pricing.ts`), and writes per seat `claude_api_input_tokens` and `claude_api_output_tokens`, plus the two `_org` rows. Writes replace the day's value, so a re-run is safe. Without `ANTHROPIC_ADMIN_KEY` it logs one error and exits. A manual run is the Worker's fetch handler, behind `COST_INGEST_BEARER` when set. Setup: [cost-telemetry-enable.md](../../runbooks/operator/cost-telemetry-enable.md).

No other driver is collected. The dashboard's category map still names `fly_machine_minutes`, `d1_*`, `r2_*`, `vectorize_*`, `agentmail_*` and `captain_time`; with no rows they show zero.

Job spend on the seat is a separate path: the job runner prices each run from `operator/adapter/cost_telemetry/anthropic_pricing.json` and enforces its own caps (`operator/runners/jobs/jobs/budget.py`). The seat's cost hard stop is `shared/cost_breaker.py` (hard stop at 200% of `safety.sticky_stop.cost_cap_daily_cents`). Neither reads `cost_telemetry`.

## Reading it

- **The rollup** is `src/lib/admin/cost-query.ts`: it lists seats from `customer_configs`, reads a seat's rows, sums non-negative `amount_cents` per day and per category (`categoryForDriver`; unknown drivers fall to `other` with their raw name kept), and computes the COGS/MRR ratio against the seat's recurring price from the `services` table. The ratio is shown, not alerted: 0.30 to 0.40 is "watch" and above 0.40 is "kill" (`cogsRatio`). Nothing writes `COGS_RATIO_HIGH`.
- **The dashboard** is `admin.smd.services/admin/operator/costs` and `/admin/operator/costs/<customer_slug>`, with a CSV export (`rowsToCsv`).
- **Anomalies:** `workers/cost-anomaly` (`ss-cost-anomaly`), cron `0 3 * * *` UTC, compares each seat's latest day with its seven-day average (`src/lib/admin/cost-anomaly.ts`, default threshold 150%), records breaches in `cost_anomaly_alerts` (migration `0041`) with the top driver, and emails one digest. Fewer than seven prior days means no alert.

`operator/adapter/cost_rollup.py` is the first, Python form of the rollup. It expects the per-customer D1 that was never built, and nothing calls it outside its tests.
