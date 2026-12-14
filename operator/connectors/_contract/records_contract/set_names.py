"""One grammar for the names a firm gives its discovery sets (2026-12-13, PR #4611's one home for sets).

Every reader that turns a firm's words into set types reads them here: the order's mention reader
(packs/law_ca/documents/sets_decided.py), the counts, file names, a revision's stop, the broker's revision
and new-ask readers, and revise/named.py. A grammar of the legal vocabulary, never a list of client values:
party names always come from the order (``skip``).

The four set types (``NAMES``, the plain words a reply uses for each):

* form interrogatories: "form interrogatories", "form rogs", "form interrogs", "form int's", "FROGs",
  "FROG's", "F-ROGS", "f. rogs", "FI"/"FIs" (capitals only), "DISC-001", "Judicial Council interrogatories",
  "Form/Special", "form and special interrogatories";
* special interrogatories: "special" or "specially prepared" interrogatories, "special rogs", "SROGs",
  "SROG's", "S-ROGS", "SI"/"SIs" (capitals only), and the bare noun ("rogs", "interrogatories", "interrogs");
* requests for admission: "RFA", "RFAs", "RFA's", "requests for/to admit", "requests for admission",
  "admissions";
* requests for production: "RFP", "RFPs", "RPDs", "RFPD", "RFPOD", "document requests", "requests for
  documents", "requests for production", "demands for inspection or production", "inspection demands".

The bare noun is never read inside an unknown compound ("P-ROGs"): such a token is ``residue``, the wide net
of set-like words the grammar does not read, which raises the firm's question instead of a guess. The wide net
never fires on a word of a planned party's name ("Rogers"), nor on "progress" or "admissible". "specials" is
not a set name (special damages). Tokens inside a party's printed name are skipped ("SI Trucking").

Standard library only: the broker runs this file on its own interpreter.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass

SROGS, RFAS, RFPS = "special_interrogatories", "requests_for_admission", "requests_for_production"
FROGS = "form_interrogatories"
#: Every set type, in the order a request is told them (the Word sets, then the court's form).
SETS = (SROGS, RFAS, RFPS, FROGS)
#: Each set type's plain words.
NAMES = {
    SROGS: "special interrogatories",
    RFAS: "requests for admission",
    RFPS: "requests for production",
    FROGS: "form interrogatories",
}

# -- normalising ---------------------------------------------------------------------------------------------

#: One character for one: curly quotes, primes and backticks to straight; every dash to "-"; every space-like
#: character to a space. Length-preserving, so a mention's offsets index the text as given.
_SAME_LENGTH = str.maketrans(
    {
        **dict.fromkeys("\u2018\u2019\u201a\u201b\u2032`\u00b4", "'"),
        **dict.fromkeys("\u201c\u201d\u201e\u201f\u2033", '"'),
        **dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d", "-"),
        **dict.fromkeys("".join(map(chr, (0xA0, 0x1680, *range(0x2000, 0x200B), 0x202F, 0x205F, 0x3000))), " "),
        **dict.fromkeys("\t\r\n\f\v", " "),
    }
)


def _plain(text: str) -> str:
    return str(text or "").translate(_SAME_LENGTH)


def plain(text: str) -> str:
    """The words with quotes, dashes and spaces made plain, one character for one: offsets still index the text."""
    return _plain(text)


def norm(text: str) -> str:
    """Words as compared everywhere a quote is looked for: NFKC, curly quotes and dashes made plain,
    non-breaking and other spaces as one space, whitespace collapsed, lower case. A planner's quote counts when
    ``norm(quote)`` is inside ``norm(words)``."""
    return " ".join(_plain(unicodedata.normalize("NFKC", str(text or ""))).split()).lower()


# -- the grammar ---------------------------------------------------------------------------------------------

#: The interrogatories noun: "interrogatories", "interrogs", "rogs" (and a governed "int's").
_NOUN = r"interrogator(?:y|ies)|interrogs?|rogg?(?:'?s)?"
_GOVERNED_NOUN = rf"(?:{_NOUN}|int'?s)"
#: The words that govern it: the form ("form", "Judicial Council") or special ("special", "specially prepared").
_MOD = r"form|judicial\s+council|special(?:ly)?(?:[\s-]+prepared)?"
_JOIN = r"\s*(?:/|&|\+|,?\s*\band\b|,?\s*\bor\b|,)\s*"
#: Letters (or a letter and a dot) stuck to the noun: an unknown compound ("P-ROGs") unless it is f or s.
_STUCK = re.compile(r"\b[a-z0-9]{1,3}[-.]\s?$", re.I)

_INTERROGATORIES = re.compile(
    rf"(?P<form>\bf(?:[-.]\s?)?rogg?(?:'?s)?\b|\bdisc\s?-?\s?0*01\b)"
    rf"|(?P<special>\bs(?:[-.]\s?)?rogg?(?:'?s)?\b)"
    rf"|(?P<pair>\b(?:form\s*/\s*special|special\s*/\s*form)\b(?:\s+{_GOVERNED_NOUN}\b)?)"
    rf"|\b(?:(?P<mods>(?:{_MOD})(?:{_JOIN}(?:{_MOD}))*)[\s-]+)(?P<gnoun>{_GOVERNED_NOUN})\b"
    rf"|\b(?P<noun>{_NOUN})\b",
    re.I,
)
#: Capitals only: "FI", "FIs", "SI", "SIs" (an "si" or "fi" in lower case is not a set).
_CAPS = re.compile(r"\b(?:(?P<fi>FI)|(?P<si>SI))(?:'?s)?\b")
_OTHERS = {
    RFAS: r"requests?\s+(?:for|to)\s+admi(?:t|ssions?)|rfa(?:'?s)?|admissions",
    RFPS: (
        r"requests?\s+for\s+(?:the\s+)?production(?:\s+of\s+documents)?|rfp(?:'?s)?|rpd(?:'?s)?|rfpo?d(?:'?s)?"
        r"|document\s+requests?|requests?\s+for\s+documents|demands?\s+for\s+(?:inspection|production)"
        r"(?:\s+(?:or|and)\s+(?:inspection|production))?|inspection\s+demands?"
    ),
}
_OTHER = re.compile("|".join(f"(?P<{k}>\\b(?:{w})\\b)" for k, w in _OTHERS.items()), re.I)
#: The wide net: set-like tokens the grammar may not read. A letter or two stuck to "rogs", an
#: interrogatories stem, a "rog" stem, "rf" and letters.
_NET = re.compile(r"\b[a-z]{1,3}(?:[-.]\s?)?rogg?(?:'?s)?\b|\binterrog\w*|\brogg?\w*|\brf[a-z]{1,3}(?:'?s)?\b", re.I)

#: Words that never tell a party's name apart (as records_contract.order reads names).
_FILLER = frozenset("the of a an and inc llc l c corp corporation co company ltd lp llp pc".split())


@dataclass(frozen=True)
class Mention:
    """One set named in the words: its set type and its span (``start``, ``end``) in the text as given, with
    the words that name it. One span may name two sets ("form and special interrogatories"). ``bare``: the
    interrogatories noun with no word naming its kind ("the rogs", "interrogatory 3"), read as special."""

    set_type: str
    start: int
    end: int
    text: str
    bare: bool = False


def _name_words(names: Iterable[str]) -> list[frozenset[str]]:
    out = []
    for n in names:
        words = frozenset(w for w in re.findall(r"[a-z0-9]+", str(n).lower()) if w not in _FILLER)
        if words:
            out.append(words)
    return out


def _tokens(text: str) -> list[tuple[int, int, str]]:
    return [(m.start(), m.end(), m.group(0).lower()) for m in re.finditer(r"[A-Za-z0-9]+", text)]


def _skipped(text: str, names: Iterable[str]) -> list[tuple[int, int]]:
    """Spans of the text inside a party's printed name: a run of two or more words of one party's name in a
    row, or a party's whole one-word name."""
    spans: list[tuple[int, int]] = []
    toks = _tokens(text)
    for words in _name_words(names):
        i = 0
        while i < len(toks):
            j = i
            while j < len(toks) and toks[j][2] in words:
                j += 1
            if j - i >= 2 or (j - i == 1 and len(words) == 1):
                spans.append((toks[i][0], toks[j - 1][1]))
            i = max(j, i + 1)
    return spans


