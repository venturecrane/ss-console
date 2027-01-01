"""The records a medical chronology reads, laid out once for the kind (the ``records`` read), and pages served.

The matter's files are pulled into the task's home on the workspace volume
(seat_calls ``pull_matter``); this lays them out as the kind reads them, one
``manifest.json`` (paths relative to its folder):

    {"files": [{"file", "file_id", "page_count", "parent_file_id"?, "page_offset"?,
                "pages": [{"page", "has_text_layer", "also_image"?, "text": relpath|null, "image": relpath|null}]}],
     "documents": [{"file", "file_id", "text": relpath}],
     "duplicates": [{"file", "file_id", "duplicate_of"}],
     "not_read": [{"file", "file_id", "why"}],
     "own_delivery": [{"file", "file_id"}],
     "skipped_attachments": {<class>: <count>}}

- A PDF: every page, and its text where it has a text layer. No picture is
  made up front: a scanned matter's pictures run to many gigabytes, and the
  kind asks for each one it needs (``page_image``, chron_pages.py: the sort reads a file's
  first pages, the reading and the checks the pages of records and bills),
  rendered then, once, as a grayscale JPEG at RENDER_DPI, and kept under the
  task's home. Every write first leaves SPARE_BYTES free on the volume (a page's
  picture counted at IMAGE_ESTIMATE); a full volume raises NoSpace, which ends
  the sitting held ``no_space`` and never lists a file as unread.
- A loose image file (.jpg, .jpeg, .png): one page with no text layer, its
  image the file itself.
- A saved email (.msg through the connector's one reader of a saved email,
  ``smokeball_connector.msg_read``; .eml through the standard library, as the
  document rehearsal reads it): each PDF or image attached is laid out as a
  file of its own, ``file_id`` ``<email id>#<n>``, ``parent_file_id`` the
  email's, ``page_offset`` its first page's place among the email's pages
  (what the delivery record debits the email for). Every attached PDF and
  image is kept but an image under the old route's floor (``attachment_kind``);
  what is not kept is counted by kind in ``skipped_attachments``, and an
  attachment that could not be read is listed unread.
- A Word file (.docx): in ``documents``, beside the records and not among
  them (a file of the records has pages), its text in ``text``; a real .doc
  or .rtf is listed unread (``word_format_not_read``).
- Every file is listed under a name no other file has: a second file of one
  name gets " (2)" before its extension (the kind keys pages by name).
- The same bytes twice (an attachment forwarded in a thread, a PDF also saved
  loose) are laid out once; the others are listed in ``duplicates``.
- Anything else, and every file the pull could not fetch, is listed in
  ``not_read`` with its reason code, and the kind lists it as unread.
- An update's own earlier delivery (every file in the delivered chronology's
  folder: the chronology, its notes, worksheet and exhibits) is listed by name
  in ``own_delivery``: not records, never "not read"; the kind numbers new
  exhibits on from it.

Nothing holds a matter in memory: one file is read at a time, a PDF's text is
written by ``pdftotext`` to disk and split page by page from there, a file is
hashed in pieces. The tools are the poppler programs the workspace image
already carries (ops-machine/Dockerfile ``poppler-utils``), and for cutting pages
the PDF library the tasks environment carries (``cut_pdf``): poppler's
``pdfseparate`` copies every resource a page's dictionary names into that
page, so on a scanned set whose pages share one resource dictionary each page
cut weighed nearly the whole file, and ``pdfunite`` kept every copy (a real
three-client matter's cuts reached 41 GB, 2026-12-07).
"""

from __future__ import annotations

import errno
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
from collections.abc import Callable, Iterable, Iterator, Sequence
from pathlib import Path
from typing import Any, Protocol

from records_contract import case_words, exhibits as EX
from document_deliverables.support import page_reading as PR

