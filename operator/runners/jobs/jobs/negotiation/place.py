"""Where an event code admitted (``decide``) goes on the Negotiation Details
tab, and the carrier acceptance's row. Pure. (The firm's email for an acceptance
is ``notice.py``'s, one copy.)

The tab's approved shape and its safeguards are ``rows.py``'s, reused, not
restated: the firm's own tab is never written (``TabPlan.kept``); a row
already on the tab is never added to, and an offer pairs only into a demand
row this run created; ten rows is the tab's limit.

* THE KIND IS THE READERS' (``decide``: two agree on it). Code reads none from
  a word in the message or from what the tab holds (2026-12-28: "rejects your
  998 offer, offers $15,000" went in as a 998 offer, and a first demand to a
  second carrier as a counter).
* ALREADY THERE (``seen``, the one rule): the same paying party, the same
  amount (or neither states one) and the same date; a row of our own that was
  on the tab and names no payer is it by amount and date. Another party's figure is
  another event and is entered. Anything between is surfaced, never taken for
  the row in silence, and no row is overwritten: a party or date not known, the
  same day and amount under another name (one insurer goes by two names), the
  same day where one of the two states no figure, and the same party's same
  amount, limits or acceptance on a new date. The other side's figure goes to
  the firm (the 10-09 rule); our own, an acceptance and an event with no figure
  to SMD, who can see whether it was only said or sent again. So does the other
  side's figure when only a payer or a date no one can state keeps it from being
  the row: the firm was most likely told of it when that row was entered.
* A ROW SAYS WHOSE IT IS: "Our demand to X", "X offer", so the rule can be
  asked of it on a later run.
* A CARRIER'S ACCEPTANCE of our demand: its own row, offer date the
  acceptance's date, its amount only when the making message prints it. Its
  note names the demand it answers only when the letter prints that demand's
  date, or the tab holds one demand and no other. A demand that is not on the
  tab stops nothing: the firm's email says so (``Outcome.demand_on_tab``).
* NO FIGURE STATED. A demand, offer or tender for the policy limits, or one
  that states no figure, goes in with its date only, on a row of its own, and
  its note says what it was, to whom, and that no figure is stated. A figure
  is never filled in from anywhere else.
* OUR LETTER'S OWN DATE. Our figure is dated the day it was sent; when the
  letter prints another day the note says so ("letter dated 9/1/26"), and a
  row holding that letter by either date is it, so the letter sent again
  makes no second row.
* AN ACCEPTANCE ROW IS NOT AN OFFER ROW. Each is looked for among its own
  kind only, so a date they share never makes one stand for the other.
"""

from __future__ import annotations

import dataclasses
import re
from dataclasses import dataclass, field
from typing import Any

from smokeball_connector.layout_sections import ROWS, norm

from . import named as nm, plaintiff as plaintiff_mod
from .rows import (
    NOTE_MAX,
    OURS,
    THEIRS,
    TabPlan,
    answers_phrase,
    amount_text,
    mdy,
    party,
    real_date,
    source_phrase,
)
from .summary import who_of

FIRM_EMAIL, TRIAGE = "firm_email", "triage"
#: What a note calls a paying side no two reads name.
NOBODY = "Other side"
_NOTE_FILE = re.compile(r"'([^']+)' (?:letter|email)")
_ACCEPTANCE_NOTE = re.compile(r"(?i)\bacceptance\b")
#: Whose event a row's own note says it is, where ``summary.who_of`` does not read it.
_WHOSE = re.compile(
    r"^(?:Joint, all plaintiffs\. )?(?:Our (?:demand|counter|998 offer) to (.+?)(?: for the policy limits)?"
    r"(?:, no figure stated|, letter dated|, per ')|(.+?) acceptance;)"
)


