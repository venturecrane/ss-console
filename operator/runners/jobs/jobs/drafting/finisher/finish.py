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
``smd_request`` and ``finisher_unfiled`` (a test pins the two lists together).

THE BASE. The filed draft of a revise job, by file id, read now from the
matter: Smokeball serves a file's current version only, so the newest filed
version is that one (``accept.newest`` over what the seat reports). Its sha and
version are kept at ``inputs`` time; ``finish`` refuses ``base_changed`` when
the file moved since, and the filing's own compare-and-stop refuses a move
after that (``finisher_unfiled``: nothing was sent). A draft job with no filed
document has no base yet: ``no_filed_base``.

THE FLIGHT. Once the gate and the reader accept, the filing keeps one record,
``finisher/flight.json`` (``flight.py``), and every path that could act on the
job reads it: here a flight refuses ``filing_in_flight``. Only
``flight.advance`` (the daemon's scan, or the root verb
``drafting_job_finish_resume``) finishes it, from the record alone.

THE NOTES. Every finished job files attorney notes beside the draft: they are
where the attorney sees each line of his email, each value changed and each
paragraph added or removed (``notes.py``). A job whose filed draft has no
notes file is refused ``no_notes_file``.

THE ASKS AND THE PULL. Before the agent reads anything, ``inputs`` reads the
firm (``firm_unread``), runs the lane's preflight on the base (``lane.py``:
``lane_unread``, ``rules_unread``, ``rule_uncoded``) and fixes the email's
asks as the revise lane reads them (``asks.read``: the lane's saved reading
of this job, else ``revise/instructions.read`` on the firm's audit model, its
cost on the job's usage ledger: ``ask_unread``, ``ask_names_no_response``,
``ask_outside_responses``). Any of these is a ``Stop``: the
pull fails with its code and no agent session starts. The list is
frozen in ``finisher/inputs.json``, tied to the base's sha and to the
email's own text: a later email added to the thread is read again, never
reused. ``finish`` reads the frozen list; a submission carrying asks of its
own, or a ``none`` row, is ``edit_malformed``.

THE LANE'S CHECKS. After the gate accepts and before the reader, the revision
passes the checks the revise lane's own delivery of the same kind passes
(``lane.py``): the preflight again at $0 (the rules can change), the request
match against the frozen asks, the change's proof, the format and the firm's
rules. A refusal goes back to the agent like any refusal; a revision
no round can make deliverable is held, nothing filed. A kind whose lane
checks are not wired there is held ``no_lane_checks`` before the agent reads
anything: it is never finished, and SMD finishes it by hand as before.

THE READER. After the gate and the lane's checks accept and before anything is filed, a second
model reads the base, the revision and the email (``reader.py``, hold-only):
its refusal goes back to the agent like any refusal; a reader that fails holds
(``reader_failed``, nothing filed).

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
from typing import Any, Callable, Mapping, Sequence

from ... import hand_notify
from ...matter import pull as matter_pull
from .. import endings, outcome
from ..evidence import extract
from . import accept as gate, asks as asks_mod, edits as ed_mod, flight, lane

logger = logging.getLogger("jobs.daemon")

DIR = "finisher"
#: What one answer may carry of the matter's texts (a broker frame is 6 MB).
MAX_SOURCE_CHARS = 3_000_000
LEDGER_STATES = ("held", "failed")
#: The daemon states of a job that has ended (``deliver_by_smd.ENDED_DAEMON`` and a hold's own).
ENDED_DAEMON = flight.ENDED_DAEMON
REPLY_KIND = "drafting_job"


class Stop(Exception):
    """An answer that is not the gate's: ``{"ok": false, "error", "message"}``."""

    def __init__(self, error: str, message: str) -> None:
        super().__init__(message)
        self.error, self.message = error, message

    def answer(self) -> dict[str, Any]:
        return {"ok": False, "error": self.error, "message": self.message[:400]}


def eligible_code(code: str | None) -> bool:
    """A reason code SMD finishes: owner ``smd`` and never a delivered ending,
    and never ``finisher_partial`` (a version is already on the matter: only
    ``drafting_job_finish_resume`` finishes it)."""
    e = endings.ENDINGS.get(code or "")
    return e is not None and e.owner == "smd" and "delivered" not in e.ends and code != flight.PARTIAL


def _code(reason: Any) -> str | None:
    m = outcome.REASON.match(str(reason or ""))
    return m.group(1) if m else None


