"""Where an event code admitted (``decide``) goes on the Negotiation Details
tab, and the carrier acceptance's row. Pure. (The firm's email for an acceptance
is ``notice.py``'s, one copy.)

The tab's approved shape and its safeguards are ``rows.py``'s, reused, not
restated: the firm's own tab is never written (``TabPlan.kept``); a row
already on the tab is never added to, and an offer pairs only into a demand
row this run created; a duplicate is decided with the connector's own
``match_existing`` before anything is sent; a date-only row is the same offer
(``rows.date_only_row``); ten rows is the tab's limit.

What is new (2026-12-07, the measured misses):

* THE KIND IS CODE'S (``kind_of``): 998 when the making message says so; the
  firm's figure is a counter when the tab holds the other side's figure dated
  earlier; the other side's is a counter-offer when it holds ours dated
  earlier AND its own earlier figure (its first offer after our demand is an
  offer, as the firm writes it); else a demand or an offer.
* THE SAME AMOUNT ON A NEW DATE. The other side's stays the 10-09 rule: not
  entered, the firm asked to check the letter. The firm's own is a new row
  when the existing row's note names a different file; the same file, or a
  note that names none, is surfaced.
* A CARRIER'S ACCEPTANCE of our demand (3 of the 10): its own row, offer date
  the acceptance's date, its amount only when the making message prints it,
  and a note naming the demand it answers: the tab's row of the date the
  letter prints, or, when it prints none, the tab's latest on or before it.
  A demand that is not on the tab (2026-12-28: a real acceptance was left off
  because ours, for the policy limits, had been) stops nothing: the note gives
  the date the letter prints or none, and the firm's email says the demand is
  not on the tab (``Outcome.demand_on_tab``).
* NO FIGURE STATED. A demand, offer or tender for the policy limits, or one
  that states no figure, goes in with its date only, on a row of its own, and
  its note says what it was and that no figure is stated. A figure is never
  filled in from anywhere else. The same day's figure is that event
  (``rows.date_only_row``, and the connector's match the other way round).
* OUR LETTER'S OWN DATE. Our figure is dated the day it was sent; when the
  letter prints another day the note says so ("letter dated 9/1/26"), and a
  row already holding that letter by either date is it, so an earlier entry
  by the letter's date, or the letter sent again, makes no second row.
* AN ACCEPTANCE ROW IS NOT AN OFFER ROW. Each is looked for among its own
  kind only, so a date they share never makes one stand for the other.
"""

from __future__ import annotations

import dataclasses
import re
from dataclasses import dataclass, field
from typing import Any

from smokeball_connector.layout_sections import ROWS, match_existing, norm

from . import named as nm
from .rows import (
    NOTE_MAX,
    OURS,
    THEIRS,
    TabPlan,
    answers_phrase,
    date_only_row,
    amount_text,
    mdy,
    party,
    real_date,
    source_phrase,
)

FIRM_EMAIL, TRIAGE = "firm_email", "triage"
_NOTE_FILE = re.compile(r"'([^']+)' (?:letter|email)")
_ACCEPTANCE_NOTE = re.compile(r"(?i)\bacceptance\b")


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

    @property
    def settled(self) -> bool:
        """Two reads settled it: reading the document again would change nothing."""
        return bool(self.side or self.stop)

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

    def dated(self, prefix: str, before: str) -> list[int]:
        """Rows holding a ``prefix`` (demand or offer) date before ``before``;
        an acceptance row is not an offer."""
        out = []
        for n, r in sorted((self.kinds(False) if prefix == "offer" else self.rows).items()):
            d = real_date(str(r.get(f"{prefix}_date") or "")[:10])
            if d and d < before:
                out.append(n)
        return out


def kind_of(plan: Plan, ours: bool, date: str, says_998: bool) -> str:
    if says_998:
        return "998_offer_by_us" if ours else "998_offer_to_us"
    if ours:
        return "counter_offer" if plan.dated("offer", date) else "demand"
    return "counter_offer" if plan.dated("demand", date) and plan.dated("offer", date) else "offer"


def _surface(o: Outcome, reason: str, channel: str, row: int | None = None) -> Outcome:
    o.status, o.reason, o.channel = "surfaced", reason, channel
    if row is not None:
        o.row = row
    return o


def _clip(txt: str) -> str:
    return txt if len(txt) <= NOTE_MAX else txt[: NOTE_MAX - 4].rsplit(" ", 1)[0] + "..."


def _label(o: Outcome) -> str:
    """What the row is; a row with no figure says so, and that it is for the limits when it is."""
    ours = o.side == "ours"
    lab = OURS[o.kind] if ours else f"{party(o.party) or 'Other side'} {THEIRS[o.kind]}"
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


def _new_file(plan: Plan, row: int, doc: Any) -> bool:
    """Whether row ``row``'s note names a file, and it is not ``doc``."""
    m = _NOTE_FILE.search(plan.note(row))
    return m is not None and f"'{m.group(1)}'" not in source_phrase({"name": doc.name, "ext": doc.ext})


