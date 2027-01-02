"""The one-line failure note, and what a decision-less ("blind") wake must still do (2026-09-02).

CANONICAL SOURCE is this file, ``operator/templates/failure_note.py``. Each
skill that uses it carries a byte-identical copy, stamped by
``operator/bin/gen-skill-shared.py`` from
``operator/contracts/skill-shared-modules.yaml``. Edit this file, then run the
generator; never edit a copy.

THE INCIDENT. pilot-smokeball's Smokeball refresh token hit its 30-day
absolute expiry. ``pre_run`` took a fail-open path, and the seat produced a
scheduled tick with NEITHER a ``SUPPRESSED_WAKE`` nor an ``EMITTED_WAKE`` row
-- the dead-man's-switch signal SKILL.md step 5 names -- while the woken turn,
handed no rendered dispatch, composed an alert out of nothing and sent it. Two
guarantees failed in the same tick, and both had been written down rather than
enforced:

* **The row.** ``_try_write_emitted_wake`` takes a ``WakeDecision``, so every
  decision-less wake skipped it. The exemption was reasoned for the two bases
  where the writer is genuinely unusable and then applied to all of them,
  including a crash fail-open where the writer is fine. A blind wake is the
  MOST important tick to record, not the least: it is the one where the turn
  knows least and can invent most.
* **The body.** The one-line failure note was a SKILL.md instruction. An
  instruction to the model is not a control. It is now an envelope, dispatched
  out of turn on the same path as a real digest.

Neither write may suppress or delay the wake -- observability is never a gate
-- so both are best-effort and bounded, exactly as the decision path's row
already is.

Used by the two skills that send rendered text (client-verification-tracker,
deadline-miss-escalator). Two things are each skill's own and are arguments
here: its render mode, and the names its sibling modules load under. Which of
the returned keys reach the wake line is the skill's ``pre_run.py``'s to say.
"""

from __future__ import annotations

import asyncio
import sys
import threading
from datetime import datetime, timezone
from typing import Any

#: The only two fail-open bases where an ``EMITTED_WAKE`` row is genuinely
#: unwritable: the first fires BECAUSE no writer resolved, the second BECAUSE a
#: write to that writer just failed. Asking a broken writer to record that it
#: is broken adds nothing. Every OTHER blind wake has a working writer and
#: must leave a row.
UNWRITABLE_BASES = frozenset({"no_audit_writer_fail_open", "suppress_heartbeat_failed_fail_open"})


def write_failure_note(
    helpers: Any,
    *,
    skill: str,
    anchor: str,
    render_module: str,
    render_mode: str,
    reason: str,
    customer_yaml_path: str | None = None,
) -> dict:
    """Write an envelope carrying ONLY the authored one-line failure note.

    ``helpers`` is the skill's own loaded ``skill_helpers``; ``anchor`` is the
    file beside which its ``render.py`` is looked up, loaded as
    ``render_module``; ``render_mode`` is how the skill's sends are declared.

    WHY THIS EXISTS (2026-09-02, pilot-smokeball). When the Smokeball
    credential expired, ``build_and_write`` degraded to "no envelope" exactly
    as designed, and the two things meant to carry the miss both failed: the
    SKILL.md failure-note instruction is a sentence the model may or may not
    follow, and it did not -- it composed an alert instead and sent it;
    and the ``no_send_attempted`` pager cannot fire on a run that DID send. An instruction to the model is not a control. So the note is now
    RENDERED and dispatched by the gate on the same out-of-turn path as a real
    digest, and the model composes nothing either way.

    Deliberately connector-free: recipients come from the authored
    ``escalation.red_flag_recipients`` (else ``case_alert_routing.
    fallback_recipients``), which is the same central-triage leg routing.py
    resolves without touching staff data. A run that cannot read matters can
    still read its own customer.yaml.

    Returns {} and writes nothing when there is nobody authored to tell, or
    when render.py itself will not load. Both are honest fail-closed floors:
    the first has no delivery address, the second cannot produce the authored
    text and must NOT invent a substitute. In both cases the EMITTED_WAKE row
    pre_run now always writes is what makes the slot visible.
    """
    try:
        render = helpers.load_sibling(skill, anchor, "render.py", render_module)
        if render is None:
            return {}
        customer_yaml = helpers.load_customer_yaml(customer_yaml_path)
        esc = customer_yaml.get("escalation") or {}
        if not isinstance(esc, dict):
            return {}
        routing_block = esc.get("case_alert_routing") or {}
        recipients = [
            str(r).strip() for r in (esc.get("red_flag_recipients") or []) if isinstance(r, str) and str(r).strip()
        ]
        leg = "central"
        if not recipients and isinstance(routing_block, dict):
            recipients = [
                str(r).strip()
                for r in (routing_block.get("fallback_recipients") or [])
                if isinstance(r, str) and str(r).strip()
            ]
            leg = "fallback"
        if not recipients:
            return {}

        body = render.FAILURE_NOTE
        envelope = {
            "skill": skill,
            "render_mode": render_mode,
            "started_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "dispatches": [
                {
                    "recipients": recipients,
                    "cc": [],
                    "routing_leg": leg,
                    "subject": render.FAILURE_NOTE_SUBJECT,
                    "full_body": body,
                    # No degraded rung below a one-line note: skeleton IS the
                    # note. The overlay's full -> skeleton ladder therefore
                    # cannot turn this into something shorter and vaguer.
                    "skeleton_body": body,
                    "body_sha256_full": helpers.canonical_body_sha256(body),
                    "body_sha256_skeleton": helpers.canonical_body_sha256(body),
                    # Nothing was raised, so nothing is appended. A `fired`
                    # append here would record an escalation that never
                    # happened.
                    "appends": [],
                }
            ],
            "unroutable": [],
            "memo_matters": [],
            "in_turn": [],
            "failure_note_reason": reason,
        }
        if not helpers.write_dispatch_envelope(skill, envelope):
            return {}
        note_sha = helpers.canonical_body_sha256(body)
        return {
            "render_mode": render_mode,
            # The wake's half of the hash join, exactly as the decision path
            # stamps it. Without it every failure note graded `no_wake_hash`
            # on the reconciler (pilot-smokeball 2026-10-03..05): a hold no
            # later deploy could clear, because the row is already written.
            "body_sha256": [{"body_sha256_full": note_sha, "body_sha256_skeleton": note_sha}],
            "dispatch_expected": True,
            "dispatch_count": 1,
            "dispatch_variant": "failure_note",
            "failure_note_reason": reason,
            "routing_legs": {leg: 1},
        }
    except Exception as exc:  # noqa: BLE001 — the envelope is optional; the wake is not
        sys.stderr.write("[pre_run] failure-note envelope write failed (" + str(exc) + ")\n")
        return {}