MANIFEST = "manifest.json"
#: Where each laid-out file is on disk, by its file id: what the cut and the render read. Not the kind's.
INDEX = ".index.json"
PDF = ".pdf"
IMAGES = (".jpg", ".jpeg", ".png")
WORD = ".docx"
OLD_WORD = (".doc", ".rtf")
EMAILS = (".msg", ".eml")
#: The old route's floor for an attached image (tasks/stages/msg.py ``IMAGE_MIN``).
IMAGE_MIN = 50_000
#: Fewer letters and digits than this on a page and it is read from its image (the one rule,
#: document_deliverables.support.page_reading, which also reads a page from its image, its layer kept, when its ink lies outside its text).
TEXT_FLOOR = PR.TEXT_FLOOR
#: A page's picture: grayscale JPEG at a resolution that keeps a letter page readable, about 150 to 400 KB.
RENDER_DPI = "110"
IMAGE_ESTIMATE = 512 * 1024
#: What every write leaves free on the volume: a full disk ends the sitting held, never a file half written.
SPARE_BYTES = 1024**3
TOOL_TIMEOUT_S = 900
CHUNK = 1 << 20
#: Before a cut, the room it asks: its pages' share of the source times CUT_FACTOR plus CUT_FLOOR, at most the
#: source. After, a cut past what its pages really carry times CUT_MARGIN plus CUT_FLOOR is refused
#: (``CutRefused``, ``cut_oversize``), never kept (chron_pages ``cut_pages``).
CUT_FACTOR = 4
CUT_FLOOR = 8 * 1024**2
#: After the cut: what the cut's pages really carry (``referenced_bytes``) times this, plus CUT_FLOOR.
CUT_MARGIN = 1.25
#: The reason codes a file is listed unread under, beside the pull's own (seat_errors ``why_not_read``).
NOT_A_RECORD = "not_a_record_format"
UNREADABLE_PDF = "pdf_unreadable"
NO_PAGES = "no_pages"
WORD_NOT_READ = "word_format_not_read"
WORD_UNREADABLE = "word_unreadable"
EMAIL_UNREADABLE = "email_unreadable"
EMAIL_READER_MISSING = "email_reader_missing"
WORD_READER_MISSING = "word_reader_missing"
ATTACHMENT_UNREADABLE = "attachment_unreadable"


#: Some pages of one file, in the order they are wanted: (the file, its page numbers from 1).
Piece = tuple[Path, list[int]]


def named(pieces: Sequence[Piece]) -> str:
    """Pieces as a refusal names them: "Ortho.pdf pages 2, 3; Scan.pdf page 1"."""
    return "; ".join(
        f"{pdf.name} {'page' if len(pages) == 1 else 'pages'} {', '.join(map(str, pages))}" for pdf, pages in pieces
    )


class PdfTools(Protocol):
    def page_count(self, pdf: Path) -> int: ...
    def page_texts(self, pdf: Path, count: int, work: Path) -> Iterable[str]: ...
    def render(self, pdf: Path, page: int, dest: Path) -> None: ...
    def cut(self, pieces: Sequence[Piece], dest: Path) -> None: ...
    def weighs(self, pdf: Path, pages: list[int]) -> int: ...


class ToolFailed(RuntimeError):
    """A poppler program failed on a file: the file is listed unread, the rest go on."""


#: A cut refused because its file could not be cut (not a PDF, cut short, no PDF library): the step names
#: the pages in the review notes, as it does a page too large (``cut_oversize``, chron_pages).
UNREADABLE = "cut_unreadable"
#: A page's picture refused because the page could not be rendered: the step leaves the page out and the
#: review notes name it (packs law_ca chronology ``pages.picture``).
UNRENDERABLE = "page_unrenderable"


class ReadRefused(ToolFailed, ValueError):
    """A file the Doorway cannot make as asked (``code``): the step is told and names the page. A ValueError
    too, so the runner hands it to the step as a refused read, never as its own failure (which set the whole
    task aside, review 2026-12-07)."""

    def __init__(self, code: str, why: str) -> None:
        super().__init__(f"{code}: {why}")
        self.code = code


class CutRefused(ReadRefused):
    """A cut that cannot be made as asked: the cut is never kept."""


class NoSpace(Exception):
    """The volume is full, or would be past its spare: never a file listed unread, always the sitting held
    (``no_space``) with nothing more written. Not an OSError, so no file's own handler swallows it."""


def no_space(exc: BaseException) -> bool:
    return isinstance(exc, OSError) and exc.errno == errno.ENOSPC


def ensure_room(folder: Path, need: int) -> None:
    """Raise NoSpace unless the volume holding ``folder`` keeps SPARE_BYTES free after ``need`` more bytes."""
    probe = folder if folder.exists() else folder.parent
    if shutil.disk_usage(probe).free < need + SPARE_BYTES:
        raise NoSpace("the volume would pass its spare")


