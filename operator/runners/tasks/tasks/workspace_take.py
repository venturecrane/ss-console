"""The firm's workspace takes a waiting task from the seat, and gives it back: any kind of work.

Each kind of work binds this once (``tasks.<kind>.workspace_task``, a ``Binding``), and its
command lines are the same everywhere:

    python -m tasks.<kind>.workspace_task take <task_id> --by workrunner
    python -m tasks.<kind>.workspace_task progress <task_id> <marker> --by workrunner [--cents N]
    python -m tasks.<kind>.workspace_task release <task_id> --by workrunner
    python -m tasks.<kind>.workspace_task end <task_id> could-not <reason_code> --by workrunner [--cents N]

Root only, on the seat, with the tasks venv's python. Each prints one JSON line and
exits 0 (done), 4 (already so: an idempotent repeat, nothing written), 2 (refused,
nothing written) or 3 (a write failed partway; the same command again finishes it).

WHY (2026-12-07). The chronology moved first onto the Document Deliverables System in the
firm's workspace (``tasks.medchron.workspace_task``); this is what every kind of work the
workspace runs shares, lifted out so there is one rule and no copies. While the workspace
works a task the seat shows it running there with a progress line a status question
reads, and the seat's own route never runs it too, even if its kind proof is
re-opened by a rollback.

THE TAKE, in this order: the daemon state ``workrunner``
(``work_kind_proof.WORKSPACE_STATE``: ``admits`` never admits it, and with ``claimed``
false no restart resumes it and no wipe ends it); the queued envelope renamed into
the task dir (the daemon's claim makes the same atomic rename, ``claim_move``, so of
two at once exactly one wins); a copy of it back at ``<queue>/<task>.json`` (written
as a dotfile the daemon's scan skips, then renamed), so the envelope read keeps
finding it until the task ends; the kind-hold marker beside it; then the ledger
``running`` with the reason ``workrunner: taken by the firm's workspace (<lane key>)``.
Every row an open take writes keeps the ``workrunner`` prefix: the ops machine's
pickup offers a task again only on such a row or on the waiting note.

PROGRESS is a stage note (the marker the workspace's ``continue:`` line names), and
with ``--cents`` the task's cost so far on its row, so the month's budget counts a
running task's spend. RELEASE puts the row back to the kind's waiting state with its
``task_for_workspace: <key>`` note (the broker admits that move only off a ``workrunner``
reason, ``workspace_broker/work_kind_take``), keeps what SMD decided and what was spent
(the binding names it), and removes the rest of the task dir. END records ``failed``
with the workspace's code (and its cost) and sets the envelope aside.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import time
from datetime import datetime, timezone
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from records_contract import both_names

from . import hand_delivery, quiesce, task_lock, work_kind_proof, run_record, smd_stop
from document_deliverables.seat.wire.broker_client import BrokerError
from .hand_delivery import Refused

logger = logging.getLogger("tasks.workspace_take")

STATE = work_kind_proof.WORKSPACE_STATE
#: How long after its row ended a task cut short is still answered (:func:`settled`), for every kind.
ANSWER_WITHIN_S = 24 * 3600.0
#: The reason of a row SMD, or the requester's own answer, closed (``litigation_ledger.CLOSED_REASON``).
CLOSED = "closed"
#: How the row of a task the workspace gave up on reads after its code (:func:`end`).
COULD_NOT = ": the firm's workspace could not finish it"
#: The reason of a task closed past it, and the unit of its one page.
LATE = "ended_too_long_ago_to_answer"
#: Every row an open take writes starts with this (``workspace_broker/work_kind_take.DOCUMENT_DELIVERABLES_PREFIX``).
PREFIX = "workrunner"
TAKEN = "workrunner: taken by the firm's workspace ({key})"
HOLD_NAME = "kind-hold.json"
#: The same file as the release before this one named it.
HOLD_NAMES = (HOLD_NAME, "lane-hold.json")
#: The kind of work's proof key in a taken task's state, by the name the state is read under
#: (``both_names.fields``; the file says ``work_kind_key``).
KEY_SAVED = "work_kind_key"
#: Dates a workspace task's spend on its row (``workspace_broker/work_kind_take.DEBIT_NOW``).
DEBIT_NOW = "debit_now"
_CODE = re.compile(r"\A[a-z][a-z0-9_]{0,47}\Z")
#: Exit codes.
DONE, REFUSED, PARTWAY, ALREADY = 0, 2, 3, 4


class Already(Exception):
    """The act is already so; nothing was written."""


class Paused(Refused):
    """The client has the Operator paused: nothing was taken, and the task stays as it is."""

    code = work_kind_proof.SEAT_PAUSED


@dataclass(frozen=True)
class Binding:
    """What one kind of work is: its words, its waiting state, what a release keeps."""

    #: The task's noun in a refusal ("chronology").
    noun: str
    #: The ledger state a waiting task holds, and a release returns it to.
    waiting: str
    #: The longest marker the kind's stage column keeps.
    marker_max: int
    #: Whether a record of spend dates the row's debit (``work_kind_take.DEBIT_NOW``).
    debit_now: bool
    #: The daemon fields a release keeps: what SMD decided and what was spent.
    keep_fields: tuple[str, ...] = ("attempts", "cents")
    #: The task-dir files a release keeps.
    keep_files: tuple[str, ...] = ()
    #: A taken task whose row this says should run again: the take records it once more.
    retake: Optional[Callable[[dict[str, Any]], bool]] = None
    #: The daemon environment names the kind's CLI needs (``hand_delivery.daemon_env``).
    env: tuple[str, ...] = field(default_factory=tuple)
    #: Why a taken task may be neither released nor ended now ("" when it may), read from its
    #: daemon state: a kind's delivery cut short after an irreversible write (a seat writer's
    #: record cut short after its first write, workspace_write.py) is finished by its own command.
    busy: Optional[Callable[[dict[str, Any]], str]] = None

    def held_by(self, st: dict[str, Any]) -> None:
        """Refuse a release or an end while :attr:`busy` says the task is mid-delivery."""
        why = self.busy(st) if self.busy is not None else ""
        if why:
            raise Refused(why)

    def marker(self) -> re.Pattern[str]:
        return re.compile(rf"\A[a-z][a-z0-9_]{{0,{self.marker_max - 1}}}\Z")


def envelope(d: Any, task_id: str) -> dict[str, Any]:
    for p in (d.task_dir(task_id) / "envelope.json", d.queue / f"{task_id}.json"):
        try:
            env = both_names.read_json(p)
        except (OSError, ValueError):
            continue
        return env if isinstance(env, dict) else {}
    return {}


def row_of(d: Any, task_id: str, b: Binding) -> dict[str, Any]:
    row = d.broker.status(task_id)
    if row is None:
        raise Refused(f"there is no {b.noun} task {task_id}")
    return row


def mine(d: Any, task_id: str, by: str, b: Binding) -> tuple[dict[str, Any], dict[str, Any]]:
    """The ledger row and daemon state of a task ``by`` has taken."""
    row, st = row_of(d, task_id, b), d._daemon_state(task_id)
    if st.get("state") != STATE or st.get("taken_by") != by:
        raise Refused(f"task {task_id} is not taken by {by} (its daemon state reads {st.get('state')})")
    return row, st


def ours(row: dict[str, Any]) -> bool:
    return row.get("state") == "running" and str(row.get("reason") or "").startswith(PREFIX)


def _not_paused(d: Any, task_id: str) -> None:
    """A take, a first one or one asked again by a program that goes on, waits for the resume: nothing is read or
    spent for the task while the client has the Operator paused."""
    if work_kind_proof.seat_paused(d):
        raise Paused(f"the Operator is paused on this seat; task {task_id} stays as it is")


def take(d: Any, task_id: str, *, by: str, b: Binding) -> dict[str, Any]:
    st = d._daemon_state(task_id)
    if st.get("state") == STATE:
        if st.get("taken_by") != by:
            raise Refused(f"task {task_id} is already taken by {st.get('taken_by')}")
        row = row_of(d, task_id, b)
        if ours(row) or row.get("state") == b.waiting:
            _not_paused(d, task_id)
        if ours(row) and b.retake is not None and b.retake(row):
            return _record_take(d, task_id, st[KEY_SAVED])
        if ours(row):
            raise Already(f"task {task_id} is already taken by {by}")
        if row.get("state") != b.waiting:
            raise Refused(f"task {task_id} is {row.get('state')}")
        return _record_take(d, task_id, st[KEY_SAVED])  # the ledger move did not land last time
    row = row_of(d, task_id, b)
    queued = d.queue / f"{task_id}.json"
    if row.get("state") != b.waiting or not queued.is_file() or st.get("claimed"):
        raise Refused(
            f"task {task_id} is {row.get('state')} and not waiting in the queue; only a waiting task is taken"
        )
    _not_paused(d, task_id)
    key = work_kind_proof.work_kind_key(d.WORK_KIND, envelope(d, task_id))
    jd = d.task_dir(task_id)
    jd.mkdir(parents=True, exist_ok=True, mode=0o700)
    d._write_state(task_id, state=STATE, claimed=False, taken_by=by, taken_at=d.clock(), **{KEY_SAVED: key})
    if not work_kind_proof.claim_move(queued, jd / "envelope.json"):
        if not d._daemon_state(task_id).get("claimed"):
            (jd / "daemon.json").unlink(missing_ok=True)
        raise Refused(f"the seat's own route claimed task {task_id} first; nothing was taken")
    tmp = d.queue / f".{task_id}.json.take"
    shutil.copy2(jd / "envelope.json", tmp)
    os.replace(tmp, queued)
    work_kind_proof.set_aside_hold(d, task_id, jd / HOLD_NAME)
    return _record_take(d, task_id, key)


def _record_take(d: Any, task_id: str, key: str) -> dict[str, Any]:
    fields = {"reason": TAKEN.format(key=key), "run": run_record.block("start", by="code", with_release=True)}
    d.broker.record(task_id, "running", fields)
    return {"ok": True, "task_id": task_id, "work_kind_key": key}


def cents_ok(cents: Optional[int]) -> None:
    if cents is not None and (isinstance(cents, bool) or not isinstance(cents, int) or cents < 0):
        raise Refused("--cents must be a whole number of cents, 0 or more")


def _spend(b: Binding, cents: int) -> dict[str, Any]:
    return {"cents": cents, **({DEBIT_NOW: True} if b.debit_now else {})}


@contextmanager
def not_writing(d: Any, task_id: str) -> Iterator[None]:
    """The task's lock (``task_lock``) for one take verb, refused at once while a seat-writer confirm holds it
    (review of #4493, 2026-12-09): an end, a release or a progress note landing in a confirm's planning
    left the ledger failed while the reply still went, or the task queued with no queue file. A task with no
    dir yet has no confirm running."""
    jd = d.task_dir(task_id)
    if not jd.is_dir():
        yield
        return
    try:
        with task_lock.held(jd, wait=False):
            yield
    except task_lock.Busy as exc:
        raise Refused(
            f"{exc}: a confirm of task {task_id} is running; nothing was changed, try again once it ends"
        ) from exc


def taken(d: Any) -> list[str]:
    """Every task the workspace holds on this seat, by its own folder: a taken task's queue copy is set aside once
    its row has ended (``smd_stop.stale_envelope``), so the queue does not list one whose ending was cut short."""
    dirs = sorted(d.tasks.iterdir()) if d.tasks.is_dir() else []
    return [p.name for p in dirs if p.is_dir() and d._daemon_state(p.name).get("state") == STATE]


def _at(said: Any) -> float:
    """A row's time; one that does not read counts as long ago."""
    try:
        at = datetime.fromisoformat(str(said or "").replace("Z", "+00:00"))
    except ValueError:
        return float("-inf")
    return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).timestamp()


