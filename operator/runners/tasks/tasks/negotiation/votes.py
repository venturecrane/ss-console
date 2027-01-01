"""What the readers' lists settle about one matter. Pure: no model, no clock, no I/O.

Each reader, working alone, returns the matter's finished list: every offer, demand and acceptance once, the
tab it is for and the row it already is, and what it set aside and why. The readers say what a document
MEANS, and which papers show one event. Code never pairs, merges or guesses that; it does two things:

* IT CHECKS EACH ENTRY BY ITSELF against the papers (``_terms``, ``_day``): the quoted sentence is printed in the
  first message named and every other quote in what the entry points to, the amount is in its own words, the date words print that date and no other, an email's own
  header does not contradict the side, the tab and the row exist. A letter that says "enter this" is only
  text: an entry needs a printed amount and date, and ``VOTES`` readers.
* IT COUNTS. An event is AGREED when ``VOTES`` readers give an entry with the identical tab, side,
  offer-or-acceptance, amount (or none), date, and row (or none). A list that gives the same entry twice does
  not vote on it. One shown sent only at second hand has nothing of ours in its way as well (``_in_the_way``).

Everything else is a QUESTION for a person, and one reader is enough to raise one: an entry the others do not
give is one. Silence needs ``VOTES`` readers too, each setting the same thing aside for the same harmless reason
(``SILENT``); a figure called a mere mention is silent only when a row or an agreed event holds its amount. A
question about a mention is SMD's once per matter, side and amount (``Question.mention``).

What rests on papers saved EARLIER, none new, is neither entered nor asked about: they were judged when new. An event
needs a new document among its sources. An AGREED one without is handed on apart: when no row holds it and SMD never
heard of it, it was missed (``enter_outcomes._missed``).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from typing import Any

from . import messages as msgs, quotes
from .rows import real_date, same_amount

#: How many readers read each matter, and how many must give the identical entry. The two numbers live here
#: alone: the plan tells the workspace the first, and the record must hold that many lists.
READERS, VOTES = 2, 2
#: The instructions these answers are to (packs/law_ca/negotiation/briefs/read_v5.txt). A record made under
#: any other decides nothing.
ASKS = "v5"

ACCEPTANCE = "acceptance"
#: The proof that the firm's figure went out when no email or delivery line shows it: the other side answers it.
ANSWERED = "answered"
KINDS = {
    "ours": frozenset({"demand", "counter_offer", "998_offer_by_us"}),
    "theirs": frozenset({"offer", "counter_offer", "998_offer_to_us", "policy_limits_tender", ACCEPTANCE}),
}
#: The reasons that need no person when enough readers give the same one: the firm's own figure that
#: never went out, a letter between other people, a mere mention.
SILENT = {"draft": "unsent", "not_sent": "unsent", "not_between_sides": "others", "second_hand": "mention"}
#: The reasons that say a paper only mentions an event made elsewhere.
MENTIONS = ("second_hand", "not_on_tab")
WHY = {
    "draft": "a reader took it for a draft",
    "not_sent": "nothing shows it was sent",
    "not_between_sides": "a reader took it for a letter between other people",
    "second_hand": "it is only mentioned, not made, in the papers saved",
    "our_acceptance": "the firm accepted the other side's figure",
    "another_matter": "the document is about another matter",
    "cannot_tell_matter": "the document does not show which matter it is about",
    "conditional_acceptance": "the acceptance is partial or has a condition",
    "not_on_tab": "a paper states it was made, and the tab does not hold it with its amount",
    "changes_earlier": "it withdraws or corrects an earlier event",
    "cannot_tell": "the papers do not settle it",
}
UNSENT_VERSIONS = "the file holds different versions of the firm's demand and nothing shows which was sent"
SECOND_HAND = "only a quoted copy or an answer shows it was sent, and another figure of ours has its amount or day"
OWN_ANSWER = "a reader says the firm itself wrote the paper that is called the other side's answer"
NOT_AGREED = "the readers do not agree on it"

Source = tuple[str, int]


@dataclass(frozen=True)
class Papers:
    """What one matter's lists are held to: its documents and their messages, by file id; the ones that are new
    in this run; and its tabs in the order the readers were shown them."""

    docs: dict[str, quotes.Doc]
    messages: dict[str, list[msgs.Message]]
    new: frozenset[str]
    tabs: list[dict[str, Any]]
    firm: quotes.Firm
    #: The earlier ones that no run read as new, there only for being saved near a new one (``select.near``).
    near: frozenset[str] = frozenset()

    def at(self, s: Source) -> msgs.Message | None:
        ms = self.messages.get(s[0]) or []
        return ms[s[1]] if 0 <= s[1] < len(ms) else None

    def judged(self, fid: str) -> bool:
        """An earlier paper: a run read it when it was new."""
        return fid in self.docs and fid not in self.new and fid not in self.near


@dataclass(frozen=True)
class Entry:
    """One reader's entry held to the papers. ``figure``: (tab, side, acceptance, cents) when everything but
    its day and row holds; ``key``: that with its date and row when they hold too, else ``why`` says what fails."""

    reader: int
    said: dict[str, Any]
    cents: int | None
    figure: tuple[Any, ...] | None = None
    key: tuple[Any, ...] | None = None
    why: str = ""

    @property
    def sources(self) -> list[Source]:
        """What it rests on: the messages that show it, then the one that shows it was sent, which may be the only
        new one."""
        at = self.said["sent"] or {}
        return [*sources_of(self.said), *([(at["file"], at["message"])] if at.get("file") else [])]


@dataclass(frozen=True)
class Agreed:
    """An event enough readers gave identically: their entries, the first one's words leading."""

    entries: list[Entry]
    #: Why it is not entered as a new row, or "" (``_in_the_way``).
    barred: str = ""

    @property
    def sources(self) -> list[Source]:
        return list(dict.fromkeys(s for e in self.entries for s in e.sources))


