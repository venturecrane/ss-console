"""Which litigation report a person asked for, and which of its columns (2026-12-28).

THE AGENT READS THE EMAIL and passes the report as a value: the status list, which is what a person who names no report
gets, or, with their exact words for it, the deadlines report (which of its two workbooks) or the discovery breakdown; and, for a status list, whether they asked
for the court-paper columns alone. CODE CHECKS each quote is in what they wrote (``asked_words``) and that the value is
one the seat can make; the seat's switch, budget and folders are checked after it (``litigation_verbs``). Until
2026-12-28 patterns chose the report here and the columns in the runner, so "We don't need the discovery breakdown, just
the status list please." was answered with the breakdown, and a list that thanked the firm "for your service" came back
without its discovery.
"""

from __future__ import annotations

from typing import Any

from .asked_words import require
from .litigation_report import COURT_COLUMNS, WORKBOOKS

#: What the agent may name, as the tool spells it, and the report it is on the ledger.
REPORTS = {"status": "status", "deadlines": "deadlines", "discovery_breakdown": "discovery12"}
#: ``all`` is what a person who names no columns gets.
COLUMNS = ("all", COURT_COLUMNS)
ASKED = frozenset("report report_words workbooks columns columns_words".split())


class Unasked(ValueError):
    """The values cannot be queued as given. The message is the sentence the turn relays."""


def read(asked: Any, own: str) -> tuple[str, dict[str, Any]]:
    """(the report, the envelope's keys for it), from the values the agent passed and the email's own words."""
    if not isinstance(asked, dict) or not set(asked) <= ASKED or asked.get("report") not in REPORTS:
        raise Unasked(f"report must be one of {list(REPORTS)}, with the person's words for it; nothing was queued")
    report = REPORTS[asked["report"]]
    if report != "status":  # the status list is what a person who names no report gets
        require(own, asked.get("report_words"), "which report they asked for")
    books, columns = asked.get("workbooks") or [], asked.get("columns") or "all"
    if report == "deadlines":
        if not (isinstance(books, list) and books and all(b in WORKBOOKS for b in books)):
            raise Unasked(f"workbooks must name one or both of {list(WORKBOOKS)}; nothing was queued")
    elif books:
        raise Unasked("workbooks belongs to the deadlines report only; nothing was queued")
    if columns not in COLUMNS or (columns != "all" and report != "status"):
        raise Unasked(f"columns is one of {list(COLUMNS)}, for the status list only; nothing was queued")
    if columns != "all":
        require(own, asked.get("columns_words"), "the columns they asked for")
        return report, {"columns": columns}
    if report == "deadlines":
        return report, {"report": report, "workbooks": [b for b in WORKBOOKS if b in books]}
    return report, ({} if report == "status" else {"report": report})


__all__ = ["ASKED", "COLUMNS", "REPORTS", "Unasked", "read"]
