"""The request's asks, as the finisher quotes them, and the check that every
one is answered.

WHY (2026-11-30). The redo census of the drafting lane's later rounds found the
top real failure was an ask the earlier round missed (9 of 20), and never a
wrong fact (0). So the finisher's edits answer the request ask by ask.

THE CONTRACT (v4). Code no longer splits the email into sentences: two review
rounds of splitting rules broke real requests ("Cal. Civ. Proc. Code
§ 2030.300" cut at its periods, a "P.S." under the signature dropped). The
session submits its asks alongside its rows:
``asks: [{"i": 1, "quote": "<verbatim from the email's own lines>"}]``.

* a quote must be in the email's own text (quoted history cut,
  :func:`strip_history`), compared as ``revise.checklist`` compares a quote:
  words only, so curly and straight quotes, dashes and spacing do not matter
  (``ask_not_in_email``);
* every row names a submitted ask (``ask_missing`` / ``ask_unknown``), and an
  ask the session decides needs no change is declared, with its reason, as
  ``{"ask": N, "none": "<why>"}`` among the rows; an ask with neither is
  ``ask_uncovered``;
* a quote whose words occur more than once in the own text is
  ``ask_ambiguous`` (quote more of the line so it occurs once): it cannot
  say which line it answers, and it is credited to none;
* the RESIDUE (:func:`residue`) is every run of the own text's words that no
  quote covers. Code cannot tell a greeting from an instruction, so it does
  not try: the residue goes to the hold-only reader (``reader.py``), which may
  only refuse, and the report lists every own-text line with what answered it
  (:func:`lines`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, TypeGuard

from ..revise.checklist import _words
from .edits import Reason

#: Where the quoted history of a reply starts: nothing below it is this email's
#: (until a later email's attributed line, ``_ADDED``).
_HISTORY = re.compile(
    r"^\s*(?:>|on .{3,200} wrote:\s*$|from:\s|sent:\s|-{2,}\s*original message|_{5,}|sent from my )",
    re.I,
)
#: "On <date>, <name>" whose "wrote:" wraps onto the next line.
_ON = re.compile(r"^\s*on\s.{3,200}$", re.I)
_WROTE = re.compile(r"^.{0,200}\bwrote:\s*$", re.I)
#: The attributed line ``request_additions.attributed`` puts above a later
#: email's words: ours, not the attorney's, so never part of the own text.
_ADDED = re.compile(r"^\s*Added by .{1,200} in the same email thread:\s*$")
_WORD = re.compile(r"\w+")
MAX_ASKS = 60
MAX_QUOTE = 2_000
MAX_NONE = 500


def strip_history(text: str) -> list[str]:
    """The email's lines with every quoted history cut ("> " lines, and from
    an "On ... wrote:" or forwarded header to the next later email's
    attributed line, which is kept)."""
    lines = str(text or "").replace("\r\n", "\n").split("\n")
    out: list[str] = []
    skipping = False
    for i, line in enumerate(lines):
        if _ADDED.match(line):
            skipping = False
            out.append(line)
            continue
        if skipping:
            continue
        wrapped = _ON.match(line) and i + 1 < len(lines) and _WROTE.match(lines[i + 1])
        if _HISTORY.match(line) or wrapped:
            skipping = True
            continue
        out.append(line)
    return out


def own_lines(request_text: str) -> list[str]:
    """The email's own lines that hold a word, in order: history cut, the
    attributed lines dropped, nothing else (a signature, a P.S., a greeting
    all stay; the reader judges what asks)."""
    return [x.strip() for x in strip_history(request_text) if not _ADDED.match(x) and _WORD.search(x)]


def own_text(request_text: str) -> str:
    """The request's own words, quoted history cut: where a new fact may be
    found (``facts.py``)."""
    return "\n".join(own_lines(request_text))


def listed_lines(request_text: str) -> list[dict[str, Any]]:
    """The own lines as the inputs verb hands them to the session, numbered
    from 1: each is a quote the session may submit as an ask as it is."""
    return [{"i": k, "text": t} for k, t in enumerate(own_lines(request_text), start=1)]


#: Deprecated: the inputs verb's old name. It now returns the own lines, never sentences.
def split(request_text: str) -> list[str]:
    return own_lines(request_text)


def listed(asks: list[str]) -> list[dict[str, Any]]:
    """Deprecated: the old inputs shape over :func:`split`."""
    return [{"i": k, "text": t} for k, t in enumerate(asks, start=1)]


@dataclass(frozen=True)
class Ask:
    """One ask the session submitted: its number and the attorney's words."""

    i: int
    quote: str


