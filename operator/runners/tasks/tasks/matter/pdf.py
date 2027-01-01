"""A firm's PDF opened and its text layer read: the one place the kinds of work do it.

Each kind of work keeps the open it always used (``policy``'s ``library``), because a
corrupt or locked file fails differently under each and that failure is what
the kind records:

* :func:`court_layers`: the litigation kind of work and the negotiation watch. pymupdf, from bytes or a path, under the MuPDF lock; the
  page images vision needs are rendered and the document closed BEFORE the
  first vision call.
* :func:`record_layers`: demand's preflight. pymupdf with each page's image
  flag.
* :func:`pypdf_layers`: the chronology's extract (pypdf, one unreadable page an
  empty page).
* :func:`page_texts` and :func:`page_text`: the whole-PDF readers (an exemplar,
  a foreign-identity check, a billing chart, an evidence page, an update's
  delivered pages, a served form's pages), pymupdf with no lock.
* :func:`page_grays`: every page as a grayscale image (the form checkbox read).
* :func:`page_prints`: each page's content fingerprint (the exhibit build's
  duplicate test).
* :func:`drawn_pictures` and :func:`words_at`: what one page holds at a place (``close_up``).
* :func:`words_on`: one page's words and where each is (``once_hidden``).
* :class:`PageImages`: the image questions ``record_layers`` and
  ``readable.vision_pages`` ask of each page, in time that does not grow with
  the file.

MEMORY (2026-10-13: A&P litigation task 01M4V2G6 was OOM-killed in its 1 GiB
cgroup at 2525 of 4808 documents). MuPDF keeps a PROCESS-WIDE store of
decoded images and fonts that outlives ``doc.close()`` (it fills toward its
256 MB default and stays there), and pymupdf appends every MuPDF warning to a
module-level list nothing trims. Both grow with the number of documents read,
not with the largest one. So every MuPDF use of the court kinds of work runs under
:data:`MUPDF` and ends with :func:`release`, a PDF is opened from its path
(its bytes are never all in Python at once), and no PDF stays open across a
vision call: a document's footprint is gone before the next one starts.
"""

from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any, Callable

from .. import unopened
from ..text_rules import PASSWORD, ExtractFailure
from .policy import COURT_LONG_SIDE

MUPDF = threading.Lock()


def release() -> None:
    """Drop MuPDF's cached decoded objects and pymupdf's warning list. What an
    open document still references MuPDF keeps; only the leftovers go."""
    import pymupdf

    pymupdf.TOOLS.store_shrink(100)
    pymupdf.TOOLS.reset_mupdf_warnings()


def open_pdf(src: bytes | Path) -> Any:
    import pymupdf

    if isinstance(src, Path):
        return pymupdf.open(str(src), filetype="pdf")
    return pymupdf.open(stream=src, filetype="pdf")


def png(doc: Any, page: int, long_side: int) -> bytes:
    import pymupdf

    pg = doc[page - 1]
    zoom = long_side / (max(pg.rect.width, pg.rect.height) or 1.0)
    return pg.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).tobytes("png")


def render_png(
    pdf: bytes | Path, page: int, long_side: int = COURT_LONG_SIDE, *, opener: Callable[[Any], Any] = open_pdf
) -> bytes:
    with MUPDF:
        try:
            doc = opener(pdf)
        except Exception:
            release()
            raise
        try:
            return png(doc, page, long_side)
        finally:
            doc.close()
            release()


def court_layers(
    src: bytes | Path,
    pick: Callable[[list[str]], list[int]],
    *,
    vision: bool,
    long_side: int = COURT_LONG_SIDE,
    opener: Callable[[Any], Any] = open_pdf,
) -> tuple[list[str], list[int], list[tuple[int, bytes]]]:
    """(each page's text layer, the pages ``pick`` chose for vision, their
    images). Raises ``ExtractFailure`` for a PDF that does not open, one locked
    with a password, and a page that needs vision when there is none
    (``vision`` False). ``opener`` is the kind's own open (a test watches it)."""
    with MUPDF:
        try:
            doc = opener(src)
        except Exception as exc:  # noqa: BLE001 - a PDF that does not open is one failure record
            release()
            raise ExtractFailure(f"pdf_unreadable: {type(exc).__name__}") from None
        try:
            if unopened.locked(doc):
                raise ExtractFailure(f"{PASSWORD}: {unopened.REASON}")
            texts = [pg.get_text() or "" for pg in doc]
            picks = pick(texts)
            if picks and not vision:
                raise ExtractFailure("scan_without_vision: a page has no text layer and no vision reader was given")
            images = [(i, png(doc, i + 1, long_side)) for i in picks]
        finally:
            doc.close()
            release()
    return texts, picks, images


