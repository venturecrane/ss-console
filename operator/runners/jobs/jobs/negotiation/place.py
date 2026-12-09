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
  and a note naming the demand it answers, found here on the tab. No demand
  of ours dated on or before it: surfaced, because the firm's email must name
  that demand's date.
"""

from __future__ import annotations

import dataclasses
import re
from dataclasses import dataclass, field
from typing import Any

from smokeball_connector.layout_sections import ROWS, match_existing, norm

from .rows import (
    NOTE_MAX,
    OURS,
    THEIRS,
    TabPlan,
    answers_phrase,
    date_only_row,
    amount_text,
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
    ``fields`` to write), ``already_present`` (nothing), ``surfaced`` (never
    entered: ``channel`` ``firm_email`` is the existing "not entered, please
    check the letter" email, ``triage`` one line in the hourly work-health
    triage until the tab holds it)."""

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

    def to_json(self) -> dict[str, Any]:
        """The outcome as JSON values, for a record or a dry-run display."""
        return dataclasses.asdict(self)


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

    def dated(self, prefix: str, before: str) -> list[int]:
        """Rows holding a ``prefix`` (demand or offer) date before ``before``;
        an acceptance row is not an offer."""
        out = []
        for n, r in sorted(self.rows.items()):
            d = real_date(str(r.get(f"{prefix}_date") or "")[:10])
            if d and d < before and not (prefix == "offer" and _ACCEPTANCE_NOTE.search(self.note(n))):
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
    if o.side == "ours":
        return OURS[o.kind]
    return f"{party(o.party) or 'Other side'} {THEIRS[o.kind]}"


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
    ours = o.side == "ours"
    seen = match_existing(fields, plan.rows)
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
    dated = date_only_row(fields, plan.rows)
    if dated is not None:
        o.status, o.row = "already_present", dated
        return o
    return None


def figure(plan: Plan, doc: Any, o: Outcome, says_998: bool, several: bool) -> Outcome:
    """Place a demand, offer, counter or 998 that passed code's checks.
    ``several``: the quoted sentence states more than one figure."""
    assert o.date is not None and o.cents is not None
    ours = o.side == "ours"
    o.kind = kind_of(plan, ours, o.date, says_998)
    channel = TRIAGE if ours else FIRM_EMAIL
    if not plan.kept:
        return _surface(o, "this file's Negotiation Details are kept by the firm", channel)
    if several:
        n = _recited(plan, ours, o.cents)
        if n is not None:
            why = f"the sentence recites row {n + 1}'s figure of the other side, not a new one"
            return _surface(o, why, TRIAGE, n)
    prefix = "demand" if ours else "offer"
    fields: dict[str, Any] = {f"{prefix}_amount": amount_text(o.cents / 100), f"{prefix}_date": o.date}
    seen = _seen(plan, o, fields, doc)
    if seen is not None:
        return seen
    answers = None
    row = plan.next_row()
    if not ours:
        open_row = plan.open_demand_row(o.date)
        if open_row is not None and open_row not in plan.existing:
            row = open_row
        elif open_row is not None:
            answers = plan.rows[open_row]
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
    """The demand of ours the acceptance answers: dated on or before it (a
    date-only demand row counts), the one of the accepted amount when the
    acceptance prints one, else the latest."""
    assert o.date is not None
    cands = []
    for n, r in sorted(plan.rows.items()):
        d = real_date(str(r.get("demand_date") or "")[:10])
        if d and d <= o.date:
            cands.append((d, n))
    if o.cents is not None:
        want = norm("demand_amount", amount_text(o.cents / 100))
        same = [(d, n) for d, n in cands if norm("demand_amount", plan.rows[n].get("demand_amount")) == want]
        cands = same or cands
    return max(cands)[1] if cands else None


def acceptance(plan: Plan, doc: Any, o: Outcome) -> Outcome:
    """Place a carrier's acceptance of our demand on its own row."""
    assert o.date is not None
    o.kind = "acceptance"
    if not plan.kept:
        return _surface(o, "this file's Negotiation Details are kept by the firm", FIRM_EMAIL)
    demand = _answered(plan, o)
    if demand is None:
        return _surface(o, "no dated demand of ours on the tab, on or before it, for it to answer", TRIAGE)
    fields: dict[str, Any] = {"offer_date": o.date}
    if o.cents is not None:
        fields["offer_amount"] = amount_text(o.cents / 100)
    seen = match_existing(fields, plan.rows)
    if seen and seen[0] == "already_present":
        o.status, o.row = "already_present", seen[1]
        return o
    row = plan.next_row()
    if row >= ROWS:
        return _surface(o, "the tab's ten rows are full", FIRM_EMAIL)
    src = source_phrase({"name": doc.name, "ext": doc.ext})
    who = party(o.party) or "Other side"
    fields["note"] = _clip(f"{who} acceptance; {answers_phrase(plan.rows[demand])}; from {src}")
    plan.add(row, fields)
    o.status, o.row, o.fields = "enter", row, fields
    o.answers_date = real_date(str(plan.rows[demand].get("demand_date") or "")[:10])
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
