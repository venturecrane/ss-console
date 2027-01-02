"""Whose page and what kind of page, by code: the rules ``exhibits.read_pages`` applies.

Split from ``exhibits`` to keep each module under the file ceiling; the module
docstring there states the rules in order. Nothing here opens a file or calls
a model: every function takes page text.
"""

from __future__ import annotations

import re
from typing import Any

from . import exhibit_firm_pages as FP

# ---- what kind of page (code half) ----------------------------------------------------------
# KEEP BY DEFAULT. Each leave-out rule below is narrow and comes from the
# class-by-class comparison of this code with the hand-corrected exhibit sets
# of six matters (2026-12-02, 11,191 pages): the hand kept 92% of all pages
# and 298 of 439 documents whole, and removed a few recurring kinds that a
# narrow text rule decides with 0 to 2 exceptions each. Kinds that need
# judgment (correspondence, firm letterhead, request letters, firm-internal
# paper: the same text sits on 55 pages the hand kept) are kept and named
# for review, never left out by code.
#: How many lines from the top a title or envelope line is looked for in.
TOP_LINES = 6
#: A fax transmittal: its title is a whole line near the top. WHY: the old
#: rule matched a transmittal word anywhere in the first 600 characters and
#: took out 3 letter pages the hand kept (a letter that mentions a fax).
_FAX_TITLE = re.compile(
    r"(?i)^\W*(?:fax|facsimile)(?:\s+(?:cover|transmittal))?(?:\s+sheet)?\W*$|^\W*(?:cover|transmittal)\s+sheet\W*$"
)
#: A bare "Fax" or "Facsimile" line is a letterhead's label, not a title, when
#: it ends in a colon or the next line is a number. WHY (rehearsal 2,
#: 2026-12-02): a letter page whose letterhead puts "Fax:" on its own line,
#: with no greeting or closing on that page, was left out as a cover sheet.
_BARE_FAX = re.compile(r"(?i)^\W*(?:fax|facsimile)\W*$")
_NUMBER_LINE = re.compile(r"^[\d\s().+\-]{7,}$")
#: A records vendor's own paper (its order sheet, its word-index sentence) is
#: left out by the FIRM's page rules (``exhibit_firm_pages``): the vendor's
#: words are the firm's to name, so this repo carries none of them.
#: An e-signature envelope line at the top of the page (7 authorization pages,
#: 0 kept by the hand), and the exact form title (3 pages, 1 kept by the hand).
#: WHY narrow: a wide "authorization" or "HIPAA" match hit 25 hand-kept pages.
_ESIGN = re.compile(r"(?i)^\W*docusign\s+envelope\s+id\s*:\s*[0-9a-f]{8}-")
_AUTH_TITLE = re.compile(r"(?i)\bauthori[sz]ation\s+for\s+(?:the\s+)?use\s+(?:and|or|and/or)\s+disclosure\b")
#: A page that says it is intentionally blank (5 pages, 0 kept by the hand).
_BLANK = re.compile(r"(?i)\bintentionally\s+(?:left\s+)?blank\b")
#: A page saying so with more words than this is a record page ending "the
#: rest of this page intentionally left blank", and stays. (A guard of ours,
#: not measured: the five pages measured were near-empty.)
BLANK_WORDS = 60
#: A page counter of a print footer or a fax banner ("Page 3 of 9", "P.003/009").
_PAGE_COUNT = re.compile(r"(?i)\bpage\s+\d+\s+of\s+\d+\b|\bp\.?\s*\d+\s*/\s*\d+\b")
#: A blank page that still prints its header or footer has at most this many lines.
HEADER_ONLY_LINES = 3
#: An invoice billed to the firm (5 vendor pages, 0 kept by the hand): kept
#: and named for review, never left out by code, because a lien provider's
#: bill for the client's treatment is billed to the firm too (re-read
#: 2026-12-02). A records vendor's invoice leaves by the firm's page rules.
_BILL_TO = re.compile(r"(?i)\bbill(?:ed)?\s+to\b")
_INVOICE = re.compile(r"(?i)\binvoice\b")
#: A word index whose own heading says so. A vendor's index sentence and
#: code-list titles are the firm's page rules (``exhibit_firm_pages``).
#: WHY not the number-pair layout: it matched none of the 71 index pages.
_INDEX_HEAD = re.compile(r"(?im)^\s*(?:word\s+index|concordance)\b")
#: A question-and-answer line of a transcript. Two pages of a document with
#: such lines make the whole document a recorded statement (15 pages, 0 kept
#: by the hand; its title page has none, so the rule is on the document).
_Q = re.compile(r"(?m)^\s*Q[.:]\s")
_A = re.compile(r"(?m)^\s*A[.:]\s")
TRANSCRIPT_LINES = 2
#: A letter's own words, for naming a kept page for review (never a leave-out).
_LETTER = re.compile(r"(?im)^\s*(?:dear\b|sincerely\b|very truly yours\b|yours truly\b)")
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
    from document_deliverables.matter_file.papers.readable import _HEADER_LINE

    lines = [_norm(x) for x in _HEADER_LINE.sub("", text).splitlines()]
    return " | ".join(x for x in lines if x)[:400] if lines else ""


