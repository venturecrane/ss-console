"""How an agreed event is written on a Negotiation Details tab, in the shape the firm approved on 2026-10-09.
Pure: no client, no model, no clock.

* one event, one row: its amount and date on its own side (ours: demand; theirs: offer or acceptance), and a
  note naming who and what, our figure it answers when that is on the tab, and the document it came from
  ("Progressive offer; answers our 9/1/26 figure of $500,000; from 'Offer 10-07.pdf' letter");
* a row already on the tab is never added to or changed, whoever wrote it;
* an event for every plaintiff together is entered once, on the first plaintiff's tab, its note opening
  "Joint, all plaintiffs.".

WHAT IS NEVER WRITTEN. A tab the firm keeps itself: one that already has rows and whose summary is not the
Operator's ("Entered <date> ..."). Every row the Operator ever wrote went in under that summary, so a tab
without it was filled by the firm, and its figures are the firm's to keep. The connector's own add-only rule
(nothing already entered is changed) holds underneath this.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from smokeball_connector.layout_sections import norm

OURS = {"demand": "Our demand", "counter_offer": "Our counter", "998_offer_by_us": "Our 998 offer"}
THEIRS = {
    "offer": "offer",
    "counter_offer": "counter-offer",
    "998_offer_to_us": "998 offer",
    "policy_limits_tender": "policy-limits tender",
    "acceptance": "acceptance",
}
OPERATOR_MARK = "Entered "
NOTE_MAX = 250
JOINT = "Joint, all plaintiffs. "
#: What a note calls a paying side the readers do not name alike.
NOBODY = "Other side"
_LIMITS, _NO_FIGURE = " for the policy limits", ", no figure stated"
#: A whole note as ``note`` writes it, its opening label the group.
_WRITTEN = re.compile(rf"(.+?)(?:{_NO_FIGURE})?(?:; (?:answers|accepts) our .+; from|, per) '.*' (?:letter|email)")

#: What notes written before 2026-12-29 (#4976) also said after the label.
_EARLIER = re.compile(r" \((?:amount not stated in the file|amount to be checked against the letter|date not stated in the file)\)")  # fmt: skip


def mdy(d: str | None) -> str:
    if not d:
        return "date not stated"
    y, m, dd = d.split("-")
    return f"{int(m)}/{int(dd)}/{y[2:]}"


def party(s: str | None) -> str:
    s = re.sub(r"\s*\(.*?\)", "", s or "").strip()
    return re.sub(r"\b(Insurance Exchange|Insurance Company|Insurance|Ins\.?|Company|Co\.)\s*$", "", s).strip() or s


def money(a: Any) -> str:
    return f"${a:,.2f}".replace(".00", "") if isinstance(a, (int, float)) else ""


def number(raw: Any) -> float | None:
    try:
        return float(str(raw).replace(",", "").replace("$", "")) if raw not in (None, "") else None
    except ValueError:
        return None


def real_date(d: Any) -> str | None:
    if not isinstance(d, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d.strip()):
        return None
    try:
        date.fromisoformat(d.strip())
    except ValueError:
        return None
    return d.strip()


def operator_kept(tab: dict[str, Any]) -> bool:
    """A tab the Operator may write: empty, or carrying its own summary."""
    if not tab.get("rows"):
        return True
    return str(tab.get("details") or "").startswith(OPERATOR_MARK)


def source_phrase(doc: dict[str, Any]) -> str:
    name = re.sub(r"\s+", " ", str(doc.get("name") or "")).strip()
    if len(name) > 70:
        name = name[:67].rsplit(" ", 1)[0] + "..."
    kind = "email" if str(doc.get("ext") or "").lower() in (".msg", ".eml") else "letter"
    return f"'{name}' {kind}"


def figures(side: str, cents: int | None, when: str) -> dict[str, Any]:
    """The amount (left out when none is stated) and date an event writes, on its side of the row."""
    prefix = "demand" if side == "ours" else "offer"
    amount = {} if cents is None else {f"{prefix}_amount": f"{cents / 100:.2f}".removesuffix(".00")}
    return {**amount, f"{prefix}_date": when}


def holds(row: dict[str, Any], side: str, cents: int | None, when: str) -> bool:
    """Whether a row holds exactly this amount (or none) and date on this side."""
    prefix, want = "demand" if side == "ours" else "offer", figures(side, cents, when)
    return all((norm(k, row.get(k)) or None) == (norm(k, want.get(k)) or None)
               for k in (f"{prefix}_amount", f"{prefix}_date"))  # fmt: skip


def same_amount(row: dict[str, Any], side: str, cents: int | None) -> bool:
    """Whether a row holds this amount on this side, whatever its date; with no amount stated, a dated figure of
    that side with none either."""
    prefix, want = "demand" if side == "ours" else "offer", figures(side, cents, "")
    key = f"{prefix}_amount"
    filled = cents is not None or bool(row.get(f"{prefix}_date"))
    return filled and (norm(key, row.get(key)) or None) == (norm(key, want.get(key)) or None)


def answers_phrase(row: dict[str, Any]) -> str:
    """Which figure of ours a row of the tab is, by its own amount and date: "our 9/1/26 figure of $500,000"."""
    when, amount = real_date(str(row.get("demand_date") or "")[:10]), money(number(row.get("demand_amount")))
    return f"our {mdy(when) + ' ' if when else ''}figure{f' of {amount}' if amount else ''}"


def note(side: str, kind: str, who: str, cents: int | None, limits: bool, answers: dict[str, Any] | None,
         doc: dict[str, Any], joint: bool) -> str:  # fmt: skip
    """The row's note. ``kind`` "": the readers name the kind differently, so the note names none."""
    if side == "ours":
        label = OURS.get(kind, "Our figure") + (f" to {who}" if who else "")
    else:
        label = f"{who or NOBODY} {THEIRS.get(kind, 'figure')}"
    if cents is None and kind != "acceptance":
        label += f"{_LIMITS if limits and kind != 'policy_limits_tender' else ''}{_NO_FIGURE}"
    src = source_phrase(doc)
    if answers is not None:
        text = f"{label}; {'accepts' if kind == 'acceptance' else 'answers'} {answers_phrase(answers)}; from {src}"
    else:
        text = f"{label}, per {src}"
    text = (JOINT if joint else "") + text
    return text if len(text) <= NOTE_MAX else text[: NOTE_MAX - 4].rsplit(" ", 1)[0] + "..."


