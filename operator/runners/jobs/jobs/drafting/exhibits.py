"""The exhibit PDFs for a production response: every page read and decided, then built. $0 here.

WHY (2026-12-01). The firm asked for the exhibits with every response to
requests for production. The lane wrote only the Index of Exhibits, placed by
file and folder name (``exhibit_plan``) without reading a page, and the hand
work that day found what that produces: an index listing another person's
466-page chart, the firm's own request letters and authorizations, and 752 of
11,023 pages that had to come out. This module reads every page of every file
placed in an exhibit, decides by code whether it goes in, and builds each
exhibit as a cover page and the kept pages in Index order.

DARK: nothing runs unless the firm sets ``response_scope.exhibits.build: true``
(:func:`run`). No model is called in this module; a page whose text layer
cannot be trusted is ``needs_read`` and its exhibit is not built (the paid
reader arrives with the wiring, in the lane's next change).

Steps, each a public function so the replay and the tests drive the real ones:

1. :func:`read_pages`: one row per page with ``whose`` and ``kind``.
   Usable text is ``matter/readable``'s tests (``vision_pages``, restated per
   page in :func:`_pictured`, ``garbled``, ``junk_page``,
   ``litigation_garbled``); another person's date of birth is
   ``medchron/gates/foreign_identity.findings``; a second copy is a repeated
   file or a run of ``exhibit_pages_rules.DUPLICATE_RUN`` identical pages,
   never repeated words.
2. :func:`decide`: ``decision`` per row by one fixed map, the firm's ``never``
   rows applied to each page's heading, and the page map ``exhibit_plan.load``
   reads (a document with no page kept leaves its exhibit and the Index).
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
* ``unconfirmed``: anything else. An unconfirmed record page is kept and named
  for the attorney, never left out.

Run on a saved job's data directory (the workspace's comparison with a
hand-corrected set; writes only under ``--work``)::

    python -m jobs.drafting.exhibits <data dir> --firm <drafting-firm.yaml> [--work <dir>]
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from . import exhibit_pages_rules as P, exhibit_plan as xp

PAGE_MAP = xp.PAGE_MAP
BUILT = "exhibits-built.json"
OUT_DIR = "exhibits"
HOLD = "exhibit_hold"
KEPT = frozenset({"keep", "keep_named"})
#: Kinds left out without a word to the attorney beyond a count.
PAPERWORK = frozenset({"cover", "request_letter", "authorization", "vendor_index", "blank", "duplicate"})
IMAGES = frozenset({".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".gif", ".webp"})


# ---- reading --------------------------------------------------------------------------------
def _source(data: Path, row: dict[str, Any]) -> Path | None:
    raw = str(row.get("path") or "")
    if not raw:
        return None
    for cand in (Path(raw), Path(data) / raw, Path(data) / "raw" / Path(raw).name):
        if cand.is_file():
            return cand
    return None


_DO = re.compile(rb"/([^\s/\[\]()<>{}%]+)\s+Do\b")


def _xobject(doc: Any, xref: int, name: str) -> int:
    """The xref a page's ``/<name> Do`` draws: the page's resources, then its
    parents' (inherited resources). One dictionary lookup per level, never the
    page's whole image list (see :func:`_layers`)."""
    for _ in range(16):
        kind, val = doc.xref_get_key(xref, f"Resources/XObject/{name}")
        if kind == "xref":
            return int(val.split()[0])
        kind, val = doc.xref_get_key(xref, "Parent")
        if kind != "xref":
            return 0
        xref = int(val.split()[0])
    return 0


def _print(doc: Any, page: Any, streams: dict[int, str]) -> str:
    """The page's content fingerprint: its drawing instructions and the raw
    bytes of every object it draws (pictures, forms), each hashed once per file."""
    body = page.read_contents() or b""
    h = hashlib.sha256(body)
    for name in _DO.findall(body):
        x = _xobject(doc, page.xref, name.decode("latin-1"))
        if x and x not in streams:
            streams[x] = hashlib.sha256(doc.xref_stream_raw(x) or b"").hexdigest()
        h.update(streams[x].encode() if x else b"?" + name)
    return h.hexdigest()


