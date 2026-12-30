"""The first look at the slot's other new emails, those whose names say nothing of an offer: ONE direct call that asks
of each whether it moves a money position between the two sides (briefs/sift_v1.txt). The seat makes a yes a document
the next slot's readers get (runners/tasks/tasks/negotiation/look.py, which also cuts each email to size).

IT NEVER COSTS THE READERS ANYTHING THEY NEED. Its expected cost comes off what the documents are fitted to; when no
matter would then fit, no email is asked about. An email that gets no answer is left out of the record and waits on the
seat for the next slot: one past what a call can carry, all of them when the call gives nothing usable, and all of them
on a workspace that cannot make direct calls. What is kept of the answers is each email's file id and yes or no.
"""

from __future__ import annotations

from typing import Any

from packs.law_ca.chronology import common, direct
from packs.law_ca.negotiation import batches

EMAILS, ANSWER = "emails.json", "looked.json"
KEY = "look"


def taken(emails: list[dict[str, Any]], most_chars: int, left: int) -> list[dict[str, Any]]:
    """The emails one call asks about, in the seat's order: as many as it can carry; none when it could not be paid."""
    out: list[dict[str, Any]] = []
    for e in emails:
        if cost_chars([*out, e]) > most_chars:
            break
        out.append(e)
    return out if cost(out) <= left else []


def cost_chars(emails: list[dict[str, Any]]) -> int:
    return sum(len(str(e["text"])) + batches.ENTRY_ROOM for e in emails)


def cost(emails: list[dict[str, Any]]) -> int:
    """What asking about them is expected to cost, in micros."""
    return batches.estimate_micros([cost_chars(emails)], 1)


def kept(ctx: Any, emails: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The call's one input kept, and whose each number is."""
    if not emails:
        return None
    said = [{"n": n, "email": str(e["text"])} for n, e in enumerate(emails, start=1)]
    return {"ref": common.keep_json(ctx, EMAILS, said), "file_ids": [str(e["file_id"]) for e in emails]}


def answers(said: Any, file_ids: list[str]) -> dict[str, bool | None]:
    """Each answered email's yes or no; None for an answer that is neither, or both."""
    rows = said.get("emails") if isinstance(said, dict) else None
    out: dict[str, bool | None] = {}
    for row in rows if isinstance(rows, list) else []:
        n = row.get("n") if isinstance(row, dict) else None
        if type(n) is not int or not 1 <= n <= len(file_ids):
            continue
        moves, fid = row.get("moves"), file_ids[n - 1]
        moves = moves if isinstance(moves, bool) else None
        out[fid] = moves if out.get(fid, moves) is moves else None
    return out


def look(ctx: Any, asked: dict[str, Any] | None, brief: str, timeout_s: int) -> tuple[dict[str, bool | None], int]:
    """The answers, and what the call cost. No usable answer is no answer: never asked twice in one slot."""
    if not asked:
        return {}, 0
    reply = direct.work(ctx, KEY, brief, reads=[common.ref(asked["ref"], EMAILS)], answer=ANSWER, timeout_s=timeout_s,
                        max_cost_micros=None, direct=True)  # fmt: skip
    return answers(common.json_out(ctx, reply, ANSWER), asked["file_ids"]), common.usage(reply)


__all__ = ["ANSWER", "EMAILS", "KEY", "answers", "cost", "kept", "look", "taken"]
