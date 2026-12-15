"""What a revision request names, read by code from the request's own words: the targets a change may touch.

A revision changes only what the firm asked for. Before any paid work code reads, from the request text
alone, which parts of which delivered document it names; the agent then proposes one change per target
(changes.py), and a change to anything code did not read here is refused. Code reads a target as:

* NUMBERS after a lead word ("No. 7", "Nos. 4, 7-9 and 15", "#3", "RFP 6", "response 12", "the answer to
  14", "objections to 7 and 9", "On 11, ..."), a form interrogatory series ("the 8 series", "8.x", "all of
  8"), or a run of bare numbers when every one of them is an item some delivered document has ("fix 8.1
  through 8.8"). A figure that labels the matter ("Case No. 24-01877"), a quantity ("2.5 weeks", "$400"), a
  citation or a time is never one. Each number resolves to the one document of the named (or only) set
  that has it: in none is ``revise_no_such_number``, in two is ``revise_which_document``.
* EVERY item: "all objections", "every response", "each answer": every numbered item of the named or only
  numbered document.
* A SECTION by name: a heading whose words appear in the request (Units.sections_named).
* QUOTED words: a quoted string of at least 12 characters that occurs in exactly one paragraph of the
  delivered documents. A quoted string found nowhere is the firm's new wording, not a target.
* The CAPTION: "caption" (court, case number and title), "case number", "court", "title".
* WHOLE SETS reworded: a word asking for a correction ("correct", "corrections", "fix", "change", "revise",
  "update", "amend", "reword", "conform") with the sets it is about ("all RFP, RFA and SROG", "the special
  interrogatories", "every request"), when the request names nothing narrower: every item of each such
  set, each one the agent MAY change (``may_keep``). It changes the items the correction touches and leaves
  the rest as they are; code admits only changes to those items, proves nothing else moved and the
  numbering stayed, and holds a reply that changes none (2026-12-08: an attorney asked to correct every set
  to reflect who was driving, and the request held as naming nothing).
* An APPEND: add plus an item noun with no number after it ("add a new request", "add two interrogatories"):
  the next items after the last. "after 12", "before 3" or "between" makes it a renumbering, which is held
  (``revise_renumbers``): only an append at the end is automatic.

The part of an item a target names: "objection(s)" is the objections, "answer" the answer, otherwise the
whole item. A request that asks for the whole thing again ("redo the whole thing", "start over", "from
scratch") is no revision (``revise_not_a_revision``); one that names nothing code can read is
``revise_not_pinned``. Every number the request names must sit inside a quote an admitted change carries
(``uncovered``), so nothing the firm asked about is dropped.

Mirrors the rules proven on the old drafting route (runners/jobs/jobs/drafting/revise/, 2026-11-24):
numbers.py ``mentions``/``numbers_in``/``series_head`` (lead words, joins, ranges, labels, citations,
quantities, known bare runs), instructions.py ``_home`` (one document per number), ``_series``,
``_spans`` and ``uncovered`` (quotes against the request's words), set_units.py ``named_set_types`` (a set
named in an aside or as where something already is, is not named). Written here because the pack may not
import the old route; the old route is removed later.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Protocol

from records_contract import set_names

#: The declared stops a request code cannot pin ends in; each is a hold for SMD, never a question to the firm.
NOT_PINNED = "revise_not_pinned"
WHICH_DOCUMENT = "revise_which_document"
NO_SUCH_NUMBER = "revise_no_such_number"
RENUMBERS = "revise_renumbers"
NOT_A_REVISION = "revise_not_a_revision"
STOPS = (NOT_PINNED, WHICH_DOCUMENT, NO_SUCH_NUMBER, RENUMBERS, NOT_A_REVISION)

PARTS = ("objections", "answer", "whole")


class Unit(Protocol):
    id: str
    kind: str
    number: Any
    label: str
    parts: Any


class Units(Protocol):
    """One delivered document split into its addressable units (revise/units.py)."""

    units: Any
    shape: str

    def items(self) -> list[Any]: ...

    def sections_named(self, words: Any, /) -> list[Any]: ...

    def quoted(self, text: str, /) -> list[Any]: ...

    def caption(self, field: str, /) -> Any: ...


class Unpinned(Exception):
    """Code could not read from the request what to change: held for SMD under ``code``."""

    def __init__(self, code: str, why: str) -> None:
        super().__init__(f"{code}: {why}")
        self.code, self.why = code, why


@dataclass(frozen=True, order=True)
class Target:
    """One part of one unit of one delivered document: what one change may touch."""

    file: str
    unit: str  # the unit's id: "item:7", "section:2", "caption:court", "para:12"
    part: str  # "objections" | "answer" | "whole"
    #: A whole set's item a correction may leave as it is (WHOLE SETS); not part of the target's identity.
    may_keep: bool = field(default=False, compare=False)


# ---- numbers (mirrors numbers.py) -----------------------------------------------------------------------

#: The words that say a number after them is an item's number ("answer to", "objections to" added here).
_LEAD = (
    r"(?:\bnos?\b\.?|\bnumbers?\b|#|\bresponses?\b(?:\s+(?:to|for))?|\brequests?\b(?:\s+for\s+\w+)?"
    r"|\banswers?\s+(?:to|for)\b|\bobjections?\s+(?:to|for|in)\b"
    r"|\binterrogator(?:y|ies)\b|\brogs?\b|\bsrogs?\b|\bfrogs?\b|\brfps?\b|\brfas?\b|\bitems?\b)"
)
_NUM = r"(?<!\d)(?<!\d\.)\d{1,3}(?:\.\d{1,2})?(?!\.?\d)"
_JOIN = r"(?:\s*(?:,|;|&|\band\b|\bor\b|-|–|—|\bthrough\b|\bthru\b|\bto\b)\s*(?:(?:nos?\.?|#)\s*)?)"
_LIST = rf"{_NUM}(?:{_JOIN}{_NUM})*"
_MENTION = re.compile(rf"(?i){_LEAD}(?:\s*(?:the\s+)?{_LEAD})*\s*({_LIST})")
_ON = re.compile(rf"(?im)(?:^|(?<=[.!?:;\n])\s*)(?:on|for|in|re:?)\s+({_LIST})\s*[,:]")
_RANGE = re.compile(rf"({_NUM})\s*(?:-|–|—|\bthrough\b|\bthru\b|\bto\b)\s*({_NUM})", re.I)
MAX_RANGE = 60
SERIES = ".*"
_HEAD = r"(?<!\d)(?<!\d\.)(\d{1,3})"
_SERIES = re.compile(
    rf"(?i)(?:{_LEAD}\s*)?(?:{_HEAD}\s*-?\s*series\b|{_HEAD}\.[x*](?![\w*])"
    rf"|\ball\s+of\s+(?:{_LEAD}\s*)?{_HEAD}(?![\d.]))"
)
_BARE_LIST = re.compile(rf"(?<![\w$.,/-])({_NUM}(?:{_JOIN}{_NUM})*)(?![\w%]|[.,/-]?\d)", re.I)
_NOT_AN_ITEM = re.compile(r"(?i)\b(?:matter|case|file|claim|policy|docket)\s*$")
_TRAILING_ID = re.compile(r"[-/]\d")
_CITED = re.compile(
    r"(?i)(?:§+|\bsec(?:tion)?s?\.?|\brules?|\bcode|\bpages?|\bpp?\.|\bex(?:hibit)?s?\.?|\bat"
    r"|\bdue|\bdated|\bdeadline(?:\s+(?:is|of))?|\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?)\s*$"
)
_TIME = re.compile(r"(?i)\s*[ap]\.?m\b")
_UNIT = re.compile(
    r"(?i)\s*(?:%|percent\b|per\s+cent\b|times\b|x\b|(?:day|week|month|year|hour|minute|second|foot|feet|inch|inches"
    r"|pound|lb|mile|mph|yard|meter|kilogram|kg|cm|mm|ft|in|hr|min|yr|mo|wk|dollar|cent|visit|page)s?\b)"
)


def _span(a: str, b: str) -> list[str]:
    if "." in a and "." in b and a.split(".")[0] == b.split(".")[0]:
        head, lo, hi = a.split(".")[0], int(a.split(".")[1]), int(b.split(".")[1])
        if lo <= hi and hi - lo <= MAX_RANGE:
            return [f"{head}.{k}" for k in range(lo, hi + 1)]
    if a.isdigit() and b.isdigit() and int(a) <= int(b) and int(b) - int(a) <= MAX_RANGE:
        return [str(k) for k in range(int(a), int(b) + 1)]
    return [a, b]


def _expand(listing: str) -> tuple[str, ...]:
    """A listing's numbers in order, ranges expanded ("7-9" is 7, 8, 9)."""
    out: list[str] = []
    at = 0
    for m in _RANGE.finditer(listing):
        out += re.findall(_NUM, listing[at : m.start()])
        out += _span(m.group(1), m.group(2))
        at = m.end()
    out += re.findall(_NUM, listing[at:])
    return tuple(dict.fromkeys(out))