def _pictured(page: Any, text: str, boxes: list[Any]) -> bool:
    """``readable.vision_pages`` for one page, with the page's drawn pictures
    (``boxes``) in place of its image list: the same candidates (thin, garbled
    or short text) and the same tests (``thin``, ``garbled``, picture cover,
    ``drawn_text``)."""
    from ..matter import readable as R

    thin_or_bad = R.thin(text) or R.garbled(text)
    if not (thin_or_bad or len(re.sub(r"\s", "", text or "")) < R.DRAWN_TEXT_CHARS):
        return False
    if boxes:
        area = abs(page.rect)
        cover = sum(abs(b & page.rect) for b in boxes) / area if area else 0.0
        return thin_or_bad or (R._body_chars(text) < R.IMAGE_PAGE_CHARS and cover >= R.IMAGE_PAGE_AREA)
    return R.drawn_text(page)


def _layers(path: Path) -> list[dict[str, Any]] | None:
    """Each page's text, picture flag, usable verdict and content fingerprint;
    None when the PDF does not open.

    WHY one open and no image list (2026-12-01): ``pdf.record_layers`` and
    ``readable.vision_pages`` ask each page for ``get_images()`` (and
    ``get_image_rects`` per image), which walks the page's whole resource
    dictionary. A scanner that puts every page's picture in one dictionary
    shared by all pages makes that walk as long as the file: a 1,531-page
    file took about 40 minutes. Here each page is run once through MuPDF's
    bounding-box device (``get_bboxlog``: the pictures it actually draws and
    where), so the work per page does not grow with the file."""
    import pymupdf

    from .. import unopened
    from ..matter import pdf
    from ..matter.readable import garbled, junk_page, litigation_garbled

    pages: list[dict[str, Any]] = []
    try:
        with pymupdf.open(str(path)) as doc:
            unopened.refuse_locked(doc)
            streams: dict[int, str] = {}
            for i, page in enumerate(doc, 1):
                text = page.get_text() or ""
                boxes = [pymupdf.Rect(b) for k, b in page.get_bboxlog() if k in ("fill-image", "fill-imgmask")]
                t = text.strip()
                pictured = _pictured(page, text, boxes)
                pages.append({
                    "page": i, "text": text, "has_image": bool(boxes), "print": _print(doc, page, streams),
                    "usable": bool(t) and not pictured and not (litigation_garbled(t) or garbled(t) or junk_page(t)),
                    "blank": not t and not pictured and not boxes,
                })  # fmt: skip
    except Exception:  # noqa: BLE001 - a PDF that does not open is read by a person or a picture read
        return None
    finally:
        pdf.release()
    return pages


def _placed(data: Path) -> list[tuple[str, dict[str, Any]]]:
    plan = xp.load(data, pages=False)
    return [(e["letter"], f) for e in (plan or {}).get("exhibits", []) for f in e["files"]]


def read_pages(data: Path, firm_data: dict[str, Any] | None, facts: dict[str, Any]) -> list[dict[str, Any]]:
    """One row per page of every file placed in an exhibit, in Index order."""
    corpus = {str(r.get("id")): r for r in json.loads((Path(data) / "corpus.json").read_text(encoding="utf-8"))}
    firm, who = P.firm_name(firm_data), P.client(facts)
    rows: list[dict[str, Any]] = []
    sig: dict[int, dict[str, Any]] = {}
    texts: dict[int, str] = {}
    prints: dict[int, str] = {}
    for letter, f in _placed(data):
        c = corpus.get(str(f["id"])) or {}
        base = {"id": str(f["id"]), "letter": letter, "sha256": str(c.get("sha256") or "")}
        path = _source(data, c)
        ext = (path.suffix if path else str(c.get("ext") or Path(str(f.get("name") or "")).suffix)).lower()
        pages = _layers(path) if path is not None and ext == ".pdf" else None
        if pages is None:
            # An image, a PDF that would not open, a missing file, or a Word file: one row.
            word = ext not in IMAGES and ext != ".pdf"
            rows.append({**base, "page": 1, "whose": "unconfirmed", "kind": "record", "needs_read": not word,
                         "unbuildable": word, "ids": {}})  # fmt: skip
            continue
        doc = P.surnames_named("\n".join(p["text"] for p in pages), who)
        for p in pages:
            t = p["text"]
            row = {**base, "page": p["page"], "whose": "unconfirmed", "needs_read": not p["usable"] and not p["blank"],
                   "ids": {k: len(r.findall(t)) for k, r in P.IDS.items() if r.search(t)} if p["usable"] else {}}  # fmt: skip
            row["kind"] = "blank" if p["blank"] else P.kind_of(t, firm) if p["usable"] else "record"
            rows.append(row)
            prints[len(rows) - 1] = p["print"]
            if p["usable"]:
                sig[len(rows) - 1] = P.signals(t, doc, who)
                texts[len(rows) - 1] = t
    P.whose(rows, sig)
    _duplicates(rows, prints)
    for i, t in texts.items():
        rows[i]["heading"] = P.heading(t)
    return rows


