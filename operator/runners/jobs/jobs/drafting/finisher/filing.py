"""An accepted finisher revision filed on the matter and recorded as the
job's delivery (``finish.py`` decides; this writes).

THE ORDER, each the lane's own:

1. every check a hand delivery makes before it writes anything
   (``hand_delivery.check_job``, and no live twin for the same request email);
2. the attorney notes, when the job's filed draft has them: each ask of the
   request and whether a row made it, the declared ones with their reason, the
   filed notes beneath (``revise/notes.write``, held to the notes' wording);
3. the new versions filed by the revise lane's filing (``revise/versions``):
   compare-and-stop against the base the finisher read, the intent written
   before the send, each file read back by id;
4. the proof row first, then the ledger (held -> failed -> running ->
   delivered, or failed -> running -> delivered), then the daemon state with
   the lane's own DELIVER wake: the normal delivered reply, by the existing
   path, with no new wording.

A filing that did not happen moves the ledger to ``failed`` with
``finisher_base_changed`` (the file moved: the compare-and-stop) or
``finisher_unfiled`` (it did not read back), so the hourly triage shows
"finisher held"; the finisher may run again on the newest version.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable

from ... import hand_delivery, spend
from ...demand import deliver
from ...proof import watch
from ..deliver_by_smd import _twin
from ..outcome import DraftingFailed, DraftingHold
from ..revise import notes as notes_mod, prior as prior_mod, versions
from ..revise.checklist import Item
from ..run import TITLES
from .finish import ENDED_DAEMON, REPLY_KIND, Stop

logger = logging.getLogger("jobs.daemon")

#: What the gate checked across the brief (``accept.py``), for the notes.
ACROSS = (
    "Every part of the brief no edit named is unchanged, word for word.",
    "Every new figure, date or name is in the filed brief, your email or the matter file it cites.",
)
FINISHED_BY = "operator"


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
        )
    except hand_delivery.Refused as exc:
        raise Stop("not_eligible", str(exc)) from None
    twin = _twin(d, row)
    if twin is not None:
        raise Stop("not_eligible", f"job {twin} is live for the same request email; nothing was filed")


def notes_text(env: dict[str, Any], job_id: str, request: str, report: dict[str, Any], prior: str) -> str:
    """The revision's attorney notes, from the gate's report alone."""
    items, statuses = [], []
    for a in report.get("asks") or []:
        items.append(Item(id=str(a["i"]), quote=a["text"], kind="content", target=""))
        if a.get("edited"):
            statuses.append({"id": str(a["i"]), "status": "met", "how": "code", "detail": ""})
        else:
            statuses.append({"id": str(a["i"]), "status": "not_met", "how": "reading", "detail": a.get("none") or ""})
    cls = str(env.get("document_class") or "")
    return notes_mod.write(
        title=TITLES.get(cls, "draft"),
        job_tail=job_id[-6:],
        requester=str(env.get("requester") or ""),
        items=items,
        revision={"statuses": statuses},
        markers=[],
        prior_notes=prior,
        across=ACROSS,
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
    notes: dict[str, Any] | None,
    firm_name: Callable[[], str],
) -> list[dict[str, Any]]:
    from .finish import _current

    out = work / "out"
    out.mkdir(parents=True, exist_ok=True)
    path = out / str(draft.get("name") or "draft.docx")
    path.write_bytes(got.docx_bytes)
    files = [("draft", path)]
    base = {"draft": (str(handed["sha256"]), str(handed.get("versionId") or ""))}
    if notes is not None:
        cur = _current(seat, matter, str(notes["file_id"]), work / "base" / "notes.docx")
        prior = prior_mod.notes_md(work / "base" / "notes.docx")
        md = notes_text(env, job_id, str(env.get("request_text") or ""), got.report, prior)
        files.append(("attorney_notes", deliver.render_plain(md, out, str(notes["name"]), firm_name())))
        base["attorney_notes"] = (cur["sha256"], cur["versionId"])
    ids = {"draft": draft["file_id"], **({"attorney_notes": notes["file_id"]} if notes else {})}
    manifest = deliver.write_manifest(out, "", files)
    return [
        {**m, "file_id": ids[m["role"]], "base_sha256": base[m["role"]][0], "base_version": base[m["role"]][1]}
        for m in manifest
    ]


def _fail(d: Any, job_id: str, row: dict[str, Any], reason: str) -> None:
    """The filing did not happen: the ledger says so, by the finisher's code."""
    if row.get("state") == "held":
        d.broker.record(job_id, "failed", {"reason": reason})
    else:
        d.broker.record(job_id, "running", {})
        d.broker.record(job_id, "failed", {"reason": reason})


