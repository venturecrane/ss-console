"""Propounded discovery: which sets a request asks for.

**One document per set.** An attorney's email often asks for several sets at
once ("RFA Set One, RFP Set One and SROGs Set One"). Each set is its own paper,
served on its own, with its own caption, signature block and proof of service.
``variants`` reads, from the request's own words, which sets those are.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: (key, label used in file names and instructions, the request's words for it).
VARIANTS: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    (
        "special_interrogatories",
        "Special Interrogatories",
        re.compile(r"(?i)\bspecial(?:ly\s+prepared)?\s+interrogator(?:y|ies)\b|\bs\.?\s?rogs?\b|\bsprogs?\b"),
    ),
    (
        "requests_for_admission",
        "Requests for Admission",
        re.compile(r"(?i)\brequests?\s+for\s+admissions?\b|\brfas?\b"),
    ),
    (
        "requests_for_production",
        "Requests for Production",
        re.compile(
            r"(?i)\brequests?\s+for\s+(?:the\s+)?production\b|\brequests?\s+to\s+produce\b|\brfp(?:d?s?)\b|\brpds?\b|"
            r"\bdocument\s+requests?\b|\brequests?\s+for\s+documents\b"
        ),
    ),
)
#: The label each variant's requests carry (the format check's label styles).
LABELS = {
    "special_interrogatories": re.compile(r"(?im)^\W*SPECIAL INTERROGATORY NO\.?\s*\d+"),
    "requests_for_admission": re.compile(r"(?im)^\W*REQUEST FOR ADMISSION NO\.?\s*\d+"),
    "requests_for_production": re.compile(r"(?im)^\W*REQUEST FOR PRODUCTION(?: OF DOCUMENTS)? NO\.?\s*\d+"),
}


@dataclass(frozen=True)
class Unit:
    key: str
    label: str
    #: The party this set is served on, when the request serves several (parties.py).
    party: str | None = None


def variants(request: str) -> list[Unit]:
    """The propounded sets the request names, in the order it names them.
    Empty when it names none (the compose asks, or drafts the one it can)."""
    hits = []
    for key, label, pat in VARIANTS:
        m = pat.search(request or "")
        if m:
            hits.append((m.start(), Unit(key, label)))
    return [u for _pos, u in sorted(hits, key=lambda h: h[0])]


#: ``drafting-firm.yaml``'s section naming the sets a request that names none
#: means: ``discovery_defaults: {sets: [<variant key>, ...]}``. The firm's
#: input, never a constant here; absent, such a request drafts the one set it
#: describes, as it always did (``served_plan._plan``).
DEFAULTS_KEY = "discovery_defaults"


def validate_defaults(body: object) -> list[str]:
    """``discovery_defaults``'s closed shape: ``{sets: [variant keys, no repeats]}``."""
    keys = [k for k, _label, _pat in VARIANTS]
    if not isinstance(body, dict) or set(body) != {"sets"}:
        return [f"{DEFAULTS_KEY}: expected exactly {{sets: [one or more of {keys}]}}"]
    got = body["sets"]
    if not isinstance(got, list) or not got or not all(isinstance(x, str) for x in got):
        return [f"{DEFAULTS_KEY}.sets: expected a list of one or more of {keys}"]
    out = [f"{DEFAULTS_KEY}.sets: {x!r} is not one of {keys}" for x in got if x not in keys]
    if len(set(got)) != len(got):
        out.append(f"{DEFAULTS_KEY}.sets: a set is named twice")
    return out


def kinds_in(doc: str) -> list[str]:
    """The variants whose request labels a document carries."""
    return [k for k, pat in LABELS.items() if pat.search(doc)]


# ---- defined terms ------------------------------------------------------------------------


# ---- one front matter across the sets of one request ---------------------------------------
#
# The sets one request asks for are served together on the same party: the
# attorney block, the signature block and every term they share mean the same
# thing in each. On 2026-10-13 three sets drafted by three composes defined
# LOCATION three ways and printed the attorney block in two wordings. The
# first set finished is the canon; each later set is aligned to it by code
# before its gate (``finish._gate``), and told it before its compose.


# ---- the compound marker names the variant's own section -------------------------------


# ---- the Dated line --------------------------------------------------------------------


# ---- what the pipeline itself may leave, and the set number the request states ----------


# ---- the court's particulars the record carries -----------------------------------------