def _split_pages(path: Path) -> Iterator[str]:
    """The pages of a pdftotext output file, split at the form feed, read a piece at a time."""
    held = ""
    with path.open(encoding="utf-8", errors="replace") as fh:
        while piece := fh.read(CHUNK):
            held += piece
            *done, held = held.split("\f")
            yield from done
    yield held


class Poppler:
    """The poppler programs, each run on one file with a time limit; no shell."""

    def _run(self, argv: list[str]) -> bytes:
        try:
            done = subprocess.run(argv, capture_output=True, timeout=TOOL_TIMEOUT_S, check=False)  # noqa: S603 - fixed argv: a poppler program and paths this module laid out; no shell
        except OSError as exc:
            if no_space(exc):
                raise NoSpace(Path(argv[0]).name) from exc
            raise ToolFailed(type(exc).__name__) from exc
        except subprocess.SubprocessError as exc:
            raise ToolFailed(type(exc).__name__) from exc
        if done.returncode != 0:
            if b"No space left" in done.stderr:
                raise NoSpace(Path(argv[0]).name)  # a page or text that could not be written: not the file's fault
            raise ToolFailed(f"{Path(argv[0]).name} exit {done.returncode}")
        return done.stdout

    def page_count(self, pdf: Path) -> int:
        for line in self._run(["pdfinfo", str(pdf)]).decode("utf-8", "replace").splitlines():
            if line.startswith("Pages:"):
                return int(line.split(":", 1)[1].strip() or 0)
        raise ToolFailed("pdfinfo gave no page count")

    def page_texts(self, pdf: Path, count: int, work: Path) -> Iterator[str]:
        text = work / ".pdftotext.txt"
        self._run(["pdftotext", "-layout", "-enc", "UTF-8", str(pdf), str(text)])
        try:
            pages = _split_pages(text)
            for _ in range(count):
                yield next(pages, "")
        finally:
            text.unlink(missing_ok=True)

    def render(self, pdf: Path, page: int, dest: Path) -> None:
        stem = dest.with_suffix("")
        argv = ["pdftoppm", "-f", str(page), "-l", str(page), "-r", RENDER_DPI, "-gray", "-jpeg", "-singlefile"]
        self._run([*argv, str(pdf), str(stem)])
        if not dest.is_file():
            raise ToolFailed("pdftoppm wrote no image")

    def cut(self, pieces: Sequence[Piece], dest: Path) -> None:
        cut_pdf(pieces, dest)

    def weighs(self, pdf: Path, pages: list[int]) -> int:
        return referenced_bytes(pdf, pages)

    def page_inks(self, pdf: Path, count: int) -> list[float | None]:
        got = pdf_inks(pdf)
        return [got.get(n) for n in range(1, count + 1)]


#: A page object of a plain PDF: how its pages are counted where no PDF library is installed.
_PAGE_OBJECT = re.compile(rb"/Type\s*/Page(?![a-zA-Z])")
#: A grey pixel's value to 1 when it is ink (darker than document_deliverables.support.page_reading DARK_BELOW), else 0.
_INK = bytes(1 if v < PR.DARK_BELOW else 0 for v in range(256))


def page_ink(page: Any) -> float | None:
    """The share of a page's ink inside its text layer's word boxes (document_deliverables.support.page_reading): the page
    drawn in grey at ``INK_DPI`` (its longest side at most ``INK_MAX_SIDE`` pixels), every pixel darker than
    ``DARK_BELOW`` counted, and those inside a ``get_text("words")`` box padded by ``WORD_PAD_PT``. None for a page
    with no ink at all. ``page``: a MuPDF page. Raises what the PDF library raises when the page cannot be drawn."""
    import pymupdf  # the adapters import without the PDF library; only a measure needs it

    rect = page.rect
    zoom = min(PR.INK_DPI / 72, PR.INK_MAX_SIDE / max(rect.width, rect.height, 1.0))
    scale = pymupdf.Matrix(zoom, zoom)
    pix = page.get_pixmap(matrix=scale, colorspace=pymupdf.csGRAY, alpha=False)
    w, h, stride = pix.width, pix.height, pix.stride
    raw = bytes(pix.samples)
    if stride != w:
        raw = b"".join(raw[y * stride : y * stride + w] for y in range(h))
    ink = raw.translate(_INK)
    total = ink.count(1)
    if not total:
        return None
    mask = bytearray(w * h)
    to_pixels = page.rotation_matrix * scale  # words are in the unrotated page; the drawing is the page as shown
    pad = PR.WORD_PAD_PT
    for word in page.get_text("words"):
        box = (pymupdf.Rect(word[:4]) + (-pad, -pad, pad, pad)) * to_pixels
        x0, x1 = max(0, int(box.x0)), min(w, math.ceil(box.x1))
        y0, y1 = max(0, int(box.y0)), min(h, math.ceil(box.y1))
        if x1 <= x0 or y1 <= y0:
            continue
        ones = b"\x01" * (x1 - x0)
        for y in range(y0, y1):
            mask[y * w + x0 : y * w + x1] = ones
    inside = (int.from_bytes(ink, "big") & int.from_bytes(mask, "big")).bit_count()  # each byte 0 or 1
    return inside / total


