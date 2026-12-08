"""Whether an event a reader found is entered on the Negotiation Details tab,
decided by code from the message that makes it. Pure: no model, no clock, no
I/O. The readers only find the making message and quote its sentence.

WHY (2026-12-07). The old watch let a reader's document-level answer (its
side, its date, whether the figure was "confirmed") decide entry, and a second
model read veto it. Read twice against the live tabs, 118 final holds hid ten
real events the firm was never told about, and a fix that kept the readers in
charge entered two of the ten with up to four wrong rows. So the four checks
below are code, on the message the reads name, and a row is entered only when
they pass on a message at least two of three reads name. Anything else is
surfaced (``Outcome.channel``), never entered, and no read's verdict alone
enters or vetoes a row.

1. WHOSE. The making message's sender is the firm (its domain, or a firm name
   on a sender with no address) or it is not; a letter goes by its letterhead.
   The firm's figure must be addressed outside the firm; the other side's must
   be addressed to the firm and come from a business mailbox (a consumer
   mailbox is a person, never the paying side). A read that calls the event
   the other side's on a firm message, or the reverse, does not count: that
   is the firm's letter to a lienholder reciting an offer (2026-10-12).
2. SAID THERE. The quoted sentence is in that message's own body (and, for a
   scan, in both of its kept transcriptions), and it holds the amount. A short
   form such as "15k" counts only inside that sentence. A figure the sentence
   recites that the tab holds as the other side's is not this side's figure.
3. ITS DATE. That message's own Sent header, or the letter's printed date. A
   message with no date of its own is never dated from a read.
4. ITS KIND. 998 when the message says so; a counter when the tab already
   holds the other side's figure dated earlier; else a demand or an offer. A
   carrier's acceptance of our demand is its own row. REFINEMENT of the
   design's rule for the other side (nego-lead, 2026-12-08): its figure is a
   counter-offer only when the tab also holds its OWN earlier figure. Every
   carrier answers a demand, so the rule as first written would call every
   first offer a "counter-offer", which is not how the firm writes it and
   would put a false kind on the tab and in the firm's email.

5. WHO IT IS WITH. A firm figure (demand, counter, 998) is entered only when
   its making message is addressed to the matter's KNOWN other side, and a
   carrier's acceptance only when the known other side sent it (``Other``:
   the parties on the tab's own rows, plus the matter's insurance and
   adjuster contacts the seat reads). The firm's letter to a lienholder
   asking for a reduction is a firm figure too, and is not on Negotiation
   Details. Nothing known, or no match: surfaced, never entered (the lead,
   2026-12-08, replacing a word list).
6. AN ACCEPTANCE ACCEPTS. Every accept word in the quoted sentence stands
   with no negation or condition in its clause: "will not accept", "unable
   to accept", "declines to accept", "accepts ... only if", "subject to",
   "counter" are surfaced. A carrier saying no must never reach the firm as
   a yes.

Placement on the tab, and the acceptance's row, are ``place``.

WHERE IT RUNS. On the seat, inside the seat's enter command, on the bytes the
seat itself re-fetched: the workspace's record carries only what the readers
named, as JSON (``named_from_json``). ``messages`` and this module import
nothing but the standard library and ``jobs.proof.checks`` (itself
standard-library only). ``place`` reuses ``rows.py``, whose duplicate rule is
the connector's own ``match_existing``, so the plan and the writer can never
disagree on what is already on the tab.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from ..proof import checks
from . import messages as msgs, place
from .place import Outcome

#: The kinds a reader may name, and which side each says made it.
OUR_KINDS = frozenset({"demand", "998_offer_by_us"})
THEIR_KINDS = frozenset({"offer", "998_offer_to_us", "policy_limits_tender"})
EITHER = frozenset({"counter_offer"})
ACCEPTANCE = "acceptance"
#: A quoted sentence shorter than this is not a sentence (a bare "15k" would
#: match anywhere).
MIN_QUOTE = 12
#: Reads that must name the event, with every check passing on each.
VOTES = 2

_SHORT = re.compile(r"(?i)(?<![\w.])\$?\s?(\d{1,4}(?:\.\d{1,3})?)\s?(k|thousand|m|mil|million)\b")
_998 = re.compile(
    r"(?i)(?:section|sec\.|§|c\.?\s?c\.?\s?p\.?|code of civil procedure)\s*§?\s*998\b|\b998\s+(?:offer|demand)"
)
_ACCEPT = re.compile(r"(?i)\baccept(?:s|ed|ing|ance)?\b")
#: Words that, before an accept word in its clause, turn it into a no or a
#: maybe; and words that, after it in its clause, put a condition on it.
_NOT_BEFORE = re.compile(
    r"(?i)\b(?:not|no|never|cannot|can't|unable|declin\w*|reject\w*|won't|unwilling|unless|if|subject to|"
    r"condition\w*|counter\w*)\b"
)
_NOT_AFTER = re.compile(
    r"(?i)\b(?:if|unless|provided|subject to|condition\w*|contingent\w*|counter\w*|but|except|however)\b"
)
_CLAUSE = re.compile(r"[;!?]|\.(?!\d)")
_PLACEHOLDER = re.compile(
    r"\[(?:\s*|[A-Z][A-Z0-9 _/.,-]{1,40}|(?i:insert)[^\]\n]{0,40})\]|\bX{1,2}/X{1,2}\b|\$\s?X[X,]+|_{5,}"
)
_SQUASH = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-"})


@dataclass(frozen=True)
class Firm:
    """Who the firm is, from its authored config: its mail domains, its names
    (the firm's own and its people's, any case), and the consumer mailbox
    domains a person writes from."""

    domains: frozenset[str]
    names: tuple[str, ...] = ()
    consumer_domains: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        # A single word is never a firm name: a surname alone ("Smith") would
        # make an adjuster of that surname the firm and flip a row's side.
        short = [n for n in self.names if len(n.split()) < 2]
        if short:
            raise ValueError(f"a firm name must be a whole phrase of two words or more, not {short!r}")

    def _domain_in(self, raw: str) -> bool:
        low = raw.lower()
        return any(re.search(rf"(?<![\w-]){re.escape(d.lower())}\b", low) for d in self.domains if d)

    def holds(self, raw: str) -> bool:
        """``raw`` (a From, a To, a letterhead, an addressee) names the firm:
        one of its domains first, else one of its names as the whole phrase on
        word boundaries. Names are the firm's full name and each person's full
        first and last name (``__post_init__`` refuses a single word)."""
        return self._domain_in(raw) or _names_in(self.names, raw)

    def outside(self, raw: str) -> bool:
        """``raw`` names someone outside the firm: an address of another
        domain, or (with no address) a name that is not the firm's."""
        ds = msgs.domains(raw)
        if ds:
            return any(not self._domain_in(f"@{d}") for d in ds)
        return bool(raw.strip()) and not self.holds(raw)


