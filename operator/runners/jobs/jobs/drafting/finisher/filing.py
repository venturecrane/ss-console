"""An accepted finisher revision filed on the matter and recorded as the
job's delivery (``finish.py`` decides; this writes).

THE ORDER, each the lane's own:

1. every check a hand delivery makes before it writes anything
   (``hand_delivery.check_job``, and no live twin for the same request email);
2. the attorney notes, when the job's filed draft has them: each ask of the
   request and whether a row made it, the declared ones with their reason, the
   blocks deleted by their first words, the filed notes beneath
   (``revise/notes.write``, held to the notes' wording);
3. the plan (each file's bytes, sha and base) kept in the work dir, then the
   ledger moved to ``running`` (held -> failed -> running, or failed ->
   running) BEFORE anything is filed: a hand tool that reads the ledger now
   sees a job in hand, not one free to resume;
4. the queue checked again right before the filing and right before the
   delivery is recorded: a hand resume or a requeue that appeared meanwhile
   stops the finisher, by a named code;
5. the new versions filed by the revise lane's filing (``revise/versions``):
   compare-and-stop against the base the finisher read, the intent written
   before the send, each file read back by id;
6. the proof row first, then the ledger (running -> delivered), then the
   daemon state with the lane's own DELIVER wake: the normal delivered reply,
   by the existing path, with no new wording.

A filing that did not happen moves the ledger to ``failed`` with
``finisher_base_changed`` (the file moved: the compare-and-stop) or
``finisher_unfiled`` (it did not read back), so the hourly triage shows
"finisher held". Any other fault once a version was SENT is
``finisher_error``: the version is on the matter and the delivery is not
recorded. Every one of those is resumed, never redone: the same finish called
again finds its sent intent and goes straight back here (``resume``), from
the kept plan, without the gate or the base compare (the file moved because
we moved it).
"""

from __future__ import annotations

import json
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
from .finish import ENDED_DAEMON, REPLY_KIND, Stop, queued, sent

logger = logging.getLogger("jobs.daemon")

