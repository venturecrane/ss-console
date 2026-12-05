"""A redo held before it files, for SMD to add to: the runner's half. $0.

WHY (2026-12-04). The delivered chronology a redo replaces had rows SMD added
by hand from another matter's records, which the job never read. A redo files
and emails the attorney on its own once its gates pass, and nothing stopped it
between review and filing. ``redo_form --hold-before-file`` sets
``redo_hold_before_file`` on the job; every stage runs as usual through
``render``, ``manifest`` and ``review``, and then ``upload`` stops here before
anything is filed (``HOLD_EXIT``: ``redo_held_for_smd``). The firm hears nothing.

SMD finishes it with ``python -m jobs.medchron.redo_release`` (root on the
seat): with ``--docx`` a replacement document (the merged one) is staged in the
job dir as ``STAGED``; without it the job's own document files unchanged. The
release resumes the job through the daemon's own release (``resume.start_run``
writes ``release-held.json`` with who and why), and ``upload`` runs again:

* a replacement is measured on its rendered pages and held when it runs over
  ``redo.PAGES_SHARE`` of the delivered document's pages (``GATE_EXIT``, the
  render's own ``redo_no_collapse`` code), or when it cannot be measured
  (``UNMEASURED_EXIT``, still held for SMD); nothing is filed and the job's own
  document is left as it was;
* a replacement that passes takes the job document's place under the job's
  own name, the upload manifest's sha256 and size are rewritten to its bytes
  (the filing refuses bytes that differ from the manifest), and the page
  count the reply states is rewritten to its pages. The review is NOT run
  again (a paid stage): the record says SMD replaced the document after the
  review, with who, why, the reviewed and the filed sha256 (``RELEASED``), and
  the delivered row's ``redo`` block carries it into the audit ledger;
* then the filing and the delivery wake run as for any redo.

``RELEASED`` is written once the hold is spent, so a later resume (a filing
that read back short) files without holding again.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ..resume import HELD_RELEASE_MARKER
from . import redo

#: The job's hold, before ``upload`` files anything.
CODE = "redo_held_for_smd"
#: ``upload``'s exits for the hold (``stages/upload.EXITS``; dag.py reads them).
HOLD_EXIT = 6
GATE_EXIT = 7
UNMEASURED_EXIT = 8
EXITS: dict[int, tuple[str, str]] = {
    HOLD_EXIT: (
        "held",
        f"{CODE}: upload: the redo is rendered and reviewed; SMD adds to it before it files "
        "(jobs.medchron.redo_release); nothing was filed and no reply was sent",
    ),
    GATE_EXIT: (
        "held",
        "redo_no_collapse: upload: SMD's replacement document runs over 85% of the delivered pages; "
        "nothing was filed and no reply was sent",
    ),
    UNMEASURED_EXIT: (
        "held",
        f"{CODE}: upload: SMD's replacement document could not be measured, or the job's own document was "
        "not in its upload manifest; nothing was filed and no reply was sent",
    ),
}
#: The replacement document SMD's release stages in the job dir.
STAGED = "redo-replacement.docx"
#: ``runs/<unit>/``: the release, once spent (who, why, and any replacement).
RELEASED = "redo-released.json"
#: The reasons ``redo_release`` releases: this hold, and a replacement the page gate held.
RELEASABLE = (f"{CODE}:", "redo_no_collapse: upload:")


def held(job: Any) -> bool:
    """Whether this job is a redo SMD asked to hold before it files."""
    return bool(getattr(job, "redo_of", None)) and getattr(job, "redo_hold_before_file", False) is True


def _read(p: Path) -> dict[str, Any] | None:
    try:
        got = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


def released(run_dir: Path) -> dict[str, Any] | None:
    """The spent release's record, or None."""
    return _read(Path(run_dir) / RELEASED)


def before_filing(sr: Any, *, convert: redo.Converter | None = None) -> int:
    """0 to file, else ``upload``'s hold exit. Called by ``upload`` first."""
    if not held(sr.job):
        return 0
    rd = sr.slug_dir / "runs" / sr.unit.unit
    if released(rd) is not None:
        return 0
    jd = Path(sr.job.path).parent
    release = _read(jd / HELD_RELEASE_MARKER)
    if release is None:
        sr.log(f"redo: held for SMD before filing ({CODE}); nothing was filed")
        return HOLD_EXIT
    rec: dict[str, Any] = {
        "by": str(release.get("by") or "SMD")[:120],
        "why": str(release.get("why") or "")[:500],
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "replaced": False,
    }
    staged = jd / STAGED
    if staged.is_file():
        code = _replace(sr, rd, staged, rec, convert)
        if code:
            return code
    rd.mkdir(parents=True, exist_ok=True)
    (rd / RELEASED).write_text(json.dumps(rec, sort_keys=True), encoding="utf-8")
    sr.log(f"redo: released by {rec['by']}" + (" with a replacement document" if rec["replaced"] else ""))
    return 0


def _replace(sr: Any, rd: Path, staged: Path, rec: dict[str, Any], convert: Callable[..., Any] | None) -> int:
    """The replacement measured, gated and put in the job document's place.
    On a hold the staged copy is removed and the job's own document is untouched."""
    try:
        pages = redo.measure(staged, convert=convert)
    except redo.Unmeasured as exc:
        sr.log(f"redo: the replacement's pages could not be measured ({exc}); nothing was filed")
        staged.unlink(missing_ok=True)
        return UNMEASURED_EXIT
    too_long = redo.too_long(getattr(sr.job, "redo_pages_before", None), pages)
    if too_long is not None:
        sr.log(f"redo: the replacement was not filed: {too_long}")
        staged.unlink(missing_ok=True)
        return GATE_EXIT
    out = sr.slug_dir / "out" / sr.unit.unit
    name = str((_read(rd / redo.PAGES_FILE) or {}).get("document") or "")
    mpath = out / "upload_manifest.json"
    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    row = next((m for m in manifest if name and Path(str(m.get("local_path") or "")).name == name), None)
    if row is None:
        sr.log("redo: the job's own document is not in the upload manifest; nothing was filed")
        staged.unlink(missing_ok=True)
        return UNMEASURED_EXIT
    data = staged.read_bytes()
    Path(row["local_path"]).write_bytes(data)
    rec.update(replaced=True, sha_reviewed=row.get("sha256"), pages=pages)
    row.update(sha256=hashlib.sha256(data).hexdigest(), bytes=len(data))
    rec["sha_filed"] = row["sha256"]
    mpath.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    kept = _read(rd / redo.PAGES_FILE) or {}
    (rd / redo.PAGES_FILE).write_text(json.dumps({**kept, "pages": pages}), encoding="utf-8")
    staged.unlink(missing_ok=True)
    return 0


def delivery_fields(run_dir: Path) -> dict[str, Any] | None:
    """The delivered row's ``redo.released`` block: who released it and why,
    and, when SMD's document replaced the reviewed one, both sha256s."""
    rec = released(run_dir)
    if rec is None:
        return None
    keys = ("by", "why", "replaced", "sha_reviewed", "sha_filed")
    return {k: rec[k] for k in keys if k in rec}


__all__ = [
    "CODE",
    "EXITS",
    "GATE_EXIT",
    "HOLD_EXIT",
    "RELEASABLE",
    "RELEASED",
    "STAGED",
    "UNMEASURED_EXIT",
    "before_filing",
    "delivery_fields",
    "held",
    "released",
]
