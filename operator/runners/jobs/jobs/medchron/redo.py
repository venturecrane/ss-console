"""SMD's redo of a delivered chronology in the current form: the runner's half. $0.

The broker queues a redo only from root (``redo_form``) and only for a
delivered, not superseded row on the same matter and clients
(``workspace_broker.medchron_redo``). Here:

* The work is the delivered job's own, rebuilt from the merge on (``redo_seed``).
* ``measure``: a chronology document's pages, measured on the rendered pages
  the way the drafting job measures a section's pages (``drafting.page_limits``:
  headless LibreOffice to PDF, then the PDF's page count). The redo's reply
  states both documents' counts (``delivered_matter`` ``redo``), so both are
  measured by this one function: the old document by ``redo_form`` before the
  submit, the new one by ``render`` (``record``), into ``runs/<unit>/redo-pages.json``,
  which the lane puts on the delivered row (``lane._report``).
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any, Callable

#: The render stage's record of the new document's pages (a redo only).
PAGES_FILE = "redo-pages.json"
#: ``render``'s exit when a redo's pages cannot be measured (``dag.py``).
UNMEASURED_EXIT = 2
#: ``render``'s exit when the merge left no collapse record (``dag.py``: a hold).
NO_COLLAPSE_EXIT = 3
#: The merge's record that the collapse ran (``merge_recorded``), with its counts.
COLLAPSE_FILE = "collapse.json"

Converter = Callable[[Path, Path], Path]


class Unmeasured(RuntimeError):
    """The pages could not be measured; the message says why."""


def count_pdf(pdf: Path) -> int:
    import pymupdf

    with pymupdf.open(str(pdf)) as doc:
        return int(doc.page_count)


def measure(docx: Path, *, convert: Converter | None = None) -> int:
    """The document's page count, on its rendered pages. Raises Unmeasured."""
    from ..drafting import page_limits

    if not docx.is_file():
        raise Unmeasured(f"no document at {docx.name}")
    conv = convert or page_limits.convert
    with tempfile.TemporaryDirectory(prefix="redo-pages-") as tmp:
        try:
            pdf = conv(docx, Path(tmp))
            pages = count_pdf(pdf)
        except page_limits.Unmeasured as exc:
            raise Unmeasured(str(exc)) from exc
        except Exception as exc:
            raise Unmeasured(f"the rendered pages could not be counted ({type(exc).__name__})") from exc
    if pages <= 0:
        raise Unmeasured("the rendered document has no pages")
    return pages


def record(run_dir: Path, docx: Path, *, convert: Converter | None = None) -> int:
    """Measure the new document and keep the count for the lane. Raises Unmeasured."""
    pages = measure(docx, convert=convert)
    (run_dir / PAGES_FILE).write_text(json.dumps({"pages": pages, "document": docx.name}), encoding="utf-8")
    return pages


def recorded(run_dir: Path) -> int | None:
    """The count ``record`` kept, or None."""
    try:
        got = json.loads((run_dir / PAGES_FILE).read_text(encoding="utf-8")).get("pages")
    except (OSError, ValueError, AttributeError):
        return None
    return got if isinstance(got, int) and not isinstance(got, bool) and got > 0 else None


def merge_recorded(sr: Any) -> int:
    """The ``merge`` stage, then its record that the collapse ran: each
    visit's cluster written as one entry (``runs/<unit>/collapse.json``, its
    counts from ``merge_route.json``). A redo's reply says each visit is
    written once; ``render`` holds a redo without this record."""
    from ..stages import merge

    rc = merge.run(sr)
    if rc == 0:
        d = sr.slug_dir / "runs" / sr.unit.unit
        try:
            route = json.loads((d / "merge_route.json").read_text(encoding="utf-8"))
            counts = {
                "visits": int(route["clusters"]),
                "in_code": len(route["code"]),
                "by_model": len(route["routed"]),
            }
        except (OSError, ValueError, KeyError, TypeError):
            counts = {"visits": 0, "in_code": 0, "by_model": 0}  # no clusters: nothing to merge
        (d / COLLAPSE_FILE).write_text(json.dumps(counts), encoding="utf-8")
    return rc


def collapse(run_dir: Path) -> dict[str, Any] | None:
    """The merge's collapse record, or None when it did not run."""
    try:
        got = json.loads((Path(run_dir) / COLLAPSE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


def delivery_block(env: dict[str, Any], slug_dir: Path) -> dict[str, Any] | None:
    """``{"of", "pages_before", "pages_after"}`` for a redo's delivered row,
    None for any other job. A count not on record is left out; the reply then
    states nothing rather than the wrong words (``delivered_matter._redo``)."""
    of = env.get("redo_of")
    if not of:
        return None
    out: dict[str, Any] = {"of": str(of)}
    before = env.get("redo_pages_before")
    if isinstance(before, int) and not isinstance(before, bool) and before > 0:
        out["pages_before"] = before
    units = [u.get("unit") for u in env.get("units") or [] if isinstance(u, dict)]
    if len(units) == 1 and units[0]:
        after = recorded(slug_dir / "runs" / str(units[0]))
        if after is not None:
            out["pages_after"] = after
        out["admin_pages"] = written_form(slug_dir / "runs" / str(units[0]))
        got = collapse(slug_dir / "runs" / str(units[0]))
        if got is not None:
            out["collapse"] = got
    return out


def written_form(run_dir: Path) -> str:
    """The administrative-pages form the unit was written in (``form.read``:
    absent or unreadable meaning ``include``). Recorded on the delivered row;
    a redo keeps the delivered job's form."""
    from . import form

    return form.read(run_dir.parent.parent, run_dir.name)


__all__ = [
    "COLLAPSE_FILE",
    "NO_COLLAPSE_EXIT",
    "PAGES_FILE",
    "UNMEASURED_EXIT",
    "Unmeasured",
    "collapse",
    "delivery_block",
    "merge_recorded",
    "measure",
    "record",
    "recorded",
    "written_form",
]
