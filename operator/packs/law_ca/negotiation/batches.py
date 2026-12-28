"""The negotiation watch's documents packed into read batches by size as well as by count. Pure: no ctx, no I/O.

Every read of a batch is ONE model call carrying the batch's index and every one of its texts, so a batch must fit
one call: under the model's context window and under one read's ceiling. A batch was once cut by count alone
(twenty documents), and a slot whose few documents were very long sent a request larger than the model takes; the
call was refused, the read left nothing, and the job ended ``work_failed`` with nothing read.

So a batch holds at most ``count`` documents AND at most ``budget`` characters of text, its index included. A
document whose text alone is over the budget is read in PARTS, cut where its numbered messages begin (the seat's
``messages.render`` starts each with a line ``=== MESSAGE <n> | ...``), each part its own index entry carrying
the document's file id and the range of message numbers it holds. Message numbers are never renumbered: a read
names the document's own message number, which is the number the seat's deciding code reads
(runners/jobs/jobs/negotiation/decide.py). One message longer than a whole part is cut at its line breaks
(paragraphs first), every piece led by that message's own header line, so a sentence a read quotes from a piece
is still in that message's text.

Every later part of a saved email starts with that email's own message again, when it is small: a part that holds
only its attached letter would otherwise show nothing that sent it.
"""

from __future__ import annotations

import json
import re
from typing import Any

#: The measured size of the text a read call carries: 1,271,531 characters of request were billed as about
#: 720,000 input tokens (a first read at $4 per million input tokens cost $2.89, 2026-12-23), so about 1.77
#: characters a token.
CHARS_PER_TOKEN = 1.77
#: The read model's price of one input token, in micros ($4 per million).
INPUT_MICROS_PER_TOKEN = 4
#: How much of a read's ceiling a batch may fill: the rest is room for the brief, the answer, and documents that
#: count more tokens a character than the ones measured.
SAFETY = 0.9
#: A cached read's price as a share of an uncached one's: the first read of a batch writes the cache (1.25 times
#: the input price), the second and third read it (0.1 times). Used only to estimate a job before it reads.
CACHE_WRITE, CACHE_READ = 1.25, 0.1
#: What a document's index entry and its file's header line add to a batch, beyond its text.
ENTRY_ROOM = 64
#: Room kept in a part for its index entry, so one part alone always fits a batch.
PART_ROOM = 2_000

#: The longest first message repeated at the start of a document's later parts, as a share of a part.
REPEAT = 0.1
_EMAIL = "=== MESSAGE 0 | email |"

#: Where a rendered message begins (messages.render): its number is the group.
_HEAD = re.compile(r"^=== MESSAGE (\d+) \| ", re.MULTILINE)


def budget(ceiling_micros: int) -> int:
    """The characters one read's batch may carry under a read ceiling of ``ceiling_micros``: the tokens the ceiling
    buys at the input price, at the measured characters a token, less the safety margin. At a $3 ceiling: 750,000
    tokens, about 1,327,500 characters, 1,194,750 with the margin (about 675,000 tokens, inside the model's
    context window as well)."""
    return int(ceiling_micros / INPUT_MICROS_PER_TOKEN * CHARS_PER_TOKEN * SAFETY)


def estimate_micros(batch_chars: list[int], reads: int) -> int:
    """What the reads of batches of these sizes are expected to cost: per batch, its first read at the cache-write
    price and each later read at the cache-read price."""
    per_char = INPUT_MICROS_PER_TOKEN / CHARS_PER_TOKEN
    share = CACHE_WRITE + CACHE_READ * max(reads - 1, 0)
    return int(sum(c * per_char * share for c in batch_chars))


def _messages(text: str, count: int) -> list[tuple[int, str]]:
    """The rendered text as ``(message number, its text)``, cut only at the headers numbered 0, 1, 2 ... in order
    (a header line quoted inside a message's body is not a cut). A text with no such header is one piece."""
    starts: list[tuple[int, int]] = []
    for m in _HEAD.finditer(text):
        if int(m.group(1)) == len(starts) and len(starts) < max(count, 0):
            starts.append((len(starts), m.start()))
    if not starts:
        return [(0, text)]
    ends = [s for _n, s in starts[1:]] + [len(text)]
    return [(n, text[s:e].rstrip("\n")) for (n, s), e in zip(starts, ends, strict=True)]


