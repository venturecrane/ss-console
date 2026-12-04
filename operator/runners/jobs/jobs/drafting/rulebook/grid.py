"""Which item each judged clause applies to: one model call per document, values
only (design C, "Applicability grid").

Per item the model returns one ``Y``/``N`` mark per judged clause, in order, and
for each ``Y`` a cell: ``state`` (``apply``, ``complies``, ``conflict``), the
book keys it applies (one of the clause's own keys), the grounds with no
sentence in the book (one of the clause's own grounds), the response's own
sentences it replaces or removes, copied, and the exhibits by title.

Code settles what it can read for itself and refuses only what it cannot: a
response number given as "No. 5" or ``5`` is response 5; marks given as a list
or spaced are the same marks; a ``Y`` for a clause bound to other responses
reaches nothing; a key given by its short name is that key; a ground a key
already says is dropped; a clause with one objection or one phrase needs no
choosing; an exhibit given by a letter the index names is that exhibit. Code
refuses an item missing, repeated or unknown, a marks string of the wrong
length, a ``Y`` with no cell, a key or ground the clause does not carry, a
sentence that is not one of that response's own, or a letter the index does
not name.

Each response's row is kept the first time code accepts it; a refused row is
asked again, alone, up to :data:`ROUNDS` asks, then :class:`GridRefused`
(2026-12-03: one bad row in a long document cost every good one, and the
retry could break a row the first answer had right). A ``conflict`` is
never asked about again: it stands, and the stage ends the job.

Clauses decided by code (``when`` ``always`` or ``numbers``) are never sent.
Answers are cached by the sha of what was asked, so a re-render asks nothing.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from ..paper import target as tg
from ..verify.items import parse_json
from . import parts as parts_mod
from .book import Book, fold
from .reading import save
from .types import Ask, Cell, Clause, Part

STAGE = "rulebook-grid"
MAX_TOKENS = 12_000
STATES = ("apply", "complies", "conflict")
#: Asks per document: the first, then for the responses still refused, twice more.
ROUNDS = 3
_LETTER = re.compile(r"^(?:exhibits?\s+)?[A-Z]{1,2}$", re.I)
_ITEM_LEAD = re.compile(r"(?i)^(?:(?:response|request|interrogatory|item)\s*)?(?:no\.?\s*|#\s*)?")

SYSTEM = (
    "You read a law firm's filed discovery responses and decide, for each response, whether each of the firm's "
    "rule clauses applies to it. You never write wording: code writes the firm's sentences. Return ONLY a JSON "
    'object {"items": [{"item": <the response number as headed>, "marks": <one Y or N per clause, in the '
    'clauses\' order>, "cells": {<clause number>: {"state": "apply" | "complies" | "conflict", '
    '"keys": [<the clause\'s phrase book keys that fit>], "grounds": [<the clause\'s grounds with no book key '
    "that fit>], \"sentences\": [<the response's own sentences the firm's words replace or remove, copied "
    "character for character>], \"exhibits\": [<when a key's words name an exhibit: each exhibit's title as the "
    "document's index lists it, never a letter>]}}}]}. Every response gets an entry; a cell for every Y. "
    '"complies": the response already does what the clause asks. "conflict": the clause would contradict '
    "what the response says."
)


def judged(clauses: list[Clause]) -> list[Clause]:
    return [c for c in clauses if c.when == "judged"]


def user(
    clauses: list[Clause],
    doc: tg.Document,
    book: Book,
    problems: list[str] | None = None,
    only: set[str] | None = None,
) -> str:
    """The ask. ``only``: the responses still to answer (a retry asks again
    only for those whose answer code refused)."""
    lines = ["THE RULE CLAUSES:"]
    for n, c in enumerate(clauses, 1):
        lines.append(f"\n[{n}] ({c.act}) {c.quote}")
        lines += [f"  key {k}: {book.entries[k].text}" for k in c.keys if k in book.entries]
        lines += [f"  ground with no book sentence: {g}" for g in c.grounds if not _keyed(c, g, book)]
    lines.append("\nTHE DOCUMENT'S INDEX OF EXHIBITS (titles):")
    lines += [f"- {t}" for t in doc.exhibit_titles()] or ["(none)"]
    lines.append("\nTHE RESPONSES:")
    for r in doc.responses:
        if only is None or r.number in only:
            lines.append(
                f"\n=== REQUEST {r.number} ===\n{doc.request_of(r)}\n--- RESPONSE {r.number} ---\n{doc.text_of(r)}"
            )
    if problems:
        lines.append("\nYOUR LAST ANSWER WAS REFUSED BY CODE FOR:\n" + "\n".join(f"- {p}" for p in problems))
        lines.append("Answer again for the responses listed above only.")
    return "\n".join(lines) + "\n"


def _keyed(c: Clause, ground: str, book: Book) -> bool:
    """A ground one of the clause's keys already carries."""
    return any(fold(ground) in {fold(n) for n in book.entries[k].names} for k in c.keys if k in book.entries)


