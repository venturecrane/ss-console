"""Every sentence a firm reads about its drafting cost limit: the two emails and the answers, filled from the figures.

The words of the emails were approved on 2026-12-30. Amounts, dates and names come from the seat; days are the cycle's
own, and only the time of the last report is a clock time, in the firm's own zone."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from math import floor
from typing import Any
from zoneinfo import ZoneInfo

from . import delivered_matter, library_setup_wording
from . import drafting_usage as rules
from .cycle_window import Window

_PLURAL = {
    **dict([*library_setup_wording.KIND_NAMES.values(), *library_setup_wording.EDIT_KIND_NAMES.values()]),
    "medical chronology": "medical chronologies",
    rules.OTHER_DOCUMENT: "other documents",
}


@dataclass(frozen=True)
class Position:
    """What an answer is written from, beside the cycle's figures."""

    window: Window
    totals: rules.Totals
    #: The opening amount as it was entered (``drafting_usage_store.cycle_totals``), None when none was.
    opening: Mapping[str, Any] | None
    #: When the workspace last reported a cost, "" when it never has.
    reported_at: str
    waiting: int
    #: Who approved the amount in force, "" when it is the agreed one.
    approved_by: str
    zone: str
    now: str


def usd(amount: float) -> str:
    return f"${amount:,.2f}"


def _round_usd(amount: float) -> str:
    """To the cent, with no cents on a whole amount."""
    return usd(amount).removesuffix(".00")


def _day(d: date) -> str:
    return f"{d:%B} {d.day}"


def _first(window: Window) -> date:
    return date.fromisoformat(window.start[:10])


def _next(window: Window) -> date:
    """The next cycle's first day."""
    return date.fromisoformat(window.end[:10])


def last_day(window: Window) -> str:
    return _day(_next(window) - timedelta(days=1))


def _either(names: Iterable[str]) -> str:
    *most, last = list(names) or [""]
    return f"{', '.join(most)} or {last}" if most else last


def signed(text: str) -> str:
    return f"{text}\n\n{delivered_matter.SIGN_OFF}"


# ---- the two emails ----------------------------------------------------------------------------------------


def warning_email(t: rules.Totals, window: Window) -> tuple[str, str]:
    """``(subject, words)``."""
    reached, cap = _round_usd(t.total), _round_usd(t.in_force)
    return (
        f"Drafting has reached {reached} of this cycle's {cap} cap",
        f"Drafting for this billing cycle has reached {reached} of the {cap} cap. The cycle ends {last_day(window)}. "
        "Nothing has changed, and we are still drafting. If you expect to need more this cycle, tell us the amount you "
        "would like to approve.",
    )


def cap_email(t: rules.Totals, window: Window, asked_usd: float, names: Iterable[str]) -> tuple[str, str]:
    """``(subject, words)``."""
    cap, who = _round_usd(t.in_force), _either(names)
    approves = f"{who} approves" if who else "you approve"
    return (
        f"Drafting has reached this cycle's {cap} cap",
        f"Drafting for this billing cycle has reached the {cap} cap. Anything already underway will be finished. New "
        f"drafting will start by itself once {approves} a higher amount for this cycle, or on {_day(_next(window))}. "
        f"Everything else continues as usual. We suggest approving up to {usd(asked_usd)} for this cycle. Is that all "
        "right, or would you like a different amount?",
    )


# ---- the answers -------------------------------------------------------------------------------------------


def private(names: Iterable[str]) -> str:
    """To anyone at the firm who is not an administrator: no figure."""
    who = _either(names) or "An administrator"
    return f"Drafting usage is shared with the firm's administrators. {who} can ask me for it at any time."


def approved(t: rules.Totals, window: Window) -> str:
    """After a yes. When the spend has already passed the amount, new drafting still waits, and it says so."""
    text = f"Drafting is approved up to {usd(t.in_force)} for the cycle ending {last_day(window)}."
    if t.total < t.in_force:
        return f"{text} Anything waiting will start by itself."
    return (
        f"{text} Drafting has already reached {usd(t.total)}, so new drafting will start once a higher amount is "
        f"approved, or on {_day(_next(window))}."
    )


