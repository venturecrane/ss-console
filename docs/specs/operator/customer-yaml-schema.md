# customer.yaml: the schema

**Status:** current, checked against the code 2026-12-15.

One seat's configuration is one file, `operator/customers/<slug>/customer.yaml`, edited by pull request. It never holds a literal secret. How the file reaches a seat (the one R2 writer, the signed seat spec, the D1 projection `customer_configs`, the nightly reconcilers, live apply and what waits for a release) is [ADR 0094](../../adr/0094-customer-configuration-as-built.md); this page does not restate it.

## Where the truth is

This page gives the shape and the rules worth knowing before you author a block. When it and the code disagree, the code wins:

- **Field rules:** the admin portal's validator, `src/lib/operator/customer-yaml/` (`validate()` in `validator.ts`, one `sections-*.ts` file per block, enums and error codes in `types.ts`). Run it with `scripts/validate-customer-yaml.ts`.
- **The on-seat validator:** `operator/hermes-smd-overlay/bootstrap/validate.py`, run at boot and before every live apply. `tests/customer-yaml-parity-contract.test.ts` and `operator/hermes-smd-overlay/tests/contract/test_validator_parity_contract.py` hold the two in agreement over one fixture set (`src/lib/operator/customer-yaml/__contract__/`).
- **Every block, and what reads it:** `operator/contracts/customer-yaml-blocks.yaml`. Each top-level and persona-level block is listed there as `implemented` (with the code that turns it into behavior) or `inert` (validated, read by nothing, with the reason). A block no seat may author without its capability names that capability as `owner` (ADR 0100). `operator/bin/tests/test_customer_yaml_block_conformance.py` fails CI on an authored block the registry does not list.
- **Worked examples:** `operator/customers/_template/presets/` (`pi-law-firm`, `self-serve`, `couples`) and the live seats under `operator/customers/`.

## The core shape

Only the blocks most work touches. The registry above lists the rest (`seat`, `output_classes`, `self_initiation`, `firm_identity`, `telegram`, `record_stores`, `mcp_connector`, `authority`, `relationship`, the firm filing blocks and others).

