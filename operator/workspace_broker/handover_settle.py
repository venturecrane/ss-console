"""What the firm's workspace settles on a hand-over row besides its result (2026-12-15).

The laptop process answered a firm request in its own words, settled which matter it was on when the
Operator had not, and ended quietly when someone had already answered. The workspace now does the same
through the seat, each in one place here:

* the reply's words (:func:`reply_text`): the workspace's own ``message``, recorded as the row's reply text and
  sent by the broker's ``job_note_send`` exactly as recorded, the sign-off added
  (``delivered_matter.stored``). Code refuses only an empty message and one that carries a full Social Security
  number. With no ``message`` the reply is code's fixed sentence, as before (``handover_reply.compose``). An
  answer files nothing and needs no matter;
* the matter (:func:`set_matter`, verb ``handover_matter``): the workspace sets the matter on a row that has
  none. Root's ``jobs.handover_seat`` resolves the number through the seat's own connector first and refuses
  an id that is not that number's, so the broker is only ever handed the connector's own pair. Until the row is
  staged the workspace may replace a matter it set or one the seat inferred (``smd_owed.INFERRED``); a matter a
  job or intake settled, or a number the row already named, is never replaced;
* the quiet ending (:data:`QUIET`, a ``handover_deliver`` form): nothing filed, nothing sent. The workspace names
  the message that answered (``answered_by``); the seat confirms only the fact, that the Operator's mailbox sent
  it in this row's conversation after the row's own request email and it is not a reply stamped could-not or
  looking-into (``answered_since.sent_in_thread``). Whether it answers is the workspace's judgment;
* the other quiet ending (``nothing_asked``, the same verb): the email asked for nothing (a thank-you), so nothing
  is filed or sent and nobody is paged. The workspace judges the words; the seat checks the facts
  (nothing_asked.py) and the row's ``closed_why`` is ``handover_nothing_asked``;
* the clock (:func:`claim`): the first claim moves the deadline, to :data:`handover.REQUEST_DEADLINE` from
  then, so a long job is not ended at the unclaimed row's three hours; each later read keeps it at least
  :data:`handover.DEADLINE` away, and a row already past its deadline is never revived.

* the papers (``attach``): papers of the matter's file that the one reply carries, made ready and spooled by root's
  ``jobs.handover_attach``. Before the row closes, :func:`vet` holds them to what the send itself will hold them to
  (``msgraph_reply_files``) and the person who asked, as the mailbox names them, to ``matter_file_delivery``; the
  reply's last line naming them is code's (:func:`read_reply`). :func:`supports` leaves ``attach`` out of a row's
  answer when that person may not be sent papers, or a later email was added to the row;

* ``direct_upload``: this seat's connector files in two halves (``begin_add_file`` / ``begin_add_file_version``,
  then ``end_upload``, ``smokeball_connector/uploads.py``), so a workspace may PUT bytes it holds to the URL the
  seat minted, for a file too large to go through the seat.

:data:`SUPPORTS` is on every ``handover_row`` answer, so a workspace asks the seat before it relies on any of
these, and an older seat (no such key) is waited for.

Ids and codes only in every audit row (Law 15).
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from typing import Any, Callable

from . import answered_since, attachment_intake, handover, handover_reply, msgraph_reply_files, nothing_asked
from .audit_ledger import _iso_utc
from .broker_context import BrokerContext
from .note_identifiers import _SSN_RE
from .recipient_policy import authored_policy

#: The quiet ending's form: the thread was already answered, so nothing is filed or sent.
QUIET = "already_answered"
#: Every form that files and sends nothing.
QUIETS = (QUIET, nothing_asked.FORM)
#: What this seat takes from the workspace beyond the fixed sentences (read from ``handover_row``'s answer).
SUPPORTS = ("message", "handover_matter", QUIET, "sent", "direct_upload", nothing_asked.FORM, "attach")
#: Who set a row's matter, kept in its envelope beside the matter (``smd_owed.SET_BY``): the workspace's and the
#: seat's inferred one may be replaced.
WORKSPACE = "workspace"
VERBS: tuple[str, ...] = ("handover_matter",)
_SHA = re.compile(r"^[0-9a-f]{64}$")


def kept_reply(words: str, attach: list[dict[str, str]]) -> tuple[str, str]:
    """A delivery's reply as its row keeps it: (``text``, ``attach_json``). One that carries papers keeps its words with
    them and leaves ``text`` empty: a seat gone back to code that knows no papers then has no wording to send
    (``job_notes`` answers ``refused``), never a reply without the papers it speaks of."""
    return ("", json.dumps({"words": words, "papers": attach}, sort_keys=True)) if attach else (words, "[]")


def read_reply(text: Any, attach_json: Any) -> dict[str, Any]:
    """:func:`kept_reply` read back: the reply's whole ``text`` before the sign-off, and its papers (``attach``). The
    line naming the papers is written here, from the papers themselves: never claimed when none goes."""
    kept = json.loads(attach_json or "[]")
    if not kept:
        return {"text": text or "", "attach": []}
    names = ", ".join(p["name"] for p in kept["papers"])
    return {"text": f"{kept['words']}\n\nAttached: {names}", "attach": kept["papers"]}


def reply_text(form: str, proven: list[dict[str, Any]], answer: Any, message: Any, carries: bool = False) -> str:
    """The reply's words before the sign-off, or "" for a quiet ending. Raises ``Refused``. ``carries``: whether it
    carries papers, which :func:`read_reply` names."""
    from .handover_return import Refused

    if form in QUIETS:
        if proven or carries or message is not None:
            raise Refused("unworded", "a quiet ending files and says nothing")
        return ""
    if form != "answer" and not proven:
        raise Refused("nothing_filed", "a document delivery files at least one document")
    if message is None:
        try:
            return handover_reply.compose(form, proven, answer if isinstance(answer, list) else [])
        except handover_reply.Unworded as exc:
            raise Refused("unworded", str(exc)) from exc
    if form not in handover_reply.FORMS or (form == "answer" and proven):
        raise Refused("unworded", "an answer files nothing; a document reply names its form")
    text = message.strip() if isinstance(message, str) else ""
    if not text:
        raise Refused("empty_message", "the message has no words")
    if _SSN_RE.search(text):
        raise Refused("message_has_ssn", "the message carries a full Social Security number")
    return text


def row_answer(ops: Any, row: dict[str, Any]) -> dict[str, Any]:
    """One open row as the workspace reads it, with what this seat does for it."""
    return {"ok": True, "row": row, "supports": supports(ops, row)}


def supports(ops: Any, row: dict[str, Any]) -> list[str]:
    """:data:`SUPPORTS` for one row: without ``attach`` when the person who asked may not be sent papers, or when a
    later email was added to the row (``job_intake.ALSO``): papers go to the first asker alone, and the later email
    may be another person's. A mailbox that could not be read says nothing of them: the delivery looks again before
    anything is sent."""
    try:
        may = not row["envelope"].get("also") and _may_receive(ops, row["request_ref"])
    except Exception:  # noqa: BLE001 - could not look is never "may not"
        may = True
    return [s for s in SUPPORTS if may or s != "attach"]


def _may_receive(ops: Any, request_ref: str) -> bool:
    """Whether the sender of the row's request email, read from the mailbox as the reply reads them, may be sent the
    matter's papers."""
    from .reply_binding import request_email

    sender = str((request_email(ops, request_ref) or {}).get("sender") or "")
    path = ops._customer_path
    return msgraph_reply_files.may_receive(path, authored_policy(path), sender)


