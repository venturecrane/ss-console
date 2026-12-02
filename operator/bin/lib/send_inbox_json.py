"""The --json row for one ``reconcile-sends.py`` inbox report (the --json output).

Factored out of ``operator/bin/reconcile-sends.py`` verbatim (module-size
ratchet); that script re-exports :func:`report_dict`, so callers and tests read
it from there unchanged.
"""

from __future__ import annotations

from typing import Any

from . import send_verify


def report_dict(r: Any) -> dict:
    """--json shape for one inbox. Field-by-field on purpose: what is listed
    here is ALL that can leave the process, and the phase-4 halves come from
    send_verify.as_dicts, whose own emission is hash-only by construction."""
    bv, inv, prop = send_verify.as_dicts(r.body_verdicts, r.invariant_findings, r.invariant_proposals)
    return {
        "inbox": r.inbox,
        "slug": r.slug,
        "channel": r.channel,
        "sent_total": r.sent_total,
        "matched_exact": r.matched_exact,
        "matched_tool_path": r.matched_tool_path,
        "matched_broker": r.matched_broker,
        "baselined": r.baselined,
        "held": r.held,
        "paused": r.paused,
        "unaccounted": [
            {
                "message_id": m.get("message_id"),
                "timestamp": m.get("timestamp"),
                "to": m.get("to"),
                "subject": m.get("subject"),
            }
            for m in r.unaccounted
        ],
        "body_verdicts": bv,
        "invariant_findings": inv,
        "invariant_proposals": prop,
        # Two counted metrics (claims review 2026-09-04, B3): before the overlay
        # pin that writes the skill_name column, attributed_by_hash > 0; after
        # it, attributed_by_skill > 0 and attributed_by_hash == 0. A column
        # regression is a number moving here, not a detail string going quiet.
        **send_verify.attribution_counts(r.body_verdicts),
    }