def _inside(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    return any(a <= start and end <= b for a, b in spans)


def _one_of_name(token: str, names: list[frozenset[str]]) -> bool:
    return any(token.lower() in w for w in names)


def _interrogatories(text: str, found: re.Match[str]) -> tuple[str, ...]:
    """The sets one interrogatories phrase names; () for a bare noun stuck to an unknown compound."""
    if found.group("form"):
        return (FROGS,)
    if found.group("special"):
        return (SROGS,)
    if found.group("pair"):
        return (SROGS, FROGS)
    mods = found.group("mods")
    if mods is not None:
        low = mods.lower()
        form = re.search(r"\bform\b|judicial", low) is not None
        special = "special" in low
        return tuple(k for k, on in ((SROGS, special), (FROGS, form)) if on)
    if _STUCK.search(text[max(0, found.start() - 6) : found.start()]):
        return ()
    return (SROGS,)


def mentions(text: str, skip: Iterable[str] = ()) -> list[Mention]:
    """Every set the words name, in the order they appear (offsets index ``text`` as given). ``skip``: the
    planned parties' printed names; a token inside one is never a set ("SI Trucking")."""
    plain = _plain(text)
    names = list(skip)
    spans = _skipped(plain, names)
    words = _name_words(names)
    out: list[Mention] = []
    taken: list[tuple[int, int]] = []
    for found in _INTERROGATORIES.finditer(plain):
        if _inside(found.start(), found.end(), spans):
            continue
        bare = found.group("noun") is not None
        for kind in _interrogatories(plain, found):
            out.append(Mention(kind, found.start(), found.end(), text[found.start() : found.end()], bare))
        taken.append((found.start(), found.end()))
    for found in _CAPS.finditer(plain):
        # The letters alone ("SI" of "SIs"): whichever of the two named groups matched.
        letters = found.group("fi") or found.group("si")
        if _inside(found.start(), found.end(), spans) or _one_of_name(letters, words):
            continue
        if any(a < found.end() and found.start() < b for a, b in taken):
            continue
        kind = FROGS if found.group("fi") else SROGS
        out.append(Mention(kind, found.start(), found.end(), text[found.start() : found.end()]))
    for found in _OTHER.finditer(plain):
        if _inside(found.start(), found.end(), spans):
            continue
        kind = next(k for k in _OTHERS if found.group(k))
        out.append(Mention(kind, found.start(), found.end(), text[found.start() : found.end()]))
    return sorted(out, key=lambda m: (m.start, SETS.index(m.set_type)))


def types(text: str, skip: Iterable[str] = ()) -> tuple[str, ...]:
    """The set types the words name, each once, in ``SETS`` order (a mention only: never whether a set is
    wanted, which is the order's decision)."""
    named = {m.set_type for m in mentions(text, skip)}
    return tuple(k for k in SETS if k in named)


def filed(text: str, skip: Iterable[str] = ()) -> tuple[str, ...]:
    """The set types a text names of papers already filed (a revision ask, a delivered file's name): as
    ``types``, except a bare interrogatories noun ("interrogatory 3", "the rogs") names either interrogatories
    set when the text names neither by its type ("fix the answer to interrogatory 2.1" on a delivery of form
    responses is not special interrogatories only)."""
    found = mentions(text, skip)
    named = {m.set_type for m in found if not m.bare}
    if any(m.bare for m in found) and not named & {SROGS, FROGS}:
        named |= {SROGS, FROGS}
    return tuple(k for k in SETS if k in named)


#: How a lane records a filed file it filled on the court's own form, and a Word draft it wrote.
FORM_ROLE, DRAFT_ROLE = "form", "draft"


def filed_kind(name: str, role: str = DRAFT_ROLE, skip: Iterable[str] = ()) -> tuple[str, ...]:
    """The set types one filed file is, from what the job recorded of it: a file filed on the court's form
    (role "form") is form interrogatories; a Word draft is what its name names in the firm's words, a bare
    "Interrogatories" special interrogatories (the Operator never files the court's form as Word; a Word paper
    that answers the form says "Form Interrogatories" in its name); attorney notes, an exhibit and any other
    role name no set. Never the either-set reading of a reply's bare noun (``filed``), which is for what an
    email asks of. ``skip``: the parties' printed names, which a file's name often carries ("RFA to SI Trucking"
    filed requests for admission only)."""
    if role == FORM_ROLE:
        return (FROGS,)
    if role != DRAFT_ROLE:
        return ()
    stem = re.sub(r"\.(?:docx?|pdf)$", "", str(name or ""), flags=re.I).replace("_", " ")
    return types(stem, skip)


#: An item of a filed set: a number right after a set's name ("RFA 5", "SROG No. 3", "RFP #7"), or a number
#: after an item's own lead word ("No. 3", "number 4", "item 2", "#7").
_AFTER_SET = re.compile(r"(?i)\s*(?:nos?\.?\s*|number\s+|#\s*)?\d+")
_ITEM_LEAD = re.compile(r"(?i)\b(?:nos?\.?|number|item)\s*\d+|(?<!\w)#\s*\d+")


def items(text: str, skip: Iterable[str] = ()) -> list[tuple[int, int]]:
    """Where the words name an item of a set (offsets in ``text`` as given). An item is always of a set already
    filed: a reply's words that name one can only ask to change it, never for a new set."""
    plain = _plain(text)
    spans = [(m.start, n.end()) for m in mentions(text, skip) if (n := _AFTER_SET.match(plain, m.end))]
    return sorted(spans + [m.span() for m in _ITEM_LEAD.finditer(plain)])


def residue(text: str, skip: Iterable[str] = ()) -> list[str]:
    """The set-like words the grammar does not read (the wide net), as written: "P-ROGs", "RFIs",
    "interrogation". Never a word of a planned party's name (``skip``), nor a word a mention covers. Any one
    raises the firm's question; none is guessed."""
    plain = _plain(text)
    names = list(skip)
    spans = _skipped(plain, names)
    words = _name_words(names)
    read = [(m.start, m.end) for m in mentions(text, names)]
    out = []
    for found in _NET.finditer(plain):
        a, b = found.start(), found.end()
        if any(x <= a and b <= y for x, y in read) or _inside(a, b, spans):
            continue
        if all(_one_of_name(t, words) for _, _, t in _tokens(found.group(0))):
            continue
        out.append(text[a:b])
    return out


__all__ = [
    "FROGS",
    "NAMES",
    "RFAS",
    "RFPS",
    "SETS",
    "SROGS",
    "DRAFT_ROLE",
    "FORM_ROLE",
    "Mention",
    "filed",
    "filed_kind",
    "items",
    "mentions",
    "norm",
    "plain",
    "residue",
    "types",
]