def series_head(n: str) -> str | None:
    """``"8"`` for the series ``"8.*"``; None for an item number."""
    return n[: -len(SERIES)] if n.endswith(SERIES) else None


def _a_label(text: str, s: int, e: int) -> bool:
    return bool(_NOT_AN_ITEM.search(text[max(0, s - 20) : s]) or _TRAILING_ID.match(text, e))


def _cited(text: str, s: int, e: int) -> bool:
    return bool(_CITED.search(text[max(0, s - 12) : s]) or _TIME.match(text, e))


def _known_runs(text: str, known: frozenset[str]) -> list[tuple[int, int, tuple[str, ...]]]:
    """Each run of bare numbers every one of which is an item a delivered document has. Only a run of two or
    more numbers ("2 and 4", "8.1 through 8.8") or a dotted number ("10.1"): a lone whole number with no lead
    word is a count ("add the 3 photos", "attach the 2 police reports"), never an item (review 2026-12-07)."""
    out = []
    for m in _BARE_LIST.finditer(text) if known else ():
        nums = _expand(m.group(1))
        if len(nums) < 2 and not all("." in n for n in nums):
            continue
        quantity = _UNIT.match(text, m.end(1)) or text[: m.start(1)].rstrip().endswith("$")
        if nums and set(nums) <= known and not quantity and not _cited(text, m.start(1), m.end(1)):
            if not _a_label(text, m.start(1), m.end(1)):
                out.append((m.start(1), m.end(1), nums))
    return out


