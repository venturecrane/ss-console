"""The exact checks code makes on a reader's quotes: whether words are printed where the reader says, which
figures and which one date they print, and whose mail domain a header shows. Pure: no model, no clock, no I/O.

Nothing here reads meaning. What a document says, and what is an offer, is the readers' (``votes``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..proof import checks
from . import messages as msgs

#: A quoted sentence shorter than this is not a sentence (a bare "15k" would match anywhere); other words may be.
MIN_QUOTE, MIN_WORDS = 12, 3

_SHORT = re.compile(r"(?i)(?<![\w.])\$?\s?(\d{1,4}(?:\.\d{1,3})?)\s?(k|thousand|m|mil|million)\b")
_SQUASH = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-"})
#: "5 October 2026", "this 5th day of October, 2026", and "10-05-2026": forms ``checks.dates`` does not read.
_DAY_FIRST = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?(?: day)?(?: of)? ([A-Za-z]{3,9})\.?,? (\d{4})\b")
_DASHED = re.compile(r"\b(\d{1,2})[-.](\d{1,2})[-.](\d{4}|\d\d)\b")


def _words(s: str) -> frozenset[str]:
    return frozenset(re.findall(r"\w+", s.lower()))


@dataclass(frozen=True)
class Firm:
    """Who the firm is, from its authored config: its mail domains, which code holds a header to, and its
    names (its own and its people's), which the readers are shown and a header with no address is held to."""

    domains: frozenset[str]
    names: tuple[str, ...] = ()

    def only(self, raw: str) -> bool:
        """Every mail address written in ``raw`` is the firm's, and there is one."""
        found = msgs.domains(raw)
        own = tuple(d.lower() for d in self.domains if d)
        return bool(found) and all(d in own or d.endswith(tuple(f".{o}" for o in own)) for d in found)

    def wrote(self, raw: str) -> bool:
        """Everyone written in ``raw`` is the firm's: by address or, with none, by a name that holds every word of
        one of the firm's."""
        people, names = [_words(x) for x in raw.split(";") if _words(x)], [w for n in self.names if (w := _words(n))]
        named = bool(people) and all(any(n <= x for n in names) for x in people)
        return self.only(raw) or (named and not msgs.domains(raw))

    def other(self, raw: str) -> bool:
        """``raw`` shows a mail address of someone else's. A name alone shows no one's."""
        return bool(msgs.domains(raw)) and not self.only(raw)


@dataclass(frozen=True)
class Doc:
    """One saved document. ``transcriptions``: for a scan, every kept transcription of it (by file sha), the
    first being ``text``."""

    file_id: str
    name: str
    ext: str
    text: str
    saved: str = ""
    transcriptions: tuple[str, ...] = ()
    #: A page or an attachment of it has no readable text (``doc_text.as_doc``).
    unread: bool = False


def squash(s: str) -> str:
    """Text as a quote is compared: no case, no whitespace, one kind of quote mark and dash, no ``>`` quote
    marks and none of the bars a table row or a shown letterhead is joined with."""
    return re.sub(r"[\s>|]+", "", (s or "").translate(_SQUASH).lower())


def sentence_cents(words: str) -> set[int]:
    """Every figure the words state, in cents: printed forms (``checks.money_in_sources``) and short forms
    ("15k", "$1.5 million")."""
    out = set(checks.money_in_sources(words))
    for m in _SHORT.finditer(words or ""):
        mult = 1_000 if m.group(2).lower() in ("k", "thousand") else 1_000_000
        out.add(round(float(m.group(1)) * mult * 100))
    return out


def quoted_date(words: str) -> str | None:
    """The one date the quoted words print, as ISO; None when they print none, or more than one."""
    plain = _DAY_FIRST.sub(r"\2 \1, \3", _DASHED.sub(r"\1/\2/\3", words))
    found = {d.isoformat() for d in checks.dates(plain)}
    return next(iter(found)) if len(found) == 1 else None if found else msgs.parse_date(words)


def in_body(words: str, doc: Doc, m: msgs.Message, least: int = MIN_WORDS) -> bool:
    """The words are in message ``m``'s own text; of a scan, in each of at least two transcriptions as well."""
    want = squash(words)
    if len(want) < least or want not in squash(m.body):
        return False
    return not doc.transcriptions or (
        len(doc.transcriptions) > 1 and all(want in squash(t) for t in doc.transcriptions)
    )


def in_header(words: str, m: msgs.Message) -> bool:
    """The words are in the line the readers are shown above message ``m``."""
    want = squash(words)
    return len(want) >= MIN_WORDS and want in squash(msgs.header(m))


__all__ = [
    "MIN_QUOTE",
    "Doc",
    "Firm",
    "in_body",
    "in_header",
    "quoted_date",
    "sentence_cents",
    "squash",
]