def _ended_s_ago(row: dict[str, Any]) -> float:
    return time.time() - _at(row.get("updated_at"))


def _reply_went(row: dict[str, Any]) -> bool:
    """This ending's reply went. One sent before the row ended answered an earlier state of the task (a hold);
    where each offer has its own email, one going says nothing of the others."""
    if not row.get("reply_sent_at") or row.get("notices_count"):
        return False
    return _at(row["reply_sent_at"]) >= _at(row.get("updated_at"))


def _what_it_saved(row: dict[str, Any]) -> str:
    names = [str(f.get("name") or "") for f in row.get("files") or [] if isinstance(f, dict)]
    kept = row.get("counts")
    counts = {
        **(kept if isinstance(kept, dict) else {}),
        "notices": row.get("notices_count"),
        "pages_read": row.get("pages"),
    }
    said = [n for n in names if n] + [f"{n} {k}".replace("_", " ") for k, n in counts.items() if n]
    return ", ".join(said) or "no file named on its row"


def _shut(d: Any, task_id: str, code: str, why: str) -> None:
    """The last two writes of a task that ended with nobody to tell: no page, no wake."""
    d._write_state(task_id, state="failed", reason=code, finished_at=d.clock())
    smd_stop.set_aside_queue_copy(d, task_id, why)


