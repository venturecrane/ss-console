"""Why a firm's served DISC-001 (Rev. January 1, 2024) is refused by
``firm_blank.derive``: one read-only pass that prints CODES AND NUMBERS ONLY.

Run on the client's ops workspace, where the served copies are::

    python -I forms-derive-probe.py DIR [--ids ID [ID ...] | --ids-file F] \
        [--runner OPERATOR/runners/jobs] [--reference disc001-rev-2024-01-01.pdf]

``DIR`` is searched for PDFs; with ``--ids``/``--ids-file`` only files whose
path contains one of the ids are probed, and each is labelled by that id
(otherwise by the first 12 hex of its sha256). Nothing from a document is
printed: no file name, no folder name, no field name, no field value, no
page text, no exception message. Every line is one JSON object.

Per file it prints:

* pages, the revision code its form pages print, encryption, XFA, NeedAppearances;
* widget counts by the PDF's own field type (/Tx /Btn split into checkbox,
  radio, push button; /Ch; /Sig; other) and by PyMuPDF's type string;
* per page, on the cleared copy derive reads (``firm_blank.clear`` then
  widgets removed): whether its printed-text hash matches the catalogue
  (derive's condition A, threshold: every page equal), word counts against
  the court's reference page, words only in the copy / only in the reference,
  whether the difference is word order only, a sequence-match ratio, and how
  many of the copy-only words are the court blank's own widget captions
  (Print, Save, Reset, the footer link and warning: what a print-then-refield
  build burns into its pages);
* derive's stages run one by one, each with its measured value against its
  threshold: A printed pages (pages count, differing pages), B labels
  (roles found once / missing / repeated), C text fields no label names,
  D boxes (assigned / 90), E extras (widgets that are not form fields:
  count by type and page, how many are value-less push buttons, threshold 0),
  F the blank check; and the outcome of derive itself, as a code;
* two counterfactuals that test the leading hypotheses directly:
  ``derive_ok_without_push_buttons`` (the copy with its push buttons removed)
  and ``hash_ok_if_order_ignored`` (every differing page equal as a word multiset).
"""

from __future__ import annotations

import argparse
import collections
import difflib
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any


def _import_jobs(runner: str | None) -> None:
    for cand in [runner, *[str(p / "operator" / "runners" / "jobs") for p in Path(__file__).resolve().parents]]:
        if cand and (Path(cand) / "jobs" / "drafting" / "forms").is_dir() and cand not in sys.path:
            sys.path.insert(0, cand)
            break


def _out(obj: dict[str, Any]) -> None:
    print(json.dumps(obj, sort_keys=True), flush=True)


def _words(text: str) -> list[str]:
    return text.split()


def _ft_counts(doc: Any) -> dict[str, int]:
    """Widget counts by the field's /FT and /Ff (inherited from the parent field)."""
    c: collections.Counter[str] = collections.Counter()
    for page in doc:
        for w in page.widgets():
            ft, ff, x = None, 0, w.xref
            for _ in range(10):  # walk up /Parent for inherited /FT and /Ff
                kft = doc.xref_get_key(x, "FT")
                if ft is None and kft[0] == "name":
                    ft = kft[1]
                kff = doc.xref_get_key(x, "Ff")
                if not ff and kff[0] == "int":
                    ff = int(kff[1])
                par = doc.xref_get_key(x, "Parent")
                if par[0] != "xref":
                    break
                x = int(par[1].split()[0])
            if ft == "/Btn":
                kind = "Btn_push" if ff & (1 << 16) else ("Btn_radio" if ff & (1 << 15) else "Btn_check")
            elif ft in ("/Tx", "/Ch", "/Sig"):
                kind = ft[1:]
            else:
                kind = "other"
            c[kind] += 1
    return dict(c)


def _doc_flags(doc: Any) -> dict[str, Any]:
    kind, ref = doc.xref_get_key(doc.pdf_catalog(), "AcroForm")
    acro = kind in ("xref", "dict")
    xfa = need = False
    if kind == "xref":
        x = int(ref.split()[0])
        xfa = doc.xref_get_key(x, "XFA")[0] not in ("null", "")
        need = doc.xref_get_key(x, "NeedAppearances")[1] == "true"
    return {"acroform": acro, "xfa": xfa, "need_appearances": need, "encrypted": bool(doc.is_encrypted or doc.metadata.get("encryption"))}


def _page_words(data: bytes) -> list[list[str]]:
    from jobs.drafting.forms import form_fill
    from jobs.matter import pdf as matter_pdf

    return [_words(t) for t in matter_pdf.page_texts(form_fill.printed_only(data))]


def _captions(reference: bytes | None) -> set[str]:
    """Words a court blank's widgets print (baked page text minus printed text)."""
    if reference is None:
        return set()
    import pymupdf

    printed = {w for p in _page_words(reference) for w in p}
    with pymupdf.open(stream=reference, filetype="pdf") as doc:
        doc.bake()
        baked = {w for p in doc for w in _words(p.get_text())}
    return baked - printed


