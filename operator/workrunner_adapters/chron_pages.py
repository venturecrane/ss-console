"""A page of a medical chronology's records served on request: its picture, or a PDF of some of its pages.

The kind asks for each picture it needs (the ``page_image`` read) and for the pages an exhibit is cut from
(``cut_pages``); both are made from the laid-out file (chron_records.py, its ``.index.json``), once, and kept
under the job's home. Each first checks the volume keeps its spare (chron_records ``ensure_room``): a full
volume raises NoSpace before anything is written.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from workrunner_adapters.chron_records import (
    IMAGE_ESTIMATE,
    IMAGES,
    INDEX,
    MANIFEST,
    NoSpace,
    PdfTools,
    ensure_room,
    no_space,
)


def _row(records: Path, file: str) -> tuple[dict[str, Any], Path] | None:
    """The manifest row that names ``file`` (its file id, or its name) and the laid-out file, or None."""
    index = json.loads((records / INDEX).read_text(encoding="utf-8")) if (records / INDEX).is_file() else {}
    manifest = json.loads((records / MANIFEST).read_text(encoding="utf-8"))
    rows = [r for r in manifest["files"] if file and file in (r.get("file_id"), r["file"]) and _key(r) in index]
    return (rows[0], Path(index[_key(rows[0])])) if rows else None


def _key(row: dict[str, Any]) -> str:
    """A manifest file's key in the index: its file id, or its name when it has none."""
    return str(row.get("file_id") or row["file"])


def index_laid_out(records: Path, sources: Path) -> None:
    """The index of a records folder laid out before (a saved case, or a job's own inputs/records): each
    file's key -> the file in ``sources`` under its name, else ``sources``/<its name's stem> (a folder of
    page files, as the fictional fixture keeps them)."""
    manifest = json.loads((records / MANIFEST).read_text(encoding="utf-8"))
    index = {}
    for row in manifest["files"]:
        whole = sources / row["file"]
        index[_key(row)] = str(whole if whole.exists() else sources / Path(row["file"]).stem)
    (records / INDEX).write_text(json.dumps(index), encoding="utf-8")


def cut_pages(records: Path, dest_dir: Path, file: str, pages: list[int], tools: PdfTools) -> Path:
    """A PDF of just ``pages`` of one laid-out file, cut once per (file, pages) and kept in ``dest_dir``.

    Raises KeyError for a file the manifest does not hold, a page it does not have, or a photo (one page,
    nothing to cut), before anything is cut.
    """
    found = _row(records, file)
    if found is None:
        raise KeyError("no such file in the records")
    row, path = found
    if path.suffix.lower() in IMAGES:
        raise KeyError("a photo is one page and is not cut")
    return cut_pieces([(path, list(pages), int(row["page_count"]))], dest_dir, tools)


def cut_pieces(pieces: list[tuple[Path, list[int], int]], dest_dir: Path, tools: PdfTools) -> Path:
    """THE one cut: a PDF of the given pages of each file, files one after another, pages copied as they are
    (poppler's pdfseparate and pdfunite: never rendered), made once per request and kept in ``dest_dir``.

    ``pieces``: (file, its pages to take, its page count). Raises KeyError for a page outside its file, and
    NoSpace when the volume would pass its spare, before anything is cut.
    """
    for path, pages, count in pieces:
        if not pages or any(not isinstance(p, int) or isinstance(p, bool) or not 1 <= p <= count for p in pages):
            raise KeyError(f"pages outside the file {path.name}")
    key = hashlib.sha256(json.dumps([[str(p), pages] for p, pages, _c in pieces]).encode()).hexdigest()[:24]
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"cut-{key}.pdf"
    if dest.is_file():
        return dest
    ensure_room(dest_dir, sum(p.stat().st_size for p, _pg, _c in pieces if p.is_file()))
    partial = dest_dir / f".cut-{key}.pdf"
    if len(pieces) == 1:
        tools.cut(pieces[0][0], list(pieces[0][1]), partial)
    else:
        parts = []
        for n, (path, pages, _count) in enumerate(pieces):
            part = dest_dir / f".cut-{key}-{n}.pdf"
            tools.cut(path, list(pages), part)
            parts.append(part)
        try:
            tools.join(parts, partial)
        finally:
            for part in parts:
                part.unlink(missing_ok=True)
    partial.replace(dest)
    return dest


def page_image(records: Path, dest_dir: Path, file: str, page: Any, tools: PdfTools) -> Path:
    """One page's image (the ``page_image`` read) of ANY page, text layer or not, rendered when first asked
    for and kept in ``dest_dir``; a photo's is the photo. Raises KeyError for a page the records lack."""
    found = _row(records, file)
    if found is None:
        raise KeyError("no such file in the records")
    row, path = found
    if not isinstance(page, int) or isinstance(page, bool) or not 1 <= page <= int(row["page_count"]):
        raise KeyError("page outside the file")
    laid = next((p.get("image") for p in row["pages"] if p["page"] == page), None)
    if laid:
        return records / str(laid)
    key = hashlib.sha256(json.dumps([_key(row), page]).encode()).hexdigest()[:24]
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"page-{key}.jpg"
    if not dest.is_file():
        ensure_room(dest_dir, IMAGE_ESTIMATE)  # stop before the volume fills, never mid-write
        partial = dest_dir / f".page-{key}.jpg"
        try:
            tools.render(path, page, partial)
        except OSError as exc:
            if no_space(exc):
                raise NoSpace("a page picture could not be written") from exc
            raise
        partial.replace(dest)
    return dest