def _head_line(text: str) -> str:
    """The page's first heading line, when it is words (a provider's form title)."""
    first = heading(text).split(" | ")[0].casefold()
    return first if len(first) >= 12 and len(re.findall(r"[a-z]{2,}", first)) >= 2 else ""


def _firm_named(text: str, firm: str) -> bool:
    return bool(firm) and firm in _norm(text).replace("&", "and").casefold()


def _top(text: str) -> list[str]:
    return [x.strip() for x in text.splitlines() if x.strip()][:TOP_LINES]


def kind_of(text: str, firm: str, firm_rules: tuple[FP.PageRule, ...] = ()) -> str:
    """A text page's kind; ``record`` when no rule matches. The firm's own
    page rules come first (``exhibit_firm_pages``); then the leave-out kinds
    (``cover``, ``authorization``, ``blank``, ``vendor_index``) are each one
    narrow rule above; ``invoice``, ``firm_paper`` and ``correspondence`` are
    kept and named for review (``exhibits.REVIEW``)."""
    named = FP.class_of(text, firm_rules)
    if named:
        return named
    top = _top(text)
    letter = bool(_LETTER.search(text))
    if _fax_title(top) and not letter:
        return "cover"
    if any(_ESIGN.match(x) for x in top[:3]) or _AUTH_TITLE.search(" ".join(top)):
        return "authorization"
    if _BLANK.search(text) and len(text.split()) <= BLANK_WORDS:
        return "blank"
    if _INVOICE.search(text) and _billed_to_firm(text, firm):
        return "invoice"
    if _INDEX_HEAD.search("\n".join(top)):
        return "vendor_index"
    if _firm_named(text, firm):
        return "firm_paper"
    return "correspondence" if letter else "record"


def _fax_title(top: list[str]) -> bool:
    for i, x in enumerate(top):
        if not _FAX_TITLE.match(x):
            continue
        label = _BARE_FAX.match(x) and (x.rstrip().endswith(":") or
                                        (i + 1 < len(top) and _NUMBER_LINE.match(top[i + 1])))  # fmt: skip
        if not label:
            return True
    return False


def _billed_to_firm(text: str, firm: str) -> bool:
    m = _BILL_TO.search(text)
    return bool(m) and _firm_named(text[m.end() : m.end() + 200], firm)


def header_only(text: str) -> bool:
    """A page whose only words are a print footer or a fax banner (each line one
    such line, one of them a page counter): a blank page. WHY (rehearsal 2,
    2026-12-02): a blank page whose footer carried the client's name and page
    counter was confirmed the client's and kept, unnamed; the blank check
    looked for no text at all. A line with any other words keeps the page."""
    from document_deliverables.matter_file.papers.readable import _HEADER_LINE

    lines = [x for x in text.splitlines() if x.strip()]
    return (0 < len(lines) <= HEADER_ONLY_LINES and all(_HEADER_LINE.fullmatch(x) for x in lines)
            and any(_PAGE_COUNT.search(x) for x in lines))  # fmt: skip


def transcript(text: str) -> bool:
    """A page with question-and-answer lines (``recorded_statement``, by document)."""
    return len(_Q.findall(text)) >= TRANSCRIPT_LINES and len(_A.findall(text)) >= TRANSCRIPT_LINES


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


def _full_name(sur: set[str], firsts: set[str]) -> re.Pattern[str] | None:
    """The client's first name and surname together, either order ("Jane Doe",
    "Jane Q. Doe", "DOE, JANE"), as a WHOLE name: a hyphen or apostrophe
    continues a name, so "Jane Doe-Smith" and "Smith-Doe, Jane" are not the
    client (review round 9). None without both."""
    if not sur or not firsts:
        return None
    f = "|".join(re.escape(w) for w in sorted(firsts))
    s = "|".join(re.escape(w) for w in sorted(sur))
    return re.compile(
        rf"(?i)(?<![A-Za-z'-])(?:(?:{f})\s+(?:[A-Za-z]\.?\s+)?(?:{s})|(?:{s})\s*,\s*(?:{f})(?:\s+[A-Za-z]\.?)?)(?![A-Za-z'-])"
    )