def _strs(raw: Any) -> tuple[str, ...] | None:
    if raw is None:
        return ()
    if isinstance(raw, str) and raw.strip():
        return (" ".join(raw.split()),)  # one value where a list of one was asked
    if isinstance(raw, list) and all(isinstance(x, str) and x.strip() for x in raw):
        return tuple(" ".join(x.split()) for x in raw)
    return None


def _as_float(n: str) -> float | None:
    try:
        return float(n)
    except ValueError:
        return None


def item_of(raw: Any, numbers: Any) -> str:
    """The response number an answer names, as the document heads it, or "".

    "No. 5", "#5", "Request 5" and ``5`` name response 5. A number given as a
    JSON decimal is the one heading it equals, when exactly one does: 2.10
    reads as 2.1, so with both 2.1 and 2.10 headed it names neither."""
    if isinstance(raw, bool) or raw is None:
        return ""
    if isinstance(raw, float):
        hits = [n for n in numbers if _as_float(n) == raw]
        return hits[0] if len(hits) == 1 else ""
    return _ITEM_LEAD.sub("", str(raw).strip()).strip().rstrip(".:")


_SEP = re.compile(r"[\s,;|/]+")
_PAIR = re.compile(r"(\d+)\s*[:.=)\-]?\s*([YN])(?![A-Z])")


def _one(m: Any) -> str | None:
    """One mark: Y or N in either case, yes or no, true or false."""
    if isinstance(m, bool):
        return "Y" if m else "N"
    if not isinstance(m, str):
        return None
    return {"y": "Y", "n": "N", "yes": "Y", "no": "N"}.get(m.strip().lower())


def _in_order(pairs: list[tuple[int, str]]) -> str | None:
    """Numbered marks in clause order: the numbers exactly 1..n, each once, in any order."""
    if sorted(n for n, _ in pairs) != list(range(1, len(pairs) + 1)):
        return None
    return "".join(m for _, m in sorted(pairs))


def _marks(raw: Any) -> str | None:
    """The Y/N marks as one string, in clause order (2026-12-01: every row of a
    9-clause grid refused for its marks' shape). Read the same: a string of Y
    and N in either case, with spaces, commas, bars or slashes between; a list
    of marks (Y/N, yes/no, true/false); numbered marks, as a string ("2:Y 1:N")
    or an object keyed by clause number, in any order, each number from 1 to
    the count exactly once. A string that mixes numbered and unnumbered marks
    is refused."""
    if isinstance(raw, dict):
        if not all(str(k).isdigit() for k in raw):
            return None
        pairs = [(int(k), _one(v)) for k, v in raw.items()]
        if any(m is None for _, m in pairs):
            return None
        return _in_order([(n, str(m)) for n, m in pairs])
    if isinstance(raw, list):
        bits = [_one(m) for m in raw]
        return "".join(str(b) for b in bits) if bits and None not in bits else None
    if not isinstance(raw, str):
        return None
    text = raw.upper()
    if re.search(r"\d", text):
        if _SEP.sub("", _PAIR.sub("", text)):
            return None  # something besides numbered marks: "Y N 3", "N1:Y"
        return _in_order([(int(n), m) for n, m in _PAIR.findall(text)])
    got = _SEP.sub("", text)
    return got if got and set(got) <= {"Y", "N"} else None