def mentions(text: str, known: frozenset[str] = frozenset()) -> list[tuple[int, int, tuple[str, ...]]]:
    """Every place ``text`` names item numbers: (start, end, the numbers), a series as ``N.*``."""
    text = text or ""
    found = [(m.start(), m.end(), _expand(m.group(1))) for m in _MENTION.finditer(text)]
    found += [(m.start(1), m.end(1), _expand(m.group(1))) for m in _ON.finditer(text)]
    found += [(m.start(), m.end(), (next(g for g in m.groups() if g) + SERIES,)) for m in _SERIES.finditer(text)]
    found = [f for f in found if not _a_label(text, f[0], f[1])]
    found += _known_runs(text, known)
    found.sort(key=lambda f: (f[0], -f[1]))
    out: list[tuple[int, int, tuple[str, ...]]] = []
    for s, e, nums in found:  # a mention inside a longer one is the same mention
        if out and s < out[-1][1]:
            continue
        out.append((s, e, nums))
    return out


def numbers_in(text: str, known: frozenset[str] = frozenset()) -> tuple[str, ...]:
    return tuple(dict.fromkeys(n for _s, _e, nums in mentions(text, known) for n in nums))


# ---- the set a request names (mirrors set_units.named_set_types) ---------------------------------------

_PAREN = re.compile(r"\([^()]*\)|\[[^\[\]]*\]")
_EXAMPLE = re.compile(r"\b(?:such\s+as|e\.\s?g\.|for\s+(?:example|instance))[^.;:\n]*", re.I)
_REFERENCE = re.compile(r"\b(?:identified|listed|disclosed|referenced|elsewhere)\b[^.;:\n]{0,40}$", re.I)


def _without_asides(text: str) -> str:
    prev = None
    while prev != text:
        prev, text = text, _PAREN.sub(" ", text)
    return _EXAMPLE.sub(" ", text)


def named_set_types(text: str) -> set[str]:
    """The set types ``text`` names as the documents to change, read by the one grammar of set names
    (records_contract.set_names ``filed``: a bare interrogatories noun names either interrogatories set when the
    text names neither by its type); an aside or a reference names none."""
    text = _without_asides(text or "")
    for m in reversed(set_names.mentions(text)):
        if _REFERENCE.search(text[max(0, m.start - 60) : m.start]):
            text = text[: m.start] + " " * (m.end - m.start) + text[m.end :]
    return set(set_names.filed(text))


#: Words before a set's name that make it a reference to where something already is ("to match the SROG
#: responses", "consistent with the RFP responses"), never a set to change (revise/coverage.py).
_AS_REFERENCE = re.compile(
    r"(?i)\b(?:match(?:es|ing)?|consistent\s+with|same\s+as|as\s+(?:in|with)|like|per|according\s+to|see|"
    r"refer(?:s|ring)?\s+to|cited\s+in|identified\s+in|listed\s+in|referenced\s+in|in\s+line\s+with)"
    r"(?:\s+(?:the|our|its|their|that|those|these))?\s*$"
)