def stage(db_path: str, owed_id: str, tasks: Any = None) -> dict[str, Any]:
    """The open row marked staged for SMD's check, once, its deadline moved to the staged one. ``tasks``: the ids of the
    tasks the result was planned from. Raises Refused: ``new_task``, looked at under the write itself, when the row
    holds another, asked for since; the work is planned again with it."""
    from .handover_return import Refused, _connect, _envelope, read_open

    row = read_open(db_path, owed_id)
    if row["staged_at"]:
        return {"ok": True, "staged": False, "staged_at": row["staged_at"], "deadline_at": row["deadline_at"]}
    now = handover.stamp(datetime.now(timezone.utc))
    due = handover.stamp(datetime.now(timezone.utc) + handover.STAGED_DEADLINE)
    planned = set(tasks) if isinstance(tasks, list) else set()  # none: a caller that keeps no plan of tasks
    conn = _connect(db_path)
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            kept = conn.execute("SELECT envelope_json FROM smd_owed WHERE id = ?", (row["id"],)).fetchone()
            held = _envelope(kept["envelope_json"]).get(handover.TASKS) or []
            if planned and any(t["id"] not in planned for t in held):
                raise Refused("new_task", "the row holds a task the result was not planned from; read the row again")
            conn.execute(
                "UPDATE smd_owed SET staged_at = ?, deadline_at = ? WHERE id = ? AND staged_at = '' "
                "AND closed_at IS NULL AND taker = ?",
                (now, due, row["id"], handover.TAKER_WORKSPACE),
            )
    finally:
        conn.close()
    return {"ok": True, "staged": True, "staged_at": now, "deadline_at": due}


