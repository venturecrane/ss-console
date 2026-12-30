"""Which newly saved documents the negotiation watch reads: an offer-related
file NAME, in a format it can read. The emails saved near one (``near``) go with
it as earlier papers (``view``), whatever they are called.

An email that sends a demand is often saved under its subject alone (a claim number and a name): the
demand's letter was read, the email never was, and the demand was taken for one that never went out
(2026-12-29).

COVERAGE GAP (named on purpose, in the skill doc too): selection is by name. An
offer saved as "Scan_0042.pdf" or "Correspondence.pdf", or made only in an email
whose name says nothing of one, is not entered or announced, and an email saved
after its letter was read is not looked at. The firm's own offer letters and the
carriers' emails are named by the staff who save them, which is what the
2026-10-09 backfill measured; a generic name is the residue.
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Iterable
from typing import Any

from .. import filing

#: "counter" only at the start of a word ("Hospital Encounters.pdf" matched it on
#: the firm's data, 2026-10-10); "998" only as its own number, never inside one. An
#: acceptance is an event like the rest (2026-12-28: a letter saved as "Acceptance" was never opened).
NAME = re.compile(
    r"offer|demand|accept|(?<!\d)998(?!\d)|tender|(?<![a-z])counter|settle|evaluat|policy[\s_-]*limit", re.IGNORECASE
)
EXTENSIONS = frozenset({".pdf", ".docx", ".doc", ".msg", ".eml"})
EMAILS = frozenset({".msg", ".eml"})
#: How long before or after a file an email is saved to go with it.
NEAR = dt.timedelta(hours=1)


#: The extension lower-cased with its dot (``tasks/filing.folded_ext``).
extension = filing.folded_ext


def full_name(f: dict[str, Any]) -> str:
    """The full filename, folded: the one rule (``tasks/filing.full_name``)."""
    return filing.full_name(f, fold=True)


def select(f: dict[str, Any]) -> bool:
    """True for a live file whose name is offer-related and whose format the
    reader handles."""
    if f.get("deleted"):
        return False
    return extension(f) in EXTENSIONS and bool(NAME.search(str(f.get("name") or "")))


def saved_at(f: dict[str, Any]) -> dt.datetime | None:
    """When a file was saved (its creation time, else its modification time); None when neither can be read."""
    try:
        when = dt.datetime.fromisoformat(
            str(f.get("created") or f.get("modified") or "").strip().replace("Z", "+00:00")
        )
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=dt.timezone.utc)


def near(files: Iterable[dict[str, Any]], anchors: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """The live emails among ``files`` saved within ``NEAR`` of one of ``anchors``, the nearest first."""
    at = [t for a in anchors if (t := saved_at(a))]
    found = []
    for f in files:
        when = None if f.get("deleted") or extension(f) not in EMAILS else saved_at(f)
        if when and at and (gap := min(abs(when - t) for t in at)) <= NEAR:
            found.append((gap, str(f.get("id") or ""), f))
    return [f for _gap, _id, f in sorted(found, key=lambda x: x[:2])]


__all__ = ["EMAILS", "EXTENSIONS", "NAME", "NEAR", "extension", "full_name", "near", "saved_at", "select"]
