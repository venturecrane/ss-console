"""Whose page and what kind of page, by code: the rules ``exhibits.read_pages`` applies.

Split from ``exhibits`` to keep each module under the file ceiling; the module
docstring there states the rules in order. Nothing here opens a file or calls
a model: every function takes page text.
"""

from __future__ import annotations

import re
from typing import Any

# ---- what kind of page (code half) ----------------------------------------------------------
_COVER = re.compile(r"(?i)\b(?:fax|facsimile)\s+(?:cover|transmittal)\b|\bcover\s+sheet\b|\btransmittal\s+sheet\b")
_AUTH = re.compile(
    r"(?i)\bauthori[sz]ation\b[^\n]{0,40}\b(?:release|disclos|use\s+and\s+disclosure)"
    r"|\bHIPAA\b[^\n]{0,60}\bauthori[sz]ation"
)
_REQUEST = re.compile(
    r"(?i)\brequest(?:ing)?\s+(?:for\s+)?(?:copies\s+of\s+)?(?:the\s+|your\s+)?(?:complete\s+)?"
    r"(?:medical\s+)?(?:records|billing|bills)\b|\bcustodian\s+of\s+records\b|\bplease\s+(?:provide|forward|send)\b"
)
_INDEX_HEAD = re.compile(r"(?im)^\s*(?:word\s+index|concordance)\b")
_INDEX_LINE = re.compile(r"\d+:\d+")
_FIRM_SUFFIX = re.compile(r"(?i)[,\s]+(?:llp|llc|l\.l\.p\.|p\.c\.|pc|apc|a professional (?:law )?corporation)\.?$")

# ---- identifiers --------------------------------------------------------------------------
_MRN = re.compile(
    r"(?i)\b(?:MRN|M\.R\.N\.?|Med(?:ical)?\s*Rec(?:ord)?\s*(?:No\.?|Number|#)|Chart\s*(?:No\.?|Number|#)"
    r"|Patient\s*(?:ID|No\.?|Number|#))\s*[:#]?\s*([A-Z0-9][A-Z0-9\-]{3,})"
)
#: Identifiers counted for the attorney (no redaction): full SSN, driver
#: license, Medicare beneficiary id.
IDS = {
    "ssn": re.compile(r"(?<![\d-])\d{3}-\d{2}-\d{4}(?![\d-])"),
    "driver_license": re.compile(r"(?i)\bdriver'?s?\s*licen[sc]e\s*(?:no\.?|number|#)?\s*[:#]?\s*[A-Z0-9]{5,}"),
    "medicare": re.compile(r"\b[1-9][AC-HJKMNP-RT-Y][AC-HJKMNP-RT-Y0-9]\d-?[AC-HJKMNP-RT-Y][AC-HJKMNP-RT-Y0-9]\d-?"
                           r"[AC-HJKMNP-RT-Y]{2}\d{2}\b"),
}  # fmt: skip


def _norm(t: str) -> str:
    return " ".join((t or "").split())


def firm_name(firm_data: dict[str, Any] | None) -> str:
    firm = (firm_data or {}).get("firm")
    name = str(firm.get("display_name") or "") if isinstance(firm, dict) else ""
    return _FIRM_SUFFIX.sub("", _norm(name).replace("&", "and")).casefold()


def heading(text: str) -> str:
    """The first five lines of the page that are not a fax or print header."""
    from ..matter.readable import _HEADER_LINE

    lines = [_norm(x) for x in _HEADER_LINE.sub("", text).splitlines()]
    return " | ".join(x for x in lines if x)[:400] if lines else ""


def _head_line(text: str) -> str:
    """The page's first heading line, when it is words (a provider's form title)."""
    first = heading(text).split(" | ")[0].casefold()
    return first if len(first) >= 12 and len(re.findall(r"[a-z]{2,}", first)) >= 2 else ""