@dataclass
class Question:
    """Something a person must look at: never entered. ``firm``: enough readers give the same figure of the
    other side's for the same tab, so the firm is told that it was not entered."""

    why: list[str]
    sources: list[Source]
    cents: int | None
    said: dict[str, Any] = field(default_factory=dict)
    tab: Any = None
    firm: bool = False
    #: The day enough readers give it, else "".
    date: str = ""
    #: Every day a reader gives it.
    days: frozenset[str] = frozenset()
    #: A reader set it aside; no reader entered it.
    aside: bool = False
    #: It is only mentioned: every later paper that mentions it again would ask the same.
    mention: bool = False


def sources_of(said: dict[str, Any]) -> list[Source]:
    return [(str(s["file"]), int(s["message"])) for s in said["sources"]]


def cents_of(amount: float | None) -> int | None:
    return round(amount * 100) if amount is not None else None


# ---- one entry, held to the papers ------------------------------------------------------


def _printed(words: str, sources: list[Source], p: Papers, whole: bool = False) -> bool:
    """A quote is looked for in what the reader pointed to: each message named and, of an email, the letters it
    encloses; ``whole``: every message of each document named, their headers too."""
    for s in sources:
        m, doc = p.at(s), p.docs.get(s[0])
        if m is None or doc is None:
            continue
        ms = [x for x in p.messages[s[0]] if whole or x is m or (x.form == msgs.ATTACHMENT and not m.is_letter)]
        if any(quotes.in_body(words, doc, x) or (whole and quotes.in_header(words, x)) for x in ms):
            return True
    return False


def _amount_wrong(e: dict[str, Any], cents: int | None, p: Papers) -> str:
    sources = sources_of(e)
    if cents is None:
        if p.docs[sources[0][0]].unread:
            return "a page or attachment has no readable text, so whether an amount is stated is not known"
        states = e["kind"] != ACCEPTANCE and not e["limits"] and quotes.sentence_cents(e["sentence"])
        return "the reader gives no amount; the quoted sentence states one" if states else ""
    if cents <= 0 or cents not in quotes.sentence_cents(e["amount_words"]):
        return "the amount is not in the words quoted for it"
    return "" if _printed(e["amount_words"], sources, p) else "the words quoted for the amount are not in its messages"