@dataclass
class Outcome:
    """What code decided for one event. ``status``: ``enter`` (``row`` and
    ``fields`` to write), ``already_present`` (nothing), ``not_an_event``
    (nothing), ``surfaced`` (never entered: ``channel`` ``firm_email`` is the
    existing "not entered, please check the letter" email, ``triage`` SMD
    alone). ``stop``: the answer two reads stopped it on (``decide.STOPS``)."""

    status: str
    file_id: str
    message: int
    reason: str = ""
    channel: str = ""
    side: str = ""
    kind: str = ""
    cents: int | None = None
    date: str | None = None
    row: int | None = None
    fields: dict[str, Any] = field(default_factory=dict)
    votes: int = 0
    party: str = ""
    answers_date: str | None = None
    figure: str = ""
    stop: str = ""
    demand_on_tab: bool = True
    #: Our own letter's printed date, when it was sent on another day (``date`` is the sending's).
    letter_date: str | None = None
    #: Two reads settled it: reading the document again would change nothing.
    settled: bool = False

    def to_json(self) -> dict[str, Any]:
        """The outcome as JSON values, for a record or a dry-run display."""
        return dataclasses.asdict(self)


def _letter_dated(date: str) -> str:
    return f"letter dated {mdy(date)}"


class Plan(TabPlan):
    """One plaintiff's tab as it stands, plus the rows this run has planned,
    with the planned rows' notes kept for the checks that read them."""

    def __init__(self, tab: dict[str, Any]) -> None:
        super().__init__(tab)
        self.notes: dict[int, str] = {n: str(r.get("note") or "") for n, r in self.rows.items()}
        #: (row, side) -> the party of an event this run placed there; a row's own note says it for the rest.
        self.parties: dict[tuple[int, str], str] = {}

    def add(self, row: int, fields: dict[str, Any]) -> int:
        if "note" in fields:
            self.notes.setdefault(row, str(fields["note"]))
        return super().add(row, fields)

    def note(self, row: int) -> str:
        return self.notes.get(row, "")

    def noted(self, row: int) -> dict[str, Any]:
        return {**self.rows[row], "note": self.note(row)}

    def kinds(self, acceptances: bool) -> dict[int, dict[str, Any]]:
        """The rows that are a carrier's acceptance by their own note (a file's name aside), or the rest."""
        return {
            n: r
            for n, r in self.rows.items()
            if bool(_ACCEPTANCE_NOTE.search(_NOTE_FILE.sub("", self.note(n)))) is acceptances
        }

    def ours_of(self, date: str) -> list[int]:
        """The rows holding a demand of ours dated ``date``, or sent as a letter of that date."""
        letter = re.compile(re.escape(_letter_dated(date)) + r"(?!\d)")
        return [
            n
            for n, r in sorted(self.rows.items())
            if real_date(str(r.get("demand_date") or "")[:10]) == date or letter.search(self.note(n))
        ]

    def party(self, row: int, side: str) -> str:
        """The paying side's name on row ``row``'s event of ``side``; "" when nothing says it. A demand's note
        names the one it was made to, which is who made an offer on that row too (``figure`` pairs no other)."""
        if (row, side) in self.parties:
            return self.parties[(row, side)]
        found = _WHOSE.search(self.note(row))
        who = next((g for g in found.groups() if g), "") if found else who_of(self.note(row))
        return "" if who == NOBODY else who


def _surface(o: Outcome, reason: str, channel: str, row: int | None = None) -> Outcome:
    o.status, o.reason, o.channel = "surfaced", reason, channel
    if row is not None:
        o.row = row
    return o


def _clip(txt: str) -> str:
    return txt if len(txt) <= NOTE_MAX else txt[: NOTE_MAX - 4].rsplit(" ", 1)[0] + "..."


def _label(o: Outcome) -> str:
    """What the row is and whose; a row with no figure says so, and that it is for the limits when it is."""
    ours = o.side == "ours"
    to = f" to {party(o.party)}" if ours and o.party else ""
    lab = f"{OURS[o.kind]}{to}" if ours else f"{party(o.party) or NOBODY} {THEIRS[o.kind]}"
    letter = f", {_letter_dated(o.letter_date)}" if ours and o.letter_date else ""
    if o.cents is not None:
        return lab + letter
    limits = " for the policy limits" if o.figure == nm.LIMITS and o.kind != "policy_limits_tender" else ""
    return f"{lab}{limits}, no figure stated{letter}"


