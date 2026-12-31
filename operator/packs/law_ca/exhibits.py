"""Exhibit pages as the pieces a PDF of them is cut from (document_deliverables/support/exhibit_tool.py and doc_pages.py)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

#: The "file" of an exhibit's cover in a list of (file, page) pairs; its "page" is the exhibit's letter. As a
#: ``cut_pages`` piece it is ``{"cover": <letter>}``: the Doorway makes the cover (``exhibit_cover``).
COVER = "\x00cover"


def pieces_of(pages: Sequence[tuple[str, Any]]) -> list[dict[str, Any]]:
    """(file, page) pairs in order as ``cut_pages`` pieces: each run of one file's pages one piece."""
    out: list[dict[str, Any]] = []
    for file, page in pages:
        if file == COVER:
            out.append({"cover": page})
        elif out and out[-1].get("file") == file:
            out[-1]["pages"].append(page)
        else:
            out.append({"file": file, "pages": [page]})
    return out