def _contradicted(side: str, m: msgs.Message, firm: quotes.Firm) -> bool:
    """An email's own header shows the other side sent what is called the firm's, or the reverse."""
    if m.is_letter:
        return False
    return firm.only(m.sender) if side == "theirs" else firm.other(m.sender) or firm.only(m.to)


def _tab(said: Any, tabs: int) -> Any:
    """The tab as it is compared: its number, or "all". With one tab, or none, both are that one."""
    if said == "all" or type(said) is int:
        one = tabs < 2 and said in ("all", 1)
        return 1 if one else said if said == "all" or 1 <= said <= tabs else None
    return None


def _terms(e: dict[str, Any], cents: int | None, tab: Any, p: Papers) -> str:
    """What does not hold of the entry, its day and row aside; "" when all of it does."""
    sources = sources_of(e)
    m = p.at(sources[0]) if sources else None
    if m is None:
        return "the reader names no message these papers hold"
    if e["kind"] not in KINDS.get(e["side"], ()):
        return "the kind is not one the side named can make"
    doc = p.docs[sources[0][0]]
    if not quotes.in_body(e["sentence"], doc, m, quotes.MIN_QUOTE):
        return "the quoted sentence is not in the message named"
    if _contradicted(e["side"], m, p.firm):
        return "the email's own header contradicts the side"
    if not _printed(e["about_words"], sources, p, whole=True):
        return "the words that show the matter are not in its documents"
    if tab is None:
        return "the matter has no such tab"
    return _amount_wrong(e, cents, p)


def _dated(e: dict[str, Any], near: list[Source], p: Papers) -> bool:
    """The date words are printed in one of these messages, or are the date of an email's own header; for the
    other side's event, never the header of an email the firm sent: that is the day the firm passed it on."""
    for s in near:
        m = p.at(s)
        if m is None:
            continue
        if quotes.in_body(e["date_words"], p.docs[s[0]], m):
            return True
        passed_on = e["side"] == "theirs" and p.firm.only(m.sender)
        if m.sent == e["date"] and not passed_on and quotes.in_header(e["date_words"], m):
            return True
    return False


def _addressed(m: msgs.Message) -> bool:
    """The message's header says who wrote it and to whom; a letter has none. Whose a name with no address is, the
    readers say."""
    return bool(m.sender.strip() and m.to.strip())


def _unanswered(e: dict[str, Any], p: Papers) -> str:
    """Why the entry does not show the other side answering the firm's figure, or "". Its day is the one the figure's
    own message prints. An enclosed letter is its email's: that email's header shows who wrote it and when.
    A letter standing alone shows neither to code: whose it is is the readers', as for the other side's offer in one
    (``_in_the_way`` holds them to it), and its day is not checked."""
    sent, first = e["sent"], sources_of(e)[0]
    at = (sent["file"], sent["message"])
    m, made = p.at(at), p.at(first)
    by = p.at((at[0], 0)) if m is not None and m.form == msgs.ATTACHMENT else m
    if m is None or by is None or made is None or at == first:
        return "the reader names no message that answers the firm's figure"
    if not by.is_letter and (not _addressed(by) or p.firm.only(by.sender)):
        return "the reader names no message of the other side's that answers the firm's figure"
    if not quotes.in_body(sent["words"], p.docs[at[0]], m, quotes.MIN_QUOTE):
        return "the words quoted for the answer are not in that message"
    if not by.is_letter and (by.sent or "") < e["date"]:
        return "that answer is not dated on or after the firm's figure"
    printed = made.sent == e["date"] if made.sent else quotes.in_body(e["date_words"], p.docs[first[0]], made)
    return "" if printed else "the other side answered it, and it does not print that day itself"