def doc_inks(doc: Any, pages: Iterable[int] | None = None) -> dict[int, float | None]:
    """``page_ink`` of each page (from 1) of an open MuPDF document, every page when ``pages`` is None. A page that
    cannot be drawn is left out: the letters alone decide it."""
    out: dict[int, float | None] = {}
    for n in range(1, len(doc) + 1) if pages is None else pages:
        if not 1 <= n <= len(doc):
            continue
        try:
            out[n] = page_ink(doc[n - 1])
        except Exception:  # noqa: BLE001 - the PDF library raises many types: the page is decided by its letters
            continue
    return out


def pdf_inks(pdf: Path | bytes, pages: Iterable[int] | None = None) -> dict[int, float | None]:
    """``doc_inks`` of a PDF file or its bytes; nothing (the letters alone decide) without the PDF library or
    when the file does not open."""
    try:
        import pymupdf
    except ImportError:
        return {}
    try:
        pymupdf.TOOLS.mupdf_display_errors(False)
        opened = pymupdf.open(stream=pdf, filetype="pdf") if isinstance(pdf, bytes) else pymupdf.open(str(pdf))
    except Exception:  # noqa: BLE001 - a file MuPDF does not open: no ink measured
        return {}
    with opened as doc:
        return doc_inks(doc, pages)


def cut_pdf(pieces: Sequence[Piece], dest: Path, *, prune: bool = True) -> None:
    """One PDF of each piece's pages, pieces in order and each piece's pages in the order given, sized to
    those pages: one output document, each page copied into it with the resources it uses and no other
    (pdf_prune.py; saved with ``garbage`` 4, which keeps one copy of a shared object and drops every
    unreferenced one, and never ``clean``, whose rewrite moves text off a page). No join of
    separate cuts: pdfunite kept every page's whole resource pool (2026-12-07).

    NoSpace when the volume fills mid-write; every other failure (the PDF library absent, a file cut short
    or not a PDF at all) is CutRefused ``cut_unreadable`` naming the piece's pages, a refused read the step
    names them for, never a failure of the task (review, 2026-12-07: a plain ToolFailed set the task aside).

    ``prune`` (``_insert``): each page carries what it draws and its drawing as the source has it; False is
    the path before 2026-12-09, kept only for tests/test_pdf_prune.py to compare."""
    try:
        import pymupdf  # the adapters import without the PDF library; only a cut or a photo needs it
    except ImportError as exc:
        raise CutRefused(UNREADABLE, f"no PDF library to cut {named(pieces)}") from exc
    try:
        with pymupdf.open() as out:
            for piece in pieces:
                _insert(pymupdf, out, piece, prune=prune)
            # no_new_id: the same pages give the same bytes on every cut, so a resume that cuts again keeps
            # nothing twice (kept files are named by their sha256; review, 2026-12-07).
            # clean only on the old path: MuPDF's rewrite of a page's drawing moves text off it (pdf_prune.py).
            out.save(str(dest), garbage=4, deflate=True, clean=not prune, no_new_id=True)
    except (CutRefused, NoSpace):
        dest.unlink(missing_ok=True)
        raise
    except Exception as exc:  # the PDF library raises many types: every one is the cut's, never the task's
        dest.unlink(missing_ok=True)
        if _full(exc):
            raise NoSpace("a cut could not be written") from exc
        raise CutRefused(UNREADABLE, f"{named(pieces)}: the cut could not be written ({type(exc).__name__})") from exc


