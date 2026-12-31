"""The summary at the top of a Negotiation Details tab, kept true after a write.

WHY. The 10/9/26 backfill opened each tab it filled with a summary ("Entered
10/9/26 from the offer letters and emails saved in this file. Latest: our
$1,000,000 demand of 7/28/26 has no response in the file."). The first live
negotiation run (2026-10-10) added the carrier's $820,000 tender beneath it,
and the summary went on telling the firm the demand had no response: a false
statement in the firm's own record. So when a run writes a row, it rewrites the
summary's "Latest:" part from the tab as it now stands.

ONLY THE OPERATOR'S OWN SUMMARY. A summary that does not open with the
Operator's "Entered <date> from the offer letters ..." sentence was written by
the firm and is never touched (the connector refuses it too). The opening
sentence is kept as it was; only what follows it is rewritten.

Pure: no client, no clock. Who and what kind come from the label the Operator's
own writer opens a note with (``rows.label_of``); a row with any other note, the
firm's own above all, is said by its amount and date alone."""

from __future__ import annotations

from typing import Any

from smokeball_connector.layout_sections import DETAILS_MAX, OPERATOR_DETAILS

from .rows import label_of, mdy, money, number, real_date


def _when(row: dict[str, Any], side: str) -> str:
    return real_date(str(row.get(f"{side}_date") or "")[:10]) or ""


def _last(rows: list[dict[str, Any]], side: str) -> dict[str, Any] | None:
    """The latest row holding this side's figure: by date, then row order. An
    undated figure never outranks a dated one."""
    held = [r for r in rows if r.get(f"{side}_amount") not in (None, "") or _when(r, side)]
    return max(held, key=lambda r: (_when(r, side), int(r.get("row") or 0)), default=None)


def _offer_phrase(row: dict[str, Any]) -> str:
    amt, d = money(number(row.get("offer_amount"))), _when(row, "offer")
    what = label_of(row, "theirs") or "offer"
    head = f"{what} of {amt}" if amt else f"{what} (amount not stated)"
    return head + (f" ({mdy(d)})" if d else " (date not stated)")


def _demand_phrase(row: dict[str, Any]) -> str:
    amt, d = money(number(row.get("demand_amount"))), _when(row, "demand")
    label = label_of(row, "ours")
    if label:
        what = f"our{label.removeprefix('Our')}{f' of {amt}' if amt else ''}{f' ({mdy(d)})' if d else ' (date not stated)'}"
    else:
        what = (f"our {amt} figure" if amt else "our figure") + (f" of {mdy(d)}" if d else " (date not stated)")
    return f"{what}{'' if amt else ' (amount not stated)'} has no response in the file"


def latest(rows: list[dict[str, Any]]) -> str:
    """ "Latest: ..." for the tab's rows, or "" when the tab has no figure."""
    offer, demand = _last(rows, "offer"), _last(rows, "demand")
    parts = []
    if offer is not None:
        parts.append(_offer_phrase(offer))
    if demand is not None:
        newer = offer is None or (_when(demand, "demand") > _when(offer, "offer") and _when(offer, "offer"))
        if newer:
            parts.append(_demand_phrase(demand))
    return f"Latest: {'; '.join(parts)}." if parts else ""


def refreshed(details: Any, rows: list[dict[str, Any]]) -> str | None:
    """The summary to write after a run's rows went in, or None: None when the
    summary is not the Operator's (the firm's own is never changed) or already
    says this."""
    if not isinstance(details, str):
        return None
    found = OPERATOR_DETAILS.match(details)
    if not found:
        return None
    line = latest(rows)
    new = f"{found.group(0)} {line}".strip()[:DETAILS_MAX]
    return None if new == details.strip() else new


__all__ = ["latest", "refreshed"]