def _unsent(e: dict[str, Any], p: Papers) -> str:
    """Why the entry does not show the firm's figure went out on its date, or ""."""
    sent = e["sent"] or {}
    if sent.get("by") == "delivery":
        shown = any(quotes.in_body(sent["words"], p.docs[s[0]], x) for s in sources_of(e) if (x := p.at(s)) is not None)
        return "" if shown and quotes.quoted_date(sent["words"]) == e["date"] else "no line quoted shows that delivery"
    m = p.at((sent["file"], sent["message"])) if sent.get("by") == "email" else None
    if m is None or m.is_letter:
        return "the reader names no email that sent the firm's figure"
    doc = p.docs[sent["file"]]
    if not (quotes.in_header(sent["words"], m) or quotes.in_body(sent["words"], doc, m)):
        return "the words quoted for the sending are not in that email"
    if not _addressed(m) or p.firm.other(m.sender) or p.firm.only(m.to):
        return "that email's header does not show the firm sending it outside the firm"
    return "" if m.sent == e["date"] else "that email was not sent on the date given"


def _day(e: dict[str, Any], p: Papers) -> str:
    """What does not hold of the entry's date; "" when it does."""
    date = real_date(e["date"])
    if date is None or quotes.quoted_date(e["date_words"]) != date:
        return "the words quoted for the date do not print that one date"
    if e["side"] == "ours" and (e["sent"] or {}).get("by") == ANSWERED:
        return _unanswered(e, p)
    sources = sources_of(e)
    first = p.at(sources[0])
    if e["side"] == "theirs" and first is not None and first.sent and first.sent != date:
        return "the date is not the one in the email's own header"
    # A letter that prints no date has the day of the email that carries it: the top one of its own file.
    near = [*sources, *((f, 0) for f, _n in sources)]
    if e["sent"] and e["sent"].get("by") == "email":
        near.append((e["sent"]["file"], e["sent"]["message"]))
    if not _dated(e, near, p):
        return "the words quoted for the date are not in its messages"
    return _unsent(e, p) if e["side"] == "ours" else ""


def _answered(e: Entry) -> bool:
    return (e.said["sent"] or {}).get("by") == ANSWERED


def _second_hand(e: Entry) -> bool:
    """Only a copy quoted in another message, or the other side's answer, shows the firm's figure went out."""
    sent = e.said["sent"] or {}
    return _answered(e) or (sent.get("by") == "email" and sent["message"] > 0)


def _states_a_figure(e: Entry) -> bool:
    """The entry, or the sentence it quotes, gives an amount or the policy limits."""
    return e.cents is not None or e.said["limits"] or bool(quotes.sentence_cents(e.said["sentence"]))


def _in_the_way(a: Agreed, entries: list[Entry], carried: set[int], firms: set[Source], p: Papers) -> str:
    """Why an event of the firm's that no reader proves first hand is not entered, or "": it may be another copy of
    one already there, so no row of its tab may have its amount or its day, and no other entry any reader gives for it
    may have its amount, or its day with a figure. An entry of that day with none gives the event no other amount and
    no other day, so it is no second copy, unless the readers agree on it (``carried``): then it is a row of its own.
    ``firms``: the messages a reader says the firm wrote, none of which is an answer to it."""
    e, own = a.entries[0], {id(x) for x in a.entries}
    if e.said["side"] != "ours" or not all(_second_hand(x) for x in a.entries):
        return ""
    if any((x.said["sent"]["file"], x.said["sent"]["message"]) in firms for x in a.entries if _answered(x)):
        return OWN_ANSWER
    tab, day = _tab(e.said["tab"], len(p.tabs)), e.said["date"]
    rows = [r for t in (p.tabs if tab == "all" else [tab_of(tab, p)]) for r in t.get("rows") or []]
    held = any(same_amount(r, "ours", e.cents) or str(r.get("demand_date") or "")[:10] == day for r in rows)
    others = [x for x in entries if id(x) not in own and x.said["side"] == "ours"]
    if tab != "all":
        others = [x for x in others if _tab(x.said["tab"], len(p.tabs)) in (tab, "all", None)]
    that_day = (x for x in others if x.said["date"] == day)
    copies = any(x.cents == e.cents for x in others) or any(id(x) in carried or _states_a_figure(x) for x in that_day)
    return SECOND_HAND if held or copies else ""


def tab_of(tab: Any, p: Papers) -> dict[str, Any]:
    """The tab an agreed entry goes on: "all" is entered once, on the first."""
    return p.tabs[0 if tab == "all" else int(tab) - 1] if p.tabs else {}


