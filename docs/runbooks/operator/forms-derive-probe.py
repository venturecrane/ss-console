"""Why a firm's served DISC-001 (Rev. January 1, 2024) is refused by
``firm_blank.derive``: one read-only pass that prints CODES AND NUMBERS ONLY.
Scratch: lives on the never-merged branch scratch/forms-derive-probe, built on
#4625's code (which carries #4621's).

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


def _unloadable(doc: Any) -> int:
    """How many xref entries the file lists whose object MuPDF cannot load."""
    n = 0
    for x in range(1, doc.xref_length()):
        try:
            doc.xref_object(x, compressed=True)
        except Exception:  # noqa: BLE001 - counted, never printed
            n += 1
    return n


def _dangling(doc: Any) -> int:
    """How many references in the file name an object number the file does not have."""
    n, top = 0, doc.xref_length()
    for x in range(1, top):
        try:
            text = doc.xref_object(x, compressed=True)
        except Exception:  # noqa: BLE001 - an unreadable object is not counted here
            continue
        n += sum(1 for m in re.finditer(r"(\d+)\s+\d+\s+R(?![A-Za-z])", text) if int(m.group(1)) >= top)
    return n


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


def _r(v: Any) -> list[float]:
    return [round(float(x)) for x in v]


def _dict_lines(data: bytes, page_no: int) -> list[tuple[str, Any, tuple[float, float]]]:
    """One page's printed lines (widgets removed, layers on): text, box, direction."""
    import pymupdf

    from jobs.drafting.forms import form_fill

    with form_fill.open_pdf(form_fill.printed_only(data)) as doc:
        out = []
        for block in doc[page_no].get_text("dict")["blocks"]:
            for ln in block.get("lines", []):
                text = _ws("".join(sp["text"] for sp in ln["spans"]))
                if text:
                    out.append((text, pymupdf.Rect(ln["bbox"]), tuple(ln.get("dir") or (1.0, 0.0))))
        return out


def _added_line_rows(data: bytes, blank: bytes, cleaned: bytes, reference: bytes, cat: Any, i: int) -> list[dict[str, Any]]:
    """Each added line of page ``i`` (in the cleared copy made upright, not in
    the court's page): where it is and what remove_margin_marks made of it, by
    the rule the code applies (a line wholly in the top or bottom band that
    touches none of the court's band lines and no field). Numbers and codes only."""
    import pymupdf

    from jobs.drafting.forms import firm_blank, form_fill

    upright = form_fill.upright(blank)
    got, want = _dict_lines(upright, i), _dict_lines(reference, i)
    refs = [reference, *_other_revisions(reference)]
    after = collections.Counter(t for t, _, _ in _dict_lines(cleaned, i))
    left = collections.Counter(t for t, _, _ in got) - collections.Counter(t for t, _, _ in want)
    clear = firm_blank.MARGIN_CLEAR_PT
    court = [pymupdf.Rect(c) + (-clear, -clear, clear, clear) for c in (cat.page_band_lines[i] if i < len(cat.page_band_lines) else ())]
    band = form_fill.BAND_PT
    with pymupdf.open(stream=upright, filetype="pdf") as doc:
        fields = [w.rect for w in doc[i].widgets()]
        h = doc[i].rect.height
    rows = []
    for t, r, direction in got:
        if left[t] <= 0:
            continue
        left[t] -= 1
        overlap = max((abs(r & f) for f in fields if r.intersects(f)), default=0.0)
        touches = sum(1 for c in court if r.intersects(c))
        if not (r.y1 <= band or r.y0 >= h - band):
            reason = "not_in_band"
        elif touches:
            reason = "touches_court_line"
        elif overlap:
            reason = "inside_field"
        else:
            reason = "candidate_removed" if after[t] < 1 else "candidate_not_removed"
        gaps = [max(c.x0 - r.x1, r.x0 - c.x1, c.y0 - r.y1, r.y0 - c.y1, 0.0) for c in court]
        rows.append({
            "bbox_upright": _r(r), "dir": [round(float(d), 2) for d in direction],
            "in_top_band_by": round(band - r.y1, 1), "in_bottom_band_by": round(r.y0 - (h - band), 1),
            "touches_court_lines": touches, "min_gap_to_court_band_line": round(min(gaps), 1) if gaps else None,
            "intersects_field": overlap > 0, "field_overlap_pt2": round(overlap, 1),
            "reason": reason,
            **_text_checks(t, r, got, refs, i),
        })  # fmt: skip
    return rows


