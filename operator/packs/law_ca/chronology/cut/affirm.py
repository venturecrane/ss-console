"""What a line affirms: its text with every negated mention removed. $0.

A copy of the old route's ``tasks.medchron.visits.affirm`` (with the list-item test of
``tasks.stages.visit_check_negation.noun_like`` it reads), unchanged. "Denies back pain", "no neck
tenderness", "ROS: negative for headache, neck pain", "Headache: none" name a region or a sequela only to
say it is absent: such a mention is no care on a page (``kinds.signature``).

A line is cut into clauses at a sentence end, a semicolon, "but", "however" or "except". In a clause:

* a cue that negates what FOLLOWS it (``PRE``) removes its own item from the cue on, and runs on over the
  comma-separated items after it while each reads as one more of the same list (``runs_on``): "denies
  headache, neck pain" negates both, "denies headache, left rib fractures" keeps the rib fractures.
  "without" covers its own item only;
* a cue that negates what PRECEDES it (``POST``: none, absent, resolved, unremarkable, negative) removes
  its comma-separated part of the clause.
"""

from __future__ import annotations

import re

NEGATION = frozenset("no not denies denied deny without negative none never absent unremarkable".split())
WORDS = frozenset(NEGATION | {"denies", "denied", "without", "absent", "resolved", "none"})
_POST_WORDS = frozenset({"none", "absent", "resolved", "unremarkable", "negative"})
_PRE_WORDS = sorted(WORDS - _POST_WORDS, key=len, reverse=True)
PRE = re.compile(r"(?i)(?<![\w/])(?:negative for|ruled? out|rules out|r/o|free of|"
                 + "|".join(_PRE_WORDS) + r")(?![\w/])(?!\.\s*\d)")  # fmt: skip
POST = re.compile(r"(?i)(?<![\w/])(?:none|absent|resolved|unremarkable|negative)(?![\w/])")
_CLAUSE = re.compile(r"(?i)[.;!?](?:\s|$)|\n|\bbut\b|\bhowever\b|\bexcept\b")
#: A forward cue that covers only its own item.
_OWN_ITEM = re.compile(r"(?i)^without$")
#: A list item opening with one of these is a new finding, never the negated list run on.
QUALIFIER = frozenset(
    """left right bilateral both l r lt rt acute chronic mild moderate severe multiple new old displaced
    nondisplaced non-displaced comminuted complete partial worsening worse increased decreased persistent""".split()
)
_FIRST = re.compile(r"[A-Za-z][A-Za-z\-]*")
#: An item opening with one of these is a state, not a finding: it ends a forward cue's run.
STATE = frozenset(
    """alert awake oriented pleasant cooperative comfortable conversant calm appropriate ambulatory ambulating well
    normal intact regular stable warm dry soft supple clear responsive attentive interactive nourished developed
    appearing healthy equal symmetric symmetrical reactive moist pink good fair independent able afebrile
    normocephalic atraumatic nontender non-tender oriented x3 aox3 a&o""".split()
)
#: Words skipped before an item's first word is read ("very pleasant").
INTENSIFIER = frozenset("very quite mildly somewhat slightly extremely fully generally".split())
SUBJECT = frozenset("patient pt she he they the her his this mother father client".split())
FINITE = frozenset(
    """reports reported states stated complains complained presents presented appears appeared seems has had have
    demonstrates demonstrated ambulates ambulated tolerated tolerates walks walked returns returned""".split()
)
_WORD = re.compile(r"[A-Za-z][A-Za-z\-&]*")
#: The clauses of an affirmed text are joined by SEP (``regions`` reads a word's clause).
SEP = " | "


def noun_like(item: str) -> bool:
    """A list item that may continue a forward cue's run: a finding, not a state or a clause."""
    words = [w.lower() for w in _WORD.findall(item)]
    while words and words[0] in INTENSIFIER:
        words = words[1:]
    if not words:
        return False
    first = words[0]
    if first in STATE or first.split("-")[0] in STATE or first in SUBJECT:
        return False
    return not any(w in FINITE for w in words)


def runs_on(item: str) -> bool:
    """`item` continues a negated list: a finding read as one more of the same list, not opening with a
    qualifier."""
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


def affirmed(text: str) -> str:
    """`text` with its negated mentions removed (the module's rules)."""
    return SEP.join(_clause(c) for c in _CLAUSE.split(text or ""))