def _seen(plan: Plan, o: Outcome, fields: dict[str, Any], doc: Any) -> Outcome | None:
    """The outcome when the tab already holds this figure, else None."""
    ours, rows = o.side == "ours", plan.kinds(False)
    seen = match_existing(fields, rows)
    if seen and seen[0] == "already_present":
        o.status, o.row = "already_present", seen[1]
        return o
    if seen:
        n = seen[1]
        if not ours:
            return _surface(o, f"the same amount is already on row {n + 1} with a different date", FIRM_EMAIL, n)
        if not _new_file(plan, n, doc):
            why = f"our same amount is already on row {n + 1}, from this file or a file its note does not name"
            return _surface(o, why, TRIAGE, n)
    dated = date_only_row(fields, rows)
    if dated is not None:
        o.status, o.row = "already_present", dated
        return o
    return None


def _same_letter(plan: Plan, o: Outcome) -> int | None:
    """The row that already holds our letter by its own date (the module docstring), of the same amount or
    with an amount on one side only."""
    want = norm("demand_amount", amount_text(o.cents / 100)) if o.cents is not None else None
    for n in plan.ours_of(o.letter_date or str(o.date)) if o.side == "ours" else []:
        have = norm("demand_amount", plan.rows[n].get("demand_amount"))
        if want is None or have is None or want == have:
            return n
    return None


def figure(plan: Plan, doc: Any, o: Outcome, says_998: bool, several: bool) -> Outcome:
    """Place a demand, offer, counter or 998 that passed code's checks.
    ``several``: the quoted sentence states more than one figure."""
    assert o.date is not None
    ours = o.side == "ours"
    o.kind = kind_of(plan, ours, o.date, says_998)
    if o.figure == nm.LIMITS and not ours and not says_998:
        o.kind = "policy_limits_tender"
    channel = TRIAGE if ours else FIRM_EMAIL
    if not plan.kept:
        return _surface(o, "this file's Negotiation Details are kept by the firm", channel)
    if several and o.cents is not None:
        n = _recited(plan, ours, o.cents)
        if n is not None:
            why = f"the sentence recites row {n + 1}'s figure of the other side, not a new one"
            return _surface(o, why, TRIAGE, n)
    prefix = "demand" if ours else "offer"
    fields = _amount_and_date(prefix, o)
    same = _same_letter(plan, o)
    if same is not None:
        o.status, o.row = "already_present", same
        return o
    seen = _seen(plan, o, fields, doc)
    if seen is not None:
        return seen
    answers = None
    row = plan.next_row()
    if not ours:
        open_row = plan.open_demand_row(o.date)
        if open_row is not None and open_row not in plan.existing and o.cents is not None:
            row = open_row
        elif open_row is not None:
            answers = plan.noted(open_row)
    if row >= ROWS:
        return _surface(o, "the tab's ten rows are full", channel)
    if row not in plan.rows:
        src = source_phrase({"name": doc.name, "ext": doc.ext})
        lab = _label(o)
        fields["note"] = _clip(f"{lab}; {answers_phrase(answers)}; from {src}" if answers else f"{lab}, per {src}")
    plan.add(row, fields)
    o.status, o.row, o.fields = "enter", row, fields
    return o


def _answered(plan: Plan, o: Outcome) -> int | None:
    """The row of our demand the acceptance answers: the one of the date the letter prints; when it prints
    none, one dated on or before it (a date-only row counts), of the accepted amount if there is one, else
    the latest. None: that demand is not on the tab."""
    assert o.date is not None
    cands = []
    for n, r in sorted(plan.rows.items()):
        d = real_date(str(r.get("demand_date") or "")[:10])
        if d and (n in plan.ours_of(o.answers_date) if o.answers_date else d <= o.date):
            cands.append((d, n))
    if o.cents is not None:
        want = norm("demand_amount", amount_text(o.cents / 100))
        same = [(d, n) for d, n in cands if norm("demand_amount", plan.rows[n].get("demand_amount")) == want]
        cands = same or cands
    return max(cands)[1] if cands else None


def acceptance(plan: Plan, doc: Any, o: Outcome, says_998: bool = False, several: bool = False) -> Outcome:
    """Place a carrier's acceptance of our demand on its own row (``figure``'s arguments; an acceptance is one
    whatever else its message says)."""
    assert o.date is not None
    o.kind = "acceptance"
    if not plan.kept:
        return _surface(o, "this file's Negotiation Details are kept by the firm", FIRM_EMAIL)
    demand = _answered(plan, o)
    o.demand_on_tab = demand is not None
    fields = _amount_and_date("offer", o)
    held = plan.kinds(True)
    seen = match_existing(fields, held)
    present = seen[1] if seen and seen[0] == "already_present" else date_only_row(fields, held)
    if present is not None:
        o.status, o.row = "already_present", present
        return o
    row = plan.next_row()
    if row >= ROWS:
        return _surface(o, "the tab's ten rows are full", FIRM_EMAIL)
    src = source_phrase({"name": doc.name, "ext": doc.ext})
    if demand is not None:
        answers = answers_phrase(plan.noted(demand))
        o.answers_date = real_date(str(plan.rows[demand].get("demand_date") or "")[:10])
    else:
        answers = f"accepts our demand of {mdy(o.answers_date)}" if o.answers_date else "accepts our demand"
    fields["note"] = _clip(f"{party(o.party) or 'Other side'} acceptance; {answers}; from {src}")
    plan.add(row, fields)
    o.status, o.row, o.fields = "enter", row, fields
    return o


__all__ = [
    "FIRM_EMAIL",
    "TRIAGE",
    "Outcome",
    "Plan",
    "acceptance",
    "figure",
    "kind_of",
]