def settled(d: Any, task_id: str, row: dict[str, Any]) -> bool:
    """An ending cut short that asks for no reply, closed here, for every kind: True when it was. One the workspace
    gave up on (:func:`end`), or that was closed since (:data:`CLOSED`), gets its state and nothing else, as uncut;
    one too old to answer is SMD's (:func:`_closed_late`)."""
    reason = str(row.get("reason") or "")
    if row.get("state") == "failed" and (reason == CLOSED or reason.endswith(COULD_NOT)):
        code = reason.removesuffix(COULD_NOT)
        with not_writing(d, task_id):
            _shut(d, task_id, code, f"it had ended ({code})")
        return True
    return _closed_late(d, task_id, row)


def _closed_late(d: Any, task_id: str, row: dict[str, Any]) -> bool:
    """THE BOUND: an ending cut short is answered within :data:`ANSWER_WITHIN_S` of the row's own
    end, or never by the seat. Past it the task is closed with no wake, and SMD is told once what was saved and that
    no reply went: whoever asked has moved on, or been written to by a person. One whose reply did go is closed with
    no page. True when it was closed here (or is waiting on SMD's page, tried again at the next look).
    Under the task's lock, held by the caller or taken here."""
    from .proof import watch
    from .workspace_write import WRITING, WRITTEN

    state = str(row.get("state") or "")
    if state not in smd_stop.LEDGER_ENDED | {"held"} or _ended_s_ago(row) <= ANSWER_WITHIN_S:
        return False
    with not_writing(d, task_id):
        replied, many = _reply_went(row), row.get("notices_count")
        if not replied:
            went = "some of its emails may not have gone" if many else "the seat sent no reply"
            why = f"ended {state} {row.get('updated_at')} and was cut short; {went}, and the seat will send none now"
            watch.alert(d, task_id, "wake_lost", f"{why}. Saved: {_what_it_saved(row)}", unit=LATE)
        st = d._daemon_state(task_id)
        if not replied and f"wake_lost:{LATE}" not in (st.get("proof_alerts") or {}):
            return True  # SMD could not be told: closed once it is
        begun = st.get(WRITING) if isinstance(st.get(WRITING), dict) else {}
        done = {WRITTEN: begun["digest"]} if begun.get("digest") else {}  # its own confirm run again writes nothing
        d._write_state(task_id, state=state, finished_at=d.clock(), reason=LATE, **done)
        smd_stop.set_aside_queue_copy(d, task_id, f"ended {state}, too long ago to answer")
    return True


