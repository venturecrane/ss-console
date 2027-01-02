"""The independent pre-delivery review, kind-agnostic: findings, the model call,
the record, the hold and the release.

Generalized from the drafting task's own review (the 2026-10-12 2030.050 lesson; removed 2026-12-31) so
every kind of work that hands prose or legal judgement to a firm reviews it the same
way. A kind of work supplies three things: its code findings (``checks`` plus its own),
its adversarial prompt, and the material (sources and the output as it would be
delivered). This module grades, records and decides.

HOLDS COME FROM A CLOSED LIST. Our own gates refusing legitimate work was 21% of
every defect recorded on the A&P seat (fixes ledger, 2026-10-13). A reviewer
that could hold on any concern it wrote would be the next such gate. So a model
finding holds only when it is graded MUST-FIX, cites where it is, AND names one
of the kind's ``hold_checks`` (the numbered checks its prompt defines as
MUST-FIX-capable). Anything else is downgraded to SHOULD-FIX and rides into the
attorney notes, where a person reads it. Code findings hold as graded: code
only grades MUST-FIX where it has settled the question.

THE HOLD IS RESUMABLE TWO WAYS, never a dead end:

* ``redo`` the review (the resume names the ``review`` stage) after the content
  is fixed: a fresh review, paid once more;
* ``release`` (``--release-review``, an SMD act through the root-only
  ``*_task_resume`` verb, audited by the broker): the task files as it stands,
  with every finding, the released ones included, in the attorney notes, and
  the record says who released past what.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

MUST, SHOULD, NOTE = "MUST-FIX", "SHOULD-FIX", "NOTE"
RECORD = "review.json"
#: The paid review's own findings, kept from its call until the review is
#: saved, so a stage that stops in between (a page look that failed) settles
#: again from them on resume instead of paying for the call twice
#: (``stages/review_settle.paid``, 2026-11-23). Saving or forgetting the
#: review drops it.
PAID = "review-paid.json"
# The output budget of one review call: thinking at effort "high" plus the
# findings table plus the VERDICT line all come out of it. 16,000 ran out on a
# 422-entry update (138,138 in / 16,000 out, twice, no verdict, 2026-10-14).


@dataclass
class Finding:
    grade: str
    check: str
    finding: str
    cite: str
    by: str  # "code" or "model"


def code(grade: str, check: str, finding: str, cite: str = "") -> Finding:
    return Finding(grade, check, finding, cite, "code")


def save(data: Path, findings: list[Finding], *, model: str = "", work_kind: str = "") -> dict[str, Any]:
    out = {
        "work_kind": work_kind,
        "model": model,
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "must_fix": sum(f.grade == MUST for f in findings),
        "should_fix": sum(f.grade == SHOULD for f in findings),
        "notes": sum(f.grade == NOTE for f in findings),
        "findings": [asdict(f) for f in findings],
        "released": False,
    }
    _write(data, out)
    (data / PAID).unlink(missing_ok=True)
    return out


def _write(data: Path, rec: dict[str, Any]) -> None:
    data.mkdir(parents=True, exist_ok=True)
    tmp = data / f".{RECORD}.tmp"
    tmp.write_text(json.dumps(rec, indent=1), encoding="utf-8")
    tmp.replace(data / RECORD)


def load(data: Path) -> dict[str, Any] | None:
    p = data / RECORD
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None


def forget(data: Path) -> None:
    """A ``redo`` of the review: the next run reviews afresh."""
    (data / RECORD).unlink(missing_ok=True)
    (data / PAID).unlink(missing_ok=True)


def release(data: Path, why: str) -> dict[str, Any]:
    """SMD's release of a held review. Idempotent; the findings stay."""
    rec = load(data)
    if rec is None:
        raise FileNotFoundError("no review record to release")
    if not rec.get("released"):
        rec["released"] = True
        rec["released_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        rec["released_reason"] = str(why or "")[:500]
        _write(data, rec)
    return rec


def status(rec: dict[str, Any] | None) -> str:
    """``passed`` / ``released`` / ``held`` / ``missing``."""
    if rec is None:
        return "missing"
    if not rec.get("must_fix"):
        return "passed"
    return "released" if rec.get("released") else "held"


def held_reason(rec: dict[str, Any]) -> str:
    musts = [f for f in rec["findings"] if f["grade"] == MUST]
    first = "; ".join(f"{f['check']}: {f['finding']}" for f in musts)
    return f"review_held: the pre-delivery review found {len(musts)} must-fix finding(s); nothing was filed: {first}"[
        :480
    ]


RELEASE_MARKER = "release-review.json"
# SMD's ``redo_review``, left in the task dir by ``resume.start_run``: the next
# attempt forgets the recorded review and reviews afresh (paid once more).
REDO_MARKER = "redo-review.json"


def release_requested(task_dir: Path) -> str | None:
    """SMD's release, as the daemon left it in the task dir for this attempt
    (``resume.start_run``): the reason, or None. The daemon writes the marker
    only from a root-only ``*_task_resume`` carrying ``release_review``; the
    child never writes it."""
    p = Path(task_dir) / RELEASE_MARKER
    if not p.is_file():
        return None
    try:
        why = str(json.loads(p.read_text(encoding="utf-8")).get("reason") or "released by SMD")
    except (OSError, ValueError):
        why = "released by SMD"
    return why


def gate(data: Path, task_dir: Path, *, consume_redo: bool = True) -> tuple[str, dict[str, Any] | None]:
    """The review's decision for this attempt, applying a pending redo and a
    pending release: ``("passed"|"released"|"held"|"missing", record)``.

    A redo marker (``REDO_MARKER``) is consumed first: the record is forgotten
    and the marker unlinked, so this attempt returns ``missing`` and the kind of work
    reviews afresh. Consuming it here keeps a later attempt from forgetting a
    review it has just paid for. ``consume_redo=False``: the kind of work applies the
    redo itself (the chronology reviews once per client and a joint matter has
    several; ``stages/review._consume_redo``)."""
    redo = Path(task_dir) / REDO_MARKER
    if consume_redo and redo.is_file():
        forget(data)
        redo.unlink(missing_ok=True)
    rec = load(data)
    if rec is not None and rec.get("must_fix") and not rec.get("released"):
        why = release_requested(task_dir)
        if why is not None:
            rec = release(data, why)
    return status(rec), rec


__all__ = [
    "MUST",
    "NOTE",
    "RECORD",
    "RELEASE_MARKER",
    "REDO_MARKER",
    "SHOULD",
    "gate",
    "release_requested",
    "Finding",
    "code",
    "forget",
    "held_reason",
    "load",
    "release",
    "save",
    "status",
]