def drawn_pictures(page: Any) -> list[dict[str, Any]]:
    """Each picture the page draws, as the file stores it, with where it is laid.
    A plain one is named by its ``xref``: only a page with a masked, stencilled or inline one is asked for the pictures
    themselves, which packs each anew (most of the time ``redact`` took, 2026-12-31). Asked without an end: a picture that
    reaches past the page's edge is else left out."""
    import pymupdf

    named = page.get_image_info(xrefs=True)
    if all(b["xref"] and b["colorspace"] and not b["has-mask"] for b in named):
        return list(named)
    laid = page.get_text("dict", flags=pymupdf.TEXT_PRESERVE_IMAGES, clip=pymupdf.INFINITE_RECT())["blocks"]
    return [b for b in laid if b["type"] == 1]


def words_at(page: Any, place: Any) -> str:
    """The text that can be copied out at ``place``, in the page's own unturned points."""
    return str(page.get_text("text", clip=place)).strip()


def words_on(page: Any) -> list[tuple[Any, ...]]:
    """The page's words that can be copied out: each one's corners in the page's own unturned points, its text, block, line
    and place in the line."""
    return list(page.get_text("words"))


class NotPdf(ValueError):
    """A file read as a PDF that is not one (a picture or a web page saved
    with a ``.pdf`` name)."""


def refuse_not_pdf(doc: Any) -> None:
    """Raise :class:`NotPdf` for a document pymupdf opened as something else.
    WHY (exhibits rehearsal, 2026-12-02): asking such a document a PDF
    question (``page.xref``) ended the whole process with a segmentation
    fault, which no ``except`` catches; the task died instead of holding."""
    if not doc.is_pdf:
        raise NotPdf("the file is not a PDF")


class PageImages:
    """The images each page of one open document lists, and where the listed
    ones are drawn, answered as ``page.get_images()`` and
    ``page.get_image_rects()`` answer them, in time that does not grow with the
    file.

    WHY (2026-12-01): both pymupdf calls walk the page's whole image
    dictionary, and ``get_image_rects`` decodes one image per call. A scanner
    that lists every page's picture in ONE dictionary all pages share makes
    each page's walk as long as the file: a 1,531-page file took about 40
    minutes to read for exhibits, and :func:`record_layers` and
    ``readable.vision_pages`` were each quadratic on it (800 pages: 16 s each,
    against 0.25 s and 0.11 s on an ordinary file). A page's list depends only
    on the dictionary it reads, so the list is asked for once per dictionary,
    and each image is decoded once per document."""

    def __init__(self, doc: Any) -> None:
        self.doc = doc
        self._listed: dict[tuple[str, int], list[Any]] = {}
        self._digest: dict[int, bytes] = {}
        self._where: dict[tuple[str, int], dict[bytes, list[int]]] = {}

    def _key(self, page: Any) -> tuple[str, int] | None:
        """The shared object the page's image list comes from, or None when
        the page's resources are its own (nothing to share). A document
        pymupdf opened as something other than a PDF (a picture saved with a
        ``.pdf`` name) has no resources to share: its pages are asked the
        per-page questions, as before this class, since ``page.xref`` on such a
        page ends the process (review 2026-12-02: the chronology and demand
        kinds of work read such files and must read them as they did)."""
        if not self.doc.is_pdf:
            return None
        node = page.xref
        for _ in range(64):
            # The image list is read from the resources' XObject dictionary
            # alone, so a shared XObject object is the narrowest exact key.
            kind, val = self.doc.xref_get_key(node, "Resources")
            if kind in ("xref", "dict"):
                k2, v2 = self.doc.xref_get_key(node, "Resources/XObject")
                if k2 == "xref":
                    return ("xobject", int(v2.split()[0]))
                if kind == "xref":
                    return ("resources", int(val.split()[0]))
                return None if node == page.xref else ("inherited", node)
            kp, vp = self.doc.xref_get_key(node, "Parent")
            if kind != "null" or kp != "xref":
                return None
            node = int(vp.split()[0])
        return None

    def listed(self, page: Any) -> list[Any]:
        """``page.get_images()``."""
        key = self._key(page)
        if key is None:
            return page.get_images()
        if key not in self._listed:
            self._listed[key] = page.get_images()
        return self._listed[key]

    def covered(self, page: Any) -> float:
        """The sum ``readable._pictured`` took: for each listed image in list
        order, the area inside the page of every place its pixels are drawn
        (``get_image_rects``: drawn images matched by pixel digest), added in
        the same order, so the float is the same to the last bit."""
        import pymupdf

        listed, key = self.listed(page), self._key(page)
        where = self._where.get(key) if key is not None else None
        if where is None:
            where = {}
            for pos, img in enumerate(listed):
                xref = img[0]
                if xref not in self._digest:
                    self._digest[xref] = pymupdf.Pixmap(self.doc, xref).digest
                where.setdefault(self._digest[xref], []).append(pos)
            if key is not None:
                self._where[key] = where
        infos = page.get_image_info(hashes=True)
        drawn: dict[bytes, list[Any]] = {}
        for im in infos:
            drawn.setdefault(im["digest"], []).append(pymupdf.Rect(im["bbox"]))
        covered = 0.0
        for pos in sorted(p for d in drawn if d in where for p in where[d]):
            for r in drawn[self._digest[listed[pos][0]]]:
                covered += abs(r & page.rect)
        return covered