#: Words that tie a page to a person other than its subject: anyone named
#: beside them is a relative, a payer, a companion or a copy's recipient. The
#: shared ``RELATIVE`` list, and these (review round 9, 2026-12-02).
NOT_SUBJECT = re.compile(r"(?i)\b(?:guardian|responsible|accompanied|son|daughter|child|husband|wife|cc|referred)\b")
#: A top line that names its subject: "Name:", "Patient:" or "Re:" before a
#: name, or a name alone ("DOE, JANE", "Jane Q. Doe").
_SUBJECT_LABEL = re.compile(r"(?i)^(?:re|name|patient(?:\s+name)?)\s*[:#]\s*")
#: A heading in "LAST, FIRST" form: another person's when it is not the client.
_LAST_FIRST = re.compile(r"^[A-Z][A-Za-z'-]+,\s*[A-Z][A-Za-z'-]+(?:\s+[A-Z]\.?)?$")
#: After the subject's name on its line: nothing, or a gap, punctuation or a label.
_NAME_ENDS = re.compile(r"^(?:\s*$|\s*[,;:|(]|\s{2,}|\s+(?:DOB|D\.O\.B|MRN|Date|Age|Sex)\b)", re.I)


def _subject(text: str, full: re.Pattern[str] | None) -> tuple[bool, bool]:
    """(the client is this page's own subject, another person is): the client's
    whole name in a Patient label or alone as a top line's name (after an
    optional Name/Patient/Re label); another name in either place makes the
    page another person's subject. A name anywhere else (cc, referred by,
    responsible party) is neither (review round 9, 2026-12-02)."""
    from ..medchron.gates.foreign_identity import PATIENT_LABEL

    mine = other = False
    for m in PATIENT_LABEL.finditer(text):
        if full and full.search(m.group(1)):
            mine = True
        else:
            other = True
    for line in _top(text):
        rest = _SUBJECT_LABEL.sub("", line)
        labelled = rest != line
        m = full.match(rest) if full else None
        if m and _NAME_ENDS.match(rest[m.end() :]):
            mine = True
        elif _LAST_FIRST.match(rest) or (labelled and re.match(r"[A-Z][A-Za-z'-]+[ ,]+[A-Z]", rest)):
            other = True
    return mine, other


def signals(text: str, doc: str, who: tuple[set[str], set[str], str | None]) -> dict[str, Any]:
    """``doc``: the document's :func:`surnames_named` (any text naming them works)."""
    from ..medchron.gates.foreign_identity import RELATIVE, findings

    sur, firsts, dob = who
    found = findings(text, sur, {dob} if dob else set(), firsts, context=doc)
    named = any(re.search(rf"(?i)(?<![A-Za-z]){re.escape(w)}(?![A-Za-z])", text) for w in sur | firsts)
    mine, other = _subject(text, _full_name(sur, firsts))
    return {
        "subject": mine,
        "other_subject": other,
        "relative": bool(RELATIVE.search(text) or NOT_SUBJECT.search(text)),
        "other_dob": any(f.startswith("a date of birth") for f in found),
        "client_dob": bool(dob) and dob in _dobs(text) and named,
        "conflict": any(f.startswith("a patient name") for f in found),
        "named": named,
        "mrns": {re.sub(r"[^A-Z0-9]", "", m.upper()) for m in _MRN.findall(text)},
        "head": _head_line(text),
    }


def whose(rows: list[dict[str, Any]], sig: dict[int, dict[str, Any]]) -> None:
    """Fill ``whose`` on every text row: dates of birth, then record numbers
    learned from those pages, then a heading shared with a client page.

    A page with another date of birth is another person's only when it does
    not name the client; one that names the client is ``unconfirmed`` and
    looked at (WHY, review 2026-12-02: one mistyped date of birth on a client
    page made it another person's, and its record number then carried every
    page of the client's document with it)."""
    for i, s in sig.items():
        rows[i]["whose"] = (
            ("unconfirmed" if s["named"] else "other") if s["other_dob"]
            else "client" if s["client_dob"] and not s["conflict"] else None
        )  # fmt: skip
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
    # A page naming another person inside a document the client's pages
    # dominate is the look's to decide, never code's (4 such pages kept by the
    # hand: a record may name someone else and still be the client's).
    per: dict[str, list[int]] = {}
    for i in sig:
        per.setdefault(str(rows[i]["id"]), []).append(i)
    for idx in per.values():
        mine_n = sum(rows[i]["whose"] == "client" for i in idx)
        if 2 * mine_n > len(idx):
            for i in idx:
                if rows[i]["whose"] == "other":
                    rows[i]["whose"] = "unconfirmed"
    for idx in per.values():
        _neighbours(rows, sig, idx, mine)


