"""Release a redo held before it files, with SMD's document or the job's own.

A redo submitted with ``redo_form --hold-before-file`` runs every stage
through ``render``, ``manifest`` and ``review``, then holds at ``upload``
(``redo_hold``: ``redo_held_for_smd``); nothing is filed and the firm hears
nothing. This is SMD's act, as root on the seat, with the jobs venv's python::

    python -m jobs.medchron.redo_release <job_id> --by <who> --why <why> [--docx <merged.docx>] [--dry-run]

WHY A ROOT TOOL AND NOT A BROKER VERB. The replacement document has to be put
in the job's own dir, which only root (or the jobs uid) can write
(``resume.py``: ``jobs/`` is root:jobs 0710); the broker cannot. So this tool
does what ``redo_doc`` and the ``*_decide`` tools do: check the daemon's state,
stage what the resume needs, and write the daemon's resume marker. The marker
asks the daemon's own pre-filing release (``release_held``, the drafting lane's
``review_first`` precedent): ``resume.start_run`` writes ``release-held.json``
with who and why, and the run block of the job's next ``running`` row records
the release by SMD.

Each ending, decided:

* released and delivered: ``upload`` files the job's document (or SMD's,
  measured and recorded as replacing the reviewed one), and the delivery wake
  sends the redo's reply; the delivered row carries ``redo.released``;
* the replacement over 85% of the delivered pages: held (``redo_no_collapse``),
  nothing filed, the job's own document untouched; release again;
* an unreadable replacement: refused here, nothing staged, the job stays held;
* a job held for anything else (a cap, a gate, SMD's stop) is refused: the
  release is for this hold only, and a stopped job is not ``held``.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import zipfile
from pathlib import Path
from typing import Any

from ..resume import MARKER_PREFIX
from . import redo_hold


class Refused(RuntimeError):
    """The release cannot be requested; the message says why."""


def readable(docx: Path) -> str | None:
    """Why ``docx`` is not a Word document this job can file, else None."""
    if not docx.is_file():
        return f"no file at {docx}"
    if not zipfile.is_zipfile(docx):
        return f"{docx.name} is not a Word document (not a .docx package)"
    try:
        import docx as python_docx

        doc = python_docx.Document(str(docx))
    except Exception as exc:  # noqa: BLE001 - any failure to open is the answer
        return f"{docx.name} could not be opened as a Word document ({type(exc).__name__})"
    if not any(p.text.strip() for p in doc.paragraphs) and not doc.tables:
        return f"{docx.name} holds no text"
    return None


def plan(d: Any, job_id: str, *, by: str, why: str, docx: str | None) -> dict[str, Any]:
    """Every check, and what would be done. Raises Refused."""
    if not by.strip() or not why.strip():
        raise Refused("--by (who releases it) and --why (the reason) are both required")
    st = d._daemon_state(job_id)
    reason = str(st.get("reason") or "")
    if st.get("state") != "held" or not reason.startswith(redo_hold.RELEASABLE):
        raise Refused(
            f"job {job_id} is not a redo held before filing (state {st.get('state')!r}: {reason[:120]!r}); "
            "nothing was changed"
        )
    if (d.queue / f"{job_id}.json").exists() or (d.queue / f"{MARKER_PREFIX}{job_id}.json").exists():
        raise Refused(f"job {job_id} is already queued to run; nothing was changed")
    src = None
    if docx:
        src = Path(docx).resolve()
        bad = readable(src)
        if bad is not None:
            raise Refused(f"the replacement is unreadable: {bad}; nothing was staged and the job stays held")
    return {
        "job_id": job_id,
        "replacement": str(src) if src else None,
        "staged": str(d.job_dir(job_id) / redo_hold.STAGED),
        "marker": {
            "job_id": job_id,
            "reason": why.strip()[:500],
            "redo": [],
            "release_held": True,
            "by": by.strip()[:120],
        },
    }


def apply(d: Any, p: dict[str, Any]) -> None:
    """Stage the replacement (or clear an old one), then write the marker."""
    staged = Path(p["staged"])
    if p["replacement"]:
        shutil.copyfile(p["replacement"], staged)
        d._chown_child(staged)
    else:
        staged.unlink(missing_ok=True)
    d.queue.mkdir(parents=True, exist_ok=True)
    (d.queue / f"{MARKER_PREFIX}{p['job_id']}.json").write_text(
        json.dumps(p["marker"], sort_keys=True), encoding="utf-8"
    )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="jobs.medchron.redo_release", description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("job_id")
    ap.add_argument("--by", required=True, help="who releases it (an email address)")
    ap.add_argument("--why", required=True, help="why (what SMD added, the decision it rests on)")
    ap.add_argument("--docx", help="SMD's replacement document (the merged one); without it the job's own files")
    ap.add_argument("--dry-run", action="store_true", help="print what would be done; change nothing")
    a = ap.parse_args(argv)
    from . import lane as lane_mod

    d = lane_mod.build()
    try:
        p = plan(d, a.job_id, by=a.by, why=a.why, docx=a.docx)
    except (Refused, OSError, ValueError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"dry_run": a.dry_run, **p}, indent=1, default=str))
    if a.dry_run:
        return 0
    apply(d, p)
    print(f"released {a.job_id}; the daemon re-queues it on its next tick and it files")
    return 0


__all__ = ["Refused", "apply", "main", "plan", "readable"]


if __name__ == "__main__":
    sys.exit(main())
