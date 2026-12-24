"""The line over each page of text a workspace keeps: ``=== <file> | page <n> ===``, or with who read the page
(``=== <file> | page <n> | read by the lead ===``, ``row_tools save``). Written and read here."""

from __future__ import annotations

import re
from dataclasses import dataclass

_HEAD = re.compile(r"^=== (?P<file>.+) \| page (?P<page>\d+)(?: \| (?P<mark>[^|\n]+?))? ===[ \t]*$", re.M)


@dataclass(frozen=True)
class Page:
    file: str
    page: int
    mark: str  # who read it, when the head says so
    text: str


def head(file: str, page: int, mark: str = "") -> str:
    return f"=== {file} | page {page}{f' | {mark}' if mark else ''} ==="


def pages(text: str) -> list[Page]:
    """The pages under their heads, in order; none where there is no head."""
    heads = list(_HEAD.finditer(text))
    ends = [h.start() for h in heads[1:]] + [len(text)] * bool(heads)
    return [
        Page(h["file"], int(h["page"]), h["mark"] or "", text[h.end() : end].strip("\n"))
        for h, end in zip(heads, ends, strict=True)
    ]


__all__ = ["Page", "head", "pages"]
