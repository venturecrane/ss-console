"""The one short message the firm gets per new offer, composed in code from the
offer as read and the write's read-back. The completion turn sends it as
written; no model words it, so no figure, name or date can drift between the
tab and the email.

    New offer on matter 915260, "Doe v. Example".
    Example Mutual offer of $15,000 dated 10/7/26, per "Offer 10-07.pdf" letter.
    Entered in Negotiation Details, row 3.

The matter title and the file name are the firm's own spelling of its records,
so they ride in double quotes: the seat's outgoing-email check reads quoted text
as quoted, and the firm keeps many titles and file names in capitals. Unquoted,
those capitals read as shouting and the email was held unsent (964966 on
2026-10-20; 6 of the seat's last 12 notices had that shape). The tab's row notes
keep rows.source_phrase's single quotes; the summary parser reads them.

An offer that was not entered says so, and why, and asks for the letter to be
checked: it is never dropped silently. No em dashes (the firm's house rule for
every Operator message).

A CARRIER'S ACCEPTANCE of the firm's demand (2026-12-08: 3 of the 10 real
events the watch missed were acceptances, and it recorded none) gets its own
three lines (``acceptance``), the words proposed in
docs/plans/job-runner/remaining-kinds.md:

    Acceptance on matter 915260, "Doe v. Example".
    Example Mutual accepted our demand dated 9/1/26, per "Accept.pdf" letter.
    Entered in Negotiation Details, row 4.
"""

from __future__ import annotations

import re
from typing import Any

from .rows import THEIRS, mdy, money, party, real_date, source_phrase

MAX = 900


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s.replace("—", ",").replace("–", "-")).strip()


def _quoted(s: str) -> str:
    return '"' + s.replace('"', "'") + '"'


def _source(doc: dict[str, Any]) -> str:
    """source_phrase, with the file name in double quotes for the email."""
    phrase = source_phrase(doc)
    name, _, kind = phrase[1:].rpartition("' ")
    return f"{_quoted(name)} {kind}"


def offer_line(e: dict[str, Any], doc: dict[str, Any]) -> str:
    who = party(e.get("by")) or "The other side"
    what = THEIRS.get(str(e.get("kind")), "offer")
    amt = money(e.get("amount"))
    if not amt:
        fig = " (amount not stated)"
    elif e.get("amount_confirmed") is True:
        fig = f" of {amt}"
    else:
        fig = f" of {amt} as read (not confirmed in the letter)"
    d = real_date(e.get("date"))
    when = f" dated {mdy(d)}" if d else " (date not stated)"
    return f"{who} {what}{fig}{when}, per {_source(doc)}."


def status_line(rec: dict[str, Any], plaintiff: str) -> str:
    whose = f" for {plaintiff}" if plaintiff else ""
    if rec["status"] == "written":
        row = int(rec["row"]) + 1
        if rec.get("date_only"):
            line = (
                f"Entered in Negotiation Details{whose}, row {row}, with the date only: the amount "
                "could not be confirmed from the letter, please check it."
            )
        else:
            line = f"Entered in Negotiation Details{whose}, row {row}."
        if rec.get("summary_stale"):
            line += " The summary at the top of the tab could not be updated, please check it."
        return line
    reason = str(rec.get("reason") or "it could not be confirmed")
    return f"Not entered in Negotiation Details, please check the letter: {reason}."


def _head(lead: str, matter: dict[str, Any]) -> str:
    number = str(matter.get("number") or "")
    head = f"{lead} on matter {number or 'without a number'}"
    title = _clean(str(matter.get("title") or ""))
    if number and title.startswith(number):
        title = title[len(number) :].lstrip(" -")
    return head + (f", {_quoted(title)}." if title else ".")


def _three(lines: tuple[str, str, str]) -> str:
    # A pipe in a record name ("Doe | MVA") made two of the seat's last twelve
    # alerts read as a table row to the outgoing-email check; no alert needs one.
    text = "\n".join(_clean(x) for x in lines).replace("|", "/")
    return text if len(text) <= MAX else text[: MAX - 3] + "..."


def acceptance(
    matter: dict[str, Any], doc: dict[str, Any], e: dict[str, Any], rec: dict[str, Any], plaintiff: str = ""
) -> str:
    """A carrier's acceptance of the firm's demand: who accepted which demand (``e``'s ``by`` and
    ``answers_date``, the demand's date from the tab, or as the letter prints it), whether it was entered,
    and, when that demand is not on the tab (``demand_on_tab`` False), that it is not."""
    who = party(e.get("by")) or "The other side"
    d = real_date(e.get("answers_date"))
    line = f"{who} accepted our demand{f' dated {mdy(d)}' if d else ''}, per {_source(doc)}."
    status = status_line(rec, plaintiff)
    if rec["status"] == "written" and e.get("demand_on_tab") is False:
        status += " That demand is not on the tab."
    return _three((_head("Acceptance", matter), line, status))


def compose(matter: dict[str, Any], doc: dict[str, Any], rec: dict[str, Any], plaintiff: str = "") -> str:
    head = _head("New offer", matter)
    if rec.get("unread"):
        line = f"A document that may hold an offer was saved, per {_source(doc)}."
    else:
        line = offer_line(rec["event"], doc)
    return _three((head, line, status_line(rec, plaintiff)))


__all__ = ["acceptance", "compose", "offer_line", "status_line"]
