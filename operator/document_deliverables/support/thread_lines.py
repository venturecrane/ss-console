"""The lines ``row_tools thread`` prints for the messages of a conversation, and which of them are the lead's.

One ``MESSAGE`` line per message, oldest first: its id, time, sender, who sent it (``ours``: this mailbox, by the
Operator or by hand; ``theirs``; ``unknown`` when the seat does not say), then its marks: ``queued-as-its-own-request``
for one the Operator took as a request of its own (its own task answers it, unless that task came back to this
conversation: :func:`ours_to_answer`), and for one of ours which email it answered. What each mark means is printed
after the lines (tool_says ``after_thread``)."""

from __future__ import annotations

from email.utils import parseaddr
from pathlib import Path
from typing import Any

from document_deliverables.support import still_ours
from document_deliverables.seat.calls.seat_calls import SeatCall
from document_deliverables.support.tool_says import ANSWERS_MARK, QUEUED_MARK


def _ref(value: Any) -> str:
    return str(value or "").strip().strip("<>").lower()


def ours_to_answer(seat: SeatCall, home: Path, msgs: list[dict[str, Any]]) -> set[str]:
    """The queued emails that are this lead's all the same: the request of another open row of the conversation (a
    task that came back to the workspace, its task here and its conversation the same), read from the seat only when
    one is queued."""
    from document_deliverables.support.handed_task import CONVERSATION
    from document_deliverables.support.row_tools import own_task

    queued = {_ref(m.get("internet_message_id")) for m in msgs if m.get("queued") is True}
    try:
        key = (home / CONVERSATION).read_text(encoding="utf-8").strip()
    except OSError:
        return set()
    if not queued - {""} or not home.parent.is_dir():
        return set()
    ops_home, refs = still_ours.ops_home(home), set()
    for h in home.parent.iterdir():
        try:
            same = h != home and (h / CONVERSATION).read_text(encoding="utf-8").strip() == key
        except OSError:
            same = False
        if same and own_task(ops_home, h.name) and isinstance(got := still_ours.read(seat, h.name), dict):
            refs.add(_ref(got.get("request_ref")))
    return queued & refs


def queued(m: dict[str, Any], ours: set[str]) -> bool:
    return m.get("queued") is True and _ref(m.get("internet_message_id")) not in ours


def messages(msgs: list[dict[str, Any]], ours: set[str]) -> list[str]:
    """One ``MESSAGE`` line per message, oldest first, each id once."""
    seen: set[str] = set()
    out: list[str] = []
    for m in sorted(msgs, key=lambda m: str(m.get("received_at") or "")):
        mid = str(m.get("graph_message_id") or m.get("internet_message_id") or "")
        if mid and mid not in seen:
            seen.add(mid)
            who = "unknown" if not isinstance(m.get("ours"), bool) else ("ours" if m["ours"] else "theirs")
            mark = f" {QUEUED_MARK}" if queued(m, ours) else ""
            out.append(f"MESSAGE {mid} {m.get('received_at') or '-'} {_address(m)} {who}{mark}{_answered(m)}")
    return out


def _answered(m: dict[str, Any]) -> str:
    """Which email one of our messages answered, as the seat recorded it; nothing from a seat that does not say."""
    if m.get("ours") is not True or "answers" not in m:
        return ""
    return f" {ANSWERS_MARK} {m['answers']}" if m["answers"] else f" {ANSWERS_MARK}-which-email-unknown"


def _address(m: dict[str, Any]) -> str:
    return parseaddr(str(m.get("sender") or ""))[1].lower() or "-"