def finish_ended(d: Any) -> None:
    """THE RULE: what is saved is answered. The row ends first and the reply is asked for after it,
    so a Machine stopped between the two leaves an ended row nobody is told of, and nothing asks again (the
    workspace reads the row and is done). So the seat finishes each one itself, on its next look, by the kind's
    ``finish_taken(task, row)``. Under the task's lock, so never beside the act that is still ending it, and never
    twice: the task closed, it is not the workspace's any more. It ends as uncut, or past the bound with one page to
    SMD (:func:`settled`). One that cannot be finished keeps no other waiting: it is tried again at each look.

    Called by the litigation lists and the chronology, each before its next claim. The negotiation watch looks for
    itself (``negotiation_work_kind._later_slot_came``: it finishes a write, for a later slot too) under the same
    :func:`settled`. No other kind ends a task here for the workspace: a request handed over is answered by the
    broker, not from this folder."""
    if quiesce.active(d):
        return
    for task_id in taken(d):
        try:
            with not_writing(d, task_id):
                row = d.broker.status(task_id)
                still = d._daemon_state(task_id).get("state") == STATE and smd_stop.read(d.task_dir(task_id)) is None
                if row is not None and still and not settled(d, task_id, row):
                    d.finish_taken(task_id, row)
        except Exception as exc:  # noqa: BLE001 - whatever is wrong with this one, the rest are served
            logger.warning("%s task %s not finished yet: %s: %s", d.WORK_KIND, task_id, type(exc).__name__, exc)


def progress(d: Any, task_id: str, *, by: str, marker: str, b: Binding, cents: Optional[int] = None) -> dict[str, Any]:
    """The stage note, and with ``cents`` the task's cost so far on its row: the month's
    budget counts a running task's spend; never its pages."""
    if not b.marker().match(marker):
        raise Refused(f"the marker must be a-z, 0-9 and _, from a letter, at most {b.marker_max} characters")
    cents_ok(cents)
    with not_writing(d, task_id):
        return _progress(d, task_id, by=by, marker=marker, b=b, cents=cents)


