"""Is a change request only about formatting? A model reads it; code decides.

WHY (2026-12-03). An attorney asked, in a filed document's thread, for nothing
but its formatting ("make the margins 1 inch and use 12-point; it can go past
2 pages"). The revision lane read every request as a wording change: margins,
the body's type size and a page allowance were no layout key it knew, so the
checklist was refused and a person made the change by hand. A formatting-only
request changes no word, so it can be made in the filed file and proven word
for word (``format_run``).

The model (the firm's audit model) returns ``{"items": [{"quote", "kind",
"layout", "relative"}]}``, one item per thing the email asks, ``kind`` one of
``layout`` (a change code can make: its keys among ``format_keys.all_keys``),
``format_unknown`` (a formatting ask no key covers: a typeface, a header) or
``wording`` (anything else). Code keeps the answer only when (``validate``):

* every quote is the attorney's own words, found in the request as words;
* every layout key is in the closed set and its value in range;
* every number a value carries is in that item's quote, as a numeral or by the
  fixed table (double 2.0, single 1.0, one and a half 1.5); a relative ask
  ("more space") carries the model's step, and the run requires it to go beyond
  what the file already has.

One retry, told what was refused; refused again, the request is not taken as
formatting-only and the revision walks as it always has.

``format_only`` is the decision, and it is code's: every item is formatting
(``layout``, or ``format_unknown``, which then holds the whole request) and the
request, with the quoted thread, the greeting, the sign-off and every item's
quote taken out (``residue``), carries none of: a change verb from the closed
list, a digit, a quoted string, a response number. Whatever the model said, a
request that asks anything else of the words is never filed as formatting.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any

from .checklist import RELATIVE, _HEX, _quoted, _words
from .format_keys import NO_LIMIT, PAGE_LIMIT, all_keys

KINDS = ("layout", "format_unknown", "wording")
MAX_ITEMS = 20
#: Verbs that change words. One left after the quotes are taken out means the
#: request asks something of the text, so it is not formatting-only.
CHANGE_VERBS = (
    "add", "remove", "delete", "cut", "change", "replace", "reword", "rewrite", "shorten", "move", "include",
    "insert", "fix", "correct", "update", "strike", "take out",
)  # fmt: skip
#: The fixed words for a spacing number; any other number must be a numeral in the quote.
NUMBER_WORDS = {"double": 2.0, "single": 1.0, "one and a half": 1.5}
#: Words a formatting ask uses. A request with none is not asked about at all ($0).
VOCABULARY = re.compile(
    r"\b(?:margins?|fonts?|typefaces?|type|point|pt|spac\w*|single|double|sizes?|pages?|indent\w*|inch(?:es)?|"
    r"lines?|bold|italics?|underlin\w*|format\w*|layout|shad\w*|borders?|garamond|times|arial|calibri|helvetica|"
    r"courier|cambria|georgia|verdana|palatino|tahoma|century|baskerville)\b",
    re.I,
)
_VERB = re.compile(r"\b(?:" + "|".join(v.replace(" ", r"\s+") for v in CHANGE_VERBS) + r")\b", re.I)
_DIGIT = re.compile(r"\d")
_QUOTED = re.compile(r"\"[^\"]+\"|“[^”]+”|‘[^’]+’|(?<!\w)'[^'\n]+'(?!\w)")
_NUMBER_NAMES = "one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"
_RESPONSE_NO = re.compile(
    r"\b(?:responses?|requests?|interrogator(?:y|ies)|rogs?|rfas?|rfps?|nos?|numbers?|paragraphs?)\.?\s*#?\s*"
    rf"(?:\d+|[ivxlc]+\b|{_NUMBER_NAMES}\b)",
    re.I,
)
_THREAD = re.compile(r"^\s*(?:On\s.+wrote:|-{2,}\s*Original Message\s*-{2,}|From:\s.+)\s*$", re.I | re.M)
#: A greeting and at most three words of name, ended by a comma, colon, "!" or the line's end.
_GREETING = re.compile(
    r"^\s*(?:hi|hello|hey|dear|good\s+(?:morning|afternoon|evening))\b(?:[ \t]+[\w.'-]+){0,3}[ \t]*(?:[,:!]|\n|$)",
    re.I,
)
_SIGNOFF = re.compile(
    r"^\s*(?:thanks|thank\s+you|many\s+thanks|best|best\s+regards|regards|kind\s+regards|sincerely|cheers|thx)\b",
    re.I,
)
_SIGNOFF_LINES = 10
_LAST_THANKS = re.compile(r"(?<=[.!?])\s*(?:thanks|thank\s+you|thx|cheers)\b[^.!?]*[.!?]?\s*$", re.I)


@dataclass
class FormatItem:
    quote: str
    kind: str
    layout: dict[str, Any] = field(default_factory=dict)
    relative: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class FormatAsk:
    items: list[FormatItem]

    def to_dict(self) -> dict[str, Any]:
        return {"items": [i.to_dict() for i in self.items]}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> FormatAsk:
        return cls([FormatItem(**i) for i in d.get("items") or []])

    def layout(self) -> dict[str, Any]:
        """Every layout item's keys, in the order asked (a later ask wins)."""
        out: dict[str, Any] = {}
        for i in self.items:
            if i.kind == "layout":
                out.update(i.layout)
        return out


