"""The casework reply tool: a person's plain-word answer to an Operator list.

The spec is ss-console ``docs/specs/operator/case-manager-deadline-work.md``.
One tool is left of the case-manager set, and it takes no identifier from the
model:

* ``reply_verdicts``. It resolves a verified reply's thread to the raise rows the
  broker stamped, has the reply read line by line (``shared.reply_reader``),
  writes ``approved`` / ``held`` rows and queues the approved writes. The
  number-to-task map is code; the model never supplies an id. A thread that
  holds no casework rows falls through to ``escalation_reply_ack``, so one tool
  serves every reply, the deadline digest's "done with 1" among them.

The task review (``casework_finish``), the date-prep brief (``casework_brief``)
and its step record (``casework_step_done``) were removed 2026-11-10 with the
two routines they served, which no seat ever switched on.

A line the reader is unsure of, a reply it could not read, and a thread that
carries two lists write nothing. The reply says so and asks nothing.
"""

from __future__ import annotations

from typing import Any

from .casework_reply import reply_verdicts
from .casework_rules import ledger_path

EMPTY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {},
    "required": [],
    "additionalProperties": False,
}

REPLY_DESCRIPTION = (
    "Record a person's plain-word reply to an Operator email (a task review, a "
    "date-prep brief, or a deadline digest), in whatever words they used. Takes NO "
    "arguments: the reply, its sender, the email it answers and the numbered lines "
    "are read from the verified inbound message and the ledger. If it returns writes_queued, make that many "
    "mcp_smokeball_update_task calls (the arguments are filled in for you) and call "
    "reply_verdicts again. If it returns steps_to_run, run each step's skill on that "
    "matter with those params. Send confirmation_text back verbatim, and nothing "
    "when it is empty. A status of not_an_answer means the email is not about the "
    "list: handle it as any other email."
)


__all__ = [
    "EMPTY_SCHEMA",
    "REPLY_DESCRIPTION",
    "ledger_path",
    "reply_verdicts",
]