def _progress(d: Any, task_id: str, *, by: str, marker: str, b: Binding, cents: Optional[int]) -> dict[str, Any]:
    row, st = mine(d, task_id, by, b)
    if not ours(row):
        raise Refused(f"task {task_id} is {row.get('state')}; progress lands only while the workspace runs it")
    spend = cents is not None and cents != int(row.get("cents") or 0)
    if st.get("progress") == marker and row.get("stage") == marker and not spend:
        raise Already(f"task {task_id} already shows {marker}")
    d.broker.record(task_id, "running", {"stage": marker})
    if spend and cents is not None:
        d._write_state(task_id, cents=cents)  # first: the delivery record step reads it as the workspace's own cost
        d.broker.record(task_id, "running", _spend(b, cents))
    d._write_state(task_id, progress=marker)
    return {"ok": True, "task_id": task_id, "marker": marker, **({"cents": cents} if cents is not None else {})}


def release(d: Any, task_id: str, *, by: str, b: Binding) -> dict[str, Any]:
    with not_writing(d, task_id):
        return _release(d, task_id, by=by, b=b)


def _same_wait(noted: Any, waiting: str) -> bool:
    """Whether the row already waits as ``waiting`` says, in either word of the note."""
    said = str(noted or "")
    return said.startswith(work_kind_proof.HOLD_PREFIXES) and said.partition(": ")[2] == waiting.partition(": ")[2]


def _release(d: Any, task_id: str, *, by: str, b: Binding) -> dict[str, Any]:
    st = d._daemon_state(task_id)
    row = row_of(d, task_id, b)
    if st.get("state") != STATE:
        if row.get("state") == b.waiting and str(row.get("reason") or "").startswith(work_kind_proof.HOLD_PREFIXES):
            raise Already(f"task {task_id} is already waiting")
        raise Refused(f"task {task_id} is not taken by a workspace")
    row, st = mine(d, task_id, by, b)
    b.held_by(st)
    waiting = f"{work_kind_proof.HOLD_PREFIX}{st.get(KEY_SAVED) or work_kind_proof.work_kind_key(d.WORK_KIND, envelope(d, task_id))}"
    if ours(row):
        d.broker.record(task_id, b.waiting, {"reason": waiting})
    elif not (row.get("state") == b.waiting and _same_wait(row.get("reason"), waiting)):
        raise Refused(f"task {task_id} is {row.get('state')}; only a task the workspace runs is released")
    jd = d.task_dir(task_id)
    kept = next((jd / name for name in HOLD_NAMES if (jd / name).is_file()), None)
    if kept is not None:
        os.replace(kept, work_kind_proof._hold_path(d, task_id))
    queued = d.queue / f"{task_id}.json"
    if not queued.is_file() and (jd / "envelope.json").is_file():
        os.replace(jd / "envelope.json", queued)
    keep_only(d, task_id, st, b)
    return {"ok": True, "task_id": task_id, "waiting": waiting}


def keep_only(d: Any, task_id: str, st: dict[str, Any], b: Binding) -> None:
    """Remove from the task dir what a fresh take rebuilds; keep what the binding names
    (what SMD decided and what was spent). A later take merges into it."""
    jd = d.task_dir(task_id)
    for p in list(jd.iterdir()) if jd.is_dir() else []:
        # The task's lock file is never removed: a holder's lock is on that file, and a new one in its
        # place would let the next opener in beside it (review of #4493, 2026-12-09).
        if p.name in b.keep_files or p.name == task_lock.NAME:
            continue
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
        else:
            p.unlink(missing_ok=True)
    kept = {k: st[k] for k in b.keep_fields if k in st}
    if kept:
        (jd / "daemon.json").write_text(json.dumps(kept, indent=1), encoding="utf-8")
    elif jd.is_dir() and not any(jd.iterdir()):
        jd.rmdir()


def end(d: Any, task_id: str, *, by: str, code: str, b: Binding, cents: Optional[int] = None) -> dict[str, Any]:
    """The workspace could not finish it: ``failed`` with its reason code, and with ``cents``
    its cost so far, which stays on the ledger (the month's budget keeps counting it)."""
    if not _CODE.match(code):
        raise Refused("the reason must be a code: a-z, 0-9 and _, from a letter, at most 48 characters")
    cents_ok(cents)
    with not_writing(d, task_id):
        return _end(d, task_id, by=by, code=code, b=b, cents=cents)