def _amount_and_date(prefix: str, o: Outcome) -> dict[str, Any]:
    amount = {f"{prefix}_amount": amount_text(o.cents / 100)} if o.cents is not None else {}
    return {**amount, f"{prefix}_date": o.date}


def _recited(plan: Plan, ours: bool, cents: int) -> int | None:
    """The row holding this figure as the OTHER side's, or None."""
    other = "offer_amount" if ours else "demand_amount"
    want = norm(other, amount_text(cents / 100))
    return next((n for n, r in sorted(plan.rows.items()) if norm(other, r.get(other)) == want), None)


def same_party(a: str, b: str) -> bool:
    """One name written shorter or longer than the other is the same party."""
    x, y = (set(plaintiff_mod.words(party(s))) for s in (a, b))
    return bool(x and y) and (x <= y or y <= x)


def _dates_of(plan: Plan, o: Outcome, n: int, prefix: str) -> bool:
    """Whether row ``n`` holds an event of ``o``'s day, or our letter by its own date."""
    if o.side == "ours":
        return any(n in plan.ours_of(d) for d in (o.date, o.letter_date) if d)
    return real_date(str(plan.rows[n].get(f"{prefix}_date") or "")[:10]) == o.date


def seen(plan: Plan, o: Outcome) -> tuple[int, str, str] | None:
    """The one rule for "already there" (the module docstring): (the row, "", "") when the tab, with this run's
    rows, holds this event; (a row, why, who is told) when no one can tell whether it does; None when it does not."""
    acceptance, prefix = o.kind == "acceptance", "demand" if o.side == "ours" else "offer"
    amount = f"{prefix}_amount"
    want = norm(amount, amount_text(o.cents / 100)) if o.cents is not None else None
    firms = FIRM_EMAIL if o.side == "theirs" and want and not acceptance else TRIAGE
    unclear: list[tuple[int, int, str, str]] = []
    for n, r in sorted(plan.kinds(acceptance).items()):
        if r.get(amount) in (None, "") and not r.get(f"{prefix}_date"):
            continue
        held, who = norm(amount, r.get(amount)) or None, plan.party(n, o.side)
        named = bool(who and o.party)
        same, day = named and same_party(who, o.party), bool(o.date) and _dates_of(plan, o, n, prefix)
        # A row from before the notes named the payer: our own figure, on its day, is that row.
        unnamed = o.side == "ours" and bool(want) and not who and n in plan.existing
        if (same or unnamed) and day and held == want:
            return n, "", ""
        if named and not same and held and want and not (day and held == want):
            continue  # another party's figure
        if day and (held == want or acceptance or not (held and want)):
            likely = held == want and not named
            why = f"row {n + 1} holds one of the same day, and whether it is this one cannot be told"
            unclear.append((0 if likely else 1, n, why, TRIAGE if likely else firms))
        elif (same or not named) and (held == want or (acceptance and not (held and want))):
            what = "the same amount" if want else "the same event"
            if o.date:
                unclear.append((2, n, f"{what} is already on row {n + 1} with a different date", firms))
            else:
                unclear.append((0, n, f"{what} is already on row {n + 1}, and this one's date is not known", TRIAGE))
    return min(unclear)[1:] if unclear else None


def _seen(plan: Plan, o: Outcome) -> Outcome | None:
    """``o`` as ``seen`` ends it, or None when it is to be entered."""
    found = seen(plan, o)
    if found is None:
        return None
    n, why, channel = found
    if not why:
        o.status, o.row = "already_present", n
        return o
    return _surface(o, why, channel, n)


