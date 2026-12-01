"""The root daemon's half of the finisher: what a drafting agent reads to finish
a revision the revise lane stopped (``inputs``), and the hand-back of its edit
rows to the lane once the gate and the reader accept them (``finish``).

THE ACT (2026-12-01, step A of the handoff plan). A revision of a filed draft
the lane could not finish is finished by an agent in the ops workspace (the
"finisher"). It reads the job through the broker verb
``drafting_job_finish_inputs`` and proposes edit rows through
``drafting_job_finish``; the broker cannot read a job dir, so both reach this
module through markers (``serve.py``). The agent only proposes: the gate
(``accept.py``) and the reader decide, and on their yes ``handback.py``
writes the accepted edits as the lane's own ``revise-edit`` artifact and asks
the lane to run the job again. The finisher files nothing and sends nothing:
the lane renders, writes the attorney notes, files and replies, as for any
revision it finishes alone. On a refusal nothing is written: the reasons go
back to the agent.

WHICH JOBS. A revision held or failed whose reason's code is SMD's to finish
(``endings.ENDINGS``: owner ``smd``, never a delivered ending), not queued,
whose lane read the filed draft and made its checklist (else ``no_checklist``),
whose own filing never sent a version (else ``may_have_been_sent``), that is
no form set (``form_set``), and that was never handed back before. A job
handed back answers its kept ``handed_back`` answer to every later inputs and
finish, whatever the rows and whatever its ledger says now (the lane running
it, delivered, held again): ``handback.kept``, before any of these checks, so
an ops settle or a re-ask never mails SMD about a job the lane has. One whose
hand-back record cannot be read is refused ``handed_back``.

THE CAUTIONS. The gate's code-computed cautions (``cautions.py``: values
changed and where else they appear, words that may be names found nowhere,
shortened quotations and what they leave out) are kept with the hand-back and
listed in the lane's attorney notes.

THE BASE. The filed draft of a revise job, by file id, read now from the
matter, and its attorney notes beside it: Smokeball serves a file's current
version only, so the newest filed version is that one (``accept.newest`` over
what the seat reports). Their bytes, sha and version are kept at ``inputs``
time; ``finish`` refuses ``base_changed`` when the draft moved since, and the
hand-back pins the lane's base to them, so the lane's own compare-and-stop
holds when the firm saves a file after it.

THE READER. After the gate accepts and before anything is written, a second
model reads the base, the revision and the email (``reader.py``, hold-only):
its refusal goes back to the agent like any refusal; a reader that fails holds
(``reader_failed``, nothing written).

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
from typing import Any, Callable, Mapping

from ... import hand_notify
from ...matter import pull as matter_pull
from .. import endings, outcome
from ..evidence import extract
from . import accept as gate, asks as asks_mod, cautions as cautions_mod, edits as ed_mod, handback

logger = logging.getLogger("jobs.daemon")

DIR = "finisher"
#: What one answer may carry of the matter's texts (a broker frame is 6 MB).
MAX_SOURCE_CHARS = 3_000_000
LEDGER_STATES = ("held", "failed")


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


def _row(d: Any, job_id: str) -> dict[str, Any]:
    """The ledger row of a job the finisher may touch: held or failed by a
    reason SMD finishes, never handed back before, no version of its own
    possibly on the matter, and not queued."""
    row = d.broker.status(job_id)
    if row is None:
        raise Stop("no_such_job", f"there is no drafting job {job_id}")
    if row.get("state") == "delivered":
        raise Stop("already_delivered", f"job {job_id} is already delivered; nothing was filed")
    if row.get("state") not in LEDGER_STATES:
        raise Stop("not_eligible", f"job {job_id} is {row.get('state')}; only a held or failed job is finished")
    rec = handback.record(d, job_id)
    if rec is not None and handback.taken(d, job_id, rec):
        msg = f"job {job_id} was handed back to the Operator once already; it is never taken again"
        raise Stop("handed_back", msg)
    if handback.may_have_been_sent(d.job_dir(job_id) / "data"):
        msg = (
            f"job {job_id}'s own filing sent a version that was never confirmed (or its record cannot be read); "
            "a version may be on the matter. Read the thread and the matter first; do not resend"
        )
        raise Stop("may_have_been_sent", msg)
    if not eligible_code(_code(row.get("reason"))):
        raise Stop("not_eligible", f"job {job_id}'s reason is not one SMD finishes ({_code(row.get('reason'))})")
    if queued(d, job_id):
        raise Stop("not_eligible", f"job {job_id} is queued to run again; finishing it too would answer it twice")
    return row


def check(d: Any, job_id: str) -> dict[str, Any]:
    """The envelope of a job the finisher may take, read from the job dir alone
    (no matter call, no model): ``_row``, then a revision of one filed draft
    with its notes, whose lane made its checklist, that is no form set."""
    _row(d, job_id)
    env = _envelope(d, job_id)
    _target(env, job_id)
    if not handback.has_checklist(d.job_dir(job_id) / "data"):
        msg = f"job {job_id} stopped before its checklist was made; there is no revision here to finish"
        raise Stop("no_checklist", msg)
    if form_set(d, job_id, env):
        raise Stop("form_set", f"job {job_id} revises a form set, revised from its saved values; finish it by hand")
    return env


class _Saved:
    """What ``forms.revise_hook.record_for`` reads of a run: its data dir and the filed draft's entry."""

    def __init__(self, data: Path, env: dict[str, Any]) -> None:
        self.data = data
        rev = env.get("revise") if isinstance(env.get("revise"), dict) else {}
        self._files = [f for f in rev.get("files") or [] if isinstance(f, dict)]

    def _file_entry(self, role: str) -> dict[str, Any] | None:
        return next((f for f in self._files if f.get("role") == role), None)