def _other_revisions(reference: bytes) -> list[bytes]:
    """The other catalogued revisions' court PDFs, beside the reference (tools/forms)."""
    import jobs

    folder = Path(jobs.__file__).resolve().parents[1] / "tools" / "forms"
    return [p.read_bytes() for p in sorted(folder.glob("disc001-rev-*.pdf")) if p.read_bytes() != reference]


def _court_widget_lines(reference: bytes, i: int) -> list[tuple[str, Any]]:
    """The lines the court's own blank draws on page ``i`` through its widgets
    (its buttons' captions): the page baked, less the page with widgets removed."""
    import pymupdf

    printed = collections.Counter(t for t, _, _ in _dict_lines(reference, i))
    with pymupdf.open(stream=reference, filetype="pdf") as doc:
        doc.bake()
        baked = bytes(doc.tobytes())
    out = []
    for t, r, _ in _dict_lines_raw(baked, i):
        if printed[t] > 0:
            printed[t] -= 1
        else:
            out.append((t, r))
    return out


def _dict_lines_raw(data: bytes, page_no: int) -> list[tuple[str, Any, tuple[float, float]]]:
    """Like _dict_lines, without removing widgets (for an already-baked page)."""
    import pymupdf

    with pymupdf.open(stream=data, filetype="pdf") as doc:
        out = []
        for block in doc[page_no].get_text("dict")["blocks"]:
            for ln in block.get("lines", []):
                text = _ws("".join(sp["text"] for sp in ln["spans"]))
                if text:
                    out.append((text, pymupdf.Rect(ln["bbox"]), tuple(ln.get("dir") or (1.0, 0.0))))
        return out


def _text_checks(t: str, r: Any, got: list[Any], refs: list[bytes], i: int) -> dict[str, Any]:
    """Booleans only: is the added line court text, split court text, or text the
    court's own blank draws through a widget; and does the page read as the court's words."""
    import pymupdf

    court_lines = [c for ref in refs for c in _dict_lines(ref, i)]
    court_texts = {ct for ct, _, _ in court_lines}
    touching = [gt for gt, gr, _ in got if gt != t and pymupdf.Rect(gr).intersects(r + (-1, -1, 1, 1))]
    joins = any(f"{a} {b}" in court_texts or f"{b} {a}" in court_texts or f"{a}{b}" in court_texts or f"{b}{a}" in court_texts
                for a in touching for b in [t])  # fmt: skip
    widget = [(wt, wr) for ref in refs for wt, wr in _court_widget_lines(ref, i)]
    return {
        "matches_court_string": t in court_texts,
        "joins_neighbor": joins,
        "matches_court_widget_text": any(wt == t for wt, _ in widget),
        "matches_court_widget_text_at_place": any(
            wt == t and all(abs(a - b) <= 2.0 for a, b in zip(r, wr)) for wt, wr in widget
        ),
    }


def _same_words(blank: bytes, reference: bytes, i: int) -> bool:
    """Page ``i``'s printed words in reading order equal the court's, line and run splits ignored."""
    from jobs.drafting.forms import form_fill

    def words(data: bytes) -> list[str]:
        with form_fill.open_pdf(form_fill.printed_only(form_fill.upright(data))) as doc:
            return doc[i].get_text(sort=True).split()

    return words(blank) == words(reference)


def _boxes(doc: Any, i: int) -> dict[str, Any]:
    p = doc[i]
    return {"mediabox": _r(p.mediabox), "cropbox": _r(p.cropbox), "rotation": p.rotation}


def _page_rows(data: bytes, reference: bytes, cat: Any) -> list[dict[str, Any]]:
    import pymupdf

    from jobs.drafting.forms import firm_blank, form_fill

    blank = firm_blank.clear(data)
    cleaned = firm_blank.remove_margin_marks(form_fill.upright(blank), cat)
    after_hash = form_fill.printed_text_sha256(cleaned)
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
                    "hash_ok_after_margin_removal": i < len(cat.page_text_sha256)
                    and after_hash[i] == cat.page_text_sha256[i],
                    "margin_removal_changed_bytes": cleaned != blank,
                    "page_boxes": _boxes(doc, i),
                    "court_page_boxes": _boxes(ref, i),
                    "added_lines": _added_line_rows(data, blank, cleaned, reference, cat, i),
                    "same_words_as_court_page": _same_words(blank, reference, i),
                }
            )
    return rows