def _end(d: Any, task_id: str, *, by: str, code: str, b: Binding, cents: Optional[int]) -> dict[str, Any]:
    row, st = mine(d, task_id, by, b) if d._daemon_state(task_id).get("state") == STATE else (row_of(d, task_id, b), {})
    if row.get("state") == "failed" and str(row.get("reason") or "").startswith(f"{code}:"):
        raise Already(f"task {task_id} already ended: {code}")
    b.held_by(st)
    if not ours(row):
        raise Refused(f"task {task_id} is {row.get('state')}; only a task the workspace runs is ended")
    run = run_record.block("stop", by="code", code=code, with_release=True)
    fields: dict[str, Any] = {"reason": f"{code}{COULD_NOT}", "run": run}
    if cents is not None:
        fields.update(_spend(b, cents))
    d.broker.record(task_id, "failed", fields)
    _shut(d, task_id, code, f"the firm's workspace ended it ({code})")
    return {"ok": True, "task_id": task_id, "ended": code}


def run(d: Any, act: Callable[[Any], Any], b: Binding) -> int:
    """One act, one line: JSON, or an integer a kind's read returns."""
    try:
        if d is None:
            raise Refused(f"this seat has no {b.noun} kind of work running; nothing was written")
        out = act(d)
    except Already as exc:
        print(json.dumps({"ok": True, "already": True, "why": str(exc)}))
        return ALREADY
    except (Refused, ValueError) as exc:
        # A refusal with a fixed code (workspace_plan ``PlanRefused``) carries it: the workspace reads the code.
        fixed = getattr(exc, "code", None)
        code = {"code": fixed} if isinstance(fixed, str) else {}
        print(json.dumps({"ok": False, "error": "refused", "why": str(exc), **code}))
        return REFUSED
    except (BrokerError, OSError) as exc:
        print(json.dumps({"ok": False, "error": "partway", "why": str(exc)}))
        return PARTWAY
    print(out if isinstance(out, int) else json.dumps(out, default=str))
    return DONE


#: The verbs every kind of work has.
VERBS = ("take", "progress", "release", "end")


def parser(prog: str, description: str, extra: tuple[str, ...] = ()) -> tuple[argparse.ArgumentParser, dict[str, Any]]:
    """The shared command line, and its sub-parsers by verb (a kind adds its own ``extra``)."""
    ap = argparse.ArgumentParser(prog=prog, description=description)
    sub = ap.add_subparsers(dest="verb", required=True)
    verbs = {v: sub.add_parser(v) for v in (*VERBS, *extra)}
    for p in verbs.values():
        p.add_argument("task_id")
        p.add_argument(
            "--by", required=True, help="the workspace (the Document Deliverables System passes 'workrunner')"
        )
    verbs["progress"].add_argument("marker")
    for v in ("progress", "end"):
        verbs[v].add_argument("--cents", type=int, default=None, help="the task's recorded cost so far, in cents")
    verbs["end"].add_argument("could_not", choices=["could-not"])
    verbs["end"].add_argument("reason")
    return ap, verbs


def acts(a: argparse.Namespace, b: Binding) -> dict[str, Callable[[Any], Any]]:
    """The shared verbs' acts for parsed arguments."""
    j, by = a.task_id, a.by.strip()
    cents = getattr(a, "cents", None)
    return {
        "take": lambda d: take(d, j, by=by, b=b),
        "progress": lambda d: progress(d, j, by=by, marker=getattr(a, "marker", ""), b=b, cents=cents),
        "release": lambda d: release(d, j, by=by, b=b),
        "end": lambda d: end(d, j, by=by, code=getattr(a, "reason", ""), b=b, cents=cents),
    }


def daemon_env(b: Binding) -> None:
    """The names the kind's CLI needs, from the running daemon's environment when the
    shell does not set them (a bare root shell on the seat)."""
    for k, v in hand_delivery.daemon_env([n for n in b.env if not os.environ.get(n)]).items():
        os.environ[k] = v


__all__ = [
    "ALREADY",
    "Already",
    "Binding",
    "DONE",
    "PARTWAY",
    "PREFIX",
    "Paused",
    "REFUSED",
    "Refused",
    "STATE",
    "acts",
    "daemon_env",
    "settled",
    "end",
    "envelope",
    "finish_ended",
    "keep_only",
    "mine",
    "ours",
    "parser",
    "progress",
    "release",
    "row_of",
    "run",
    "take",
    "taken",
]
