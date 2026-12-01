"""An accepted finisher revision handed back to the revise lane (2026-12-01).

The finisher files nothing. Once the gate and the reader accept the agent's
rows (``finish.py``), this module writes them as the revise lane's own
``revise-edit`` artifact and asks the lane to run the job again; the lane's own
stages then render, write the attorney notes, file the new versions (with its
compare-and-stop and read-back) and send the one normal reply, as for any
revision it finishes alone.

THE ORDER, under the finisher's lock (``flight.guard``, the lock a resume and a
claim take), so the lane never takes a job half handed back:

1. the checks again: the job not queued, the lane not holding it, the ledger
   held or failed, no hand-back the lane has taken;
2. the BASE PIN: the filed draft and notes ``inputs`` handed out (their bytes,
   sha256 and version) become the lane's base (``data/base/``), so the lane
   renders from the file the rows were checked against and its filing's
   compare-and-stop holds when the firm saved the file since;
3. the artifact: ``data/revised.md`` (the accepted Word file read as
   markdown, as the lane reads its base) and ``data/revision.json`` (one status
   per checklist item, by the lane's own code checks);
4. LAST, the stage marks: every stage through ``revise-edit`` done (that one
   marked ``by: finisher``, with the form-set decision taken at inputs), and
   the stages after it cleared, so they run again;
5. a held ledger row moved to failed (the lane resumes a failed job);
6. the hand-back record (``finisher/handback.json``: the key, the answer, the
   gate's code-computed cautions for the lane's notes (``cautions.py``), the
   daemon's resume count before), then the lane's resume marker.

A crash before the marker leaves no marker: the same rows asked again find the
record and write the marker only (``kept``), as does any later re-ask: every
re-ask (inputs, finish, an ops settle) hears the kept ``handed_back`` answer,
whatever the ledger says since; a crash before the record
leaves stage marks the next acceptance writes again, from the same pinned base.
One hand-back per job: once the lane has taken it, the finisher never takes the
job again (``taken``).
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from ... import resume
from ..revise import checklist as ck, checks, prior as prior_mod, sections as sec
from . import flight

RECORD = "handback.json"
#: Who marked the ``revise-edit`` stage done: the lane reads it (review ``handoff_check``).
BY = "finisher"
HANDED = ("destination", "revise-base", "revise-estimate", "revise-checklist", "revise-edit")
#: The lane's state keys after ``revise-edit``: cleared, so they run on the handed-back edit.
AFTER = ("revise-render", "revise-notes", "manifest", "render", "current")
#: The lane's stages that must be done before the finisher takes a revision.
BEFORE = ("destination", "revise-base")
READ_DETAIL = "read against your request before filing"


class Busy(Exception):
    """The job is queued, the lane holds it, or its ledger moved: nothing was written."""


def _dir(d: Any, job_id: str) -> Path:
    return d.job_dir(job_id) / "finisher"


def record(d: Any, job_id: str) -> dict[str, Any] | None:
    """The job's hand-back record, or None. One that cannot be read counts as
    a hand-back the lane has taken (never handed back twice)."""
    try:
        rec = json.loads((_dir(d, job_id) / RECORD).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {"unreadable": True}
    return rec if isinstance(rec, dict) else {"unreadable": True}


def _resumes(d: Any, job_id: str) -> int:
    st = d._daemon_state(job_id) or {}
    n = st.get("resumes")
    return n if isinstance(n, int) and not isinstance(n, bool) else 0


def taken(d: Any, job_id: str, rec: dict[str, Any]) -> bool:
    """The lane has (or is about to) run the handed-back job: its marker or
    envelope waits, it holds the job, or it resumed it since the hand-back."""
    if rec.get("unreadable"):
        return True
    if flight.queued(d, job_id) or flight.lane_holds(d, job_id) is not None:
        return True
    return _resumes(d, job_id) > int(rec.get("resumes_before") or 0)


def may_have_been_sent(data: Path) -> bool:
    """The lane's own filing sent a version (``revise/versions.py``'s intent
    file names a send), or its record cannot be read: a version may be on the
    matter, so the job is never the finisher's."""
    p = data / "versions.json"
    if not p.exists():
        return False
    try:
        state = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    if not isinstance(state, dict):
        return True
    return any(not isinstance(r, dict) or r.get("sent") or r.get("proven") for r in state.values())