def _keys(c: Clause, raw: tuple[str, ...], book: Book) -> tuple[tuple[str, ...], tuple[str, ...], str]:
    """(keys, grounds given as keys, problem): a key given by one of its short
    names is that key; a ground of the clause given as a key is a ground."""
    keys: list[str] = []
    grounds: list[str] = []
    for k in raw:
        named = [ck for ck in c.keys if ck in book.entries and fold(k) in {fold(n) for n in book.entries[ck].names}]
        if k in c.keys:
            keys.append(k)
        elif len(named) == 1:
            keys.append(named[0])
        elif fold(k) in c.grounds:
            grounds.append(fold(k))
        else:
            return (), (), f"{k!r} is not one of the clause's keys or unkeyed grounds"
    return tuple(dict.fromkeys(keys)), tuple(grounds), ""


def _exhibits(raw: tuple[str, ...], letters: dict[str, str]) -> tuple[tuple[str, ...], str]:
    """The titles named, a letter the document's own index lists read as its title."""
    out = []
    for t in raw:
        if _LETTER.match(t):
            title = letters.get(t.split()[-1].upper())
            if not title:
                return (), "name each exhibit by its title as the index lists it, never by its letter"
            t = title
        out.append(t)
    return tuple(out), ""


def _cell(
    item: str, c: Clause, raw: Any, own: tuple[Part, ...], book: Book, letters: dict[str, str]
) -> tuple[Cell | None, str]:
    if not isinstance(raw, dict) or raw.get("state") not in STATES:
        return None, f"state is one of {list(STATES)}"
    if raw["state"] != "apply":
        return Cell(item, c.id, raw["state"]), ""
    keys_raw, grounds_raw = _strs(raw.get("keys")), _strs(raw.get("grounds"))
    sents, exhibits_raw = _strs(raw.get("sentences")), _strs(raw.get("exhibits"))
    if keys_raw is None or grounds_raw is None or sents is None or exhibits_raw is None:
        return None, "keys, grounds, sentences and exhibits are lists of text"
    keys, as_keys, bad = _keys(c, keys_raw, book)
    if bad:
        return None, bad
    # A ground one of the clause's keys carries is said by that key: dropped, never refused.
    grounds = tuple(dict.fromkeys(g for g in (*as_keys, *map(fold, grounds_raw)) if not _keyed(c, g, book)))
    off = [g for g in grounds if g not in c.grounds]
    if off:
        return None, f"{off[0]!r} is not one of the clause's keys or unkeyed grounds"
    if c.act == "add_objection" and not (keys or grounds):
        unkeyed = tuple(g for g in c.grounds if not _keyed(c, g, book))
        if len(c.keys) + len(unkeyed) != 1:
            return None, "an objection clause applied names a key or a ground"
        keys, grounds = c.keys, unkeyed  # the clause's one objection: nothing to choose
    if c.act == "use_phrase" and not keys and len(c.keys) == 1:
        keys = c.keys
    if c.act == "use_phrase" and len(keys) != 1:
        return None, "a phrase clause applied names exactly one key"
    if c.act == "remove_part" and not sents:
        if not (keys or c.keys):
            return None, "a removal names the response's own sentences to remove"
        keys = keys or c.keys  # the stage removes the response's sentences of these keys
    missing = [s for s in sents if not parts_mod.runs(own, s)]
    if missing:
        return None, f"the sentence {missing[0][:60]!r} is not one of the response's own"
    exhibits, bad = _exhibits(exhibits_raw, letters)
    if bad:
        return None, bad
    return Cell(item, c.id, "apply", keys, grounds, sents, exhibits), ""


def _row(
    item: str, row: dict[str, Any], clauses: list[Clause], own: tuple[Part, ...], book: Book, letters: dict[str, str]
) -> tuple[list[Cell], list[str]]:
    marks, cells = _marks(row.get("marks")), row.get("cells") or {}
    if marks is None or len(marks) != len(clauses):
        return [], [f"item {item}: marks is {len(clauses)} characters, each Y or N"]
    if not isinstance(cells, dict):
        return [], [f"item {item}: cells is an object"]
    out: list[Cell] = []
    problems: list[str] = []
    for n, (m, c) in enumerate(zip(marks, clauses), 1):
        if m != "Y" or (c.numbers and item not in c.numbers):
            continue  # a clause for other responses only never reaches this one, whatever the mark
        cell, bad = _cell(item, c, cells.get(str(n)), own, book, letters)
        if bad:
            problems.append(f"item {item} clause {n}: {bad}")
        elif cell:
            out.append(cell)
    return out, problems


