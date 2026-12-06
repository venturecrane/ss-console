"""Pleading paper's margin tokens, stripped by code before any request text is copied.

A page's text layer, as a PDF extractor gives it, interleaves the line numbers
1 to 28 with the words, ends in a footer, and breaks words with a hyphen at a
line or page end. The reader never copies request text; it names anchors, and
code copies the span between them from the text this module makes. So the
model and the code see one and the same text: ``open_pages`` shows the agent
exactly what ``FileText`` searches.

The rule (tests/cases/README.md, "Stripping margin tokens"):
1. drop the page's last non-empty line, the footer;
2. a line that is a margin number 1 to 28, alone or followed by two or more
   spaces, keeps only what follows the spaces;
3. join lines, page after page, with one space; a line ending in a letter then
   ``-`` joins the next with no space and no hyphen;
4. collapse runs of spaces.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_MARGIN = re.compile(r"^\s*([1-9]|1[0-9]|2[0-8])(?:\s{2,}(.*))?\s*$")


def footer(raw: str) -> str:
    """The page's last non-empty line, or "" for an empty page."""
    lines = [line for line in raw.splitlines() if line.strip()]
    return lines[-1].strip() if lines else ""


def page_lines(raw: str) -> list[str]:
    """The page's text lines with the footer and the margin numbers gone, blank lines dropped."""
    lines = raw.splitlines()
    while lines and not lines[-1].strip():
        lines.pop()
    out: list[str] = []
    for line in lines[:-1]:
        found = _MARGIN.match(line)
        text = (found.group(2) or "") if found else line
        if text.strip():
            out.append(text.strip())
    return out


def _append(text: str, line: str) -> str:
    if len(text) > 1 and text.endswith("-") and text[-2].isalpha():
        return text[:-1] + line
    return f"{text} {line}" if text else line


def join(lines: list[str]) -> str:
    """Lines into one run of text by rules 3 and 4."""
    text = ""
    for line in lines:
        text = _append(text, line)
    return collapse(text)


def collapse(text: str) -> str:
    return " ".join(text.split())


def page_text(raw: str) -> str:
    """One page alone, stripped and joined: what the agent is shown for that page."""
    return join(page_lines(raw))


@dataclass(frozen=True)
class FileText:
    """A file's text-layer pages joined in order, with where each page starts in the joined text.

    A page with no text layer (a scan) adds nothing: ``starts[p]`` equals the
    start of the next page, so its region is empty and no anchor is found on it.
    """

    text: str
    starts: dict[int, int]

    def region(self, page: int) -> tuple[int, int]:
        """[start, end) of the page's own text in ``text``."""
        start = self.starts[page]
        later = [s for p, s in self.starts.items() if p > page]
        return start, (min(later) if later else len(self.text))


def file_text(pages: dict[int, str | None]) -> FileText:
    """Join every page of one file. ``pages`` maps page number to its raw text layer, or None for a scan."""
    text = ""
    starts: dict[int, int] = {}
    for number in sorted(pages):
        raw = pages[number]
        # Each line is collapsed before it is appended, so the text is collapsed at every point
        # and a page's start is a position in the final text.
        lines = [collapse(line) for line in page_lines(raw)] if raw is not None else []
        starts[number] = _next_start(text) if lines else len(text)
        for line in lines:
            text = _append(text, line)
    return FileText(text=text, starts=starts)


def _next_start(text: str) -> int:
    """Where the next appended line begins: after a space, or in place of a word-break hyphen."""
    if not text:
        return 0
    if len(text) > 1 and text.endswith("-") and text[-2].isalpha():
        return len(text) - 1
    return len(text) + 1
