"""The exhibit PDFs for a production response: every page read and decided, then built. $0 here.

WHY (2026-12-01). The firm asked for the exhibits with every response to
requests for production. The kind of work wrote only the Index of Exhibits, placed by
file and folder name (``exhibit_plan``) without reading a page, and the hand
work that day found what that produces: an index listing another person's
466-page chart, the firm's own request letters and authorizations, and 752 of
11,023 pages that had to come out. This module reads every page of every file
placed in an exhibit, decides by code whether it goes in, and builds each
exhibit as a cover page and the kept pages in Index order.

DARK: nothing runs unless the firm sets ``response_scope.exhibits.build: true``
(:func:`run`). No model is called in this module; a page whose text layer
cannot be trusted is ``needs_read``. In a task, ``exhibit_stage`` has each such
page read from its picture (``exhibit_reads``) and passes the text back into
:func:`read_pages`; without those reads (this module's CLI, :func:`run`) the
exhibit is not built.

Steps, each a public function so the replay and the tests drive the real ones:

1. :func:`read_pages`: one row per page with ``whose`` and ``kind``.
   Usable text is ``matter/readable``'s tests (``vision_pages``,
   ``garbled``, ``junk_page``, ``litigation_garbled``); another person's date of birth is
   ``medchron/gates/foreign_identity.findings``; a second copy is a whole
   repeated file, never repeated pages or words; a Word file is converted
   (``exhibit_word``) and read like any PDF.
2. :func:`decide`: ``decision`` per row by one fixed map, and the page map
   ``exhibit_plan.load`` reads (a document with no page kept leaves its
   exhibit and the Index).
3. :func:`build`: the PDFs, by deleting the left-out pages from a copy of
   each source (``stages/strip``: per-page inserts once reached 38 GB).
4. :func:`check`: the built exhibits against the Index; a miss is ``exhibit_hold``.

Whose page, in order (a name variant or a missing surname alone never excludes):

* ``other``: a labelled date of birth that is not the client's, or a record
  number first seen on such a page;
* ``client``: the client's date of birth with the client's first or last name
  and no conflicting patient name; or a record number first seen on such a
  page; or the same heading line as a client page of the same document, when
  no other person's page carries it;
* ``unconfirmed``: anything else, and a page with another date of birth that
  names the client. An unconfirmed record page is looked at (``exhibit_stage``)
  or kept and named for the attorney, never left out.

KEEP BY DEFAULT (comparison with the hand-corrected sets, 2026-12-02): code
leaves a page out only by one of the narrow rules in ``exhibit_pages_rules``
(:data:`LEAVE_OUT`), each measured against the hand with 0 to 2 exceptions;
correspondence, firm paper and request letters are kept and named for review
(:data:`REVIEW`). A page a reading leaves out is named, and counts toward the
stage's hold (review 2026-12-02).

Run on a saved task's data directory (the workspace's comparison with a
hand-corrected set; writes only under ``--work``)::

    python -m tasks.drafting.exhibits <data dir> --firm <drafting-firm.yaml> [--work <dir>]
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from ..matter.page_sig import text_sig
from ..matter.pdf_head import ending, is_pdf
from . import exhibit_firm_pages as FP, exhibit_pages_rules as P, exhibit_plan as xp

PAGE_MAP = xp.PAGE_MAP
BUILT = "exhibits-built.json"
OUT_DIR = "exhibits"
HOLD = "exhibit_hold"
KEPT = frozenset({"keep", "keep_named"})
#: Kinds code leaves out by its narrow rules (``exhibit_pages_rules``), counted
#: for the attorney by kind; never counted toward the stage's hold (``certain``).
#: A bill or invoice billed to the firm is NOT here: a lien provider bills the
#: firm for the client's own treatment (re-read 2026-12-02). Only a records
#: vendor's invoice, named by the firm's page rules (``exhibit_firm_pages``),
#: is ``vendor_invoice``.
LEAVE_OUT = frozenset({"cover", "authorization", "vendor_index", "blank", "duplicate", "vendor_invoice",
                       "recorded_statement"})  # fmt: skip
#: Kept and named for review, whoever the page is confirmed for: text alone
#: cannot tell these from 55 pages the hand kept (comparison, 2026-12-02).
REVIEW = frozenset({"lien", "unknown", "correspondence", "firm_paper", "request_letter", "settlement_statement",
                    "invoice", "question_answer"})  # fmt: skip
IMAGES = frozenset({".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".gif", ".webp", ".heic", ".heif"})
#: The endings a file is routed by: a PDF, a picture, a Word file. Any other ending, or none (a fetched file is named
#: as the firm listed it), is a PDF when its bytes are one (``matter/pdf_head.py``).
KNOWN = IMAGES | {".pdf", ".doc", ".docx", ".rtf"}


# ---- reading --------------------------------------------------------------------------------
def kind_by_bytes(path: Path) -> str:
    """The ending a file is routed by, put right where its bytes say otherwise: a PDF named as a picture is a PDF
    (read as a picture it gave its first page only), a picture named ``.pdf`` is a picture."""
    from . import exhibit_image

    ext = ending(path, KNOWN)
    if ext in IMAGES and is_pdf(path) and not exhibit_image.pages(path):
        return ".pdf"
    if ext == ".pdf" and not is_pdf(path) and exhibit_image.pages(path):
        return ".jpg"
    return ext


def _source(data: Path, row: dict[str, Any]) -> Path | None:
    raw = str(row.get("path") or "")
    if not raw:
        return None
    for cand in (Path(raw), Path(data) / raw, Path(data) / "raw" / Path(raw).name):
        if cand.is_file():
            return cand
    return None


def _file(data: Path, row: dict[str, Any]) -> Path | None:
    """The file whose pages go in the exhibit: the pulled file, a picture's PDF
    (``exhibit_image``), or a Word file's converted PDF (``exhibit_word``);
    None when a Word file's cannot be made, the file itself when it is no picture."""
    from . import exhibit_image, exhibit_word

    path = _source(data, row)
    if path is not None and path.suffix.lower() in exhibit_word.WORD:
        return exhibit_word.as_pdf(data, str(row.get("id")), path)
    if path is not None and kind_by_bytes(path) != ".pdf":
        return exhibit_image.as_pdf(data, str(row.get("id")), path) or path
    return path


