"""The line each page opens with in prepared matter text, and that text read back into its pages."""

from __future__ import annotations

import re


#: The line each page opens with: the file and the page, as a citation names them.
PAGE_HEAD = "=== {file} | page {page} ==="
_PAGE_HEAD = re.compile(r"^=== (?P<file>.+) \| page (?P<page>\d+) ===$", re.M)


def page_block(file: str, page: int, text: str) -> str:
    return PAGE_HEAD.format(file=file, page=page) + "\n" + text.strip("\n") + "\n"


def split_pages(text: str) -> dict[tuple[str, int], str]:
    """A prepared text file back into its pages: (file, page) -> the page's text."""
    marks = list(_PAGE_HEAD.finditer(text))
    out: dict[tuple[str, int], str] = {}
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        out[(m["file"], int(m["page"]))] = text[m.end() + 1 : end].rstrip("\n")
    return out
