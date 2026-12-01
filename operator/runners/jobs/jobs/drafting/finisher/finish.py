"""The root daemon's half of the finisher: what a drafting agent reads to finish
a held or failed drafting job (``inputs``), and the filing of its edit rows
once the gate accepts them (``finish``).

THE ACT (2026-11-30). A drafting request the lane could not finish is finished
by an agent in the ops workspace (the "finisher"). It reads the job through the
broker verb ``drafting_job_finish_inputs`` and proposes edit rows through
``drafting_job_finish``; the broker cannot read a job dir, so both reach this
module through markers (``serve.py``). The agent only proposes: the gate
(``accept.py``) decides, and on its yes this module files the new version on
the matter by the revise lane's own filing and read-back
(``revise/versions.file_versions``), records the delivery as the lane records
one (the proof first, then the ledger, then the daemon state with the lane's
own DELIVER wake), and the normal delivered reply goes out by the existing path
with no new wording. On a refusal nothing is filed and nothing is emailed: the
reasons go back to the agent.

WHICH JOBS. A job held or failed whose reason's code is SMD's to finish
(``endings.ENDINGS``: owner ``smd``, never a delivered ending): the hourly
triage's ``smd_resume``, ``smd_fix``, ``smd_hand``, ``smd_check``,
``smd_request`` and ``finisher_held`` (a test pins the two lists together).

THE BASE. The filed draft of a revise job, by file id, read now from the
matter: Smokeball serves a file's current version only, so the newest filed
version is that one (``accept.newest`` over what the seat reports). Its sha and
version are kept at ``inputs`` time; ``finish`` refuses ``base_changed`` when
the file moved since, and the filing's own compare-and-stop refuses a move
after that (``finisher_base_changed``). A draft job with no filed document has
no base yet: ``no_filed_base``.

SOURCES are the matter texts the job (and the job it revises) already pulled
(``data/extracted.jsonl``). Nothing is pulled here: a pull is paid, and a fact
found in no source still needs its quote, so missing sources fail closed.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging
from pathlib import Path
from typing import Any, Callable

from ... import hand_notify
from ...matter import pull as matter_pull
from .. import endings, outcome
from ..evidence import extract
from . import accept as gate, asks as asks_mod, edits as ed_mod

logger = logging.getLogger("jobs.daemon")

DIR = "finisher"
#: What one answer may carry of the matter's texts (a broker frame is 6 MB).
MAX_SOURCE_CHARS = 3_000_000
LEDGER_STATES = ("held", "failed")
#: The daemon states of a job that has ended (``deliver_by_smd.ENDED_DAEMON`` and a hold's own).
ENDED_DAEMON = frozenset({"failed", "held", "stopped_by_smd"})
REPLY_KIND = "drafting_job"


class Stop(Exception):
    """An answer that is not the gate's: ``{"ok": false, "error", "message"}``."""

    def __init__(self, error: str, message: str) -> None:
        super().__init__(message)
        self.error, self.message = error, message

    def answer(self) -> dict[str, Any]:
        return {"ok": False, "error": self.error, "message": self.message[:400]}


def eligible_code(code: str | None) -> bool:
    """A reason code SMD finishes: owner ``smd`` and never a delivered ending."""
    e = endings.ENDINGS.get(code or "")
    return e is not None and e.owner == "smd" and "delivered" not in e.ends


def _code(reason: Any) -> str | None:
    m = outcome.REASON.match(str(reason or ""))
    return m.group(1) if m else None


def queued(d: Any, job_id: str) -> bool:
    """The job is queued to run again (by the daemon, or a hand resume)."""
    return (d.queue / f"{job_id}.json").exists() or (d.queue / f".resume-{job_id}.json").exists()


def _row(d: Any, job_id: str, *, resuming: bool = False) -> dict[str, Any]:
    """The ledger row of a job the finisher may touch. ``resuming``: this
    finish's own filing has a sent intent (``in_flight``), so a ``running``
    row whose daemon state ended is that filing's own half-finished write."""
    row = d.broker.status(job_id)
    if row is None:
        raise Stop("no_such_job", f"there is no drafting job {job_id}")
    if row.get("state") == "delivered":
        raise Stop("already_delivered", f"job {job_id} is already delivered; nothing was filed")
    own = resuming and row.get("state") == "running" and d._daemon_state(job_id).get("state") in ENDED_DAEMON
    if row.get("state") not in LEDGER_STATES and not own:
        raise Stop("not_eligible", f"job {job_id} is {row.get('state')}; only a held or failed job is finished")
    if not own and not eligible_code(_code(row.get("reason"))):
        raise Stop("not_eligible", f"job {job_id}'s reason is not one SMD finishes ({_code(row.get('reason'))})")
    if queued(d, job_id):
        raise Stop("not_eligible", f"job {job_id} is queued to run again; finishing it too would answer it twice")
    return row