def _insert(pymupdf: Any, out: Any, piece: Piece, *, prune: bool = True) -> None:
    """One piece's pages appended to ``out``; a piece that cannot be read is refused by its own pages.

    ``prune`` (document_deliverables/support/pdf_prune.py): each source page's resources are cut to what it draws
    before it is copied, its drawing untouched, so a pooled scan is never copied whole per page (a
    driver was killed at 11 GB, 2026-12-09); the piece's pages share one graft map, and the source's
    optional-content layers come with them. ``prune`` False is the path before 2026-12-09."""
    from document_deliverables.support import pdf_prune

    pdf, pages = piece
    try:
        with pymupdf.open(str(pdf)) as source:
            for n in pages:
                if prune:
                    pdf_prune.prune_page(source, source[n - 1])
                out.insert_pdf(source, from_page=n - 1, to_page=n - 1, final=not prune)
            if prune:
                graft = out.Graftmaps.pop(source._graft_id, None)  # the graft map insert_pdf kept (final=False)
                if graft is not None:
                    pdf_prune.carry_layers(pymupdf, out, source, graft)
    except Exception as exc:  # the PDF library raises many types: every one is this piece's, never the task's
        if _full(exc):
            raise NoSpace("a cut could not be written") from exc
        raise CutRefused(UNREADABLE, f"{named([piece])} could not be cut ({type(exc).__name__})") from exc


def _full(exc: BaseException) -> bool:
    return (isinstance(exc, OSError) and no_space(exc)) or "No space left" in str(exc)


def _ref(value: str) -> int:
    """The object number of an indirect reference ("12 0 R"), or 0."""
    head = value.split()
    return int(head[0]) if len(head) == 3 and head[0].isdigit() and head[2] == "R" else 0


def referenced_bytes(pdf: Path, pages: list[int]) -> int:
    """What ``pages`` of ``pdf`` really carry: the stored length of each page's contents, every image it
    DRAWS (with its soft mask), its fonts' programs and its form objects, each object counted once. Not what
    a page's resource dictionary merely names: a scanner's pages may all name one pool of every page's
    images (the real file of 2026-12-07 named 842 images per page and drew 2). A cut larger than this, past a
    margin (chron_pages ``cut_bound``), copied what its pages never use. Raises ToolFailed without the PDF
    library or when the file cannot be read."""
    try:
        import pymupdf
    except ImportError as exc:
        raise ToolFailed("no PDF library to weigh pages") from exc
    try:
        with pymupdf.open(str(pdf)) as doc:
            return _weigh(doc, pages)
    except Exception as exc:  # the PDF library raises many types: unweighable, the cut is bounded by its size
        raise ToolFailed("the file could not be weighed") from exc


def _weigh(doc: Any, pages: list[int]) -> int:
    seen: set[int] = set()
    total = 0

    def stored(xref: int) -> int:
        if xref <= 0 or xref in seen:
            return 0
        seen.add(xref)
        raw = doc.xref_stream_raw(xref) if doc.xref_is_stream(xref) else None
        return len(raw) if raw is not None else len(doc.xref_object(xref))

    for n in pages:
        page = doc[n - 1]
        total += sum(stored(x) for x in page.get_contents())
        for info in page.get_image_info(xrefs=True):
            xref = int(info.get("xref") or 0)
            total += stored(xref)
            if xref > 0:
                total += stored(_ref(doc.xref_get_key(xref, "SMask")[1]))
        for font in page.get_fonts(full=True):
            if font[0] > 0 and font[0] not in seen:
                seen.add(font[0])
                total += len(doc.extract_font(font[0])[3] or b"") + len(doc.xref_object(font[0]))
        total += sum(stored(int(x[0])) for x in page.get_xobjects())
    return total


def split_id(laid_name: str) -> tuple[str, str]:
    """(file id, name shown on the matter) of a pulled file, laid out as "<id> <name>" (seat_calls ``pull_matter``)."""
    head, sep, rest = laid_name.partition(" ")
    return (head, rest) if sep and rest else ("", laid_name)


def has_text(text: str) -> bool:
    """Whether a page has a text layer at all (document_deliverables.support.page_reading ``TEXT_FLOOR``): fewer letters and digits
    and it is read from its image only."""
    return not PR.few_letters(text)


def also_image(text: str, ink: float | None) -> bool:
    """A page with a text layer whose ink the layer does not account for (document_deliverables.support.page_reading: a header
    line over a scanned body, a typed page under a dark band): its layer is kept as it is, and it is read from its
    image too."""
    return has_text(text) and PR.ink_unaccounted(ink)


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while piece := fh.read(CHUNK):
            h.update(piece)
    return h.hexdigest()