```yaml
schema_version: 1 # REQUIRED; only 1 is accepted

# ---- identity (REQUIRED) ----
customer_id: <slug> # ^[a-z0-9][a-z0-9-]{0,31}$; matches the directory name
customer_name: <string>
vertical: <enum> # ACCEPTED_VERTICALS in types.ts (law-firm, marketing-agency, mixed, ...)
practice_areas: <list<string>> # required when vertical=law-firm; read by nothing at runtime
fly_region: <string> # Fly region slug

# ---- runtime (REQUIRED) ----
model: <string> # model ID for the seat's turns
escalation_model: <string> # OPTIONAL; the delegate_task model (ADR 0049)
# hermes_ref is retired and refused (RetiredField). Every seat runs the shared image.
machine:
  size: <string> # Fly size; shared-cpu-2x or larger (a one-CPU size is refused)
  memory_mb: <int> # 2048 to 8192

google_auth: # OPTIONAL; Google Workspace through the workspace broker (ADR 0045)
  mode: <enum> # user_oauth | dwd
  subject: <email> # REQUIRED when mode=dwd
  scopes: <list<string>> # REQUIRED non-empty when mode=dwd

# ---- people with portal access (REQUIRED) ----
users:
  - email: <string>
    role: <enum> # administrator (older spelling: principal) | staff (see dashboard-roles.md)
    full_name: <string>
    voice_profile_id: <slug> # OPTIONAL; still validated (unique slug), read by nothing since the voice transform was removed 2026-11-07

# ---- personas (REQUIRED; at least one with status: active) ----
personas:
  - slug: <slug> # unique within the file
    status: <enum> # active | archived
    name: <string>
    title: <string> # OPTIONAL
    tone: <list<string>>
    pronouns: <enum> # OPTIONAL; they/them | he/him | she/her
    signature_html: <string> # OPTIONAL
    avatar_url: <string> # OPTIONAL
    send_as: # OPTIONAL
      send_identity: { provider: <agentmail|msgraph>, address: <email> }
      # agentmail_identity: <address> is the older form, still accepted; author one, never both
    entitlements: # ADR 0056; replaces the retired trust_ceiling
      exposure: # per action class: autonomous | confirm | draft_for_review | refused; internal_write: autonomous | refused (an older draft_for_review is read as autonomous)
        internal_write: autonomous
        external_send: draft_for_review
      exposure_ceiling: {} # OPTIONAL; the bound the portal's permission control may raise to
    skills:
      - name: <skill-slug>
        initiation: { manual: <bool>, scheduled: <bool>, webhook: <bool> } # REQUIRED
        enabled: <bool> # OPTIONAL; default true
        version: <string> # OPTIONAL
        cost_estimate: {
            tokens_in_per_run,
            tokens_out_per_run,
            tool_calls_per_run,
            runs_per_day_typical,
          } # OPTIONAL
        scope: <list<string>> # OPTIONAL
        settings: { <key>: <scalar> } # OPTIONAL; flat scalars only (ADR 0075). recipients: roster is the one value of recipients
    skills_disabled: <list<string>> # OPTIONAL
    bundles: [] # OPTIONAL; see below
    cron: [] # OPTIONAL; see below
    voice_overrides: <object|null> # OPTIONAL; free-form, validated as an object
    escalation_overrides: <object|null> # OPTIONAL
    channel_bindings: # OPTIONAL
      - integration: <string>
        channels: <list<string>>

# ---- connectors (REQUIRED map; keys from the capability union) ----
connectors:
  <CapabilityName>: # CapabilityName in src/lib/operator/capabilities/types.ts
    adapter: <slug>
    backend: <string> # mcp:<server> | build:<wrapper> | synthetic:<fixture> | native:<provider>
    enabled: <bool> # OPTIONAL; default true
    scopes: <list<string>> # OPTIONAL
    token_ref: <string> # OPTIONAL; see Secret exclusion
    webhook_url: <string> # OPTIONAL; see Webhook gateway

# ---- scope (REQUIRED) ----
scope:
  email_folders_visible: <list<string>>
  email_folders_blind: <list<string>>
  email_keyword_blocks: <list<string>>
  domain_blocks: <list<string>>
  matter_blocks: <list<string>> # OPTIONAL
  inbound_allow_from: <list<string>> # OPTIONAL; the ADR 0055 roster, exact addresses or @domain
  #   grants whose mail the Operator may answer. Empty or absent: drafts only.
  admins: <list<email>> # OPTIONAL; the Operator-admin list (ADR 0085), the role the signed
  #   agreements call Named Administrator. Person addresses only; an @domain or a duplicate
  #   is refused. Empty or absent: nobody can instruct the Operator as an admin. Changed by PR.
  # Also validated here: outbound_roster, staff_send_as (ADR 0089), note_recipients,
  # device_senders, ops_reply_from. Rules in sections-scope.ts and its imports.

escalation: # REQUIRED
  red_flag_recipients: <list<email>> # at least one
  failure_recipients: <list<email>> # at least one
  acknowledgement_window_minutes: <int> # OPTIONAL
  case_alert_routing: { mode: central | matter_staff, fallback_recipients: [] } # OPTIONAL

business_hours: # OPTIONAL
  timezone: <IANA tz> # the one field that acts: it sets HERMES_TIMEZONE, so cron runs in it. Unauthored is UTC.
  days: <list<string>> # validated, not used
  start: <HH:MM> # validated, not used
  end: <HH:MM> # validated, not used

memory: # REQUIRED; isolation invariants (ADR 0009)
  d1_namespace: <slug> # MUST equal customer_id
  r2_vault_path: <string> # MUST equal "vaults/{customer_id}/"
  vectorize_index: <slug> # MUST equal "hermes-{customer_id}-vault"
  peer_memory_enabled: <bool> # OPTIONAL
  retention: # OPTIONAL
    audit_log_days: <int> # read by decommission (resolve_audit_log_days in operator/bin/lib/decommission.py); see audit-retention.md
    # matters_days, documents_days, recipients_days, voice_samples_days, drafts_days:
    # validated as positive integers, read by nothing (the retention runner was removed, #1355)
```

Validated, but no seat authors them and nothing on a seat reads them: `logging` (`level`, `ship_to`), `pause` (`active`, `reason`; the portal pause goes through the seat's `/sticky-stop/set`, ADR 0094 section 8), and `observability` (`sentry.enabled`, `health.period_seconds`, `health.grace_minutes`; the seat reads `SENTRY_DSN` and `HEARTBEAT_PERIOD_SECONDS` from its environment, and the console's freshness check hardcodes 60 seconds and 5 minutes in `src/lib/admin/fleet-status.ts`). `compliance_enabled` (default false) is read by the portal only, to show the Compliance view (`src/lib/portal/operator/compliance.ts`). `voice_library` and `voice_cohorts` were retired 2026-11-07 (ADR 0083 decision 6) and both validators refuse them.

## Capability binding

The `connectors:` keys are the closed union `CapabilityName` in [`src/lib/operator/capabilities/types.ts`](../../../src/lib/operator/capabilities/types.ts). A key outside it is refused (`UnknownCapability`). Adding a capability takes an ADR and a change to that union. That file is the whole capability layer now: the typed TypeScript adapters and their conformance harness were removed 2026-09-10 because nothing ran them. What a seat runs is the connector platform (ADR 0053, `operator/connectors/`), launched on a seat whose `connectors:` binds it.

`adapter:` is an SMD slug and is opaque to the schema. A few connector fields belong to one backend and are checked in `sections-connectors.ts` and `sections-connector-marketing.ts` (for example `matter_resolution_mode`, valid only on `mcp:smokeball`, and the Email `msgraph_auth` block, ADR 0078).