def _picture(path: Path | None) -> list[dict[str, Any]] | None:
    """A picture's pages, none of them read by code; None for any other file."""
    from . import exhibit_image

    if path is None or path.parent.name != exhibit_image.DIR:
        return None
    said = exhibit_image.notes(path)
    return [{"page": n, "text": "", "usable": False, "blank": False, "print": None, "missing_part": said.get(n)}
            for n in range(1, (_page_count(path) or 1) + 1)]  # fmt: skip


def sources(data: Path) -> dict[str, Path]:
    """File id -> its pulled file, for every file placed in an exhibit that has one."""
    corpus = {str(r.get("id")): r for r in json.loads((Path(data) / "corpus.json").read_text(encoding="utf-8"))}
    out = {}
    for _letter, f in _placed(data):
        p = _file(data, corpus.get(str(f["id"])) or {})
        if p is not None:
            out[str(f["id"])] = p
    return out


#: Each file's code read (:func:`_layers`), kept for this process by the file's
#: identity (path, size, change time, inode), so a later :func:`read_pages` of
#: the same task (the price reads twice, the stage twice, the replay twice) opens
#: and renders nothing again. WHY (6,102-page matter, 2026-12-02): every call
#: re-read every file, and the price step ran past 23 minutes with no log.
#: Bounded by :data:`LAYERS_KEPT_PAGES`; the oldest file goes first.
_LAYERS: dict[tuple[str, int, int, int], list[dict[str, Any]]] = {}
_LAYERS_PAGES = [0]
#: Pages of code reads kept at most (a few KB of text each).
LAYERS_KEPT_PAGES = 20_000


def _layers_kept(path: Path) -> list[dict[str, Any]] | None:
    """:func:`_layers`, read once per file per process; each call gets its own
    copies (``read_pages`` writes a picture read's text into them). A file that
    does not open is asked again next time."""
    try:
        st = path.stat()
        key = (str(path.resolve()), st.st_size, st.st_mtime_ns, st.st_ino)
    except OSError:
        return _layers(path)
    got = _LAYERS.get(key)
    if got is None:
        got = _layers(path)
        if got is None:
            return None
        _LAYERS[key] = got
        _LAYERS_PAGES[0] += len(got)
        while _LAYERS_PAGES[0] > LAYERS_KEPT_PAGES and len(_LAYERS) > 1:
            _LAYERS_PAGES[0] -= len(_LAYERS.pop(next(iter(_LAYERS))))
    return [dict(p) for p in got]


def _layers(path: Path) -> list[dict[str, Any]] | None:
    """Each page's text, image flag, usable verdict and content fingerprint
    (``pdf.page_prints``); None when the PDF does not open. The page reads are
    the shared ones, linear in the file (``pdf.PageImages`` says why)."""
    from ..matter import pdf

    try:
        prints = pdf.page_prints(path)  # first: a file that is not a PDF stops here (pdf.NotPdf), held by name
        pages = pdf.record_layers(path)
        _looked(path, pages, prints)
    except Exception:  # noqa: BLE001 - a PDF that does not open is read by a person or a picture read
        return None
    finally:
        pdf.release()
    return pages