class FormatAskError(ValueError):
    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems)[:600])
        self.problems = problems


# ---- the model's answer, checked ------------------------------------------------------
def _numbers_in(quote: str) -> set[float]:
    q = " ".join(quote.lower().replace("-", " ").split())
    got = {float(n) for n in re.findall(r"\d+(?:\.\d+)?", q)}
    return got | {v for w, v in NUMBER_WORDS.items() if re.search(rf"\b{w}\b", q)}


def _value_problem(key: str, v: Any) -> str | None:
    typ, lo, hi = all_keys()[key]
    if typ == "limit":
        if v == NO_LIMIT or (isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi):
            return None
        return f'{key} is a whole number of pages from {lo} to {hi}, or "{NO_LIMIT}"'
    if typ is str:
        return None if isinstance(v, str) and _HEX.match(v) else f"{key} is a six-digit RRGGBB colour"
    if typ is bool:
        return None if isinstance(v, bool) else f"{key} is true or false"
    if typ == "rule":
        return None if isinstance(v, bool) or v == "left" else f'{key} is true, false or "left"'
    if typ is int:
        ok = isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi
        return None if ok else f"{key} is a whole number from {lo} to {hi}"
    ok = isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= float(v) <= hi
    return None if ok else f"{key} is a number from {lo} to {hi}"


def _item_problems(it: dict[str, Any], request_text: str) -> list[str]:
    kind, quote = it.get("kind"), it.get("quote")
    layout = it.get("layout") if it.get("layout") is not None else {}
    rel = it.get("relative")
    out: list[str] = []
    if kind not in KINDS:
        return [f"kind is one of {list(KINDS)}"]
    if not (isinstance(quote, str) and _quoted(quote, request_text)):
        out.append("quote is the attorney's own words, copied from the request")
    if not isinstance(layout, dict):
        return [*out, "layout is an object"]
    if kind != "layout":
        if layout or rel:
            out.append(f"a {kind} item carries no layout and no relative")
        return out
    if not layout:
        out.append("a layout item carries a non-empty layout")
    if rel is not None and rel not in RELATIVE:
        out.append(f"relative is one of {list(RELATIVE)}")
    said = _numbers_in(quote) if isinstance(quote, str) else set()
    for k, v in layout.items():
        if k not in all_keys():
            out.append(f"layout key {k!r} is not one of {sorted(all_keys())}")
            continue
        bad = _value_problem(k, v)
        if bad:
            out.append(bad)
        elif _is_number(v) and rel is None and float(v) not in said:
            out.append(f"{k} {v} is a number the quote does not say")
    return out


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def validate(raw: Any, request_text: str) -> FormatAsk:
    """The answer as a ``FormatAsk``, or ``FormatAskError`` naming every problem."""
    got = raw.get("items") if isinstance(raw, dict) else None
    if not isinstance(got, list) or not got:
        raise FormatAskError(["the answer is an object with a non-empty items list"])
    if len(got) > MAX_ITEMS:
        raise FormatAskError([f"at most {MAX_ITEMS} items"])
    problems: list[str] = []
    items: list[FormatItem] = []
    for n, it in enumerate(got, 1):
        if not isinstance(it, dict):
            problems.append(f"item {n} is an object")
            continue
        problems += [f"item {n}: {p}" for p in _item_problems(it, request_text)]
        items.append(
            FormatItem(
                str(it.get("quote") or ""),
                str(it.get("kind") or ""),
                dict(it.get("layout") or {}) if isinstance(it.get("layout"), dict) else {},
                it.get("relative"),
            )
        )
    if problems:
        raise FormatAskError(problems)
    return FormatAsk(items)