def _link(source: Path, target: Path) -> None:
    try:
        os.link(source, target)
    except OSError:
        shutil.copyfile(source, target)


def _pdf_head() -> Any:
    """The one rule for a PDF by its bytes: the task runner's ``tasks/matter/pdf_head.py``, read by its path."""
    from document_deliverables.support.exhibit_check import tasks_module

    return tasks_module("matter/pdf_head.py")


def pdf_pages(path: Path) -> int | None:
    """A PDF's pages, whatever the file is named."""
    try:
        from pypdf import PdfReader  # pyright: ignore[reportMissingImports] - the tasks venv has it; CI may not
    except ImportError:
        found = len(_PAGE_OBJECT.findall(path.read_bytes()))
        return found or None
    try:
        return len(PdfReader(str(path)).pages)
    except Exception:  # noqa: BLE001 - an unreadable PDF has no page count; the kind refuses a cut from it
        return None


def is_pdf(path: Path) -> bool:
    """Whether the file's first bytes hold a PDF header (``pdf_head.is_pdf``)."""
    return bool(_pdf_head().is_pdf(path))


def ending(path: Path, known: frozenset[str]) -> str:
    """A known ending as it is, else ``.pdf`` when the bytes are a PDF's (``pdf_head.ending``), ``.docx`` when they are
    a .docx's."""
    ext = str(_pdf_head().ending(path, frozenset(known)))
    return WORD if ext not in known and case_words.is_docx(path) else ext


#: The endings the layout routes by their name: a PDF, a picture, a Word file, an email. Any other ending, or none,
#: is a PDF or a .docx when its bytes are one.
KNOWN = frozenset({PDF, *IMAGES, WORD, *OLD_WORD, *EMAILS})


def attachment_kind(name: str, size: int) -> str:
    """What an email's attachment is to the records: ``pdf`` and ``image`` are laid out; an image under the
    old route's floor (tasks/stages/msg.py ``IMAGE_MIN``: inline logos and signature glyphs) is
    ``skipped-tiny``; any other kind is ``skipped-<ext>``. Every PDF is kept, however small: a one-page
    record can be. Decided here and not imported, so a run does not decide differently by what its venv holds."""
    ext = Path(name).suffix.lower()
    if ext == PDF:
        return "pdf"
    if ext in IMAGES:
        return "image" if size >= IMAGE_MIN else "skipped-tiny"
    return f"skipped-{ext.lstrip('.') or 'none'}"


def email_attachments(path: Path) -> list[tuple[str, bytes | None, str | None]]:
    """(name, bytes or None, error or None) of each attachment of a saved email, one email in memory."""
    if path.suffix.lower() == ".eml":
        from document_deliverables.support.rehearse_task import _attachments_eml

        return [(n, d, None) for n, d in _attachments_eml(path)]
    from smokeball_connector.msg_read import open_msg  # pyright: ignore[reportMissingImports] - the connector

    return [(a.name, a.data, a.error) for a in open_msg(str(path)).attachments]


