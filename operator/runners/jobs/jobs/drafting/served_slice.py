"""A served set's requests, sliced and numbered by code (the ``find`` stage's half).

Split from ``served_find`` (2026-11-20) when the replay's fixes took that module
past the 500-line ceiling; the finder calls :func:`slice_requests` with a
document's pages. Every shape here was measured on real served sets: labelled
"<label> NO. n" requests, a bare "n." run under the section heading (the number
alone on its line with the text below in 4 of 5), blank "RESPONSE:" lines,
pleading-paper margin numbers, and a running header or footer on every page.
"""

from __future__ import annotations

import re

from .served import LABEL_END, SET_TYPES

#: "PARTY:", "PARTIES:", or both as one label, "PARTY/PARTIES:" (measured 2026-11-30: both
#: of a real job's request-for-production sets print it so, and were never found).
_PARTY = r"PART(?:Y|IES)(?:[ \t]*/[ \t]*PART(?:Y|IES))?"
#: THE party-line vocabulary, one table: the word before PARTY on each side's
#: line (measured 2026-11-20: half the real sets say REQUESTING). A first-page
#: line shaped like a party line whose word is not here is held for SMD, never
#: skipped (``served_holds.unread_paper``).
PARTY_WORDS = {"asking": ("PROPOUNDING", "REQUESTING", "DEMANDING"), "responding": ("RESPONDING",)}


#: The role words a caption's party value opens with.
_ROLE = r"(?:CROSS-?)?(?:PLAINTIFFS?|DEFENDANTS?|COMPLAINANTS?|PETITIONERS?|RESPONDENTS?)"
#: Between the side's word and PARTY: spaces, or a break onto the next line.
_GAP = r"(?:[ \t]+|[ \t]*\n[ \t]*)"


def _party_line(side: str) -> re.Pattern[str]:
    """THE one reader of a party line, for both sides and every caller: "PROPOUNDING
    PARTY:" in any case, or the label in the capitals a caption prints with no colon
    ("PROPOUNDING PARTIES  Defendant X", measured 2026-12-03: a real set's asking line
    printed so beside a RESPONDING line with one, and the set was never found). The word
    and PARTY may break over two lines; the party may follow on the next line
    (``served_page._value``). A no-colon label is a line only when a caption's gap
    (two spaces, a tab, the line's end) or a role word follows it: prose never is
    ("Responding Party shall", "RESPONDING PARTY'S COUNSEL", "RESPONDING PARTY, X, AND",
    "RESPONDING PARTY SHALL ANSWER")."""
    words = "|".join(PARTY_WORDS[side])
    colon = rf"(?i:(?:{words}){_GAP}{_PARTY})[ \t]*:"
    bare = rf"(?:{words}){_GAP}{_PARTY}(?=[ \t]{{2,}}|\t|[ \t]*$|[ \t]+(?i:{_ROLE})\b)"
    return re.compile(rf"(?m)^[ \t]*(?:{colon}|{bare})[ \t]*(.*)$")


RESPONDING = _party_line("responding")
ASKING = _party_line("asking")
#: Any line shaped like a party line: one or two capitalised words, PARTY or PARTIES, a colon.
PARTY_SHAPED = re.compile(
    rf"(?m)^[ \t|]*([A-Z][A-Z'’&-]{{1,20}}(?:[ \t]+[A-Z][A-Z'’&-]{{1,20}})?)[ \t]+{_PARTY}[ \t]*:"
)
#: The closed title list, upper case as a caption prints it (never body prose).
TITLES = {
    "form_interrogatories": r"FORM\s+INTERROGATOR(?:Y|IES)",
    "special_interrogatories": r"SPECIAL(?:LY\s+PREPARED)?\s+INTERROGATOR(?:Y|IES)",
    "requests_for_production": r"(?:REQUESTS?|DEMANDS?)\s+FOR\s+(?:THE\s+)?(?:PRODUCTION|INSPECTION)",
    "requests_for_admission": r"REQUESTS?\s+FOR\s+ADMISSIONS?",
}
TITLE = {k: re.compile(v) for k, v in TITLES.items()}
_LABELLED = re.compile(
    r"(?im)^[\W_]*(?:SPECIAL(?:LY\s+PREPARED)?\s+)?(?:INTERROGATORY|REQUEST\s+FOR\s+(?:PRODUCTION(?:\s+OF\s+DOCUMENTS)?"
    r"|ADMISSION)|DEMAND\s+FOR\s+(?:PRODUCTION|INSPECTION))\s+NO\.?\s*(\d+)" + LABEL_END + r"\s*[:.)]?"
)
#: The short label "REQUEST NO. n:" a production or admission set may print
#: (measured 2026-11-26: a real 20-request RFP), a label only in a set its title
#: already typed as one of those, under the same number-ends-it rule.
_SHORT = re.compile(r"(?im)^[\W_]*REQUEST\s+NO\.?\s*(\d+)" + LABEL_END + r"\s*[:.)]?")
_SHORT_KINDS = ("requests_for_production", "requests_for_admission")
#: A bare request number: "15. Text" or "15." alone on its line with the text
#: below (measured 2026-11-20: 4 of 5 real text sets). A space or the line end
#: must follow the period, so a split citation ("4.1.") never counts.
_BARE = re.compile(r"(?m)^[ \t]*(\d{1,3})[ \t]*[.)](?:[ \t]+(?=\S)|[ \t]*$)")
_END = re.compile(r"(?m)^[ \t]*(?:DATED|Dated)\b|^[ \t]*PROOF\s+OF\s+SERVICE\b")
#: A blank response line some served sets print after each request.
_BLANK_RESPONSE = re.compile(r"(?im)^[\W_]*RESPONSE(?:\s+TO\s+[^\n:]{0,80})?\s*:\s*$\n?")
_MARGIN = re.compile(r"(?m)^[ \t]*\d{1,2}[ \t]*$\n?")


