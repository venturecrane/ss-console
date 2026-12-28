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
    * the amount in the words the read quotes for it, and those words in the making message or a letter it
      encloses (2026-12-28: an acceptance stated its figure two sentences on, as the policy limit); where the
      read says no figure is stated, none in the making sentence, and no attachment or page of the document
      that could not be read;
    * the message's own date, from the words the read quotes for it, which print one date; an email's must be
      its header's. The first date printed on a page is never taken for it (2026-12-28: it was the loss's);
    * the kind on the side that made it: our demand from us to the paying side, their offer or acceptance
      from the paying side to us or our client;
    * no contradiction with an email's own header: an address in the firm's domain is the firm;
    * for our own figure, that it was SENT: the event is the sending. The reads name the email that carries
      it (its header may not show another sender, or only the firm receiving it) or quote the page of
      service, fax or delivery that prints one date, and the row's date is the day it was sent, not the
      day the letter prints.

    AN EVENT IS STOPPED on two reads that agree on the one answer that stops it (``STOPS``): an unsent
    draft, a demand of ours that nothing shows was sent (2026-12-28: 15 of 26 documents held in two weeks
    were the firm's own letters saved by themselves; the sending email enters it when it is saved), a
    message between other people (the firm's letter to a lienholder reciting an offer), an event about
    another matter, one no read can tie to this matter, an acceptance that is refused or conditional, one
    said to state no figure beside an attachment no one can read, an email and its enclosed letter the reads
    made two events of (``_enclosed``), unless they are plainly one (``_joined``): a row from either could
    leave out what the other states.
    Stopping writes nothing, so it needs no more than that.

    Anything else is unsettled: read again on the next runs, never entered (``enter_outcomes``).

The kind is the one two reads agree on: code takes none from a word pattern or from the rows on the tab.
Placement on the tab is ``place``. This runs on the seat, on the bytes the
seat itself fetched again; the workspace's record carries only what the readers answered.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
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
ENCLOSED = "enclosed"
NOT_EVENTS = frozenset({DRAFT, ELSEWHERE, OURS_ACCEPTS, UNSENT})
STOPS = {
    DRAFT: "the message is a draft that was not sent",
    ELSEWHERE: "the message is not between the firm and the paying side",
    OURS_ACCEPTS: "the firm accepted the other side's figure; that is not a row",
    UNSENT: "nothing shows the firm's figure was sent",
    nm.ANOTHER: "the document is about another matter",
    nm.UNSURE: "the document does not show which matter it is about",
    "not_accepted": "the acceptance is refused or has a condition",
    ENCLOSED: "the email and the letter it encloses were each read as an event of their own",
    "unread_attachment": "an attachment or page has no readable text, so whether a figure is stated is not known",
}

_SHORT = re.compile(r"(?i)(?<![\w.])\$?\s?(\d{1,4}(?:\.\d{1,3})?)\s?(k|thousand|m|mil|million)\b")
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
    #: A page of it, or of an attachment, is a scan no kept transcription gives the words of.
    unread: bool = False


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
    and to (and an email's date) as the readers are shown them."""
    want = squash(words)
    if len(want) < MIN_WORDS:
        return False
    texts = doc.transcriptions or (doc.text,)
    shown = (m.sender, m.to, m.sent or "")
    return any(want in squash(s) for s in shown) or all(want in squash(t) for t in texts)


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


#: "5 October 2026", "this 5th day of October, 2026", and "10-05-2026": forms ``checks.dates`` does not read.
_DAY_FIRST = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?(?: day)?(?: of)? ([A-Za-z]{3,9})\.?,? (\d{4})\b")
_DASHED = re.compile(r"\b(\d{1,2})[-.](\d{1,2})[-.](\d{4}|\d\d)\b")


def _dates(words: str) -> set[str]:
    words = _DAY_FIRST.sub(r"\2 \1, \3", _DASHED.sub(r"\1/\2/\3", words))
    return {d.isoformat() for d in checks.dates(words)}


def quoted_date(words: str) -> str | None:
    """The one date the quoted words print, as ISO; None when they print none, or more than one."""
    found = _dates(words)
    return next(iter(found)) if len(found) == 1 else None if found else msgs.parse_date(words)


def _own_date(n: Named, doc: Doc, ms: list[msgs.Message]) -> tuple[str | None, str]:
    """(the making message's own date, "") from the words the read quotes for it, or (None, why not). A letter
    said to print none has the date of the email that encloses it."""
    m = ms[n.message] if 0 <= n.message < len(ms) else msgs.Message(n.message, "", "", "", None, "")
    if not n.dated.strip():
        if m.form == msgs.ATTACHMENT and ms[0].form == msgs.EMAIL and ms[0].sent:
            return ms[0].sent, ""
        return None, "the read quotes no date of the message's own"
    date = quoted_date(n.dated) if _printed(n.dated, doc, m) else None
    if date is None:
        return None, "the words the read quotes for the message's date do not print one date in the document"
    if m.sent and date != m.sent:
        return None, "the date the read quotes is not the one in the email's own header"
    return date, ""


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
        if _dates(n.sent.words):
            date = quoted_date(n.sent.words)
            return date, "" if date else "the words the read rests the sending on print more than one date"
        return _own_date(n, doc, ms)
    m = ms[at]
    if m.is_letter:
        return None, "the read names no email that sent the firm's figure"
    if (msgs.domains(m.sender) and not firm.only(m.sender)) or firm.only(m.to) or not m.to.strip():
        return None, "the email's own header does not show the firm sending it outside the firm"
    day = _own_date(n, doc, ms)[0] if n.message != at else None
    if day and m.sent and day < m.sent and any(x.sent == day and firm.only(x.sender) and not x.is_letter for x in ms):
        return None, "the document holds an earlier email of the firm's on the letter's own day"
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


def _amount_wrong(n: Named, cents: int | None, doc: Doc, ms: list[msgs.Message]) -> str:
    """Why the read's amount, or its saying there is none, does not hold; "" when it does."""
    if n.kind != ACCEPTANCE and n.figure != nm.STATED:  # for the limits, the sentence may state another sum
        stated = n.figure == nm.NO_FIGURE and sentence_cents(n.sentence)
        return "the read says no figure is stated; the quoted sentence states one" if stated else ""
    if cents is None:
        return "" if n.kind == ACCEPTANCE else "the read gives no amount"
    if cents not in sentence_cents(n.amount_words):
        return f"the amount {checks.fmt_cents(cents)} is not in the words the read quotes for it"
    m, said = ms[n.message], squash(n.amount_words)
    where = [m] + [x for x in ms if m.form == msgs.EMAIL and x.form == msgs.ATTACHMENT]
    held = any(said in squash(x.body) and cents in sentence_cents(x.body) for x in where)
    return "" if held and _printed(n.amount_words, doc, m) else "the words quoted for the amount are not in its message"


def _kind(n: Named, side: str) -> str:
    """The kind as two reads must agree on it: the paying side's own figure for its policy limits is a tender,
    whichever word a read gives it."""
    limits = side == "theirs" and n.figure == nm.LIMITS and n.kind in ("offer", "counter_offer")
    return "policy_limits_tender" if limits else n.kind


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
    wrong = _amount_wrong(n, cents, doc, ms)
    if wrong:
        return no(wrong)
    if not accepts:
        cents = cents if n.figure == nm.STATED else None
        if n.figure != nm.STATED and (doc.unread or any(x.unread for x in ms)):
            return Checked(r, n, cls, cents, stop="unread_attachment")
    date, why = _sending(n, doc, ms, firm) if side == "ours" else _own_date(n, doc, ms)
    if why or not date:
        return no(why or "the message shows no date of its own")
    agrees = (side, date, _kind(n, side), "" if accepts else n.figure)
    return Checked(r, n, cls, cents, agrees=agrees)


# ---- what the three reads settle ------------------------------------------------------


def _reads(cs: Sequence[Checked]) -> int:
    return len({c.read for c in cs})


def _voted(cs: Sequence[Checked], said: Any) -> Any:
    """What two of the reads say, by ``said`` of each; else None."""
    votes = Counter({v: _reads([c for c in cs if said(c) == v]) for v in {said(c) for c in cs} if v is not None})
    return next((v for v, n in votes.most_common(1) if n >= VOTES), None)


def _party(cs: Sequence[Checked], doc: Doc, m: msgs.Message) -> str:
    """The paying side's name when the document prints it and two reads give it, one longer than the other or
    not; else ""."""
    said = [c for c in cs if _printed(c.named.by, doc, m)]
    agreed = [c.named.by.strip() for c in said
              if _reads([x for x in said if place.same_party(x.named.by, c.named.by)]) >= VOTES]  # fmt: skip
    return Counter(agreed).most_common(1)[0][0] if agreed else ""


def _answers(c: Checked, doc: Doc, m: msgs.Message) -> str | None:
    """The date of our demand an acceptance prints, as one read quotes it."""
    a = c.named.answers
    printed = _printed(a.words, doc, m) and a.value in _dates(a.words)
    return a.value if printed else None


def _told(cs: Sequence[Checked], doc: Doc, ms: list[msgs.Message], settled: bool = False) -> Outcome:
    """The event as the reads that name it put it: its side, kind, amount, party and date. Not settled yet."""
    c = cs[0]
    n = c.named
    m = ms[n.message] if 0 <= n.message < len(ms) else msgs.Message(n.message, "", "", "", None, "")
    kind = Counter(x.named.kind for x in cs).most_common(1)[0][0]
    ours = kind in OUR_KINDS or (kind in EITHER and n.sender.value == nm.FIRM)
    return Outcome(
        "", doc.file_id, n.message, side="ours" if ours else "theirs", kind=kind, cents=c.cents,
        date=m.sent or _voted(cs, lambda x: _own_date(x.named, doc, ms)[0]), party=_party(cs, doc, m),
        figure=n.figure, votes=_reads(cs), settled=settled,
    )  # fmt: skip


def _entered(cs: list[Checked], doc: Doc, ms: list[msgs.Message]) -> Judged:
    n, m = cs[0].named, ms[cs[0].named.message]
    o = _told(cs, doc, ms, settled=True)
    o.side, o.date, o.kind, o.figure = cs[0].agrees or ("", None, "", "")
    if o.kind == ACCEPTANCE:
        o.answers_date = _voted(cs, lambda c: _answers(c, doc, m))
    elif o.side == "ours":
        printed = _voted(cs, lambda c: _own_date(c.named, doc, ms)[0] if c.named.dated.strip() else None)
        o.letter_date = printed if printed != o.date else None
    return Judged(o, enter=True, several=len(sentence_cents(n.sentence) | sentence_cents(n.amount_words)) > 1)


def _stopped(cs: list[Checked], doc: Doc, ms: list[msgs.Message]) -> Judged:
    o = _told(cs, doc, ms, settled=True)
    o.stop, o.reason, o.channel = cs[0].stop, STOPS[cs[0].stop], place.TRIAGE
    o.status = "not_an_event" if o.stop in NOT_EVENTS else "surfaced"
    return Judged(o)


def _unsettled(cs: list[Checked], doc: Doc, ms: list[msgs.Message]) -> Judged:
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
    o = _told(cs, doc, ms)
    o.status, o.reason, o.channel = "surfaced", why, channel
    return Judged(o)


def _groups(cs: list[Checked], key: Any) -> list[list[Checked]]:
    out: dict[Any, list[Checked]] = {}
    for c in cs:
        out.setdefault(key(c), []).append(c)
    return list(out.values())


def _event(c: Checked) -> tuple[str, int | None]:
    return c.cls, None if c.cls == ACCEPTANCE else c.cents


def _left(cs: list[Checked], enter: list[list[Checked]], stops: list[list[Checked]]) -> list[Checked]:
    """The namings two reads settled nothing about. One read two others outvoted is dissent, not a second event:
    it names one event in the message, or the event they stopped."""
    entered, stopped = {_event(g[0]) for g in enter}, {id(c) for g in stops for c in g}
    events, voters = {_event(c) for g in stops for c in g}, {c.read for g in stops for c in g}
    named = Counter(c.read for c in cs)

    def settled(c: Checked) -> bool:
        outvoted = named[c.read] == 1 or (c.read not in voters and _event(c) in events)
        return id(c) in stopped or _event(c) in entered or (bool(enter or stops) and outvoted)

    return [c for c in cs if not settled(c)]


def _message(cs: list[Checked], doc: Doc, ms: list[msgs.Message]) -> list[Judged]:
    """The events the reads name in one message, settled. A letter that accepts our demand and tenders its
    limits is one event, the acceptance."""
    enter = [
        g for g in _groups([c for c in cs if c.agrees], lambda c: (c.cls, c.cents, c.agrees)) if _reads(g) >= VOTES
    ]
    if any(g[0].cls == ACCEPTANCE for g in enter):
        cs = [c for c in cs if _kind(c.named, _side(c.named)) != "policy_limits_tender"]
        enter = [g for g in enter if g[0] in cs]
    stops = [g for g in _groups([c for c in cs if c.stop], lambda c: c.stop) if _reads(g) >= VOTES]
    out = [_entered(g, doc, ms) for g in enter] + [_stopped(g, doc, ms) for g in stops]
    return out + [_unsettled(g, doc, ms) for g in _groups(_left(cs, enter, stops), _event)]


def _joined(read: Sequence[Named], doc: Doc, ms: list[msgs.Message]) -> list[Named]:
    """One read's events, an email and the letter it encloses made one when the read names each once for a side,
    the email states no amount of its own (or the letter's), and the letter bears the email's own day: the
    letter's terms, sent by THAT email. A later email that carries the letter again is a reminder, whatever the
    read says of the letter's sending: the first day is the demand's. Any other pair is left to ``_enclosed``."""
    out = list(read)
    for side in ("ours", "theirs"):
        own = [n for n in out if _side(n) == side and n.about.value == nm.THIS and 0 <= n.message < len(ms)]
        mails = [n for n in own if not ms[n.message].is_letter]
        letters = [n for n in own if ms[n.message].form == msgs.ATTACHMENT]
        if len(mails) != 1 or len(letters) != 1 or mails[0].draft or letters[0].draft:
            continue
        mail, letter = mails[0], letters[0]
        alike = (mail.kind == ACCEPTANCE) == (letter.kind == ACCEPTANCE) and place.same_party(mail.by, letter.by)
        whole = letter.amount is not None and mail.amount in (None, letter.amount)
        day = ms[mail.message].sent
        if not (alike and whole and day and _own_date(letter, doc, ms)[0] == day):
            continue
        if side == "ours" and (mail.sent.value != nm.EMAILED or mail.sent_in != mail.message):
            continue
        one = replace(letter, sent=mail.sent, sent_in=mail.sent_in)
        out = [one if n is letter else n for n in out if n is not mail]
    return out


def _enclosed(cs: list[Checked], side: str, ms: list[msgs.Message]) -> list[Checked]:
    """The namings of an email two reads call ``side``'s event together with those of a letter it encloses that
    any read calls ``side``'s too, the letter's first; [] when the reads name only one of the two. An email
    further down the chain counts when it states no amount: one that states its own is its own event."""
    own = [c for c in cs if _side(c.named) == side and c.named.about.value == nm.THIS and not c.named.draft]
    own = [c for c in own if 0 <= c.named.message < len(ms)]
    chain = [c for c in own if not ms[c.named.message].is_letter]
    mail = [c for c in chain if ms[c.named.message].form == msgs.EMAIL or c.cents is None]
    letters = [c for c in own if ms[c.named.message].form == msgs.ATTACHMENT]
    return sorted(letters, key=lambda c: c.cents is None) + mail if letters and _reads(mail) >= VOTES else []


def judge(doc: Doc, reads: Sequence[Sequence[Named]], firm: Firm) -> list[Judged]:
    """Every event the three reads name in ``doc``, in message order."""
    return judge_messages(doc, msgs.split(doc.text, doc.ext), reads, firm)


def judge_messages(doc: Doc, ms: list[msgs.Message], reads: Sequence[Sequence[Named]], firm: Firm) -> list[Judged]:
    """``judge`` on the document's messages as already split."""
    cs = [check(r, n, doc, ms, firm) for r, read in enumerate(reads) for n in _joined(read, doc, ms)]
    held = [g for side in ("ours", "theirs") if (g := _enclosed(cs, side, ms))]
    cs = [c for c in cs if not any(c is x for g in held for x in g)]
    by_message = sorted(_groups(cs, lambda c: c.named.message), key=lambda g: g[0].named.message)
    one = [_stopped([replace(c, stop=ENCLOSED) for c in g], doc, ms) for g in held]
    return one + [j for g in by_message for j in _message(g, doc, ms)]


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
                put(plan, doc, j.outcome, j.several)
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
    "check", "decide_batch", "judge", "judge_batch", "named_from_json", "sentence_cents", "squash",
    "still_planned",
]  # fmt: skip