def queued(d: Any, job_id: str) -> bool:
    """The job is queued to run again (by the daemon, or a hand resume)."""
    return (d.queue / f"{job_id}.json").exists() or (d.queue / f".resume-{job_id}.json").exists()


def _row(d: Any, job_id: str) -> dict[str, Any]:
    """The ledger row of a job the finisher may touch: held or failed by a
    reason SMD finishes, not queued, and no filing in flight (``flight.py``)."""
    row = d.broker.status(job_id)
    if row is None:
        raise Stop("no_such_job", f"there is no drafting job {job_id}")
    fl = flight.read(d, job_id)
    if fl is not None:
        msg = (
            f"job {job_id} has a filing in flight ({fl['phase']}); drafting_job_finish_resume finishes it. "
            "Never run the finisher or the lane on it again"
        )
        raise Stop("filing_in_flight", msg)
    if row.get("state") == "delivered":
        raise Stop("already_delivered", f"job {job_id} is already delivered; nothing was filed")
    if row.get("state") not in LEDGER_STATES:
        raise Stop("not_eligible", f"job {job_id} is {row.get('state')}; only a held or failed job is finished")
    if not eligible_code(_code(row.get("reason"))):
        raise Stop("not_eligible", f"job {job_id}'s reason is not one SMD finishes ({_code(row.get('reason'))})")
    if queued(d, job_id):
        raise Stop("not_eligible", f"job {job_id} is queued to run again; finishing it too would answer it twice")
    return row


def in_flight(d: Any, job_id: str) -> bool:
    """A filing of this job is in flight (``flight.py``)."""
    return flight.read(d, job_id) is not None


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


