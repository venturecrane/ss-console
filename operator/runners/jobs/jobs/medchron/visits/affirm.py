"""What a reason line affirms: its text with every negated mention removed. $0.

"Denies back pain", "no neck tenderness", "ROS: negative for headache, neck
pain", "Headache: none", "neck pain resolved" name a body region or a
sequela only to say it is absent; such a mention is no reason to keep a visit
with the accident's treatment (``relation`` R4), and it is no unrelated reason
either (R5): both readings take only the affirmed text.

A line is cut into clauses at a sentence end, a semicolon, "but", "however"
or "except". In a clause:

* a cue that negates what FOLLOWS it (``PRE``: visit_check's NEGATION words
  that precede their object, "negative for", "ruled out", "free of") removes
  its own item from the cue on, and runs on over the comma-separated items
  after it while each reads as one more of the same list (``runs_on``: a
  finding, no state, no verb, not opening with a side or a severity):
  "denies headache, neck pain" negates both, "denies headache, left rib
  fractures" keeps the rib fractures. "without" covers its own item only:
  "chest pain without radiation, left rib fractures" keeps both findings;
* a cue that negates what PRECEDES it (``POST``: none, absent, resolved,
  unremarkable, negative) removes its comma-separated part of the clause:
  "headache: none, neck pain 6/10" keeps the neck pain.

Removing a mention moves a visit toward HISTORY, the costly direction, so the
cues are whole words and nothing else is read as a negation.
"""

from __future__ import annotations

import re

from ...stages.visit_check_rules import NEGATION

#: Visit_check's NEGATION words plus the brief's: denies, denied, without, absent, resolved, none.
WORDS = frozenset(NEGATION | {"denies", "denied", "without", "absent", "resolved", "none"})
#: The words that negate what comes after them, longest first, and the phrases.
_POST_WORDS = frozenset({"none", "absent", "resolved", "unremarkable", "negative"})
_PRE_WORDS = sorted(WORDS - _POST_WORDS, key=len, reverse=True)
PRE = re.compile(r"(?i)(?<![\w/])(?:negative for|ruled? out|rules out|r/o|free of|"
                 + "|".join(_PRE_WORDS) + r")(?![\w/])(?!\.\s*\d)")  # fmt: skip
#: The words that negate what comes before them in their part of the clause.
POST = re.compile(r"(?i)(?<![\w/])(?:none|absent|resolved|unremarkable|negative)(?![\w/])")
_CLAUSE = re.compile(r"(?i)[.;!?](?:\s|$)|\n|\bbut\b|\bhowever\b|\bexcept\b")


#: A forward cue that covers only its own item: "without radiation, left rib
#: fractures" negates the radiation alone.
_OWN_ITEM = re.compile(r"(?i)^without$")
#: A list item opening with one of these is a new finding, never the negated
#: list run on: a side, a level of severity or a count of its own.
QUALIFIER = frozenset(
    """left right bilateral both l r lt rt acute chronic mild moderate severe multiple new old displaced
    nondisplaced non-displaced comminuted complete partial worsening worse increased decreased persistent""".split()
)
_FIRST = re.compile(r"[A-Za-z][A-Za-z\-]*")


def runs_on(item: str) -> bool:
    """`item` continues a negated list: a finding read as one more of the same
    list (``visit_check_negation.noun_like``), not opening with a qualifier."""
    from ...stages.visit_check_negation import noun_like

    first = _FIRST.search(item)
    return noun_like(item) and (first is None or first.group(0).lower() not in QUALIFIER)


def _clause(text: str) -> str:
    kept: list[str] = []
    run = False
    for part in text.split(","):
        if (m := PRE.search(part)) is not None:
            kept.append(part[: m.start()])
            run = not _OWN_ITEM.match(m.group(0))  # the negation runs on over its list
            continue
        if run and runs_on(part):
            continue
        run = False
        if POST.search(part):
            continue
        kept.append(part)
    return ",".join(kept)


#: The clauses of an affirmed text are joined by SEP (``regions`` reads a word's clause).
SEP = " | "


def affirmed(text: str) -> str:
    """`text` with its negated mentions removed (the module's rules)."""
    return SEP.join(_clause(c) for c in _CLAUSE.split(text or ""))
