"""hermes-smd-audit — per-tool and per-LLM-call audit emission to per-customer D1.

Attaches to two hooks at the pinned Hermes ref (v2026.5.16):

- ``post_tool_call`` (model_tools.py:826-836) — one D1 row per tool invocation
  with ``duration_ms``; banned tool names produce an ``INVARIANT_VIOLATION``
  refusal row (defense-in-depth, the trust plugin should have caught the
  invocation pre-call).
- ``post_llm_call`` (run_agent.py:15901-15910) — one D1 row per completed
  turn. Interrupted turns do NOT fire this hook, and no overlay plugin
  captures them today (Hermes's on_session_end carries ``interrupted=True``).

Hook callbacks are exception-safe. The Hermes dispatcher wraps each
callback in its own try/except, but a noisy callback creates log spam.
Real emission work is wrapped here; failures land at ``logger.warning``
and never re-raise.

Audit rows are written through ``shared.d1_client.D1Client`` against the
per-customer D1 binding named by ``SMD_D1_AUDIT_BINDING``. The binding is
runtime-asserted against ``SMD_CUSTOMER_SLUG`` on every call (the D1Client
contract). Secret values never appear in log output; only the action_type,
actor, and skill_name are logged on failure.
"""

import logging
import os
from typing import Any

from core.recorder import (  # noqa: F401 — emit: the decisions answer key reads it from here
    emit,
    hooks,
    schemas,
    skill_capture,
)
from core.recorder.client import (
    BrokerAuditClient,
    audit_client_from_env,
    count_rows_held_by_a_dead_gateway,
)
from core.recorder.emit import AuditLogWriter
from core.recorder.lost_rows import own_home
from core.recorder.routine_changes import drain_to_record
from core.recorder.skill_capture import R2Config, load_r2_config_from_env, reconcile_pending_bodies
from core.recorder.status import NoAuditWarner, write_audit_status

from shared import check_stalled, seat_config
from shared.d1_client import D1Client
from shared.secrets import require
from shared.trust_decision import TRUST_DECISIONS

logger = logging.getLogger(__name__)


# Module-level writer holder. Populated by ``register()`` from the env-bound
# D1Client. Stays ``None`` if the registration failed; the hook callbacks
# log a warning and return when the writer is absent so the agent keeps
# running through a misconfigured Machine.
_WRITER: AuditLogWriter | None = None
_CUSTOMER_SLUG: str | None = None
# ADR 0022 Stream 2: per-customer D1 client for the agent_skills_inventory
# writes, plus the R2 config for the skill-bodies bucket. Both populated by
# register(); the hook no-ops cleanly when either is None.
_SKILL_D1_CLIENT: D1Client | None = None
_R2_CONFIG: R2Config | None = None
# ADR 0062 §4 / #1701: the interactive-turn cost meter feeds the shared
# sticky_stop ladder from post_llm_call. Breaker built lazily on first turn
# (needs the audit client + customer.yaml); _COST_BREAKER_INIT guards the
# one-time build so a construction failure alarms once, not every turn.
_COST_BREAKER: Any = None
_COST_BREAKER_INIT: bool = False

# #64: when the writer never wired, every hook is a silent no-op — say so at
# WARNING on a rate limit (not just once at init) so a dark ledger is visible
# in the logs for as long as it stays dark.
_NO_AUDIT_WARNER = NoAuditWarner()


def _writer() -> AuditLogWriter | None:
    """Read the module-level writer. Returns ``None`` if registration failed."""
    return _WRITER


def _check_stalled(kwargs: dict) -> bool:
    """Did this block come from a check that never finished (``shared.check_stalled``)?
    ``peek`` leaves the trust decision for the row that is written after this."""
    call = (str(kwargs.get("tool_call_id") or ""), str(kwargs.get("tool_name") or ""))
    return check_stalled.stalled(kwargs.get("result"), TRUST_DECISIONS.peek(*call))


