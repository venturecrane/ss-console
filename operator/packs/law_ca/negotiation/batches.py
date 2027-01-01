"""What each read of the negotiation watch is given: one matter a call, fitted to the call and to the job's cap.
Pure: no ctx, no I/O.

A MATTER is its new documents, always, and then its earlier ones from the newest back, whole files only, until
``MATTER_CHARS`` characters. A message longer than ``LONG`` keeps its first ``FIRST`` characters and its last
``LAST``, with a line between them that says how many were cut: an offer is in a letter's words, never in the
middle of a records print. These are the sizes the readers' instructions were tried on. What a reader quotes is
still checked against the full text, by the seat.

A BATCH is what one call carries: ONE matter, never two, its index numbering its documents from 1. A matter whose
new documents alone are more than one call can carry (``budget``) is read over several batches: a
document over the budget in PARTS, cut where its numbered messages begin (the seat's ``messages.render`` starts
each with a line ``=== MESSAGE <n> | ...``), each part its own index entry with the document's file id. Message
numbers are never renumbered: they are the numbers the seat checks against. One message longer than a whole
part is cut at its line breaks, every piece led by that message's own header line, and every later part of a
saved email starts with that email's own message again, when it is small: a part that holds only its attached
letter would otherwise show nothing that sent it.

THE CAP (``fit``). When the reads are expected to cost more than the job may spend, earlier documents are left out
first, from the last matter back and the oldest first; then whole matters are left for the next sitting. A matter
whose earlier emails are asked about first (sift.py) is fitted without them, and gains what moved money (``joined``)
out of what is then left.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

#: The measured size of the text a read call carries: 1,271,531 characters of request were billed as about
#: 720,000 input tokens (a first read at $4 per million input tokens cost $2.89, 2026-12-23), so about 1.77
#: characters a token.
CHARS_PER_TOKEN = 1.77
#: The read model's price of one input token, in micros ($4 per million).
INPUT_MICROS_PER_TOKEN = 4
#: And of one output token ($20 per million).
OUTPUT_MICROS_PER_TOKEN = 20
#: How much of a read's ceiling a batch may fill: the rest is room for the brief, the answer, and documents that
#: count more tokens a character than the ones measured.
SAFETY = 0.9
#: A cached read's price as a share of an uncached one's: the first read of a batch writes the cache (1.25 times
#: the input price), each later one reads it (0.1 times). Used only to estimate a job before it reads.
CACHE_WRITE, CACHE_READ = 1.25, 0.1
#: What a document's index entry and its file's header line add to a batch, beyond its text.
ENTRY_ROOM = 64
#: Room kept in a part for its index entry, so one part alone always fits a batch.
PART_ROOM = 2_000

#: The longest first message repeated at the start of a document's later parts, as a share of a part.
REPEAT = 0.1
#: The most characters of one matter's documents, and the longest message and what is kept of it (the docstring).
MATTER_CHARS = 400_000
LONG, FIRST, LAST = 30_000, 20_000, 5_000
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


def shortened(text: str, count: int) -> str:
    """A document's rendered text with every message longer than ``LONG`` cut down (the module's docstring)."""
    if len(text) <= LONG:
        return text
    out = []
    for _n, said in _messages(text, count):
        head, _nl, body = said.partition("\n")
        if len(body) > LONG:
            body = f"{body[:FIRST]}\n[CUT: {len(body) - FIRST - LAST} characters]\n{body[-LAST:]}"
        out.append(f"{head}\n{body}")
    return "\n\n".join(out)


@dataclass
class Matter:
    """One matter as it is read: its new documents, and its earlier ones, newest first."""

    id: str
    new: list[dict[str, Any]] = field(default_factory=list)
    earlier: list[dict[str, Any]] = field(default_factory=list)

    @property
    def documents(self) -> list[dict[str, Any]]:
        return [*self.new, *self.earlier]


def matters_of(documents: list[dict[str, Any]]) -> list[Matter]:
    """The laid-out documents by matter, in the order of each matter's first new document, long messages cut,
    and the earlier ones kept to ``MATTER_CHARS``."""
    out: dict[str, Matter] = {}
    for doc in documents:
        if not doc.get("earlier"):
            text = shortened(str(doc["text"]), int(doc["messages"]))
            mid = str(doc["matter"])
            out.setdefault(mid, Matter(mid)).new.append({**doc, "text": text})
    used = {mid: sum(len(d["text"]) for d in m.new) for mid, m in out.items()}
    full: set[str] = set()
    for doc in documents:
        mid = str(doc["matter"])
        if not doc.get("earlier") or mid not in out or mid in full:
            continue
        text = shortened(str(doc["text"]), int(doc["messages"]))
        if used[mid] + len(text) > MATTER_CHARS:
            full.add(mid)  # whole files, from the newest back, until the limit
            continue
        used[mid] += len(text)
        out[mid].earlier.append({**doc, "text": text})
    return list(out.values())


def joined(m: Matter, found: list[dict[str, Any]]) -> Matter:
    """The matter with the earlier documents ``found`` besides its own, each before the first one saved on an earlier
    day, kept to ``MATTER_CHARS`` as any matter's are."""
    earlier = list(m.earlier)
    for doc in sorted(found, key=lambda d: str(d.get("saved") or ""), reverse=True):
        day = str(doc.get("saved") or "")
        at = next((n for n, e in enumerate(earlier) if str(e.get("saved") or "") < day), len(earlier))
        earlier.insert(at, doc)
    (full,) = matters_of([*m.new, *earlier])
    return full


