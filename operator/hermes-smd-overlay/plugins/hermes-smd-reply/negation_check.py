"""Step 5c of the relay (2026-12-03): a reply to firm staff never contradicts
them, and never denies filed work that code has not checked.

``relay_checks.body_and_facts`` calls :func:`negation_held` after step 5b (the
question check). The decision is ``shared.filed_claims``: a sentence telling
the person their words did not come from us, that they are mistaken, that a
job did not complete or failed, or that nothing was filed, is held; a
sentence saying something is not filed yet is held unless the thread holds a
job the filed record does not show filed (the broker's ``thread_recent``
``unfiled``, read from each job's row, its delivery proof and the case
system's own write record, ``workspace_broker/filed_record.py``). The model is told to redraft
from the thread so far or to send ``LOOK_INTO`` alone; past the cap it is told
to send exactly that line, which pages SMD when it goes.

Not checked, as in 5b: a bound reply (code's words), a reply to SMD's own
address and a seat of any other vertical. Like ``question_check``, the plugin
drops and re-imports this module on every load, so its counter is that load's.
"""

from __future__ import annotations

import sys
from types import ModuleType
from typing import Any

from shared import filed_claims

from . import held_notice

_PACKAGE = __name__.rpartition(".")[0]
_plugin: ModuleType = sys.modules[_PACKAGE]
_NEGATION_HOLDS = held_notice.HoldCounter()

#: The hold reason (``shared.reply_hold_reasons``).
NEGATION_HOLD_REASON = "filed_negation"
_NO_MESSAGE_ID = "<no message id>"


def _reader(origin: Any) -> filed_claims.Read:
    """The broker's filed record of this email's thread. A module
    attribute's call, so a test stands in."""

    def read() -> dict[str, Any]:
        graph_id = str(getattr(origin, "message_id", "") or "")
        if not graph_id:
            raise LookupError("no email id to read the thread by")
        return _broker().thread_recent(graph_id)

    return read


def _broker() -> Any:
    from shared.jobs_client import JobsBrokerClient

    return JobsBrokerClient()


def negation_held(
    cfg: Any, origin: Any, bound: Any, reply_to: Any, send_text: str, send_html: str
) -> bool:
    """Step 5c: hold a reply that contradicts the person or denies filed work
    without proof. False to go on."""
    hold = filed_claims.hold(
        cfg.vertical,
        bound is not None,
        reply_to,
        send_text,
        send_html,
        _reader(origin),
        lambda: _NEGATION_HOLDS.note(origin.message_id or _NO_MESSAGE_ID),
    )
    if hold is not None:
        _plugin._held(NEGATION_HOLD_REASON, origin, rule=hold[0], _detail=hold[1])
    return hold is not None


__all__ = ["NEGATION_HOLD_REASON", "negation_held"]
