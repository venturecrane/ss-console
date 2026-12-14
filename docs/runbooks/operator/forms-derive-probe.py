"""Why a firm's served DISC-001 (Rev. January 1, 2024) is refused by
``firm_blank.derive``: one read-only pass that prints CODES AND NUMBERS ONLY.
Scratch: lives on the never-merged branch scratch/forms-derive-probe, built on
#4621's code.

Run on the client's ops workspace, from a clone of that branch, with the live
jobs venv::

    PY=~/dev/ss-console/operator/runners/jobs/.venv/bin/python
    $PY -I forms-derive-probe.py DIR [--ids ID ... | --ids-file F] \
        --runner CLONE/operator/runners/jobs \
        --reference CLONE/operator/runners/jobs/tools/forms/disc001-rev-2024-01-01.pdf

``DIR`` is searched for PDFs; with ids only files whose path contains one are
probed, each labelled by that id (else by its sha256's first 12 hex). Nothing
from a document is printed: no file or folder name, no field name or value,
no page text, no exception message, no metadata value. One JSON object a line.

Per file:

* ``derive``: ``derives`` or the refusal's code (A_printed_pages, E_extras, ...);
* the file: pages, revision code, widget counts by type, producer category
  (acrobat, livecycle, word, print_to_pdf, scanner, other_software, unknown:
  read from the producer and creator, printed as the category only);
* per page that differs from the court's printed text (the derive check:
  widgets removed, every optional-content layer on): line counts expected and
  found, lines added and missing, the added lines by SHAPE (a line counts
  once, in the first shape it matches, in this order: inside_field_rect,
  revision_footer, page_number, stamp_like (a date or a filing word),
  header_footer_band, other), content streams expected vs found and
  ``extra_contents`` (an added overlay; note a PyMuPDF edit also wraps the
  page in extra streams), and whether any added line sits inside a field's
  rectangle (a flattened value);
* ``printed_order_only``: the page's words are the court's, in another order.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

#: Bands at the top and bottom of a US Letter page where a header or footer sits.
HEADER_PT, FOOTER_PT = 40.0, 50.0
_DATE = re.compile(
    r"\b(\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}|(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4})\b",
    re.I,
)
_STAMP_WORDS = re.compile(r"\b(received|filed|endorsed|served|conformed|copy|clerk|deputy|by mail|by email)\b", re.I)
_PAGE_NO = re.compile(r"^(page\s*)?\d{1,3}(\s*(of|/)\s*\d{1,3})?$", re.I)
_REV = re.compile(r"\bRev\.\s*[A-Z][a-z]+\s+\d{1,2}\s*,\s*\d{4}\b|\[Rev\.", re.I)
PRODUCERS = (
    ("livecycle", re.compile(r"designer|livecycle", re.I)),
    ("acrobat", re.compile(r"acrobat|adobe pdf library|distiller|adobe", re.I)),
    ("word", re.compile(r"microsoft.*word|word for|docx", re.I)),
    ("print_to_pdf", re.compile(r"print to pdf|quartz|mac os|macos|ghostscript|pdfcreator|bullzip|cutepdf|skia|chrome", re.I)),
    ("scanner", re.compile(r"scan|canon|xerox|ricoh|epson|konica|kyocera|sharp|brother|fujitsu|paperport|hp ", re.I)),
)


def _import_jobs(runner: str | None) -> str:
    if runner and (Path(runner) / "jobs" / "drafting" / "forms").is_dir():
        sys.path.insert(0, str(Path(runner).resolve()))
    import jobs

    where = Path(jobs.__file__).resolve()
    return "runner" if runner and str(where).startswith(str(Path(runner).resolve())) else "elsewhere"


def _out(obj: dict[str, Any]) -> None:
    print(json.dumps(obj, sort_keys=True), flush=True)


def _ws(t: str) -> str:
    return " ".join(t.split())


def _code(msg: str) -> str:
    table = [
        ("printed pages are not the court form", "A_printed_pages"),
        ("labels not printed exactly once", "B_labels"),
        ("names no field", "B_label_no_field"),
        ("two fields equally near", "B_label_tie"),
        ("two labels name the same field", "B_label_shared"),
        ("text fields no label names", "C_unnamed_text_fields"),
        ("sits in", "D_box_placement"),
        ("printed boxes with no checkbox", "D_box_missing"),
        ("widgets that are not form fields", "E_extras"),
        ("not empty", "F_field_not_empty"),
        ("is not a field of this blank's layout", "F_widget_not_in_layout"),
        ("is found", "F_widget_count"),
        ("does not open", "open_failed"),
    ]
    return next((c for k, c in table if k in msg), "other")


def _producer(doc: Any) -> str:
    meta = doc.metadata or {}
    text = f"{meta.get('producer') or ''} {meta.get('creator') or ''}"
    if not text.strip():
        return "unknown"
    return next((name for name, rx in PRODUCERS if rx.search(text)), "other_software")


def _lines(data: bytes) -> list[list[tuple[str, tuple[float, float, float, float]]]]:
    """Each page's printed lines (widgets removed, every layer on): text and box."""
    from jobs.drafting.forms import form_fill
    from jobs.matter import pdf as matter_pdf

    with form_fill.open_pdf(form_fill.printed_only(data)) as doc:
        return [[(_ws(t), b) for t, b in matter_pdf.text_lines(p) if _ws(t)] for p in doc]


def _contents_count(doc: Any, i: int) -> int:
    return len(doc[i].get_contents())


