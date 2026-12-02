"""The firm's own sentences, quoted inside a question to the attorney, are not
quotations of the record.

A ``{{CLIENT ...}}`` or ``{{ATTORNEY ...}}`` marker may offer the attorney the
firm's standard sentences, quoted, as the choices (which no-production
statement applies). Those sentences come from the firm, never from the record,
so the quotation check flagged each one as "not found in the corpus" and the
job looped into a repair that then failed it (2026-11-30, a firm's responses to
requests for production).

:func:`unquote_firm_phrases` takes the quotation marks off a quoted span inside
such a marker when the span, with quotes, spacing, case and end punctuation
folded, is CONTAINED in one of the firm's sentences (on word boundaries) and is
at least ``MIN_CHARS`` long. The firm's no-production sentences sit inside
longer entries, and the marker quotes them as clauses (2026-11-30: a whole-
sentence match found 0 of 6 on the real job). The firm's sentences are exactly
two things:

* its phrase book's entries, each read only between its slots (``{item}``,
  ``{exhibit}``): a match never runs through a slot, which would let any
  words through;
* the ``phrases`` of the job's confirmed wording rules (``firm_wording.FILE``,
  frozen at the job's root): the firm's exact words for a rule. Never a quoted
  span pulled from a rule's text, which may be words the rule forbids.

Any other quotation, inside a marker or out, is checked as before.

A response's restated requests are the other side's words (2026-12-02):
:func:`unquote_served` takes the marks off a quotation only where it sits
inside a WHOLE restated request (the served text, word for word, whitespace
loosened). The same words quoted anywhere else, as testimony or as a record's
words, are checked against the record as before (2026-12-02 review: a quote
that copied a served request's wording skipped the check). The restatement is checked
against the served text by code (``review.response_findings``,
``repair_code``); checking the other side's quotation against our record
held responses on a finding no repair could clear without changing the
served words.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Mapping

from .rulebook import book as book_mod

#: The markers that put a question to the attorney or the client.
MARKER = re.compile(r"\{\{\s*(?:CLIENT|ATTORNEY)\b[^{}]*\}\}")
_MARKER_QUOTE = re.compile(r'(["“])([^"“”\n]{3,600})(["”])')
_SLOT = re.compile(r"\{(?:item|exhibit)\}")
#: The shortest quoted span that can be a firm phrase: shorter is a fragment.
MIN_CHARS = 20


def firm_phrases(firm: Any, data: Path | None) -> frozenset[str]:
    """The firm's sentences, each folded (``book.fold``), a slotted entry as
    its pieces between the slots. ``data`` may be a
    unit's directory (``data/set-<k>``): the rules are read at the job's root.
    An unreadable book or rules file adds nothing, so the check stays as strict
    as before."""
    out: list[str] = []
    body = (getattr(firm, "data", None) or {}).get(book_mod.KEY)
    if isinstance(body, dict) and isinstance(body.get("path"), str):
        try:
            entries = book_mod.parse(firm.read(body["path"])).entries.values()
        except (OSError, book_mod.BookError):
            entries = []
        out += [piece for e in entries for piece in _SLOT.split(e.text)]
    out += _rule_phrases(data)
    return frozenset(f for f in (book_mod.fold(t) for t in out) if f)


def _rule_phrases(data: Path | None) -> list[str]:
    from .. import firm_wording
    from .repair_guard import job_root

    if not data:
        return []
    # Every frozen rule, unfiltered: a phrase is the firm's own words in any
    # set, so a rule scoped to other set types still never reads as invented.
    try:
        rules = firm_wording.frozen(job_root(Path(data)))
    except (OSError, ValueError, AttributeError):
        return []
    out: list[str] = []
    for r in rules if isinstance(rules, list) else []:
        own = r.get("phrases") if isinstance(r, dict) else None
        if isinstance(own, list):
            out += [p for p in own if isinstance(p, str) and p.strip()]
    return out


def unquote_firm_phrases(draft: str, phrases: frozenset[str]) -> str:
    """``draft`` with the quotation marks taken off each quoted span inside a
    CLIENT or ATTORNEY marker whose words are contained in one of the firm's sentences."""
    if not phrases:
        return draft

    def marker(m: re.Match[str]) -> str:
        return _MARKER_QUOTE.sub(
            lambda q: q.group(2) if is_firm_phrase(q.group(2), phrases) else q.group(0), m.group(0)
        )

    return MARKER.sub(marker, draft)


#: Any quotation, as the mechanical check finds one (``demand.draft.mechanical_checks``).
_ANY_QUOTE = re.compile(r'(["“])([^"“”\n|]{3,600})(["”])')
_QUOTE_MARKS = re.compile(r'["“”]')


def unquote_served(doc: str, served: Mapping[int, str] | None) -> str:
    """``doc`` with the quotation marks taken off inside each whole restated
    served request (its words in order, whitespace loosened); nowhere else."""
    for t in (served or {}).values():
        words = str(t).split()
        if not words or not _ANY_QUOTE.search(str(t)):
            continue
        whole = re.compile(r"\s+".join(re.escape(w) for w in words))
        doc = whole.sub(lambda m: _QUOTE_MARKS.sub("", m.group(0)), doc)
    return doc


def is_firm_phrase(span: str, phrases: frozenset[str]) -> bool:
    """``span``, folded, is at least ``MIN_CHARS`` long and is one or more whole
    clauses of one of the firm's (folded) sentences: it starts where the
    sentence or a clause starts and ends where it or a clause ends. A piece cut
    from inside a clause ("produce documents ..." without its "will not", or
    "does not object ..." without its "except ...") can say the opposite of the
    firm's sentence, so it is never the firm's words."""
    want = book_mod.bare(span)
    if len(want) < MIN_CHARS:
        return False
    at = re.compile(rf"(?:^|(?<=[.;:,!?]\s)){re.escape(want)}(?=[.;:,!?]|\s*$)")
    return any(at.search(p) for p in phrases)