def _looked(path: Path, pages: list[dict[str, Any]], prints: list[str]) -> None:
    """Each page's picture check (``matter.readable.vision_page``) and, for a
    page code cannot read, its ink test, page by page in ONE open document.
    WHY (rehearsal 5, 2026-12-02): a 6,000-page matter did not finish in 20
    minutes; two thirds of the time was the ink test drawing each scan and a
    quarter the picture check decoding the same scan's picture again in a
    second open document. In one document the picture the check decoded is
    still held when the ink test draws the page (measured: 2.2 s for 20
    scans, against 3.3 s apart). The answers are the same calls in the same
    order, so every verdict is unchanged.
    A typed page whose words are empty or only a header or footer is blank
    only when the ink test, its words masked, finds nothing else drawn on it;
    else it is read from its picture. WHY (review r32, 2026-12-02): a pain
    diagram or a signature drawn as lines, with no text and no picture, was
    called blank and left out unread."""
    import pymupdf

    from ..matter.pdf import PageImages
    from ..matter.readable import garbled, junk_page, litigation_garbled, vision_candidate, vision_page

    with pymupdf.open(str(path)) as doc:
        images = PageImages(doc)
        for p, fp in zip(pages, prints):
            n, t = p["page"], p["text"].strip()
            pictured = vision_candidate(p["text"]) and vision_page(doc, images, n, p["text"])
            p["usable"] = bool(t) and not pictured and not (litigation_garbled(t) or garbled(t) or junk_page(t))
            p["print"] = fp
            if (not t or P.header_only(t)) and not pictured and not p["has_image"]:
                p["blank"] = _ink_of(doc, n, words_masked=True) < BLANK_INK
                if not p["blank"]:
                    p["usable"] = False  # something is drawn beside the header: its picture is read
                continue
            p["blank"] = False
            if not p["usable"]:
                p["blank"] = p["by_ink"] = _ink_of(doc, n) < BLANK_INK


#: A page picture is blank to code when fewer than this share of its pixels,
#: inside :data:`INK_MARGIN` of each edge (a scanner's dark border), are darker
#: than the page's own paper by :data:`INK_CONTRAST`. WHY (rehearsal 2,
#: 2026-12-02): a duplex scan's blank backs were each paid a read, a kind
#: answer and a look to learn they were blank. At 150 dpi a pencil or
#: ballpoint stroke stays well under its paper; at 50 dpi it averaged to about
#: 170 against a 128 line and a handwritten page counted as empty (review round
#: 8). A guard of ours: about 100 pixels, a pen stroke two-thirds of an inch long.
#: A page called blank this way is left out NAMED (``by_ink``); it counts
#: toward the hold (:func:`certain`) only while :data:`INK_BLANK_TRUSTED` is False.
BLANK_INK = 0.00005
#: True: an ink-blank page is left out like any other blank page and does not
#: count toward the hold. MEASURED (rehearsal 7, 2026-12-02, six matters): of 21
#: ink-blank pages the hand left out 20; the one it kept (ink 0.0) held no
#: content, so leaving it out drops nothing. Keeping blanks inside a document
#: instead matched the hand on 4 of 21: position does not separate them.
INK_BLANK_TRUSTED = True
INK_DPI, INK_MARGIN = 150, 0.05
#: A pixel is ink when it is this much darker than the page's paper (the
#: median pixel inside the margins), or this much lighter. WHY (review r32, 2026-12-02): a fixed line
#: of 200 read a faint photocopy (strokes at gray 205 on white) as 0 ink, so a
#: handwritten note was called blank and left out unread.
INK_CONTRAST = 25


def _ink(path: Path, pages: list[int]) -> list[float]:
    """Each page's dark-pixel share inside its margins (1.0 when it will not render)."""
    import pymupdf

    with pymupdf.open(str(path)) as doc:
        return [_ink_of(doc, n) for n in pages]