@dataclass(frozen=True)
class NoChange:
    """An ask the session answers with no edit, and why (the notes say so)."""

    ask: int
    why: str


def _index(v: Any) -> TypeGuard[int]:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 1


def take_asks(raw: Any) -> tuple[list[Ask], list[Reason]]:
    """The submitted asks, or ``asks_malformed`` / ``asks_too_many``."""
    bad = lambda d: ([], [Reason("asks_malformed", None, d)])  # noqa: E731 - a one-line local builder of the malformed-asks result
    if not isinstance(raw, list) or not raw:
        return bad('asks are a non-empty list of {"i": N, "quote": "<the email\'s words>"}')
    if len(raw) > MAX_ASKS:
        return [], [Reason("asks_too_many", None, f"{len(raw)} asks; at most {MAX_ASKS} are finished")]
    out: list[Ask] = []
    for k, a in enumerate(raw):
        if not isinstance(a, dict) or set(a) != {"i", "quote"} or not _index(a.get("i")):
            return bad(f'ask {k + 1} is exactly {{"i": N, "quote": "..."}}')
        q = a["quote"]
        if not isinstance(q, str) or not _WORD.search(q) or len(q) > MAX_QUOTE:
            return bad(f"ask {a['i']}'s quote is the email's words, at most {MAX_QUOTE} characters")
        out.append(Ask(a["i"], q))
    if len({a.i for a in out}) != len(out):
        return bad("two asks share a number")
    return out, []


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


def _quoted(quote: str, own: str) -> bool:
    q = _words(quote)
    return bool(q) and f" {q} " in f" {_words(own)} "


def coverage(asks: list[Ask], own: str, served: list[int | None], declared: list[NoChange]) -> list[Reason]:
    """Every quote in the email's own text; every row and declaration naming a
    submitted ask; every ask answered by a row or by one declaration."""
    ids = {a.i for a in asks}
    why = [
        Reason("ask_not_in_email", None, f"ask {a.i}'s quote is not in the email's own lines: {a.quote[:120]!r}")
        for a in asks
        if not _quoted(a.quote, own)
    ]
    words = [t[3] for t in _tokens(own.split("\n"))]
    why += [
        Reason(
            "ask_ambiguous",
            None,
            f"ask {a.i}'s quote occurs more than once in the email; quote more of the line so it occurs once: "
            f"{a.quote[:120]!r}",
        )
        for a in asks
        if len(_places(words, a.quote)) > 1
    ]
    for i, a in enumerate(served):
        if a is None:
            why.append(Reason("ask_missing", i, "every row names the ask it serves"))
        elif a not in ids:
            why.append(Reason("ask_unknown", i, f"ask {a} is not one of the submitted asks"))
    seen: set[int] = set()
    for d in declared:
        if d.ask not in ids:
            why.append(Reason("ask_unknown", None, f"ask {d.ask} is not one of the submitted asks"))
        elif d.ask in seen:
            why.append(Reason("ask_conflict", None, f"ask {d.ask} is declared twice"))
        elif d.ask in served:
            why.append(Reason("ask_conflict", None, f"ask {d.ask} has edits and is also declared as needing none"))
        seen.add(d.ask)
    if not any(a is not None and a in ids and a not in seen for a in served):
        why.append(Reason("nothing_to_file", None, "no row serves an ask that is not declared as needing none"))
    for a in asks:
        if a.i not in served and a.i not in seen:
            why.append(Reason("ask_uncovered", None, f"ask {a.i} has no edit and no declaration: {a.quote[:160]!r}"))
    return why