def without_set_references(text: str) -> str:
    """``text`` with each set name blanked that stands as a reference ("to match SROG 5"): what is left names
    the sets the request is about changing."""
    text = text or ""
    for m in reversed(set_names.mentions(text)):
        if _AS_REFERENCE.search(text[max(0, m.start - 40) : m.start]):
            text = text[: m.start] + " " * (m.end - m.start) + text[m.end :]
    return text


def set_type_of(file: str, units: Units) -> str | None:
    """The set type a delivered document is, from its caption title and its file name; None when neither says."""
    title = ""
    cap = units.caption("title")
    if cap is not None:
        title = _text_of_parts(cap)
    for text in (title, file):
        hit = set_type_in(text)
        if hit is not None:
            return hit
    return None


def set_type_in(text: str) -> str | None:
    """The one set type ``text`` (a title, a file name) names; None when it names none or more than one."""
    hit = set_names.filed(text or "")
    return hit[0] if len(hit) == 1 else None


def _text_of_parts(unit: Any) -> str:
    parts = getattr(unit, "parts", None)
    if isinstance(parts, dict):
        return " ".join(str(v) for v in parts.values())
    return str(getattr(unit, "label", "") or "")


# ---- the other target shapes ---------------------------------------------------------------------------

_NOT_A_REVISION = re.compile(
    r"(?i)\b(?:start\s+over|from\s+scratch|(?:a\s+)?(?:new|fresh)\s+draft|"
    r"(?:redo|rewrite|redraft|re-?do)\s+(?:the\s+)?(?:whole|entire|all|everything)\b|"
    r"(?:redo|rewrite|redraft)\s+(?:it|this|them)\s*(?:all\b|completely\b|entirely\b|from\b)|"
    r"(?:redo|rewrite|redraft)\s+(?:the\s+)?(?:document|brief|memo|responses|outline|set)\b"
    r"(?!\s*(?:to|for|in|nos?\.?|#|numbers?)?\s*\d))"
)
_EVERY = re.compile(r"(?i)\b(?:all|every|each)\s+(?:of\s+the\s+)?(?:the\s+)?(objections?|responses?|answers?)\b")
_QUOTED = re.compile(r"[\"“”]([^\"“”\n]{12,})[\"“”]")
_CAPTION = {
    "caption": re.compile(r"(?i)\bcaption\b"),
    # "Case No. 24-01877 ..." labels the matter: a field named with its value after it is no target.
    "case_number": re.compile(r"(?i)\bcase\s+(?:number\b|no\b\.?|#)(?!\.)(?!\s*:?\s*\d)"),
    "court": re.compile(r"(?i)\bcourt\b(?!\s+(?:order|date|reporter|ruling|hearing))"),
    "title": re.compile(r"(?i)\b(?:document\s+)?title\b"),
}
_ITEM_NOUN = r"(?:special\s+|form\s+)?(?:requests?|interrogator(?:y|ies)|rfas?|rfps?|items?|questions?)"
_UNITS = "one two three four five six seven eight nine".split()
_TEENS = "ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50}
#: How many items an append asks for, in words, to fifty ("a", "another", "six", "twenty-one").
_COUNT: dict[str, int] = {"a": 1, "an": 1, "another": 1}
_COUNT |= {w: i for i, w in enumerate(_UNITS, 1)} | {w: i for i, w in enumerate(_TEENS, 10)}
for _w, _n in _TENS.items():
    _COUNT[_w] = _n
    if _n < 50:
        _COUNT |= {f"{_w}-{u}": _n + i for i, u in enumerate(_UNITS, 1)} | {
            f"{_w} {u}": _n + i for i, u in enumerate(_UNITS, 1)
        }
_COUNT_WORD = "|".join(sorted((re.escape(w) for w in _COUNT), key=len, reverse=True))
#: The most items one revision appends; a larger count is no revision code makes (held: not pinned).
MAX_APPEND = 50
_APPEND = re.compile(
    rf"(?i)\b(?:add|append|include)\s+(?:({_COUNT_WORD}|\d+)\s+)?"
    rf"(?:new\s+|additional\s+|more\s+|further\s+)*{_ITEM_NOUN}\b(?!\s*(?:no\.?|#|number)?\s*\d)"
)
_POSITION = re.compile(
    r"(?i)\b(?:after|before|between|ahead\s+of|following)\s+(?:no\.?\s*|#|number\s+|item\s+|request\s+)?\d"
)
_INSERT = re.compile(rf"(?i)\binsert\b[^.;\n]{{0,40}}{_ITEM_NOUN}")
MIN_QUOTE = 12


