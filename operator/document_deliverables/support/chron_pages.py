"""A page of a medical chronology's records served on request: its picture, or a PDF of some of its pages.

The kind asks for each picture it needs (the ``page_image`` read) and for the pages an exhibit is cut from
(``cut_pages``); both are made from the laid-out file (chron_records.py, its ``.index.json``), once, and kept
under the task's home. Each first checks the volume keeps its spare (chron_records ``ensure_room``): a full
volume raises NoSpace before anything is written.

A cut is weighed twice. Before: the room it needs is its pages' share of the source times CUT_FACTOR plus
CUT_FLOOR, never the whole source (the volume's spare covers a page heavier than its share). After: a cut
larger than what its pages carry times CUT_MARGIN plus CUT_FLOOR is removed and refused (``CutRefused``,
``cut_oversize``); a cut that size copied what its pages never use, and kept, it filled the volume
(2026-12-07). A heavy page (a colour photograph of an injury, its scan lossless) is not refused for being
heavier than its share of the file. What pages carry is the larger of their weight (``PdfTools.weighs``:
their contents, the images they draw, their fonts and forms, each once) and their share of the file, since
the weighing does not see an image drawn through a Pattern, a Shading or a Type3 font. A cut is the step's
to remove once it
has kept the exhibit (packs/law_ca/chronology/exhibits.py); asked again on a resume, it is cut again.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from document_deliverables.runs.ports.errors import WorkDeferred
from document_deliverables.support.chron_records import (
    CUT_FACTOR,
    CUT_FLOOR,
    CUT_MARGIN,
    IMAGE_ESTIMATE,
    IMAGES,
    INDEX,
    MANIFEST,
    UNREADABLE,
    UNRENDERABLE,
    CutRefused,
    NoSpace,
    PdfTools,
    Piece,
    ReadRefused,
    ToolFailed,
    ensure_room,
    named,
    no_space,
    sha256_of,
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


def index_laid_out(records: Path, sources: Path, saved: dict[str, Any] | None = None) -> None:
    """The index of a records folder laid out before (a saved case, or a task's own inputs/records): each
    file's key -> where its own lay-out put it (``saved``, the folder's ``.index.json``) while that file is
    still there, else the file in ``sources`` under its name, else ``sources``/<its name's stem> (a folder of
    page files, as the fictional fixture keeps them).

    A pulled matter is laid out as ``<file id> <name>`` and an email's attachments under the records' own
    ``.attachments`` (chron_records ``lay_out``): neither is under its name, so without the saved index every
    page that has to be rendered from them could not be (2026-12-14, a rehearsal's replay showed the sorter 16 of
    its 20 files and its saved answers no longer matched)."""
    manifest = json.loads((records / MANIFEST).read_text(encoding="utf-8"))
    index = {}
    for row in manifest["files"]:
        was = (saved or {}).get(_key(row))
        if isinstance(was, str) and was and Path(was).exists():
            index[_key(row)] = was
            continue
        whole = sources / row["file"]
        index[_key(row)] = str(whole if whole.exists() else sources / Path(row["file"]).stem)
    (records / INDEX).write_text(json.dumps(index), encoding="utf-8")


def photo_pdf(image: Path, dest: Path) -> None:
    """A one-page PDF of a photo, the page the size of the picture. Raises ToolFailed when the picture
    cannot be read, or when the PDF library is not installed (the tasks environment has it)."""
    try:
        import pymupdf  # only a photo needs it: the adapters import without the PDF library
    except ImportError as exc:
        raise ToolFailed("no library to make a PDF of a photo") from exc
    try:
        with pymupdf.open(str(image)) as picture:
            data = picture.convert_to_pdf()
    except Exception as exc:  # the PDF library raises many types: every one is this photo's, never the task's
        raise ToolFailed("the photo could not be read") from exc
    dest.write_bytes(data)


def made(make: Callable[[], Path]) -> dict[str, str]:
    """The read's reply, ``{"path": ...}``, for a page's picture or a cut that ``make`` writes. A full volume
    (NoSpace) is the runner's WorkDeferred ``no_space``: the step defers without counting an attempt, the
    sitting ends held ``no_space``, and the next sitting goes on from the same step once SMD frees the
    volume. Every Doorway that makes these files serves them through here: a practice case folder's let
    NoSpace end its run instead (2026-12-07)."""
    try:
        return {"path": str(make())}
    except NoSpace:
        raise WorkDeferred("no_space") from None


def cut_pages(
    records: Path,
    dest_dir: Path,
    file: str,
    pages: list[int],
    tools: PdfTools,
    photo: Callable[[Path, Path], None] = photo_pdf,
) -> Path:
    """A PDF of just ``pages`` of one laid-out file, cut once per (file, pages) and kept in ``dest_dir``: the
    one-file case of ``cut_pieces``. Raises KeyError for a file the manifest does not hold or a page it does
    not have, before anything is cut."""
    found = _row(records, file)
    if found is None:
        raise KeyError("no such file in the records")
    row, path = found
    key = hashlib.sha256(json.dumps([_key(row), pages]).encode()).hexdigest()[:24]
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"cut-{key}.pdf"
    if dest.is_file():
        return dest
    return _cut([(path, pages, int(row["page_count"]))], dest, tools, photo)


def cut_files(
    records: Path,
    dest_dir: Path,
    pieces: list[dict[str, Any]],
    tools: PdfTools,
    photo: Callable[[Path, Path], None] = photo_pdf,
) -> Path:
    """A PDF of pages of several laid-out files, one after another (a chronology's exhibit of one provider's
    records, packs/law_ca/chronology/exhibits.py): each piece ``{file, pages}``, cut once per pieces and kept
    in ``dest_dir``, as ``cut_pages`` keeps one file's. Raises KeyError for a file the manifest does not hold,
    before anything is cut."""
    rows = []
    for piece in pieces:
        found = _row(records, str(piece.get("file") or ""))
        if found is None:
            raise KeyError("no such file in the records")
        rows.append((found, [int(p) for p in piece.get("pages") or []]))
    key = hashlib.sha256(json.dumps([[_key(row), pages] for (row, _p), pages in rows]).encode()).hexdigest()[:24]
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"cut-{key}.pdf"
    if dest.is_file():
        return dest
    return _cut([(path, pages, int(row["page_count"])) for (row, path), pages in rows], dest, tools, photo)


def cut_pieces(
    pieces: list[Piece], dest: Path, tools: PdfTools, photo: Callable[[Path, Path], None] = photo_pdf
) -> Path:
    """One exhibit PDF of pages from several files, in order: each piece is a file and its pages, as given.

    One output document, never a join of separate cuts. The room asked is the sum of each piece's share
    (``cut_bound``); after the cut, the most it may weigh is what every piece's pages really carry
    (``PdfTools.weighs``) times CUT_MARGIN plus CUT_FLOOR, else it is removed and refused ``cut_oversize``.
    A piece that cannot be read is refused ``cut_unreadable`` naming its pages. A photo is a page of its own
    (``photo``). Raises KeyError for a page a file does not have, before anything is cut."""
    counted = []
    for path, pages in pieces:
        if path.suffix.lower() in IMAGES:
            counted.append((path, pages, 1))
            continue
        try:
            counted.append((path, pages, tools.page_count(path)))
        except ToolFailed as exc:
            raise CutRefused(UNREADABLE, f"{named([(path, pages)])} could not be counted ({exc})") from exc
    return _cut(counted, dest, tools, photo)


def _cut(
    counted: list[tuple[Path, list[int], int]], dest: Path, tools: PdfTools, photo: Callable[[Path, Path], None]
) -> Path:
    """Each (file, pages, its page count) into ``dest``, room asked first and the cut weighed after."""
    for _path, pages, count in counted:
        if not pages or any(not isinstance(p, int) or isinstance(p, bool) or not 1 <= p <= count for p in pages):
            raise KeyError("pages outside the file")
    pieces: list[Piece] = [(path, list(pages)) for path, pages, _count in counted]
    bound = sum(
        cut_bound(_size(path), len(pages), count, photo=path.suffix.lower() in IMAGES) for path, pages, count in counted
    )
    ensure_room(dest.parent, bound)  # what the cut may weigh at most, never the whole sources
    partial = dest.parent / f".{dest.name}.part"
    try:
        _write(pieces, partial, tools, photo)
    except OSError as exc:
        partial.unlink(missing_ok=True)
        if no_space(exc):
            raise NoSpace("a cut could not be written") from exc
        raise
    except CutRefused:
        partial.unlink(missing_ok=True)
        raise
    except ToolFailed as exc:  # a tool's own failure: the pages', never the task's
        partial.unlink(missing_ok=True)
        raise CutRefused(UNREADABLE, f"{named(pieces)}: {exc}") from exc
    made = partial.stat().st_size
    limit = int(sum(_carried(tools, path, pages, count) for path, pages, count in counted) * CUT_MARGIN) + CUT_FLOOR
    if made > limit:
        partial.unlink(missing_ok=True)
        raise CutRefused("cut_oversize", f"{named(pieces)} came out at {made} bytes, past {limit}")
    partial.replace(dest)
    write_map(dest, pieces)
    return dest


#: Beside each cut, its source map: the name of the cut's sidecar (cut-<key>.pdf.map.json).
MAP_SUFFIX = ".map.json"


@functools.lru_cache(maxsize=256)
def _source_sha(path: str, size: int, mtime_ns: int) -> str:
    """A source file's sha256, once per (path, size, time) in a run: a chronology cuts one file many times."""
    del size, mtime_ns  # the cache's key only
    return sha256_of(Path(path))


