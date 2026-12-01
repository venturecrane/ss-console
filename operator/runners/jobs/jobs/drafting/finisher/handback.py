"""An accepted finisher revision handed back to the revise lane (2026-12-01).

The finisher files nothing. Once the gate and the reader accept the agent's
rows (``finish.py``), this module writes them as the revise lane's own
``revise-edit`` artifact and asks the lane to run the job again; the lane's own
stages then render, write the attorney notes, file the new versions (with its
compare-and-stop and read-back) and send the one normal reply, as for any
revision it finishes alone.

THE ORDER, under the finisher's lock (``flight.guard``: an exclusive ``flock``
on the lane's queue directory, which a resume, a claim and ``hand_delivery``
take too, in any process), so the lane never takes a job half handed back:

1. the checks again: the job not queued, the lane not holding it, the ledger
   held or failed, no hand-back the lane has taken;
2. FIRST WRITE, the lane's ``revise-edit`` and every stage after it cleared
   (``_clear``): a run started meanwhile by anyone re-edits, never renders an
   older ``revised.md``;
3. the BASE PIN: the filed draft and notes ``inputs`` handed out (their bytes,
   sha256 and version) become the lane's base (``data/base/``), so the lane
   renders from the file the rows were checked against and its filing's
   compare-and-stop holds when the firm saved the file since;
4. the artifact: ``data/revised.md`` (the accepted Word file read as
   markdown, as the lane reads its base) and ``data/revision.json`` (one status
   per checklist item, by the lane's own code checks);
5. LAST, the stage marks: every stage through ``revise-edit`` done (that one
   marked ``by: finisher``, with the form-set decision taken at inputs); the
   stages after it stay cleared, so they run again;
6. a held ledger row moved to failed (the lane resumes a failed job);
7. the hand-back record (``finisher/handback.json``: the key, the answer, the
   gate's code-computed cautions for the lane's notes (``cautions.py``), the
   sha256 of the text checked (the lane files nothing whose rendered text
   differs, ``checked_for``), the
   daemon's resume count before), then the lane's resume marker.

A crash before the marker leaves no marker: the same rows asked again find the
record and write the marker only (``kept``), as does any later re-ask: every
re-ask (inputs, finish, an ops settle) hears the kept ``handed_back`` answer,
whatever the ledger says since. A crash before the record leaves marks the next
acceptance writes again, from the same pinned base; a run a person starts on
them meanwhile files nothing (no record, so no checked text:
``handoff_unchecked``). A crash before the marks leaves the edit cleared: such
a run re-edits against the pinned base, as the lane's own run.
One hand-back per job: once the lane has taken it, the finisher never takes the
job again (``taken``).
"""

from __future__ import annotations

import hashlib
import re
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
#: How an item the session declared not made (or left untouched) is recorded (``revise/notes.py``).
DECLARED = "declared"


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


def _norm(t: str) -> str:
    """Words only: quotes, dashes, case and spacing differ between a mail client
    and a model's copy; the words do not."""
    return " ".join(re.findall(r"\w+", str(t or "").lower()))


def _declared(item: ck.Item, asks: list[dict[str, Any]]) -> str | None:
    """Why the session left this item's ask unmade (its ``{ask, none}`` row),
    or that no edit touched it; None when an ask of its words was edited, or no
    ask is its quote (code then decides it). An item carries no ask number, so
    an ask is the item's only when its whole quote is the ask's, word for word:
    never a part of one, or a short ask's words inside another item would mark
    a changed item "left as filed"."""
    q = _norm(item.quote)
    if item.kind == "formatting" or not q:  # settled by the lane on the rendered file (``_render_revise``)
        return None
    mine = [a for a in asks if _norm(a.get("text") or "") == q]
    if not mine or any(a.get("edited") for a in mine):
        return None
    return "; ".join(str(a["none"]) for a in mine if a.get("none")) or "no edit was made for it"