def _shape(text: str, box: tuple[float, ...], height: float, fields: list[Any]) -> str:
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    if any(r.x0 <= cx <= r.x1 and r.y0 <= cy <= r.y1 for r in fields):
        return "inside_field_rect"
    if _REV.search(text):
        return "revision_footer"
    if _PAGE_NO.match(text):
        return "page_number"
    if _DATE.search(text) or _STAMP_WORDS.search(text):
        return "stamp_like"
    if box[3] <= HEADER_PT or box[1] >= height - FOOTER_PT:
        return "header_footer_band"
    return "other"


def _page_rows(data: bytes, reference: bytes, cat: Any) -> list[dict[str, Any]]:
    import pymupdf

    from jobs.drafting.forms import firm_blank, form_fill

    blank = firm_blank.clear(data)
    got_hash = form_fill.printed_text_sha256(blank)
    got, want = _lines(blank), _lines(reference)
    rows: list[dict[str, Any]] = []
    with pymupdf.open(stream=data, filetype="pdf") as doc, pymupdf.open(stream=reference, filetype="pdf") as ref:
        for i in range(min(doc.page_count, ref.page_count)):
            if i < len(cat.page_text_sha256) and got_hash[i] == cat.page_text_sha256[i]:
                continue
            g = collections.Counter(t for t, _ in got[i])
            w = collections.Counter(t for t, _ in want[i])
            added_texts = g - w
            fields = [w_.rect for w_ in doc[i].widgets()]
            shapes: collections.Counter[str] = collections.Counter()
            left = collections.Counter(added_texts)
            for t, box in got[i]:
                if left[t] > 0:
                    left[t] -= 1
                    shapes[_shape(t, box, doc[i].rect.height, fields)] += 1
            words_same = sorted(" ".join(t for t, _ in got[i]).split()) == sorted(" ".join(t for t, _ in want[i]).split())
            rows.append(
                {
                    "page": i + 1,
                    "lines_expected": sum(w.values()),
                    "lines_found": sum(g.values()),
                    "lines_added": sum(added_texts.values()),
                    "lines_missing": sum((w - g).values()),
                    "added_by_shape": dict(shapes),
                    "contents_expected": _contents_count(ref, i),
                    "contents_found": _contents_count(doc, i),
                    "extra_contents": _contents_count(doc, i) > _contents_count(ref, i),
                    "added_inside_field_rect": shapes.get("inside_field_rect", 0) > 0,
                    "printed_order_only": words_same and not sum(added_texts.values()),
                }
            )
    return rows


def probe(label: str, data: bytes, cat: Any, reference: bytes | None) -> dict[str, Any]:
    import pymupdf

    from jobs.drafting.forms import firm_blank

    row: dict[str, Any] = {"file": label, "bytes": len(data)}
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:  # noqa: BLE001
        return {**row, "open": "failed", "error_type": type(exc).__name__}
    with doc:
        rev = firm_blank.revision(data)
        row["pages"] = doc.page_count
        row["revision"] = {"Rev. January 1, 2024": "2024", "Rev. January 1, 2008": "2008"}.get(rev or "", "none_or_multi")
        row["producer"] = _producer(doc)
        row["widgets_by_type"] = dict(collections.Counter(w.field_type_string for p in doc for w in p.widgets()))
    firm_blank._DERIVED.clear()
    try:
        firm_blank.derive(data, cat, check=True)
        row["derive"] = "derives"
    except firm_blank.FirmBlankError as exc:
        row["derive"] = _code(str(exc))
    if reference is not None and row["derive"] != "derives":
        try:
            row["differing_pages"] = _page_rows(data, reference, cat)
        except Exception as exc:  # noqa: BLE001
            row["differing_pages"] = f"failed:{type(exc).__name__}"
    return row


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("dir", type=Path)
    ap.add_argument("--ids", nargs="*", default=None)
    ap.add_argument("--ids-file", type=Path, default=None, help="one file id per line")
    ap.add_argument("--runner", required=True, help="CLONE/operator/runners/jobs (the code under test)")
    ap.add_argument("--reference", type=Path, required=True, help="the court's disc001-rev-2024-01-01.pdf")
    args = ap.parse_args(argv)
    jobs_from = _import_jobs(args.runner)
    import pymupdf

    from jobs.drafting.forms import catalog

    cat = catalog.load()
    reference = args.reference.read_bytes() if args.reference.is_file() else None
    ref_ok = reference is not None and hashlib.sha256(reference).hexdigest() == cat.sha256
    _out({"probe": "forms-derive", "jobs_from": jobs_from, "pymupdf": pymupdf.VersionBind, "catalogue": cat.revision,
          "reference": "ok" if ref_ok else ("wrong_sha" if reference else "absent")})  # fmt: skip
    if jobs_from != "runner" or not ref_ok:
        return 2
    ids = list(args.ids or [])
    if args.ids_file:
        ids += [ln.strip() for ln in args.ids_file.read_text().splitlines() if ln.strip()]
    pdfs = sorted(p for p in args.dir.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf")
    done: set[str] = set()
    tally: collections.Counter[str] = collections.Counter()
    for path in pdfs:
        label = None
        if ids:
            label = next((i for i in ids if i in str(path)), None)
            if label is None:
                continue
        data = path.read_bytes()
        label = label or hashlib.sha256(data).hexdigest()[:12]
        if label in done:
            label = f"{label}#{hashlib.sha256(data).hexdigest()[:8]}"
        done.add(label)
        try:
            row = probe(label, data, cat, reference)
        except Exception as exc:  # noqa: BLE001 - one file never stops the pass, and no message is printed
            row = {"file": label, "probe": "failed", "error_type": type(exc).__name__}
        tally[str(row.get("derive", "probe_failed"))] += 1
        _out(row)
    _out({"summary": dict(tally), "files": len(done),
          "ids_without_pdf": sum(1 for i in ids if not any(d.split("#")[0] == i for d in done))})  # fmt: skip
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