def has_checklist(data: Path) -> bool:
    """The lane read the filed draft and made its checklist: the artifacts a
    hand-back stands on."""
    try:
        st = json.loads((data / "state.json").read_text(encoding="utf-8"))
        items = json.loads((data / "checklist.json").read_text(encoding="utf-8"))["items"]
    except (OSError, ValueError, KeyError, TypeError):
        return False
    done = isinstance(st, dict) and all((st.get(s) or {}).get("status") == "done" for s in BEFORE)
    return done and isinstance(items, list) and bool(items)


def statuses(base_md: str, revised_md: str, items: list[ck.Item]) -> tuple[list[dict[str, Any]], list[str]]:
    """(one status per checklist item by the lane's own code checks, the items
    code found not made). An item code cannot decide was read against the
    request by the finisher's reader, which accepted the revision."""
    prior, edited = sec.split(base_md), sec.split(revised_md)
    out: list[dict[str, Any]] = []
    not_made: list[str] = []
    for it in items:
        st = checks.check_item(it, prior, edited).to_dict()
        if st["status"] == "read" and st["how"] == "reading":
            st.update(status="met", detail=READ_DETAIL)
        if st["status"] == "not_met":
            not_made.append(f"{it.id} ({it.kind}): {st['detail']}")
        out.append(st)
    return out, not_made


def _atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.handback")
    tmp.write_bytes(data)
    tmp.replace(path)


def _json(path: Path, obj: Any) -> None:
    _atomic(path, json.dumps(obj, indent=1, default=str).encode("utf-8"))


def _check(d: Any, job_id: str) -> None:
    if flight.queued(d, job_id):
        raise Busy(f"job {job_id} is queued to run again")
    held = flight.lane_holds(d, job_id)
    if held is not None:
        raise Busy(f"job {job_id}: {held}")
    if ((d.broker.status(job_id) or {}).get("state")) not in ("held", "failed"):
        raise Busy(f"job {job_id}'s ledger moved")
    rec = record(d, job_id)
    if rec is not None and taken(d, job_id, rec):
        raise Busy(f"job {job_id} was already handed back")


def _pin(data: Path, here: Path, handed: dict[str, Any], base_md: str, delivered_sha: str) -> None:
    """The base the finisher handed out becomes the lane's base, both files."""
    base = data / "base"
    draft = (here / "base.docx").read_bytes()
    notes = handed["notes"]
    _atomic(base / "draft.docx", draft)
    _atomic(base / "base.md", base_md.encode("utf-8"))
    _atomic(base / "attorney_notes.docx", (here / "notes.docx").read_bytes())
    _atomic(base / "notes.md", prior_mod.notes_md(base / "attorney_notes.docx").encode("utf-8"))
    rec = {
        "source": "filed",
        "filed_sha256": handed["sha256"],
        "tried": [],
        "filed": {"draft": handed["sha256"], "attorney_notes": notes["sha256"]},
        "versions": {"draft": str(handed.get("versionId") or ""), "attorney_notes": str(notes.get("versionId") or "")},
        "newer_than_delivery": handed["sha256"] != delivered_sha,
        "pinned_by": BY,
    }
    _json(base / "base.json", rec)


def _marks(data: Path, key: str, form_set: bool) -> None:
    p = data / "state.json"
    st = json.loads(p.read_text(encoding="utf-8"))
    at = time.strftime("%Y-%m-%dT%H:%M:%S")
    for s in AFTER:
        st.pop(s, None)
    for s in HANDED:
        if (st.get(s) or {}).get("status") != "done":
            st[s] = {"status": "done", "at": at, "by": BY}
    st["revise-edit"] = {"status": "done", "at": at, "by": BY, "key": key, "form_set": form_set}
    _json(p, st)