def _ink_of(doc: Any, n: int, words_masked: bool = False) -> float:
    """Page ``n`` of an open document: its dark-pixel share inside its margins
    (1.0 when it will not render). ``words_masked``: the page's own text layer
    is painted out first, so what is counted is what is drawn beside it."""
    import numpy as np
    import pymupdf

    try:
        page = doc[n - 1]
        pix = page.get_pixmap(dpi=INK_DPI, colorspace=pymupdf.csGRAY, alpha=False)
    except Exception:  # noqa: BLE001 - a page that will not render is read, never called blank
        return 1.0
    # The picture's own bytes, counted in place. WHY (6,102-page matter,
    # 2026-12-02): ``pix.samples`` copies the whole picture on every access,
    # and it was taken once per pixel row, about 1,650 copies of a 150 dpi
    # page, about a second a scanned page.
    w, h = pix.width, pix.height
    full = np.frombuffer(pix.samples_mv, dtype=np.uint8).reshape(h, pix.stride)[:, :w]
    if words_masked:
        full = full.copy()
        k = INK_DPI / 72.0
        from ..matter.pdf import word_boxes

        for x_0, y_0, x_1, y_1 in word_boxes(page):
            full[max(0, int(y_0 * k) - 2) : int(y_1 * k) + 3, max(0, int(x_0 * k) - 2) : int(x_1 * k) + 3] = 255
    x0, y0 = int(w * INK_MARGIN), int(h * INK_MARGIN)
    grid = full[y0 : h - y0, x0 : w - x0]
    area = int(grid.size)
    if not area:
        return 1.0
    hist = np.bincount(grid.ravel(), minlength=256).cumsum()
    paper = int(np.searchsorted(hist, area / 2))
    # Darker than the paper, or lighter (a dark photograph's highlights).
    low = int(hist[paper - INK_CONTRAST - 1]) if paper - INK_CONTRAST > 0 else 0
    high = area - int(hist[paper + INK_CONTRAST]) if paper + INK_CONTRAST < 255 else 0
    return (low + high) / area


def _placed(data: Path) -> list[tuple[str, dict[str, Any]]]:
    plan = xp.load(data, pages=False)
    return [(e["letter"], f) for e in (plan or {}).get("exhibits", []) for f in e["files"]]


#: (file id, page) -> the page's text from a picture read (``exhibit_reads``).
Texts = dict[tuple[str, int], str]


def _read_in(pages: list[dict[str, Any]], fid: str, texts: Texts) -> None:
    """A page with no usable text layer takes its picture read's text, when
    there is one. A read that came back empty or garbled is not a failure and
    not a blank: the page stays a record no one is confirmed for, and the kind
    reader and the whose-page look see its picture (WHY, review 2026-12-02: an
    empty read of a blank scan held every exhibit after every read was paid)."""
    from ..matter.readable import garbled

    for p in pages:
        got = texts.get((fid, int(p["page"])))
        if got is None or p["usable"] or p["blank"]:
            continue
        if got.strip() and not garbled(got):
            p.update(text=got, usable=True, read=True)
        else:
            p.update(read=True, unread=True)


def _unopened(base: dict[str, Any], name: str, path: Path | None, ext: str) -> list[dict[str, Any]]:
    """The rows of a file code cannot read: a missing file or a Word file is
    one row; a PDF or picture that would not open is one row per page it
    reports (:func:`_page_count`), each for a person to read and never left
    out, or one ``uncounted`` row that holds the task when no count is read."""
    word = ext not in IMAGES and ext != ".pdf"
    broken = path is not None and not word
    count = _page_count(path) if broken and path is not None else None
    return [{**base, "page": n, "whose": "unconfirmed", "kind": "record", "needs_read": not word,
             "unbuildable": word, "ids": {}, "missing": path is None and not word, "unopenable": broken,
             "uncounted": broken and not count, "name": name}
            for n in range(1, (count or 1) + 1)]  # fmt: skip


def _page_count(path: Path) -> int | None:
    """The pages a PDF says it has when its pages cannot be read: a file locked
    with a password still reports its page count without the password. None
    when not even that can be read (a damaged file).
    WHY (rehearsal 5, 2026-12-02): a locked 10-page file got one row, so nine
    of its pages, two of them pages the hand kept, had no row at all."""
    import pymupdf

    try:
        with pymupdf.open(str(path)) as doc:
            return int(doc.page_count) or None
    except Exception:  # noqa: BLE001 - a file that does not open at all has no page count to read
        return None


def cannot_read(rows: list[dict[str, Any]]) -> str | None:
    """Why the exhibits cannot be read at all, before anything is paid: a
    placed file that was not pulled, or a PDF or picture that does not open.
    WHY (review 2026-12-02): such a file was priced, the other pages were paid
    for, and then the task failed or held."""
    missing = sorted({str(r.get("name") or r["id"]) for r in rows if r.get("missing")})
    broken = sorted({str(r.get("name") or r["id"]) for r in rows if r.get("unopenable")})
    if missing:
        return f"{len(missing)} document(s) placed in an exhibit were not pulled: {', '.join(missing)}"
    uncounted = sorted({str(r.get("name") or r["id"]) for r in rows if r.get("uncounted")})
    if uncounted:
        return (f"{len(uncounted)} document(s) placed in an exhibit do not open as a PDF or picture and their "
                f"page count cannot be read: {', '.join(uncounted)}")  # fmt: skip
    if broken:
        pages = sum(1 for r in rows if r.get("unopenable"))
        return (f"{len(broken)} document(s) placed in an exhibit do not open as a PDF or picture "
                f"({pages} page(s) for a person to read): {', '.join(broken)}")  # fmt: skip
    return None


#: :func:`read_pages` logs its progress every this many pages (counts only).
PROGRESS_EVERY = 500


