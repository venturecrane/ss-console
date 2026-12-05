"""The patterns a firm writes its letters' variable lines in, as code reads them
off one read letter (``letter.Letter``): what a later draft fills, never the
values one letter happened to carry.

* ``salutation.form``: the salutation with the person's name replaced by its
  parts, ``Dear {honorific} {last}:``, ``Dear {first},``, ``Dear {first}
  {last}:``; a salutation with no name in it ("Dear Counsel:", "To Whom It May
  Concern:") as written; ``none`` for a letter written without one.
* ``re.fields.<role>``: the labels of the re's lines in order ("Claim No. |
  Date of Loss | Insured"), keyed by who the letter is addressed to:
  ``insurer``, ``counsel`` or ``other`` (``role``); ``none`` when the re
  carries no labelled line.
* ``delivery.words``: each delivery line, an email address written
  ``{email}`` and a number ``{number}``.
* ``initials.form``: the typist's initials line with each capital written
  ``X`` and each small letter ``x`` ("XX/xx").
* the signature block: the closing, ``{firm}`` per firm line, the signature
  space, the signer's name as ``{name}`` and each title line as a pattern,
  keyed by a hash of the signer's name line (``signature``, ``signer_key``):
  no name or firm word is kept.

No learned form holds a person's name: ``persons`` gives the names one read
letter carries (its signers, addressee, cc names, salutation), and
``holds_name`` says whether a letter's measures hold any name the firm's
letters carry; the learner leaves such a letter out (``name_in_form``).
"""

from __future__ import annotations

import hashlib
import re

from ...court_words import TITLES
from . import letter as letter_mod, letter_foot as foot

HONORIFICS = TITLES | frozenset({"mx", "judge", "hon", "honorable", "professor", "prof"})
#: Salutation words that name a role, not a person: kept as written.
_ROLE_WORDS = frozenset(
    {"counsel", "sir", "sirs", "madam", "madams", "colleague", "colleagues", "adjuster", "claims", "team", "all"}
)
_SAL = re.compile(r"^(dear|hello|hi|greetings)\s+(.+?)\s*([:,])$", re.I)
_LABEL = re.compile(r"^([A-Za-z][A-Za-z .'#/&()-]{0,39}?)\s*:(?!\d)")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_NUMBER = re.compile(r"\(?\d[\d() .-]{5,}\d")
_COUNSEL = re.compile(r"\b(esq\.?|esquire|attorneys?|law|llp|pllc|p\.c\.|apc|counsel|legal)\b", re.I)
_INSURER = re.compile(
    r"\b(insurance|assurance|casualty|indemnity|mutual|underwriters?|claims?|adjusters?|insurer|risk)\b", re.I
)
ROLES = ("insurer", "counsel", "other")
#: ``salutation.form`` of a letter written with no salutation (the body follows the re).
NO_SALUTATION = "none"


def salutation_form(text: str) -> str:
    m = _SAL.match(" ".join(text.split()))
    if m is None:
        return text
    words = m.group(2).split()
    if any(w.lower().strip(".") in _ROLE_WORDS for w in words):
        return text
    honor = words[0].lower().rstrip(".") in HONORIFICS
    names = words[1:] if honor else words
    parts = ["{honorific}"] if honor else []
    if len(names) == 1:
        parts.append("{last}" if honor else "{first}")
    elif len(names) == 2:
        parts += ["{first}", "{last}"]
    elif names:
        parts.append("{name}")
    return f"{m.group(1)} {' '.join(parts)}{m.group(3)}"


def role(lt: letter_mod.Letter) -> str:
    """Who the letter is addressed to: counsel first (an insurer's staff
    counsel is counsel), then an insurer, else other."""
    text = " ".join(lt.block(i).text for i in lt.addressee)
    if _COUNSEL.search(text):
        return "counsel"
    return "insurer" if _INSURER.search(text) else "other"