#: Words a MuPDF or PyMuPDF error may say that carry nothing of a document; every
#: other word of an error is masked (letters to "a", digits to "9").
ERROR_WORDS = frozenset(
    "bad xref object objects stream syntax error cannot find not a an the is no in of to for on invalid key "
    "value dict array name string number password encrypted document closed orphaned page widget annot "
    "annotation field parent kids type unknown expected missing repair repairing broken trailer root "
    "catalog acroform resource resources font image xobject out range code format damaged empty null".split()
)  # fmt: skip


def _masked(msg: str) -> str:
    def word(m: re.Match[str]) -> str:
        w = m.group(0)
        return w if w.lower() in ERROR_WORDS else re.sub(r"[A-Za-z]", "a", re.sub(r"\d", "9", w))

    return re.sub(r"[A-Za-z0-9_]+", word, " ".join(msg.split()))[:60]


def _trace(data: bytes, cat: Any) -> dict[str, Any]:
    """derive's own steps, one at a time, as firm_blank._derive and clear run
    them: the first step that raises, its exception class and a masked message."""
    from jobs.drafting.forms import catalog as cat_mod
    from jobs.drafting.forms import disc001, firm_blank, form_clean, form_fill
    from jobs.drafting.forms.form_spec import parse_layout

    state: dict[str, Any] = {}

    def clear_steps() -> None:
        with form_fill.open_pdf(data) as doc:
            for name, fn in (
                ("clear.remove_push_buttons", lambda: form_fill.remove_push_buttons(doc)),
                ("clear.drop_links", lambda: form_clean.drop_links(doc)),
                ("clear.strip_active", lambda: form_clean.strip_active(doc)),
                ("clear.clear_pages", lambda: [firm_blank._clear_page(p) for p in doc]),
                ("clear.embedded_files", lambda: [doc.embfile_del(n) for n in list(doc.embfile_names())]),
                ("clear.metadata", lambda: (doc.set_metadata({}), doc.del_xml_metadata())),
                ("clear.save", lambda: state.__setitem__("blank", form_fill.save(doc, no_new_id=True))),
            ):
                state["step"] = name
                fn()

    steps = (
        ("open", lambda: form_fill.open_pdf(data).close()),
        ("clear", clear_steps),
        ("printed_text", lambda: form_fill.printed_text_sha256(state["blank"])),
        ("layout", lambda: state.__setitem__("raw", firm_blank.layout_of(state["blank"], cat))),
        ("parse_layout", lambda: state.__setitem__("lay", parse_layout(
            form_fill.sha256(state["blank"]), state["raw"], roles=cat_mod.ROLES, optional=cat_mod.OPTIONAL_ROLES,
            keys=cat.box_keys))),  # fmt: skip
        ("check_blank", lambda: state.__setitem__("problems", form_fill.check_blank(
            state["blank"], disc001.spec(cat).with_blank(state["lay"])))),  # fmt: skip
    )
    for name, fn in steps:
        state["step"] = name
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 - the probe names the step and the class, never the content
            return {"failed_step": state["step"], "error": type(exc).__name__, "message": _masked(str(exc))}
    return {"failed_step": None, "blank_check_problems": len(state.get("problems") or ())}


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
        row["encrypted"] = bool(doc.metadata.get("encryption"))
        row["push_buttons"] = sum(
            1 for p in doc for w in p.widgets()
            if w.field_type_string in ("Button", "PushButton") and int(w.field_flags or 0) & (1 << 16)
        )  # fmt: skip
        row["dangling_refs"] = _dangling(doc)
        row["unloadable_entries"] = _unloadable(doc)
    firm_blank._DERIVED.clear()
    try:
        firm_blank.derive(data, cat, check=True)
        row["derive"] = "derives"
    except firm_blank.FirmBlankError as exc:
        row["derive"] = _code(str(exc))
    if row["derive"] in ("open_failed", "other"):
        row["trace"] = _trace(data, cat)
    if reference is not None and row["derive"] not in ("derives", "open_failed"):
        try:
            row["differing_pages"] = _page_rows(data, reference, cat)
        except Exception as exc:  # noqa: BLE001
            row["differing_pages"] = {"failed": type(exc).__name__, "message": _masked(str(exc))}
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

    pymupdf.TOOLS.mupdf_display_errors(False)  # MuPDF's own messages are never printed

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