def label_of(row: dict[str, Any], side: str) -> str:
    """The label ``note`` opened this row's note with ("Sample Mutual offer", "Our demand to Sample Mutual"), when
    the note is in ``note``'s own whole form and its label is of this side; else "": the firm's own words, or a
    note that was cut short, are never read for one."""
    found = _WRITTEN.fullmatch(str(row.get("note") or "").removeprefix(JOINT))
    label = found.group(1) if found else ""
    if label.startswith("Our "):
        return label if side == "ours" else ""
    kinds = tuple(f" {k}" for k in (*THEIRS.values(), "figure"))
    return label if side == "theirs" and label.removesuffix(_LIMITS).endswith(kinds) else ""


def own_entry(row: dict[str, Any]) -> bool:
    """Whether a row has the form of one the Operator entered: a note in ``note``'s whole form, its label of the side
    the figures are on. A row with both sides' figures has it under OUR label alone: before 2026-12-29 (#4976) an
    offer entered in the same run as our figure went on that figure's row and left its note as it was. Refuses a
    note in other words, and one cut short. A person's edit, an offer typed beside our figure among them, can keep
    the form, and no pattern can tell: whoever reads the dry run judges it (``take_back``)."""
    sides = [s for s, p in (("ours", "demand"), ("theirs", "offer"))
             if any(row.get(f"{p}_{f}") not in (None, "") for f in ("amount", "date"))]  # fmt: skip
    note = _EARLIER.sub("", str(row.get("note") or ""))
    return bool(sides) and bool(label_of({"note": note}, sides[0]))


def details_for(tab: dict[str, Any], today: str) -> str:
    """The summary an EMPTY tab gets with its first row; never one already set."""
    if tab.get("rows") or tab.get("details"):
        return ""
    return f"{OPERATOR_MARK}{mdy(today)} from the offer letters and emails saved in this file."


__all__ = [
    "OPERATOR_MARK",
    "OURS",
    "THEIRS",
    "answers_phrase",
    "details_for",
    "figures",
    "holds",
    "label_of",
    "mdy",
    "money",
    "note",
    "number",
    "operator_kept",
    "own_entry",
    "party",
    "real_date",
    "source_phrase",
]
