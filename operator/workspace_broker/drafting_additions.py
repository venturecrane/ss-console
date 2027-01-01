"""``drafting_task_add_to_request``: the broker's half of a requester adding to a
drafting task that is still running (2026-11-05, A&P; the runner's half and the
reasons for the split are in ``runners/tasks/tasks/request_additions.py``).

Everything the broker can check it checks here, before anything is written: the
task, the sender against the task's requester, the email's thread against the
task's request email, and the task's state. Then it asks the root daemon, the only
process that can see how far the task has got, and waits for the answer. The
result, not the model, decides what the requester is told.

THE WORDS. The overlay's tool reads them, and the email's thread, from the
seat's request index for the turn's verified email (the broker's uid cannot read
that file), so no model types them; this verb is gateway-or-root, as submit is.

WAITING. The tool's turn waits while the daemon answers, which takes about a
second while a task runs. When it does not answer in time the marker is taken
back, so nothing can land after the requester was told it did not; a marker the
daemon had already taken gets a short while longer.

ABOUT FILED DOCUMENTS (``about_filed``, 2026-11-24). An email in the thread of
documents already filed on the matter (a delivered task of the same class, or a
failed one SMD filed by hand) that comments on them reaches every draft of that
class still running on the matter too: the attorney's "the interrogatories need
follow-up questions" is about the kind of set, not only the five he was reading.
The overlay sends it after its submit (``underway_task_id``) or when this verb
answers ``filed_in_thread``. Then the task's own thread and requester are not
required; instead the email's thread must hold a filed task of the target's class
on the target's matter that the sender asked for (``filed_task``).

WORDS THE DOOR REFUSED WAIT FOR THE TASK (2026-12-02). A running task reads its
request once, early (a change task about 30 seconds in); words that arrive after
that are kept as a WAITING change of this task (``drafting_waiting``) and run as
its revision when it delivers, so they are made, not only named in the reply.
The answer then carries ``queued_task_id`` and the overlay says the revise
acknowledgment. When the change cannot be kept (a task filed to another
matter, whose filing target the row does not hold, or words that do not make a
request) it is work SMD owes, recorded in the same step with its envelope
(``owe_left``, ``smd_owed.owe_drafting``), and the answer says whether it was
(``smd_told``): the firm is never told to ask for the change again, by this
answer or by the delivery reply. An audit row never holds the words.

WORDS THE DOOR REFUSED, BEFORE: kept on the task's row (``additions_not_covered`` in
the delivery report, the same place the markers live), so the delivery reply
names them and a revision in the same thread can carry them. An audit row never
holds them.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any, Callable

from records_contract import both_names

from . import drafting_new_ask, drafting_waiting
from .drafting_ledger import MAX_REQUEST_TEXT, DraftingLedger, EnvelopeError, validate_envelope

#: What a request email can hold in one go (the index keeps about 4,000).
MAX_WORDS = 6_000
#: How long the tool's turn waits for the daemon, and past that for an answer
#: when the daemon had already picked the marker up.
WAIT_SECONDS = 20.0
LATE_SECONDS = 5.0
POLL_SECONDS = 0.1
AUDIT_TYPE = "DRAFTING_TASK_REQUEST_ADDED"
#: The file names ``request_additions.py`` reads and writes (the runner's
#: package is not on the broker's path; a test pins the two together).
MARKER_PREFIX = ".add-"
ANSWER_PREFIX = ".added-"
IN_FLIGHT = ("submitted", "running")


def _key(ref: str) -> str:
    return hashlib.sha256(ref.strip().encode("utf-8")).hexdigest()[:32]


def _bare(ref: str) -> str:
    return str(ref).strip().strip("<>").lower()


def ask_runner(queue: Path, task_id: str, key: str, marker: dict[str, Any], wait: float) -> dict[str, Any] | None:
    """Drop the marker and wait for the daemon's answer; None when it gave none."""
    queue.mkdir(parents=True, exist_ok=True)
    path = queue / f"{MARKER_PREFIX}{task_id}-{key}.json"
    reply = queue / f"{ANSWER_PREFIX}{task_id}-{key}.json"
    reply.unlink(missing_ok=True)
    tmp = queue / f".tmp-{path.name}"
    tmp.write_text(json.dumps(both_names.stored(marker)), encoding="utf-8")
    tmp.chmod(0o640)
    tmp.replace(path)

    def await_reply(seconds: float) -> dict[str, Any] | None:
        end = time.monotonic() + seconds
        while True:
            try:
                out = json.loads(reply.read_text(encoding="utf-8"))
            except (FileNotFoundError, ValueError):
                out = None
            if isinstance(out, dict):
                reply.unlink(missing_ok=True)
                return out
            if time.monotonic() >= end:
                return None
            time.sleep(POLL_SECONDS)

    got = await_reply(wait)
    if got is not None:
        return got
    try:
        path.unlink()
    except FileNotFoundError:  # the daemon has it: its answer is on the way
        return await_reply(LATE_SECONDS)
    return None