def read_pages(
    data: Path,
    firm_data: dict[str, Any] | None,
    facts: dict[str, Any],
    texts: Texts | None = None,
    log: Any = None,
    copies: bool = True,
) -> list[dict[str, Any]]:
    """One row per page of every file placed in an exhibit, in Index order.
    ``texts``: the picture reads of pages with no usable text layer; such a
    page is then read by code as a text page is (``read`` True on its row).
    ``log``: given, a line every :data:`PROGRESS_EVERY` pages and at the end,
    with counts only (never a page's text or a file's name). ``copies``: False
    when the caller has already made files that are one file one (``exhibit_copies``)."""
    texts = texts or {}
    placed = _placed(data)
    said_at = [0]

    def progress(files: int, final: bool = False) -> None:
        if log is not None and (final or len(rows) - said_at[0] >= PROGRESS_EVERY):
            said_at[0] = len(rows)
            log(f"  exhibits: {len(rows)} page(s) of {files} of {len(placed)} document(s) read by code")

    corpus = {str(r.get("id")): r for r in json.loads((Path(data) / "corpus.json").read_text(encoding="utf-8"))}
    firm, who, firm_rules = P.firm_name(firm_data), P.client(facts), FP.rules(firm_data)
    rows: list[dict[str, Any]] = []
    sig: dict[int, dict[str, Any]] = {}
    said: dict[int, str] = {}
    prints: dict[int, str] = {}
    words: dict[int, str | None] = {}
    for done, (letter, f) in enumerate(placed, 1):
        progress(done - 1)
        c = corpus.get(str(f["id"])) or {}
        base = {"id": str(f["id"]), "letter": letter, "sha256": str(c.get("sha256") or "")}
        pulled, path = _source(data, c), _file(data, c)
        have = path or pulled  # an unconverted Word file: its own name, so it is named and left out
        ext = kind_by_bytes(have) if have else str(c.get("ext") or Path(str(f.get("name") or "")).suffix).lower()
        pages = _picture(path) or (_layers_kept(path) if path is not None and ext == ".pdf" else None)
        if pages is not None:
            _read_in(pages, base["id"], texts)
        if pages is None:
            rows.extend(_unopened(base, str(f.get("name") or ""), path, ext))
            continue
        doc = P.surnames_named("\n".join(p["text"] for p in pages), who)
        for p in pages:
            t = p["text"]
            row = {**base, "page": p["page"], "whose": "unconfirmed", "names_client": bool(doc),
                   "needs_read": not p["usable"] and not p["blank"] and not p.get("unread"),
                   "ids": {k: len(r.findall(t)) for k, r in P.IDS.items() if r.search(t)} if p["usable"] else {}}  # fmt: skip
            row["kind"] = "blank" if p["blank"] else P.kind_of(t, firm, firm_rules) if p["usable"] else "record"
            row |= {k: p[k] for k in ("by_ink", "read", "missing_part") if p.get(k)}
            if p["usable"] and not p["blank"] and FP.class_of(t, firm_rules):
                row["by_firm_rule"] = True
            rows.append(row)
            if p["print"]:
                prints[len(rows) - 1] = p["print"]
            if p["usable"]:
                words[len(rows) - 1] = text_sig(t)
            if p["usable"]:
                sig[len(rows) - 1] = {**P.signals(t, doc, who), "pic": bool(p.get("has_image")) and not p.get("read")}
                said[len(rows) - 1] = t
        _transcript(rows[len(rows) - len(pages) :], pages)
    progress(len(placed), final=True)
    P.whose(rows, sig)
    if copies:
        _duplicates(rows, prints, words)
    for i, t in said.items():
        rows[i]["heading"] = P.heading(t)
    return rows


def _transcript(rows: list[dict[str, Any]], pages: list[dict[str, Any]]) -> None:
    """A document whose question-and-answer pages are MOST of its pages (two
    at least) is a recorded statement, every page of it with a text layer (its
    title page has no Q/A), with no paid read; its scans keep their read. In any other document those pages are
    kept and named (``question_answer``). WHY (re-read 2026-12-02): two pages
    of a nurse's "Q: / A:" intake inside a 400-page chart took the whole
    chart out unread and unnamed."""
    # Every page of the document is the denominator, scans included: a chart
    # of 397 scans and 3 typed pages (2 of them Q/A) is not a statement, and
    # calling it one would clear the scans' reads (re-read 2026-12-02).
    # Only pages typed in the file count and are marked: a page read from its
    # picture keeps its own kind unless its own text is Q/A. WHY (review r32 re-read,
    # 2026-12-02): after the paid read a scanned progress note in a file of two
    # typed Q/A pages had text, so the stage pass took it out as a statement
    # while the price pass had kept it; the same page must decide the same way.
    typed = [p["usable"] and not p.get("read") for p in pages]
    qa = [p["usable"] and P.transcript(p["text"]) for p in pages]
    typed_qa = sum(q and t for q, t in zip(qa, typed))
    if typed_qa >= 2 and 2 * typed_qa > len(pages):
        for r, p, t, q in zip(rows, pages, typed, qa):
            if t or q:
                r["kind"], r["needs_read"] = "recorded_statement", False
        return
    for r, is_qa in zip(rows, qa):
        if is_qa and r["kind"] == "record":
            r["kind"] = "question_answer"