def _meter_loop_arms(kwargs: dict, breaker: Any = None) -> None:
    """Feed the sticky-stop ladder's runaway-loop arms from one tool outcome.

    WHY THIS EXISTS. ADR 0062's ladder has three arms. Only the cost arm was
    ever fed — ``record_cost_cents`` from the interactive meter and the
    background task loop since removed. ``record_tool_failure`` and ``record_refusal`` were fully
    implemented, thresholded, audited and tested, and appeared in no caller in
    either repo. An Operator that spent too much stopped; an Operator stuck in
    a loop failing the same call, or refusing every call, did not. The logic
    was complete and simply never told anything had happened.

    THE SIGNAL. ``post_tool_call`` fires after dispatch regardless of outcome
    and carries ``status`` ("ok" | "error" | "blocked") plus ``error_type``
    (None | "tool_error" | "plugin_block"). Both are pin-verified at the
    firing site in docs/hook-surface.md rather than published upstream, so
    they are re-checked at every Hermes rebase.

    POSITIVE-ONLY DETECTION, and the direction matters. Every branch requires
    an explicitly recognised ``status``; an absent or unfamiliar value records
    NOTHING. If the envelope changes, the arms go quiet and the seat behaves
    exactly as it did before this function existed — the old, unbraked
    behaviour. The alternative (treating "no status" as failure) would let an
    upstream rename manufacture a HARD_STOP on a healthy client seat, which is
    a worse outcome than the gap being closed.

    Success is recorded for the same reason it is required on the wrapper: the
    ladder counts CONSECUTIVE failures, so feeding failures without successes
    would make every long-lived seat eventually stop for no reason. Both come
    off the same ``status`` field, so they can never be half-wired.
    """
    try:
        status = kwargs.get("status")
        if status not in ("ok", "error", "blocked"):
            return  # unrecognised or absent envelope: record nothing, brake unchanged
        if breaker is None:
            breaker = _cost_breaker()
        if breaker is None:
            return  # not armed (no slug, or construction failed); already logged
        tool_name = kwargs.get("tool_name")
        tool_name = tool_name if isinstance(tool_name, str) and tool_name else None

        if status == "ok":
            breaker.record_tool_success()
            return
        if status == "error":
            state = breaker.record_tool_failure(tool_name)
        else:
            # "blocked" is our own policy layer refusing, which is exactly what
            # the refusal-cascade arm counts. A block from anything other than
            # a plugin is not a refusal, so it is left alone rather than
            # folded into either ladder.
            if kwargs.get("error_type") != "plugin_block":
                return
            if _check_stalled(kwargs):
                # A GATE THAT NEVER ANSWERED IS NOT A GATE THAT SAID NO.
                # 2026-09-18: four emails arrived within a minute on a 1-vCPU
                # seat, the pre-call check timed out under the load, and twenty
                # of those timeouts read as twenty policy refusals -- HARD_STOP
                # mid-rehearsal, reported as a refusal cascade on a tool that
                # had refused nothing. It feeds neither arm (2026-12-31): the
                # failure arm stops the seat at a count too, and Hermes answers
                # one slow check with a minute of refusals, so a slow moment
                # would stop an Operator that did nothing wrong. The stall is
                # still filed on the row (``call_facts.hook_stamps``).
                return
            state = breaker.record_refusal(tool_name)

        if state is not None and getattr(state, "level", None) is not None:
            level = getattr(state.level, "value", state.level)
            if level != "OK":
                logger.warning(
                    "hermes-smd-audit: sticky-stop ladder at %s after %s (tool=%s)",
                    level,
                    status,
                    tool_name,
                )
    except Exception as exc:  # noqa: BLE001 — never raise out of a hook
        logger.warning("hermes-smd-audit: loop-arm metering failed: %s", exc)