def note_addition(
    db: DraftingLedger, task_id: str, *, key: str, digest: str, at: str, by: str, words: str | None
) -> None:
    """On the task's row: the envelope digest the daemon reports after writing the
    words, and, when the door refused them, the words for the delivery reply.
    Once per email."""
    conn = db._connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute("SELECT delivery_json FROM drafting_tasks WHERE id=?", (task_id,)).fetchone()
        if cur is None:
            conn.rollback()
            return
        delivery = json.loads(cur["delivery_json"]) if cur["delivery_json"] else {}
        kept = list(delivery.get("additions_not_covered") or [])
        if words and all(a.get("key") != key for a in kept):
            delivery["additions_not_covered"] = [*kept, {"key": key, "at": at, "by": by, "words": words}]
        conn.execute(
            "UPDATE drafting_tasks SET envelope_digest=COALESCE(NULLIF(?, ''), envelope_digest), "
            "delivery_json=CASE WHEN ? THEN ? ELSE delivery_json END WHERE id=?",
            (digest, bool(delivery), json.dumps(both_names.stored(delivery), sort_keys=True), task_id),
        )
        conn.commit()
    finally:
        conn.close()


#: A filed task of a class on a matter: delivered, or failed and filed by SMD's hand.
_FILED_SQL = (
    "SELECT id, request_ref, requester FROM drafting_tasks WHERE matter_id=? AND document_class=? AND id != ? "
    "AND state IN ('delivered','failed') ORDER BY created_at DESC LIMIT 50"
)


def filed_task(db: DraftingLedger, row: dict[str, Any], thread: set[str], by: str = "") -> str:
    """The id of a filed task (delivered, or failed: SMD's hand) of ``row``'s class
    on its matter whose request email is in ``thread``, asked for by ``by`` when
    given; "" when none."""
    conn = db._connect()
    try:
        found = conn.execute(_FILED_SQL, (row["matter_id"], row["document_class"], row["id"])).fetchall()
    finally:
        conn.close()
    for r in found:
        if _bare(r["request_ref"]) in thread and (not by or str(r["requester"]).strip().lower() == by):
            return str(r["id"])
    return ""


def _whose(
    db: DraftingLedger, row: dict[str, Any], ref: str, by: str, thread: set[str], about: bool, words: str
) -> str:
    """The refusal of an email that may not reach this task, or "". ``about``: the
    email is about documents already filed, and reaches a draft of their kind on
    the matter when its thread holds one the sender asked for."""
    if not about and by != str(row["requester"]).strip().lower():
        return "not_requester"
    if _bare(ref) == _bare(row["request_ref"]):
        return "same_email"
    if not ref or _bare(ref) not in thread:
        return "other_thread"
    if not about:
        return "" if _bare(row["request_ref"]) in thread else "other_thread"
    filed = filed_task(db, row, thread, by)
    if not filed:
        return "other_thread"
    # An email asking for NEW documents is a task of its own, never words for a
    # draft already running (``drafting_new_ask``, 2026-11-24).
    return "new_ask" if drafting_new_ask.asks_new(words, [db.read(filed) or {}]) else ""


