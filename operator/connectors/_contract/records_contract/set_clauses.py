"""Where a set named in a firm's words sits: its sentence, its clause, whether that clause is negated, and whether a
negator refuses the set (PR #4611, one home for the clause reader).

Every reader that must tell "send the RFAs" from "no RFAs this time" reads it here: the order's decision of which
sets each party gets (packs/law_ca/documents/sets_decided.py), a revision's stop (documents/forms_step.py) and the
broker's reader of a reply that may ask for new documents (workspace_broker/drafting_new_ask.py, through
``asserted``). Set names are the one grammar's (``set_names``). A grammar of English negation and of the law's
words for leaving a set out, never a list of client values.

* A clause is split at "but", "except", "without", "however", ", no", ", not", ", skip", dashes and brackets.
* A clause is negated when it holds a negation once count and limit words are taken out ("no more than 35",
  "not to exceed", "no limit" refuse nothing).
* A set is refused (``refused``) only by a negator directly before it or the list it heads ("no form rogs",
  "without the RFPs or RFAs", "skip the RFAs", "we already served form interrogatories"), or "already served"
  after it. Never when the negator is itself negated or questioned ("don't skip the form rogs", "no need to hold
  off on the FROGs", "we haven't already served RFAs", "No RFAs?"), and never a negated set that is the subject of
  a statement ("No FROGs were served last time", "Without RFAs we cannot prove the case").

Standard library only: the broker runs this file on its own interpreter.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from records_contract import set_names

#: Count and limit words, taken out before negation is read.
_COUNTED = re.compile(
    r"\b(?:no|not)\s+(?:more|fewer|less|greater)\s+than\b|\bnot\s+to\s+exceed\b|\bno\s+(?:limit|cap|maximum)\b"
    r"|\bwithout\s+(?:a\s+|any\s+)?(?:limit|cap)\b|\bnot\s+(?:over|above|beyond|under)\b",
    re.I,
)
_NEG = re.compile(
    r"\b(?:no|not|never|without|except|excluding|exclude|skip|omit|minus|instead|rather|already|unless|neither"
    r"|nor)\b|n't\b|\bhold\s+off\b|\bleave\s+out\b|\bother\s+than\b|\bleft\s+out\b",
    re.I,
)
#: A negator directly governing a set mention (or the list it heads).
_REFUSE_BEFORE = re.compile(
    r"(?:\b(?:no|not|without|except(?:\s+for)?|excluding|skip|omit|minus|hold\s+off\s+on|leave\s+out|other\s+than"
    r"|(?:do\s+not|don't|no)\s+need|already\s+(?:served|sent|propounded|did|have))\s+(?:the\s+|any\s+|our\s+|more\s+)?)$",
    re.I,
)
#: "<set> already served" (only with "already" or "we"), "<set> are not needed".
_REFUSE_AFTER = re.compile(
    r"\s*(?:(?:(?:were|was|are|is|have\s+been|has\s+been)\s+)?already\s+(?:been\s+)?(?:served|sent|propounded|done|out)"
    r"|we\s+(?:already\s+)?(?:served|sent|propounded)|(?:are|is)\s+not\s+needed)\b",
    re.I,
)
#: A negator that is itself negated, or asked about, refuses nothing: "don't skip", "no need to hold off on",
#: "haven't already served", "never left out".
_NEGATED_NEGATOR = re.compile(r"(?:\b(?:not|never|no)\b|n't)\s+(?:\w+\s+){0,2}$", re.I)
#: A negated set that is the subject of a statement, or a question, not a refusal.
_STATEMENT_AFTER = re.compile(
    r"\s*(?:\?|(?:were|was|are|is|have|has|had|went|yet|so\s+far)\b"
    r"|,?\s*(?:we|i|you|they|it|he|she)\s+(?:cannot|can't|can|could|won't|will|would|need|must|have|are|were|do)\b)",
    re.I,
)
_LIST_JOIN = re.compile(r"(?:,|\bor\b|\band\b|/|&|\+)\s*$", re.I)
_SENTENCE = re.compile(r"(?<=[.!?;])\s+|\n+")
_CLAUSE = re.compile(
    r"\s*(?:,\s*(?=(?:but|except|no|not|without|excluding|exclude|minus|other|skip|omit|hold\s+off|leave\s+out"
    r"|we\s+already|already)\b)|\s(?=(?:but|except|excluding|without|however|minus)\b)|\s-\s|[()\[\]])\s*",
    re.I,
)

Span = tuple[int, int]


def spans(text: str, split: re.Pattern[str], a: int, b: int) -> list[Span]:
    """The pieces of ``text[a:b]`` between matches of ``split``, each as (start, end) in ``text``; blanks dropped."""
    out, start = [], a
    for m in split.finditer(text, a, b):
        if text[start : m.start()].strip():
            out.append((start, m.start()))
        start = m.end()
    if text[start:b].strip():
        out.append((start, b))
    return out


def sentences(text: str) -> list[Span]:
    return spans(text, _SENTENCE, 0, len(text))


def clauses(text: str, a: int, b: int) -> list[Span]:
    return spans(text, _CLAUSE, a, b)


def sentence_of(text: str, i: int) -> Span:
    return next((s for s in sentences(text) if s[0] <= i <= s[1]), (0, len(text)))


def clause_of(text: str, i: int) -> Span:
    s = sentence_of(text, i)
    return next((c for c in clauses(text, *s) if c[0] <= i <= c[1]), s)


def negated(clause: str) -> bool:
    """A clause holds a negation, once count and limit words are taken out."""
    return bool(_NEG.search(_COUNTED.sub(" ", clause)))


def refused(text: str, start: int, end: int, skip: Iterable[str] = ()) -> bool:
    """Whether a negator refuses the set named at ``text[start:end]`` (module doc)."""
    c = clause_of(text, start)
    before, after = text[c[0] : start], text[end : c[1]]
    names = list(skip)
    while (j := _LIST_JOIN.search(before)) is not None:
        head = before[: j.start()]
        earlier = set_names.mentions(head, names)
        if not earlier or head[earlier[-1].end :].strip():
            break
        before = head[: earlier[-1].start]
    if _REFUSE_AFTER.match(after):
        return not _NEGATED_NEGATOR.search(before)
    gov = _REFUSE_BEFORE.search(before)
    if gov is None or _STATEMENT_AFTER.match(after):
        return False
    return not _NEGATED_NEGATOR.search(before[: gov.start()])


def asserted(text: str, skip: Iterable[str] = ()) -> list[set_names.Mention]:
    """The sets the words name outside any negated clause: "No FROGs this time" names none; "Please also do FROGs
    to both" names the form. A mention only, never a decision of which sets are wanted."""
    names = list(skip)
    return [m for m in set_names.mentions(text, names) if not negated(text[slice(*clause_of(text, m.start))])]


__all__ = ["asserted", "clause_of", "clauses", "negated", "refused", "sentence_of", "sentences", "spans"]
