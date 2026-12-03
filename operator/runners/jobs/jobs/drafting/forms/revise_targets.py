"""Which form interrogatory responses an attorney's change asks to change.

The model reads it; code checks what it returns (Law 18). ONE call on the
change text returns ``{"targets": [{"number", "quote"}]}``: each response
the attorney asks to change, with his exact words that point to it. Code
holds the answer to four checks (``check``), and any failure is a hold:

* the quote is his words, word for word;
* the number is on the form and the filed file answers it;
* the quote points to that number: it holds the number, a range or a series
  of its section as the request reader reads one ("Nos. 8.4 to 8.6", "the 6
  series", "all of 6"; read in the whole change, where the quote sits), or
  a word of the item's own question or its section's title that few other
  items share ("wage loss" for 8.4, whose section is Loss of Income);
* the number is not a value in his words: a number he writes only as a
  quantity, money, a version or another document's number ("6.5 weeks",
  "$2.2", "version 2.2", "RFA No. 2.2") is never a response;
* nothing is left out (``asked``, the independent guard): every form number
  he writes outside those filters, every filed response inside a range he
  writes ("8.4 to 8.6" asks 8.5 too) and every filed response of a series
  the request reader reads ("the 6 series") is one the model returned. One
  left out is a hold, never a silent skip. A response he asks for only in
  words ("the wage loss answer") code cannot see; the model's word is taken
  for it, once the words pass the checks above.

The model's reply is saved (``revise_hook``), so a resumed job and the
rehearsal replay it at $0.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

from ..revise import numbers as req
from .catalog import Catalogue

STAGE = "form_revise_targets"

#: A dotted number: no word, "$" or digit-and-point before it, no digit (or point and digit) after it.
_DOTTED = re.compile(r"(?<![\w$])(?<!\d\.)(\d{1,3}\.\d{1,2})(?!\.?\d)")
_UNIT = re.compile(
    r"(?i)\s*(?:%|percent\b|hours?\b|hrs?\b|weeks?\b|wks?\b|days?\b|months?\b|mos?\b|years?\b|yrs?\b|"
    r"miles?\b|mi\b|mg\b|lbs?\b|pounds?\b|inches\b|feet\b|times\b|visits?\b|"
    r"(?:an?|per|each|every)\s+(?:hour|day|week|month|year)\b)"
)
_VERSION = re.compile(r"(?i)\b(?:version|ver\.?|v\.?|rev\.?|revision)\s*$")
#: Another document's word directly before the number ("RFA No. 2.2", "Exhibit 2.5", "page 4.1").
_OTHER_DOC = re.compile(
    r"(?i)\b(?:rfas?|rfps?|srogs?|requests?\s+for\s+(?:admissions?|production)|special\s+interrogator(?:y|ies)"
    r"|exhibits?|ex\.|pages?|pp?\.|bates)\s*(?:nos?\.?|#)?\s*$"
)
#: Two dotted numbers joined as a range ("8.4 to 8.6", "6.1-6.7"): every response between is asked.
_SPAN = re.compile(
    r"(?i)(?<![\w$])(\d{1,3})\.(\d{1,2})\s*(?:-|–|—|\bto\b|\bthrough\b|\bthru\b)\s*(\d{1,3})\.(\d{1,2})(?!\.?\d)"
)
_MEASURE = re.compile(r"(?i)\b(?:indent\w*|spacing|space|font|size|margins?)(?:\s+(?:by|to|of|at))?\s*$")
_WORD = re.compile(r"[a-z]{4,}")
#: Words about the form itself ("if your answer is no, do not answer 8.2 through 8.8"): they point to no one item.
_FORM_WORDS = frozenset({"answe", "respo", "inter", "quest", "throu", "above", "below", "subpa"})

SYSTEM = """You read an attorney's request to change his office's filed responses to form interrogatories.
Return which responses he asks to change. Reply with JSON only, in this shape:
{"targets": [{"number": "8.4", "quote": "<his exact words that point to that response>"}]}

Rules:
- Use only the response numbers in the list you are given. Never add one.
- "quote" is copied word for word from his request: the words that name or describe that response.
- A series ("the 6 series", "all of the 6 series responses") means every listed number in that section.
- A number that is a value is not a response: an amount, a rate, a count, a date, a distance, a rating.
- A number of another document is not a response: a request for admission, a special interrogatory,
  an exhibit, a page, a Bates number, a section or series of a paystub, a bond or anything else.
- When he names no response and describes none, reply {"targets": []}."""


@dataclass(frozen=True)
class Target:
    number: str
    quote: str


@dataclass(frozen=True)
class Found:
    """The checked answer: the responses in file order, those named by their own number
    (``listed``), every target with its quote, and every problem (empty: it passed)."""

    keys: tuple[str, ...]
    listed: tuple[str, ...]
    targets: tuple[Target, ...]
    problems: tuple[str, ...]


def user(change: str, keys: list[str], cat: Catalogue) -> str:
    """The call's text: the file's response numbers, each with its section's title and its own question."""
    rows = [f"{n} ({cat.section_of(n).title}): {cat.get(n).stem}" for n in keys if cat.has(n)]
    return "THE FILED RESPONSES:\n" + "\n".join(rows) + "\n\nHIS REQUEST:\n" + change


def _filtered(text: str, s: int, e: int) -> bool:
    """A quantity, money, a version, or another document's number: never a response."""
    return bool(
        _UNIT.match(text, e)
        or _VERSION.search(text[max(0, s - 12) : s])
        or text[max(0, s - 1) : s] == "$"
        or _OTHER_DOC.search(text[max(0, s - 40) : s])
    )