def running_lines(pages: dict[int, str]) -> set[str]:
    """The lines a paper repeats on most of its pages: its running header and
    footer (measured 2026-11-20: the paper's title in capitals, which landed
    inside every request crossing a page). Never a request's own number line."""
    if len(pages) < 3:
        return set()
    seen: dict[str, int] = {}
    for t in pages.values():
        for ln in {x.strip() for x in t.splitlines()}:
            if sum(c.isalpha() for c in ln) >= 4 and not (_LABELLED.match(ln) or _BARE.match(ln)):
                seen[ln] = seen.get(ln, 0) + 1
    return {ln for ln, n in seen.items() if n * 2 > len(pages)}


def _heads_a_run(lines: list[str], i: int) -> bool:
    nxt = next((x for x in lines[i + 1 :] if x.strip()), "")
    m = _BARE.match(nxt)
    return bool(m and m.group(1) == "1")


def _clean(text: str, running: set[str] | None = None) -> str:
    if running:
        lines = text.split("\n")
        text = "\n".join(x for i, x in enumerate(lines) if x.strip() not in running or _heads_a_run(lines, i))
    return _MARGIN.sub("", _BLANK_RESPONSE.sub("", text))


def _bare_start(body: str, kind: str) -> tuple[int, bool]:
    """Where the bare-numbered run begins: past the last section heading (a
    short title line) that a "1." line follows; with none, past the last such
    heading any numbered line follows (a later set continuing an earlier one's
    numbering, "26."; 2026-11-30); with no heading the title list knows, the one
    "1." from which every numbered line to the end is one unbroken run
    (2026-12-03: a production set's requests under "DOCUMENT PRODUCTION" were
    read together with its numbered definitions); else the start of the body.
    The flag: the start is that located run, so a sub-list inside the last
    request may have won it (``LOCATED``: a count no read gives is no count)."""
    best = later = 0
    for m in TITLE[kind].finditer(body):
        line_end = body.find("\n", m.end())
        line = body[body.rfind("\n", 0, m.start()) + 1 : line_end if line_end >= 0 else len(body)]
        first = _BARE.search(body, m.end())
        if len(line.strip()) <= 80 and "SET" not in line.upper().split() and first:
            at = line_end if line_end >= 0 else len(body)
            best, later = (at, later) if first.group(1) == "1" else (best, at)
    if best or later:
        return best or later, False
    at = _whole_run(body)
    return at, at > 0


#: A bare run whose start no heading marked: code located it (``_bare_start``).
LOCATED = "bare-located"


def _whole_run(body: str) -> int:
    marks = list(_BARE.finditer(body))
    nums = [int(m.group(1)) for m in marks]
    runs = [m.start() for i, m in enumerate(marks) if nums[i:] == list(range(1, len(nums) - i + 1))]
    return runs[0] if runs else 0


def _body(pages: dict[int, str]) -> tuple[str, re.Match[str] | None]:
    """The paper's text after its RESPONDING line, cleaned, and where its
    requests end (its "Dated" line or proof of service; None: no end found)."""
    text = "\n".join(pages[n] for n in sorted(pages))
    head = RESPONDING.search(text)
    body = _clean(text[head.end() if head else 0 :], running_lines(pages))
    return body, _END.search(body)


def run_ends(pages: dict[int, str], next_number: int) -> bool:
    """The requests provably end where the slice ends them: a "Dated" line or a
    proof of service follows them, and after it no labelled request and no
    request numbered ``next_number`` (the one after the run's last) appears."""
    body, end = _body(pages)
    if end is None:
        return False
    tail = body[end.start() :]
    return not _LABELLED.search(tail) and all(int(m.group(1)) != next_number for m in _BARE.finditer(tail))


def slice_requests(pages: dict[int, str], kind: str) -> tuple[str, str]:
    """(the requests as ``served.numbering`` reads them, ``labelled`` | ``bare`` | ``LOCATED`` | "").

    Labelled ("<label> NO. n") text is kept as served; a bare "n." run is
    labelled with the set's own request label, each request's words as served.
    A blank "RESPONSE:" line after a request is stripped either way."""
    body, end = _body(pages)
    body = body[: end.start()] if end else body
    lab = list(_LABELLED.finditer(body))
    if not lab and kind in _SHORT_KINDS:
        lab = list(_SHORT.finditer(body))
    if lab:
        return body[lab[0].start() :].strip(), "labelled"
    start, located = _bare_start(body, kind)
    marks = list(_BARE.finditer(body, start))
    if not marks:
        return "", ""
    label = SET_TYPES[kind][1]
    items = [
        f"{label} NO. {m.group(1)}: " + " ".join(body[m.end() : (marks[i + 1].start() if i + 1 < len(marks) else len(body))].split())
        for i, m in enumerate(marks)
    ]  # fmt: skip
    return "\n\n".join(items), LOCATED if located else "bare"
