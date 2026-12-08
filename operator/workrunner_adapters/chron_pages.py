"""A page of a medical chronology's records served on request: its picture, or a PDF of some of its pages.

The kind asks for each picture it needs (the ``page_image`` read) and for the pages an exhibit is cut from
(``cut_pages``); both are made from the laid-out file (chron_records.py, its ``.index.json``), once, and kept
under the job's home. Each first checks the volume keeps its spare (chron_records ``ensure_room``): a full
volume raises NoSpace before anything is written.

A cut is weighed twice. Before: the room it needs is its pages' share of the source, bounded as below, never
the whole source. After: a cut larger than its source, or than its pages' share times CUT_FACTOR plus
CUT_FLOOR, is removed and refused (``CutRefused``, ``cut_oversize``); a cut that size means the cut copied
what its pages never use, and kept, it filled the volume (2026-12-07). A cut is the step's to remove once it
has kept the exhibit (packs/law_ca/chronology/exhibits.py); asked again on a resume, it is cut again.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from workrunner_adapters.chron_records import (
    CUT_FACTOR,
    CUT_FLOOR,
    IMAGE_ESTIMATE,
    IMAGES,
    INDEX,
    MANIFEST,
    CutRefused,
    NoSpace,
    PdfTools,
    ToolFailed,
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


def photo_pdf(image: Path, dest: Path) -> None:
    """A one-page PDF of a photo, the page the size of the picture. Raises ToolFailed when the picture
    cannot be read, or when the PDF library is not installed (the jobs environment has it)."""
    try:
        import pymupdf  # only a photo needs it: the adapters import without the PDF library
    except ImportError as exc:
        raise ToolFailed("no library to make a PDF of a photo") from exc
    try:
        with pymupdf.open(str(image)) as picture:
            data = picture.convert_to_pdf()
    except (RuntimeError, ValueError, OSError, pymupdf.mupdf.FzErrorBase) as exc:
        raise ToolFailed("the photo could not be read") from exc
    dest.write_bytes(data)


def cut_pages(
    records: Path,
    dest_dir: Path,
    file: str,
    pages: list[int],
    tools: PdfTools,
    photo: Callable[[Path, Path], None] = photo_pdf,
) -> Path:
    """A PDF of just ``pages`` of one laid-out file, cut once per (file, pages) and kept in ``dest_dir``.

    A photo is one page: its PDF is that picture on a page of its own (``photo``), so a photographed
    record can stand in an exhibit beside the pages cut from PDFs. Raises KeyError for a file the manifest
    does not hold or a page it does not have, before anything is cut.
    """
    found = _row(records, file)
    if found is None:
        raise KeyError("no such file in the records")
    row, path = found
    count = int(row["page_count"])
    if not pages or any(not isinstance(p, int) or isinstance(p, bool) or not 1 <= p <= count for p in pages):
        raise KeyError("pages outside the file")
    key = hashlib.sha256(json.dumps([_key(row), pages]).encode()).hexdigest()[:24]
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"cut-{key}.pdf"
    if dest.is_file():
        return dest
    source = path.stat().st_size if path.is_file() else 0
    bound = cut_bound(source, len(pages), count, photo=path.suffix.lower() in IMAGES)
    ensure_room(dest_dir, bound)  # what the cut may weigh at most, never the whole source
    partial = dest_dir / f".cut-{key}.pdf"
    try:
        if path.suffix.lower() in IMAGES:
            photo(path, partial)
        else:
            tools.cut(path, list(pages), partial)
    except OSError as exc:
        partial.unlink(missing_ok=True)
        if no_space(exc):
            raise NoSpace("a cut could not be written") from exc
        raise
    made = partial.stat().st_size
    if made > bound:
        partial.unlink(missing_ok=True)
        raise CutRefused(
            "cut_oversize", f"{len(pages)} of {count} pages came out at {made} bytes, past {bound} (source {source})"
        )
    partial.replace(dest)
    return dest


def cut_bound(source: int, asked: int, count: int, *, photo: bool = False) -> int:
    """The most a cut of ``asked`` of ``count`` pages may weigh: its share of the source times CUT_FACTOR plus
    CUT_FLOOR, and never more than the source itself, give or take a twentieth for a PDF's own framing. A
    photo's PDF is the picture on a page: the picture's size plus CUT_FLOOR."""
    if photo:
        return source + CUT_FLOOR
    share = source * asked // max(count, 1)
    return min(share * CUT_FACTOR + CUT_FLOOR, source + max(source // 20, 256 * 1024))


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
