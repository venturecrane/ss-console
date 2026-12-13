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
* finds the cleared copy's layout (``jobs/drafting/forms/firm_blank.derive``:
  its pages must print the court form, every field and box must map) and
  runs the blank check (``form_fill.check_blank``) against it, then prints
  the blank's sha256. A job derives the same layout at run time from the
  firm's stocked copy; nothing is recorded in the catalogue.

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

HERE = Path(__file__).resolve().parent
RUNNER = HERE.parents[1]  # operator/runners/jobs
if str(RUNNER) not in sys.path:  # the jobs package, from this tree if not installed
    sys.path.insert(0, str(RUNNER))

from jobs.drafting.forms import catalog, firm_blank  # noqa: E402 - the path insert above must run first


def blank_from_served(served: bytes) -> bytes:
    """The served copy with every field cleared and every trace of the served
    matter removed (``firm_blank.clear``, the one derivation)."""
    return firm_blank.clear(served)


def check_as_firm_blank(blank: bytes) -> tuple[str, ...]:
    """The blank check against the cleared copy's own firm layout: () or the problems."""
    try:
        firm_blank.derive(blank, catalog.load())
    except firm_blank.FirmBlankError as exc:
        return (str(exc),)
    return ()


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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
