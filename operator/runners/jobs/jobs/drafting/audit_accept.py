"""Two audit findings the drafting lane does not count, each a false positive
proven on a real response set (2026-11-30, a firm's responses to requests for
production; the job looped into a repair that then failed it).

1. THE RESPONSE TITLE FORM. A response is titled as a response, not as the set
   it answers: "PLAINTIFF'S RESPONSES TO DEFENDANT'S FIRST SET OF REQUESTS FOR
   PRODUCTION" with "SET NO: One" answers "REQUEST FOR PRODUCTION OF DOCUMENTS,
   SET NO. ONE". A skeleton line asking the title to "match the served set
   exactly" made the auditor flag that form three times (the preamble twice,
   the verification once). :func:`accept_title_rows` turns such a DRIFTS row
   SUPPORTED when every title and set value it quotes names ONE kind of set and
   ONE set number, and the drafted value is a response title naming both party
   roles, the kind and the set (the number in words, digits or an ordinal) or
   is the set number itself. A row naming two numbers, two kinds, a role the
   served set does not, or saying anything of its own about a party, a number
   or a kind outside its quotations still counts.

2. THE FIRM'S OWN PHRASES INSIDE A QUESTION. A ``{{CLIENT ...}}`` or
   ``{{ATTORNEY ...}}`` marker may offer the attorney the firm's own standard
   sentences, quoted, as the choices (which no-production statement applies).
   Those sentences come from the firm's phrase book or its confirmed wording
   rules, never from the record, so the quotation check flagged each one as
   "not found in the corpus". :func:`unquote_firm_phrases` takes the quotation
   marks off a quoted span inside such a marker when its words ARE one of the
   firm's phrases, so the check never reads it as a quotation. Any other
   quotation, inside a marker or out, is checked as before.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .paper import vocab
from .rulebook import book as book_mod

# ---- 1. the response title form ------------------------------------------------------

_WORDS = ("ONE", "TWO", "THREE", "FOUR", "FIVE", "SIX", "SEVEN", "EIGHT", "NINE", "TEN")
_ORDINALS = ("FIRST", "SECOND", "THIRD", "FOURTH", "FIFTH", "SIXTH", "SEVENTH", "EIGHTH", "NINTH", "TENTH")
_ROLE = r"(PLAINTIFF|DEFENDANT|CROSS[-\s]?COMPLAINANT|CROSS[-\s]?DEFENDANT|PETITIONER|RESPONDENT)S?\b"
ROLE = re.compile(rf"(?i)\b{_ROLE}")
_NUM = r"(" + "|".join(_WORDS) + r"|\d{1,2})"
SET_NUMBER = re.compile(rf"(?i)\b({'|'.join(_ORDINALS)})\s+SET\b|\bSET\s*(?:NO\.?|NUMBER|#)?\s*[:.]?\s*{_NUM}\b")
#: The response title: a role, "RESPONSE(S) TO", a role (the propounding party).
RESPONSE_TITLE = re.compile(rf"(?i)\b{_ROLE}.*?\bRESPONSES?\s+TO\b.*?\b{_ROLE}")
#: A row about the title or the set number.
TITLE_ROW = re.compile(r"(?i)\btitle\b|\bset\s*(?:no\b|number\b|#)")
#: Quoted values in a row: double quotes, curly quotes or backticks.
_QUOTED = re.compile(r'"([^"\n]{3,400})"|“([^”\n]{3,400})”|`([^`\n]{3,400})`')
_FINDING = re.compile(r"\|\s*DRIFTS\s*\|", re.I)
_TALLY = re.compile(r"SUPPORTED=(\d+)(\s+)DRIFTS=(\d+)")
#: What prose outside the quotations may not mention for a row to be accepted.
_OWN_CLAIM = re.compile(r"(?i)\b(part(?:y|ies)|propound\w*)\b")
TAG = "response-title form (lane rule, audit_accept)"


def set_numbers(text: str) -> set[int]:
    out = set()
    for m in SET_NUMBER.finditer(text):
        if m.group(1):
            out.add(_ORDINALS.index(m.group(1).upper()) + 1)
        else:
            v = m.group(2).upper()
            out.add(int(v) if v.isdigit() else _WORDS.index(v) + 1)
    return out


def kinds(text: str) -> set[str]:
    t = vocab.norm(text)
    return {k for k, words in vocab.TYPES if any(w in t for w in words)}


def is_response_title(text: str) -> bool:
    """Both party roles, "RESPONSES TO", a kind of set and its number."""
    return bool(RESPONSE_TITLE.search(text)) and len(kinds(text)) == 1 and len(set_numbers(text)) == 1


def _propounding_role(title: str) -> str:
    m = RESPONSE_TITLE.search(title)
    return re.sub(r"[-\s]", "", m.group(2).upper()) if m else ""


def _is_set_value(text: str) -> bool:
    """Only a set number: "SET NO: One", "Set One", "ONE"."""
    t = text.strip(" .,:;")
    return bool(re.fullmatch(rf"(?i)(?:SET\s*(?:NO\.?|NUMBER|#)?\s*[:.]?\s*)?{_NUM}", t))


def title_row_accepted(line: str) -> bool:
    """A DRIFTS row that only says a response title (or set number) is written
    in the response form, the served set's kind and number unchanged."""
    if not _FINDING.search(line) or not TITLE_ROW.search(line):
        return False
    spans = [next(g for g in m.groups() if g) for m in _QUOTED.finditer(line)]
    if len(spans) < 2:
        return False
    prose = _QUOTED.sub(" ", line)
    if _OWN_CLAIM.search(prose) or ROLE.search(prose) or set_numbers(prose) or kinds(prose):
        return False
    responses = [s for s in spans if is_response_title(s)]
    values = [s for s in spans if _is_set_value(s)]
    if not responses and len(values) < 2:
        return False
    nums: set[int] = set()
    for s in spans:  # a bare "One" is a set number only where the row quotes it as one
        nums |= set_numbers(s) or (set_numbers("SET " + s.strip(" .,:;")) if _is_set_value(s) else set())
    found_kinds = set().union(*(kinds(s) for s in spans))
    if len(nums) != 1 or len(found_kinds) > 1:
        return False
    prop = {_propounding_role(s) for s in responses}
    if len(prop) > 1:
        return False
    for s in spans:
        if s in responses:
            continue
        roles = {re.sub(r"[-\s]", "", r.group(1).upper()) for r in ROLE.finditer(s)}
        if roles and (not prop or roles != prop):
            return False
    return True


