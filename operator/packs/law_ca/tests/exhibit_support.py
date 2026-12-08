"""Invented PDFs for the exhibit tests: the Doorway's ``pdf_facts`` and ``cut_pages`` as a stand-in.

A source is (bytes, pages); a cut weighs its pages' share of each source's bytes, so the size checks are
real without a PDF library. The cut file records which pages of which file it holds, as text.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

#: Invented matter files: name -> (bytes, pages). "103 Ortho Notes.pdf" is laid out as the seat does.
SOURCES: dict[str, tuple[int, int]] = {
    "101 Mesa Clinic Records.pdf": (30_000, 30),
    "102 Mesa Clinic Bill.pdf": (2_000, 2),
    "103 Ortho Notes.pdf": (12_000, 12),
    "104 Huge Scan.pdf": (40_000, 4),
}
#: Invented Word files of the matter: served by ``file_text``, never cut.
WORD_FILES = ("105 Wage Letter.docx",)
#: What a cover page weighs.
COVER_BYTES = 500


class Pdfs:
    """Mix into a stand-in Ctx: ``read`` serves the two PDF reads, ``scratch`` and ``keep_file`` keep by path."""

    tmp: Path
    blobs: dict[str, bytes]

    def pdfs_setup(self, tmp: Path, *, covers: bool = True) -> None:
        self.covers = covers
        self.cuts: list[dict[str, Any]] = []
        self.kept_files: dict[str, bytes] = {}
        (tmp / "scratch").mkdir(exist_ok=True)
        (tmp / "cuts").mkdir(exist_ok=True)

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "pdf_facts":
            if query["file"] not in SOURCES:
                raise KeyError("not a file of the matter")
            size, pages = SOURCES[query["file"]]
            return {"bytes": size, "pages": pages}
        if target == "file_text":
            if query["file"] not in WORD_FILES:
                raise KeyError("not a file of the matter")
            return {"path": str(self.tmp / "text.txt")}
        if target == "exhibit_cover":
            if not self.covers:
                raise KeyError("no cover maker here")
            cover = self.tmp / "cuts" / f"cover-{query['exhibit']}.pdf"
            cover.write_bytes(b"c" * COVER_BYTES)
            return {"path": str(cover)}
        if target == "cut_pages":
            self.cuts.append(query)
            pieces = query.get("pieces") or [{"file": query["file"], "pages": query["pages"]}]
            weight = sum(
                COVER_BYTES if "cover" in p else SOURCES[p["file"]][0] // SOURCES[p["file"]][1] * len(p["pages"])
                for p in pieces
            )
            label = json.dumps(pieces).encode()
            out = self.tmp / "cuts" / f"cut-{len(self.cuts)}.pdf"
            out.write_bytes(label + b" " * max(0, weight - len(label)))
            return {"path": str(out)}
        return super().read(target, query)  # type: ignore[misc]

    def scratch(self) -> str:
        return str(self.tmp / "scratch")

    def keep_file(self, name: str, file: str) -> dict[str, Any]:
        data = (self.tmp / "scratch" / file).read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        self.blobs[sha] = data
        self.kept_files[name] = data
        return {"name": name, "sha256": sha, "size": len(data)}