def form_set(d: Any, job_id: str, env: dict[str, Any]) -> bool:
    """The revision is a form set the Operator drafted (the lane revises it from
    its saved values, ``forms/revise_hook.py``). Decided when the job is taken;
    the lane's resumed run fails closed when it reads otherwise."""
    from ..forms import revise_hook

    return revise_hook.record_for(_Saved(d.job_dir(job_id) / "data", env)) is not None


def _envelope(d: Any, job_id: str) -> dict[str, Any]:
    try:
        env = json.loads((d.job_dir(job_id) / "envelope.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Stop("no_envelope", f"job {job_id} has no readable envelope ({type(exc).__name__})") from exc
    return env if isinstance(env, dict) else {}


def _target(env: dict[str, Any], job_id: str) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """(the matter it files on, the filed draft, the filed notes)."""
    rev = env.get("revise") if isinstance(env.get("revise"), dict) else None
    files = [f for f in (rev or {}).get("files") or [] if isinstance(f, dict)]
    drafts = [f for f in files if f.get("role") == "draft"]
    if rev is None or len(drafts) != 1 or not rev.get("folder_id"):
        raise Stop("no_filed_base", f"job {job_id} names no one filed draft to finish; finish it by hand")
    notes = next((f for f in files if f.get("role") == "attorney_notes"), None)
    if notes is None:
        msg = (
            f"job {job_id}'s filed draft has no attorney notes file, where each change would be listed for the "
            "attorney; finish it by hand"
        )
        raise Stop("no_notes_file", msg)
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
    the sources. Records the base it handed out, the filed notes beside it and
    the form-set decision (``finish`` holds the rows to them; the hand-back
    pins the lane's base to them). A job already handed back answers its kept
    ``handed_back`` answer instead, whatever its ledger says now."""
    got = handback.kept(d, job_id)
    if got is not None:
        return got
    env = check(d, job_id)
    matter, draft, notes = _target(env, job_id)
    here = d.job_dir(job_id) / DIR
    seat = seat_factory()
    cur = _current(seat, matter, str(draft["file_id"]), here / "base.docx")
    base = gate.newest([{k: v for k, v in cur.items() if k != "bytes"}])
    note = _current(seat, matter, str(notes["file_id"]), here / "notes.docx")
    kept = {k: v for k, v in note.items() if k != "bytes"}
    _write(
        here / "inputs.json",
        {"file_id": draft["file_id"], "matter": matter, **base, "notes": kept, "form_set": form_set(d, job_id, env)},
    )
    sources, omitted = sources_for(d, job_id, env)
    request = str(env.get("request_text") or "")
    return {
        "ok": True,
        "job_id": job_id,
        "kind": kind_of(env),
        "request_text": request,
        "asks": asks_mod.listed_lines(request),
        "base": {"name": str(draft.get("name") or "draft.docx"), "docx_b64": base64.b64encode(cur["bytes"]).decode()},
        "blocks": blocks_of(cur["bytes"]),
        "sources": [{"file": k, "text": v} for k, v in sources.items()],
        "sources_omitted": omitted,
    }


# ---- finish -----------------------------------------------------------------------------
def submitted(edits: Any, asks: Any = None) -> Any:
    """What the agent submitted, as one value: the rows alone (an old wrapper),
    or the asks it quoted beside them."""
    return edits if asks is None else {"asks": asks, "rows": edits}


def key_of(job_id: str, edits: Any, asks: Any = None) -> str:
    """The marker key, computed on both sides (the broker cannot read the base)."""
    blob = json.dumps(submitted(edits, asks), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(f"{job_id}\n{blob}".encode("utf-8")).hexdigest()[:32]


def handed_sha(d: Any, job_id: str) -> str:
    """The sha256 of the base ``inputs`` handed out, or "" when none was."""
    try:
        got = json.loads((d.job_dir(job_id) / DIR / "inputs.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return str(got.get("sha256") or "") if isinstance(got, dict) else ""


def work_key(job_id: str, edits: Any, base_sha: str, asks: Any = None) -> str:
    """One finish: the job, the submission and the base it was written against.
    Its work dir and kept answer are under this key, so the same rows against a
    newer base are a new finish."""
    return hashlib.sha256(f"{key_of(job_id, edits, asks)}\n{base_sha}".encode("utf-8")).hexdigest()[:32]


def refused(reasons: list[dict[str, Any]]) -> dict[str, Any]:
    return {"ok": True, "accepted": False, "reasons": reasons}


def reader_ask(d: Any, job_id: str) -> Callable[[str, str, str, int], str]:
    """The reader's model call (``revise.edit.Ask``): the firm's review model,
    through the paid doorway, recorded on the job's own usage ledger, so the
    delivered row's cents include it (``spend.recorded_cents``)."""
    from ...ledger import Ledger
    from ...llm import Doorway
    from ...paid import LEDGER_NAME
    from .. import firm as firm_mod, review

    model = review.model_for(firm_mod.load(d.inputs_dir))
    data = d.job_dir(job_id) / "data"
    data.mkdir(parents=True, exist_ok=True)
    door = Doorway(ledger=Ledger(data / LEDGER_NAME), log=logger.info)

    def ask(stage: str, system: str, user: str, max_tokens: int) -> str:
        msgs = [{"role": "user", "content": user}]
        return door.call(stage, model=model, system=system, messages=msgs, max_tokens=max_tokens).text

    return ask


#: The reader's code for a reading that did not happen: a hold, not a round.
READER_UNREAD = "reader_unread"


_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def request_days(job_id: str, now: Any = None) -> list[Any]:
    """The days a revision note may name though the email's text does not: the
    day the job was made (its ULID's time; the request arrived then), in UTC and
    Pacific, and today's. The envelope carries no email date."""
    import datetime as dt
    from zoneinfo import ZoneInfo

    out = []
    now = now or dt.datetime.now(dt.timezone.utc)
    stamps = [now]
    try:
        ms = 0
        for c in str(job_id)[:10].upper():
            ms = ms * 32 + _CROCKFORD.index(c)
        stamps.append(dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc))
    except ValueError:
        pass
    for t in stamps:
        out += [t.date(), t.astimezone(ZoneInfo("America/Los_Angeles")).date()]
    return sorted(set(out))


def read_check(base: bytes, got: Any, request: str, sources: dict[str, str], *, ask: Any) -> list[Any]:
    """The hold-only reader (``reader.check``): its refusal reasons, or []. A
    tree without the reader fails closed (``reader_unread``): nothing files unread."""
    try:
        from .reader import check
    except ImportError:
        return [ed_mod.Reason("reader_unread", None, "the reader is not installed on this seat; nothing was filed")]
    return list(check(base, got, request, sources, ask=ask))


def finish(
    d: Any,
    job_id: str,
    edits: Any,
    *,
    asks: Any = None,
    seat_factory: Callable[[], Any] = hand_notify._seat_client,
    firm_name: Callable[[], str] | None = None,
    ask_factory: Callable[[Any, str], Any] | None = None,
) -> dict[str, Any]:
    """Accepted and handed back, refused with reasons, or a ``Stop``. Answers
    once per (job, submission, base): ``serve`` keeps the answer and gives it
    again on a repeat. A job already handed back answers its kept answer, any
    rows, whatever its ledger says now. ``firm_name`` is unused (the lane
    writes the notes)."""
    got_back = handback.kept(d, job_id)
    if got_back is not None:
        return got_back
    here = d.job_dir(job_id) / DIR
    key = work_key(job_id, edits, handed_sha(d, job_id), asks)
    env = check(d, job_id)
    matter, draft, notes = _target(env, job_id)
    try:
        handed = json.loads((here / "inputs.json").read_text(encoding="utf-8"))
        base = (here / "base.docx").read_bytes()
        notes_blob = (here / "notes.docx").read_bytes()
    except (OSError, ValueError) as exc:
        raise Stop("inputs_first", "read the job with drafting_job_finish_inputs first") from exc
    if (
        hashlib.sha256(base).hexdigest() != handed.get("sha256")
        or hashlib.sha256(notes_blob).hexdigest() != (handed.get("notes") or {}).get("sha256")
        or handed.get("form_set") is not False
    ):
        raise Stop("inputs_first", "the base read at inputs time is not on disk as read; read the inputs again")
    seat = seat_factory()
    work = here / key
    now = _current(seat, matter, str(draft["file_id"]), work / "readback" / "now.docx")
    versions: list[Mapping[str, Any]] = [{k: v for k, v in x.items() if k != "bytes"} for x in (now, handed)]
    if not gate.still_newest(str(handed["sha256"]), versions) or now["sha256"] != handed["sha256"]:
        detail = "the filed draft was saved again after the finisher read it; read the inputs again"
        return refused([{"code": "base_changed", "edit": None, "detail": detail}])
    sources, _omitted = sources_for(d, job_id, env)
    request = str(env.get("request_text") or "")
    got = gate.accept(base, request, edits, sources, asks=asks, notes_file=True, dates=request_days(job_id))
    if isinstance(got, gate.Refused):
        return refused([r.as_dict() for r in got.reasons])
    try:
        why = read_check(base, got, request, sources, ask=(ask_factory or reader_ask)(d, job_id))
    except Exception as exc:
        logger.exception("the finisher's reader for job %s failed", job_id)
        raise Stop("reader_failed", f"the reader did not finish ({type(exc).__name__}); nothing was written") from None
    unread = [r for r in why if r.code == READER_UNREAD]
    if unread:  # the reading itself failed: held, never a round for the agent to talk past
        raise Stop(
            "reader_failed", f"the reader did not read the revision ({unread[0].detail[:200]}); nothing was written"
        )
    if why:
        return refused([r.as_dict() for r in why])
    answer = {"ok": True, "accepted": True, "outcome": HANDED_BACK, "job_id": job_id}
    delivered = str(draft.get("sha256") or "")
    try:
        return _handed(
            lambda: handback.apply(
                d,
                job_id,
                key=key,
                revised_docx=got.docx_bytes,
                handed=handed,
                delivered_sha=delivered,
                answer=answer,
                cautions=cautions_mod.sections(got.report),
            )
        )
    except handback.NotMade as exc:  # the lane's own code checks: an asked change the edits did not make
        return refused([{"code": "not_made", "edit": None, "detail": d_[:400]} for d_ in exc.items])


#: The answer's outcome when the edits were handed back to the lane (the ops wrapper reads it).
HANDED_BACK = "handed_back"


def _handed(fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    try:
        return fn()
    except handback.Busy as exc:
        raise Stop("queued_meanwhile", f"{exc}; nothing was handed back") from None


__all__ = [
    "HANDED_BACK",
    "Stop",
    "blocks_of",
    "check",
    "eligible_code",
    "finish",
    "form_set",
    "handed_sha",
    "inputs",
    "key_of",
    "kind_of",
    "queued",
    "read_check",
    "reader_ask",
    "refused",
    "sources_for",
    "submitted",
    "work_key",
]