def accept_title_rows(section: str) -> str:
    """A section audit with each accepted title row made SUPPORTED, and its
    tally line moved by the same count."""
    out, moved = [], 0
    for ln in section.splitlines():
        if title_row_accepted(ln):
            ln = _FINDING.sub("| SUPPORTED |", ln, count=1) + f" [{TAG}]"
            moved += 1
        out.append(ln)
    text = "\n".join(out) + ("\n" if section.endswith("\n") else "")
    if not moved:
        return section

    def fix(m: re.Match[str]) -> str:
        nonlocal moved
        take = min(moved, int(m.group(3)))
        moved -= take
        return f"SUPPORTED={int(m.group(1)) + take}{m.group(2)}DRIFTS={int(m.group(3)) - take}"

    return _TALLY.sub(fix, text)


# ---- 2. the firm's phrases quoted inside a marker -------------------------------------

#: The markers that put a question to the attorney or the client.
MARKER = re.compile(r"\{\{\s*(?:CLIENT|ATTORNEY)\b[^{}]*\}\}")
_MARKER_QUOTE = re.compile(r'(["“])([^"“”\n]{3,600})(["”])')


def firm_phrases(firm: Any, data: Path | None) -> book_mod.Book:
    """The firm's authored sentences: its phrase book's entries (when the
    firm authored one, whatever stages it switched on) and the words its
    confirmed wording rules quote or record for this job. An unreadable book
    adds nothing, so the check stays as strict as before."""
    entries: list[book_mod.Entry] = []
    body = (getattr(firm, "data", None) or {}).get(book_mod.KEY)
    if isinstance(body, dict) and isinstance(body.get("path"), str):
        try:
            entries += list(book_mod.parse(firm.read(body["path"])).entries.values())
        except (OSError, book_mod.BookError):
            pass
    for i, text in enumerate(_rule_words(data)):
        entries.append(book_mod.Entry(f"rule-words#{i}", "statement", text))
    return book_mod.Book({e.key: e for e in entries})


def _rule_words(data: Path | None) -> list[str]:
    from ..firm_wording import FILE
    from .rulebook.reading import rule_text

    p = Path(data) / FILE if data else None
    if p is None or not p.is_file():
        return []
    try:
        rules = list(json.loads(p.read_text(encoding="utf-8")).get("rules") or [])
    except (OSError, ValueError, AttributeError):
        return []
    out: list[str] = []
    for r in rules:
        if not isinstance(r, dict):
            continue
        out += [str(w) for w in (r.get("wording") or []) if str(w).strip()]
        out += [m.group(1) for m in re.finditer(r"[\"“]([^\"“”]{12,600})[\"”]", rule_text(r))]
    return out


def unquote_firm_phrases(draft: str, phrases: book_mod.Book) -> str:
    """``draft`` with the quotation marks taken off each quoted span inside a
    CLIENT or ATTORNEY marker whose words are one of the firm's phrases."""
    if not phrases.entries:
        return draft

    def marker(m: re.Match[str]) -> str:
        return _MARKER_QUOTE.sub(lambda q: q.group(2) if phrases.find(q.group(2)) else q.group(0), m.group(0))

    return MARKER.sub(marker, draft)