### `WebSearch` — the shared web-search connector ([ADR 0070](../../adr/0070-web-search-shared-connector-divergent-defaults.md))

`WebSearch` is a connector-only capability with no adapter code of ours. It exists so the `connectors:` map can bind a web-search backend under the same secret machinery every other connector uses.

```yaml
connectors:
  WebSearch:
    adapter: brave
    backend: 'native:brave-free' # Hermes' native web provider (bundled), NOT an MCP server.
    #                              A sensitive/legal seat uses a paid/customer-owned Brave tier;
    #                              other native providers (tavily/exa/firecrawl) are drop-in.
    enabled: true
```

- **Altitude is search only.** The driven/cloud browser is explicitly out of scope (ADR 0070): it is the heaviest resource cost and the largest prompt-injection surface; reserved for a future Operator-tier authored capability. (`native:brave-free` is search only. Page fetch is the separate `WebExtract` capability, a `native:<provider>` backend such as `native:firecrawl`, emitted as `web.extract_backend` only when the provider's key is present at boot.)
- **The one deliberate default divergence (ADR 0035 — no imposed defaults):**
  - **Preset for an Operator bought online:** `enabled: true` in `_template/presets/self-serve` — research is the marketed product.
  - **Law-firm preset:** left **unauthored** in `_template/presets/pi-law-firm` — the web is incidental and lower-trust in regulated verticals, so it is authored per engagement.
- **Cost** is SMD-absorbed on Brave's **free** tier for an Operator bought online ($0, no runaway spend — it rate-limits at quota, never bills) + a per-seat fair-use cap (`safety.sticky_stop.web_search_daily_cap`, below). Not BYO — it must not add a second signup for the unwilling-to-operate buyer. Sensitive seats use a paid or customer-owned Brave key (one party in the query path).
- **Runtime.** Web search is **native**: the overlay's `translate.py::_materialize_web_search` resolves `native:<provider>` to config `web.search_backend`, and Hermes' bundled provider registers the native `web_search` tool (classified READ) — no MCP server. The provider reads its key (e.g. `BRAVE_SEARCH_API_KEY`) directly. Confirm Brave's data-processing/retention terms before authoring `WebSearch` for an Operator legal seat. (The first ADR 0070 cut wrapped Brave in `mcp:brave`; that redundant layer was retired 2026-07-08.)

## Secret exclusion

`customer.yaml` is committed to a public repo. A secret committed here stays in git history.

Both validators run a secret scan over the raw text before the structural parse, so a malformed file with a secret in it still fails closed. The patterns live in `src/lib/operator/customer-yaml/secret-detector.ts` and its overlay twin `bootstrap/secret_scan.py`:

- **Provider-shaped keys, anywhere:** Stripe-style `sk_/pk_/rk_live|test_`, JWTs, AWS `AKIA` key IDs, GitHub `gh?_` tokens, OpenAI `sk-` and `sk-proj-` keys, Slack `xox?-` tokens, Google `GOCSPX-` client secrets.
- **Shape heuristics:** 40+ hex characters, base64-shaped strings over 80 characters, and strings of 32+ characters with Shannon entropy of at least 4.5 bits per character. These skip the allowlisted paths in `SHAPE_HEURISTIC_ALLOWLIST_PATHS` (display names, signatures, avatar URLs, send addresses, user emails and names, escalation recipients, Clerk subjects, the Email `msgraph_auth` block, `connectors.*.token_ref`). Allowlisted paths are still checked for provider-shaped keys.
- **Banned field names:** any key containing `password`, `passwd`, `secret`, `api_key`, `apikey`, `access_token`, `refresh_token`, `private_key`, `bearer` or `auth_token` is refused, whatever its value. `token_ref` and `secret_ref` are the two exempt reference fields.

Errors name the path and the pattern category and never echo the matched text.

**The reference fields.** A connector may carry `token_ref`, which must start with `infisical:` and have at least three path segments after it (`infisical:/operator/<slug>/<purpose>`). The validator checks only its shape: no code on the provisioning path reads `token_ref` or resolves it into a secret (2026-12-15). OAuth tokens a seat uses live on its Fly volume ([ADR 0010](../../adr/0010-per-customer-oauth-token-storage.md), [oauth-lifecycle.md](oauth-lifecycle.md)). The marketing connectors and the Email `msgraph_auth` block name a Fly secret instead, as `fly-secret:<ENV_NAME>`, which provisioning stages.

## Skill bundles (ADR 0021 Stream D)

**Added by [ADR 0021](../../adr/0021-leverage-hermes-native-primitives.md).** Hermes ships skill bundles natively: `~/.hermes/skill-bundles/<slug>.yaml` files that load multiple skills under a single slash command. The customer.yaml `personas[].bundles[]` block declares the bundles this persona ships with; the overlay's `bootstrap/translate.py` (`_write_persona_bundles`) writes each entry as the profile's bundle YAML at boot.

```yaml
personas:
  - slug: marcus
    # ... other persona fields ...
    bundles:
      - slug: inbox-sweep
        description: 'Triage inbox + draft replies in one pass'
        skills:
          - inbox-triage
          - status-report-assembler
        instruction: 'Optional shared context prepended to every bundled skill invocation'
```

Validation rules:

- `bundles` is OPTIONAL; default is `[]`.
- `slug` matches `SLUG_PATTERN` (`^[a-z0-9][a-z0-9-]{0,31}$`) and is unique within this persona's `bundles[]`.
- `description` REQUIRED, max 200 chars.
- `skills` REQUIRED, non-empty list of strings. Each entry MUST reference an enabled skill on the same persona — bundles cannot reference skills the persona doesn't ship with.
- `instruction` OPTIONAL — shared context prepended to every bundled skill invocation (Hermes' bundle `instruction:` field).

## Per-skill cron schedules with no-agent pre-run (ADR 0021 Stream B)

**Added by [ADR 0021](../../adr/0021-leverage-hermes-native-primitives.md).** Hermes' cron-skill attachment supports a pre-run script that emits `{"wakeAgent": false}` to skip LLM inference when nothing changed. The customer.yaml `personas[].cron[]` block declares the schedule for each cron-attached skill plus whether a pre-run script gates wake-up.

```yaml
personas:
  - slug: marcus
    cron:
      - skill: deadline-miss-escalator
        schedule: '0 7 * * *' # daily 0700 in Hermes' configured timezone
        pre_run: pre_run.py # path relative to the skill directory
        wake_policy: pre_run_decides
      - skill: status-report-assembler
        schedule: 'every 1d'
        wake_policy: always
```

Validation rules:

- `cron` is OPTIONAL; default is `[]`.
- `skill` REQUIRED; MUST reference an enabled skill on this persona.
- `schedule` REQUIRED; one of:
  - cron expression (5 space-separated fields, e.g. `0 9 * * *`)
  - interval (`every 30m`, `every 2h`, `every 1d`)
  - relative delay (`30m`, `2h`, `1d`)
  - ISO 8601 timestamp (`2026-03-15T09:00:00`)
- `wake_policy` REQUIRED; one of `always` or `pre_run_decides`.
- `pre_run` REQUIRED iff `wake_policy: pre_run_decides`; MUST be absent or null iff `wake_policy: always`.

**Audit trail.** A `pre_run` script that keeps the agent asleep records the suppressed wake through the broker verb `suppressed_wake_append` (see `shared/audit_client.py` in the overlay) before it prints `{"wakeAgent": false}`, and wakes the agent if that write fails, so a suppression is never silent. Cron entries are materialized by `bootstrap/cron_materialize.py` as Hermes-native cron jobs (ADR 0047).

## Webhook gateway (ADR 0021 Stream E)

**Added by [ADR 0021](../../adr/0021-leverage-hermes-native-primitives.md).** Inbound vendor webhook events (Filevine matter-created, Clio activity-logged, etc.) route to skill invocations via the overlay's `hermes-smd-webhook-router` plugin (`pre_gateway_dispatch` hook). Two schema additions wire this up:

1. **`connectors[].webhook_url`** — the URL the vendor pushes events to. Pattern is `https://hermes-{customer_id}.fly.dev/webhooks/{capability_slug}`; the validator enforces that `{customer_id}` matches the document's `customer_id` (cross-customer leakage vector if it ever doesn't, ADR 0009).

2. **`webhook_triggers[]`** — top-level array mapping inbound payloads to (persona, skill). Each entry: `{ source, event_type, skill, persona }`. `source` MUST match an adapter on a connector that carries inbound — either `webhook_url` configured (vendor push, Stream E) or a poll-driven inbound adapter (`msgraph`, whose delta poller stamps events into the same gate→router path per [ADR 0078](../../adr/0078-client-custody-email-channel.md) / [email-channel-seam](email-channel-seam.md) D1, so there is deliberately no webhook endpoint to pair against). `persona`/`skill` MUST reference real declarations.

```yaml
connectors:
  PracticeManagement:
    adapter: filevine
    backend: build:filevine
    webhook_url: 'https://hermes-smith-pi-firm.fly.dev/webhooks/practice_management'

webhook_triggers:
  - source: filevine
    event_type: matter.created
    skill: inbox-triage
    persona: marcus
  - source: filevine
    event_type: document.added
    skill: document-receipt-logger
    persona: marcus
```

Validation rules:

- `connectors[].webhook_url` is OPTIONAL; default is null (pull-only connector).
- `webhook_triggers` is OPTIONAL; default is `[]`.
- A trigger whose `source` has no inbound-carrying connector (a `webhook_url`, or the poll-driven `msgraph` adapter) is rejected (`UnknownWebhookSource`).
- `event_type` is opaque to the validator; the source vendor defines the value (e.g. `matter.created`, `document.added`, `payment.received`). Must be a non-empty string.
- `webhook_triggers[].throttle` is OPTIONAL (#1781): `{ cooldown_minutes: <non-negative integer> }`. The overlay gate parks any delivery for a (source, event_type, matter) already inside an open cooldown window (202 + `WEBHOOK_SUPPRESSED`, reason `trigger-cooldown:<matter>`) — the deterministic break for write-then-echo loops (the seat's own `create_memo` echoing back as `matter.updated`). Unauthored = the gate's platform default (30 min, an integrity control); `cooldown_minutes: 0` disables for that trigger. Malformed blocks are rejected at authoring/provision time in BOTH validators (parity-pinned): the runtime resolver falls back to the platform default on malformed input, so a silently-accepted typo would silently replace the authored intent.
- `webhook_triggers[].exclude` is OPTIONAL: matters and actors whose deliveries the gate acknowledges and does not forward (`shared/gate_trigger_exclusions.py` in the overlay).

## Safety — cost breaker (ADR 0062)

**Added by [ADR 0062](../../adr/0062-operator-cost-plane.md) (ss-console #1661).** Optional block, and neither validator checks it; these are integrity controls protecting SMD's own spend (ADR 0035 posture: unauthored means the platform default applies, never fail-open). Live-read from the volume per use (ADR 0044 read-fresh posture), so an authored change applies without a restart.

```yaml
safety: # OPTIONAL
  sticky_stop: # OPTIONAL
    cost_cap_daily_cents: <int> # default 5000 ($50/day)
    learning_share_pct: <int> # default 10; percent of the cap above, 0 to 50
    inbound_daily_cap: <int> # default 200
    web_search_daily_cap: <int> # default 200; per-seat WebSearch fair-use ceiling (ADR 0070)
```

Field rules:

- `sticky_stop.cost_cap_daily_cents` is the base of the Machine-wide daily spend breaker, fed by the per-turn cost estimate. At 200% of it the seat goes to hard stop: the webhook gate parks inbound. There is no warn or soft-stop level since 2026-09-02 (`core/enforcer/pause.py`). Must be a positive integer; a malformed value falls back to the platform default with a logged warning (`shared/cost_breaker.py`).
- `sticky_stop.learning_share_pct` is the part of `cost_cap_daily_cents` the seat may use in a day on what it reads after its replies, to keep what a person said that should last (`shared/cost_breaker.py`, `learning`). It raises no limit: it is spent inside the cap. Learning waits for the next UTC day once its share is used, or once the seat has used half the cap on anything, and its charge never takes the seat to hard stop. A whole number from 0 (no learning) to 50; anything else falls back to the default with a logged warning.
- `sticky_stop.inbound_daily_cap` is the maximum verified vendor-webhook deliveries routed to the agent per UTC day. Overflow is acknowledged (202), audited (`INVARIANT_VIOLATION` with `gate_inbound_park` metadata), and NOT routed — never a silent drop. Same positive-integer/fallback rule.
- `sticky_stop.web_search_daily_cap` ([ADR 0070](../../adr/0070-web-search-shared-connector-divergent-defaults.md)) is the per-seat fair-use ceiling on `WebSearch` (`native:brave-free`) calls per UTC day. On the free Brave tier of an Operator bought online this is a courtesy bound (Brave's own free quota is the hard stop: there is no spend to run away, so "your only bill is Anthropic" holds by construction). Authored where `WebSearch` is enabled (`_template/presets/self-serve`). **Not enforced:** neither validator checks the field and no code on the seat reads it (2026-12-15). The only bound on search volume is the cost breaker (`cost_cap_daily_cents`), because every search rides a model turn.
- The 200% hard-stop percentage is platform semantics, not customer-authorable. Recovery from a hard stop is Captain `clear()` (audited `AGENT_RESUMED`), never automatic.
- Materialization is runtime live-read (`CustomerConfig.sticky_stop` in the overlay), not a `translate.py` step — see `operator/contracts/customer-yaml-blocks.yaml` (`safety`).

## Send policy — reply-channel rate caps (#2070)

**Added by ss-console #2070** (the sustained-dialogue program; closes the caps half of #2069). Optional block. Governs **only** the `hermes-smd-reply` relay — the autonomous/confirm send path has its own controls and never consults this limiter, so every field here is a _reply_ bound, never a seat-wide one. Live-read from the volume per reply (ADR 0044), so authoring it applies without a restart.

```yaml
send_policy: # OPTIONAL
  reply: # OPTIONAL
    internal_exempt: <bool> # default false
    per_sender_max: <int> # default 3
    per_sender_window_seconds: <number> # default 600
    global_max: <int> # default 20
    global_window_seconds: <number> # default 3600
    backstop_max: <int> # default 0 (disabled)
    backstop_window_seconds: <number> # default 3600
  held_release: # OPTIONAL
    enabled: <bool> # default false
    ttl_seconds: <int> # default 86400
```

Why it exists: the caps were hardcoded platform constants that treated a rostered colleague identically to a stranger, so a sustained email dialogue (an attorney iterating on a draft) went silent at the fourth exchange — held, never released, nobody notified (observed in the 2026-07-30 burst rehearsal).

Field rules:

- `reply.internal_exempt` exempts senders the recipient classifier resolves as **INTERNAL** (`scope.inbound_allow_from`) from the per-sender and global windows. Exempt sends are still counted against — and bounded by — the reply backstop. Classification failures are never internal (fail-closed), so an unclassifiable sender keeps the caps.
- `reply.per_sender_max` / `per_sender_window_seconds` and `reply.global_max` / `global_window_seconds` are the rolling windows applied to CLIENT / VENDOR / OUTSIDE senders (and to everyone when `internal_exempt` is false). Counts must be non-negative integers; windows must be positive numbers.
- `reply.backstop_max` / `backstop_window_seconds` bound the reply channel across **all** sender classes; `0` disables. This is the runaway bound that survives the internal exemption.
- `held_release.enabled` persists rate-held replies and auto-releases them in per-sender FIFO order once the window clears (O2); `ttl_seconds` expires a reply that never gets its window.
- **Whole-block fail-closed:** the on-box resolver (`shared/send_policy.resolve_send_policy`) resolves the ENTIRE block to platform defaults on any fault — including dropping an authored `internal_exempt`. A typo can only ever tighten a seat, never loosen it. This validator surfaces the same faults at authoring time so the silent tightening never happens unnoticed.
- Materialization is runtime live-read (`CustomerConfig.send_policy` → `RateLimiter.check` in the overlay), not a `translate.py` step — see `operator/contracts/customer-yaml-blocks.yaml` (`send_policy`).

## Drafting cost limit

```yaml
drafting_cost_limit: # OPTIONAL; absent is no limit
  per_cycle_usd: 1000 # new drafting waits for the firm's yes at this total
  tell_at_usd: 800 # the firm's administrators are told once; never above per_cycle_usd
  ask_step_usd: 200 # how much more the email at the amount asks for
  work_kinds: [medchron, demand, drafting] # one or more declared kinds of work
  copy_to: [team@smd.services] # OPTIONAL; copied on both emails
```

What a firm has agreed to pay for drafting in one billing cycle. Being built: no seat authors it. The figures above are examples.

- **Every amount is a number above zero.** A quoted figure, a missing one or an empty block is refused by both validators. The reader is `settings_of` in `operator/workspace_broker/drafting_usage.py`; `operator/tests/test_drafting_cost_limit_setting.py` checks that it reads every block they accept.
- **The cycle is the firm's one billing cycle,** `chronology_package_cycle_anchor_day` on the chronology skill's settings, read as every other cycle count on the seat reads it. Both validators refuse the block when that day is missing or not a whole number, or when the skill is off: the calendar month would bill the wrong days. Quote `chronology_package_cycle_effective_from`; the seat cannot read an unquoted date.
- **Turning it on takes two steps.** Publish the block, then restart the gateway once in a quiet moment: the tools that take the firm's yes are chosen when the gateway starts. A changed amount needs only the publish.
- **`limits: mode: proceed` does not lift it.**

## Who the documents are written to

```yaml
document_readers: [tenants, owners, vendor] # OPTIONAL; absent is a law firm's readers
```

The people the client writes to, as short names. A person at the client can say how documents to one of them are to read, and the rule reaches those documents only.

- **Each name is lower case, digits and underscores, once.** An empty list is refused by both validators. A person is shown a name with spaces for its underscores.
- **Absent means** client, adjuster, opposing_counsel, mediator, vendor, internal and court: `READERS` in `operator/hermes-smd-overlay/shared/wording_rules_store.py`. The `pi-law-firm` preset writes the same list out.
- **A changed list needs only the publish** for the rules already kept. The names the Operator is offered when it records a rule are read when the gateway starts, so a new name can be used after its next start. A rule kept for a name that is no longer on it is left out, with a logged reason; every other rule stands.

## Logic in code: the per-seat switches (ADR 0104)

```yaml
logic_in_code:
  printed_source_check: observe # or enforce
  post_record_derivation: observe # or enforce
  fixed_wording: observe # or enforce
  wording_rules: observe # or enforce
  library_setup: observe # or enforce
  library_edit_notice: observe # or enforce
  status_from_events: observe # or enforce
  layout_into_library: observe # or enforce
  paper_revise: observe # or enforce
  library_examples: observe # or enforce
```

Optional. Each switch governs one mechanism that can refuse an act or change what a firm sees. `observe` records exactly what it would have refused, in the mechanism's own audit row, and then behaves as if the mechanism were not there. `enforce` refuses.

- **Absent is `observe`**, at every depth: no block, no key, or a key with no value. A seat authors nothing until a switch is proven.
- **Anything else present is refused at boot** by `bootstrap/validate.py` and in the admin portal by `sections-logic-in-code.ts`, including an unknown key, because a misspelled switch would read as `observe` while the file said `enforce`. A reader that meets such a value anyway (a hand edit on the volume, an unparseable file) enforces.
- **Read fresh on every call** by `logic_in_code.py`, one file in three copies (the Smokeball connector, overlay `shared/`, the broker) because those processes share no virtualenv. `operator/tests/test_logic_in_code_sync.py` pins them byte-identical.
- **Rebuild-class.** The live config applier refuses a diff that touches the block, so a change reaches a seat with a release or re-provision, the same as `matter_resolution_mode`. Never portal-editable.
- **`wording_rules`** is not a refusal: it is whether the drafting and demand tasks put a firm's confirmed wording rules for the document's kind and attorney into what they send the model, and whether the install letter calls such a rule in effect (`shared/wording_rules.py`). `observe` sends the model exactly what it was sent before the switch existed and keeps the letter at "recorded"; the rule's reach is still recorded. With it on, an installed rule store the seat cannot trust holds the task for SMD before anything is paid. The seat's task programs read the connector's copy of `logic_in_code.py`, which their virtualenv installs.
- **`library_setup`** is whether a firm administrator's "set up the document library" (or "refresh" it, or one kind: discovery sets, discovery responses, mediation briefs, memos, deposition outlines), for the firm or for an attorney the firm's drafting inputs list, may be answered with the firm's own best documents of each kind, named by file, and later made into the firm's library file for that kind. `observe` runs the hunt read-only and records its counts on the task; it sends the firm nothing and writes nothing to any library, ledger or vault, and the request gets the reply it gets today. `enforce` sends the firm the candidates and the question, in the words of `operator/workspace_broker/library_setup_wording.py`. A switch the seat cannot read holds the task for SMD: it neither sends nor writes.
- **`library_edit_notice`** is whether a drafted document's reply tells the firm that its own save of its library file was not used. `observe` tells the firm nothing; SMD is paged either way.
- **`status_from_events` is the litigation list's** (`tasks/litigation/`), read once when a task starts and kept for that task, from the connector's copy of the reader in the runner's venv. In `observe` the firm's list is what it was: a read also reports the dated events, and each run records what the derivation would have printed and held under the litigation state dir (`status_shadow/`, `python -m tasks.litigation.statusshadow`). In `enforce` a defendant's status comes from its events.
- **`layout_into_library`** is whether a firm's layout rule is written into its accepted library Word file as a new version, recorded in the library ledger as written by code (`layout_rule:<id>`), and whether the rule's read-back says that a later change the firm makes to the same thing in that file is used from then on (`tasks/drafting/layout_into_library.py`). `observe` records on each drafting task what it would write and writes nothing; the rule is laid onto each document as before, and the read-back is unchanged. A value that cannot be read writes nothing. The order of layout precedence itself (a court rule first, then the later of the firm's rule and the firm's own edit of its file) is not behind this switch: it acts only on a document made in an accepted library file whose current version is the firm's own edit.
- **`paper_revise`** is read by nothing. No seat sets it, and it is accepted only until every seat runs a config without it.
- **`library_examples`** is whether the root-side library writer (`establish_intake/library_accept.py`, and `library_stock.py` through it) accepts an example: one of the firm's own finished documents that a first draft of the same kind and set type follows for its format and voice. A seat on an image from before the example contract reads a ledger holding one as unusable and stops drafting, so it stays off until every seat runs the release that reads it. Only an exact `enforce` turns it on; `observe`, absent or a value that cannot be read refuses the example and writes nothing. A base file is not affected.

## Multi-person seats: `people`, `spaces` and roles (ADR 0090, ADR 0091)

A seat may name the packaged work it does with `seat.role` (ADR 0090): `couples`,
`marketing` or `guide` (`SEAT_ROLES` in `types.ts`), each with a package under
`operator/roles/<role>/`. Absent means no role.

Authoring `people:` turns a seat into space mode (ADR 0091): every turn resolves
to `person:<id>` or `shared`, structurally, and a turn that resolves no space
fails closed. The shape:

```yaml
seat:
  kind: customer
  role: couples # optional

people: # one entry per person
  - id: p1 # [a-z0-9-]+, unique
    name: First Last
    telegram_id: '123456789' # numeric string; '' until bound
    email: a@example.com # lowercased

spaces:
  shared_telegram_chat: '-1001234567890' # negative numeric string; '' until created

telegram:
  enabled: true
  allow_from: ['123456789'] # DMs
  group_allow_from: ['123456789'] # sender gate inside the group
  group_chats: ['-1001234567890'] # chat gate (Hermes allowed_chats)
  group_sessions_per_user: false # the group is one shared conversation

personas:
  - cron:
      - skill: couples-checkin
        schedule: '0 15 * * 1'
        wake_policy: always
        space: person:p1 # or shared; the run space AND the delivery target
```

Cross-field rules (`src/lib/operator/customer-yaml/sections-people.ts`):

- `people` requires `spaces`, and a `space` on every cron entry.
- A cron `space` names `shared` or `person:<id>` for a `people[].id`. A `space`
  or a `spaces:` block on a seat without `people:` is rejected.
- Each person's email is on `scope.inbound_allow_from`.
- A non-empty `telegram_id` is on both `telegram.allow_from` and
  `telegram.group_allow_from`.
- `telegram.group_chats` is the chat gate and maps to Hermes `allowed_chats`,
  not `group_allowed_chats` (which admits a whole chat with no sender check).
  A non-empty `group_chats` requires a non-empty `group_allow_from`, on any seat.
- On a seat with `people:`, every `group_allow_from` id is a bound person's
  `telegram_id` (never the SMD sentinel), and `group_chats` holds at most
  `spaces.shared_telegram_chat`. An unbound shared chat (`''`) is allowed; the
  overlay then delivers shared routines locally.
- No two cron entries share a `(skill, space)` pair.

- No `record_stores[].readers` on a seat with `people:`. A record's owner there
  is a space (`p1`, `person:p1` or `shared`) and each turn reads only its own
  spaces, so `readers` would grant nothing.

These mirror the on-seat validator (`bootstrap/validate.py`) and translate rules.

The runtime consumers are the overlay's space resolver (`shared/space.py`) and its
enforcement points; `operator/contracts/customer-yaml-blocks.yaml` records `people`
and `spaces` as implemented.

## Error codes

The validator never throws and never stops at the first error: every problem comes back in one list, each with a typed `code`, a JSONPath and a message. The codes are `ValidationErrorCode` in `src/lib/operator/customer-yaml/types.ts`. The ones authors meet most:

| Code                                                                                        | When                                                                                                    |
| ------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------- |
| `MissingField`, `EmptyField`, `TypeMismatch`                                                | a required field is absent, empty or the wrong type                                                     |
| `EnumViolation`                                                                             | a value outside its accepted set, including a machine below 2 GB or two shared CPUs                     |
| `InvalidSlug`                                                                               | `customer_id`, a persona slug or a `voice_profile_id` fails the slug pattern                            |
| `MissingActivePersona`, `DuplicatePersonaSlug`                                              | no active persona, or a slug used twice                                                                 |
| `UnknownCapability`                                                                         | a `connectors:` key outside the capability union                                                        |
| `LegacyEntitlementField`                                                                    | `trust_ceiling` or `action_ceilings` is authored (retired by ADR 0056)                                  |
| `InvalidActionClass`, `InvalidActionCeiling`                                                | an `entitlements` key or value outside the vocabulary, or a permission above its own `exposure_ceiling` |
| `SecretDetected`, `BannedFieldName`                                                         | a secret-shaped value or a banned key; also `voice_library` and `voice_cohorts`                         |
| `InvalidTokenRef`                                                                           | a `token_ref` that does not start with `infisical:` or has fewer than three segments                    |
| `IsolationViolation`                                                                        | a `memory.*` value or a `webhook_url` slug that does not match `customer_id`                            |
| `RetiredField`                                                                              | `hermes_ref`                                                                                            |
| `UnknownBundleSkill`, `UnknownCronSkill`, `InvalidCronSchedule`, `InvalidCronWakePolicy`    | a bundle or cron entry that does not fit the persona                                                    |
| `UnknownWebhookSource`, `UnknownWebhookPersona`, `UnknownWebhookSkill`, `InvalidWebhookUrl` | a webhook trigger or URL that does not fit the file                                                     |
| `CapabilityNotAuthored`                                                                     | a block owned by a capability the seat does not author (ADR 0100)                                       |

`TrustCeilingExceeded` is still in the type but nothing produces it.

## Tests

- `tests/customer-yaml-validator.test.ts`: valid files round-trip; each rejection category; the aggregate error list; no secret echo.
- `tests/customer-yaml-secret-detector.test.ts`: each pattern, the field-name ban, the allowlist and the no-echo rule.
- `tests/customer-yaml-parity-contract.test.ts`: the admin portal's and on-seat validators agree on the shared fixtures.
- One test file per newer block (`tests/customer-yaml-*.test.ts`), and `operator/bin/tests/test_customer_yaml_block_conformance.py` for the block registry.

## Cross-references

- [ADR 0094](../../adr/0094-customer-configuration-as-built.md): authoring, publishing, projection, live apply.
- [ADR 0056](../../adr/0056-persona-exposure-skill-initiation-entitlements.md): persona exposure and skill initiation.
- [ADR 0009](../../adr/0009-cross-machine-query-prohibition.md): the `memory:` isolation invariants.
- [ADR 0011](../../adr/0011-multi-persona-per-customer.md): `personas:` is a list.
- [`dashboard-roles.md`](./dashboard-roles.md): `users[].role`.
- [`oauth-lifecycle.md`](./oauth-lifecycle.md): where connector tokens live.
- [`audit-retention.md`](./audit-retention.md): `memory.retention.audit_log_days`.