def sent(work: Path) -> bool:
    """A filing in ``work`` wrote its intent to send a new version (``revise/versions``)."""
    try:
        state = json.loads((work / "versions.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(state, dict) and any(isinstance(r, dict) and r.get("sent") for r in state.values())


def in_flight(d: Any, job_id: str) -> list[str]:
    """The keys of this job's finishes whose filing recorded a send."""
    here = d.job_dir(job_id) / DIR
    return sorted(p.name for p in here.iterdir() if p.is_dir() and sent(p)) if here.is_dir() else []


def _envelope(d: Any, job_id: str) -> dict[str, Any]:
    try:
        env = json.loads((d.job_dir(job_id) / "envelope.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Stop("no_envelope", f"job {job_id} has no readable envelope ({type(exc).__name__})") from exc
    return env if isinstance(env, dict) else {}


def _target(env: dict[str, Any], job_id: str) -> tuple[str, dict[str, Any], dict[str, Any] | None]:
    """(the matter it files on, the filed draft, the filed notes or None)."""
    rev = env.get("revise") if isinstance(env.get("revise"), dict) else None
    files = [f for f in (rev or {}).get("files") or [] if isinstance(f, dict)]
    drafts = [f for f in files if f.get("role") == "draft"]
    if rev is None or len(drafts) != 1 or not rev.get("folder_id"):
        raise Stop("no_filed_base", f"job {job_id} names no one filed draft to finish; finish it by hand")
    notes = next((f for f in files if f.get("role") == "attorney_notes"), None)
    return str(env.get("file_to_matter_id") or env.get("matter_id") or ""), drafts[0], notes


def kind_of(env: dict[str, Any]) -> str:
    cls = str(env.get("document_class") or "")
    return f"revise_{cls}" if isinstance(env.get("revise"), dict) else cls


def _download(seat: Any, matter: str, file_id: str, dest: Path) -> bytes:
    url = matter_pull.mint_one(seat, matter, file_id).get("url")
    if not url:
        raise Stop("base_unreadable", "no download could be minted for the filed draft; try again shortly")
    dest.parent.mkdir(parents=True, exist_ok=True)
    matter_pull.fetch_one(seat, url, dest, None)
    return dest.read_bytes()


def _current(seat: Any, matter: str, file_id: str, dest: Path) -> dict[str, Any]:
    """The filed draft as the matter serves it now: {versionId, sha256, saved_at, bytes}."""
    meta = seat.file_meta(matter, file_id) or {}
    blob = _download(seat, matter, file_id, dest)
    when = meta.get("dateModified") or meta.get("lastUpdated") or meta.get("modified") or ""
    return {
        "versionId": str(meta.get("versionId") or ""),
        "sha256": hashlib.sha256(blob).hexdigest(),
        "saved_at": when,
        "bytes": blob,
    }


def sources_for(d: Any, job_id: str, env: dict[str, Any]) -> tuple[dict[str, str], list[str]]:
    """(name -> text of each matter text this job and the job it revises pulled,
    the names left out over ``MAX_SOURCE_CHARS``). Named as the gate names them."""
    out: dict[str, str] = {}
    omitted: list[str] = []
    total = 0
    prior = str(((env.get("revise") or {}) if isinstance(env.get("revise"), dict) else {}).get("prior_job_id") or "")
    for jid in [job_id, *([prior] if prior else [])]:
        data = d.job_dir(jid) / "data"
        try:
            lines = (data / "extracted.jsonl").read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        rows = [r for r in (json.loads(x) for x in lines if x.strip()) if isinstance(r, dict)]
        for name, r in zip(extract.row_names(rows), rows):
            f = extract.text_file(data, r.get("text_path"))
            if name in out or f is None:
                continue
            text = f.read_text(encoding="utf-8", errors="replace")
            if total + len(text) > MAX_SOURCE_CHARS:
                omitted.append(name)
                continue
            out[name] = text
            total += len(text)
    return out, omitted


def blocks_of(blob: bytes) -> list[dict[str, Any]]:
    """The base's blocks, numbered from 1 as edit rows name them (``block:N``)."""
    import docx

    tops, paras = ed_mod.paragraphs(docx.Document(io.BytesIO(blob)))
    return [{"n": i + 1, "text": ed_mod.block_text(paras, i)} for i in range(len(tops))]


def _write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".tmp-{path.name}")
    tmp.write_text(json.dumps(data, indent=1, default=str), encoding="utf-8")
    tmp.replace(path)


def inputs(
    d: Any, job_id: str, *, seat_factory: Callable[[], Any] = hand_notify._seat_client, **_: Any
) -> dict[str, Any]:
    """What the finisher reads: the request, its asks, the base and its blocks,
    the sources. Records the base it handed out (``finish`` holds the rows to it).
    Refused while a finish of this job has sent a version and not ended: only
    that finish, called again with the same edits, completes it (``finish``)."""
    _row(d, job_id)
    flying = in_flight(d, job_id)
    if flying:
        msg = f"job {job_id} has a filing in flight; call drafting_job_finish again with the same edits to finish it"
        raise Stop("filing_in_flight", msg)
    env = _envelope(d, job_id)
    matter, draft, _notes = _target(env, job_id)
    here = d.job_dir(job_id) / DIR
    cur = _current(seat_factory(), matter, str(draft["file_id"]), here / "base.docx")
    base = gate.newest([{k: v for k, v in cur.items() if k != "bytes"}])
    _write(here / "inputs.json", {"file_id": draft["file_id"], "matter": matter, **base})
    sources, omitted = sources_for(d, job_id, env)
    request = str(env.get("request_text") or "")
    return {
        "ok": True,
        "job_id": job_id,
        "kind": kind_of(env),
        "request_text": request,
        "asks": asks_mod.listed(asks_mod.split(request)),
        "base": {"name": str(draft.get("name") or "draft.docx"), "docx_b64": base64.b64encode(cur["bytes"]).decode()},
        "blocks": blocks_of(cur["bytes"]),
        "sources": [{"file": k, "text": v} for k, v in sources.items()],
        "sources_omitted": omitted,
    }


# ---- finish -----------------------------------------------------------------------------
def key_of(job_id: str, edits: Any) -> str:
    """The marker key, computed on both sides (the broker cannot read the base)."""
    blob = json.dumps(edits, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(f"{job_id}\n{blob}".encode("utf-8")).hexdigest()[:32]


def handed_sha(d: Any, job_id: str) -> str:
    """The sha256 of the base ``inputs`` handed out, or "" when none was."""
    try:
        got = json.loads((d.job_dir(job_id) / DIR / "inputs.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return str(got.get("sha256") or "") if isinstance(got, dict) else ""


def work_key(job_id: str, edits: Any, base_sha: str) -> str:
    """One finish: the job, the rows and the base they were written against.
    Its work dir (the filing's intent) and its kept answer are under this key,
    so the same rows against a newer base are a new finish."""
    return hashlib.sha256(f"{key_of(job_id, edits)}\n{base_sha}".encode("utf-8")).hexdigest()[:32]


def refused(reasons: list[dict[str, Any]]) -> dict[str, Any]:
    return {"ok": True, "accepted": False, "reasons": reasons}


def finish(
    d: Any,
    job_id: str,
    edits: Any,
    *,
    seat_factory: Callable[[], Any] = hand_notify._seat_client,
    firm_name: Callable[[], str] | None = None,
) -> dict[str, Any]:
    """Accepted and filed, refused with reasons, or a ``Stop``. Answers once per
    (job, edits, base): ``serve`` keeps the answer and gives it again on a repeat.

    A finish whose filing already sent a version (``sent``: the intent in its
    work dir) is never gated or compared again: the file moved because WE moved
    it. It goes straight to the filing, which resumes from that intent."""
    here = d.job_dir(job_id) / DIR
    work = here / work_key(job_id, edits, handed_sha(d, job_id))
    if sent(work):
        _row(d, job_id, resuming=True)
        from . import filing

        return filing.resume(d, job_id, _envelope(d, job_id), work, seat_factory())
    _row(d, job_id)
    env = _envelope(d, job_id)
    matter, draft, notes = _target(env, job_id)
    try:
        handed = json.loads((here / "inputs.json").read_text(encoding="utf-8"))
        base = (here / "base.docx").read_bytes()
    except (OSError, ValueError) as exc:
        raise Stop("inputs_first", "read the job with drafting_job_finish_inputs first") from exc
    if hashlib.sha256(base).hexdigest() != handed.get("sha256"):
        raise Stop("inputs_first", "the base read at inputs time is not on disk as read; read the inputs again")
    seat = seat_factory()
    now = _current(seat, matter, str(draft["file_id"]), work / "readback" / "now.docx")
    versions = [{k: v for k, v in x.items() if k != "bytes"} for x in (now, handed)]
    if not gate.still_newest(str(handed["sha256"]), versions) or now["sha256"] != handed["sha256"]:
        detail = "the filed draft was saved again after the finisher read it; read the inputs again"
        return refused([{"code": "base_changed", "edit": None, "detail": detail}])
    sources, _omitted = sources_for(d, job_id, env)
    request = str(env.get("request_text") or "")
    got = gate.accept(base, request, edits, sources, notes_file=notes is not None)
    if isinstance(got, gate.Refused):
        return refused([r.as_dict() for r in got.reasons])
    from . import filing

    return filing.file_and_record(d, job_id, env, matter, draft, notes, got, handed, work, seat, firm_name=firm_name)


__all__ = [
    "Stop",
    "blocks_of",
    "eligible_code",
    "finish",
    "handed_sha",
    "in_flight",
    "inputs",
    "key_of",
    "kind_of",
    "queued",
    "refused",
    "sent",
    "sources_for",
    "work_key",
]