def _names_in(names: Sequence[str], raw: str) -> bool:
    """A name of ``names`` written in ``raw`` as whole words, any case."""
    for name in names:
        words = name.split()
        if words and re.search(r"(?i)(?<!\w)" + r"\s+".join(map(re.escape, words)) + r"(?!\w)", raw or ""):
            return True
    return False


#: An other-side row's note opens with its party, then its kind (``rows.py``
#: and ``place.py`` write them so).
_PARTY_NOTE = re.compile(
    r"^(?:joint, all plaintiffs\.\s*)?(.+?)\s+(?:offer|counter-offer|998 offer|policy-limits tender|acceptance)\b",
    re.I,
)


@dataclass(frozen=True)
class Other:
    """The matter's known other side: its parties' names (insurers,
    defendants, their counsel and adjusters) and their mail domains. The seat
    reads them from the matter's contacts; ``with_tab`` adds the parties on
    the tab's own rows."""

    names: tuple[str, ...] = ()
    domains: frozenset[str] = frozenset()

    def with_tab(self, tab: dict[str, Any]) -> Other:
        found = []
        for r in tab.get("rows") or []:
            note = str(r.get("note") or "").strip()
            m = _PARTY_NOTE.match(note)
            if m and not note.lower().startswith(("our ", "joint, all plaintiffs. our ")):
                party = m.group(1).strip()
                if party.lower() not in ("other side", "the other side") and party not in self.names:
                    found.append(party)
        return Other((*self.names, *dict.fromkeys(found)), self.domains)

    def holds(self, raw: str) -> bool:
        """``raw`` names the known other side: one of its domains (or a
        subdomain), or one of its names as whole words."""
        ds = msgs.domains(raw)
        if any(d == o.lower() or d.endswith("." + o.lower()) for d in ds for o in self.domains if o):
            return True
        return _names_in(self.names, raw)


