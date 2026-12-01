"""The request's asks, read by code, and the check that every one is answered.

WHY (2026-11-30). The redo census of the drafting lane's later rounds found the
top real failure was an ask the earlier round missed (9 of 20), and never a
wrong fact (0). So the finisher's edits must answer the request ask by ask:
each row names the ask it serves (``ask``, numbered from 1 as :func:`split`
numbers them), and an ask the session decides needs no change is declared, with
its reason, as ``{"ask": N, "none": "<why>"}`` among the rows. An ask with
neither is refused (``ask_uncovered``); the declared ones are listed in the
attorney notes.

THE SPLIT ($0, no model). The revise lane reads instructions with a model
(``revise/instructions.py``, ``revise/checklist.py``); the finisher's split is
code, so the asks the agent cites are the same every time it asks. The email
as the job carries it: quoted history and the signature cut, greetings and
thanks dropped, then one ask per sentence or list line. It over-splits rather
than under-splits on purpose: a sentence that asks nothing costs one
declaration, and a missed ask is what this check exists to catch.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .edits import Reason

#: Where the quoted history of a reply starts: nothing below it is this email's.
_HISTORY = re.compile(
    r"^\s*(?:>|on .{3,200} wrote:\s*$|from:\s|sent:\s|-{2,}\s*original message|_{5,}|sent from my )",
    re.I,
)
#: A line that closes the email: what follows is the signature.
_CLOSING = re.compile(
    r"^\s*(?:--\s*|thanks|thank you|thanks so much|many thanks|best|best regards|regards|sincerely|cheers)[\s,.!]*$",
    re.I,
)
_GREETING = re.compile(r"^\s*(?:hi|hello|hey|dear|good (?:morning|afternoon|evening))\b[^.!?\n]{0,60}[,:!]?\s*$", re.I)
#: A sentence that only thanks or greets asks nothing.
_COURTESY = re.compile(
    r"^\s*(?:thanks|thank you|thx|much appreciated|appreciate it|hope you(?:'re| are) well|have a good \w+)\b[^?]*$",
    re.I,
)
_BULLET = re.compile(r"^\s*(?:[-*•]|\(?\d{1,3}[.)])\s+")
#: A sentence ends at . ! or ? before a capital or a quote, never after an
#: abbreviation a request uses mid-sentence ("No. 4", "Dr. Example", "e.g.").
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[\"'(\[A-Z])")
_ABBREV = re.compile(r"(?i)(?:\b(?:nos?|dr|mr|mrs|ms|v|vs|st|inc|co|corp|jr|sr|e\.g|i\.e|cf|ex|p|pp)\.)$")
#: The attributed line ``request_additions.attributed`` puts above a later email's words.
_ADDED = re.compile(r"^\s*Added by .{1,200} in the same email thread:\s*$")
MIN_WORDS = 3
MAX_ASKS = 60
MAX_NONE = 500


def _own_lines(text: str) -> list[str]:
    """The email's own lines: each email's quoted history and signature cut
    (a later email's words, added under its attributed line, kept)."""
    out: list[str] = []
    skipping = False
    for line in str(text or "").replace("\r\n", "\n").split("\n"):
        if _ADDED.match(line):
            skipping = False
            continue
        if skipping:
            continue
        if _HISTORY.match(line) or _CLOSING.match(line):
            skipping = True
            continue
        out.append(line)
    return out


def _sentences(text: str) -> list[str]:
    out: list[str] = []
    at = 0
    for m in _SENTENCE.finditer(text):
        if _ABBREV.search(text[at : m.start()]):
            continue
        out.append(text[at : m.start()])
        at = m.end()
    return [*out, text[at:]]


def split(request_text: str) -> list[str]:
    """The asks, in order, each the attorney's own words. Numbered from 1."""
    asks: list[str] = []
    para: list[str] = []

    def flush() -> None:
        if para:
            for s in _sentences(" ".join(para)):
                s = " ".join(s.split())
                if len(re.findall(r"\w+", s)) >= MIN_WORDS and not _COURTESY.match(s):
                    asks.append(s)
            para.clear()

    for line in _own_lines(request_text):
        if not line.strip() or _GREETING.match(line):
            flush()
            continue
        if _BULLET.match(line):
            flush()
            para.append(_BULLET.sub("", line, count=1))
            flush()
            continue
        para.append(line.strip())
    flush()
    return asks[:MAX_ASKS]


@dataclass(frozen=True)
class NoChange:
    """An ask the session answers with no edit, and why (the notes say so)."""

    ask: int
    why: str


def take_declarations(rows: Any) -> tuple[Any, list[NoChange], list[Reason]]:
    """(the edit rows, the declared no-change asks, refusals of a malformed
    declaration). A row with a ``none`` key is a declaration and nothing else."""
    if not isinstance(rows, list):
        return rows, [], []
    edits: list[Any] = []
    decl: list[NoChange] = []
    why: list[Reason] = []
    for i, r in enumerate(rows):
        if not (isinstance(r, dict) and "none" in r):
            edits.append(r)
            continue
        n, text = r.get("ask"), r.get("none")
        if set(r) != {"ask", "none"} or not _index(n) or not isinstance(text, str) or not text.strip():
            why.append(Reason("edit_malformed", i, 'a declaration is exactly {"ask": N, "none": "<why>"}'))
        elif len(text) > MAX_NONE:
            why.append(Reason("edit_malformed", i, f"a declaration's reason is at most {MAX_NONE} characters"))
        else:
            decl.append(NoChange(int(n), " ".join(text.split())))
    return edits, decl, why


def _index(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 1


def coverage(asks: list[str], served: list[int | None], declared: list[NoChange]) -> list[Reason]:
    """Every ask answered once: by at least one row, or by one declaration.
    ``served`` is each row's ``ask`` (None: a row that names none)."""
    why: list[Reason] = []
    n = len(asks)
    for i, a in enumerate(served):
        if a is not None and a > n:
            why.append(Reason("ask_unknown", i, f"ask {a} is not one of the request's {n} asks"))
    seen: set[int] = set()
    for d in declared:
        if d.ask > n:
            why.append(Reason("ask_unknown", None, f"ask {d.ask} is not one of the request's {n} asks"))
        elif d.ask in seen:
            why.append(Reason("ask_conflict", None, f"ask {d.ask} is declared twice"))
        elif d.ask in served:
            why.append(Reason("ask_conflict", None, f"ask {d.ask} has edits and is also declared as needing none"))
        seen.add(d.ask)
    for k, text in enumerate(asks, start=1):
        if k not in served and k not in seen:
            why.append(Reason("ask_uncovered", None, f"ask {k} has no edit and no declaration: {text[:160]!r}"))
    return why


def listed(asks: list[str]) -> list[dict[str, Any]]:
    """The asks as the inputs verb hands them to the session."""
    return [{"i": k, "text": t} for k, t in enumerate(asks, start=1)]


__all__ = ["NoChange", "coverage", "listed", "split", "take_declarations"]