def render_failure_note(basis: str, load_sibling, envelope_module: str) -> dict:
    """Write the failure-note envelope so the turn has a rendered body to
    deliver instead of a gap to fill. {} when it could not be written (no
    authored recipient, or render.py unavailable) -- an honest fail-closed
    floor, and the row below is then what makes the slot visible."""
    try:
        envelope_mod = load_sibling("dispatch_envelope.py", envelope_module)
        if envelope_mod is None:
            return {}
        return envelope_mod.write_failure_note_envelope(reason=basis) or {}
    except Exception as exc:  # noqa: BLE001 — observability never gates the wake
        sys.stderr.write("[pre_run] blind-wake failure note failed (" + str(exc) + ")\n")
        return {}


def write_row(
    basis: str,
    *,
    writer_factory,
    skill_name: str,
    next_scheduled_at: str,
    extra: dict,
) -> None:
    """Best-effort ``EMITTED_WAKE`` row for a wake with no decision behind it."""
    if basis in UNWRITABLE_BASES:
        return
    try:
        writer = writer_factory()
        if writer is None:
            return
        _run_to_completion(
            lambda: writer.write_emitted_wake(
                skill_name=skill_name,
                # No decision means no inputs digest to stamp. Empty is the
                # honest value; a fabricated digest would make a blind tick
                # look like it had read something.
                pre_run_inputs=b"",
                decision_basis=basis,
                next_scheduled_at=next_scheduled_at,
                extra_metadata={"blind_wake": True, **extra},
            )
        )
    except Exception as exc:  # noqa: BLE001 — observability never gates the wake
        sys.stderr.write("[pre_run] blind-wake row failed (" + str(exc) + ")\n")


def _run_to_completion(coro_factory) -> None:
    """Drive the writer's coroutine whether or not an event loop is running.

    ``ledger_unavailable_fail_open`` fires INSIDE ``run_once``, which
    ``main`` drives under ``asyncio.run``; a bare ``asyncio.run`` there
    raises ``RuntimeError`` (cannot be called from a running event loop),
    the ``except`` above swallows it, and the one row this module exists to
    write is never written. With a loop running, the coroutine is driven on
    a worker thread with its own loop and joined; the join blocks the
    calling loop for as long as the writer does, which is the same bound
    the decision path already accepts (the broker heartbeat timeout).
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        asyncio.run(coro_factory())
        return
    outcome: dict = {}

    def _worker() -> None:
        try:
            asyncio.run(coro_factory())
        except BaseException as exc:  # noqa: BLE001 — re-raised on the caller's thread
            outcome["error"] = exc

    thread = threading.Thread(target=_worker, name="blind-wake-row", daemon=True)
    thread.start()
    thread.join()
    if "error" in outcome:
        raise outcome["error"]