def file_and_record(
    d: Any,
    job_id: str,
    env: dict[str, Any],
    matter: str,
    draft: dict[str, Any],
    notes: dict[str, Any] | None,
    got: Any,
    handed: dict[str, Any],
    work: Path,
    seat: Any,
    *,
    firm_name: Callable[[], str] | None = None,
) -> dict[str, Any]:
    row = d.broker.status(job_id) or {}
    _checked(d, job_id, row)
    rev = env["revise"]
    try:
        plan = _plan(seat, matter, env, job_id, got, handed, work, draft, notes, firm_name or (lambda: _firm(d)))
    except DraftingFailed as exc:  # the notes' wording (a declared reason): the agent rewords it
        detail = str(exc).split(": ", 1)[-1][:300]
        return {"ok": True, "accepted": False, "reasons": [{"code": "notes_unclean", "edit": None, "detail": detail}]}
    try:
        proven = versions.file_versions(seat, matter, plan, work, logger.info, folder_id=str(rev["folder_id"]))
    except DraftingHold as exc:
        _fail(d, job_id, row, f"finisher_base_changed: {str(exc).split(': ', 1)[-1]}"[:480])
        return {"ok": True, "accepted": True, "filed": False, "reason": "finisher_base_changed"}
    except DraftingFailed as exc:
        _fail(d, job_id, row, f"finisher_unfiled: {str(exc).split(': ', 1)[-1]}"[:480])
        return {"ok": True, "accepted": True, "filed": False, "reason": "finisher_unfiled"}
    files = [{"name": m["name"], "size": m["bytes"], "role": m["role"]} for m in plan]
    cents = spend.recorded_cents(d.job_dir(job_id), d.LANE, int(row.get("cents") or 0))
    proof = hand_delivery.proof_request(
        d,
        job_id,
        [{"file_id": f["file_id"], "bytes": f["size"], "sha256": f["sha256"]} for f in proven],
        review="code_only",
        attempt=watch._attempt(d, job_id),
    )
    records: list[tuple[str, dict[str, Any]]] = []
    if row.get("state") == "held":
        records.append(("failed", {"reason": row.get("reason")}))
    records.append(("running", {}))
    delivered = {"cents": cents, "folder_id": str(rev["folder_id"]), "delivery": {"files": files, "cents": cents}}
    records.append(("delivered", {**delivered, "finished_by": FINISHED_BY}))
    task = d._compose_wake(job_id, "delivered", {"cents": cents, "folder_id": rev["folder_id"], "files": files})
    hand_delivery.apply(
        d,
        {
            "job_id": job_id,
            "proof_first": True,
            "proof": proof,
            "records": records,
            "state": {"state": "delivered", "reason": None, "wake": {"pending": True, "attempts": 0, "task": task}},
        },
    )
    return {"ok": True, "accepted": True, "filed": True, "files": proven, "report": got.report}


def _firm(d: Any) -> str:
    from .. import firm as drafting_firm

    return str(drafting_firm.load(d.inputs_dir).get("firm", "display_name"))


__all__ = ["ACROSS", "FINISHED_BY", "file_and_record", "notes_text"]