def _duplicates(rows: list[dict[str, Any]], prints: dict[int, str]) -> None:
    """A second copy (``exhibit_pages_rules.duplicates``: a repeated file or a
    run of ``DUPLICATE_RUN`` identical pages, never repeated text) is left out;
    it needs no paid read, since its first copy is the one that counts. Blank
    and the firm's own paper keep their kind."""
    for i in P.duplicates(rows, prints):
        if rows[i]["kind"] == "record" and not rows[i].get("unbuildable"):
            rows[i]["kind"], rows[i]["needs_read"] = "duplicate", False


# ---- deciding -------------------------------------------------------------------------------
def decision_of(row: dict[str, Any]) -> str:
    """The fixed map from (needs a read, whose, kind) to a decision."""
    if row.get("unbuildable"):
        return "leave_out_named"
    if row.get("needs_read"):
        return "needs_read"
    if row["whose"] == "other" or row["kind"] == "correspondence":
        return "leave_out_named"
    if row["kind"] in PAPERWORK:
        return "leave_out"
    return "keep" if row["whose"] == "client" else "keep_named"


def class_of(row: dict[str, Any]) -> str:
    """What a left-out page is, for the attorney's counts and the answer key."""
    return "other" if row["whose"] == "other" else "word_file" if row.get("unbuildable") else str(row["kind"])


def decide(data: Path, rows: list[dict[str, Any]], firm_data: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Every row with its ``decision``; writes the page map ``exhibit_plan.load`` reads."""
    t = xp.table(firm_data)
    never = [(n.reason, n.names) for n in (t.never if t else ()) if n.names]
    out: list[dict[str, Any]] = []
    for r in rows:
        r = {k: v for k, v in r.items() if k != "heading"} | {"_h": r.get("heading") or ""}
        if r["kind"] == "record" and not r.get("needs_read"):
            hit = next((why for why, pats in never if any(p.search(r["_h"]) for p in pats)), None)
            if hit is not None:
                r["kind"], r["never"] = "correspondence", hit
        r["decision"] = decision_of(r)
        out.append({k: v for k, v in r.items() if k != "_h"})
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
    page.insert_text((page.rect.width / 2 - 110, page.rect.height / 2), f"EXHIBIT {letter}", fontsize=36)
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
    drop = [i for i in range(len(src)) if i + 1 not in set(kept)]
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
                kept, path = sorted(pm["files"].get(fid, {}).get("kept") or []), _source(data, corpus.get(fid) or {})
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
    the job has an exhibit plan; None, and nothing written, otherwise."""
    if not enabled(firm_data) or xp.load(data) is None:
        return None
    rows = decide(data, read_pages(data, firm_data, facts), firm_data)
    built = build(data, Path(data) / OUT_DIR)
    rec = {"built": built, "hold": check(data, built), "summary": summary(data, rows, built)}
    _atomic(Path(data) / BUILT, rec)
    return rec


def summary(data: Path, rows: list[dict[str, Any]], built: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Per exhibit, with no page text and no names: documents, kept page
    ranges, left-out pages by class, pages needing a read, ID-count pages."""
    from ..stages.strip import compress

    plan = xp.load(data) or {"exhibits": []}
    made = {b["letter"] for b in built}
    out = []
    for e in plan["exhibits"]:
        mine = [r for r in rows if r["letter"] == e["letter"]]
        kept: dict[str, list[int]] = {}
        for r in mine:
            if r["decision"] in KEPT:
                kept.setdefault(r["id"], []).append(r["page"])
        out.append({
            "letter": e["letter"], "built": e["letter"] in made,
            "documents": [{"id": str(f["id"]), "kept": compress(kept.get(str(f["id"]), []))} for f in e["files"]],
            "left_out": dict(Counter(class_of(r) for r in mine if r["decision"] not in KEPT | {"needs_read"})),
            "named": sum(r["decision"] in {"keep_named", "leave_out_named"} for r in mine),
            "needs_read": sum(r["decision"] == "needs_read" for r in mine),
            "id_pages": sum(bool(r.get("ids")) for r in mine if r["decision"] in KEPT),
        })  # fmt: skip
    return out


def main(argv: list[str] | None = None) -> int:
    import argparse
    import shutil

    import yaml

    ap = argparse.ArgumentParser(prog="python -m jobs.drafting.exhibits", description=(__doc__ or "").split("\n")[0])
    ap.add_argument("data", type=Path, help="a saved job's data directory (scope.json, corpus.json, raw/)")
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