def _duplicates(rows: list[dict[str, Any]], prints: dict[int, str], words: dict[int, str | None]) -> None:
    """A second copy (``exhibit_pages_rules.duplicates``: a whole repeated
    file, never repeated pages or text) is left out;
    it needs no paid read, since its first copy is the one that counts. Blank
    and the firm's own paper keep their kind."""
    for i in P.duplicates(rows, prints, words):
        if rows[i]["kind"] == "record" and not rows[i].get("unbuildable"):
            rows[i]["kind"], rows[i]["needs_read"] = "duplicate", False


# ---- deciding -------------------------------------------------------------------------------
def decision_of(row: dict[str, Any]) -> str:
    """The fixed map from (needs a read, whose, kind) to a decision: keep by
    default. Left out: another person's page (named), or a narrow rule's kind
    (:data:`LEAVE_OUT`), a read page's text going through the same rules as a
    typed page's. A scan code called blank from its ink alone (``by_ink``) is
    left out named, and so is a picture's page nothing of which could be read. Kept: the client's record; every other page is kept and
    named for review (:data:`REVIEW` and unconfirmed pages)."""
    if row.get("unbuildable") or row.get("missing_part") == "lost":
        return "leave_out_named"
    if row.get("needs_read"):
        return "needs_read"
    if row["whose"] == "other" or row.get("by_ink"):
        return "leave_out_named"
    if row["kind"] in LEAVE_OUT:
        return "leave_out"
    return "keep" if row["whose"] == "client" and row["kind"] not in REVIEW else "keep_named"


def certain(row: dict[str, Any]) -> bool:
    """Left out by one of code's narrow rules (:data:`LEAVE_OUT`), blank pages
    included (a duplex scan's back pages are half the file: review
    2026-12-02). Every other left-out page counts toward ``exhibit_stage``'s
    hold, including a page the FIRM's page rules left out (``by_firm_rule``):
    a firm rule that matches too widely (a vendor's name printed on every page
    it delivers) stops the set for SMD, never empties a client document
    silently (re-read 2026-12-02). A scan called blank from its ink alone
    (``by_ink``) counts too while :data:`INK_BLANK_TRUSTED` is False; it is
    True since the ink line was measured (rehearsal 7, 2026-12-02)."""
    if row["whose"] == "other" or row.get("by_firm_rule") or (row.get("by_ink") and not INK_BLANK_TRUSTED):
        return False
    return row["kind"] in LEAVE_OUT


def review_class(row: dict[str, Any]) -> str:
    """Why a page is kept and named for review, as the attorney notes name it."""
    return str(row["kind"]) if row["kind"] in REVIEW else "unconfirmed"


def class_of(row: dict[str, Any]) -> str:
    """What a left-out page is, for the attorney's counts and the answer key."""
    if row.get("missing_part") == "lost":
        return "damaged"
    return "other" if row["whose"] == "other" else "word_file" if row.get("unbuildable") else str(row["kind"])


def decide(data: Path, rows: list[dict[str, Any]], firm_data: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Every row with its ``decision``; writes the page map ``exhibit_plan.load`` reads.

    The firm's ``never`` rows are file-name patterns and apply to whole files
    at placement (``exhibit_plan``), never to a page's heading: WHY (review
    2026-12-02) a rule naming an insurer took out every page of a client's
    record whose header read "Primary Insurance: <insurer>". ``firm_data`` is
    kept for the callers' signature."""
    del firm_data
    out = [{k: v for k, v in r.items() if k != "heading"} for r in rows]
    for r in out:
        r["decision"] = decision_of(r)
    return write_map(data, out)