#: One document, or a part of one, as a read gets it: its index entry and its text.
Item = tuple[dict[str, Any], str]


def _items(doc: dict[str, Any], size: int) -> list[Item]:
    """A document's index entry and text: one that fits ``size`` as it is, a longer one as its parts, each marked
    ``part``/``parts`` and the ``first_message``/``last_message`` it holds."""
    count = int(doc["messages"])
    base = {"file_id": str(doc["file_id"]), "name": str(doc["name"]), "matter": str(doc["matter"]), "messages": count,
            "sha256": str(doc.get("sha256") or ""), **({"earlier": True} if doc.get("earlier") else {})}  # fmt: skip
    cut = parts(str(doc["text"]), count, size)
    if len(cut) == 1:
        return [(base, cut[0]["text"])]
    return [
        ({**base, "part": i, "parts": len(cut), "first_message": p["first"], "last_message": p["last"]}, p["text"])
        for i, p in enumerate(cut, start=1)
    ]


def weight(entry: dict[str, Any], text: str) -> int:
    """What one entry adds to a batch's call: its text, its index entry and its file's header line."""
    return len(text) + len(json.dumps(entry, ensure_ascii=False)) + ENTRY_ROOM


def size_of(items: list[Item]) -> int:
    return sum(weight(e, t) for e, t in items)


def calls_of(m: Matter, room: int) -> list[list[Item]]:
    """One matter's batches, each one call: one, or as many as its documents take at ``room`` characters each."""
    out: list[list[Item]] = [[]]
    for item in (x for doc in m.documents for x in _items(doc, room - PART_ROOM)):
        if out[-1] and size_of(out[-1]) + weight(*item) > room:
            out.append([])
        out[-1].append(item)
    return [[({"doc": n, "file": f"doc-{n}.txt", **e}, t) for n, (e, t) in enumerate(b, start=1)] for b in out]


def cost_of(m: Matter, room: int, reads: int) -> int:
    """What ``reads`` reads of one matter are expected to cost, in micros."""
    return estimate_micros([size_of(b) for b in calls_of(m, room)], reads)


def fit(matters: list[Matter], room: int, reads: int, left: int) -> tuple[list[Matter], list[str]]:
    """(the matters this sitting reads, the ids of those left for the next one) so that ``reads`` reads of them are
    expected to cost at most ``left`` micros (the module's docstring, THE CAP). ``matters`` lose the earlier
    documents left out."""
    costs = {m.id: cost_of(m, room, reads) for m in matters}
    while sum(costs.values()) > left:
        last = next((m for m in reversed(matters) if m.earlier), None)
        if last is None:
            break
        last.earlier.pop()
        costs[last.id] = cost_of(last, room, reads)
    kept: list[Matter] = []
    for m in matters:
        if sum(costs[k.id] for k in kept) + costs[m.id] <= left:
            kept.append(m)
    read = {m.id for m in kept}
    return kept, [m.id for m in matters if m.id not in read]


__all__ = ["CHARS_PER_TOKEN", "Matter", "budget", "cost_of", "estimate_micros", "fit", "calls_of", "joined", "matters_of",
           "parts", "shortened", "size_of", "weight"]  # fmt: skip