def kind_of(text: str, firm: str) -> str:
    """A text page's kind by structure; ``record`` when no rule matches."""
    head = text[:600]
    if _COVER.search(head):
        return "cover"
    if _AUTH.search(heading(text)):
        return "authorization"
    if firm and firm in _norm(text).replace("&", "and").casefold() and _REQUEST.search(text):
        return "request_letter"
    lines = [x for x in text.splitlines() if x.strip()]
    if _INDEX_HEAD.search(head) or (
        len(lines) >= 8 and sum(len(_INDEX_LINE.findall(x)) >= 2 for x in lines) >= 0.5 * len(lines)
    ):
        return "vendor_index"
    return "record"


# ---- whose page (code half) -----------------------------------------------------------------
def client(facts: dict[str, Any]) -> tuple[set[str], set[str], str | None]:
    """(surnames, first names, date of birth as MM/DD/YYYY) of the client."""
    names = [str(n) for n in [facts.get("client_name"), *(facts.get("client_names") or [])] if n]
    words = [[w for w in re.findall(r"[A-Za-z'\-]+", n) if w.lower().rstrip(".") not in {"jr", "sr", "ii", "iii"}]
             for n in names]  # fmt: skip
    dob = str(facts.get("client_dob") or "")
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})$", dob)
    return {w[-1] for w in words if w}, {w[0] for w in words if w}, (f"{m[2]}/{m[3]}/{m[1]}" if m else None)


def _dobs(text: str) -> set[str]:
    """Every labelled, real date of birth on the page (relatives' lines skipped)."""
    from ..medchron.gates.foreign_identity import DOB_LABEL, RELATIVE, _norm_dob, placeholder_dob

    out: set[str] = set()
    for line in text.splitlines():
        if RELATIVE.search(line):
            continue
        for m in DOB_LABEL.finditer(line):
            d = _norm_dob(*m.groups())
            if d and not placeholder_dob(*m.groups()):
                out.add(d)
    return out


def signals(text: str, doc: str, who: tuple[set[str], set[str], str | None]) -> dict[str, Any]:
    from ..medchron.gates.foreign_identity import findings

    sur, firsts, dob = who
    found = findings(text, sur, {dob} if dob else set(), firsts, context=doc)
    named = any(re.search(rf"(?i)(?<![A-Za-z]){re.escape(w)}(?![A-Za-z])", text) for w in sur | firsts)
    return {
        "other_dob": any(f.startswith("a date of birth") for f in found),
        "client_dob": bool(dob) and dob in _dobs(text) and named,
        "conflict": any(f.startswith("a patient name") for f in found),
        "mrns": {re.sub(r"[^A-Z0-9]", "", m.upper()) for m in _MRN.findall(text)},
        "head": _head_line(text),
    }


def whose(rows: list[dict[str, Any]], sig: dict[int, dict[str, Any]]) -> None:
    """Fill ``whose`` on every text row: dates of birth, then record numbers
    learned from those pages, then a heading shared with a client page."""
    for i, s in sig.items():
        rows[i]["whose"] = "other" if s["other_dob"] else "client" if s["client_dob"] and not s["conflict"] else None
    mine = {m for i, s in sig.items() if rows[i]["whose"] == "client" for m in s["mrns"]}
    theirs = {m for i, s in sig.items() if rows[i]["whose"] == "other" for m in s["mrns"]}
    mine, theirs = mine - theirs, theirs - mine  # a number on both kinds of page proves nothing
    for i, s in sig.items():
        if rows[i]["whose"] is None and s["mrns"] & theirs:
            rows[i]["whose"] = "other"
        elif rows[i]["whose"] is None and s["mrns"] & mine and not s["conflict"]:
            rows[i]["whose"] = "client"
    other_heads = {s["head"] for i, s in sig.items() if rows[i]["whose"] == "other" and s["head"]}
    client_heads = {(rows[i]["id"], s["head"]) for i, s in sig.items() if rows[i]["whose"] == "client" and s["head"]}
    for i, s in sig.items():
        if rows[i]["whose"] is not None:
            continue
        shared = s["head"] and (rows[i]["id"], s["head"]) in client_heads and s["head"] not in other_heads
        rows[i]["whose"] = "client" if shared and not s["conflict"] else "unconfirmed"