#: What the gate checked across the brief (``accept.py``), for the notes.
ACROSS = (
    "Every part of the brief no edit named is unchanged, word for word.",
    "Every new date, figure or number is printed in your email or in a passage quoted word for word from a "
    "matter file; every new name or quotation is printed in the filed brief, your email or a matter file.",
)
#: How an ask a row served was checked: the row names the ask; code did not measure it.
EDITED = "edited (the edit names this request)"
FINISHED_BY = "operator"
PLAN = "plan.json"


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
            statuses.append({"id": str(a["i"]), "status": "met", "how": EDITED, "detail": ""})
        else:
            statuses.append({"id": str(a["i"]), "status": "not_met", "how": "reading", "detail": a.get("none") or ""})
    gone = [f"Removed the block that began: {w}" for w in report.get("deleted_first_words") or []]
    cls = str(env.get("document_class") or "")
    return notes_mod.write(
        title=TITLES.get(cls, "draft"),
        job_tail=job_id[-6:],
        requester=str(env.get("requester") or ""),
        items=items,
        revision={"statuses": statuses},
        markers=[],
        prior_notes=prior,
        across=(*ACROSS, *gone),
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


def _keep(work: Path, plan: list[dict[str, Any]], report: dict[str, Any], reason: Any) -> None:
    tmp = work / f".tmp-{PLAN}"
    tmp.write_text(json.dumps({"plan": plan, "report": report, "reason": reason}, default=str), encoding="utf-8")
    tmp.replace(work / PLAN)


def _in_hand(d: Any, job_id: str, row: dict[str, Any]) -> None:
    """The ledger to ``running`` before anything is filed (held goes by failed)."""
    if row.get("state") == "held":
        d.broker.record(job_id, "failed", {"reason": row.get("reason")})
    if row.get("state") in ("held", "failed"):
        d.broker.record(job_id, "running", {})


def _fail(d: Any, job_id: str, reason: str) -> None:
    """The filing did not happen, or did not finish: the ledger says so, by the
    finisher's code (the row is ``running``: ``_in_hand`` moved it)."""
    d.broker.record(job_id, "failed", {"reason": reason[:480]})


def _queued_stop(d: Any, job_id: str, work: Path, reason: Any) -> dict[str, Any] | None:
    """A hand resume or requeue that appeared while the finisher held the job:
    before a send the job is handed back as it was; after one, the version is
    on the matter and the delivery is not recorded (``finisher_error``)."""
    if not queued(d, job_id):
        return None
    if sent(work):
        _fail(d, job_id, "finisher_error: the job was queued to run again after its new version was filed")
    else:
        _fail(d, job_id, str(reason or "finisher_unfiled: the job was queued to run again before filing"))
    msg = f"job {job_id} was queued to run again while the finisher held it; it stopped there"
    return {"ok": False, "error": "queued_meanwhile", "message": msg}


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
    try:
        plan = _plan(seat, matter, env, job_id, got, handed, work, draft, notes, firm_name or (lambda: _firm(d)))
    except DraftingFailed as exc:  # the notes' wording (a declared reason): the agent rewords it
        detail = str(exc).split(": ", 1)[-1][:300]
        return {"ok": True, "accepted": False, "reasons": [{"code": "notes_unclean", "edit": None, "detail": detail}]}
    _keep(work, plan, got.report, row.get("reason"))
    _in_hand(d, job_id, row)
    return _file(d, job_id, env, plan, got.report, row.get("reason"), work, seat)


def resume(d: Any, job_id: str, env: dict[str, Any], work: Path, seat: Any) -> dict[str, Any]:
    """A finish whose filing already sent a version, called again: from the
    kept plan, with no gate and no base compare; the filing resumes from its
    intent (a file carrying our bytes is done, one still at the version read
    before is sent again)."""
    row = d.broker.status(job_id) or {}
    _checked(d, job_id, row)
    try:
        kept = json.loads((work / PLAN).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Stop("finisher_error", "a version was sent but the filing's plan is not readable") from exc
    _in_hand(d, job_id, row)
    return _file(d, job_id, env, kept["plan"], kept.get("report") or {}, kept.get("reason"), work, seat)


def _file(
    d: Any,
    job_id: str,
    env: dict[str, Any],
    plan: list[dict[str, Any]],
    report: dict[str, Any],
    reason: Any,
    work: Path,
    seat: Any,
) -> dict[str, Any]:
    rev = env["revise"]
    stop = _queued_stop(d, job_id, work, reason)
    if stop is not None:
        return stop
    try:
        proven = versions.file_versions(
            seat, str(_matter(env)), plan, work, logger.info, folder_id=str(rev["folder_id"])
        )
    except DraftingHold as exc:
        _fail(d, job_id, f"finisher_base_changed: {str(exc).split(': ', 1)[-1]}")
        return {"ok": True, "accepted": True, "filed": False, "reason": "finisher_base_changed"}
    except DraftingFailed as exc:
        _fail(d, job_id, f"finisher_unfiled: {str(exc).split(': ', 1)[-1]}")
        return {"ok": True, "accepted": True, "filed": False, "reason": "finisher_unfiled"}
    except Exception as exc:  # noqa: BLE001 - a version may be on the matter: the ledger must say so
        return _error(d, job_id, work, exc)
    stop = _queued_stop(d, job_id, work, reason)
    if stop is not None:
        return stop
    try:
        _record(d, job_id, plan, proven, rev)
    except Exception as exc:  # noqa: BLE001 - the version is on the matter: the ledger must say so
        return _error(d, job_id, work, exc)
    return {"ok": True, "accepted": True, "filed": True, "files": proven, "report": report}


def _matter(env: dict[str, Any]) -> str:
    return str(env.get("file_to_matter_id") or env.get("matter_id") or "")


def _error(d: Any, job_id: str, work: Path, exc: Exception) -> dict[str, Any]:
    """A fault the filing did not name. After a send the ledger says
    ``finisher_error`` (the version may be on the matter, the delivery is not
    recorded); before one, the job is handed back as ``finisher_unfiled``."""
    logger.exception("the finisher's filing for job %s failed", job_id)
    code = "finisher_error" if sent(work) else "finisher_unfiled"
    try:
        if (d.broker.status(job_id) or {}).get("state") == "running":
            _fail(d, job_id, f"{code}: the filing stopped on {type(exc).__name__}")
    except Exception:
        logger.exception("the finisher could not record %s for job %s", code, job_id)
    return {"ok": False, "error": "finisher_error", "message": type(exc).__name__}


def _record(d: Any, job_id: str, plan: list[dict[str, Any]], proven: list[dict[str, Any]], rev: dict[str, Any]) -> None:
    row = d.broker.status(job_id) or {}
    files = [{"name": m["name"], "size": m["bytes"], "role": m["role"]} for m in plan]
    cents = spend.recorded_cents(d.job_dir(job_id), d.LANE, int(row.get("cents") or 0))
    proof = hand_delivery.proof_request(
        d,
        job_id,
        [{"file_id": f["file_id"], "bytes": f["size"], "sha256": f["sha256"]} for f in proven],
        review="code_only",
        attempt=watch._attempt(d, job_id),
    )
    delivered = {"cents": cents, "folder_id": str(rev["folder_id"]), "delivery": {"files": files, "cents": cents}}
    task = d._compose_wake(job_id, "delivered", {"cents": cents, "folder_id": rev["folder_id"], "files": files})
    hand_delivery.apply(
        d,
        {
            "job_id": job_id,
            "proof_first": True,
            "proof": proof,
            "records": [("delivered", {**delivered, "finished_by": FINISHED_BY})],
            "state": {"state": "delivered", "reason": None, "wake": {"pending": True, "attempts": 0, "task": task}},
        },
    )


def _firm(d: Any) -> str:
    from .. import firm as drafting_firm

    return str(drafting_firm.load(d.inputs_dir).get("firm", "display_name"))


__all__ = ["ACROSS", "EDITED", "FINISHED_BY", "file_and_record", "notes_text", "resume"]