def _kept(here: Path) -> dict[str, Any]:
    try:
        got = json.loads((here / "inputs.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _firm(d: Any) -> Any:
    from .. import firm as firm_mod

    try:
        return firm_mod.load(d.inputs_dir)
    except Exception as exc:  # noqa: BLE001 - any unreadable firm holds: nothing files unchecked
        raise lane.Held("firm_unread", f"the firm's drafting inputs do not read ({type(exc).__name__})") from None


def lane_job(d: Any, job_id: str, env: dict[str, Any], asks: Sequence[asks_mod.Ask] = ()) -> lane.Job:
    """The lane's view of the job: its class and set type, the firm, its
    frozen rules, the email's own words and the asks code froze."""
    draft = next((f for f in (env.get("revise") or {}).get("files") or [] if f.get("role") == "draft"), {})
    return lane.Job(
        cls=str(env.get("document_class") or ""),
        set_type=str(draft.get("set_type") or "") or None,
        firm=_firm(d),
        data=d.job_dir(job_id) / "data",
        request=asks_mod.own_text(str(env.get("request_text") or "")),
        asks=tuple(asks),
    )


def preflight(d: Any, job_id: str, env: dict[str, Any], base: bytes) -> lane.Pre:
    """``lane.preflight`` on the base, for the job as the lane reads it ($0)."""
    return lane.preflight(base, lane_job(d, job_id, env), d.job_dir(job_id) / DIR / "lane")


def _asks_for(
    d: Any, job_id: str, request: str, sha: str, pre: Any, read_factory: Callable[[Any, str], Any]
) -> list[asks_mod.Ask]:
    """The asks frozen for this base and this email, else the revise lane's
    reading of the email (its saved one, else read now on the audit model,
    paid, on the job's ledger); ``asks.Hold`` when code will not hand them out.
    ``read_factory`` gives the firm's book and the model (``reading_for``);
    making it calls no model."""
    got = asks_mod.frozen(_kept(d.job_dir(job_id) / DIR).get("asks"), sha, request)
    if got is not None:
        return got
    try:
        reading = read_factory(d, job_id)
    except (lane.Held, asks_mod.Hold):
        raise
    except Exception as exc:  # noqa: BLE001 - a pull never fails without a code
        raise asks_mod.Hold(asks_mod.UNREAD, f"the email could not be read ({type(exc).__name__})") from None
    data = d.job_dir(job_id) / "data"
    return asks_mod.read(data, request, asks_mod.docs_of(data, pre), reading)


def reading_for(d: Any, job_id: str) -> asks_mod.Reading:
    """What the revise lane reads the email with: the firm's phrase book and
    the firm's audit model (``book_run.values``), on the job's ledger."""
    from ..rulebook import book as book_mod

    return asks_mod.Reading(book_mod.load(_firm(d)), audit_ask(d, job_id))


def inputs(
    d: Any,
    job_id: str,
    *,
    seat_factory: Callable[[], Any] = hand_notify._seat_client,
    read_factory: Callable[[Any, str], Any] | None = None,
    preflight_fn: Callable[..., Any] | None = None,
    **_: Any,
) -> dict[str, Any]:
    """What the finisher reads: the request, the asks code fixed, the base and
    its blocks, the sources. Records the base it handed out and the frozen
    asks (``finish`` holds the rows to both). A preflight hold or asks code
    will not hand out is a ``Stop`` before any session (module docstring).
    Refused while a filing of this job is in flight (``flight.py``)."""
    _row(d, job_id)
    env = _envelope(d, job_id)
    matter, draft, _notes = _target(env, job_id)
    _lane_kind(env, job_id)
    here = d.job_dir(job_id) / DIR
    cur = _current(seat_factory(), matter, str(draft["file_id"]), here / "base.docx")
    base = gate.newest([{k: v for k, v in cur.items() if k != "bytes"}])
    request = str(env.get("request_text") or "")
    try:
        pre = (preflight_fn or preflight)(d, job_id, env, cur["bytes"])
        asks = _asks_for(d, job_id, request, str(base["sha256"]), pre, read_factory or reading_for)
    except (lane.Held, asks_mod.Hold) as exc:
        raise Stop(exc.code, f"{exc.why}; nothing was handed out") from None
    kept = asks_mod.tied(asks, str(base["sha256"]), request)
    _write(here / "inputs.json", {"file_id": draft["file_id"], "matter": matter, **base, "asks": kept})
    sources, omitted = sources_for(d, job_id, env)
    return {
        "ok": True,
        "job_id": job_id,
        "kind": kind_of(env),
        "request_text": request,
        "asks": [{"i": a.i, "quote": a.quote, "numbers": list(a.numbers)} for a in asks],
        "base": {"name": str(draft.get("name") or "draft.docx"), "docx_b64": base64.b64encode(cur["bytes"]).decode()},
        "blocks": blocks_of(cur["bytes"]),
        "sources": [{"file": k, "text": v} for k, v in sources.items()],
        "sources_omitted": omitted,
    }


def _lane_kind(env: dict[str, Any], job_id: str) -> None:
    """Only a kind whose lane checks ``lane.py`` runs is ever finished."""
    kind = kind_of(env)
    if not lane.supported(kind):
        msg = (
            f"job {job_id} is a {kind or 'job of no kind'}; the finisher files only a kind whose delivery checks it "
            "runs; finish it by hand"
        )
        raise Stop("no_lane_checks", msg)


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
    newer base are a new finish. Recovery never needs it: the flight names its
    own work dir."""
    return hashlib.sha256(f"{key_of(job_id, edits, asks)}\n{base_sha}".encode("utf-8")).hexdigest()[:32]


def refused(reasons: list[dict[str, Any]]) -> dict[str, Any]:
    return {"ok": True, "accepted": False, "reasons": reasons}


def reader_ask(d: Any, job_id: str) -> Callable[[str, str, str, int], str]:
    """The reader's model call (``revise.edit.Ask``): the firm's review model,
    through the paid doorway, recorded on the job's own usage ledger, so the
    delivered row's cents include it (``spend.recorded_cents``)."""
    from .. import firm as firm_mod, review

    return _paid_ask(d, job_id, review.model_for(firm_mod.load(d.inputs_dir)))


def audit_ask(d: Any, job_id: str) -> Callable[[str, str, str, int], str]:
    """The lane's rules reader's model call: the firm's audit model (as
    ``set_run._values`` asks it), on the same paid doorway and ledger."""
    from .. import firm as firm_mod

    return _paid_ask(d, job_id, firm_mod.load(d.inputs_dir).model("audit"))


def _paid_ask(d: Any, job_id: str, model: str) -> Callable[[str, str, str, int], str]:
    from ...ledger import Ledger
    from ...llm import Doorway
    from ...paid import LEDGER_NAME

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


def frozen_asks(d: Any, job_id: str, env: dict[str, Any], sha: str) -> list[asks_mod.Ask]:
    """The asks ``inputs`` froze for this base and the email as it stands;
    ``Stop(inputs_first)`` when there are none (a later email re-reads)."""
    got = asks_mod.frozen(_kept(d.job_dir(job_id) / DIR).get("asks"), sha, str(env.get("request_text") or ""))
    if got is None:
        raise Stop(
            "inputs_first", "the email's asks were not fixed for this base and this email; read the inputs again"
        )
    return got


def lane_check(
    d: Any,
    job_id: str,
    env: dict[str, Any],
    base: bytes,
    got: Any,
    *,
    ask_factory: Callable[[Any, str], Any] = audit_ask,
) -> list[Any]:
    """The revise lane's own checks on the accepted revision: the preflight
    again ($0: the rules can change), then ``lane.check`` against the frozen
    asks; its refusals, or ``lane.Held``. ``ask_factory`` makes the rules
    reader's paid call (``audit_ask``)."""
    asks = frozen_asks(d, job_id, env, hashlib.sha256(base).hexdigest())
    job = lane_job(d, job_id, env, asks)
    pre = lane.preflight(base, job, d.job_dir(job_id) / DIR / "lane")
    return lane.check(pre, got.docx_bytes, job, ask_factory(d, job_id))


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
    lane_check_fn: Callable[..., list[Any]] | None = None,
) -> dict[str, Any]:
    """Accepted and filed, refused with reasons, or a ``Stop``. ``asks`` is
    the wire's old field: any value is refused ``edit_malformed`` (code froze
    the asks at ``inputs``). Answers once per
    (job, submission, base): ``serve`` keeps the answer and gives it again on a
    repeat. A filing in flight is never redone here: ``_row`` refuses it, and
    ``flight.advance`` finishes it from its own record."""
    here = d.job_dir(job_id) / DIR
    work = here / work_key(job_id, edits, handed_sha(d, job_id), asks)
    _row(d, job_id)
    env = _envelope(d, job_id)
    matter, draft, notes = _target(env, job_id)
    _lane_kind(env, job_id)
    try:
        handed = json.loads((here / "inputs.json").read_text(encoding="utf-8"))
        base = (here / "base.docx").read_bytes()
    except (OSError, ValueError) as exc:
        raise Stop("inputs_first", "read the job with drafting_job_finish_inputs first") from exc
    if hashlib.sha256(base).hexdigest() != handed.get("sha256"):
        raise Stop("inputs_first", "the base read at inputs time is not on disk as read; read the inputs again")
    if asks is not None:  # the agent's own asks: an old-shape submission
        detail = "submit the rows alone: the asks are the email's, fixed by code at pull time"
        return refused([{"code": "edit_malformed", "edit": None, "detail": detail}])
    frozen = frozen_asks(d, job_id, env, str(handed["sha256"]))
    seat = seat_factory()
    now = _current(seat, matter, str(draft["file_id"]), work / "readback" / "now.docx")
    versions: list[Mapping[str, Any]] = [{k: v for k, v in x.items() if k != "bytes"} for x in (now, handed)]
    if not gate.still_newest(str(handed["sha256"]), versions) or now["sha256"] != handed["sha256"]:
        detail = "the filed draft was saved again after the finisher read it; read the inputs again"
        return refused([{"code": "base_changed", "edit": None, "detail": detail}])
    sources, _omitted = sources_for(d, job_id, env)
    request = str(env.get("request_text") or "")
    got = gate.accept(base, request, edits, sources, asks=frozen, dates=request_days(job_id))
    if isinstance(got, gate.Refused):
        return refused([r.as_dict() for r in got.reasons])
    try:
        lane_why = (lane_check_fn or lane_check)(d, job_id, env, base, got)
    except lane.Held as exc:
        raise Stop(exc.code, f"{exc.why}; nothing was filed") from None
    if lane_why:
        return refused([r.as_dict() for r in lane_why])
    try:
        why = read_check(base, got, request, sources, ask=(ask_factory or reader_ask)(d, job_id))
    except Exception as exc:
        logger.exception("the finisher's reader for job %s failed", job_id)
        raise Stop("reader_failed", f"the reader did not finish ({type(exc).__name__}); nothing was filed") from None
    unread = [r for r in why if r.code == READER_UNREAD]
    if unread:  # the reading itself failed: held, never a round for the agent to talk past
        raise Stop(
            "reader_failed", f"the reader did not read the revision ({unread[0].detail[:200]}); nothing was filed"
        )
    if why:
        return refused([r.as_dict() for r in why])
    from . import filing

    return filing.file_and_record(d, job_id, env, matter, draft, notes, got, handed, work, seat, firm_name=firm_name)


__all__ = [
    "Stop",
    "audit_ask",
    "blocks_of",
    "eligible_code",
    "finish",
    "frozen_asks",
    "handed_sha",
    "in_flight",
    "inputs",
    "key_of",
    "kind_of",
    "lane_check",
    "lane_job",
    "preflight",
    "queued",
    "read_check",
    "reader_ask",
    "refused",
    "sources_for",
    "submitted",
    "work_key",
]