def _part(quote: str) -> str:
    """The part of an item ``quote`` names: the objections, the answer, or the whole item."""
    objections = re.search(r"(?i)\bobjections?\b", quote)
    answer = re.search(r"(?i)\banswers?\b", quote)
    if objections and not answer:
        return "objections"
    if answer and not objections:
        return "answer"
    return "whole"


def _numbered(docs: dict[str, Units]) -> dict[str, Units]:
    return {f: u for f, u in docs.items() if u.items()}


def _item_numbers(units: Units) -> list[str]:
    return [str(u.number) for u in units.items()]


def known_numbers(docs: dict[str, Units]) -> frozenset[str]:
    return frozenset(n for u in docs.values() for n in _item_numbers(u))


def _scope(request: str, docs: dict[str, Units], *, strict: bool = True) -> dict[str, Units]:
    """The numbered documents the request is about: those of the set types it names, or all of them. A set it
    names that no delivered document is never falls back to another set's item of the same number (review
    2026-12-07: "Special Interrogatory No. 3" pinned the production responses' No. 3); a document whose set
    type neither its title nor its name says may still be the one meant.

    Only a read that resolves a number or an item (a number mention, "every response", an append) calls this,
    and only once the request makes that mention: a set the request names is then the set the item is in. A set
    named anywhere else is what the words are about ("remove the interrogatory citations" in a brief), never a
    reason to hold the request (2026-12-14: a brief's revision was held as ``revise_no_such_number`` though it
    named no number). ``strict=False`` is for a read with a fallback of its own (an exhibit): with no numbered
    document delivered it answers {}, since a set named in a brief's revision is what its words are about; with
    one delivered that is not the named set it still holds, never moving the change to another set."""
    numbered = _numbered(docs)
    named = named_set_types(request)
    if not named:
        return _for_party(request, numbered)
    picked = {f: u for f, u in numbered.items() if set_type_of(f, u) in named}
    unsaid = {f: u for f, u in numbered.items() if set_type_of(f, u) is None}
    if not picked and not unsaid:
        if not strict and not numbered:
            return {}
        said = ", ".join(sorted(k.replace("_", " ") for k in named))
        raise Unpinned(NO_SUCH_NUMBER, f"the request names {said}, and no delivered document is that set")
    return _for_party(request, picked or unsaid)


def _one_document(pool: dict[str, Units], what: str) -> str:
    if len(pool) == 1:
        return next(iter(pool))
    if not pool:
        raise Unpinned(NOT_PINNED, f"{what}: no delivered document has numbered items")
    raise Unpinned(WHICH_DOCUMENT, f"{what}: {len(pool)} delivered documents could be meant")


def _home(n: str, pool: dict[str, Units]) -> str:
    """The one document of ``pool`` that has item ``n`` (mirrors instructions._home)."""
    hits = [f for f, u in pool.items() if n in _item_numbers(u)]
    if not hits:
        raise Unpinned(NO_SUCH_NUMBER, f"item {n} is in no delivered document")
    if len(hits) > 1:
        raise Unpinned(WHICH_DOCUMENT, f"item {n} is in {len(hits)} delivered documents; the request names neither")
    return hits[0]


def _series(head: str, pool: dict[str, Units]) -> list[tuple[str, str]]:
    """Every ``head``.k item of the one document that has them and no item ``head`` (mirrors instructions._series)."""
    homes = [
        f
        for f, u in pool.items()
        if head not in _item_numbers(u) and any(x.startswith(f"{head}.") for x in _item_numbers(u))
    ]
    if not homes:
        raise Unpinned(NO_SUCH_NUMBER, f"the {head} series is in no delivered document")
    if len(homes) > 1:
        raise Unpinned(WHICH_DOCUMENT, f"the {head} series is in {len(homes)} delivered documents")
    return [(homes[0], x) for x in _item_numbers(pool[homes[0]]) if x.startswith(f"{head}.")]