_DO = re.compile(rb"/([^\s/\[\]()<>{}%]+)\s+Do\b")


def _xobject(doc: Any, xref: int, name: str) -> int:
    """The xref a page's ``/<name> Do`` draws: the page's resources, then its
    parents' (inherited). One dictionary lookup per level."""
    for _ in range(64):
        kind, val = doc.xref_get_key(xref, f"Resources/XObject/{name}")
        if kind == "xref":
            return int(val.split()[0])
        kind, val = doc.xref_get_key(xref, "Parent")
        if kind != "xref":
            return 0
        xref = int(val.split()[0])
    return 0


#: How deep a form drawn inside a form is followed for the print.
FORM_DEPTH = 8


def page_prints(path: Path) -> list[str]:
    """Each page's content fingerprint: its drawing instructions and the raw
    bytes of every object it draws (pictures, forms), each object hashed once,
    and every object a drawn form draws in turn. Two pages share a print when
    they draw the same thing; the same words over a different picture do not
    (the exhibit build's duplicate test).
    WHY (rehearsal 2026-12-02): a scan whose every page is a form wrapping its
    picture hashed the form's few drawing words only, so two different scanned
    files of the same length printed the same and the second was left out as a
    copy (10 pages the hand kept). A page that draws a name that does not
    resolve, on the page or inside any form it draws, prints as its own (file
    path and page number): a page whose pictures cannot be followed is never
    taken as a copy (review round 8, 2026-12-02)."""
    import hashlib

    import pymupdf

    out: list[str] = []
    #: Each drawn object's hash, and whether it (or anything it draws) names an
    #: object that does not resolve.
    streams: dict[int, tuple[str, bool]] = {}

    def obj(doc: Any, x: int, depth: int) -> tuple[str, bool]:
        if x not in streams:
            streams[x] = ("?", False)  # a form that draws itself stops here
            h, broken = hashlib.sha256(doc.xref_stream_raw(x) or b""), False
            if depth < FORM_DEPTH and doc.xref_get_key(x, "Subtype")[1] == "/Form":
                body = doc.xref_stream(x) or b""
                for name in _DO.findall(body):
                    kind, val = doc.xref_get_key(x, f"Resources/XObject/{name.decode('latin-1')}")
                    if kind != "xref":
                        broken = True
                        h.update(b"?" + name)
                        continue
                    inner, bad = obj(doc, int(val.split()[0]), depth + 1)
                    h.update(inner.encode())
                    broken = broken or bad
            streams[x] = (h.hexdigest(), broken)
        return streams[x]

    with pymupdf.open(str(path)) as doc:
        unopened.refuse_locked(doc)
        refuse_not_pdf(doc)
        for page in doc:
            body = page.read_contents() or b""
            h, broken = hashlib.sha256(body), False
            for name in _DO.findall(body):
                x = _xobject(doc, page.xref, name.decode("latin-1"))
                inner, bad = obj(doc, x, 0) if x else ("?" + name.decode("latin-1"), True)
                h.update(inner.encode())
                broken = broken or bad
            if broken:  # unique to this page: never a copy of any other
                h.update(f"?{path}#{page.number}".encode())
            out.append(h.hexdigest())
    return out


def record_layers(path: Path) -> list[dict[str, Any]]:
    """Demand's preflight: each page's number, text layer, and whether it
    carries an image. A locked file raises ``unopened.Locked``."""
    import pymupdf

    out = []
    with pymupdf.open(str(path)) as doc:
        unopened.refuse_locked(doc)
        images = PageImages(doc)
        for i, page in enumerate(doc, 1):
            text = page.get_text() or ""
            has_image = bool(images.listed(page))
            out.append({"page": i, "text": text, "has_image": has_image})
    return out