def answer(p: Position) -> str:
    """What drafting has cost this cycle. A figure known to be missing something says so, and gives nothing left."""
    t, dates = p.totals, f"Drafting from {_day(_first(p.window))} to {last_day(p.window)}"
    if not p.reported_at:
        return f"{dates}: no costs have been recorded yet, so there is no figure to give. The cap is {usd(t.in_force)}."
    partial = bool(t.no_step) and not t.opening_entered
    parts = [_so_far(t, dates, partial), _made_of(t), _by_document(t)]
    if partial:
        parts.append("Some drafting done before we began recording costs by step is not in this figure yet.")
    if p.approved_by:
        parts.append(f"{p.approved_by} approved the {usd(t.in_force)} for this cycle.")
    if t.open:
        parts.append("Work underway now is added as each step finishes.")
    if p.waiting:
        parts.append(_waiting(p.waiting, p.window))
    parts.append(f"Current as of {_when(p)}.")
    if t.opening:
        days = _days(p.window, str((p.opening or {}).get("through") or ""))
        parts.append(f"This includes an estimate of {usd(t.opening)} for {days}.")
    return " ".join(s for s in parts if s)


def _so_far(t: rules.Totals, dates: str, partial: bool) -> str:
    if partial:
        return f"{dates}: at least {usd(t.total)} so far of the {usd(t.in_force)} cap."
    left = f"{usd(t.in_force - t.total)} left" if t.total < t.in_force else "nothing left"
    return f"{dates}: {usd(t.total)} so far of the {usd(t.in_force)} cap, {left}."


def _made_of(t: rules.Totals) -> str:
    if not t.billed and not t.underway:
        return ""
    recorded = round(t.total, 2) - round(t.opening, 2)
    finished, underway = _to_the_cent([t.billed, t.underway], recorded)
    return f"{usd(finished)} is for finished documents and {usd(underway)} is for work underway."


def _by_document(t: rules.Totals) -> str:
    rows = sorted(((r[rules.BILLED] + r[rules.UNDERWAY], kind) for kind, r in t.by_document.items()), reverse=True)
    shown = _to_the_cent([spent for spent, _ in rows], round(t.total, 2) - round(t.opening, 2))
    said = "; ".join(f"{_several(kind)} {usd(cents)}" for cents, (_, kind) in zip(shown, rows, strict=True))
    return f"{said[:1].upper()}{said[1:]}." if said else ""


def _several(kind: str) -> str:
    """A document type in the plural when it is a kind the firm's setup names, else as its Library names it."""
    return _PLURAL.get(kind, kind)


def _to_the_cent(parts: list[float], whole: float) -> list[float]:
    """The parts in whole cents that add up to ``whole``, so a reader who adds them gets the figure above them."""
    exact = [p * 100 for p in parts]
    cents = [floor(x + 1e-6) for x in exact]
    by_rest = sorted(range(len(parts)), key=lambda i: cents[i] - exact[i])
    for i in by_rest[: max(0, round(whole * 100) - sum(cents))]:
        cents[i] += 1
    return [c / 100 for c in cents]


def _waiting(n: int, window: Window) -> str:
    many = f"{n} requests are" if n > 1 else "1 request is"
    return f"{many} waiting for a higher amount to be approved, or for {_day(_next(window))}."


def _when(p: Position) -> str:
    at, now = (
        datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(ZoneInfo(p.zone)) for s in (p.reported_at, p.now)
    )
    clock = f"{at.hour % 12 or 12}:{at:%M} {'am' if at.hour < 12 else 'pm'}"
    return f"{clock} today" if at.date() == now.date() else f"{clock} on {_day(at.date())}"


def _days(window: Window, through: str) -> str:
    first = _first(window)
    last = date.fromisoformat(through) if through else first
    if last == first:
        return _day(first)
    return f"{_day(first)} to {last.day if last.month == first.month else _day(last)}"


__all__ = ["Position", "answer", "approved", "cap_email", "last_day", "private", "signed", "usd", "warning_email"]
