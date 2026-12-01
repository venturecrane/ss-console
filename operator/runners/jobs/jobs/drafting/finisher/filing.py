"""An accepted finisher revision filed on the matter and recorded as the
job's delivery (``finish.py`` decides; this writes; ``flight.py`` keeps the
one record that lets any of it be finished after a crash).

THE ORDER, each the lane's own:

1. every check a hand delivery makes before it writes anything
   (``hand_delivery.check_job``, and no live twin for the same request email);
2. the attorney notes, written by code from the gate's report
   (``finisher/notes.py``): the email line by line, every value changed, every
   paragraph added or removed, the filed notes beneath;
3. the FLIGHT (``flight.json``: the plan, each file's bytes, sha and base, the
   report, the ledger state and reason before), written atomically under the
   lock a resume and the daemon's claim take, and refused when the job is
   queued to run again or the lane has claimed it (``flight.lane_holds``);
   step 1's checks run again under that lock (``_plan`` downloads meanwhile);
4. the ledger moved to ``running`` (held -> failed -> running, or failed ->
   running): a hand tool that reads the ledger sees a job in hand;
5. the queue checked again right before the filing: a resume asked meanwhile
   hands the job back as it was (nothing was sent);
6. the new versions filed by the revise lane's filing (``revise/versions``):
   compare-and-stop against the base the finisher read, the intent written
   before each send, each file read back by id;
7. the proof row first, then the ledger (running -> delivered), then the
   daemon state with the lane's own DELIVER wake: the normal delivered reply,
   by the existing path, with no new wording; then the flight removed.

A failure before anything was sent ends ``finisher_unfiled`` (nothing was
filed; run again or finish by hand). A failure after a send ends
``finisher_partial`` and keeps the flight: a version is on the matter, and
only ``drafting_job_finish_resume`` finishes it (never the lane, never the
finisher again). A crash anywhere is recovered from the flight alone
(``flight.advance``), never from the agent's rows.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable

from ... import hand_delivery, spend
from ...demand import deliver
from ...proof import watch
from ..deliver_by_smd import _twin
from ..outcome import DraftingFailed
from ..revise import prior as prior_mod, versions
from ..run import TITLES
from . import flight, notes as notes_mod
from .finish import ENDED_DAEMON, REPLY_KIND, Stop, _envelope

logger = logging.getLogger("jobs.daemon")

FINISHED_BY = "operator"


def envelope(d: Any, job_id: str) -> dict[str, Any]:
    return _envelope(d, job_id)


def _checked(d: Any, job_id: str, row: dict[str, Any]) -> None:
    try:
        hand_delivery.check_job(
            d,
            job_id,
            noun="drafting",
            recordable={"held", "failed"},
            resumable_daemon=ENDED_DAEMON,
            refused_why="only a held or failed job is finished",
            requester_keys=("requester", "message_ref"),
            reply_kind=REPLY_KIND,
            owner=flight.OWNER,
        )
    except hand_delivery.Refused as exc:
        raise Stop("not_eligible", str(exc)) from None
    twin = _twin(d, row)
    if twin is not None:
        raise Stop("not_eligible", f"job {twin} is live for the same request email; nothing was filed")


def notes_text(env: dict[str, Any], job_id: str, report: dict[str, Any], prior: str) -> str:
    """The revision's attorney notes, from the gate's report alone."""
    return notes_mod.write(
        title=TITLES.get(str(env.get("document_class") or ""), "draft"),
        job_tail=job_id[-6:],
        requester=str(env.get("requester") or ""),
        report=report,
        prior_notes=prior,
    )


def _plan(
    seat: Any,
    matter: str,
    env: dict[str, Any],
    job_id: str,
    got: Any,
    handed: dict[str, Any],
    work: Path,
    draft: dict[str, Any],
    notes: dict[str, Any],
    firm_name: Callable[[], str],
) -> list[dict[str, Any]]:
    from .finish import _current

    out = work / "out"
    out.mkdir(parents=True, exist_ok=True)
    path = out / str(draft.get("name") or "draft.docx")
    path.write_bytes(got.docx_bytes)
    cur = _current(seat, matter, str(notes["file_id"]), work / "base" / "notes.docx")
    prior = prior_mod.notes_md(work / "base" / "notes.docx")
    md = notes_text(env, job_id, got.report, prior)
    files = [("draft", path), ("attorney_notes", deliver.render_plain(md, out, str(notes["name"]), firm_name()))]
    base = {
        "draft": (str(handed["sha256"]), str(handed.get("versionId") or "")),
        "attorney_notes": (cur["sha256"], cur["versionId"]),
    }
    ids = {"draft": draft["file_id"], "attorney_notes": notes["file_id"]}
    manifest = deliver.write_manifest(out, "", files)
    return [
        {**m, "file_id": ids[m["role"]], "base_sha256": base[m["role"]][0], "base_version": base[m["role"]][1]}
        for m in manifest
    ]


def file_and_record(
    d: Any,
    job_id: str,
    env: dict[str, Any],
    matter: str,
    draft: dict[str, Any],
    notes: dict[str, Any],
    got: Any,
    handed: dict[str, Any],
    work: Path,
    seat: Any,
    *,
    firm_name: Callable[[], str] | None = None,
) -> dict[str, Any]:
    row = d.broker.status(job_id) or {}
    _checked(d, job_id, row)
    try:
        plan = _plan(seat, matter, env, job_id, got, handed, work, draft, notes, firm_name or (lambda: _firm(d)))
    except DraftingFailed as exc:  # the notes' wording (the email's own lines included): the agent rewords
        detail = str(exc).split(": ", 1)[-1][:300]
        return {"ok": True, "accepted": False, "reasons": [{"code": "notes_unclean", "edit": None, "detail": detail}]}
    rec = {
        "key": work.name,
        "owner": flight.OWNER,
        "plan": plan,
        "report": got.report,
        "prior": {"state": row.get("state"), "reason": row.get("reason")},
    }
    try:
        # The checks run again under the flight's lock, with the queue and the lane's
        # claim: ``_plan`` downloads, and a resume claimed meanwhile is the lane's job.
        flight.write(d, job_id, rec, check=lambda: _checked(d, job_id, d.broker.status(job_id) or {}))
    except flight.Queued as exc:
        return _queued_answer(job_id, str(exc))
    try:
        flight.in_hand(d, job_id, rec["key"])
    except flight.Queued as exc:
        return _queued_answer(job_id, str(exc))
    if flight.queued(d, job_id):  # a resume asked before anything was sent: the job goes back as it was
        flight.restore(d, job_id, rec["prior"], rec["key"])
        flight.remove(d, job_id)
        return _queued_answer(job_id)
    return flight.complete(d, job_id, rec, seat)


def _queued_answer(job_id: str, why: str = "") -> dict[str, Any]:
    msg = f"job {job_id} was queued or claimed to run again while the finisher held it; nothing was filed"
    return {"ok": False, "error": "queued_meanwhile", "message": f"{msg} ({why})" if why else msg}


def file_plan(seat: Any, env: dict[str, Any], plan: list[dict[str, Any]], work: Path) -> list[dict[str, Any]]:
    """The plan filed as new versions (idempotent from ``<work>/versions.json``)."""
    rev = env["revise"]
    return versions.file_versions(seat, _matter(env), plan, work, logger.info, folder_id=str(rev["folder_id"]))


def _matter(env: dict[str, Any]) -> str:
    return str(env.get("file_to_matter_id") or env.get("matter_id") or "")


def record(
    d: Any,
    job_id: str,
    env: dict[str, Any],
    plan: list[dict[str, Any]],
    proven: list[dict[str, Any]],
    row: dict[str, Any],
) -> None:
    """The delivery, idempotently: the proof and the ledger only when the
    ledger is not yet delivered, the daemon state and its one DELIVER wake only
    when the daemon state is not yet delivered."""
    rev = env["revise"]
    files = [{"name": m["name"], "size": m["bytes"], "role": m["role"]} for m in plan]
    row = d.broker.status(job_id) or row
    cents = spend.recorded_cents(d.job_dir(job_id), d.LANE, int(row.get("cents") or 0))
    if row.get("state") != "delivered":
        proof = hand_delivery.proof_request(
            d,
            job_id,
            [{"file_id": f["file_id"], "bytes": f["size"], "sha256": f["sha256"]} for f in proven],
            review="code_only",
            attempt=watch._attempt(d, job_id),
        )
        hand_delivery.client(d)._request(proof)
        delivered = {"cents": cents, "folder_id": str(rev["folder_id"]), "delivery": {"files": files, "cents": cents}}
        d.broker.record(job_id, "delivered", {**delivered, "finished_by": FINISHED_BY})
    if d._daemon_state(job_id).get("state") != "delivered":
        task = d._compose_wake(job_id, "delivered", {"cents": cents, "folder_id": rev["folder_id"], "files": files})
        wake = {"pending": True, "attempts": 0, "task": task}
        d._write_state(job_id, finished_at=d.clock(), state="delivered", reason=None, wake=wake)


def _firm(d: Any) -> str:
    from .. import firm as drafting_firm

    return str(drafting_firm.load(d.inputs_dir).get("firm", "display_name"))


__all__ = ["FINISHED_BY", "envelope", "file_and_record", "file_plan", "notes_text", "record"]