@dataclass(frozen=True)
class Doc:
    """One saved document. ``transcriptions``: for a scan, every kept
    transcription of it (by file sha), the first being ``text``."""

    file_id: str
    name: str
    ext: str
    text: str
    saved: str = ""
    transcriptions: tuple[str, ...] = ()


@dataclass(frozen=True)
class Named:
    """One read's answer for one event: the making message's number (from
    ``messages.render``), its sentence, the reader's kind, amount and party."""

    message: int
    sentence: str
    kind: str
    amount: float | None = None
    by: str = ""


def named_from_json(raw: Any) -> list[list[Named]]:
    """One file's reads as a workspace record carries them: a list (one per
    read) of lists of ``{"message", "sentence", "kind", "amount", "by"}``.
    An item that is not that shape is dropped (it names nothing), never
    guessed; a read that is not a list is an empty read."""
    out: list[list[Named]] = []
    for read in raw if isinstance(raw, list) else []:
        got: list[Named] = []
        for e in read if isinstance(read, list) else []:
            if not isinstance(e, dict):
                continue
            mi, sentence, kind = e.get("message"), e.get("sentence"), e.get("kind")
            if isinstance(mi, bool) or not isinstance(mi, int) or not isinstance(sentence, str):
                continue
            if not isinstance(kind, str):
                continue
            amount = e.get("amount")
            if isinstance(amount, bool) or not isinstance(amount, (int, float)):
                amount = None
            got.append(Named(mi, sentence, kind, float(amount) if amount is not None else None, str(e.get("by") or "")))
        out.append(got)
    return out


@dataclass(frozen=True)
class Fact:
    """The code facts one read's naming passed with."""

    side: str
    cls: str
    cents: int | None
    date: str


def squash(s: str) -> str:
    """Text as the quote check compares it: no case, no whitespace, one kind
    of quote mark and dash, no ``>`` quote marks."""
    return re.sub(r"[\s>]+", "", (s or "").translate(_SQUASH).lower())


def sentence_cents(sentence: str) -> set[int]:
    """Every figure the sentence states, in cents: printed forms
    (``checks.money_in_sources``) and short forms ("15k", "$1.5 million")."""
    out = set(checks.money_in_sources(sentence))
    for m in _SHORT.finditer(sentence or ""):
        unit = m.group(2).lower()
        mult = 1_000 if unit in ("k", "thousand") else 1_000_000
        out.add(round(float(m.group(1)) * mult * 100))
    return out


def side_of(m: msgs.Message, firm: Firm) -> tuple[str | None, str]:
    """(``ours`` | ``theirs`` | None, why None)."""
    if not m.sender.strip():
        return None, "the message shows no sender" if not m.is_letter else "the letter shows no letterhead"
    if firm.holds(m.sender):
        if not firm.outside(m.to):
            return None, "the firm's message is not addressed outside the firm"
        return "ours", ""
    if m.sender and msgs.domains(m.sender) & firm.consumer_domains:
        return None, "the message is from a personal mailbox, not the paying side"
    if not firm.holds(m.to):
        return None, "the other side's message is not addressed to the firm"
    return "theirs", ""


def accepts(sentence: str) -> bool:
    """The sentence accepts, plainly: it has an accept word, and no accept word
    in it has a negation before it or a condition after it in its clause."""
    hits = 0
    for clause in _CLAUSE.split((sentence or "").translate(_SQUASH)):
        for m in _ACCEPT.finditer(clause):
            hits += 1
            if _NOT_BEFORE.search(clause[: m.start()]) or _NOT_AFTER.search(clause[m.end() :]):
                return False
    return hits > 0