#: What code decides about an email to a draft, three ways (review 2026-12-02;
#: the firm writes in its own words, so no word list decides whether it asked):
#: ``ASK`` names a response or a series, submitted by code; ``THANKS`` is only a
#: short thank-you, which nothing follows; ``OTHER`` is everything else, which
#: takes the path it always did (the model decides; a running draft keeps it or
#: owes it to SMD), never a drop.
ASK, THANKS, OTHER = "ask", "thanks", "other"
_NAMES_RESPONSE = re.compile(
    r"(?i)\b(?:nos?\.?|#|rogs?|rfps?|rfas?|responses?|requests?|interrogator(?:y|ies)|series)\s*\d+"
    r"|\b\d{1,3}\.(?:x|\*)(?!\w)|\b\d{1,3}\s+series\b"
)
#: Words that make the number after them the matter's ("Matter No. 2024-11").
_LABEL = re.compile(r"(?i)\b(?:matter|case|file|claim|policy|docket)\b[^.\n]{0,6}$")
_TRAILING_ID = re.compile(r"[-/]\d")
#: The only parts (between . ! , ; - and new lines, in any order) a thank-you is made of.
_THANKS_PART = re.compile(
    r"(?i)(?:ok(?:ay)?|great|perfect|wonderful|excellent|awesome|good|cool|all good|will do|got it|received"
    r"|(?:many )?thanks?(?: you)?(?: (?:so|very) much)?(?: again)?|much appreciated|(?:i )?appreciate (?:it|that)"
    r"|(?:(?:the|this|that|it|they|these|all|everything) )?(?:is|are|looks?|seems?|sounds?) "
    r"(?:good|great|fine|perfect|ok(?:ay)?)(?: to me)?(?: now)?|(?:this is|that'?s) (?:great|perfect|fine))"
)
_PARTS = re.compile(r"[.!,;:\n]+|\s[-–—]+\s")
#: A thank-you is short: a longer email says something more.
THANKS_WORDS = 12


def _parts(text: str) -> list[str]:
    return [" ".join(p.split()) for p in _PARTS.split(text) if p.strip()]


def _response_named(words: str) -> list[tuple[int, int]]:
    """Where ``words`` names a response or series, never a matter's number."""
    out = []
    for m in _NAMES_RESPONSE.finditer(words):
        if _LABEL.search(words[max(0, m.start() - 30) : m.start()]) or _TRAILING_ID.match(words, m.end()):
            continue
        out.append(m.span())
    return out


def email_kind(words: str) -> str:
    """``ASK``, ``THANKS`` or ``OTHER`` for an email's own words (above). A
    response named with nothing but praise beside it ("Response 3 looks good,
    thanks") is no ask: it is the model's, never code's."""
    named = _response_named(words)
    if named:
        rest = words
        for s, e in reversed(named):
            rest = rest[:s] + " " + rest[e:]
        if any(not _THANKS_PART.fullmatch(p) for p in _parts(rest)):
            return ASK
        return OTHER
    parts = _parts(words)
    plain = "?" not in words and not re.search(r"\d", words) and len(words.split()) <= THANKS_WORDS
    if plain and parts and all(_THANKS_PART.fullmatch(p) for p in parts):
        return THANKS
    return OTHER