def _marker(d: Any, job_id: str) -> None:
    path = d.queue / f"{resume.MARKER_PREFIX}{job_id}.json"
    tmp = d.queue / f".tmp-{path.name}"
    body = {"job_id": job_id, "reason": "the finisher's edits, accepted by its checks", "redo": [], "by_class": "code"}
    tmp.write_text(json.dumps(body), encoding="utf-8")
    tmp.replace(path)


def apply(
    d: Any,
    job_id: str,
    *,
    key: str,
    revised_docx: bytes,
    handed: dict[str, Any],
    delivered_sha: str,
    answer: dict[str, Any],
    cautions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Write the hand-back (the module's order) and return ``answer``. Raises
    ``Busy`` with nothing written when the job is no longer the finisher's,
    and ``NotMade`` when the lane's own checks find an item not made.
    ``cautions``: the gate's code-computed cautions (``cautions.sections``),
    kept in the record for the lane's notes (``cautions_for``)."""
    data = d.job_dir(job_id) / "data"
    here = _dir(d, job_id)
    work = here / key
    work.mkdir(parents=True, exist_ok=True)
    (work / "revised.docx").write_bytes(revised_docx)
    revised_md = prior_mod.docx_to_md(work / "revised.docx")
    base_md = prior_mod.docx_to_md(here / "base.docx")
    items = [ck.Item(**i) for i in json.loads((data / "checklist.json").read_text(encoding="utf-8"))["items"]]
    sts, not_made = statuses(base_md, revised_md, items)
    if not_made:
        raise NotMade(not_made)
    revision = {
        "items": [i.to_dict() for i in items],
        "statuses": sts,
        "findings": [],
        "did": [],
        "notes": [],
        "rounds": 1,
        "blocking": [],
        "by": BY,
    }
    with flight._lock:
        _check(d, job_id)
        _pin(data, here, handed, base_md, delivered_sha)
        _atomic(data / "revised.md", revised_md.encode("utf-8"))
        _json(data / "revision.json", revision)
        _marks(data, key, bool(handed.get("form_set")))
        if (d.broker.status(job_id) or {}).get("state") == "held":  # the lane resumes a failed job
            d.broker.record(job_id, "failed", {"reason": (d.broker.status(job_id) or {}).get("reason")})
        rec = {
            "key": key,
            "answer": answer,
            "cautions": list(cautions or []),
            "resumes_before": _resumes(d, job_id),
            "at": time.time(),
        }
        _json(here / RECORD, rec)
        _marker(d, job_id)
    return answer


def kept(d: Any, job_id: str) -> dict[str, Any] | None:
    """The kept answer of a job handed back, or None when it never was (or its
    record cannot be read: ``finish`` refuses that one ``handed_back``).
    Whatever the ledger says now (running, delivered, held again), the job was
    handed back and that answer stands: a re-ask, a settle or a second round
    hears it, before any eligibility check, and nothing is mailed. A hand-back
    cut short before its marker landed (the lane has not taken it, the ledger
    still held or failed) gets the marker here, once."""
    rec = record(d, job_id)
    if rec is None or rec.get("unreadable") or not isinstance(rec.get("answer"), dict):
        return None
    with flight._lock:
        if not taken(d, job_id, rec) and (d.broker.status(job_id) or {}).get("state") in ("held", "failed"):
            _marker(d, job_id)
    return dict(rec["answer"])


def cautions_for(job_dir: Path) -> list[tuple[str, list[str]]]:
    """The cautions kept with a job's hand-back, as (heading, lines), for the
    lane's notes; [] when there is no readable record."""
    from . import cautions

    try:
        rec = json.loads((job_dir / "finisher" / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return cautions.valid(rec.get("cautions") if isinstance(rec, dict) else None)


class NotMade(Exception):
    """The lane's own code checks find a checklist item the edits did not make."""

    def __init__(self, items: list[str]) -> None:
        super().__init__("; ".join(items))
        self.items = items


__all__ = [
    "BY",
    "Busy",
    "NotMade",
    "RECORD",
    "apply",
    "cautions_for",
    "has_checklist",
    "kept",
    "may_have_been_sent",
    "record",
    "statuses",
    "taken",
]