def _numbers_targets(
    text: str, request: str, docs: dict[str, Units], known: frozenset[str]
) -> tuple[list[Target], list[tuple[int, int, tuple[str, ...]]]]:
    out: list[Target] = []
    found = _outside_appends(text, mentions(text, known))
    if not found:  # no number mentioned: a set the request names scopes nothing here
        return out, found
    pool = _scope(request, docs)
    for s, e, nums in found:
        # The part a mention names is read from its own clause: from the sentence start up to the mention.
        clause_start = max(text.rfind(c, 0, s) for c in ".;\n") + 1
        part = _part(text[clause_start:e])
        for n in nums:
            head = series_head(n)
            homes = _series(head, pool) if head else [(_home(n, pool), n)]
            out += [Target(f, f"item:{x}", part) for f, x in homes]
    return out, found


def _every_targets(text: str, request: str, docs: dict[str, Units]) -> list[Target]:
    out: list[Target] = []
    for m in _EVERY.finditer(text):
        noun = m.group(1).lower()
        part = "objections" if noun.startswith("objection") else "answer" if noun.startswith("answer") else "whole"
        f = _one_document(_scope(request, docs), f"'{m.group(0)}'")
        out += [Target(f, f"item:{n}", part) for n in _item_numbers(docs[f])]
    return out


_CORRECTION = re.compile(
    r"(?i)\b(?:(?:correct|fix|change|revise|update|amend|edit|reword|conform)(?:s|ed|ing)?|corrections?)\b"
)
#: A request about how the document looks: its line spacing, its underlining, its formatting. One that asks
#: for formatting and nothing else gets each document it is about written again by code in the firm's own
#: formatting (formatting.py; 2026-12-13: two of the firm's seven workspace revisions were formatting alone, both
#: held for SMD when this refused them). One that also names a part to change, or quotes words, is still held
#: for SMD before any paid run, never pinned as a change of words beside formatting nor formatting beside one.
_FORMATTING = re.compile(
    r"(?i)\b(?:formatting|re-?format\w*|(?:double|single)[- ]?spac\w*|line\s+spacing|underlin\w*)\b"
)
#: Every set, named by what it is rather than by its type: "every request", "all of the discovery".
_ALL_SETS = re.compile(
    r"(?i)\b(?:all|every|each|both)\s+(?:of\s+)?(?:the\s+|our\s+|these\s+|those\s+)?"
    r"(?:(?:\d{1,2}|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\s+)?"
    r"(?:discovery|requests?|sets?|papers?|documents?)\b"
)
#: Discovery named by what it is, after which a party may follow ("the discovery to Dana Roe").
_PAPERS = re.compile(r"(?i)\b(?:discovery|requests?|sets?|papers?|documents?)\b")
#: Where a party is named after a set: "to", "directed to", "for", "propounded to", "served on".
_TO_PARTY = re.compile(
    r"(?i)\s*,?\s*(?:directed\s+to|propounded\s+(?:to|on)|served\s+on|to|for|on)\s+([^.;:!?\n]{1,120})"
)
#: Words of a file's name or title that never tell one party's paper from another's.
_NOT_A_NAME = frozenset("the and set one two three four five plaintiff plaintiffs defendant defendants docx".split())


def _file_words(f: str, units: Units) -> set[str]:
    cap = units.caption("title")
    title = _text_of_parts(cap) if cap is not None else ""
    return {w for w in re.findall(r"[a-z]{3,}", f"{f} {title}".lower()) if w not in _NOT_A_NAME}


def _for_party(text: str, pool: dict[str, Units]) -> dict[str, Units]:
    """The pool narrowed to one party's papers when the request names a party with the set ("the special
    interrogatories to Dana Roe"): the words after the set that tell some of the pool's files (their names and
    titles) from the rest. Words that tell no file apart ("to reflect who was driving") narrow nothing."""
    if len(pool) < 2:
        return pool
    words = {f: _file_words(f, u) for f, u in pool.items()}
    every = set().union(*words.values())
    telling = every - set.intersection(*words.values())
    anchors = [m.end for m in set_names.mentions(text)] + [m.end() for m in _PAPERS.finditer(text)]
    for end in sorted(anchors):
        m = _TO_PARTY.match(text, end)
        run: list[str] = []  # the name right after "to": the words of the files' names it opens with
        for w in re.findall(r"[a-z]+", m.group(1).lower()) if m else []:
            if w in _NOT_A_NAME or len(w) < 3 and not run:
                continue
            if w not in every:
                break
            run.append(w)
        said = set(run) & telling
        narrowed = {f: u for f, u in pool.items() if said and said <= words[f]}
        if narrowed:
            return narrowed
    return pool


def _before_items(units: Units) -> list[Any]:
    """The paragraphs and headed sections between the caption and item 1: the preliminary statement and the
    definitions ("Change the definition of YOU in each set") a correction of whole sets may change."""
    out = []
    for u in units.units:
        if u.kind == "item":
            break
        if u.kind in ("paragraph", "section"):
            out.append(u)
    return out