def _neighbours(rows: list[dict[str, Any]], sig: dict[int, dict[str, Any]], idx: list[int], mine: set[str]) -> None:
    """A page code left unconfirmed is the client's, with no look, when all hold:

    1. a POSITIVE match: the client's whole name is the page's own subject
       (``subject``: in a Patient label, or as the name of one of its top
       lines), and no other person is (``other_subject``); then, as a second
       guard, the page names no relative, payer, companion or copy recipient
       (``relative``), and carries no other date of birth, no other patient's
       name and no record number but the client's. The client's name anywhere
       else on a page (cc, referred by, responsible party) never qualifies it.
       WHY (review rounds 8 and 9): a rule that took any one name, then any
       place the full name appeared, kept another person's page twice; when
       in doubt the page gets a look;
    2. the nearest page before it and the nearest page after it in the same
       file that code tied to someone are both the client's;
    3. no page of the file shows anyone else (another date of birth or
       patient's name, or a page code made another person's);
    4. it carries no picture code did not read (``pic``): a handwritten or
       stamped label inside a picture is not in the text code read.

    WHY (rehearsal 2, 2026-12-02): looks on typed pages naming the client
    without a date of birth were up to 436 a matter. What it risks: another
    person's page that names the client, carries no identifier of its own, and
    sits between the client's pages of a file where no page shows anyone else
    is kept as the client's unlooked. A page naming no one is still looked at."""
    if any(sig[i]["other_dob"] or sig[i]["conflict"] or rows[i]["whose"] == "other" for i in idx):
        return
    anchors = [i for i in idx if rows[i]["whose"] == "client"]
    if not anchors:
        return
    first, last = min(anchors), max(anchors)
    for i in idx:
        s = sig[i]
        plain = s.get("subject") and not s.get("other_subject") and not s.get("relative")
        if rows[i]["whose"] != "unconfirmed" or not plain or s.get("pic") or not s["mrns"] <= mine:
            continue
        if first < i < last:
            rows[i]["whose"] = "client"
            rows[i]["by_neighbours"] = True


# ---- a second copy of a document --------------------------------------------------------------
def duplicates(rows: list[dict[str, Any]], prints: dict[int, str], sigs: dict[int, str | None]) -> set[int]:
    """Rows that are a second copy, per exhibit, in Index order: every page of
    a file whose bytes (``sha256``) equal an earlier file's, or whose pages,
    all of them in order, carry both the same page-image fingerprints
    (``prints``: row index -> the page's content fingerprint) and the same
    words (``sigs``: row index -> ``matter.page_sig.text_sig``, the
    chronology's same-page test) as an earlier whole file's. A page with no
    fingerprint (a Word file) or no text signature (a scan, a near-empty page)
    never matches, so two image-only files that look alike are both kept.
    WHY (2026-12-02): repeated pages are the client's record. A run of five
    identical pages took out 10 pages the hand kept, and 316 pages whose text
    repeats an earlier page were kept by the hand; only a whole repeated
    document was a second copy. Rehearsal 5 (2026-12-02): a 10-page scan whose
    fingerprints matched an earlier scan, with no text on either and not the
    same bytes, was left out; the hand kept both."""
    out: set[int] = set()
    files: dict[tuple[str, str], list[int]] = {}
    for i, r in enumerate(rows):
        files.setdefault((str(r["letter"]), str(r["id"])), []).append(i)
    seen_sha: set[tuple[str, str]] = set()
    seen_seq: set[tuple[str, tuple[str, ...], tuple[str, ...]]] = set()
    for (letter, _fid), idx in files.items():
        sha = str(rows[idx[0]].get("sha256") or "")
        seq = tuple(prints.get(i, "") for i in idx)
        words = tuple(sigs.get(i) or "" for i in idx)
        same = all(seq) and all(words)
        if (sha and (letter, sha) in seen_sha) or (same and (letter, seq, words) in seen_seq):
            out.update(idx)
        if sha:
            seen_sha.add((letter, sha))
        if same:
            seen_seq.add((letter, seq, words))
    return out