def write_map(dest: Path, pieces: list[Piece]) -> None:
    """``dest``'s source map beside it: for each cut page in order, its source file's sha256 and page, and the
    cut's own sha256, so a filed cut can be checked against its sources with no guessing (2026-12-09: 15
    filed files had no map to check them by). Written whole; a cut is never refused for it."""
    side = dest.with_name(dest.name + MAP_SUFFIX)
    partial = side.with_name(f".{side.name}.part")
    rows = []
    try:
        for path, pages in pieces:
            st = path.stat()
            sha = _source_sha(str(path), st.st_size, st.st_mtime_ns)
            rows += [
                {"cut_page": len(rows) + k, "source_sha256": sha, "source_page": n} for k, n in enumerate(pages, 1)
            ]
        record = {"cut_sha256": sha256_of(dest), "pages": rows}
    except OSError:
        # A source or the cut that cannot be read for its sha256 (gone, a folder, refused): no map, and none
        # left from an earlier cut of this name, so the check falls back to the cut alone.
        with contextlib.suppress(OSError):
            side.unlink(missing_ok=True)
        return
    try:
        partial.write_text(json.dumps(record))
        partial.replace(side)
    except OSError:
        partial.unlink(missing_ok=True)  # the cut stands; only its check falls back to the cut alone