def rows(
    raw: Any, clauses: list[Clause], own: dict[str, tuple[Part, ...]], book: Book, letters: dict[str, str] | None = None
) -> tuple[dict[str, list[Cell]], list[str]]:
    """({item: its cells} for each item whose row code kept, problems). A row is
    kept or refused on its own; an item listed twice is refused both times."""
    got = raw.get("items") if isinstance(raw, dict) else None
    if not isinstance(got, list):
        return {}, ['the answer is an object {"items": [...]}']
    kept: dict[str, list[Cell]] = {}
    seen: set[str] = set()
    problems: list[str] = []
    for row in got:
        item = item_of(row.get("item"), own) if isinstance(row, dict) else ""
        if item not in own or item in seen:
            problems.append(
                f"item {item or str(row)[:40]!r} is not one of the document's responses, or is listed twice"
            )
            kept.pop(item, None)
            continue
        seen.add(item)
        cells, bad = _row(item, row, clauses, own[item], book, letters or {})
        if bad:
            problems += bad
        else:
            kept[item] = cells
    return kept, problems


def _about(item: str, problem: str) -> bool:
    return problem.startswith((f"item {item}:", f"item {item} ", f"item {item!r} "))


def check(
    raw: Any, clauses: list[Clause], own: dict[str, tuple[Part, ...]], book: Book, letters: dict[str, str] | None = None
) -> tuple[list[Cell], list[str]]:
    """(the cells of every ``Y``, problems): nothing kept on a guess."""
    kept, problems = rows(raw, clauses, own, book, letters)
    problems += [
        f"item {n}: missing from the answer" for n in own if n not in kept and not any(_about(n, q) for q in problems)
    ]
    return [c for n in own if n in kept for c in kept[n]], problems


class GridRefused(ValueError):
    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems)[:480])
        self.problems = problems


def _from_dict(d: dict[str, Any]) -> Cell:
    lists = ("keys", "grounds", "sentences", "exhibits")
    return Cell(str(d["item"]), str(d["clause"]), str(d["state"]), *(tuple(d.get(k) or ()) for k in lists))


def _cell_dict(c: Cell) -> dict[str, Any]:
    return {k: list(v) if isinstance(v, tuple) else v for k, v in vars(c).items()}


def ask(
    cache: Path, clauses: list[Clause], doc: tg.Document, own: dict[str, tuple[Part, ...]], book: Book, call: Ask | None
) -> list[Cell]:
    """The cells for one document; ``GridRefused`` when a response is still
    refused after :data:`ROUNDS` asks. A ``conflict`` is kept as answered (the
    stage ends the job ``rule_unmet``)."""
    if not clauses:
        return []
    asked = user(clauses, doc, book)
    sha = hashlib.sha256(asked.encode("utf-8")).hexdigest()
    p = cache / f"grid-{sha[:16]}.json"
    if p.is_file():
        return [_from_dict(d) for d in json.loads(p.read_text(encoding="utf-8"))]
    if call is None:
        raise GridRefused(["the document is unchecked and no model call is available"])
    letters = {e.letter.upper(): e.title for e in doc.index.exhibits} if doc.index else {}
    kept: dict[str, list[Cell]] = {}
    problems: list[str] = []
    for _ in range(ROUNDS):
        todo = {n for n in own if n not in kept}
        text = user(clauses, doc, book, problems, todo) if problems else asked
        got, problems = rows(parse_json(call(STAGE, SYSTEM, text, MAX_TOKENS)), clauses, own, book, letters)
        kept.update({n: got[n] for n in todo & got.keys()})
        problems = [q for q in problems if not any(_about(n, q) for n in kept)]
        problems += [
            f"item {n}: missing from the answer"
            for n in own
            if n not in kept and not any(_about(n, q) for q in problems)
        ]
        if not problems:
            cells = [c for n in own for c in kept[n]]
            save(p, json.dumps([_cell_dict(c) for c in cells], indent=1))
            return cells
    raise GridRefused(problems or ["no answer"])


def plan_chars(clauses: list[Clause], doc: tg.Document, book: Book) -> int:
    """One document's calls, priced before any: its read, the retry, the answer."""
    return 2 * (len(SYSTEM) + len(user(clauses, doc, book)) + 5 * 80 * len(doc.responses) * max(1, len(clauses)))