def keep_waiting(
    db: DraftingLedger,
    row: dict[str, Any],
    ref: str,
    by: str,
    words: str,
    keep: Callable[[dict[str, Any], str], str] | None = None,
) -> str:
    """Keep words the running task can no longer take as a change waiting for
    it (``drafting_waiting``): its id, or "" when the change cannot be kept.
    ``keep(envelope, job_id)`` keeps it and releases it at once when that task
    has already ended (``drafting_waiting.keep``)."""
    if row.get("file_to_matter_id") not in (None, "", row["matter_id"]):
        return ""  # filed to another matter: the row does not hold that matter's number
    try:
        env = validate_envelope(
            {
                "matter": {"id": row["matter_id"], "number": row["matter_number"]},
                "file_to": None,
                "requested_by": by,
                "request_ref": ref,
                "request_text": words,
                "document_class": row["document_class"],
            }
        )
    except EnvelopeError:
        return ""
    if keep is not None:
        return keep(env, str(row["id"]))
    return drafting_waiting.add(db, env, str(row["id"]))[0]


def _left_envelope(row: dict[str, Any], ref: str, by: str, words: str) -> dict[str, Any]:
    """A change that could not be kept waiting, as SMD's owed item carries it."""
    return {
        "matter": {"id": row["matter_id"], "number": row["matter_number"]},
        "document_class": row["document_class"],
        "requested_by": by,
        "request_ref": ref,
        "request_text": words,
        "after_task_id": str(row["id"]),
    }


def _by_kind(
    db: DraftingLedger,
    row: dict[str, Any],
    email: tuple[str, str, str],
    result: str,
    filed: bool,
    keep: Callable[[dict[str, Any], str], str] | None,
    owe_left: Callable[[dict[str, Any]], bool] | None,
) -> dict[str, Any]:
    """What an addition's answer adds, by its ``email_kind``. Past the read,
    this kind owns the email unless the thread holds filed documents: then the
    overlay submits an ASK as their revision, and an OTHER is SMD's here,
    quietly (code submits only a named response). ``email`` is (ref, by, words)."""
    ref, by, words = email
    kind = email_kind(words) if result == "compose_started" or (filed and result == "applied") else ""
    if not kind:
        return {}
    out: dict[str, Any] = {"email_kind": kind}  # the overlay's also-submit runs only an ASK
    own = kind == ASK and result == "compose_started" and not filed
    queued = keep_waiting(db, row, ref, by, words, keep) if own else ""
    if queued:
        out["queued_task_id"] = queued
    elif own or (kind == OTHER and (filed or result == "compose_started")):
        # An ASK that could not wait (told), or an OTHER (SMD's, nothing said).
        owed = bool(owe_left is not None and owe_left(_left_envelope(row, ref, by, words)))
        out["smd_told" if kind == ASK else "smd_noted"] = owed
    return out


