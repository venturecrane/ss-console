"""Which newly saved documents the negotiation watch reads without a first look: an offer-related
file NAME, in a format it can read. Every other newly saved EMAIL is looked at
first (``look``), and one that moves money between the sides is read next run.
The emails and the short papers saved near a paper to read (``near``) go with it
as background, for one may be what sent it, or what it sent (``view``).

COVERAGE GAP (named on purpose, in the skill doc too): a scan, PDF or Word file
is chosen by name alone. An offer made only in one saved as "Scan_0042.pdf" or
"Correspondence.pdf" is neither entered nor announced. The firm's own offer
letters are named by the staff who save them, which is what the 2026-10-09
backfill measured; a generic name is the residue. Saved within the hour of a
paper being read, one is in front of the readers; alone it still is not.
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
#: How long before or after a file another is saved to go with it; and how large a paper that is no email may be and
#: still go: its bytes as listed, and its text once read (``view``), no longer than the readers are shown one message
#: of whole (packs/law_ca/negotiation/batches.py ``LONG``).
NEAR = dt.timedelta(hours=1)
NEAR_BYTES, NEAR_CHARS = 2_000_000, 30_000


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
    """The live emails and small papers the reader handles among ``files`` saved within ``NEAR`` of one of ``anchors``:
    the emails, then the papers, each the nearest first. A listing that gives no size is of a small one."""
    at = [t for a in anchors if (t := saved_at(a))]
    found = []
    for f in files:
        email = extension(f) in EMAILS
        fits = email or (extension(f) in EXTENSIONS and int(f.get("size") or 0) <= NEAR_BYTES)
        when = saved_at(f) if fits and not f.get("deleted") else None
        if when and at and (gap := min(abs(when - t) for t in at)) <= NEAR:
            found.append((not email, gap, str(f.get("id") or ""), f))
    return [x[-1] for x in sorted(found, key=lambda x: x[:-1])]


__all__ = ["EMAILS", "EXTENSIONS", "NAME", "NEAR", "NEAR_CHARS", "extension", "full_name", "near", "saved_at", "select"]