def _code(msg: str) -> str:
    """An exception message reduced to a code; the message itself is never printed."""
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


def _pages_stage(blank: bytes, cat: Any, ref_words: list[list[str]] | None, captions: set[str]) -> dict[str, Any]:
    from jobs.drafting.forms import form_fill

    got = form_fill.printed_text_sha256(blank)
    words = _page_words(blank)
    rows, order_only = [], []
    for i, h in enumerate(got):
        want = cat.page_text_sha256[i] if i < cat.pages else None
        row: dict[str, Any] = {"page": i + 1, "hash_ok": h == want, "words": len(words[i])}
        if ref_words is not None and i < len(ref_words):
            a, b = collections.Counter(words[i]), collections.Counter(ref_words[i])
            only_copy, only_ref = a - b, b - a
            row.update(
                ref_words=len(ref_words[i]),
                only_in_copy=sum(only_copy.values()),
                only_in_ref=sum(only_ref.values()),
                only_in_copy_numeric=sum(n for w, n in only_copy.items() if re.fullmatch(r"[\d.,:/$()-]+", w)),
                only_in_copy_court_captions=sum(n for w, n in only_copy.items() if w in captions),
                only_in_ref_court_captions=sum(n for w, n in only_ref.items() if w in captions),
                order_only=(h != want and not only_copy and not only_ref),
                seq_ratio=round(difflib.SequenceMatcher(None, words[i], ref_words[i], autojunk=False).ratio(), 4),
            )
            if row["order_only"]:
                order_only.append(i + 1)
        rows.append(row)
    differ = [r["page"] for r in rows if not r["hash_ok"]]
    return {
        "A_pages": len(got),
        "A_pages_want": cat.pages,
        "A_differing_pages": differ,
        "A_pass": len(got) == cat.pages and not differ,
        "hash_ok_if_order_ignored": None if ref_words is None else (len(got) == cat.pages and set(differ) <= set(order_only)),
        "per_page": rows,
    }


def _layout_stages(blank: bytes, cat: Any) -> dict[str, Any]:
    from jobs.drafting.forms import blank_layout, firm_blank, form_fill

    out: dict[str, Any] = {}
    with form_fill.open_pdf(blank) as doc, form_fill.open_pdf(form_fill.printed_only(blank)) as labels:
        # B: each label printed exactly once
        found: collections.Counter[str] = collections.Counter()
        wanted = {t: r for r, t in blank_layout.FIELD_LABELS.items()}
        from jobs.matter import pdf as matter_pdf

        for page in labels:
            for text, _box in matter_pdf.text_lines(page):
                r = wanted.get(blank_layout.ws(text))
                if r:
                    found[r] += 1
        roles = list(blank_layout.FIELD_LABELS)
        out["B_roles_once"] = sum(1 for r in roles if found[r] == 1)
        out["B_roles_missing"] = sum(1 for r in roles if found[r] == 0)
        out["B_roles_repeated"] = sum(1 for r in roles if found[r] > 1)
        out["B_roles_want"] = len(roles)
        out["B_missing_roles"] = sorted(r for r in roles if found[r] == 0)  # our role names, not document text
        out["B_repeated_roles"] = sorted(r for r in roles if found[r] > 1)
        # C: text fields a label names
        try:
            fields = blank_layout.assign_fields(doc, labels)
            out["C_text_fields_named"] = len(fields)
            out["C_pass"] = True
        except (ValueError, LookupError) as exc:
            out["C_pass"], out["C_code"] = False, _code(str(exc))
            fields = {}
        out["C_text_fields_total"] = sum(1 for p in doc for w in p.widgets() if w.field_type_string == "Text")
        # D: boxes
        try:
            boxes = blank_layout.assign_boxes(doc, firm_blank.printed_boxes(cat))
            out["D_boxes"], out["D_pass"] = len(boxes), True
        except ValueError as exc:
            out["D_pass"], out["D_code"], boxes = False, _code(str(exc)), {}
        out["D_boxes_want"] = len(cat.box_keys)
        out["D_checkboxes_total"] = sum(1 for p in doc for w in p.widgets() if w.field_type_string == "CheckBox")
        # E: extras (threshold 0 on a fillable revision)
        known = {f["name"] for f in fields.values()} | {b["name"] for b in boxes.values()}
        extras = [(pi + 1, w) for pi, p in enumerate(doc) for w in p.widgets() if w.field_name not in known]
        out["E_extras"] = len(extras)
        out["E_extras_threshold"] = 0
        out["E_extras_by_type"] = dict(collections.Counter(w.field_type_string for _, w in extras))
        out["E_extras_by_page"] = dict(collections.Counter(str(p) for p, _ in extras))
        out["E_extras_push_buttons"] = sum(1 for _, w in extras if not form_fill.is_value_field(w))
        court = {n for lay in _court_extras(cat) for n in lay}
        out["E_extras_named_as_court_blank"] = sum(1 for _, w in extras if w.field_name in court)
    return out