def check(reader: int, e: dict[str, Any], p: Papers) -> Entry:
    """One reader's entry held to the papers."""
    cents, tab = cents_of(e["amount"]), _tab(e["tab"], len(p.tabs))
    why = _terms(e, cents, tab, p)
    if why:
        return Entry(reader, e, cents, why=why)
    figure = (tab, e["side"], e["kind"] == ACCEPTANCE, cents)
    why = _day(e, p)
    rows = {int(r["row"]) + 1 for r in tab_of(tab, p).get("rows") or []}
    if not why and e["row"] is not None and e["row"] not in rows:
        why = "the tab has no such row"
    return Entry(reader, e, cents, figure, None if why else (*figure, e["date"], e["row"]), why)


# ---- what the lists settle ---------------------------------------------------------------


def _agreed(entries: list[Entry]) -> list[Agreed]:
    given = Counter((e.reader, e.key) for e in entries if e.key)
    once = [e for e in entries if e.key and given[(e.reader, e.key)] == 1]
    votes: dict[Any, list[Entry]] = {}
    for e in once:
        votes.setdefault(e.key, []).append(e)
    return [Agreed(es) for es in votes.values() if len(es) >= VOTES]


def _on_tab(e: Entry, p: Papers) -> bool:
    """Whether the row the entry names holds its amount."""
    rows = tab_of(e.figure[0], p).get("rows") or [] if e.figure else []
    return any(int(r["row"]) + 1 == e.said["row"] and same_amount(r, e.said["side"], e.cents) for r in rows)


def _not_entered(left: list[Entry], p: Papers) -> list[Question]:
    """One question per entry left over; the firm hears of the other side's figure enough readers give alike,
    unless as many name a row that holds it."""
    held = Counter(key for _r, key in {(e.reader, (e.figure, e.said["row"])) for e in left if _on_tab(e, p)})
    by = {(e.reader, e.figure, day) for e in left if e.figure for day in ("", e.said["date"])}
    readers: Counter[Any] = Counter((figure, day) for _r, figure, day in by)
    out = []
    for e in left:
        there = held[(e.figure, e.said["row"])] >= VOTES
        firm = e.said["side"] == "theirs" and readers[(e.figure, "")] >= VOTES and not there
        day = e.said["date"] if readers[(e.figure, e.said["date"])] >= VOTES else ""
        tab = e.figure[0] if e.figure else None
        days = frozenset({day} if day else (x.said["date"] for x in left if e.figure and x.figure == e.figure))
        out.append(Question([e.why or NOT_AGREED], e.sources, e.cents, e.said, tab, firm, day, days))
    return out


def _known(cents: int, agreed: list[Agreed], p: Papers) -> bool:
    """An agreed event, or a row of the matter's tabs, holds this amount, on either side: a set-aside says who wrote
    the paper, not whose figure it mentions."""
    rows = (r for t in p.tabs for r in t.get("rows") or [])
    return any(a.entries[0].cents == cents for a in agreed) or any(
        same_amount(r, side, cents) for r in rows for side in KINDS
    )


def _harmless(a: dict[str, Any], asides: list[tuple[int, dict[str, Any]]], agreed: list[Agreed], p: Papers) -> bool:
    """Whether one set-aside needs no person: enough readers give its reason for its message and amount, whatever
    else they set aside there."""
    reason, cents, sources = SILENT.get(a["why"]), cents_of(a["amount"]), set(sources_of(a))
    if reason is None:
        return False
    if cents is not None and any(x.entries[0].cents == cents and sources & set(x.sources) for x in agreed):
        return True  # another copy of an event that is settled
    # A figure someone other than the firm wrote is silent only as a letter between other people.
    if not (a["from_firm"] or cents is None or reason == "others"):
        return False
    if reason == "mention" and cents is not None and not _known(cents, agreed, p):
        return False
    alike = {r for r, b in asides if (SILENT.get(b["why"]), cents_of(b["amount"])) == (reason, cents)
             and sources & set(sources_of(b))}  # fmt: skip
    return len(alike) >= VOTES


