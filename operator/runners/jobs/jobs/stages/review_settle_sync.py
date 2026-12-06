"""Parts of ``review_settle`` step 3b, split out for the 500-line module
ceiling: how many entries print a quoted phrase in their body, a shortened
provider heading carried into the summary tables, and each edited line carried
into ``entries_scoped_final.md``."""

from __future__ import annotations

import re
from collections.abc import Callable

from .base import StageRun

#: A quoted phrase printed in the body of this many entries or more is the
#: records' own wording (a firm block heading, a history line every visit
#: carries), never the system's: only provider headings are cut, no body line
#: is deleted (2026-12-06: "Medical History:" quoted off two provider headings
#: deleted 135 lines in 92 entries, every history heading and sentence, and
#: took 16 of 18 missing key facts with it).
RECORD_WORDING_ENTRIES = 4


def body_entries(lines: list[str], has: Callable[[str], bool], date_line: re.Pattern[str]) -> int:
    """How many entries print the phrase (``has``) on a line other than their
    date and provider heading lines."""
    seen: set[int] = set()
    start = None
    for i, ln in enumerate(lines):
        if date_line.match(ln):
            start = i
            continue
        if start is None or i == start + 1 or not has(ln):
            continue
        seen.add(start)
    return len(seen)


def rename_in_tables(lines: list[str | None], lo: int, edits: list[tuple[str, str | None]]) -> int:
    """A provider heading the scrub shortened is shortened in the summary
    tables before the entries too (the Treatment Timeline's provider cell), so
    the document names one provider one way. Exact cells only; the count."""
    names = {}
    for old, new in edits:
        if new is not None and " | " in old and " | " in new:
            a, b = old.partition(" | ")[0].strip(), new.partition(" | ")[0].strip()
            if a != b and b:
                names[a] = b
    n = 0
    for i in range(lo):
        ln = lines[i]
        if ln is None or not ln.lstrip().startswith("|"):
            continue
        for a, b in names.items():
            if f"| {a} |" in ln:
                lines[i] = ln = ln.replace(f"| {a} |", f"| {b} |")
                n += 1
    return n


def sync_edits(sr: StageRun, edits: list[tuple[str, str | None]]) -> None:
    """Best effort, as ``review_policy._sync_entries``: each edited line, where it stands
    verbatim in ``entries_scoped_final.md``, edited there too."""
    p = sr.slug_dir / "runs" / sr.unit.unit / "entries_scoped_final.md"
    if not p.is_file():
        return
    lines: list[str | None] = list(p.read_text(encoding="utf-8").split("\n"))
    for old, new in edits:
        lines = [new if ln == old else ln for ln in lines]
    p.write_text(re.sub(r"\n{3,}", "\n\n", "\n".join(ln for ln in lines if ln is not None)), encoding="utf-8")