def _in_text(sentence: str, text: str) -> bool:
    return squash(sentence) in squash(text)


def _said(n: Named, m: msgs.Message, doc: Doc) -> str:
    if len(squash(n.sentence)) < MIN_QUOTE:
        return "the read quoted no sentence"
    if not _in_text(n.sentence, m.body):
        return "the quoted sentence is not in the message the read names"
    if doc.transcriptions:
        if len(doc.transcriptions) < 2:
            return "the scan has one transcription; two must agree"
        if not all(_in_text(n.sentence, t) for t in doc.transcriptions):
            return "the scan's two transcriptions disagree on the quoted sentence"
    return ""


def _cents(n: Named) -> int | None:
    a = n.amount
    if isinstance(a, bool) or not isinstance(a, (int, float)) or a <= 0:
        return None
    return round(float(a) * 100)


def check(n: Named, doc: Doc, ms: list[msgs.Message], firm: Firm) -> tuple[Fact | None, str]:
    """Code's four checks on one read's naming: (facts, "") or (None, why)."""
    if not 0 <= n.message < len(ms):
        return None, "the read named no message the document holds"
    m = ms[n.message]
    if _PLACEHOLDER.search(m.body):
        return None, "the message is an unsent draft (it has placeholders)"
    side, why = side_of(m, firm)
    if side is None:
        return None, why
    if n.kind == ACCEPTANCE:
        if side != "theirs":
            return None, "an acceptance the firm made is not entered"
        if not accepts(n.sentence):
            return None, "the quoted sentence does not plainly accept (a negation or a condition, or no accept word)"
    elif (n.kind in OUR_KINDS and side != "ours") or (n.kind in THEIR_KINDS and side != "theirs"):
        return (
            None,
            f"the read calls it {'our' if n.kind in OUR_KINDS else 'the other side'}'s figure; the message is not",
        )
    elif n.kind not in EITHER | OUR_KINDS | THEIR_KINDS:
        return None, f"the read's kind {n.kind!r} is not a figure or an acceptance"
    said = _said(n, m, doc)
    if said:
        return None, said
    cents = _cents(n)
    if n.kind == ACCEPTANCE:
        # Its amount only when the making message prints it.
        if cents is not None and cents not in checks.money_in_sources(m.body) | sentence_cents(n.sentence):
            cents = None
    elif cents is None:
        return None, "the read gives no amount"
    elif cents not in sentence_cents(n.sentence):
        return None, f"the amount {checks.fmt_cents(cents)} is not in the quoted sentence"
    if not m.sent:
        return None, "the message shows no date of its own"
    return Fact(side, ACCEPTANCE if n.kind == ACCEPTANCE else "figure", cents, m.sent), ""


def is_998(m: msgs.Message) -> bool:
    return bool(_998.search(m.body))


@dataclass
class _Group:
    key: tuple[int, str, int | None]
    passed: dict[int, Fact] = field(default_factory=dict)
    named: dict[int, Named] = field(default_factory=dict)
    why: Counter[str] = field(default_factory=Counter)


def _key(n: Named, fact: Fact | None) -> tuple[int, str, int | None]:
    if fact is not None:
        return n.message, fact.cls, fact.cents
    return n.message, ACCEPTANCE if n.kind == ACCEPTANCE else "figure", None if n.kind == ACCEPTANCE else _cents(n)


def groups(doc: Doc, reads: Sequence[Sequence[Named]], ms: list[msgs.Message], firm: Firm) -> list[_Group]:
    """The events the reads name, one group per (message, figure or acceptance,
    amount), with each read counted once."""
    out: dict[tuple[int, str, int | None], _Group] = {}
    for r, read in enumerate(reads):
        for n in read:
            fact, why = check(n, doc, ms, firm)
            g = out.setdefault(_key(n, fact), _Group(_key(n, fact)))
            g.named.setdefault(r, n)
            if fact is not None:
                g.passed.setdefault(r, fact)
            elif r not in g.passed:
                g.why[why] += 1
    return sorted(out.values(), key=lambda g: g.key[0])