def pypdf_layers(path: Path) -> list[tuple[int, str]]:
    """The chronology's text layer: pypdf, page by page; a page whose text
    pypdf cannot extract is an empty page."""
    from pypdf import PdfReader

    pages = []
    for i, pg in enumerate(PdfReader(str(path)).pages, 1):
        try:
            t = pg.extract_text() or ""
        except Exception:  # noqa: BLE001 - one unreadable page is an empty page
            t = ""
        pages.append((i, t))
    return pages


def _open_any(src: bytes | Path | str) -> Any:
    import pymupdf

    if isinstance(src, bytes):
        return pymupdf.open(stream=src, filetype="pdf")
    return pymupdf.open(str(src))


def page_texts(path: bytes | Path | str, *, fields: bool = False) -> list[str]:
    """Every page's text layer of a whole PDF (pymupdf, no lock), from a path
    or the file's bytes. Raises what the open raises; each caller keeps its own
    handling.

    ``fields``: each page's text is followed by the value of every form field
    on it, one per line. A fillable court form's typed answers live in its
    fields, not its text layer, so a reader of what the filed form says needs
    both (the SMD note's filed documents).
    Only a field a reader of the form would see counts: not one flagged Hidden
    or NoView, and only one that has an appearance or that the form asks every
    viewer to draw (NeedAppearances)."""
    with _open_any(path) as doc:
        if not fields:
            return [pg.get_text() for pg in doc]
        drawn_by_viewer = _key(doc, doc.pdf_catalog(), "AcroForm/NeedAppearances") == "true"
        out: list[str] = []
        for pg in doc:
            values = [
                w.field_value
                for w in pg.widgets()
                if isinstance(w.field_value, str) and w.field_value and _shown(doc, w.xref, drawn_by_viewer)
            ]
            out.append("\n".join([pg.get_text(), *values]))
        return out


#: Annotation flags (PDF 32000-1, 12.5.3): Hidden and NoView.
_HIDDEN, _NOVIEW = 2, 32


def _key(doc: Any, xref: int, key: str) -> str:
    """One key of a PDF object as pymupdf spells its value ("null" when absent)."""
    return str(doc.xref_get_key(xref, key)[1])


def _shown(doc: Any, xref: int, drawn_by_viewer: bool) -> bool:
    """Whether a form field's widget is one a reader of the page sees."""
    flags = _key(doc, xref, "F")
    if flags.isdigit() and int(flags) & (_HIDDEN | _NOVIEW):
        return False
    return drawn_by_viewer or _key(doc, xref, "AP") != "null"


def page_grays(src: bytes | Path | str, dpi: int = 150) -> list[Any]:
    """Every page rendered as a grayscale image (a height x width uint8 numpy
    array) at ``dpi``: what the form checkbox read measures ink in."""
    import numpy as np
    import pymupdf

    out: list[Any] = []
    with _open_any(src) as doc:
        for pg in doc:
            pix = pg.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
            out.append(np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width).copy())
    return out


def word_boxes(page: Any) -> list[tuple[float, float, float, float]]:
    """An open page's text-layer words as boxes (x0, y0, x1, y1, in points):
    where the page's own text sits, for a reader that measures what is drawn
    beside it (``drafting/exhibits._ink_of``)."""
    return [(float(w[0]), float(w[1]), float(w[2]), float(w[3])) for w in page.get_text("words")]


def text_lines(page: Any) -> list[tuple[str, tuple[float, float, float, float]]]:
    """An open page's text-layer lines: each line's text (its spans joined) and
    its box (x0, y0, x1, y1, in points), for a reader that maps a form's printed
    labels to its fields (``drafting/forms/blank_layout.label_rects``)."""
    out: list[tuple[str, tuple[float, float, float, float]]] = []
    for block in page.get_text("dict")["blocks"]:
        for ln in block.get("lines", []):
            x0, y0, x1, y1 = (float(v) for v in ln["bbox"])
            out.append(("".join(s["text"] for s in ln["spans"]), (x0, y0, x1, y1)))
    return out


def page_text(path: Path | str, page: int) -> str | None:
    """One page's text layer (1-based), or None when the PDF has no such page."""
    import pymupdf

    with pymupdf.open(str(path)) as doc:
        if 1 <= page <= len(doc):
            return str(doc[page - 1].get_text())
    return None


__all__ = [
    "MUPDF",
    "court_layers",
    "open_pdf",
    "page_grays",
    "page_text",
    "page_texts",
    "png",
    "pypdf_layers",
    "record_layers",
    "release",
    "render_png",
    "word_boxes",
]