def _whole_set_targets(text: str, docs: dict[str, Units]) -> list[Target]:
    """Every item of each set a correction of whole sets names, and the paragraphs before its first item,
    each one the agent may leave as it is; only the named party's papers when the request names one."""
    if not _CORRECTION.search(text):
        return []
    numbered = _numbered(docs)
    if not numbered:  # no delivered set: a set named in a brief's or memo's revision is what its words are about
        return []
    types = named_set_types(text)
    if types:
        pool = {f: u for f, u in numbered.items() if set_type_of(f, u) in types}
        if not pool:
            said = ", ".join(sorted(k.replace("_", " ") for k in types))
            raise Unpinned(NO_SUCH_NUMBER, f"the request names {said}, and no delivered document is that set")
    elif _ALL_SETS.search(text):
        pool = numbered
    else:
        return []
    pool = _for_party(text, pool)
    out: list[Target] = []
    for f in sorted(pool):
        out += [Target(f, u.id, "whole", may_keep=True) for u in _before_items(pool[f])]
        out += [Target(f, f"item:{n}", "whole", may_keep=True) for n in _item_numbers(pool[f])]
    return out


def _section_targets(text: str, docs: dict[str, Units]) -> list[Target]:
    out: list[Target] = []
    for f, u in docs.items():
        if u.shape != "sections":
            continue
        out += [Target(f, s.id, "whole") for s in u.sections_named(text)]
    return out


def _quoted_targets(text: str, docs: dict[str, Units]) -> list[Target]:
    """A quoted string that occurs in exactly one paragraph of all the delivered documents; one found nowhere
    is the firm's new wording; one found in several paragraphs is no target (it names nothing alone)."""
    out: list[Target] = []
    for m in _QUOTED.finditer(text):
        said = m.group(1).strip()
        hits = [(f, x) for f, u in docs.items() for x in u.quoted(said)]
        if len(hits) == 1:
            f, x = hits[0]
            out.append(Target(f, x.id, "whole"))
    return out


def _caption_targets(text: str, request: str, docs: dict[str, Units]) -> list[Target]:
    fields: list[str] = []
    if _CAPTION["caption"].search(text):
        fields += ["court", "case_number", "title"]
    fields += [k for k in ("case_number", "court", "title") if _CAPTION[k].search(text)]
    if not fields:
        return []
    fields = list(dict.fromkeys(fields))
    have = {f: u for f, u in docs.items() if any(u.caption(k) is not None for k in fields)}
    named = named_set_types(request)
    pool = {f: u for f, u in have.items() if set_type_of(f, u) in named} if named else {}
    f = _one_document(pool or have, "the caption")
    return [Target(f, f"caption:{k}", "whole") for k in fields if docs[f].caption(k) is not None]


def _outside_appends(
    text: str, found: list[tuple[int, int, tuple[str, ...]]]
) -> list[tuple[int, int, tuple[str, ...]]]:
    """The number mentions outside an append's own words: what follows "add a new request" to the end of its
    sentence is the new item's text ("asking whether fact number 6 is true"), never an item to change."""
    owned = []
    for m in _APPEND.finditer(text):
        ends = [i for i in (text.find(c, m.end()) for c in ".;\n") if i != -1]
        owned.append((m.start(), min(ends) if ends else len(text)))
    return [f for f in found if not any(a <= f[0] and f[1] <= b for a, b in owned)]


_EXHIBIT = re.compile(
    r"(?i)\b(?:add|attach|include|append|replace|update|cut)\b[^.;\n]{0,80}\bexhibits?\b"
    r"|\bexhibits?\b[^.;\n]{0,60}\b(?:add|attach|include|append|replace)"
)


def _exhibit_targets(text: str, request: str, docs: dict[str, Units]) -> list[Target]:
    """An exhibit the request asks to add or change: the one document of the set it goes with. Which exhibit,
    and which pages of which file, the change names; code cuts them (exhibits.py)."""
    if not _EXHIBIT.search(text):
        return []
    pool = _scope(request, docs, strict=False) or docs
    f = _one_document(pool, "the exhibit")
    return [Target(f, EXHIBIT, "whole")]


#: The target an exhibit change carries: the exhibits that go with a document, never one of its units.
EXHIBIT = "exhibit"