def _set_aside(asides: list[tuple[int, dict[str, Any]]], agreed: list[Agreed], p: Papers) -> list[Question]:
    out = []
    for _r, a in asides:
        if not _harmless(a, asides, agreed, p):
            why = WHY.get(a["why"], WHY["cannot_tell"])
            if a["why"] == "not_on_tab" and a["row"] is not None:
                why += f"; it would complete row {a['row']}"
            said = {"side": "ours" if a["from_firm"] else "theirs", "kind": "", "payer": "", "sources": a["sources"]}
            mention = a["why"] in MENTIONS and a["amount"] is not None
            out.append(Question([why], sources_of(a), cents_of(a["amount"]), said, aside=True, mention=mention))
    unsent = [a for _r, a in asides if SILENT.get(a["why"]) == "unsent" and a["from_firm"] and a["amount"] is not None]
    if len({a["amount"] for a in unsent}) > 1:
        sources = list(dict.fromkeys(s for a in unsent for s in sources_of(a)))
        said = {"side": "ours", "kind": "demand", "payer": "", "sources": []}
        out.append(Question([UNSENT_VERSIONS], sources, None, said, aside=True))
    return out


def _fresh(sources: list[Source], p: Papers) -> bool:
    """Whether any of them is a document new in this run (none named, or one no paper is, is told as new)."""
    return not sources or any(f in p.new or f not in p.docs for f, _n in sources)


def _alike(a: Question, b: Question) -> bool:
    """One amount in one message, or in none that is named, or only mentioned in each; two tabs the firm hears of
    are told apart."""
    apart = a.firm and b.firm and a.tab != b.tab
    at = bool(set(a.sources) & set(b.sources)) or not (a.sources or b.sources)
    at = at or (a.mention and b.mention and a.said["side"] == b.said["side"])
    return a.cents == b.cents and at and not apart


def _once(questions: list[Question], p: Papers) -> list[Question]:
    """The questions that rest on something new, those about one amount in one message told as one."""
    out: list[Question] = []
    for q in questions:
        if not _fresh(q.sources, p):
            continue
        same = next((x for x in out if _alike(x, q)), None)
        if same is None:
            out.append(q)
            continue
        same.why += [w for w in q.why if w not in same.why]
        same.mention, same.aside = same.mention and q.mention, same.aside and q.aside
        same.sources = list(dict.fromkeys([*same.sources, *q.sources]))
        if q.firm and not same.firm:
            same.firm, same.said, same.tab, same.date, same.days = True, q.said, q.tab, q.date, q.days
    return out


def settle(reads: list[dict[str, Any]], p: Papers) -> tuple[list[Agreed], list[Agreed], list[Question]]:
    """(the events the readers agree on, those of earlier papers alone, each oldest first; the questions for a
    person), from each reader's ``{"events", "set_aside"}`` for one matter. An event of earlier papers alone still
    settles a set-aside copy of it, and is never entered."""
    entries = [check(r, e, p) for r, one in enumerate(reads) for e in one["events"]]
    asides = [(r, a) for r, one in enumerate(reads) for a in one["set_aside"]]
    agreed = _agreed(entries)
    carried = {id(e) for a in agreed for e in a.entries}
    left = [e for e in entries if id(e) not in carried]
    questions = [*_not_entered(left, p), *_set_aside(asides, agreed, p)]
    said = [e.said for e in entries if e.said["side"] == "ours"] + [a for _r, a in asides if a["from_firm"]]
    firms = {s for x in said for s in sources_of(x)[:1]}
    agreed = [replace(a, barred=_in_the_way(a, entries, carried, firms, p)) for a in agreed]
    arrived, earlier = [], []
    for a in sorted(agreed, key=lambda a: a.entries[0].said["date"]):
        (arrived if any(f in p.new for f, _n in a.sources) else earlier).append(a)
    return arrived, earlier, _once(questions, p)


__all__ = [
    "ACCEPTANCE",
    "ASKS",
    "READERS",
    "VOTES",
    "Agreed",
    "Papers",
    "Question",
    "cents_of",
    "settle",
    "tab_of",
]