def files(raw: Any) -> list[dict[str, Any]]:
    """The delivery's documents as the row keeps them, each with the task it was made for."""
    from .handover_return import Refused

    out = []
    for f in raw if isinstance(raw, list) else []:
        if not isinstance(f, dict) or not str(f.get("file_id") or "").strip():
            raise Refused("unproven_filing", "every filed document carries the file id it was read back under")
        size = f.get("bytes")
        if not isinstance(size, int) or isinstance(size, bool) or size <= 0 or not _SHA.match(str(f.get("sha256"))):
            raise Refused("unproven_filing", "every filed document carries its read-back size and sha256")
        out.append(
            {
                "file_id": str(f["file_id"]),
                "name": str(f.get("name") or ""),
                "bytes": size,
                "sha256": str(f["sha256"]),
                **{k: str(f[k]) for k in ("revises", "task") if f.get(k)},
            }
        )
    return out


def papers(raw: Any) -> list[dict[str, str]]:
    """The delivery's ``attach`` as the row keeps it, each ``{file_id, name, handle, sha256}`` and the task it is for."""
    from .handover_return import Refused

    out = []
    for item in raw or []:
        kept = {k: item.get(k) for k in ("file_id", "name", "handle", "sha256")} if isinstance(item, dict) else {}
        if not kept or not all(isinstance(v, str) and v for v in kept.values()):
            raise Refused("bad_attach", "each paper carries its file id, name, handle and sha256")
        out.append({**kept, **({"task": str(item["task"])} if item.get("task") else {})})
    return out


def reply_files(kind: str, row: Any) -> dict[str, Any]:
    """What a bound reply carries beside its words: the papers of a handed request's own row, to the person who asked
    alone; {} for every other reply."""
    kept = (row or {}).get("attach") if kind == "handover_job" else None
    return {"attachments": attachments(kept), "asker_only": True} if kept else {}


def hashes(attached: list[dict[str, str]]) -> dict[str, str]:
    """The sha256 of every paper sent, for the send's audit rows; {} for words alone."""
    return {"attachment_sha256": ",".join(a["sha256"] for a in attached)} if attached else {}


def papers_refused(exc: Exception, posted: bool) -> bool:
    """Whether a reply carrying papers will never go, however often it is asked for: the papers were refused (one that
    changed, expired from the spool, or did not read back), or the mail system refused the send (a 4xx, but for its
    "too many requests")."""
    if isinstance(exc, msgraph_reply_files.FilesRefused) or str(exc).startswith("attachment refused"):
        return True
    status = getattr(exc, "status", None)
    return posted and isinstance(status, int) and 400 <= status < 500 and status != 429