def _court_extras(cat: Any) -> list[tuple[str, ...]]:
    return [lay.extras for lay in cat.blanks.values()]


def _derive_code(data: bytes, cat: Any, check: bool) -> str:
    from jobs.drafting.forms import firm_blank

    firm_blank._DERIVED.clear()
    try:
        firm_blank.derive(data, cat, check=check)
        return "ok"
    except firm_blank.FirmBlankError as exc:
        return _code(str(exc))


def _without_push_buttons(data: bytes) -> bytes:
    from jobs.drafting.forms import form_fill

    with form_fill.open_pdf(data) as doc:
        for page in doc:
            for xref in [w.xref for w in page.widgets() if not form_fill.is_value_field(w)]:
                page.delete_widget(page.load_widget(xref))
        return bytes(doc.tobytes())


def probe(label: str, data: bytes, cat: Any, ref_words: list[list[str]] | None, captions: set[str]) -> dict[str, Any]:
    import pymupdf

    from jobs.drafting.forms import firm_blank

    row: dict[str, Any] = {"file": label, "bytes": len(data)}
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:  # noqa: BLE001
        return {**row, "open": "failed", "error_type": type(exc).__name__}
    with doc:
        rev = firm_blank.revision(data)
        row.update(pages=doc.page_count, revision={"Rev. January 1, 2024": "2024", "Rev. January 1, 2008": "2008"}.get(rev or "", "none_or_multi"))
        row.update(_doc_flags(doc))
        row["widgets_by_ft"] = _ft_counts(doc)
        row["widgets_by_type"] = dict(collections.Counter(w.field_type_string for p in doc for w in p.widgets()))
        row["widgets_per_page"] = [len(list(p.widgets())) for p in doc]
        row["annots_non_widget"] = sum(len(list(p.annots())) for p in doc)
        row["image_only_pages"] = [i + 1 for i, p in enumerate(doc) if not p.get_text().strip()]
        row["fonts_per_page"] = [len(p.get_fonts()) for p in doc]
    try:
        blank = firm_blank.clear(data)
    except Exception as exc:  # noqa: BLE001
        return {**row, "clear": "failed", "error_type": type(exc).__name__}
    row.update(_pages_stage(blank, cat, ref_words, captions))
    try:
        row.update(_layout_stages(blank, cat))
    except Exception as exc:  # noqa: BLE001
        row["layout_stages"] = f"failed:{type(exc).__name__}"
    row["derive"] = _derive_code(data, cat, check=False)
    row["derive_with_blank_check"] = _derive_code(data, cat, check=True)
    row["derive_ok_without_push_buttons"] = _derive_code(_without_push_buttons(data), cat, check=True)
    return row


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("dir", type=Path)
    ap.add_argument("--ids", nargs="*", default=None)
    ap.add_argument("--ids-file", type=Path, default=None, help="one file id per line")
    ap.add_argument("--runner", default=None, help="operator/runners/jobs, when the jobs package is not importable")
    ap.add_argument("--reference", type=Path, default=None, help="the court's disc001-rev-2024-01-01.pdf")
    args = ap.parse_args(argv)
    _import_jobs(args.runner)
    import pymupdf

    from jobs.drafting.forms import catalog

    cat = catalog.load()  # the current revision, the one derive fills
    ref_path = args.reference
    if ref_path is None:
        for p in sys.path:
            cand = Path(p) / "tools" / "forms" / "disc001-rev-2024-01-01.pdf"
            if cand.is_file():
                ref_path = cand
                break
    reference = ref_path.read_bytes() if ref_path and ref_path.is_file() else None
    ref_ok = reference is not None and hashlib.sha256(reference).hexdigest() == cat.sha256
    ref_words = _page_words(reference) if ref_ok else None
    captions = _captions(reference) if ref_ok else set()
    _out({"probe": "forms-derive", "pymupdf": pymupdf.VersionBind, "catalogue": cat.revision, "reference": "ok" if ref_ok else ("wrong_sha" if reference else "absent"), "court_caption_words": len(captions)})

    ids = list(args.ids or [])
    if args.ids_file:
        ids += [ln.strip() for ln in args.ids_file.read_text().splitlines() if ln.strip()]
    pdfs = sorted(p for p in args.dir.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf")
    done: set[str] = set()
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
            _out(probe(label, data, cat, ref_words, captions))
        except Exception as exc:  # noqa: BLE001 - one file never stops the pass, and no message is printed
            _out({"file": label, "probe": "failed", "error_type": type(exc).__name__})
    if ids:
        _out({"ids_given": len(ids), "ids_without_pdf": sum(1 for i in ids if not any(d.split("#")[0] == i for d in done))})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