def _append_targets(text: str, request: str, docs: dict[str, Units]) -> list[Target]:
    if _INSERT.search(text) or (_APPEND.search(text) and _POSITION.search(text)):
        raise Unpinned(RENUMBERS, "an item placed among the others renumbers them; only an append at the end is code's")
    out: list[Target] = []
    for m in _APPEND.finditer(text):
        word = " ".join((m.group(1) or "a").lower().split())
        count = int(word) if word.isdigit() else _COUNT.get(word, 1)
        if not 1 <= count <= MAX_APPEND:
            raise Unpinned(NOT_PINNED, f"{count} new items is more than one revision appends")
        f = _one_document(_scope(request, docs), f"'{m.group(0)}'")
        nums = _item_numbers(docs[f])
        if not nums or not all(n.isdigit() for n in nums):
            raise Unpinned(RENUMBERS, "an item appended to a document whose items are not numbered 1, 2, 3")
        last = max(int(n) for n in nums)
        out += [Target(f, f"item:{last + k}", "whole") for k in range(1, count + 1)]
    return out


def read(text: str, request: str, docs: dict[str, Units]) -> list[Target]:
    """Every target ``text`` (the whole request, or a quote from it) names, in its order, once each.
    ``request`` is the whole request: it says which set is meant. Raises Unpinned when a target it names
    cannot be resolved to exactly one unit of one delivered document."""
    if _NOT_A_REVISION.search(text):
        raise Unpinned(NOT_A_REVISION, "the request asks for the document again, not a change to it")
    known = known_numbers(docs)
    numbered, _ = _numbers_targets(text, request, docs, known)
    out = (
        numbered
        + _every_targets(text, request, docs)
        + _append_targets(text, request, docs)
        + _caption_targets(text, request, docs)
        + _section_targets(text, docs)
        + _quoted_targets(text, docs)
        + _exhibit_targets(text, request, docs)
    )
    if not out:  # nothing narrower named: a correction of whole sets, when the request asks for one
        out = _whole_set_targets(text, docs)
    return list(dict.fromkeys(out))


FORMATTING_REFUSED = "the request asks for a change of formatting, which a revision does not make"


def pin(request: str, docs: dict[str, Units]) -> list[Target]:
    """The targets the request names, or Unpinned. Code reads them before any paid work."""
    if not docs:
        raise Unpinned(NOT_PINNED, "no delivered document to revise")
    if _FORMATTING.search(request):
        # A request about formatting is read by two reads before this (format_reads.py, flow.py ``draft``): one
        # that reaches here is not formatting alone, and is held as it always was.
        raise Unpinned(NOT_PINNED, FORMATTING_REFUSED)
    got = read(request, request, docs)
    if not got:
        raise Unpinned(NOT_PINNED, "the request names no item, section, quoted words, caption field or append")
    return got


# ---- a quote against the request (mirrors instructions._spans / uncovered) ------------------------------


def _words(text: str) -> list[str]:
    return [w.lower() for w in re.findall(r"\w+", text or "")]


def spans(quote: str, text: str) -> list[tuple[int, int]]:
    """Where ``quote``'s words stand in ``text``, as character spans (punctuation and spacing ignored)."""
    words = [(m.start(), m.end(), m.group(0).lower()) for m in re.finditer(r"\w+", text)]
    want = _words(quote)
    out = []
    for i in range(len(words) - len(want) + 1):
        if want and [w[2] for w in words[i : i + len(want)]] == want:
            start = words[i][0]
            while start and text[start - 1] == "#":
                start -= 1
            out.append((start, words[i + len(want) - 1][1]))
    return out


def in_request(quote: str, request: str) -> bool:
    return bool(spans(quote, request))


def uncovered(request: str, quotes: Iterable[str], docs: dict[str, Units]) -> list[str]:
    """Each place the request names an item number outside every quote an admitted change carries."""
    held = [s for q in quotes for s in spans(q, request)]
    out = []
    for s, e, nums in _outside_appends(request, mentions(request, known_numbers(docs))):
        if not any(a <= s and e <= b for a, b in held):
            out.append(f"the request names {', '.join(nums)} in words no change carries")
    return out


__all__ = [
    "MIN_QUOTE",
    "NOT_A_REVISION",
    "NOT_PINNED",
    "NO_SUCH_NUMBER",
    "RENUMBERS",
    "STOPS",
    "Target",
    "Unpinned",
    "WHICH_DOCUMENT",
    "in_request",
    "known_numbers",
    "mentions",
    "named_set_types",
    "numbers_in",
    "pin",
    "read",
    "series_head",
    "spans",
    "uncovered",
]