def re_fields(lt: letter_mod.Letter) -> str:
    """The re's line labels in order, " | " between them; ``none`` without any."""
    labels: list[str] = []
    for bid in lt.re:
        for cell in lt.block(bid).text.split(" | "):
            seg = cell.strip()
            lead = letter_mod.label(seg, letter_mod.RE_LABEL)
            seg = seg[len(lead) :].strip() if lead else seg
            m = _LABEL.match(seg)
            if m is not None and (not labels or labels[-1] != m.group(1).strip()):
                labels.append(" ".join(m.group(1).split()))
    return " | ".join(labels) or "none"


def pattern(text: str) -> str:
    """A line with its addresses and numbers written as slots."""
    return _NUMBER.sub("{number}", _EMAIL.sub("{email}", text))


def initials_form(text: str) -> str:
    return "".join("X" if c.isupper() else "x" if c.islower() else c for c in text.replace(" ", ""))


_WORD = re.compile(r"[a-z][a-z'-]*")
#: The most words a person's name runs to.
_NAME_WORDS = 5


def _words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def _name(text: str) -> str | None:
    """A person's name as its folded words (two or more), "/s/", a title after
    a comma ("Pat Example, Esq.") and an honorific left off; None when the
    line names no person (a firm, a role)."""
    t = " ".join(text.split()).removeprefix("/s/").strip()
    t = t.split(",", 1)[0]
    if not foot.is_name(t) or foot.FIRM_WORDS.search(t):
        return None
    words = _words(t)
    words = words[1:] if words and words[0] in HONORIFICS else words
    if len(words) < 2 or len(words) > _NAME_WORDS or all(w in _ROLE_WORDS for w in words):
        return None
    return " ".join(words)


def persons(lt: letter_mod.Letter) -> set[str]:
    """The persons' names this letter carries: each signer, the addressee's
    name line, each name on a cc line and the salutation's name."""
    lines = [lt.block(ids[0]).text for ids in lt.signers()]
    lines += [lt.block(i).text for i in lt.addressee[:1]]
    for i in lt.cc:
        text = lt.block(i).text
        text = text[len(letter_mod.label(text, letter_mod.CC_LABEL)) :]
        lines += re.split(r"[;,]|\band\b", text)
    if lt.salutation is not None:
        m = _SAL.match(" ".join(lt.block(lt.salutation).text.split()))
        lines += [m.group(2)] if m is not None else []
    return {n for n in map(_name, lines) if n is not None}


def holds_name(values: list[str], names: set[str]) -> bool:
    """Whether any of these learned values holds one of ``names``
    (``persons`` folded), as whole words."""
    for v in values:
        words = _words(v)
        for size in range(2, _NAME_WORDS + 1):
            if any(" ".join(words[k : k + size]) in names for k in range(len(words) - size + 1)):
                return True
    return False


def signer_key(name_line: str) -> str:
    """A signer's key: the first 16 hex of the sha256 of the name line (case
    and spacing folded), never the name. A later piece keys an authored
    attorney's name the same way."""
    return hashlib.sha256(" ".join(name_line.split()).lower().encode()).hexdigest()[:16]


def signature(lt: letter_mod.Letter, ids: list[str], gap: int) -> tuple[str, str]:
    """(the signer's key, the block as line patterns joined by newlines): the
    closing, ``{firm}`` per firm line, the ``gap`` empty paragraphs, ``{name}``
    and each title line under the name."""
    firm = [lt.firm_line, *lt.firm_more] if lt.firm_line else []
    lines = [lt.block(lt.closing).text, *("{firm}" for _ in firm), f"{{blank x{gap}}}", "{name}"]
    lines += [pattern(lt.block(i).text) for i in ids[1:]]
    return signer_key(lt.block(ids[0]).text), "\n".join(lines)


__all__ = [
    "ROLES",
    "holds_name",
    "initials_form",
    "persons",
    "pattern",
    "re_fields",
    "role",
    "salutation_form",
    "signature",
    "signer_key",
]