def on_post_tool_call(**kwargs: Any) -> None:
    """Write one TOOL_CALL_COMPLETED audit row per tool invocation.

    Expected kwargs per docs/hook-surface.md:
        tool_name, args, result, task_id, session_id, tool_call_id, duration_ms

    Exception-safe: any failure (D1 unreachable, schema drift, banned tool
    classification raised unexpectedly) is logged and swallowed. The
    Hermes dispatcher's own try/except is a backstop, not the primary
    guard.
    """
    # Feed the runaway-loop arms BEFORE the writer check below. A dark ledger
    # must not also disarm the brake: the audit writer and the sticky-stop
    # ladder are different failure domains, and "D1 is unreachable" is not a
    # reason to let a looping agent keep going.
    _meter_loop_arms(kwargs)

    writer = _writer()
    if writer is None or _CUSTOMER_SLUG is None:
        # Registration failed; nothing to do. Rate-limited WARNING (#64) so a
        # dark ledger stays visible without spamming every tool call.
        _NO_AUDIT_WARNER.warn(logger, "post_tool_call skipped (writer unconfigured)")
        return

    hooks.record_tool_call(
        writer, _CUSTOMER_SLUG, kwargs, skill_client=_SKILL_D1_CLIENT, r2_config=_R2_CONFIG
    )


def on_subagent_stop(**kwargs: Any) -> None:
    """Write one SUBAGENT_STOPPED audit row per delegated child agent.

    ADR 0021 Stream C: every ``delegate_task`` parent expects one audit row
    per child so the assembly-time schema contract has a visible trail
    (mirror-don't-gate per ADR 0016). The hook fires after each delegated
    subagent's run terminates, regardless of return status.

    Expected kwargs (per Hermes subagent_stop hook contract):
        session_id, parent_session_id, child_role, child_status,
        duration_ms, task_id (optional), skill_name (optional)

    Exception-safe: any failure is logged and swallowed.
    """
    writer = _writer()
    if writer is None or _CUSTOMER_SLUG is None:
        _NO_AUDIT_WARNER.warn(logger, "subagent_stop skipped (writer unconfigured)")
        return

    hooks.record_subagent_stop(writer, _CUSTOMER_SLUG, kwargs)


def _cost_breaker() -> Any:
    """Lazily build the Machine-wide cost breaker for interactive metering.
    Built once; a failure logs loudly and leaves it None (interactive turns
    then go unmetered — the same unbounded posture as before #1701, never a
    silent regression, and the meter-fail path is not this: this is breaker
    CONSTRUCTION, which if it fails means no ladder at all)."""
    global _COST_BREAKER, _COST_BREAKER_INIT
    if _COST_BREAKER_INIT:
        return _COST_BREAKER
    _COST_BREAKER_INIT = True
    try:
        from shared.cost_breaker import build_breaker
        from shared.customer_config import CustomerConfig

        slug = _CUSTOMER_SLUG or seat_config.slug(on_missing="none", alternate="first")
        if not slug:
            logger.error("interactive cost meter: no customer slug; breaker NOT armed")
            return None
        config = None
        try:
            config = CustomerConfig.from_volume()
        except Exception as exc:  # noqa: BLE001 — defaults still protect
            logger.warning("interactive cost meter: customer.yaml unreadable; defaults: %s", exc)
        _COST_BREAKER = build_breaker(
            customer=slug,
            persona="_machine",
            audit_client=audit_client_from_env(customer_slug=slug),
            config=config,
        )
        logger.info("interactive cost meter: breaker armed (customer=%s)", slug)
    except Exception as exc:  # noqa: BLE001
        logger.error("interactive cost meter: breaker construction failed; NOT armed: %s", exc)
        _COST_BREAKER = None
    return _COST_BREAKER


def on_post_llm_call(**kwargs: Any) -> None:
    """Write one LLM_TURN_COMPLETED audit row per completed turn.

    Expected kwargs per docs/hook-surface.md:
        session_id, user_message, assistant_response, conversation_history,
        model, platform

    Exception-safe: any failure is logged and swallowed.
    """
    writer = _writer()
    if writer is None or _CUSTOMER_SLUG is None:
        _NO_AUDIT_WARNER.warn(logger, "post_llm_call skipped (writer unconfigured)")
        return

    hooks.record_llm_turn(writer, _CUSTOMER_SLUG, kwargs, _cost_breaker)