def statuses(
    base_md: str, revised_md: str, items: list[ck.Item], asks: list[dict[str, Any]] | None = None
) -> tuple[list[dict[str, Any]], list[str]]:
    """(one status per checklist item, the items code found not made). The
    lane's own code checks decide; an item code cannot decide stays ``read``
    (the lane's notes list it to be read, with why). An item whose ask the
    session declared not made (``{ask, none}``), or left untouched, is
    ``not_met`` by ``declared`` with the stated reason: never "made"."""
    prior, edited = sec.split(base_md), sec.split(revised_md)
    out: list[dict[str, Any]] = []
    not_made: list[str] = []
    for it in items:
        why = _declared(it, asks or [])
        if why is not None:
            out.append({"id": it.id, "status": "not_met", "how": DECLARED, "detail": why})
            continue
        st = checks.check_item(it, prior, edited).to_dict()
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


def _clear(data: Path) -> None:
    """The FIRST write: the lane's own ``revise-edit`` and every stage after it
    cleared, so a run started by anyone before the marks land re-edits against
    whatever base is pinned, never renders an older ``revised.md`` as checked."""
    p = data / "state.json"
    st = json.loads(p.read_text(encoding="utf-8"))
    for s in ("revise-edit", *AFTER):
        st.pop(s, None)
    _json(p, st)


def _marks(data: Path, key: str, form_set: bool) -> None:
    """The LAST write before the record: the stages through the edit done."""
    p = data / "state.json"
    st = json.loads(p.read_text(encoding="utf-8"))
    at = time.strftime("%Y-%m-%dT%H:%M:%S")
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
    asks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Write the hand-back (the module's order) and return ``answer``. Raises
    ``Busy`` with nothing written when the job is no longer the finisher's,
    and ``NotMade`` when the lane's own checks find an item not made.
    ``cautions``: the gate's code-computed cautions (``cautions.sections``),
    kept in the record for the lane's notes (``cautions_for``); ``asks``: the
    gate report's asks (``{i, text, edited, none}``), for ``statuses``."""
    data = d.job_dir(job_id) / "data"
    here = _dir(d, job_id)
    work = here / key
    work.mkdir(parents=True, exist_ok=True)
    (work / "revised.docx").write_bytes(revised_docx)
    revised_md = prior_mod.docx_to_md(work / "revised.docx")
    base_md = prior_mod.docx_to_md(here / "base.docx")
    items = [ck.Item(**i) for i in json.loads((data / "checklist.json").read_text(encoding="utf-8"))["items"]]
    sts, not_made = statuses(base_md, revised_md, items, asks)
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
    with flight.guard(d, job_id):
        _check(d, job_id)
        _clear(data)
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
            "checked_sha256": checked_sha(revised_md),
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
    with flight.guard(d, job_id):
        if not taken(d, job_id, rec) and (d.broker.status(job_id) or {}).get("state") in ("held", "failed"):
            _marker(d, job_id)
    return dict(rec["answer"])


def checked_sha(md: str) -> str:
    """The sha256 of a revision's text as checked: the markdown read from its
    Word file, whitespace collapsed per line, blank lines dropped."""
    lines = (" ".join(x.split()) for x in str(md or "").splitlines())
    return hashlib.sha256("\n".join(x for x in lines if x).encode("utf-8")).hexdigest()


def checked_for(job_dir: Path) -> str | None:
    """The sha256 of the text the finisher's gate and reader checked, kept
    with the hand-back; None when there is no readable record (the lane then
    files nothing: an edit marked handed back with no record is unchecked)."""
    try:
        rec = json.loads((job_dir / "finisher" / RECORD).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    got = rec.get("checked_sha256") if isinstance(rec, dict) else None
    return got if isinstance(got, str) and got else None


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
    "checked_for",
    "checked_sha",
    "has_checklist",
    "kept",
    "may_have_been_sent",
    "record",
    "statuses",
    "taken",
]