def spans(change: str) -> list[tuple[int, int]]:
    """Where the change may name a response by number (the request reader's
    mentions and every dotted number not filtered): what a layout test sets
    aside. A number right after a layout measure ("indent 8.4") is a value."""
    text = change or ""
    out = [(s, e) for s, e, _n in req.mentions(text)]
    return out + [
        (m.start(1), m.end(1))
        for m in _DOTTED.finditer(text)
        if not _filtered(text, m.start(1), m.end(1)) and not _MEASURE.search(text[: m.start(1)])
    ]


def asked(change: str, keys: list[str], cat: Catalogue) -> list[str]:
    """Every response code can see the change asks for, whatever the model says:
    each form number outside the filters, every filed response inside a range
    ("8.4 to 8.6": 8.5 too) and every filed response of a series the request
    reader reads ("the 6 series", "all of 6")."""
    text = change or ""
    out: list[str] = []
    for m in _SPAN.finditer(text):
        a, b = f"{m.group(1)}.{m.group(2)}", f"{m.group(3)}.{m.group(4)}"
        if not _filtered(text, m.start(1), m.end(4)) and cat.has(a) and cat.has(b):
            lo, hi = sorted((cat.position(a), cat.position(b)))
            out += [k for k in keys if lo <= cat.position(k) <= hi]
    out += [m.group(1) for m in _DOTTED.finditer(text) if cat.has(m.group(1)) and not _value_at(text, m)]
    for _s, _e, nums in req.mentions(text):
        for x in nums:
            head = req.series_head(x)
            out += [k for k in keys if k.split(".")[0] == head] if head else [x] if cat.has(x) else []
    return list(dict.fromkeys(out))


def unasked(change: str, returned: set[str], keys: list[str], cat: Catalogue) -> list[str]:
    """The independent guard: each response the change asks for (``asked``) the model did not return."""
    return [n for n in asked(change, keys, cat) if n not in returned]


def _value_at(text: str, m: re.Match[str]) -> bool:
    """This dotted number is a value: filtered itself, or an end of a filtered range ("Bates 2.1 to 2.5")."""
    s, e = m.start(1), m.end(1)
    return _filtered(text, s, e) or any(
        r.start(1) <= s and e <= r.end(4) and _filtered(text, r.start(1), r.end(4)) for r in _SPAN.finditer(text)
    )


def _a_value(text: str, n: str) -> bool:
    """Every place the change writes ``n`` is a quantity, money, a version or another document's number."""
    at = [m for m in _DOTTED.finditer(text) if m.group(1) == n]
    return bool(at) and all(_value_at(text, m) for m in at)


def _common(cat: Catalogue) -> frozenset[str]:
    """Words in more than one item in twenty: too common to point to one ("incident", "state")."""
    df = Counter(w for n in cat.numbers for w in set(_stems(cat.get(n).text)))
    return frozenset(w for w, k in df.items() if k > len(cat.numbers) / 20)


def _stems(text: str) -> list[str]:
    return [w[:5] for w in _WORD.findall(text.lower())]


def _holds_number(quote: str, n: str) -> bool:
    return any(m.group(1) == n for m in _DOTTED.finditer(quote))


def _points_to(quote: str, n: str, cat: Catalogue, flat: str) -> bool:
    if _holds_number(quote, n):
        return True
    head = n.split(".")[0]
    # the request reader's ranges and series, read in the whole change, that the quote overlaps
    at = [i for i in range(len(flat)) if flat.startswith(quote, i)]
    read = [x for s, e, nums in req.mentions(flat) if any(i < e and s < i + len(quote) for i in at) for x in nums]
    if n in read or any(req.series_head(x) == head for x in read):
        return True
    words = set(_stems(cat.get(n).stem + " " + cat.section_of(n).title)) - _common(cat) - _FORM_WORDS
    return bool(words & set(_stems(quote)))


def check(reply: Any, change: str, keys: list[str], cat: Catalogue) -> Found:
    """The model's answer held to the checks; every problem named."""
    raw = reply.get("targets") if isinstance(reply, dict) else None
    if not isinstance(raw, list) or not all(isinstance(t, dict) for t in raw):
        return Found((), (), (), ("the reply is not a list of targets",))
    order = {k: i for i, k in enumerate(keys)}
    flat = " ".join((change or "").split())
    out: list[Target] = []
    problems: list[str] = []
    for t in raw:
        n, q = str(t.get("number") or "").strip(), " ".join(str(t.get("quote") or "").split())
        if not cat.has(n):
            problems.append(f"{n or '(no number)'} is not on the form")
        elif n not in order:
            problems.append(f"No. {n}, which the filed response does not answer")
        elif not q or q not in flat:
            problems.append(f"the words given for No. {n} are not the attorney's: {q[:60]!r}")
        elif not _points_to(q, n, cat, flat):
            problems.append(f"the words given for No. {n} do not point to it: {q[:60]!r}")
        elif _a_value(flat, n):
            problems.append(f"{n} is a value or another document's number in the attorney's words, not a response")
        else:
            out.append(Target(n, q))
    left = unasked(change, {t.number for t in out}, keys, cat)
    problems += [f"the change mentions {n}, which the reader did not return" for n in left]
    if not out and not problems:
        problems.append("the change names no response")
    keys_out = tuple(sorted({t.number for t in out}, key=order.__getitem__))
    listed = tuple(n for n in keys_out if any(t.number == n and _holds_number(t.quote, n) for t in out))
    return Found(keys_out, listed, tuple(out), tuple(dict.fromkeys(problems)))


def parse(text: str) -> Any:
    try:
        return json.loads(re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", text or ""))
    except ValueError:
        return None


__all__ = ["SYSTEM", "STAGE", "Found", "Target", "asked", "check", "parse", "spans", "unasked", "user"]
