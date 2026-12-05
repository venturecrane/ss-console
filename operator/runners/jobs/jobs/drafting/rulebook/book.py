"""The firm's phrase book: the standard wording code writes into a response.

Authored as an optional top-level section of ``drafting-firm.yaml``::

    phrase_book: {path: <a JSON file pinned in inputs>, stages: [revise | first_draft, ...],
                  check_after: [revise | first_draft, ...]}   (check_after OPTIONAL)

Absent, nothing reads it and every job runs as it did before the section
existed. ``stages`` switches the rules stage on per mode, so revisions can go on
before first drafts. ``check_after`` switches on, per mode the stage runs in,
one more reader after drafting that checks the finished document against every
rule code did not make (``check.py``). The file is a list of entries ``{key, kind, text, names,
sets, source}`` (design C). ``{item}`` in an entry's text is the response's own
word for what it answers ("Request", "Interrogatory"); ``{exhibit}`` is the
exhibit letters code fills from the document's own index.

A rule whose own words are the firm's wording (quoted, or stated: "state that
the responding party will not respond further") adds an entry of its own at the
job's rule read (``reading.py``), keyed ``<rule id>#<clause>``, so such a rule
needs no change to the book file.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from .types import MODES

KEY = "phrase_book"
KEYS = ("path", "stages")
#: The section's optional keys: the modes the after-draft check runs in (``check.py``).
OPTIONAL_KEYS = ("check_after",)
KINDS = ("objection", "disposition", "transition", "statement")
ENTRY_KEYS = ("key", "kind", "text", "names", "sets", "source")
#: The fewest words a long-form objection's shared lead-in has (``Book.objection_lead``).
LEAD_WORDS = 4

_FOLD = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', " ": " "})
#: Exhibit letters as they read once folded: "a", "a and b", "a, b and c".
_LETTERS = r"[a-z]{1,2}(?:(?:,\s*(?:and\s+)?|\s+and\s+)[a-z]{1,2})*"
_SLOT = re.compile(r"(\{item\}|\{exhibit\})")

#: The one table of an objection ground's names, compared as folded words: a
#: rule, a marker or a book entry that names any of a group's words names that
#: ground (2026-11-25: a rule saying "Privilege" allowed no entry, because the
#: firm's attorney-client entries are named "attorney-client").
GROUNDS: dict[str, tuple[str, ...]] = {
    "attorney_client": ("privilege", "privileged", "attorney client", "attorney-client", "attorney client privilege"),
    "work_product": ("work product", "work-product", "attorney work product", "work product doctrine"),
}


_SLOT_START = re.compile(r"(?:^|[.!?:]\s+)$")
_COUNT = re.compile(
    r"(?i)(?:\b(?:seen|found|used|in|on)\s+)?\b(\d+)\s*(?:of\s+\d+\s+)?(?:(?:filed|served|signed)\s+)?(?:finals?|final\s+documents?|documents?|files?|"
    r"responses?|times?)\b|\bx\s*(\d+)\b|\bcount\s*[:=]\s*(\d+)"
)
_DOC_REF = re.compile(r"(?i)\.(?:docx?|pdf)\b|^[0-9a-f-]{8,}$|^[A-Za-z0-9_-]+#\d+$")


def source_uses(source: str) -> int | None:
    """The number of finished documents an entry's ``source`` says carry it
    (``Book.uses``); None when it says none. A rule's own entry
    (``rule:<id>``) is never a count."""
    text = str(source or "").strip()
    if not text or text.startswith("rule:"):
        return None
    m = _COUNT.search(text)
    if m:
        return int(next(g for g in m.groups() if g))
    items = [p.strip() for p in re.split(r"[;,|\n]", text) if p.strip()]
    refs = [p for p in items if _DOC_REF.search(p)]
    return len(refs) if refs and len(refs) == len(items) else None


def fill_item(text: str, word: str) -> str:
    """``text`` with its ``{item}`` slots filled by the response's own word for
    what it answers, in lower case mid-sentence ("objects to this
    interrogatory", "this request") and capitalised only where it starts a
    sentence. The firm's finals write it so (2026-11-25: the lane wrote "this
    Interrogatory")."""
    out, at = [], 0
    for m in re.finditer(r"\{item\}", text):
        out.append(text[at : m.start()])
        starts = bool(_SLOT_START.search("".join(out)))
        out.append(word[:1].upper() + word[1:].lower() if starts else word.lower())
        at = m.end()
    return "".join(out) + text[at:]


def _bare_words(text: str) -> str:
    return " ".join(re.findall(r"\w+", fold(text)))


def ground_groups(text: str) -> set[str]:
    """The grounds of :data:`GROUNDS` that ``text`` names by any of their words."""
    hay = f" {_bare_words(text)} "
    return {g for g, names in GROUNDS.items() if any(f" {_bare_words(n)} " in hay for n in names)}


def entry_groups(entry: Entry) -> set[str]:
    """The grounds of :data:`GROUNDS` an entry is, by its short names. A work
    product entry named "work product privilege" is not an attorney-client one."""
    groups: set[str] = set().union(*(ground_groups(n) for n in entry.names)) if entry.names else set()
    explicit = any(" attorney client " in f" {_bare_words(n).replace('_', ' ')} " for n in entry.names)
    if "work_product" in groups and not explicit:
        groups.discard("attorney_client")
    return groups


def norm(text: str) -> str:
    """Curly quotes and spacing folded, case kept."""
    return " ".join(str(text or "").translate(_FOLD).split())


def fold(text: str) -> str:
    """Words as two are compared: curly quotes, spacing and case folded."""
    return norm(text).casefold()


def bare(text: str) -> str:
    """``fold`` with end punctuation off: "... Exhibit B" and "... Exhibit B." are one sentence."""
    return fold(text).rstrip(" .;,:")


@lru_cache(maxsize=512)
def exhibit_pattern(text: str) -> re.Pattern[str]:
    """``text`` (its ``{item}`` already filled) as a pattern over a ``bare``
    sentence whose ``{exhibit}`` slots take exhibit letters and nothing else."""
    return _pattern(text)


@lru_cache(maxsize=4096)
def _bare_cached(text: str) -> str:
    return bare(text)


# The one form a removal is cut and proven by (review of #4348, 2026-12-03): bare
# word tokens, case folded, soft hyphens, zero-width characters and footnote
# marks gone, subpart markers dropped, punctuation ignored. A sentence with a
# dropped comma, ";" for ":", "(a)" between its halves, a soft hyphen inside a
# word or "comply¹." is the same words.
#: Gone from a word: soft hyphen, zero-width characters, superscripts (footnote marks).
_DROP = frozenset("­​‌‍⁠﻿¹²³⁰ⁱ⁴⁵⁶⁷⁸⁹ⁿ")
_MARKER = re.compile(r"\((?:[a-h]|[ivx]{1,4})\)")
_WORD = re.compile(r"\w+")
#: A mark that ends one sentence or clause and starts the next.
_STOP = re.compile(r"[.:;?!]")
#: What opens a sentence before its first word.
_OPENS = "\"'“‘(["
_TOKEN_SLOT = {"{item}": r"\w+(?: \w+){0,4}?", "{exhibit}": r"\w{1,2}(?: (?:and )?\w{1,2})*"}


def _clean_map(text: str) -> tuple[str, list[int]]:
    """``text`` cleaned for comparison, and each cleaned character's offset in
    ``text`` (a subpart marker becomes spaces, a dropped mark goes)."""
    spaced = _MARKER.sub(lambda m: " " * len(m.group()), str(text or ""))
    keep = [i for i, ch in enumerate(spaced) if ch not in _DROP]
    return "".join(spaced[i] for i in keep), keep


def _clean(text: str) -> str:
    return _clean_map(text)[0]


def tokens(text: str) -> tuple[str, ...]:
    """``text``'s words in the one comparison form."""
    return tuple(w.casefold() for w in _WORD.findall(_clean(text)))


@dataclass(frozen=True)
class Form:
    """An entry's words in the comparison form: a pattern over tokens joined by
    one space, and whether a match must end where a sentence or clause does (an
    entry closing with ".", ":" or the like: "will comply." is not in "will
    comply with this request"). A match never needs a sentence start before
    it: words run on from the sentence before ("overbroad Responding Party will
    comply.") are still said (re-review, 2026-12-03: a miss ships to the firm,
    a false stop is only hand work)."""

    pattern: re.Pattern[str]
    ends: bool


@lru_cache(maxsize=4096)
def form(text: str) -> Form:
    out = []
    pieces = _SLOT.split(text)
    for i, piece in enumerate(pieces):
        if piece in _TOKEN_SLOT:
            out.append(_TOKEN_SLOT[piece])
            continue
        words = [re.escape(w) for w in tokens(piece)]
        if words and i + 1 < len(pieces) and pieces[i + 1] == "{exhibit}" and words[-1] == "exhibit":
            words[-1] = "exhibits?"
        out.append(" ".join(words))
    body = " ".join(p for p in out if p)
    edge = "".join(ch for ch in norm(text) if ch not in _DROP).rstrip(" \"'”’)]")
    return Form(re.compile(rf"(?:{body})(?= |$)"), edge[-1:] in ".:;?!")


@dataclass(frozen=True)
class Token:
    word: str
    part: int
    #: Offsets in its part's text.
    start: int
    end: int
    #: A sentence or clause starts before it (its part's first word, or after . : ; ? !).
    opens: bool
    #: One ends after it.
    closes: bool


class Said:
    """Words as a response says them, read across its parts, each token with
    where it stands in its part and whether a sentence edge is before or
    after it (a part's own edges are sentence edges)."""

    def __init__(self, texts: list[str] | tuple[str, ...]) -> None:
        self.texts = list(texts)
        self.toks: list[Token] = []
        for k, text in enumerate(self.texts):
            self.toks += _part_tokens(k, text)
        self.joined = " ".join(t.word for t in self.toks)
        self._at: list[int] = []
        pos = 0
        for t in self.toks:
            self._at.append(pos)
            pos += len(t.word) + 1

    def spans(self, text: str) -> list[tuple[int, int]]:
        """Each (first, last + 1) token span where ``text``'s words stand,
        across parts, ending where :class:`Form` requires."""
        f, out = form(text), []
        for i, at in enumerate(self._at):
            m = f.pattern.match(self.joined, at)
            if not m:
                continue
            j = i + m.group().count(" ") + 1
            if not f.ends or self.toks[j - 1].closes:
                out.append((i, j))
        return out

    def whole(self, text: str) -> bool:
        """Whether these words are ``text``'s words and nothing more."""
        return bool(self.toks) and bool(form(text).pattern.fullmatch(self.joined))

    def sentences(self, text: str) -> list[tuple[int, int, int]]:
        """(part, start, end): each place inside ONE part where ``text``'s words
        are a whole sentence of it (an edge before and after), as character
        offsets in that part's text widened over the quotes, brackets and
        marks around it. What a removal cuts out of a longer part."""
        out = []
        for i, j in self.spans(text):
            first, last = self.toks[i], self.toks[j - 1]
            if first.part != last.part or not (first.opens and last.closes):
                continue
            src = self.texts[first.part]
            a, b = first.start, last.end
            while a > 0 and src[a - 1] in _OPENS:
                a -= 1
            while b < len(src) and not src[b].isspace() and not src[b].isalnum():
                b += 1
            out.append((first.part, a, b))
        return out


def _part_tokens(k: int, text: str) -> list[Token]:
    clean, at = _clean_map(text)
    got = list(_WORD.finditer(clean))
    out = []
    for n, m in enumerate(got):
        before = clean[got[n - 1].end() : m.start()] if n else ""
        after = clean[m.end() : got[n + 1].start()] if n + 1 < len(got) else ""
        opens = n == 0 or bool(_STOP.search(before))
        closes = n + 1 == len(got) or bool(_STOP.search(after))
        out.append(Token(m.group().casefold(), k, at[m.start()], at[m.end() - 1] + 1, opens, closes))
    return out


def _pattern(text: str) -> re.Pattern[str]:
    """An entry's words as a pattern over a ``bare`` sentence: ``{item}`` any
    short run of words, ``{exhibit}`` exhibit letters (after "Exhibit" or
    "Exhibits")."""
    out = []
    for piece in _SLOT.split(bare(text)):
        if piece == "{item}":
            out.append(r".{1,40}?")
        elif piece == "{exhibit}":
            out.append(_LETTERS)
        else:
            out.append(re.sub(r"exhibit\\ $", r"exhibits?\\ ", re.escape(piece)))
    return re.compile("".join(out))


def validate(body: object) -> list[str]:
    """The section's closed shape: ``{path, stages: [one or more of MODES, no
    repeats]}``, and optionally ``check_after``: modes ``stages`` names, no repeats."""
    if not isinstance(body, dict) or not set(KEYS) <= set(body) <= {*KEYS, *OPTIONAL_KEYS}:
        return [f"{KEY}: expected exactly {{path, stages: [one or more of {list(MODES)}][, check_after]}}"]
    out = []
    if not isinstance(body["path"], str) or not body["path"].strip():
        out.append(f"{KEY}.path: expected a path in inputs")
    stages = body["stages"]
    if not isinstance(stages, list) or not stages or not all(isinstance(s, str) for s in stages):
        return [*out, f"{KEY}.stages: expected a list of one or more of {list(MODES)}"]
    out += [f"{KEY}.stages: {s!r} is not one of {list(MODES)}" for s in stages if s not in MODES]
    if len(set(stages)) != len(stages):
        out.append(f"{KEY}.stages: a stage is named twice")
    after = body.get("check_after", [])
    if not isinstance(after, list) or not after and "check_after" in body:
        return [*out, f"{KEY}.check_after: expected a list of one or more of the stages named"]
    out += [f"{KEY}.check_after: {s!r} is not a stage named" for s in after if s not in stages]
    if len(set(map(str, after))) != len(after):
        out.append(f"{KEY}.check_after: a stage is named twice")
    return out


def referenced_paths(data: dict[str, Any]) -> list[tuple[str, str]]:
    """(where, path) of the book's file, for the inputs pin check."""
    body = data.get(KEY)
    return [(f"{KEY}.path", body["path"])] if isinstance(body, dict) and isinstance(body.get("path"), str) else []


def stages(data: dict[str, Any] | None) -> tuple[str, ...]:
    """The modes the firm switched the rules stage on for; () when unauthored."""
    body = (data or {}).get(KEY)
    if body is None or validate(body):
        return ()
    return tuple(body["stages"])


def check_after(data: dict[str, Any] | None) -> tuple[str, ...]:
    """The modes the firm switched the after-draft check on for; () when unauthored."""
    body = (data or {}).get(KEY)
    if body is None or validate(body):
        return ()
    return tuple(body.get("check_after") or ())


@dataclass(frozen=True)
class Entry:
    key: str
    kind: str
    text: str
    names: tuple[str, ...] = ()
    sets: tuple[str, ...] = ()
    source: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {**vars(self), "names": list(self.names), "sets": list(self.sets)}


@dataclass(frozen=True)
class Book:
    entries: dict[str, Entry] = field(default_factory=dict)
    #: ``find``'s answers, per sentence: a response's parts are read again after
    #: every change, so one sentence is looked up many times (200 responses took
    #: 43 s, 2026-12-03).
    _found: dict[str, str | None] = field(default_factory=dict, compare=False, repr=False)

    def text(self, key: str, item: str = "", exhibits: str = "") -> str:
        """An entry's words with its ``{item}`` and ``{exhibit}`` slots filled."""
        return fill_item(self.entries[key].text, item).replace("{exhibit}", exhibits)

    def uses(self, key: str) -> int | None:
        """How many of the firm's finished documents carry the entry, read
        from its ``source`` (the book is built from the finals): a stated count
        ("seen in 7 finals", "12 of 40 documents", "x9"), else the number of
        documents it lists (names or ids separated by ";", "," or "|"). None
        when the source says neither (an invented, rule-made or bare source)."""
        return source_uses(self.entries[key].source)

    def find(self, sentence: str) -> str | None:
        """The key of the entry whose words are this sentence (quotes, spacing,
        case and end punctuation folded; a slot matches what fills it), else None."""
        want = bare(sentence)
        if want in self._found:
            return self._found[want]
        got = next((k for k, e in self.entries.items() if _bare_cached(e.text) == want), None)
        if got is None:
            got = next((k for k, e in self.entries.items() if exhibit_pattern(e.text).fullmatch(want)), None)
        self._found[want] = got
        return got

    def of_kind(self, *kinds: str) -> list[Entry]:
        return [e for e in self.entries.values() if e.kind in kinds]

    def with_entries(self, entries: list[Entry]) -> Book:
        """This book and ``entries``; an entry already here keeps its words."""
        return Book({**{e.key: e for e in entries}, **self.entries})

    def objection_lead(self) -> str:
        """The words every objection entry starts with, up to and past
        ``{item}`` ("Responding Party objects to this {item} on the"): the shape
        a sentence written for one request must take. "" when fewer than two
        objection entries share ``LEAD_WORDS`` or more words with the slot."""
        texts = [e.text.split() for e in self.of_kind("objection")]
        if len(texts) < 2:
            return ""
        lead: list[str] = []
        for words in zip(*texts):
            if len({w.casefold() for w in words}) != 1:
                break
            lead.append(words[0])
        return " ".join(lead) if len(lead) >= LEAD_WORDS and "{item}" in lead else ""

    def cased(self, words: str) -> str:
        """``words`` made the firm's sentence without adding or changing a word:
        every word in the casing it is written in, a capital first letter and a
        full stop. 2026-11-25: recasing the book's capitalised words wrote "The
        Responding Party ... The Request" where the firm writes "Responding
        Party ... the request", and "Interrogatory" where it writes
        "interrogatory"; the stated words are the firm's own, so their casing
        is kept."""
        out = norm(words).strip(" \"'")
        return (out[:1].upper() + out[1:]).rstrip(" .;,:") + "."


class BookError(ValueError):
    """The book file is not the closed shape."""


def parse(raw: str) -> Book:
    try:
        rows = json.loads(raw)
    except ValueError as exc:
        raise BookError(f"not JSON: {exc}") from None
    if not isinstance(rows, list):
        raise BookError("expected a list of entries")
    out: dict[str, Entry] = {}
    for i, r in enumerate(rows):
        if not isinstance(r, dict) or set(r) != set(ENTRY_KEYS):
            raise BookError(f"entry {i}: expected exactly {list(ENTRY_KEYS)}")
        if r["kind"] not in KINDS:
            raise BookError(f"entry {i}: kind {r['kind']!r} is not one of {list(KINDS)}")
        if not all(isinstance(r[k], str) and r[k].strip() for k in ("key", "text")) or r["key"] in out:
            raise BookError(f"entry {i}: a non-empty key, not repeated, and non-empty text")
        out[r["key"]] = Entry(
            r["key"], r["kind"], r["text"], tuple(r["names"] or ()), tuple(r["sets"] or ()), str(r["source"] or "")
        )
    return Book(out)


def load(firm: Any) -> Book | None:
    """The firm's book, or None when the firm authored no ``phrase_book``."""
    data = getattr(firm, "data", None) or {}
    if not stages(data):
        return None
    return parse(firm.read(data[KEY]["path"]))