def attachments(kept: list[dict[str, str]]) -> list[dict[str, str]]:
    """The row's papers as the reply verb takes them."""
    pdf = msgraph_reply_files.PDF_CONTENT_TYPE
    return [{"name": a["name"], "content_type": pdf, "handle": a["handle"], "sha256": a["sha256"]} for a in kept]


def vet(ops: Any, row: Any, attach: list[dict[str, str]]) -> None:
    """The papers and the person who asked, held to what the send will hold them to, before the open ``row`` closes:
    a set the send would refuse never leaves a closed row with no reply. Raises ``Refused``."""
    from .handover_return import Refused

    if not attach or row is None or row["closed_at"] is not None:
        return
    if ops is None:
        raise Refused("no_mailbox", "no mailbox to send the papers from")
    try:
        msgraph_reply_files.vet(
            ops._customer_path, attachment_intake.default_spool_dir(), {"attachments": attachments(attach)}
        )
    except msgraph_reply_files.FilesRefused as exc:
        raise Refused("attach_refused", str(exc)) from exc
    try:
        may = _may_receive(ops, row["request_ref"])
    except Exception as exc:  # could not look is never "may": refused, nothing closed
        raise Refused("mailbox_unread", "the request email could not be read") from exc
    if not may:
        raise Refused("asker_may_not_receive", "the person who asked may not be sent the matter's papers")


def discard(raw: Any) -> None:
    """The papers' spooled copies dropped: no reply will take them. Never raises."""
    for item in raw if isinstance(raw, list) else []:
        if isinstance(item, dict):
            attachment_intake.discard(attachment_intake.default_spool_dir(), item.get("handle"))


