"""How SMD's review of a held records reply ends (ADR 0102): a rejected or
expired row closed with its REPLY_HELD row (``close``), or a released one
finished after its first part went (``finish``): the rest of its files, then
the row sent, or failed when a later part did not go.

The plugin's ``_review_one`` decides which, and sends the first part; this
module is what follows. Plugin names are read through ``_plugin`` at call time,
as ``relay_checks`` reads them (its docstring says why).
"""

from __future__ import annotations

import sys
from types import ModuleType
from typing import Any

from shared import inbound, matter_file_reply, matter_file_review

from . import working_drafts

_PACKAGE = __name__.rpartition(".")[0]
#: The plugin module this copy serves (see ``relay_checks._plugin``).
_plugin: ModuleType = sys.modules[_PACKAGE]


def close(
    row: dict[str, Any], word: str, origin: inbound.InboundOrigin, matter_ref: str | None
) -> None:
    """A rejected or expired review row: closed, with its REPLY_HELD row."""
    status = matter_file_review.closed_status(word)
    # A reject's cause (wrong_file, wrong_pages, ...) rides on its audit row.
    why = matter_file_review.finish_claimed(row, status)
    _plugin._emit_reply_event(
        action_type="REPLY_HELD",
        metadata={
            "reason": f"matter_files_review_{status}",
            **({"reject_reason": why} if why else {}),
            "review_id": row.get("id"),
            # The email the reply answers, so an expired review's page
            # names that request (A&P 2026-11-03: "no request linked").
            **({"message_id": origin.message_id} if origin.message_id else {}),
        },
        session_id=str(row.get("session_id") or "") or None,
        matter_ref=matter_ref,
    )


def finish(
    row: dict[str, Any],
    prepared: matter_file_reply.Prepared,
    origin: inbound.InboundOrigin,
    *,
    session_id: str,
    matter_ref: str | None,
) -> None:
    """After a release's first part: the rest of its files, then the row sent,
    or failed when a later part did not go."""
    failed = ""
    if len(prepared.batches) > 1:
        failed = _plugin._send_file_continuations(
            prepared, origin, session_id=session_id, matter_ref=matter_ref, asker_only=True
        )
    if failed:
        # A later part did not go (told and paged above): the row ends failed, never sent,
        # so the records lane's watch records the job failed rather than delivered with
        # files missing (review item 9, 2026-12-09). It is never resent from this state.
        matter_file_review.finish(row, matter_file_review.STATUS_FAILED, note=failed)
        return
    # Marked sent, and its working drafts (the held ones it superseded
    # included) leave the Drafts folder (working_drafts.finish_sent).
    working_drafts.finish_sent(row, _plugin._discard_drafts)