def add_to_request(
    db: DraftingLedger,
    audit: Callable[[str, dict[str, Any], str | None], None],
    request: dict[str, Any],
    *,
    wait: float = WAIT_SECONDS,
    now: Callable[[], str],
    owe: Callable[[dict[str, Any], str, str], bool] | None = None,
    owe_left: Callable[[dict[str, Any]], bool] | None = None,
    keep: Callable[[dict[str, Any], str], str] | None = None,
) -> dict[str, Any]:
    """The result decides what the requester is told. A task that had ended
    ``failed`` answers ``smd_told``: whether ``owe(row, request_ref, state)``
    recorded the addition as work SMD owes (``smd_owed.owe_addition``). A change
    the running task can no longer take and that cannot wait for it answers
    ``smd_told`` from ``owe_left(envelope)``. An addition to a delivered draft
    answers ``email_kind``: code submits it only for ``ASK``, nothing follows a
    ``THANKS``, and ``OTHER`` is the model's to submit. Past a running draft's
    read only an ``ASK`` is kept waiting (code runs it); an ``OTHER`` is owed to
    SMD by name and answers ``smd_noted``, so nothing is said to the firm and
    code never makes it; a ``THANKS`` is neither kept nor owed.
    Words asking for NEW documents (``drafting_new_ask``) that reach a running
    draft past its read answer ``new_ask``: a request of their own, never a
    change to that draft. Words whose thread also holds filed documents of the
    class are never kept waiting: the overlay submits them as their revision
    (``filed_in_thread``), and one email is never both."""
    task_id = str(request.get("task_id") or "").strip()
    ref = str(request.get("request_ref") or "").strip()
    by = str(request.get("requested_by") or "").strip().lower()
    words = str(request.get("words") or "").strip()
    thread = {_bare(r) for r in request.get("thread_refs") or [] if isinstance(r, str)}

    def out(result: str, **extra: Any) -> dict[str, Any]:
        return {"ok": True, "result": result, **extra}

    row = db.read(task_id) if task_id else None
    if row is None:
        return out("no_such_job")
    named = {"matter_number": row["matter_number"], "document_class": row["document_class"], "task_id": task_id}
    about = request.get("about_filed") is True
    refused = _whose(db, row, ref, by, thread, about, words)
    if refused:
        return out(refused, **named)
    if not about and not row.get("revise_of") and filed_task(db, row, thread):
        # The thread also holds filed documents of this class, and this draft
        # is not their revision: the overlay submits the email too, so the
        # filed ones are revised (or SMD's).
        named = {**named, "filed_in_thread": True, "matter_id": row["matter_id"]}
    if not words:
        return out("no_words", **named)
    if len(words) > MAX_WORDS:
        return out("too_long", **named)

    def ended(state: Any, **extra: Any) -> dict[str, Any]:
        if state == "failed" and not about:
            # The addition cannot reach a failed draft. It is work SMD owes,
            # recorded in this step, and the answer says whether it was.
            extra["smd_told"] = bool(owe is not None and owe(row, ref, "failed"))
        if state == "delivered":
            extra["email_kind"] = email_kind(words)
        return out("job_ended", state=state, **extra, **named)

    if row["state"] not in IN_FLIGHT:
        return ended(row["state"])
    key, at = _key(ref), now()
    marker = {"task_id": task_id, "key": key, "by": by, "at": at, "words": words}
    answer = ask_runner(db.queue_dir, task_id, key, marker, wait) or {"result": "not_confirmed"}
    result = str(answer.get("result") or "not_confirmed")
    digest = str(answer.get("envelope_digest") or "")
    if result == "compose_started" and not about and drafting_new_ask.asks_new(words, [row]):
        result = "new_ask"
    named = {**named, **_by_kind(db, row, (ref, by, words), result, bool(named.get("filed_in_thread")), keep, owe_left)}
    note_addition(db, task_id, key=key, digest=digest, at=at, by=by, words=None)
    audit(
        AUDIT_TYPE,
        {"task_id": task_id, "result": result, "request_ref": ref, "envelope_digest": digest},
        row["matter_id"],
    )
    if result == "job_ended":
        return ended((db.read(task_id) or {}).get("state"), repeat=bool(answer.get("repeat")))
    return out(result, repeat=bool(answer.get("repeat")), **named)


def carried_words(row: dict[str, Any] | None) -> list[dict[str, Any]]:
    """What a task's requester added that its draft did not cover."""
    try:
        delivery = json.loads((row or {}).get("delivery_json") or "{}")
    except ValueError:
        return []
    found = delivery.get("additions_not_covered") if isinstance(delivery, dict) else None
    return [a for a in found if isinstance(a, dict) and a.get("words")] if isinstance(found, list) else []


def with_carried_words(envelope: dict[str, Any], prior: dict[str, Any] | None) -> dict[str, Any]:
    """A revision's request, with the words the draft it revises did not cover.
    The filed draft was told they were left out and he has now asked for changes;
    the revision's checklist quotes only what its request holds. Left off when the
    request could not hold them, which the delivery reply already told him about."""
    text = str(envelope["request_text"])
    for item in carried_words(prior):
        text += f"\n\nAdded by {item.get('by')} at {item.get('at')}, in the same email thread:\n{item['words']}"
    return {**envelope, "request_text": text} if len(text) <= MAX_REQUEST_TEXT else envelope


__all__ = [
    "AUDIT_TYPE",
    "MAX_WORDS",
    "WAIT_SECONDS",
    "add_to_request",
    "carried_words",
    "filed_task",
    "keep_waiting",
    "with_carried_words",
]