def _cut(piece: str, size: int) -> list[str]:
    """One message's text cut into pieces of at most ``size`` characters, each led by the message's header line:
    at blank lines where it can, else at line breaks, else (one line longer than a piece) at the size itself."""
    head, _nl, body = piece.partition("\n")
    room = max(size - len(head) - 1, 1)
    out: list[str] = []
    while len(body) > room:
        at = body.rfind("\n\n", 0, room)
        if at <= 0:
            at = body.rfind("\n", 0, room)
        if at <= 0:
            at = room
        out.append(body[:at])
        body = body[at:].lstrip("\n")
    out.append(body)
    return [f"{head}\n{b}" for b in out]


def parts(text: str, count: int, size: int) -> list[dict[str, Any]]:
    """A document's rendered text as the parts a read takes, each ``{"text", "first", "last"}`` (the message
    numbers it holds, both ends included) and at most ``size`` characters. A text that fits is one part."""
    if len(text) <= size:
        return [{"text": text, "first": 0, "last": max(count - 1, 0)}]
    whole = _messages(text, count)
    first = whole[0][1] + "\n\n" if text.startswith(_EMAIL) and len(whole[0][1]) <= size * REPEAT else ""
    size -= len(first)
    pieces = [(n, p) for n, said in whole for p in (_cut(said, size) if len(said) > size else [said])]
    out: list[dict[str, Any]] = []
    held: list[tuple[int, str]] = []
    used = -2
    for n, p in pieces:
        if held and used + 2 + len(p) > size:  # 2: the blank line that joins two messages
            out.append(_part(held))
            held, used = [], -2
        held.append((n, p))
        used += 2 + len(p)
    out.append(_part(held))
    return out[:1] + [{**p, "text": first + p["text"]} if p["first"] else p for p in out[1:]]


def _part(held: list[tuple[int, str]]) -> dict[str, Any]:
    return {"text": "\n\n".join(t for _n, t in held), "first": held[0][0], "last": held[-1][0]}


def entries(planned: list[dict[str, Any]], size: int) -> list[tuple[dict[str, Any], str]]:
    """Every planned document as the readers' index entries and their texts, in plan order, numbered 1, 2, 3 ...:
    a document that fits as it was, one over ``size`` as its parts, each marked ``part``/``parts`` and the
    ``first_message``/``last_message`` it holds."""
    out: list[tuple[dict[str, Any], str]] = []
    for doc in planned:
        count = int(doc["messages"])
        base = {
            "file_id": str(doc["file_id"]), "name": str(doc["name"]), "matter": str(doc.get("matter") or ""),
            "messages": count, "sha256": str(doc.get("sha256") or ""), "plaintiffs": list(doc.get("plaintiffs") or []),
        }  # fmt: skip
        cut = parts(str(doc["text"]), count, size - PART_ROOM)
        for i, p in enumerate(cut, start=1):
            n = len(out) + 1
            entry = {"doc": n, "file": f"doc-{n}.txt", **base}
            if len(cut) > 1:
                entry |= {"part": i, "parts": len(cut), "first_message": p["first"], "last_message": p["last"]}
            out.append((entry, p["text"]))
    return out


def weight(entry: dict[str, Any], text: str) -> int:
    """What one entry adds to a batch's call: its text, its index entry and its file's header line."""
    return len(text) + len(json.dumps(entry, ensure_ascii=False)) + ENTRY_ROOM


def pack(items: list[tuple[dict[str, Any], str]], count: int, size: int) -> list[list[tuple[dict[str, Any], str]]]:
    """The entries in order, cut into batches of at most ``count`` entries and ``size`` characters each (an entry
    over the size alone, which ``entries`` never makes, is a batch of its own)."""
    out: list[list[tuple[dict[str, Any], str]]] = []
    held: list[tuple[dict[str, Any], str]] = []
    used = 0
    for entry, text in items:
        w = weight(entry, text)
        if held and (len(held) >= count or used + w > size):
            out.append(held)
            held, used = [], 0
        held.append((entry, text))
        used += w
    if held:
        out.append(held)
    return out


__all__ = ["CHARS_PER_TOKEN", "budget", "entries", "estimate_micros", "pack", "parts", "weight"]
