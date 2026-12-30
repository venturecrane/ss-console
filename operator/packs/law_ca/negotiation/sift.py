"""The first look at the slot's other new emails, those whose names say nothing of an offer: direct calls, each of
at most ``EACH`` emails, that ask of each whether it moves a money position between the two sides
(briefs/sift_v1.txt). The seat makes a yes a document the next slot's readers get
(runners/tasks/tasks/negotiation/look.py, which also cuts each email to size).

IT NEVER COSTS THE READERS ANYTHING: the matters are fitted first, and it asks about as many emails as what is left
pays for. The record names every email asked about: yes (also for an answer that is neither yes nor no, or both), no,
or null when the call gave no answer for it, which the seat counts as a try. An email not asked about is not in it
and waits on the seat: one past the money, and all of them on a workspace that cannot make direct calls. What is kept
of the answers is each email's file id and yes or no.
"""

from __future__ import annotations

from typing import Any

from packs.law_ca.chronology import common, direct
from packs.law_ca.negotiation import batches

EMAILS, ANSWER = "emails.json", "looked.json"
KEY = "look"
#: The most emails one call is asked about: few enough that a short refusal among long emails is not passed over.
EACH = 20


def taken(emails: list[dict[str, Any]], most_chars: int, left: int) -> list[list[dict[str, Any]]]:
    """The emails asked about, in the seat's order, by the call that asks: as many as ``left`` pays for."""
    out: list[list[dict[str, Any]]] = []
    for e in emails:
        if sum(cost(call) for call in out) + cost([e]) > left:
            break
        if not out or len(out[-1]) == EACH or cost_chars([*out[-1], e]) > most_chars:
            out.append([])
        out[-1].append(e)
    return out


def cost_chars(emails: list[dict[str, Any]]) -> int:
    return sum(len(str(e["text"])) + batches.ENTRY_ROOM for e in emails)


def cost(emails: list[dict[str, Any]]) -> int:
    """What asking about them is expected to cost, in micros."""
    return batches.estimate_micros([cost_chars(emails)], 1)


def kept(ctx: Any, calls: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Each call's one input kept, and whose each number is."""
    out = []
    for c, emails in enumerate(calls, start=1):
        said = [{"n": n, "email": str(e["text"])} for n, e in enumerate(emails, start=1)]
        ref = common.keep_json(ctx, f"emails-{c}.json", said)
        out.append({"ref": ref, "file_ids": [str(e["file_id"]) for e in emails]})
    return out


def answers(said: Any, file_ids: list[str]) -> dict[str, bool | None]:
    """Each email's yes or no, a yes for an answer that is neither, or both; None for one with no answer."""
    rows = said.get("emails") if isinstance(said, dict) else None
    out: dict[str, bool | None] = dict.fromkeys(file_ids)
    for row in rows if isinstance(rows, list) else []:
        n = row.get("n") if isinstance(row, dict) else None
        if type(n) is not int or not 1 <= n <= len(file_ids):
            continue
        fid = file_ids[n - 1]
        out[fid] = bool(out[fid]) or row.get("moves") is not False
    return out


def look(ctx: Any, call: dict[str, Any], c: int, brief: str, timeout_s: int) -> tuple[dict[str, bool | None], int]:
    """The answers of call ``c``, and what it cost. Never asked twice in one slot."""
    reply = direct.work(ctx, f"{KEY}:{c}", brief, reads=[common.ref(call["ref"], EMAILS)], answer=ANSWER,
                        timeout_s=timeout_s, max_cost_micros=None, direct=True)  # fmt: skip
    return answers(common.json_out(ctx, reply, ANSWER), call["file_ids"]), common.usage(reply)


__all__ = ["ANSWER", "EACH", "EMAILS", "KEY", "answers", "cost", "kept", "look", "taken"]