def _channel(g: _Group, ms: list[msgs.Message], firm: Firm) -> str:
    """The firm is emailed "not entered, please check the letter" for an event
    of the other side's that two reads call real; everything else is a line
    in the hourly triage. A read calls it the other side's by its kind, or by
    a counter-offer on a message the firm did not send."""
    mi = g.key[0]
    not_firm = 0 <= mi < len(ms) and not firm.holds(ms[mi].sender)

    def theirs(n: Named) -> bool:
        return n.kind in THEIR_KINDS or n.kind == ACCEPTANCE or (n.kind in EITHER and not_firm)

    called = sum(1 for n in g.named.values() if theirs(n))
    return "firm_email" if called >= VOTES else "triage"


def _with_whom(fact: Fact, m: msgs.Message, other: Other) -> str:
    """Why an admitted event is not with the known other side, or ""."""
    if fact.cls == ACCEPTANCE:
        if not other.holds(m.sender):
            return "the acceptance's sender is not the matter's known other side"
    elif fact.side == "ours" and not other.holds(m.to):
        return "the firm's figure is not addressed to the matter's known other side"
    return ""


def decide_document(
    doc: Doc, reads: Sequence[Sequence[Named]], plan: place.Plan, firm: Firm, other: Other
) -> list[Outcome]:
    """Every event the reads name in ``doc``, decided. ``plan`` is the tab as
    it stands plus the rows this run has planned; an entered event is added to
    it, so a second file of the same event finds it present. ``other`` is the
    matter's known other side (``decide_batch`` adds the tab's parties)."""
    ms = msgs.split(doc.text, doc.ext)
    out: list[Outcome] = []
    for g in groups(doc, reads, ms, firm):
        mi, _cls, _c = g.key
        base = Outcome("surfaced", doc.file_id, mi, votes=len(g.named))
        if len(g.passed) < VOTES:
            why = g.why.most_common(1)[0][0] if g.why else f"only {len(g.passed)} of the reads name it"
            base.reason, base.channel = why, _channel(g, ms, firm)
            out.append(base)
            continue
        fact = next(iter(g.passed.values()))
        named = g.named[next(iter(g.passed))]
        base.side, base.cents, base.date = fact.side, fact.cents, fact.date
        base.party = named.by
        whom = _with_whom(fact, ms[mi], other)
        if whom:
            base.reason, base.channel = whom, place.TRIAGE
            out.append(base)
            continue
        if fact.cls == ACCEPTANCE:
            out.append(place.acceptance(plan, doc, base))
        else:
            several = len(sentence_cents(named.sentence)) > 1
            out.append(place.figure(plan, doc, base, is_998(ms[mi]), several))
    return out


def decide_batch(
    docs: Sequence[Doc],
    reads: dict[str, Sequence[Sequence[Named]]],
    tab: dict[str, Any],
    firm: Firm,
    other: Other,
) -> tuple[place.Plan, list[Outcome]]:
    """Each document in turn, oldest saved first, against one plan of the tab:
    two files of one event make one row, from the oldest file. ``other`` is
    the matter's known other side from its contacts; the tab's parties are
    added here."""
    plan = place.Plan(tab)
    known = other.with_tab(tab)
    out: list[Outcome] = []
    for doc in sorted(docs, key=lambda d: (d.saved or "", d.file_id)):
        out.extend(decide_document(doc, reads.get(doc.file_id, ()), plan, firm, known))
    return plan, out


def still_planned(status: str, open_holds: int, retries: int) -> bool:
    """A matter is still watched while it is Open, or while it has an open
    hold or a retry counting: leaving Open never drops an event in flight."""
    return str(status or "").strip().lower() == "open" or open_holds > 0 or retries > 0


__all__ = [
    "ACCEPTANCE",
    "Other",
    "accepts",
    "Doc",
    "Fact",
    "Firm",
    "Named",
    "Outcome",
    "check",
    "decide_batch",
    "decide_document",
    "groups",
    "is_998",
    "named_from_json",
    "sentence_cents",
    "side_of",
    "squash",
    "still_planned",
]
