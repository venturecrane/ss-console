"""What was already had of a figure before this run: SMD's holds (``held.json``) and the rows SMD took back
(``taken-back.json``). ``about``: the figure as a hold keeps it (tab, side, kind, cents, date, row)."""

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path
from typing import Any

from . import rows as rows_mod, state as state_mod
from .votes import ACCEPTANCE, Source, cents_of

#: What one offer is, whatever its day (``told_of``).
FIGURE = ("tab", "side", "cents", "kind", "payer")
TAKEN_BACK = "SMD took this very amount and date off the tab"
#: What SMD is told of an agreed event no run entered and no one was told of (``enter_outcomes._missed``).
EARLIER_ONLY = "no row of the tab holds it, and every paper that shows it was saved before this run"


def heard(
    holds: list[dict[str, Any]], mid: str, about: dict[str, Any], reason: str, sources: list[Source], quoted: bool
) -> bool:
    """SMD was already told of this very event for this reason: from one of the same papers, or with its amount when
    this run's papers only quote it (``quoted``). Two offers alike in all of that, each in a paper of its own, are
    two. What SMD took back itself is known whatever the paper."""
    files, same = {f for f, _n in sources}, ("tab", "side", "cents", "date", "row")
    return any(
        h.get("matter_id") == mid and h.get("reason") == reason
        and (quoted and about["cents"] is not None or reason == TAKEN_BACK or files & set(state_mod.held_files(h)))
        and (h.get("kind") == ACCEPTANCE) == (about["kind"] == ACCEPTANCE)
        and all(h.get(k) == about[k] for k in same)
        for h in holds
    )  # fmt: skip


def asked(holds: list[dict[str, Any]], mid: str, about: dict[str, Any]) -> bool:
    """SMD was already told of this side's figure on this matter, as a mention or as an event of earlier papers alone,
    whatever paper mentions it."""
    same = {"matter_id": mid, **{k: about[k] for k in ("side", "cents")}}
    return any(
        all(h.get(k) == v for k, v in same.items())
        and (h.get("kind") == about["kind"] or h.get("reason") == EARLIER_ONLY)
        for h in holds
    )


def surfaced(holds: list[dict[str, Any]], mid: str, about: dict[str, Any]) -> bool:
    """SMD was already told of this figure of this side's on this matter, whatever the reason and the paper: on its
    day, or, for a stated amount, with no day settled. Not by a hold for another plaintiff's tab, nor by one with no day that
    is an acceptance where this is none, or the reverse. An earlier release's hold names no side, and its amount in
    dollars."""

    def same(h: dict[str, Any]) -> bool:
        cents = h["cents"] if "cents" in h else cents_of(h.get("amount"))
        if (h.get("matter_id"), cents, h.get("side", about["side"])) != (mid, about["cents"], about["side"]):
            return False
        if len({h.get("tab"), about["tab"]} - {None, "all"}) > 1:
            return False
        if h.get("date"):
            return h["date"] == about["date"]
        alike = h.get("kind") == "mention" or (h.get("kind") == ACCEPTANCE) == (about["kind"] == ACCEPTANCE)
        return cents is not None and alike

    return any(same(h) for h in holds)


def told(holds: list[dict[str, Any]], mid: str, about: dict[str, Any], days: Collection[str]) -> bool:
    """The firm was already sent "not entered" for this figure on this tab, on one of these days (``told`` of a hold:
    the days its readers gave)."""
    return any(
        all(h.get(k) == v for k, v in {"matter_id": mid, **{k: about[k] for k in ("tab", "side", "cents")}}.items())
        and (h.get("kind") == ACCEPTANCE) == (about["kind"] == ACCEPTANCE)
        and set(h.get("told") or ()) & set(days)
        for h in holds
    )


def payer(said: list[dict[str, Any]]) -> str:
    """The payer in the readers' own words, but for case and spaces, when every one of them gives the same and one kind;
    else "", which proves nothing."""
    names = {" ".join(x["payer"].split()).casefold() for x in said}
    return names.pop() if len(names) == len({x["kind"] for x in said}) == 1 else ""


def told_of(
    holds: list[dict[str, Any]], asked: dict[str, dict[str, Any]], mid: str, about: dict[str, Any], files: set[str]
) -> bool:
    """The firm heard of this very offer (``FIGURE``) from a paper that cites one of the same earlier emails
    (``state.asked``), whatever day either gives it: a hold says it was sent "not entered", or the email's record what
    became of its row. Only what is kept proves it: where either side lacks a part, an amount and a payer included, it is
    not proved."""
    files &= set(asked)
    kept = [h for h in holds if h.get("matter_id") == mid and h.get("told") and files & set(state_mod.held_files(h))]
    kept += [h for f in files for h in asked[f]["heard"]]
    known = about["cents"] is not None and bool(about["payer"])
    return known and any(all(h.get(k) == about[k] for k in FIGURE) for h in kept)


def taken_back(state: Path, mid: str, tab: dict[str, Any], side: str, cents: int | None, when: str) -> bool:
    """SMD took a row with this side's amount and date off this plaintiff's tab (``take_back``)."""
    pidx = int(tab.get("plaintiff_index") or 0)
    kept = state_mod.load(state / state_mod.TAKEN_BACK, {}).get(mid) or []
    gone = [x["clears"] for x in kept if x.get("clears") and x["status"] != "refused"
            and int(x["plaintiff_index"] or 0) == pidx]  # fmt: skip
    return any(rows_mod.holds(r, side, cents, when) for r in gone)


__all__ = [
    "EARLIER_ONLY",
    "FIGURE",
    "TAKEN_BACK",
    "asked",
    "heard",
    "payer",
    "surfaced",
    "taken_back",
    "told",
    "told_of",
]