def _write(pieces: list[Piece], partial: Path, tools: PdfTools, photo: Callable[[Path, Path], None]) -> None:
    """The cut written to ``partial``: a photo alone is its own page's PDF; else every piece, a photo made a
    one-page PDF beside it first, cut into one document by ``tools``."""
    if len(pieces) == 1 and pieces[0][0].suffix.lower() in IMAGES:
        _photo(photo, pieces[0], partial)
        return
    made: list[Path] = []
    try:
        cut: list[Piece] = []
        for k, (path, pages) in enumerate(pieces):
            if path.suffix.lower() in IMAGES:
                one = partial.with_name(f"{partial.name}.photo-{k}.pdf")
                made.append(one)
                _photo(photo, (path, pages), one)
                cut.append((one, [1]))
            else:
                cut.append((path, pages))
        tools.cut(cut, partial)
    finally:
        for one in made:
            one.unlink(missing_ok=True)


def _photo(photo: Callable[[Path, Path], None], piece: Piece, dest: Path) -> None:
    try:
        photo(piece[0], dest)
    except ToolFailed as exc:
        dest.unlink(missing_ok=True)
        raise CutRefused(UNREADABLE, f"{named([piece])}: {exc}") from exc


def _size(path: Path) -> int:
    return path.stat().st_size if path.is_file() else 0


def _carried(tools: PdfTools, path: Path, pages: list[int], count: int) -> int:
    """What ``pages`` of ``path`` may carry: a photo, its picture; a PDF, the larger of its pages' own objects
    as weighed and their share of the file. The weighing misses what a page draws through a Pattern, a
    Shading or a Type3 font (a 12 MB scan drawn through a Pattern weighed 42 bytes and was refused, second
    review 2026-12-08); the share still allows it, and a pooled file's cut is still far past both."""
    if path.suffix.lower() in IMAGES:
        return _size(path)
    share = _size(path) * len(pages) // max(count, 1)
    try:
        return max(tools.weighs(path, pages), share)
    except ToolFailed:
        return _size(path)  # unweighable: no larger than the file itself, plus the margin


def cut_bound(source: int, asked: int, count: int, *, photo: bool = False) -> int:
    """The room a cut of ``asked`` of ``count`` pages asks before it is made: its share of the source times
    CUT_FACTOR plus CUT_FLOOR, never more than the source itself, give or take a twentieth for a PDF's own
    framing. A photo's PDF is the picture on a page: the picture's size plus CUT_FLOOR, which also bounds it
    after."""
    if photo:
        return source + CUT_FLOOR
    share = source * asked // max(count, 1)
    return min(share * CUT_FACTOR + CUT_FLOOR, source + max(source // 20, 256 * 1024))


def page_image(records: Path, dest_dir: Path, file: str, page: Any, tools: PdfTools) -> Path:
    """One page's image (the ``page_image`` read) of ANY page, text layer or not, rendered when first asked
    for and kept in ``dest_dir``; a photo's is the photo. Raises KeyError for a page the records lack, and
    ReadRefused (``page_unrenderable``) for a page the renderer fails on."""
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
        _render(tools, path, page, partial)
        partial.replace(dest)
    return dest


#: How many times a page is rendered before it is refused: a render that timed out or failed once (a busy
#: machine) is tried once more, so a passing failure never becomes "could not be opened" (2026-12-16).
RENDER_TRIES = 2


def _render(tools: PdfTools, path: Path, page: int, partial: Path) -> None:
    """One page rendered into ``partial``, tried RENDER_TRIES times; ReadRefused (``page_unrenderable``) with every
    try's reason when none rendered it: the page's own failure, never the task's (the step leaves it out, named)."""
    why: list[str] = []
    for _ in range(RENDER_TRIES):
        try:
            tools.render(path, page, partial)
            return
        except OSError as exc:
            partial.unlink(missing_ok=True)
            if no_space(exc):
                raise NoSpace("a page picture could not be written") from exc
            raise
        except ToolFailed as exc:
            partial.unlink(missing_ok=True)
            why.append(str(exc))
    raise ReadRefused(UNRENDERABLE, f"the page could not be rendered, tried {RENDER_TRIES} times ({'; '.join(why)})")