class _Layout:
    """One pass over the matter's files, writing the page texts and the index as it goes."""

    def __init__(self, out: Path, tools: PdfTools) -> None:
        self.out, self.tools = out, tools
        self.files: list[dict[str, Any]] = []
        self.unread: list[dict[str, Any]] = []
        self.duplicates: list[dict[str, Any]] = []
        self.documents: list[dict[str, Any]] = []
        self.own: list[dict[str, Any]] = []
        self.names: set[str] = set()
        self.skipped: dict[str, int] = {}
        self.index: dict[str, str] = {}
        self.seen: dict[str, str] = {}
        self.n = 0

    def _folder(self) -> tuple[Path, Path]:
        self.n += 1
        rel = Path("pages") / f"{self.n:05d}"
        (self.out / rel).mkdir(parents=True, exist_ok=True)
        return self.out / rel, rel

    def unique(self, name: str) -> str:
        """The name a file is listed under: its own, or with " (n)" before its extension when another file of
        the matter already has it (two folders, or two emails, can hold the same name; the kind keys pages by
        name)."""
        shown, n = name, 2
        while shown.casefold() in self.names:
            shown = f"{Path(name).stem} ({n}){Path(name).suffix}"
            n += 1
        self.names.add(shown.casefold())
        return shown

    def unread_file(self, name: str, file_id: str, why: str) -> None:
        self.unread.append({"file": name, "file_id": file_id, "why": why})

    def record(self, path: Path, name: str, file_id: str, extra: dict[str, Any] | None = None) -> int:
        """A PDF or an image laid out as a file of the records; returns its page count (0 when not laid out)."""
        digest = sha256_of(path)
        if digest in self.seen:
            self.duplicates.append({"file": name, "file_id": file_id, "duplicate_of": self.seen[digest]})
            return 0
        ensure_room(self.out, path.stat().st_size)  # its texts are at most its size; the spare stays free
        folder, rel = self._folder()
        try:
            if path.suffix.lower() in IMAGES:
                image = folder / f"page-0001{path.suffix.lower()}"
                _link(path, image)
                pages = [{"page": 1, "has_text_layer": False, "text": None, "image": str(rel / image.name)}]
            else:
                pages = self._pdf_pages(path, folder, rel)
        except OSError as exc:
            if no_space(exc):
                raise NoSpace("a page could not be written") from exc
            self.unread_file(name, file_id, UNREADABLE_PDF)
            return 0
        except (ToolFailed, ValueError) as exc:
            self.unread_file(name, file_id, NO_PAGES if str(exc) == NO_PAGES else UNREADABLE_PDF)
            return 0
        self.seen[digest] = file_id
        shown = self.unique(name)
        self.files.append(
            # sha256: the bytes' own, which the page store keys a page by (chron_page_store.py).
            {
                "file": shown,
                "file_id": file_id,
                "sha256": digest,
                "page_count": len(pages),
                **(extra or {}),
                "pages": pages,
            }  # fmt: skip
        )
        self.index[file_id or shown] = str(path)
        return len(pages)

    def _pdf_pages(self, path: Path, folder: Path, rel: Path) -> list[dict[str, Any]]:
        count = self.tools.page_count(path)
        if count <= 0:
            raise ToolFailed(NO_PAGES)
        measure = getattr(self.tools, "page_inks", None)  # PDF tools that measure no ink: the letters alone decide
        inks = list(measure(path, count)) if measure is not None else []
        pages = []
        for page, text in enumerate(self.tools.page_texts(path, count, folder), start=1):
            ink = inks[page - 1] if page <= len(inks) else None
            row: dict[str, Any] = {"page": page, "has_text_layer": has_text(text), "text": None, "image": None}
            if also_image(text, ink):
                row["also_image"] = True  # the chronology reads its image too, and never loses the layer (pages.py)
            if row["has_text_layer"]:
                (folder / f"page-{page:05d}.txt").write_text(text, encoding="utf-8")
                row["text"] = str(rel / f"page-{page:05d}.txt")
            pages.append(row)  # no picture made here: the kind asks for each one it needs (page_image)
        return pages

    def word(self, path: Path, name: str, file_id: str) -> None:
        if path.suffix.lower() in OLD_WORD and not case_words.is_docx(path):  # a .docx is often named .doc
            self.unread_file(name, file_id, WORD_NOT_READ)
            return
        try:
            # The task runner's own Word reader (tasks/matter/word.py, the chronology kinds' form), in the tasks
            # venv the driver runs in: one reader of a Word file for every kind of work.
            from tasks.matter.word import record_docx_text  # pyright: ignore[reportMissingImports] - the task runner

            text = record_docx_text(path)
        except ImportError:
            self.unread_file(name, file_id, WORD_READER_MISSING)  # listed, never an empty text
            return
        except OSError as exc:
            if no_space(exc):
                raise NoSpace("a Word file could not be read") from exc
            self.unread_file(name, file_id, WORD_UNREADABLE)
            return
        except Exception:  # noqa: BLE001 - a file the reader cannot open is listed; the rest of the matter goes on
            self.unread_file(name, file_id, WORD_UNREADABLE)
            return
        folder, rel = self._folder()
        (folder / "text.txt").write_text(text, encoding="utf-8")
        self.documents.append({"file": self.unique(name), "file_id": file_id, "text": str(rel / "text.txt")})

    def email(self, path: Path, name: str, file_id: str) -> None:
        try:
            attached = email_attachments(path)
        except ImportError:
            self.unread_file(name, file_id, EMAIL_READER_MISSING)
            return
        except Exception:  # noqa: BLE001 - one unreadable email is listed; the rest of the matter is laid out
            self.unread_file(name, file_id, EMAIL_UNREADABLE)
            return
        work = self.out / ".attachments" / file_id.replace("/", "_")
        offset = 0
        for k, (att, data, error) in enumerate(attached, start=1):
            shown = f"{Path(name).stem} - {Path(att).name}"
            if error is not None or data is None:
                self.unread_file(shown, f"{file_id}#{k}", ATTACHMENT_UNREADABLE)
                continue
            kind = attachment_kind(att, len(data))
            if kind not in ("pdf", "image"):
                self.skipped[kind] = self.skipped.get(kind, 0) + 1
                continue
            work.mkdir(parents=True, exist_ok=True)
            laid = work / f"{k}{Path(att).suffix.lower()}"
            ensure_room(self.out, len(data))
            laid.write_bytes(data)
            del data
            extra = {"parent_file_id": file_id, "page_offset": offset}
            offset += self.record(laid, shown, f"{file_id}#{k}", extra)

    def manifest(self) -> dict[str, Any]:
        return {
            "files": self.files,
            "duplicates": self.duplicates,
            "documents": self.documents,
            "not_read": self.unread,
            "own_delivery": self.own,
            "skipped_attachments": self.skipped,
        }