# ---- the residue and the lines --------------------------------------------------------------
def _tokens(lines: list[str]) -> list[tuple[int, int, int, str]]:
    """(line, start, end, lowercased word) for every word of the own lines."""
    return [(n, m.start(), m.end(), m.group(0).lower()) for n, x in enumerate(lines) for m in _WORD.finditer(x)]


def _places(words: list[str], quote: str) -> list[int]:
    """Where the quote's words start among ``words``, every occurrence."""
    q = [w.lower() for w in _WORD.findall(quote)]
    if not q:
        return []
    return [s for s in range(len(words) - len(q) + 1) if words[s : s + len(q)] == q]


def _cover(lines: list[str], asks: list[Ask]) -> list[set[int]]:
    """Per word of the own lines, the ask whose quote covers it. Only a quote
    placed once covers anything: one occurring twice (``ask_ambiguous``) is
    credited to no line, so no line reads as edited for an ask that may have
    meant another (round 5)."""
    toks = _tokens(lines)
    words = [t[3] for t in toks]
    by: list[set[int]] = [set() for _ in toks]
    for a in asks:
        at = _places(words, a.quote)
        if len(at) != 1:
            continue
        n = len(_WORD.findall(a.quote))
        for k in range(at[0], at[0] + n):
            by[k].add(a.i)
    return by


def residue(lines: list[str], asks: list[Ask]) -> list[dict[str, Any]]:
    """Every run of own-text words no quote covers: {"line": n (1-based), "text"}."""
    toks, by = _tokens(lines), _cover(lines, asks)
    out: list[dict[str, Any]] = []
    run: list[int] = []

    def flush() -> None:
        if run:
            n = toks[run[0]][0]
            out.append({"line": n + 1, "text": lines[n][toks[run[0]][1] : toks[run[-1]][2]]})
            run.clear()

    for k, t in enumerate(toks):
        if by[k] and run:
            flush()
        if not by[k]:
            if run and toks[run[-1]][0] != t[0]:
                flush()
            run.append(k)
    flush()
    return out


def reassembles(lines: list[str], asks: list[Ask]) -> bool:
    """Every own-text word is covered by a quote or in the residue, once."""
    by = _cover(lines, asks)
    covered = sum(1 for b in by if b)
    left = sum(len(_WORD.findall(r["text"])) for r in residue(lines, asks))
    return covered + left == len(by)


def lines(
    own: list[str], asks: list[Ask], blocks_by_ask: dict[int, list[int]], declared: list[NoChange]
) -> list[dict[str, Any]]:
    """Each own-text line, in order, with what answered it: ``edited`` (the
    blocks the rows of its asks touched), ``none`` (its asks were declared,
    and why) or ``not_asked`` (no quote covers a word of it)."""
    toks, by = _tokens(own), _cover(own, asks)
    why = {d.ask: d.why for d in declared}
    out: list[dict[str, Any]] = []
    for n, text in enumerate(own):
        hit = set().union(*[by[k] for k, t in enumerate(toks) if t[0] == n] or [set()])
        edited = sorted({b for a in hit for b in blocks_by_ask.get(a, [])})
        nones = [why[a] for a in sorted(hit) if a in why]
        status = "edited" if edited else ("none" if nones else "not_asked")
        out.append(
            {"i": n + 1, "text": text, "status": status, "blocks": edited, "none": "; ".join(nones) if nones else None}
        )
    return out


__all__ = [
    "Ask",
    "NoChange",
    "coverage",
    "lines",
    "listed",
    "listed_lines",
    "own_lines",
    "own_text",
    "reassembles",
    "residue",
    "split",
    "strip_history",
    "take_asks",
    "take_declarations",
]