def write_map(data: Path, out: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The page map ``exhibit_plan.load`` reads, from decided rows (also a change's rows)."""
    files: dict[str, dict[str, Any]] = {}
    for r in out:
        f = files.setdefault(r["id"], {"sha256": r["sha256"], "letter": r["letter"], "kept": [], "needs_read": [],
                                       "left": {}})  # fmt: skip
        if r["decision"] in KEPT:
            f["kept"].append(r["page"])
        elif r["decision"] == "needs_read":
            f["needs_read"].append(r["page"])
        else:
            f["left"][class_of(r)] = f["left"].get(class_of(r), 0) + 1
    _atomic(Path(data) / PAGE_MAP, {"files": files, "rows": out})
    return out


def _atomic(p: Path, body: Any) -> None:
    tmp = p.with_name(f".{p.name}.tmp")
    tmp.write_text(json.dumps(body, indent=1), encoding="utf-8")
    tmp.replace(p)


# ---- building -------------------------------------------------------------------------------
def _cover(letter: str) -> Any:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    # One letter stands where it always has; a longer mark (a number, two letters) is moved left by half of what
    # it adds, so the title stays centred.
    more = pymupdf.get_text_length(letter[1:], fontname="helv", fontsize=36)
    page.insert_text((page.rect.width / 2 - 110 - more / 2, page.rect.height / 2), f"EXHIBIT {letter}", fontsize=36)
    return doc


def _trimmed(path: Path, kept: list[int]) -> Any:
    """A copy of the source with every page not kept deleted (copy and delete,
    never a page-by-page insert); an image file becomes a one-page PDF."""
    import pymupdf

    src = pymupdf.open(str(path))
    if not src.is_pdf:
        pdf_bytes = src.convert_to_pdf()
        src.close()
        src = pymupdf.open("pdf", pdf_bytes)
    keep = set(kept)
    drop = [i for i in range(len(src)) if i + 1 not in keep]
    if drop:
        src.delete_pages(drop)
    return src


def buildable(plan: dict[str, Any], files: dict[str, Any]) -> list[dict[str, Any]]:
    """The Index's exhibits that hold a document and have no page still needing a read."""
    return [e for e in plan["exhibits"]
            if e["files"] and not any((files.get(str(f["id"])) or {}).get("needs_read") for f in e["files"])]  # fmt: skip


def build(data: Path, outdir: Path) -> list[dict[str, Any]]:
    """One PDF per buildable exhibit: a cover, then each document's kept pages in Index order."""
    from ..matter import pdf

    plan, pm = xp.load(data), _read(Path(data) / PAGE_MAP)
    if plan is None or pm is None:
        return []
    corpus = {str(r.get("id")): r for r in json.loads((Path(data) / "corpus.json").read_text(encoding="utf-8"))}
    outdir.mkdir(parents=True, exist_ok=True)
    built: list[dict[str, Any]] = []
    for e in buildable(plan, pm["files"]):
        out, docs = _cover(e["letter"]), []
        try:
            for f in e["files"]:
                fid = str(f["id"])
                kept, path = sorted(pm["files"].get(fid, {}).get("kept") or []), _file(data, corpus.get(fid) or {})
                if path is None or not kept:
                    raise FileNotFoundError(f"Exhibit {e['letter']}: document {fid} has no source file or no page")
                src = _trimmed(path, kept)
                out.insert_pdf(src)
                src.close()
                docs.append({"id": fid, "sha256": pm["files"][fid]["sha256"], "pages": kept})
            target = outdir / f"Exhibit {e['letter']}.pdf"
            out.save(str(target), garbage=3, deflate=True)
            built.append({"letter": e["letter"], "title": e["title"], "path": str(target), "pages": len(out),
                          "documents": docs})  # fmt: skip
        finally:
            out.close()
            pdf.release()
    return built


def _read(p: Path) -> Any:
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


# ---- the check ------------------------------------------------------------------------------
def check(data: Path, built: list[dict[str, Any]]) -> str | None:
    """None when the built exhibits are the Index's: the same exhibits, the
    same documents in the same order, each with the page map's kept pages, and
    each PDF a cover plus those pages. Else the first miss, as ``exhibit_hold``."""
    from ..matter import pdf

    plan, pm = xp.load(data), _read(Path(data) / PAGE_MAP)
    if plan is None or pm is None:
        return f"{HOLD}: no exhibit plan or page map to check against"
    want = {e["letter"]: e for e in buildable(plan, pm["files"])}
    got = {str(b["letter"]): b for b in built}
    if set(want) != set(got):
        return f"{HOLD}: exhibits built {sorted(got)}, the Index holds {sorted(want)}"
    for letter, e in want.items():
        b = got[letter]
        ids = [str(d["id"]) for d in b["documents"]]
        if ids != [str(f["id"]) for f in e["files"]]:
            return f"{HOLD}: Exhibit {letter}'s documents or their order differ from the Index"
        for d in b["documents"]:
            if sorted(d["pages"]) != sorted(pm["files"].get(str(d["id"]), {}).get("kept") or []):
                return f"{HOLD}: Exhibit {letter} document {d['id']} holds other pages than the page map keeps"
        n = 1 + sum(len(d["pages"]) for d in b["documents"])
        actual = len(pdf.page_texts(Path(b["path"]))) if Path(b["path"]).is_file() else -1
        if not b["pages"] == n == actual:
            return f"{HOLD}: Exhibit {letter} has {actual} pages, a cover and its kept pages are {n}"
    return None


# ---- the dark entry -------------------------------------------------------------------------
def enabled(firm_data: dict[str, Any] | None) -> bool:
    scope = (firm_data or {}).get("response_scope")
    ex = scope.get(xp.KEY) if isinstance(scope, dict) else None
    return isinstance(ex, dict) and ex.get("build") is True and xp.table(firm_data) is not None


def run(data: Path, firm_data: dict[str, Any] | None, facts: dict[str, Any]) -> dict[str, Any] | None:
    """Read, decide, build and check, when the firm switched the build on and
    the task has an exhibit plan; None, and nothing written, otherwise."""
    if not enabled(firm_data) or xp.load(data) is None:
        return None
    rows = decide(data, read_pages(data, firm_data, facts), firm_data)
    built = build(data, Path(data) / OUT_DIR)
    rec = {"built": built, "hold": check(data, built), "summary": summary(data, rows, built)}
    _atomic(Path(data) / BUILT, rec)
    return rec


def compress(nums: list[int]) -> str:
    """Page numbers as ranges: [1, 2, 3, 7] reads "1-3, 7"."""
    if not nums:
        return ""
    nums = sorted(set(nums))
    out: list[str] = []
    s = p = nums[0]
    for n in nums[1:]:
        if n == p + 1:
            p = n
            continue
        out.append(f"{s}-{p}" if s != p else f"{s}")
        s = p = n
    out.append(f"{s}-{p}" if s != p else f"{s}")
    return ", ".join(out)


def summary(data: Path, rows: list[dict[str, Any]], built: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Per exhibit, with no page text and no names: documents, kept page
    ranges, left-out pages by class, pages needing a read, ID-count pages."""
    plan = xp.load(data) or {"exhibits": []}
    made = {b["letter"] for b in built}
    per: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        per.setdefault(r["letter"], []).append(r)
    out = []
    for e in plan["exhibits"]:
        mine = per.get(e["letter"], [])
        kept: dict[str, list[int]] = {}
        for r in mine:
            if r["decision"] in KEPT:
                kept.setdefault(r["id"], []).append(r["page"])
        out.append({
            "letter": e["letter"], "built": e["letter"] in made,
            "documents": [{"id": str(f["id"]), "kept": compress(kept.get(str(f["id"]), []))} for f in e["files"]],
            "left_out": dict(Counter(class_of(r) for r in mine if r["decision"] not in KEPT | {"needs_read"})),
            "named": sum(r["decision"] in {"keep_named", "leave_out_named"} for r in mine),
            "review": sum(r["decision"] == "keep_named" for r in mine),
            "review_by": dict(sorted(Counter(review_class(r) for r in mine if r["decision"] == "keep_named").items())),
            "needs_read": sum(r["decision"] == "needs_read" for r in mine),
            "id_pages": sum(bool(r.get("ids")) for r in mine if r["decision"] in KEPT),
        })  # fmt: skip
    return out


def main(argv: list[str] | None = None) -> int:
    import argparse
    import shutil

    import yaml

    ap = argparse.ArgumentParser(prog="python -m tasks.drafting.exhibits", description=(__doc__ or "").split("\n")[0])
    ap.add_argument("data", type=Path, help="a saved task's data directory (scope.json, corpus.json, raw/)")
    ap.add_argument("--firm", type=Path, required=True, help="the firm's drafting-firm.yaml")
    ap.add_argument("--work", type=Path, help="where to write (default: <data>/../exhibits.replay)")
    a = ap.parse_args(argv)
    firm = yaml.safe_load(a.firm.read_text(encoding="utf-8"))
    work = (a.work or a.data.parent / "exhibits.replay") / "data"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    for p in a.data.iterdir():
        if p.is_file() and p.suffix in (".json", ".jsonl"):
            shutil.copy2(p, work / p.name)
    if (a.data / "raw").is_dir():
        (work / "raw").symlink_to((a.data / "raw").resolve())
    (work / PAGE_MAP).unlink(missing_ok=True)
    if xp.load(work) is None:
        xp.run(work, firm, [{"variant": xp.PRODUCTION}])
    facts = _read(work / "facts.json") or {}
    rows = decide(work, read_pages(work, firm, facts), firm)
    built = build(work, work / OUT_DIR)
    hold = check(work, built)
    digest = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()[:12]
    for s in summary(work, rows, built):
        print(json.dumps(s, sort_keys=True))
    print(f"client date of birth on file: {'yes' if facts.get('client_dob') else 'no'}; check: {hold or 'ok'}; "
          f"rows {len(rows)} ({digest}); written under {work}")  # fmt: skip
    return 0 if hold is None else 1


if __name__ == "__main__":
    raise SystemExit(main())
