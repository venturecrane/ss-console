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


def surnames_named(doc: str, who: tuple[set[str], set[str], str | None]) -> str:
    """The client's surnames the whole document names, as one short string.

    ``foreign_identity.findings`` looks for the client's surname in its
    ``context``; handing it the whole document scanned the document once per
    first-name-only "Patient:" line, which is quadratic in the document's size.
    This string answers the same question (is a surname named anywhere in the
    document) and is computed once per document."""
    return " ".join(sorted(s for s in who[0] if re.search(rf"(?i)(?<![A-Za-z]){re.escape(s)}(?![A-Za-z])", doc)))


def signals(text: str, doc: str, who: tuple[set[str], set[str], str | None]) -> dict[str, Any]:
    """``doc``: the document's :func:`surnames_named` (any text naming them works)."""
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


# ---- a second copy of a document --------------------------------------------------------------
#: Consecutive pages that must repeat an earlier run of the same exhibit, page
#: for page and in order, with identical content (the page's drawing
#: instructions and the bytes of every picture it draws), to be a second copy
#: of that run. WHY (2026-12-01): the first rule called any page whose TEXT
#: repeated an earlier page a duplicate, and a $0 replay on six matters found
#: it dropping 316 pages the hand-built key kept: medical records repeat a
#: form's text across visits (templated pages, header-only pages, signature
#: pages), so the same words are not the same page. The key's own duplicate is
#: a second scan of the same document: a whole file, or a long run, repeated.
#: Five because a repeated page or a short repeated form packet (two to four
#: static pages given at each visit) is the client's record and stays; a run
#: of five or more identical pages in the same order is a reprint or a rescan.
DUPLICATE_RUN = 5


def duplicates(rows: list[dict[str, Any]], prints: dict[int, str]) -> set[int]:
    """Rows that are a second copy, per exhibit, in Index order: every page of
    a file whose bytes (``sha256``) or whose page contents, all of them, in
    order, repeat an earlier file's; and every page of a run of
    :data:`DUPLICATE_RUN` or more consecutive pages of one file that repeats an
    earlier run page for page. ``prints``: row index -> the page's content
    fingerprint; a row without one (a Word file) never matches by content and
    breaks a run. Text is never compared: a page whose words repeat an earlier
    page's is kept. One pass with dictionaries: linear in the pages."""
    out: set[int] = set()
    files: dict[tuple[str, str], list[int]] = {}
    for i, r in enumerate(rows):
        files.setdefault((str(r["letter"]), str(r["id"])), []).append(i)
    seen_sha: set[tuple[str, str]] = set()
    seen_seq: set[tuple[str, tuple[str, ...]]] = set()
    for (letter, _fid), idx in files.items():
        sha = str(rows[idx[0]].get("sha256") or "")
        seq = tuple(prints.get(i, "") for i in idx)
        whole = (sha and (letter, sha) in seen_sha) or (all(seq) and (letter, seq) in seen_seq)
        if whole:
            out.update(idx)
        if sha:
            seen_sha.add((letter, sha))
        if all(seq):
            seen_seq.add((letter, seq))
    out |= _runs(rows, prints)
    return out


def _runs(rows: list[dict[str, Any]], prints: dict[int, str]) -> set[int]:
    """Runs of :data:`DUPLICATE_RUN` or more pages repeating an earlier run.

    For each page, the earlier page it repeats is the one after the page the
    previous page repeated, when that one has the same print and lies in the
    same file (the run goes on); else the first page with that print (a run
    may start). A run never continues across files, on either side."""
    out: set[int] = set()
    first: dict[tuple[str, str], int] = {}
    match: dict[int, int] = {}
    length: dict[int, int] = {}

    def same_file(a: int, b: int) -> bool:
        return rows[a]["id"] == rows[b]["id"] and rows[a]["letter"] == rows[b]["letter"]

    def close(end: int) -> None:
        n = length.get(end, 0)
        if n >= DUPLICATE_RUN:
            out.update(range(end - n + 1, end + 1))

    for i in range(len(rows)):
        fp = prints.get(i)
        q = match.get(i - 1) if i and same_file(i - 1, i) else None  # the page the previous page repeats
        if fp is None:
            if i:
                close(i - 1)
            continue
        key = (str(rows[i]["letter"]), fp)
        if q is not None and q + 1 < i and same_file(q + 1, q) and prints.get(q + 1) == fp:
            match[i], length[i] = q + 1, length[i - 1] + 1
        else:
            if i:
                close(i - 1)
            if key in first:
                match[i], length[i] = first[key], 1
        first.setdefault(key, i)
    if rows:
        close(len(rows) - 1)
    return out
