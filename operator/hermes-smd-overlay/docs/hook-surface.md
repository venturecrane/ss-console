# Hermes Plugin Hook Surface

**Pinned ref:** `NousResearch/hermes-agent` at tag `v1.0.1` (commit `1432f26bd6df5474ce36fb3c77acf4555de283c7`)
**License:** MIT
**Verified:** 2026-12-10, re-verified at the v1.0.1 promotion per "Re-verification at rebase" below (before that 2026-10-27 at v0.22.5, ss-console#3564). First written 2026-05-24 at `v2026.5.16` (`a91a57fa`). The registration API and the firing sites of the hooks the overlay uses are file:line at v1.0.1 (`1432f26b`); a line that names another tag is that tag's. First re-verified at the release candidate rc.2-v1.0.1 (`3c5ed6d1`); of the files cited, only `gateway/platforms/webhook.py`, `gateway/platforms/event.py` and `gateway/platforms/base.py` changed between it and the final tag, the last two with every cited line in place, and each hook has the same number of firing references at both.

This document captures the exact upstream surface that the `hermes-smd-overlay` plugins attach to. The six hooks detailed below (`pre_tool_call`, `post_tool_call`, `pre_llm_call`, `post_llm_call`, `on_session_end`, plus `pre_gateway_dispatch` and `transform_tool_result` / `subagent_stop` cited in the appendix) carry file:line citations at the pinned ref. The **appendix table is the authoritative used/unused contract** — `tests/test_hook_parity.py` asserts, on the live fan-out, that every hook marked "Used by overlay? yes" is registered by some plugin and that no registered hook is marked "no" (the SEC-33 spec↔code drift guard). Re-verify at every Hermes rebase by re-running the citation grep and the `hermes-smd-hook-probe` smoke plugin.

## Registration API

Plugins are Python packages under `~/.hermes/plugins/<name>/` with a `plugin.yaml` manifest and an `__init__.py` that exposes a single entry point:

```python
def register(ctx) -> None:
    ctx.register_hook("pre_tool_call", on_pre_tool_call)
    ctx.register_hook("post_tool_call", on_post_tool_call)
    # ...
```

The `ctx` object is a `PluginContext` instance (`hermes_cli/plugins_context.py:38`). Its `register_hook(name, callback)` method (`hermes_cli/plugins_context.py:841`) appends the callback to the manager's internal hook list. Unknown hook names log a warning but are still stored — forward-compatible plugins do not break.

The canonical list of valid hook names lives at `hermes_cli/plugins.py:114-220` (`VALID_HOOKS` set, 51 names at v1.0.1, 46 at v0.22.5, 39 at v2026.9.14). Every hook the overlay registers is a member.

The module-level dispatcher is `invoke_hook(name, **kwargs)` at `hermes_cli/plugins.py:1155`, which reaches `PluginManager.invoke_hook` in `hermes_cli/plugins_dispatch.py:305`. Each callback is isolated, so a misbehaving plugin cannot break the agent loop. New at v0.22: a per-plugin LOAD deadline (`plugins.load_timeout_seconds`, default 10s, `hermes_cli/plugins_loader.py:40-89`), which translate pins to 0 (no deadline) because a 1 GB seat's cold plugin crawl takes minutes, and `pre_tool_call` is in the fail-closed hook-timeout set (`hermes_cli/plugins_dispatch.py:60`). Non-`None` return values are collected and returned to the firing site; per-hook semantics determine how the list is interpreted. New at v1.0: `plugins.isolation` (`hermes_cli/plugin_isolation.py`), whose `host` mode loads third-party plugins in a separate process and hands `pre_gateway_dispatch` placeholders for the gateway and session store; translate pins `in_process` (the v1.0 default), because the overlay wraps Hermes functions in the gateway process and reads the live gateway in that hook.

Plugin manifest schema (verified against `plugins/observability/langfuse/plugin.yaml`):

```yaml
name: <plugin-name>
version: "<semver>"
description: "<one-line>"
author: <author>
requires_env:
  - <ENV_VAR>          # gates loading
hooks:
  - pre_tool_call      # advertised hook list (PluginManifest.provides_hooks)
  - post_tool_call
```

## Hook citations

### 1. `pre_tool_call`

**Purpose (overlay):** trust-ceiling enforcement (`hermes-smd-trust`). Blocks a tool before execution by returning `{"action": "block", "message": "<reason>"}`.

**Second evaluation in the same callback (ADR 0028 — outbound provenance gate).** `hermes-smd-trust.on_pre_tool_call` runs a SECOND check after the trust-ceiling check passes, only for body-bearing draft-creating tools (`email_create_draft`, `email_update_draft`, `sms_create_draft`, `practice_management_create_note`, and the body-optional calendar/task/matter drafts — see `plugins/hermes-smd-trust/outbound.py`). It scans the draft body for banned fabrication markers (Tier-1, universal) and fabricated legal citations (Tier-2, law/indeterminate vertical) and returns the same block-directive shape if a marker or citation is found. This is NOT a new hook — `pre_tool_call` is the only hook that can block via return value, and send tools are permanently banned by the ceiling layer, so "drafted OR sent" reduces to "drafted." On block it emits a `FABRICATION_FILTER_TRIGGERED` audit row (marker ids / citation labels only — never the body). Fail-closed: an unresolvable body on a body-required tool, an unloadable marker registry, or a raising citation filter all BLOCK.

**Firing site:** `hermes_cli/plugins.py:1321` (inside `_get_pre_tool_call_directive_details`, declared at :1304), reached through `_dispatch_pre_tool_call_hooks` (:1416), which is called once per tool execution from `tools/calls.py:266` (v1.0 moved `model_tools.handle_function_call` there; `model_tools` is a compatibility module), from the agent executor (`agent/tool_executor.py:673`) and from `agent/agent_runtime_helpers.py:1972`. `get_pre_tool_call_block_message` (:1368) survives as a deprecated shim. v0.22 adds `approve` and `modify` directives beside `block`; the overlay returns only `block`.

**Single-fire contract:** The dispatcher above is the only production path. At v2026.5.16 `model_tools.py:763-789` documented the contract: "pre_tool_call fires exactly once per tool execution"; callers that already fired it pass `skip_pre_tool_call_hook=True` to avoid double-firing.

**Kwargs:**

| kwarg | type | source |
|---|---|---|
| `tool_name` | `str` | function being dispatched |
| `args` | `dict` | tool arguments (`{}` if non-dict) |
| `task_id` | `str` | per-task identifier (`""` when absent) |
| `session_id` | `str` | per-session identifier |
| `tool_call_id` | `str` | per-call identifier |

**One registration for every check.** The overlay's loader (`__init__.py`) collects each plugin's `pre_tool_call` callback in load order into one Enforcer (`operator/core/enforcer/ask.py`) and registers that once. It asks every check, even after one has refused, and returns the first refusal. The checks by name and in order are `checksBeforeAnAct` in `operator/contracts/overlay-hook-surface.json`, held by `tests/test_hook_parity.py`. Hermes's 30 s callback limit (`hermes_cli/plugins_dispatch.py:211`, `_HOOK_CALLBACK_TIMEOUT_SECS`; no seat sets another) is now one limit for all the checks together.

**A check that raises refuses.** At the pin `_run_hook_callbacks` (`hermes_cli/plugins_dispatch.py:351`) reports the exception, puts a block in that callback's place in the order (`_policy_error_block_directive`, :109) because `pre_tool_call` is in the fail-closed set, and runs the rest. The Enforcer does the same for each check; `tests/test_enforcer_at_the_pinned_hermes.py` holds the two equal against the pinned source.

**Return-value semantics:** First callback returning `{"action": "block", "message": "<non-empty str>"}` wins; the tool short-circuits with a JSON error. Other return shapes are ignored — observer plugins remain safe. (`hermes_cli/plugins.py:1331-1348` at v1.0.1)

### 2. `post_tool_call`

**Purpose (overlay):** audit emission (`hermes-smd-audit` — one D1 row per tool invocation with duration) AND establishment read capture (`hermes-smd-establishment` — holds the raw text of every connector document read so `establish_stage_document` stages the bytes the connector returned rather than bytes the model retyped, ss#2247; `shared/read_capture.py`). The capture depends on the ordering invariant below: firing before `transform_tool_result` is what makes the held text the RAW connector output rather than the nonce-fenced wrap the model sees.

**Firing site:** `tools/calls.py:126-131` at v1.0.1 (`model_tools.py:687-692` at v0.22.5; skipped when no plugin has the hook).

**Ordering invariant:** Fires after `registry.dispatch()` returns. Always fires regardless of result (success or error). **The order relative to `transform_tool_result` is NOT an invariant.** On the agent executor's path at the pinned Hermes, the inner post hook is suppressed (`agent/tool_executor.py` ~1535) and the executor fires its own terminal `post_tool_call` AFTER `handle_function_call` has already run `transform_tool_result` (`model_tools.py` ~944-945). A plugin that records something in this hook for `transform_tool_result` to deliver will miss on that path; `hermes-smd-reply` did, and a held reply's notice never reached the agent (2026-10-05). Write order-independent code: `hermes-smd-establishment` unwraps either shape, and `hermes-smd-reply` decides in whichever hook reaches the call first (`relay.DecidedOnce`).

**Kwargs:**

| kwarg | type | source |
|---|---|---|
| `tool_name` | `str` | function dispatched |
| `args` | `dict` | tool arguments |
| `result` | `str` | tool output (usually JSON) |
| `task_id` | `str` | task identifier |
| `session_id` | `str` | session identifier |
| `tool_call_id` | `str` | call identifier |
| `duration_ms` | `int` | `time.monotonic()` delta in milliseconds (`model_tools.py:823`) |
| `turn_id` | `str` | turn identifier |
| `api_request_id` | `str` | provider request identifier |
| `status` | `str` | dispatch outcome (`model_tools.py:895`) |
| `error_type` | `str \| None` | failure classification, `None` on success (`model_tools.py:896`) |

**Outcome kwargs are load-bearing, not telemetry.** Because this hook fires regardless of result, a plugin that acts on `tool_name` alone acts on tool calls that FAILED. That is how the reply channel emailed a client from a `create_draft` which returned "Message not found (HTTP 404)", then emailed again when the agent retried (vfy_01KYTG0B88R3B5K0D7FKPACRZT). `hermes-smd-reply` now reads `status` / `error_type` / `result` via `relay.draft_call_failed`. `status` and `error_type` are NOT in the upstream published callback signature (which documents only `tool_name`, `args`, `result`, `task_id`, `duration_ms`) — they are real at the pinned firing site, so treat them as pin-verified and re-check them at every Hermes rebase. Detection is positive-only for exactly this reason: an envelope change degrades to the old behaviour rather than silencing the channel.

**Return-value semantics:** Observer only. Returns are collected but not interpreted by the firing site.

**Observer-only is load-bearing, and it cost a delivery.** Anything this hook decides is invisible to the model unless some other seam carries it. `hermes-smd-reply` makes its send/hold decision here, wrote `REPLY_HELD` to D1 and Sentry, and returned `None` — so on 2026-08-13 the Operator filed a demand letter on 2026-PI-104, had its reply held on a Tier-1 marker, and the turn ended 23 seconds later with the model believing `create_draft -> ok` (ss-console#2367). The authored redraft-once recovery in `demand-letter-drafter/SKILL.md` could not fire against a signal that never arrived. The fix is `transform_tool_result` (hook #5 in the appendix), which fires for the same `tool_call_id` and CAN replace the result. It is not ordered after this hook (see the ordering note above), so the reply relay makes its decision in whichever of the two fires first and never twice.

### 3. `pre_llm_call`

**Purpose (overlay):** untrusted-inbound quarantine (`hermes-smd-inbound`, ADR 0027 — drains the per-session pending inbound register and injects each item wrapped in a nonce-fenced quarantine block). It is an observer that contributes injected context; returns are merged (no "first wins"). `hermes-smd-webhook-router` also observes it, injecting nothing: a webhook turn's first call claims a dispatched SMD re-wake so `shared.msgraph_replay` can report that the turn started (`shared/rewake_outcome.py`). This is the SINGLE chokepoint for inbound quarantine — it also fires for skill-triggered LLM calls, so no per-skill duplication is needed.

**Firing site:** `agent/turn_context.py:934` (`_collect_pre_llm_call_context`, called at :1385; `run_agent.py:12447-12457` at v2026.5.16).

**Ordering invariant:** Fires once per turn, before the model API request. Context returned from plugins is injected into the user message, **not** the system prompt — this preserves prompt-cache prefix stability across turns (`hermes_cli/plugins.py:1278-1282`). All injected context is ephemeral and is not persisted to the session DB.

**Kwargs:**

| kwarg | type | source |
|---|---|---|
| `session_id` | `str` | session identifier |
| `user_message` | `str` | the user's input for this turn |
| `conversation_history` | `list` | full message list (shallow copy) |
| `is_first_turn` | `bool` | `True` when there is no prior history |
| `model` | `str` | model identifier |
| `platform` | `str` | `cli`, `tui`, gateway adapter, etc. |
| `sender_id` | `str` | user identifier (`""` when unavailable) |

**Return-value semantics:** Each callback may return `{"context": "<text>"}` or a plain string. Non-empty strings are joined with `\n\n` and injected into the user message (`run_agent.py:12458-12465`). All return values are merged (no "first wins" — every plugin contributes).

### 4. `post_llm_call`

**Purpose (overlay):** audit emission for the LLM call (`hermes-smd-audit` — per-turn LLM cost/timing row).

**Firing site:** `agent/turn_finalizer.py:506-508` (after the turn's `transform_llm_output` outcome is resolved; `run_agent.py:15901-15910` at v2026.5.16).

**Ordering invariant:** Fires once per turn, after the tool-calling loop completes (`run_agent.py:15895-15898`). Only fires when `final_response` is non-empty AND the turn was not interrupted (`run_agent.py:15899`). Interrupted turns do not fire `post_llm_call`.

**Kwargs:**

| kwarg | type | source |
|---|---|---|
| `session_id` | `str` | session identifier |
| `user_message` | `str` | the turn's original user input |
| `assistant_response` | `str` | final response text |
| `conversation_history` | `list` | full message list |
| `model` | `str` | model identifier |
| `platform` | `str` | platform string |

**Return-value semantics:** Observer only. Returns collected but not interpreted.

### 5. `on_session_end`

**Purpose (overlay):** end-of-turn checks (`hermes-smd-space-delivery`, `hermes-smd-reply`) and per-session cleanup (`hermes-smd-peer-memory`). It was first claimed for the Honcho conclusion mirror (`hermes-smd-memory-mirror`), which was removed unused on 2026-11-10 with Honcho still deferred to Phase 2.

**Primary firing site:** `agent/turn_finalizer.py:928` (`run_agent.py:16016-16024` at v2026.5.16).

**Safety-net firing site:** `hermes_cli/cli_shutdown.py:206` at v1.0.1 (a gateway turn now fires its own end hook when interrupted); `cli.py:13831-13839` at v2026.5.16 — only fires when an interrupted exit occurs while the agent is mid-turn (i.e., `run_conversation()`'s hook didn't fire because the turn was incomplete). `cli.py:13826-13828` documents the rule: "run_conversation() already fires this per-turn on normal completion".

**Firing cadence:** **Per-turn, not per-conversation.** `on_session_end` fires at the end of every `run_conversation()` call, which is once per agent turn — not once per chat session. Every overlay `on_session_end` callback therefore runs once per turn.

**Abnormal-exit risk:** Neither firing site handles `kill -9`, container OOM, or unhandled SIGSEGV. The plan §6 calls for a "periodic backup poller for sessions that end abnormally" — this risk justifies that work; the hook alone is not sufficient.

**Kwargs (primary site):**

| kwarg | type | source |
|---|---|---|
| `session_id` | `str` | session identifier |
| `completed` | `bool` | whether the turn finished cleanly |
| `interrupted` | `bool` | whether the turn was interrupted |
| `model` | `str` | model identifier |
| `platform` | `str` | platform string |

**Kwargs (safety-net site):** same shape; `completed=False`, `interrupted=True` always.

**Return-value semantics:** Observer only.

### 6. `pre_gateway_dispatch`

**Purpose (overlay):** webhook routing + inbound envelope attach (`hermes-smd-webhook-router`, ADR 0021 Stream E / ADR 0027), and — for a verified sender on the authored `scope.admins` list — the SENDER STATUS work-request paragraph inserted into the dispatched turn prompt (ss-console#2416; roster membership authorizes a reply, never the direction of the firm's work, so it is NOT the gate). Also the calendar's inbound parts (`hermes-smd-calendar`, ss-console#3264): an email that is only a METHOD:REPLY (a person's Accept/Decline) is recorded and returns `skip`, so no turn wakes. Every callback runs before the results are read (`gateway/run_inbound.py` at the pinned ref), so the calendar plugin registers ahead of the router and marks the message consumed (`shared/calendar_inbox.py`) for the router to leave alone.

**Firing site:** `gateway/run_inbound_hooks.py:127-145` (`_hm_pre_gateway_dispatch_hook`, called from `gateway/run_inbound.py:223`; `gateway/run.py:5796-5814` at v2026.5.16). **Changed at v0.22:** on the messaging path it still runs BEFORE authorization, but on the producer path (webhook and relay deliveries, `admit_producer`) it runs AFTER the delivery's authorization, so it never sees a refused sender, and it fires once per inbound message at ingress, never again while an admitted row executes. Kwargs: `event` (a `MessageEvent`), `gateway`, `session_store`. There is no `payload` / `headers` / `raw_body` kwarg; the parsed webhook body lives at `event.raw_message`, and the rendered route prompt lives at `event.text` (`gateway/platforms/webhook.py:788-789` renders it, `:887-889` builds the `MessageEvent`).

**Return-value semantics (`gateway/run.py:5816-5835`):** results are iterated in registration order; non-dict results are skipped.

| `action` | effect |
|---|---|
| `skip` | drop the dispatch entirely (no reply) |
| `rewrite` | `event = dataclasses.replace(event, text=result["text"])`, then stop iterating |
| `allow` | stop iterating, normal dispatch |
| anything else (incl. the overlay's `route_to_skill`) | ignored at this site |

**The user message IS mutable here: return `rewrite`.** `MessageEvent` is a plain dataclass, so an in-place `event.text = ...` also takes, but never do that on a webhook: Hermes commits the edited text as if it had been received, and every retry of the same delivery is then refused `admission_conflict` (`gateway/platforms/webhook_ingress.py` `_same_delivery`; 2026-12-16, every administrator's email). A `rewrite` is committed with the fingerprint of the delivery as received, so its retry is a `duplicate`. This is the ONLY seam that can change the primary user message of a webhook turn: `pre_llm_call` can only APPEND injected context to it (hook #3 above), which is why the ss#2416 verified-sender framing lives here rather than in the quarantine wrap alone. `route_to_skill` is not consumed by core at the pinned ref — the webhook route's own `skills:` list does the skill loading (`gateway/platforms/webhook.py:716-732`, applied at `:791-792`).

## Findings — no plan branches required

All six hooks the overlay design depends on exist in upstream Hermes at the pinned ref. No hook is missing; no hook is misordered relative to the overlay's needs.

- The single-fire contract on `pre_tool_call` is documented (`model_tools.py:763-789`) — the overlay's trust-ceiling enforcement runs once per tool execution.
- The post-tool seam (`post_tool_call`) is the correct location for audit emission.
- `pre_llm_call` writes into the user message (not the system prompt) — preserves prompt-cache stability.
- `post_llm_call` only fires on completed, non-interrupted turns. Interrupted turns will need to be captured by an alternative signal (e.g., `on_session_end` with `completed=False, interrupted=True`); the audit plugin can compensate.
- `on_session_end` fires per-turn, not per-conversation.

The plan's three branch conditions ((a) revise plugin design, (b) propose upstream contribution, (c) accept degraded feature) are **not triggered**. Proceed to §4 (create the overlay repo) as planned.

## Re-verification at rebase

The set of valid hook names and their kwargs may evolve in future Hermes releases. The probe plugin (`hermes-smd-hook-probe`, scaffolded in §4 of the build plan) and this document are co-maintained:

1. On any bump of `ARG HERMES_UPSTREAM_SHA` (operator/templates/Dockerfile), re-run the grep that finds each hook's firing site. From v0.22 most hooks fire through helpers (`invoke_lifecycle_hook`, `_dispatch_pre_tool_call_hooks`, `_hm_pre_gateway_dispatch_hook`) rather than a literal `invoke_hook(`, so grep the quoted name:

   ```bash
   for h in pre_tool_call post_tool_call pre_llm_call post_llm_call on_session_end \
            pre_gateway_dispatch transform_tool_result transform_llm_output \
            post_api_request subagent_stop; do
     grep -rn "\"$h\"" --include="*.py" /path/to/hermes-agent | grep -v "/tests/"
   done
   ```

   Verify file:line for each of the ten hooks in the loop. If any have moved, update the citations. Also diff the `VALID_HOOKS` set against the appendix (an AST read of `hermes_cli/plugins.py`).

2. Run the `hermes-smd-hook-probe` smoke plugin against a stock Hermes container at the new ref. Capture probe logs. Verify hook ordering matches the invariants documented above.

3. Update `VALID_HOOKS` reference (file:line) if upstream restructures the constant.

4. The CI assertion in the Machine image build (`§5` of the plan: "assert the installed Hermes commit SHA matches the pinned upstream commit SHA") guarantees that this document's pinned-ref citations remain accurate for any deployed Machine.

## Appendix — full `VALID_HOOKS` enumeration

For reference, the complete set of hook names Hermes accepts at the pinned ref (`hermes_cli/plugins.py:114-220`):

| Hook | Used by overlay? | Notes |
|---|---|---|
| `pre_tool_call` | yes | trust ceiling |
| `post_tool_call` | yes | audit |
| `transform_terminal_output` | no | terminal-output canonicalization (not relevant) |
| `transform_tool_result` | yes | inbound quarantine of untrusted tool-result reads (`hermes-smd-inbound`, ADR 0027 / OP-P0-4 read fencing) + held-reply notification (`hermes-smd-reply`, ss-console#2367 — the only seam that can put a delivery-path hold in front of the model in the same turn). The two never contend for the single replacing return: `create_draft` is a write and is not in the fenced-read set. |
| `transform_llm_output` | no (since 2026-11-07) | Was the sample-transform voice reshape (`hermes-smd-voice`), removed with ss ADR 0083 decision 6; no overlay plugin registers it |
| `pre_llm_call` | yes | voice sample injection + inbound quarantine (ADR 0027); shared-group audience check (`hermes-smd-group-audience`, ADR 0091 R7); what this mailbox already sent in the thread of an email-opened turn on a Graph seat (`hermes-smd-reply`, `shared/thread_recent.py`) |
| `post_llm_call` | yes | LLM audit; email delivery of a couples routine whose Telegram is unbound (`hermes-smd-space-delivery`, ADR 0091); the reply a rostered sender's email turn wrote as final text and never drafted (`hermes-smd-reply` `text_delivery`, AgentMail seats); on a guide seat that enables `rep-desk`, a count by closed topic key of the product library's fixed not-covered answer (`hermes-smd-desk`, `shared/gap_report.py`) |
| `pre_api_request` | no | gateway-level API request (not relevant) |
| `post_api_request` | yes | per-person token metering — `hermes-smd-usage` folds each request's `usage` into a (day, person, model) row, attributed via the session's inbound origin (ss-console #2070; kwargs verified against the pinned ref, `vfy_01KYT51JXBHNSSE99PCCXAA2M3`) |
| `on_session_start` | no | per-turn session-start (not currently used; available if needed) |
| `on_session_end` | yes | `hermes-smd-space-delivery` checks a couples routine that owed an email sent one, and `hermes-smd-reply` that a rostered email answered only in text got its reply (ERROR + page otherwise), and records on the request index that the email's turn is over, so the NO REPLY check takes one nothing answered a minute later (`turn_over.py`). Both plugins' end-of-turn hooks only submit to `shared.hook_worker`: Hermes skips a bounded callback still running for another session |
| `on_session_finalize` | no | session-end finalization |
| `on_session_reset` | no | session reset |
| `subagent_stop` | yes | one SUBAGENT_STOPPED audit row per delegated child (`hermes-smd-audit`, ADR 0021 Stream C) |
| `pre_gateway_dispatch` | yes | webhook routing + inbound envelope attach (ADR 0021 Stream E / ADR 0027) |
| `pre_approval_request` | no | approval lifecycle observer |
| `post_approval_response` | no | approval lifecycle observer |
| `on_stream_start` | no | streaming observers, off the token path |
| `on_stream_delta` | no | streaming observers, off the token path |
| `on_stream_end` | no | streaming observers, off the token path |
| `on_interim_message` | no | streaming observers, off the token path |
| `pre_verify` | no | once per turn before the agent verifies edited code |
| `api_request_error` | no | failed provider request observer |
| `pre_auxiliary_call` | no | auxiliary-call observers (new at v0.22.5) |
| `post_auxiliary_call` | no | auxiliary-call observers (new at v0.22.5) |
| `transform_api_error_classification` | no | reclassifies a failed API call |
| `on_session_delete` | no | session deletion (new at v0.22.5) |
| `on_skill_lifecycle` | no | skill lifecycle facts |
| `subagent_start` | no | delegated child start |
| `post_gateway_admission` | no | once per admitted inbound message (new at v0.22.5) |
| `agent_loop_stopped` | no | a turn interrupted mid-run |
| `on_human_input_request` | no | human-input observers (new at v0.22.5) |
| `on_human_input_resolved` | no | human-input observers (new at v0.22.5) |
| `on_room_member_activity` | no | hosted Group Chat member events |
| `pre_transcription` | no | before a transcription backend runs |
| `kanban_task_claimed` | no | kanban task observers |
| `kanban_task_completed` | no | kanban task observers |
| `kanban_task_blocked` | no | kanban task observers |
| `on_kanban_worker_spawned` | no | kanban worker observers |
| `on_kanban_worker_exited` | no | kanban worker observers |
| `on_kanban_worker_stale_claim` | no | kanban worker observers |
| `on_kanban_task_updated` | no | kanban worker observers |
| `on_kanban_dispatch_tick` | no | kanban worker observers |
| `gateway_platform_event` | no | normalized platform-boundary events |
| `pre_command` | no | before a recognized slash command |
| `post_compaction` | no | once per committed compaction (new at v0.22.5) |
| `on_tool_start` | no | a tool's execution begins (new at v1.0.1) |
| `on_session_open` | no | session-open observers (new at v1.0.1) |
| `on_session_prompt` | no | session prompt observers (new at v1.0.1) |
| `on_session_prompt_settled` | no | session prompt observers (new at v1.0.1) |
| `post_curator_run` | no | after a curator run; the curator is disabled on seats (new at v1.0.1) |

The "no" rows are documented for future agents — these hooks exist and are stable; the overlay can attach to them if a new feature requires it.