def register(ctx) -> None:
    """Plugin entry point. Wires the three hooks plus ADR 0022 Stream 2.

    Resolves the D1 binding and customer slug from env at registration time
    (failing loud here is correct — the Machine cannot ship audit rows
    without these secrets). If registration fails, the plugin still
    registers the hook callbacks (so Hermes accepts the plugin) but they
    no-op at debug level.

    ADR 0022 Stream 2 — separately resolves the R2 skill-bodies config
    (R2_ENDPOINT_URL + R2_SKILL_BODIES_* env). When absent, the body
    capture path no-ops cleanly and the boot reconciler is skipped.
    Audit emission continues unchanged on that misconfiguration.
    """
    global _WRITER, _CUSTOMER_SLUG, _SKILL_D1_CLIENT, _R2_CONFIG

    # #64: boot-scoped wiring sentinel for the config-seam snapshot. Written
    # FIRST as un-wired so a mid-registration crash leaves an honest
    # wired:false for this pid (a handler can't sentinel its own
    # non-execution); overwritten below with the real outcome.
    write_audit_status(wired=False, transport=None, reason="registration in progress")

    try:
        secrets_map = require("SMD_CUSTOMER_SLUG", "SMD_D1_AUDIT_BINDING")
        _CUSTOMER_SLUG = secrets_map["SMD_CUSTOMER_SLUG"]
        # Single selection point for the audit transport: a BrokerAuditClient
        # when SMD_AUDIT_BROKER_SOCKET is set (the ledger file is broker-owned,
        # OP-P1-4), else a direct D1Client on the audit binding (legacy/test).
        # These hooks are observational (TOOL_CALL_*, LLM, subagent, skill), so
        # their rows are held in memory across a broker gap rather than lost
        # (SMD-OPERATOR-9). The cost breaker and the gates build their own
        # clients without this, and still fail on the spot.
        client = audit_client_from_env(customer_slug=_CUSTOMER_SLUG, buffer_on_unreachable=True)
        _broker_mode = isinstance(client, BrokerAuditClient)
        if _broker_mode:
            # A previous gateway killed mid-gap (no atexit) left its held count
            # behind; those rows never reached the ledger, so count them now.
            held = count_rows_held_by_a_dead_gateway()
            if held:
                logger.warning(
                    "hermes-smd-audit: %d audit row(s) were held by a gateway that died "
                    "in a broker gap; tallied as lost",
                    held,
                )
        _WRITER = AuditLogWriter(client)
        # The Machine's bootstrap does not apply the per-customer migrations, so
        # ensure the audit_log table exists before the first write (ss-console
        # #1285). In broker mode the broker owns the ledger file and its schema
        # (the agent uid cannot write it), so skip — calling CREATE TABLE through
        # the broker client (read-only file) would fail. Idempotent otherwise; a
        # failure must not crash plugin load.
        if not _broker_mode:
            try:
                _WRITER.ensure_schema()
            except Exception as exc:  # noqa: BLE001 — never crash Hermes plugin load
                logger.error(
                    "hermes-smd-audit: ensure_schema failed; audit writes will fail: %s", exc
                )
        # ADR 0022 Stream 2 — skill inventory is MUTABLE agent state
        # (skill_capture INSERTs a 'pending' row then UPDATEs it to
        # 'persisted'/'failed'). It must live in a hermes-WRITABLE file. When
        # the audit ledger is broker-owned (OP-P1-4 hardening), the ledger
        # file is read-only to the agent uid, so the skills table is split
        # onto its own binding ``SMD_D1_AGENT_STATE_BINDING``. Falls back to
        # the audit binding when that env is unset (direct mode / existing
        # tests) so today's single-file behavior is unchanged.
        state_binding = (
            os.environ.get("SMD_D1_AGENT_STATE_BINDING") or secrets_map["SMD_D1_AUDIT_BINDING"]
        )
        _SKILL_D1_CLIENT = D1Client(
            binding_name=state_binding,
            customer_slug=_CUSTOMER_SLUG,
        )
        # The Machine bootstrap does not run the per-customer migrations, so
        # the agent_skills_inventory table may not exist — and a freshly-split
        # agent-state file definitely won't have it. Create it idempotently on
        # the hermes-owned binding (mirrors the audit_log ensure_schema above).
        try:
            for ddl in schemas.AUDIT_PLUGIN_DDLS:
                _SKILL_D1_CLIENT.execute(ddl)
        except Exception as exc:  # noqa: BLE001 — never crash Hermes plugin load
            logger.error(
                "hermes-smd-audit: agent-state ensure_schema failed; skill capture will fail: %s",
                exc,
            )
        logger.info(
            "hermes-smd-audit registered (customer=%s audit_binding=%s state_binding=%s)",
            _CUSTOMER_SLUG,
            secrets_map["SMD_D1_AUDIT_BINDING"],
            state_binding,
        )
        write_audit_status(
            wired=True,
            transport="broker" if _broker_mode else "direct",
            reason=None,
        )
        drain_to_record(_WRITER)
    except KeyError as exc:
        # Per AGENTS.md hard rule #4, the plugin manifest declares its
        # ``requires_env`` so Hermes should not load us with missing env.
        # If it does, we still register the callbacks (no-op) so the
        # dispatcher's contract holds.
        _WRITER = None
        _CUSTOMER_SLUG = None
        _SKILL_D1_CLIENT = None
        logger.warning("hermes-smd-audit: env not configured, hooks will no-op: %s", exc)
        # KeyError from shared.secrets.require names the missing VAR, never a
        # value — safe to record as the un-wired reason.
        write_audit_status(wired=False, transport=None, reason=f"env not configured: {exc}")

    # ADR 0022 Stream 2 — R2 skill-bodies config is optional from this
    # plugin's perspective: when missing, the capture path INSERTs the
    # D1 row in 'pending' and the boot reconciler retries when env later
    # appears. We don't fail registration on missing R2 env so misconfig
    # never blocks the audit pipeline.
    _R2_CONFIG = load_r2_config_from_env()
    if _R2_CONFIG is None:
        logger.warning(
            "hermes-smd-audit: R2 skill-bodies env not configured (R2_ENDPOINT_URL + "
            "R2_SKILL_BODIES_{BUCKET,ACCESS_KEY_ID,SECRET_ACCESS_KEY}); body capture "
            "writes pending D1 rows only, reconciler skipped on this boot."
        )
    else:
        logger.info(
            "hermes-smd-audit: R2 skill-bodies bucket configured (bucket=%s)",
            _R2_CONFIG.bucket,
        )
        # Run the boot reconciler synchronously at registration. It is
        # bounded (max_iterations=500 by default) and reads from the
        # same D1 client; this is a one-pass best-effort retry.
        if _SKILL_D1_CLIENT is not None and _CUSTOMER_SLUG is not None:
            try:
                summary = reconcile_pending_bodies(
                    _SKILL_D1_CLIENT,
                    _R2_CONFIG,
                    hermes_home=str(own_home()),
                    customer_slug=_CUSTOMER_SLUG,
                )
                logger.info(
                    "hermes-smd-audit reconciler: scanned=%d persisted=%d failed=%d skipped_missing_body=%d",
                    summary.scanned,
                    summary.persisted,
                    summary.failed,
                    summary.skipped_missing_body,
                )
            except Exception as exc:  # noqa: BLE001 — reconciler is best-effort
                logger.warning("hermes-smd-audit reconciler failed: %s", exc)

    ctx.register_hook("post_tool_call", on_post_tool_call)
    ctx.register_hook("post_llm_call", on_post_llm_call)
    ctx.register_hook("subagent_stop", on_subagent_stop)