def or_discard(raw: Any, deliver: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """``deliver``'s answer; the papers spooled for it are dropped whenever it did not close the row with them, so
    asking again never fills the broker's spool."""
    out: dict[str, Any] = {}
    try:
        out = deliver()
        return out
    finally:
        if not out.get("delivered"):
            discard(raw)


def closed_why(form: str) -> str:
    """The row's ``closed_why`` for a delivery in ``form``."""
    return f"handover_{form}" if form in QUIETS else "handover_delivered"


def quiet_ok(conn: sqlite3.Connection, row: Any, form: str, ops: Any, answered_by: Any) -> None:
    """The quiet ending is accepted for the open ``row``, or ``Refused``: ``unworded`` without the answering
    message's id, ``not_answered`` when that message is not one the Operator's mailbox sent in the row's
    conversation after its request email, or is stamped could-not or looking-into; ``mailbox_unread`` when the
    thread could not be read (nothing is closed). ``nothing_asked``: its own facts and codes (nothing_asked.py). Any
    other form, or a row missing or closed, passes."""
    from .handover_return import Refused

    if form not in QUIETS or row is None or row["closed_at"] is not None:
        return
    if form == nothing_asked.FORM:
        return _nothing_asked_ok(row, ops)
    if not (isinstance(answered_by, str) and answered_by.strip()):
        raise Refused("unworded", "the quiet ending names the message that answered (answered_by)")
    if ops is None:
        raise Refused("no_mailbox", "no mailbox to read the thread from")
    try:
        sent = answered_since.sent_in_thread(conn, row, ops, answered_by.strip())
    except Exception as exc:  # could not look is never "answered": refused, nothing closed
        raise Refused("mailbox_unread", "the request's thread could not be read") from exc
    if not sent:
        raise Refused(
            "not_answered", "that message is not the Operator's reply in this thread after the request: do the work"
        )


def _nothing_asked_ok(row: Any, ops: Any) -> None:
    from .handover_return import Refused

    if ops is None:
        raise Refused("no_mailbox", "no mailbox to read the email from")
    try:
        why = nothing_asked.refusal(row, ops)
    except Exception as exc:  # could not look is never "nothing asked": refused, nothing closed
        raise Refused("mailbox_unread", "the email or its thread could not be read") from exc
    if why:
        raise Refused(why, "the email does not close as nothing asked")


def claim(db_path: str, owed_id: str) -> None:
    """The workspace's first read is its claim: the thread it works from ends at this moment, and the deadline
    moves to :data:`handover.REQUEST_DEADLINE` from now. Every read after it is the work still going, whatever its kind
    (the agents' tool reads the row at every command, asking after a run that takes hours included): the deadline is
    never nearer than :data:`handover.DEADLINE` from the last. One already passed is never moved."""
    from . import smd_owed

    now = datetime.now(timezone.utc)
    first, later = (handover.stamp(now + d) for d in (handover.REQUEST_DEADLINE, handover.DEADLINE))
    conn = smd_owed._connect(db_path)
    try:
        with conn:
            conn.execute(
                "UPDATE smd_owed SET claimed_at = CASE claimed_at WHEN '' THEN ? ELSE claimed_at END, "
                "deadline_at = CASE WHEN deadline_at > ? "
                "THEN MAX(deadline_at, CASE claimed_at WHEN '' THEN ? ELSE ? END) ELSE deadline_at END WHERE id = ?",
                (_iso_utc(), handover.stamp(now), first, later, owed_id),
            )
    finally:
        conn.close()


def _takers(tasks: list[dict[str, Any]], number: str, task: str) -> tuple[set[str], bool]:
    """The ids of the tasks beside the first that take the matter ``number``, and whether one waits for that very number
    (a matter looked up for it corrects no other). A task the workspace set moves again; one the ask named never does.
    ``task``: that one alone."""
    from . import smd_owed

    asked = not task and any(not t["matter_id"] and t.get("matter_number") == number for t in tasks[1:])
    ids = set()
    for t in tasks[1:]:
        moves = t.get(smd_owed.SET_BY) == WORKSPACE and not asked
        if task in ("", t["id"]) and (moves if t["matter_id"] else t.get("matter_number", number) == number):
            ids.add(t["id"])
    return ids, asked


def _row_settled(
    row: sqlite3.Row, env: dict[str, Any], current: str, pair: tuple[Any, str], task: str
) -> tuple[set[str], bool] | None:
    """``(ids, settled)``: the tasks that take the matter ``pair`` and whether the row's own stays, or None when all it
    is for is on it already. Raises ``Refused`` ``unknown_task`` and ``operator_matter``."""
    from . import smd_owed
    from .handover_return import Refused

    (matter_id, number), tasks = pair, handover.tasks_of(env)
    held = {t["id"]: t["matter_id"] for t in tasks}
    if task and task not in held:
        raise Refused("unknown_task", "the request holds no task with that id")
    ids, asked = _takers(tasks, number, task)
    if task not in ("", tasks[0]["id"]):
        current, settled = held[task] or "", True
    elif env.get(smd_owed.SET_BY) in (WORKSPACE, smd_owed.INFERRED):
        return ids, bool(current) and asked
    else:
        # A job's, intake's or the person's matter, by id or only by the number it named, is never replaced.
        named = " ".join(str(row["matter_number"] or "").split())
        settled = bool(current) or bool(named and named != number)
    if settled and not ids:
        if current == matter_id:
            return None
        raise Refused("operator_matter", "another matter was settled here, by the Operator or by the ask itself")
    return ids, settled


def set_matter(db_path: str, owed_id: str, matter_id: Any, number: Any, task: str = "") -> dict[str, Any]:
    """The workspace's matter on the open row, by the connector's own id and number. Raises ``Refused``:
    ``bad_matter`` (not an id and a number), ``staged`` (the result is already staged),
    ``operator_matter`` (the row already has a matter the Operator set, and it is another). A task that joined with no
    matter of its own takes this one, unless it names another number: on a settled row, that alone is set. One that named
    no number keeps the workspace's stamp, and moves with the workspace's next matter; one the seat's checks named never
    does. A matter a waiting task asked for by its number is for that task: it corrects no other.

    ``task``: that one alone is set or corrected (``unknown_task`` when the row holds no such), and the row with it only
    when it is the first, the row's own ask."""
    from . import smd_owed
    from .handover_return import Refused, _envelope, _matter_id, read_open

    try:
        fields = smd_owed.matter_fields({"id": matter_id, "number": " ".join(str(number or "").split())})
    except ValueError as exc:
        raise Refused("bad_matter", str(exc)) from exc
    row = read_open(db_path, owed_id)
    if row["staged_at"]:
        raise Refused("staged", "the row's result is staged; its matter is settled")
    env = _envelope(row["envelope_json"])
    current = _matter_id(db_path, env)
    by, number = env.get(smd_owed.SET_BY), fields["matter_number"]
    if (moves := _row_settled(row, env, current, (matter_id, number), task)) is None:
        return {"ok": True, "set": False, "matter_id": matter_id}
    ids, settled = moves
    # The workspace's stamp on a row that named no matter at all, or whose matter was the seat's guess (now
    # confirmed, so it is read and filed on); a number a job, intake or the person named stays settled.
    stamp = WORKSPACE if by in (WORKSPACE, smd_owed.INFERRED) or not (current or row["matter_number"].strip()) else by
    conn = smd_owed._connect(db_path)
    try:
        # Re-read inside the write: a seat note or an added email landing since the read above stays.
        conn.execute("BEGIN IMMEDIATE")
        now = conn.execute("SELECT envelope_json FROM smd_owed WHERE id = ?", (row["id"],)).fetchone()
        was, env = env, _envelope(now["envelope_json"]) if now is not None else {}
        same = now is not None and all(env.get(k) == was.get(k) for k in (smd_owed.SET_BY, "matter"))
        for n, t in enumerate(env.get(handover.TASKS) or []):
            if t["id"] in ids or (n == 0 and not settled):  # the first is the row's own ask: it is on the row's matter
                if "matter_number" not in t:
                    t[smd_owed.SET_BY] = WORKSPACE
                t.update(matter_id=matter_id, matter_number=number)
        if same and not settled:
            env.update(fields["envelope"])
            env.pop(smd_owed.SET_BY, None)
            if stamp:
                env[smd_owed.SET_BY] = stamp
        done = conn.execute(
            "UPDATE smd_owed SET envelope_json = ?, matter_number = ? WHERE id = ? AND closed_at IS NULL "
            "AND taker = ? AND staged_at = '' AND ?",
            (
                json.dumps(env, sort_keys=True),
                row["matter_number"] if settled else number,
                row["id"],
                handover.TAKER_WORKSPACE,
                same,
            ),
        ).rowcount
        conn.commit()
    except sqlite3.Error:
        conn.rollback()
        raise
    finally:
        conn.close()
    if done != 1:
        raise Refused("not_the_workspaces", "the row changed while its matter was set")
    return {"ok": True, "set": True, "matter_id": matter_id}


def verb(broker: BrokerContext, action: str, request: dict[str, Any], _pid: int, _uid: int | None) -> dict[str, Any]:
    """``handover_matter`` (root only): ``{owed_id, id, number[, task]}``, the pair root's ``jobs.handover_seat`` read
    from the seat's connector."""
    from .handover_return import _answer, _db, _owed_id

    if action != "handover_matter":
        raise ValueError(f"unknown hand-over verb {action}")
    db = _db(broker)
    pair = request.get("id"), request.get("number") or ""
    return _answer(lambda: set_matter(db, _owed_id(request.get("owed_id")), *pair, str(request.get("task") or "")))


__all__ = [
    "QUIET", "QUIETS", "SUPPORTS", "VERBS", "attachments", "claim", "discard", "files", "hashes", "or_discard",
    "papers", "papers_refused", "quiet_ok", "reply_files", "reply_text", "row_answer", "set_matter", "stage", "supports", "verb", "vet",
]  # fmt: skip
