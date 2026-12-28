"""Whether an event the readers found is entered on the Negotiation Details tab. Pure: no model, no clock,
no I/O. The readers say what a document MEANS (``named``); this bounds what follows from it.

WHY THIS SPLIT (2026-12-28). In the first watch one reader's document-level answer entered rows, and a
version that kept the readers in charge entered up to four wrong rows of ten (2026-12-07). The answer then
was to let code decide everything from the page's layout: a letterhead above the date, a list of public
mailboxes, a match against the matter's contact names, lists of words that accept or refuse. That code could
not read a letterhead that is a logo or sits in the page header, called the client's own insurer a stranger,
and never asked whether a letter was about the matter it was saved to: real offers were left off tabs and
the run said it had delivered. So the readers now judge meaning, from closed sets with the words they went
by, and one rule holds them:

    AN EVENT IS ENTERED only when at least two of the three reads agree on EVERY answer about it, and on
    each of those reads code finds:

    * the quoted sentence in that message's own body, and every other quote in the document (for a scan, in
      each of its two or more kept transcriptions);
    * the amount in the quoted sentence, or, where the read says no figure is stated, no figure in it;
    * the message's own date, never one a read supplies;
    * the kind on the side that made it: our demand from us to the paying side, their offer or acceptance
      from the paying side to us or our client;
    * no contradiction with an email's own header: an address in the firm's domain is the firm;
    * for our own figure, that it was SENT: the event is the sending. The reads name the email that carries
      it (its header may not show another sender, or only the firm receiving it) or quote the page of
      service, fax or delivery, and the row's date is the day it was sent, not the day the letter prints.
      The figure is still the letter's own, read inside the email's attachment when the body states none.

    AN EVENT IS STOPPED on two reads that agree on the one answer that stops it (``STOPS``): an unsent
    draft, a demand of ours that nothing shows was sent (2026-12-28: 15 of 26 documents held in two weeks
    were the firm's own letters saved by themselves; the sending email enters it when it is saved), a
    message between other people (the firm's letter to a lienholder reciting an offer), an event about
    another matter, one no read can tie to this matter, an acceptance that is refused or conditional.
    Stopping writes nothing, so it needs no more than that.

    Anything else is unsettled: read again on the next runs, never entered (``enter_outcomes``).

Placement on the tab, and what kind a figure is there, are ``place``. This runs on the seat, on the bytes the
seat itself fetched again; the workspace's record carries only what the readers answered.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from ..proof import checks
from . import messages as msgs, named as nm, place
from .named import Named, named_from_json
from .place import Outcome

#: The kinds a reader may name, and which side each says made it.
OUR_KINDS = frozenset({"demand", "998_offer_by_us"})
THEIR_KINDS = frozenset({"offer", "998_offer_to_us", "policy_limits_tender"})
EITHER = frozenset({"counter_offer"})
ACCEPTANCE = "acceptance"
#: A quoted sentence shorter than this is not a sentence (a bare "15k" would match anywhere); a quoted name
#: or claim number may be short.
MIN_QUOTE, MIN_WORDS = 12, 3
#: Reads that must agree.
VOTES = 2

#: Why two reads stop an event. ``NOT_EVENTS`` are no negotiation event of this firm's at all: nothing is
#: kept or said. The others are real events SMD is told of and the firm is not.
DRAFT, ELSEWHERE, OURS_ACCEPTS, UNSENT = "draft", "between_others", "our_acceptance", "not_sent"
NOT_EVENTS = frozenset({DRAFT, ELSEWHERE, OURS_ACCEPTS, UNSENT})
STOPS = {
    DRAFT: "the message is a draft that was not sent",
    ELSEWHERE: "the message is not between the firm and the paying side",
    OURS_ACCEPTS: "the firm accepted the other side's figure; that is not a row",
    UNSENT: "nothing shows the firm's figure was sent",
    nm.ANOTHER: "the document is about another matter",
    nm.UNSURE: "the document does not show which matter it is about",
    "not_accepted": "the acceptance is refused or has a condition",
}

_SHORT = re.compile(r"(?i)(?<![\w.])\$?\s?(\d{1,4}(?:\.\d{1,3})?)\s?(k|thousand|m|mil|million)\b")
_998 = re.compile(
    r"(?i)(?:section|sec\.|§|c\.?\s?c\.?\s?p\.?|code of civil procedure)\s*§?\s*998\b|\b998\s+(?:offer|demand)"
)
_SQUASH = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-"})


@dataclass(frozen=True)
class Firm:
    """Who the firm is, from its authored config: its mail domains, which code holds a read to, and its
    names (its own and its people's), which only the readers are shown."""

    domains: frozenset[str]
    names: tuple[str, ...] = ()

    def only(self, raw: str) -> bool:
        """Every mail address written in ``raw`` is the firm's, and there is one."""
        found = msgs.domains(raw)
        own = tuple(d.lower() for d in self.domains if d)
        return bool(found) and all(d in own or d.endswith(tuple(f".{o}" for o in own)) for d in found)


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


@dataclass(frozen=True)
class Checked:
    """One read's naming of one event, held to the document: the event's class and amount, and either what
    the read passed with (``agrees``: every answer two reads must share), the stop it calls, or why code
    does not count it."""

    read: int
    named: Named
    cls: str
    cents: int | None
    agrees: tuple[Any, ...] | None = None
    stop: str = ""
    why: str = ""


@dataclass
class Judged:
    """One event settled or not. ``enter``: ``place`` decides its row; else ``outcome`` is final as it is."""

    outcome: Outcome
    enter: bool = False
    says_998: bool = False
    several: bool = False


def squash(s: str) -> str:
    """Text as a quote is compared: no case, no whitespace, one kind of quote mark and dash, no ``>`` quote
    marks and none of the bars a table row or a shown letterhead is joined with."""
    return re.sub(r"[\s>|]+", "", (s or "").translate(_SQUASH).lower())


def sentence_cents(sentence: str) -> set[int]:
    """Every figure the sentence states, in cents: printed forms
    (``checks.money_in_sources``) and short forms ("15k", "$1.5 million")."""
    out = set(checks.money_in_sources(sentence))
    for m in _SHORT.finditer(sentence or ""):
        unit = m.group(2).lower()
        mult = 1_000 if unit in ("k", "thousand") else 1_000_000
        out.add(round(float(m.group(1)) * mult * 100))
    return out


def is_998(m: msgs.Message) -> bool:
    return bool(_998.search(m.body))


# ---- one read's naming, held to the document ---------------------------------------


def _answered(n: Named) -> bool:
    """Every question the instructions ask has an answer from its set."""
    sets = n.sender.value in nm.WHO and n.to.value in nm.WHO and n.about.value in nm.ABOUT
    more = n.accepts is not None if n.kind == ACCEPTANCE else n.figure in nm.FIGURE
    if n.kind != ACCEPTANCE and _side(n) == "ours":
        more = more and n.sent.value in nm.SENT
    return sets and more and n.draft is not None


def _printed(words: str, doc: Doc, m: msgs.Message) -> bool:
    """The quoted words are in the document (each transcription of a scan), or in message ``m``'s own from
    and to as the readers are shown them."""
    want = squash(words)
    if len(want) < MIN_WORDS:
        return False
    texts = doc.transcriptions or (doc.text,)
    return want in squash(m.sender) or want in squash(m.to) or all(want in squash(t) for t in texts)


def _misquoted(n: Named, doc: Doc, m: msgs.Message) -> str:
    said = squash(n.sentence)
    if len(said) < MIN_QUOTE:
        return "the read quoted no sentence"
    if said not in squash(m.body):
        return "the quoted sentence is not in the message the read names"
    if doc.transcriptions and len(doc.transcriptions) < 2:
        return "the scan has one transcription; two must agree"
    if any(said not in squash(t) for t in doc.transcriptions):
        return "the scan's two transcriptions disagree on the quoted sentence"
    rests = [n.sender, n.to] + ([] if n.about.value == nm.UNSURE else [n.about])
    if not all(_printed(x.words, doc, m) for x in rests):
        return "the words the read rests an answer on are not in the document"
    return ""


def _contradicted(n: Named, m: msgs.Message, firm: Firm) -> str:
    if m.is_letter:
        return ""
    if firm.only(m.sender) and n.sender.value != nm.FIRM:
        return "the email's own header shows the firm sent it"
    if firm.only(m.to) and n.to.value == nm.PAYING:
        return "the email's own header shows it was sent to the firm"
    return ""


def _side(n: Named) -> str:
    """``ours``: from the firm to the paying side; ``theirs``: from the paying side to the firm or its client;
    "": between anyone else."""
    if (n.sender.value, n.to.value) == (nm.FIRM, nm.PAYING):
        return "ours"
    return "theirs" if n.sender.value == nm.PAYING and n.to.value in (nm.FIRM, nm.CLIENT) else ""


def _sending(n: Named, doc: Doc, ms: list[msgs.Message], firm: Firm) -> tuple[str | None, str]:
    """(the date our figure was sent, "") from the message or page a read says shows it, or (None, why not).
    A header with names and no address (an Exchange sender, a printed chain) contradicts nothing."""
    at = n.sent_in if n.sent.value == nm.EMAILED else n.message
    if at is None or not 0 <= at < len(ms):
        return None, "the read names no email that sent the firm's figure"
    if not _printed(n.sent.words, doc, ms[at]):
        return None, "the words the read rests the sending on are not in the document"
    if n.sent.value == nm.DELIVERED:  # the page's own date when the quoted words print one, else the letter's
        printed = checks.dates(n.sent.words)
        return (printed[0].isoformat() if printed else ms[n.message].sent), ""
    m = ms[at]
    if m.is_letter:
        return None, "the read names no email that sent the firm's figure"
    if (msgs.domains(m.sender) and not firm.only(m.sender)) or firm.only(m.to) or not m.to.strip():
        return None, "the email's own header does not show the firm sending it outside the firm"
    return m.sent, ""


def _stop(n: Named, side: str) -> str:
    """The answer that stops the event, or ""."""
    accepts = n.kind == ACCEPTANCE
    asked = (
        (bool(n.draft), DRAFT),
        (not side, ELSEWHERE),
        (accepts and side == "ours", OURS_ACCEPTS),
        (side == "ours" and n.sent.value == nm.NOTHING, UNSENT),
        (n.about.value != nm.THIS, n.about.value),
        (accepts and not n.accepts, "not_accepted"),
    )
    return next((stop for holds, stop in asked if holds), "")


def _cents(n: Named) -> int | None:
    return round(n.amount * 100) if n.amount is not None and n.amount > 0 else None


def _amount_wrong(n: Named, cents: int | None) -> str:
    stated = sentence_cents(n.sentence)
    if n.figure != nm.STATED:
        return "the read says no figure is stated; the quoted sentence states one" if stated else ""
    if cents is None:
        return "the read gives no amount"
    return "" if cents in stated else f"the amount {checks.fmt_cents(cents)} is not in the quoted sentence"


def check(r: int, n: Named, doc: Doc, ms: list[msgs.Message], firm: Firm) -> Checked:
    """Read ``r``'s naming held to the document (the module docstring's list)."""
    accepts = n.kind == ACCEPTANCE
    cls, cents = ACCEPTANCE if accepts else "figure", _cents(n)

    def no(why: str) -> Checked:
        return Checked(r, n, cls, cents, why=why)

    if not 0 <= n.message < len(ms):
        return no("the read named no message the document holds")
    m = ms[n.message]
    if n.kind not in EITHER | OUR_KINDS | THEIR_KINDS | {ACCEPTANCE}:
        return no(f"the read's kind {n.kind!r} is not a figure or an acceptance")
    if not _answered(n):
        return no("the read left a question unanswered")
    why = _misquoted(n, doc, m) or _contradicted(n, m, firm)
    if why:
        return no(why)
    side = _side(n)
    stop = _stop(n, side)
    if stop:
        return Checked(r, n, cls, cents, stop=stop)
    if n.kind in (OUR_KINDS if side == "theirs" else THEIR_KINDS):
        return no("the read's kind is not a figure of the side that made it")
    if accepts:  # its amount only when the making message prints it
        cents = cents if cents in checks.money_in_sources(m.body) | sentence_cents(n.sentence) else None
    else:
        wrong = _amount_wrong(n, cents)
        if wrong:
            return no(wrong)
        cents = cents if n.figure == nm.STATED else None
    date, why = _sending(n, doc, ms, firm) if side == "ours" else (m.sent, "")
    if why or not date:
        return no(why or "the message shows no date of its own")
    agrees = (side, date, n.sender.value, n.to.value, "" if accepts else n.figure)
    return Checked(r, n, cls, cents, agrees=agrees)


# ---- what the three reads settle ------------------------------------------------------


def _reads(cs: Sequence[Checked]) -> int:
    return len({c.read for c in cs})


def _party(cs: Sequence[Checked], doc: Doc, m: msgs.Message) -> str:
    """The name most of the agreeing reads give the maker, when the document prints it; else ""."""
    said = Counter(c.named.by.strip() for c in cs if _printed(c.named.by, doc, m))
    return said.most_common(1)[0][0] if said else ""


def _answers(cs: Sequence[Checked], doc: Doc, m: msgs.Message) -> str | None:
    """The date of our demand an acceptance prints, when two of the agreeing reads quote it."""
    said: Counter[str] = Counter()
    for c in cs:
        a = c.named.answers
        if _printed(a.words, doc, m) and a.value in {d.isoformat() for d in checks.dates(a.words)}:
            said[a.value] += 1
    return next((d for d, votes in said.items() if votes >= VOTES), None)


def _entered(cs: list[Checked], doc: Doc, m: msgs.Message) -> Judged:
    first = cs[0]
    side, date, _who, _to, fig = first.agrees or ("", None, "", "", "")
    o = Outcome("", doc.file_id, first.named.message, side=side, cents=first.cents, date=date, votes=_reads(cs))
    o.letter_date = m.sent if m.sent != date else None
    o.party, o.figure = _party(cs, doc, m), fig
    if first.cls == ACCEPTANCE:
        o.kind, o.answers_date = ACCEPTANCE, _answers(cs, doc, m)
    return Judged(o, enter=True, says_998=is_998(m), several=len(sentence_cents(first.named.sentence)) > 1)


def _stopped(stop: str, cs: list[Checked], doc: Doc) -> Judged:
    status = "not_an_event" if stop in NOT_EVENTS else "surfaced"
    o = Outcome(status, doc.file_id, cs[0].named.message, STOPS[stop], place.TRIAGE, stop=stop, votes=_reads(cs))
    return Judged(o)


def _unsettled(cs: list[Checked], doc: Doc) -> Judged:
    """An event code could not settle. The firm is emailed "not entered, please check the letter" about it
    only when two reads call it the other side's AND about this matter; otherwise SMD alone hears."""
    whys = Counter(c.why for c in cs if c.why)
    n = _reads(cs)
    why = whys.most_common(1)[0][0] if whys else ""
    why = why or (f"only {n} of the reads name it" if n < VOTES else "the reads do not agree about it")

    def firms(c: Checked) -> bool:
        k = c.named.kind
        theirs = k in THEIR_KINDS or k == ACCEPTANCE or (k in EITHER and c.named.sender.value == nm.PAYING)
        return theirs and c.named.about.value == nm.THIS

    channel = place.FIRM_EMAIL if _reads([c for c in cs if firms(c)]) >= VOTES else place.TRIAGE
    return Judged(Outcome("surfaced", doc.file_id, cs[0].named.message, why, channel, votes=n))


def _groups(cs: list[Checked], key: Any) -> list[list[Checked]]:
    out: dict[Any, list[Checked]] = {}
    for c in cs:
        out.setdefault(key(c), []).append(c)
    return list(out.values())


def _dissent(cs: list[Checked], enter: list[list[Checked]]) -> set[int]:
    """The reads two others outvoted: each names one event in the message, and it is not one they entered."""
    agreed = {c.read for g in enter for c in g}
    named = Counter(c.read for c in cs)
    return {r for r, n in named.items() if r not in agreed and n == 1} if enter else set()


def _message(cs: list[Checked], doc: Doc, ms: list[msgs.Message]) -> list[Judged]:
    """The events the reads name in one message, settled. A read two others outvoted is dissent, not a second
    event."""

    def event(c: Checked) -> tuple[str, int | None]:
        return c.cls, None if c.cls == ACCEPTANCE else c.cents

    enter = [
        g for g in _groups([c for c in cs if c.agrees], lambda c: (c.cls, c.cents, c.agrees)) if _reads(g) >= VOTES
    ]
    stops = [g for g in _groups([c for c in cs if c.stop], lambda c: c.stop) if _reads(g) >= VOTES]
    out = [_entered(g, doc, ms[g[0].named.message]) for g in enter]
    out += [_stopped(g[0].stop, g, doc) for g in stops]
    if stops:
        return out
    settled, outvoted = {event(g[0]) for g in enter}, _dissent(cs, enter)
    left = _groups([c for c in cs if event(c) not in settled and c.read not in outvoted], event)
    return out + [_unsettled(g, doc) for g in left]


def judge(doc: Doc, reads: Sequence[Sequence[Named]], firm: Firm) -> list[Judged]:
    """Every event the three reads name in ``doc``, in message order."""
    return judge_messages(doc, msgs.split(doc.text, doc.ext), reads, firm)


def judge_messages(doc: Doc, ms: list[msgs.Message], reads: Sequence[Sequence[Named]], firm: Firm) -> list[Judged]:
    """``judge`` on the document's messages as already split."""
    cs = [check(r, n, doc, ms, firm) for r, read in enumerate(reads) for n in read]
    by_message = sorted(_groups(cs, lambda c: c.named.message), key=lambda g: g[0].named.message)
    return [j for g in by_message for j in _message(g, doc, ms)]


# ---- onto a tab --------------------------------------------------------------------------


@dataclass
class Batch:
    """A matter's documents judged, oldest saved first."""

    judged: list[tuple[Doc, Judged]] = field(default_factory=list)

    def on(self, tab: dict[str, Any], keep: Any = None) -> tuple[place.Plan, list[Outcome]]:
        """Each event (those ``keep`` takes) against one plan of the tab: two files of one event make one
        row, from the oldest file."""
        plan = place.Plan(tab)
        out = []
        for doc, j in self.judged:
            if keep is not None and not keep(j):
                continue
            if j.enter:
                put = place.acceptance if j.outcome.kind == ACCEPTANCE else place.figure
                put(plan, doc, j.outcome, j.says_998, j.several)
            out.append(j.outcome)
        return plan, out


def judge_batch(docs: Sequence[Doc], reads: Mapping[str, Sequence[Sequence[Named]]], firm: Firm) -> Batch:
    ordered = sorted(docs, key=lambda d: (d.saved or "", d.file_id))
    return Batch([(doc, j) for doc in ordered for j in judge(doc, reads.get(doc.file_id, ()), firm)])


def decide_batch(
    docs: Sequence[Doc], reads: Mapping[str, Sequence[Sequence[Named]]], tab: dict[str, Any], firm: Firm
) -> tuple[place.Plan, list[Outcome]]:
    """A matter with one tab, decided whole."""
    return judge_batch(docs, reads, firm).on(tab)


def still_planned(status: str, open_holds: int, retries: int) -> bool:
    """A matter is still watched while it is Open, or while it has an open
    hold or a retry counting: leaving Open never drops an event in flight."""
    return str(status or "").strip().lower() == "open" or open_holds > 0 or retries > 0


__all__ = [
    "ACCEPTANCE", "NOT_EVENTS", "STOPS", "Batch", "Checked", "Doc", "Firm", "Judged", "Named", "Outcome",
    "check", "decide_batch", "is_998", "judge", "judge_batch", "named_from_json", "sentence_cents", "squash",
    "still_planned",
]  # fmt: skip