def figure(plan: Plan, doc: Any, o: Outcome, several: bool) -> Outcome:
    """Place a demand, offer, counter or 998 that passed code's checks.
    ``several``: the quoted sentence states more than one figure."""
    ours = o.side == "ours"
    channel = TRIAGE if ours else FIRM_EMAIL
    if not plan.kept:
        return _surface(o, "this file's Negotiation Details are kept by the firm", channel)
    if several and o.cents is not None:
        n = _recited(plan, ours, o.cents)
        if n is not None:
            why = f"the sentence recites row {n + 1}'s figure of the other side, not a new one"
            return _surface(o, why, TRIAGE, n)
    prefix = "demand" if ours else "offer"
    there = _seen(plan, o)
    if there is not None:
        return there
    fields = _amount_and_date(prefix, o)
    answers = None
    row = plan.next_row()
    if not ours:
        open_row = plan.open_demand_row(o.date)
        if open_row is not None:
            asked = same_party(plan.party(open_row, "ours"), o.party)
            if asked and open_row not in plan.existing and o.cents is not None:
                row = open_row
            else:
                answers = plan.noted(open_row)
    if row >= ROWS:
        return _surface(o, "the tab's ten rows are full", channel)
    if row not in plan.rows:
        src = source_phrase({"name": doc.name, "ext": doc.ext})
        lab = _label(o)
        fields["note"] = _clip(f"{lab}; {answers_phrase(answers)}; from {src}" if answers else f"{lab}, per {src}")
    return _enter(plan, o, row, fields)


def _enter(plan: Plan, o: Outcome, row: int, fields: dict[str, Any]) -> Outcome:
    plan.add(row, fields)
    plan.parties[(row, o.side)] = o.party
    o.status, o.row, o.fields = "enter", row, fields
    return o


def _answered(plan: Plan, o: Outcome) -> tuple[int | None, bool]:
    """(the row of our demand the acceptance answers when the documents say which, whether it may be on the
    tab): the one of the date the letter prints, or the only demand the tab holds by the acceptance's day. One
    of another amount than the acceptance prints is not it."""
    ours = [n for n, r in sorted(plan.rows.items())
            if (r.get("demand_amount") not in (None, "") or r.get("demand_date"))
            and (real_date(str(r.get("demand_date") or "")[:10]) or "") <= str(o.date)]  # fmt: skip
    found = plan.ours_of(o.answers_date) if o.answers_date else ours
    if o.cents is not None:
        want = norm("demand_amount", amount_text(o.cents / 100))
        found = [n for n in found if norm("demand_amount", plan.rows[n].get("demand_amount")) in (None, want)]
    named = found if o.answers_date else ours
    return (found[0] if len(named) == 1 and found else None), bool(found)


def acceptance(plan: Plan, doc: Any, o: Outcome, _several: bool = False) -> Outcome:
    """Place a carrier's acceptance of our demand on its own row (``figure``'s arguments)."""
    if not plan.kept:
        return _surface(o, "this file's Negotiation Details are kept by the firm", FIRM_EMAIL)
    demand, o.demand_on_tab = _answered(plan, o)
    there = _seen(plan, o)
    if there is not None:
        return there
    fields = _amount_and_date("offer", o)
    row = plan.next_row()
    if row >= ROWS:
        return _surface(o, "the tab's ten rows are full", FIRM_EMAIL)
    src = source_phrase({"name": doc.name, "ext": doc.ext})
    if demand is not None:
        answers = answers_phrase(plan.noted(demand))
        o.answers_date = real_date(str(plan.rows[demand].get("demand_date") or "")[:10])
    else:
        answers = f"accepts our demand of {mdy(o.answers_date)}" if o.answers_date else "accepts our demand"
    fields["note"] = _clip(f"{party(o.party) or NOBODY} acceptance; {answers}; from {src}")
    return _enter(plan, o, row, fields)


__all__ = [
    "FIRM_EMAIL",
    "TRIAGE",
    "Outcome",
    "Plan",
    "acceptance",
    "figure",
    "same_party",
    "seen",
]