# ---- the decision, code's ---------------------------------------------------------------
def message(request_text: str) -> str:
    """The attorney's own message: without the quoted thread, the greeting and the sign-off."""
    text = request_text or ""
    m = _THREAD.search(text)
    if m:
        text = text[: m.start()]
    text = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith(">"))
    text = _GREETING.sub("", text.lstrip(), count=1)
    lines = text.rstrip().splitlines()
    for i, ln in enumerate(lines):
        tail = lines[i:]
        if _SIGNOFF.match(ln) and len(tail) <= _SIGNOFF_LINES and not _asks("\n".join(tail)):
            # A sign-off line ends the message only with a short tail that asks nothing.
            head = _SIGNOFF.split(ln, maxsplit=1)[0]
            return "\n".join([*lines[:i], head]).strip()
    # A sign-off at the end of the last line ("Double-space it. Thanks!"), when it asks nothing.
    text = text.strip()
    m = _LAST_THANKS.search(text)
    return text[: m.start()].rstrip() if m and not _asks(m.group(0)) else text


def _asks(text: str) -> bool:
    """A sign-off's tail that asks something (a change verb, a quoted string, a
    response number) is still the message, never stripped as a signature."""
    return bool(_VERB.search(text) or _QUOTED.search(text) or _RESPONSE_NO.search(text))


def _without(text: str, quote: str) -> str:
    words = re.findall(r"\w+", quote)
    if not words:
        return text
    pat = r"\b" + r"[\W_]+".join(re.escape(w) for w in words) + r"\b"
    return re.sub(pat, " ", text, flags=re.I)


def residue(request_text: str, items: list[FormatItem]) -> str:
    """The attorney's message with every item's quote taken out: what no item accounts for."""
    text = message(request_text)
    for it in sorted(items, key=lambda i: -len(_words(i.quote))):
        text = _without(text, it.quote)
    return text


def residue_problems(text: str) -> list[str]:
    """What in the residue asks something of the words; empty when nothing does."""
    out = []
    if m := _VERB.search(text):
        out.append(f"a change verb ({m.group(0).lower()!r})")
    if _QUOTED.search(text):
        out.append("a quoted string")
    if _RESPONSE_NO.search(text):
        out.append("a response number")
    if _DIGIT.search(text):
        out.append("a digit")
    return out


def format_only(ask: FormatAsk, request_text: str) -> bool:
    """Every item is formatting and nothing outside the items asks anything else."""
    if not ask.items or any(i.kind not in ("layout", "format_unknown") for i in ask.items):
        return False
    return not residue_problems(residue(request_text, ask.items))


def worth_asking(request_text: str) -> bool:
    """The attorney's message uses a formatting word at all; when not, it is
    not formatting-only, decided at $0 with no model call."""
    return bool(VOCABULARY.search(message(request_text)))


def _example(quote: str, kind: str, layout: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"quote": quote, "kind": kind, **({"layout": layout} if layout else {})}


SYSTEM = (
    "You read an attorney's email about a document already filed and list, one item per thing he asks, what he "
    'asks. Return ONLY a JSON object {"items": [...]}. Each item: {"quote": <his exact words for this ask, '
    'copied from the email>, "kind": "layout" | "format_unknown" | "wording", "layout": {...}, "relative": '
    '"more" | "less" (only when he asks for more or less of something without a number)}.\n'
    "kind layout: a change to how the document looks that these keys express: "
    + json.dumps(sorted(all_keys()))
    + ". line_spacing 2.0 is double spacing, 1.0 single, 1.5 one and a half; page_margin_in is every side, in "
    "inches, page_margin_top_in etc. one side; font_size_pt is the body text's type size in points; "
    f'{PAGE_LIMIT} is how many pages he allows, a whole number, or "{NO_LIMIT}" when he says it may run longer; '
    "fills are RRGGBB; *_gap_lines count blank lines. Use only numbers he wrote.\n"
    "kind format_unknown: a change to how it looks that no key expresses (a typeface, a header, a colour of text).\n"
    "kind wording: anything else: adding, removing, rewording, moving or correcting words, numbers or sections, "
    "or a question.\n"
    "Never invent an ask he did not make. Examples: "
    + json.dumps(
        [
            _example("make the margins 1 inch", "layout", {"page_margin_in": 1.0}),
            _example("Double-space it", "layout", {"line_spacing": 2.0}),
            _example("It can go past 2 pages", "layout", {PAGE_LIMIT: NO_LIMIT}),
            _example("Put it in Garamond", "format_unknown"),
            _example("take out the second paragraph", "wording"),
        ]
    )
)


def user(request_text: str, problems: list[str] | None = None) -> str:
    out = f"THE ATTORNEY'S EMAIL:\n{request_text}\n"
    if problems:
        out += "\nYOUR LAST ANSWER WAS REFUSED BY CODE FOR:\n" + "\n".join(f"- {p}" for p in problems)
    return out


__all__ = [
    "CHANGE_VERBS",
    "FormatAsk",
    "FormatAskError",
    "FormatItem",
    "KINDS",
    "SYSTEM",
    "format_only",
    "message",
    "residue",
    "residue_problems",
    "user",
    "validate",
    "worth_asking",
]
