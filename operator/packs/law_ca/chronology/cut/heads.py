"""A page's head as the cut reads it: furniture, masthead, title, and where a document no date keys starts. $0.

A copy of the old route's page-head rules (``tasks.medchron.visits.sections`` and the top-share reader of
``tasks.medchron.update.noteheading``), unchanged.

* furniture: a line among a page's first EDGE letterhead lines, printed so on at least REPEAT pages of its
  file (or half of a short file's), is page furniture. Only the head of a page: a nurse's signature at the
  foot of many pages is record.
* masthead: a top line on at least MASTHEAD of a file's pages is the facility's name, never a page title.
* a page title: the first top line that is not furniture and carries no digit, all capitals.
* a page with no dated heading whose title names another document than the running section's (not a
  "(continued)" page of it, not a note's own part names) starts a document no date keys.
"""

from __future__ import annotations

import re
from typing import Protocol, Sequence

from packs.law_ca.chronology.cut import signals as S


class PageLike(Protocol):
    """Anything with a page's text; read only, so a frozen page (``sections.Page``) is one."""

    @property
    def text(self) -> str: ...


EDGE, REPEAT = 3, 3
#: A heading line a later section takes from the top of its page: short, and not a sentence.
HEADING_MAX = 80
#: A page's first TOP_LINES inked lines are always its top, however short the page.
TOP_LINES = 8
#: The inked lines in a page's top OWN_SHARE are where its own note's heading sits.
OWN_SHARE = 0.6
TITLE = re.compile(r"^[A-Z][A-Z &/,'()\-.]{3,58}[A-Z)]$")
CONTINUED = re.compile(r"(?i)\bcont(?:inued|'?d|\.)?(?:\b|$)")
#: A title made only of a note's own part names ("ASSESSMENT AND PLAN") heads the next page of the same
#: note, never a new document.
_PART_WORD = (
    r"assessment|plan|impression|findings|examination|exam|physical|history|of|present|illness|hpi|"
    r"review|systems|ros|medications|allergies|diagnos[ie]s|procedure|technique|subjective|objective|"
    r"disposition|ed|hospital|course|recommendations|instructions|chief|complaint|vital|signs|plan of care"
)
NOTE_PART = re.compile(rf"(?i)^(?:(?:{_PART_WORD})(?:\s*(?:and|&|/|,)?\s*))+$")
MASTHEAD = 0.8


def top_lines(text: str) -> list[str]:
    """The inked lines in the top OWN_SHARE of a page."""
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    return lines[: max(1, int(len(lines) * OWN_SHARE))]


def masthead(pages: Sequence[PageLike]) -> frozenset[str]:
    seen: dict[str, int] = {}
    for pg in pages:
        for ln in {t.strip() for t in pg.text.split("\n") if t.strip()}:
            seen[ln] = seen.get(ln, 0) + 1
    return frozenset(ln for ln, n in seen.items() if len(pages) > 1 and n >= MASTHEAD * len(pages))


def page_title(top: list[str], mast: frozenset[str], facility: str | None = None) -> str | None:
    """The page's title, or None (a narrative page, a blank page). The facility's own name on its
    letterhead is never a title."""
    fk = S.facility_key(facility or "")
    for ln in top:
        t = ln.strip()
        if not t or t in mast or any(ch.isdigit() for ch in t) or (fk and fk in S.facility_key(t)):
            continue
        return t if TITLE.match(t) else None
    return None


def new_document(title: str | None, running: str | None, dated: bool) -> bool:
    """A page with no dated heading whose title names another document than the running section's starts
    a document no date keys. The fallback when a page has no label."""
    return (
        bool(title)
        and not dated
        and title != running
        and not CONTINUED.search(title or "")
        and not NOTE_PART.match(title or "")
    )


def furniture(pages: Sequence[PageLike]) -> frozenset[str]:
    seen: dict[str, int] = {}
    for pg in pages:
        for ln in set(S.letterhead(pg.text)[:EDGE]):
            seen[ln] = seen.get(ln, 0) + 1
    need = min(REPEAT, max(2, (len(pages) + 1) // 2))
    return frozenset(ln for ln, n in seen.items() if n >= need and len(pages) > 1)


def inked_before(lines: list[str], i: int) -> str:
    for j in range(i - 1, -1, -1):
        if lines[j].strip():
            return lines[j]
    return ""


def headingish(line: str) -> bool:
    t = line.strip()
    return not t or (len(t) <= HEADING_MAX and not t.endswith((".", ",", ";")))
