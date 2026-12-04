"""A firm's blank DISC-001, made from one of its own served copies.

    python tools/forms/blank_from_served.py SERVED.pdf BLANK.pdf   # from operator/runners/jobs/

Run in the client workspace, where the firm's served sets are; the blank it
writes goes into the firm's drafting inputs, never into git. It:

* clears every field (text emptied, every checkbox off), so no value of the
  served matter survives;
* drops the XFA copy of the form (its data set holds the served values too),
  every annotation that is not a form field (stamps, notes, ink), every
  embedded file, and the document metadata (the info dictionary and XMP);
* saves with unreferenced objects collected, so the old values are not left
  in the file's unused objects either;
* finds the cleared copy's layout (``build_catalog.firm_layout``: its pages
  must print the court form, every field and box must map) and runs the
  blank check (``form_fill.check_blank``) against it, then prints the
  blank's sha256 (the recipe pins it). ``build_catalog.py --blank`` records
  that layout in the catalogue.

It exits 1, and writes nothing, when the cleared copy fails the blank check:
a served copy of another build, a flattened print, or a page that carries
typed text in its content is refused, never repaired by guesswork.

The served PDF is untrusted data: it is opened by PyMuPDF only, nothing in it runs.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
RUNNER = HERE.parents[1]  # operator/runners/jobs
for _p in (str(RUNNER), str(HERE)):  # the jobs package (from this tree if not installed), build_catalog
    if _p not in sys.path:
        sys.path.insert(0, _p)

import build_catalog  # noqa: E402 - the path insert above must run first
from jobs.drafting.forms import catalog, disc001, form_fill  # noqa: E402 - the path insert above must run first


def _clear_page(page: Any) -> None:
    for annot in list(page.annots()):
        page.delete_annot(annot)
    for w in page.widgets():
        if form_fill.is_value_field(w):
            form_fill.set_widget(w, False if form_fill.is_checkbox(w) else "")


def blank_from_served(served: bytes) -> bytes:
    """The served copy with every field cleared and every trace of the served
    matter (XFA data, annotations, attachments, metadata) removed."""
    with form_fill.open_pdf(served) as doc:
        for page in doc:
            _clear_page(page)
        for name in list(doc.embfile_names()):
            doc.embfile_del(name)
        doc.set_metadata({})
        doc.del_xml_metadata()
        return form_fill.save(doc)


def check_as_firm_blank(blank: bytes) -> tuple[str, ...]:
    """The blank check against the cleared copy's own firm layout: () or the problems."""
    raw = catalog.raw_data()
    try:
        raw["blanks"][hashlib.sha256(blank).hexdigest()] = build_catalog.firm_layout(blank, raw)
    except ValueError as exc:
        return (str(exc),)
    return form_fill.check_blank(blank, disc001.spec(catalog.from_data(raw)))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Make a firm's blank DISC-001 from one of its served copies.")
    ap.add_argument("served", type=Path, help="a served DISC-001 PDF (Rev. January 1, 2024)")
    ap.add_argument("out", type=Path, help="where to write the blank")
    args = ap.parse_args(argv)
    blank = blank_from_served(args.served.read_bytes())
    problems = check_as_firm_blank(blank)
    if problems:
        print("the cleared copy fails the blank check; nothing written:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return 1
    args.out.write_bytes(blank)
    print(f"wrote {args.out.name}: blank check passed, sha256 {hashlib.sha256(blank).hexdigest()}")
    print(f"record its layout: python tools/forms/build_catalog.py --blank {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