def lay_out(
    matter: Path,
    out: Path,
    tools: PdfTools,
    not_pulled: list[dict[str, Any]] | None = None,
    ids: Callable[[str], tuple[str, str]] | None = None,
    own: set[str] | None = None,
) -> dict[str, Any]:
    """``out/manifest.json`` for the files in ``matter``; answers the counts (files, pages, image pages, unread).

    ``not_pulled``: the files the pull could not fetch, ``{"name", "why"}`` (seat_calls ``pull_matter``),
    listed unread under the pull's code. ``own``: the file ids of the task's own earlier delivery (an update's
    chronology folder), listed by name under ``own_delivery``: neither records nor files not read. A file named
    like an exhibit (``Exhibit N - ...``) is listed there too, on every run.
    """
    out.mkdir(parents=True, exist_ok=True)
    lay = _Layout(out, tools)
    for path in sorted(p for p in matter.iterdir() if p.is_file() and not p.name.startswith((".", "_"))):
        file_id, name = (ids or split_id)(path.name)
        ext = ending(path, KNOWN)  # a listed name with no ".pdf" ending is still a PDF
        # A chronology's own delivery is never a record: the ids the sitting named, and on every run a file named
        # like an exhibit (records_contract.exhibits), whatever folder it was filed in.
        if file_id in (own or set()) or EX.number_of(name) is not None:
            lay.own.append({"file": name, "file_id": file_id})
        elif ext in (PDF, *IMAGES):
            lay.record(path, name, file_id)
        elif ext in (WORD, *OLD_WORD):
            lay.word(path, name, file_id)
        elif ext in EMAILS:
            lay.email(path, name, file_id)
        else:
            lay.unread_file(name, file_id, NOT_A_RECORD)
    for row in not_pulled or []:
        lay.unread_file(str(row.get("name") or ""), str(row.get("id") or ""), str(row["why"]))
    (out / MANIFEST).write_text(json.dumps(lay.manifest(), indent=1), encoding="utf-8")
    (out / INDEX).write_text(json.dumps(lay.index), encoding="utf-8")
    return counts_of(lay.manifest())


def counts_of(manifest: dict[str, Any]) -> dict[str, Any]:
    """A manifest's counts: files, pages, image pages, unread, duplicates, attachments."""
    files = manifest["files"]
    pages_all = [p for f in files for p in f["pages"]]
    return {
        "files": len(files),
        "pages": len(pages_all),
        "image_pages": sum(1 for p in pages_all if not p["has_text_layer"]),
        "not_read": len(manifest.get("not_read") or []),
        "duplicates": len(manifest.get("duplicates") or []),
        "attachments": sum(1 for f in files if f.get("parent_file_id")),
    }


def expand_covered(records: Path, covered: list[str]) -> list[str]:
    """The covered file ids with every file of the records laid out from a covered email (its attachments),
    so an update plans neither the email nor anything in it."""
    manifest = json.loads((records / MANIFEST).read_text(encoding="utf-8"))
    have = set(covered)
    kids = [f["file_id"] for f in manifest["files"] if f.get("parent_file_id") in have]
    return sorted(have | set(kids))
