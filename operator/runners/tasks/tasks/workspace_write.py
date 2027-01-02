"""The seat writes what the firm's workspace decided, for any kind: one record, dry run then confirm.

Each kind of work binds this once (a ``Writer``), and its command line is the same everywhere:

    python -m tasks.<kind>.<verb>_by_workspace <task_id> <record.json> --by workrunner --dry-run
    python -m tasks.<kind>.<verb>_by_workspace <task_id> <record.json> --by workrunner --confirm <digest> --plan <plan>

The dry run prints both digests: ``digest`` covers the record (what the workspace decided: values only,
never bytes it supplies to be written) and ``plan`` covers what the seat made of it (every write it would
make, read fresh from the seat). A confirm repeats both; a plan that differs now is ``changed`` and nothing
is written: the workspace reads again.

WHY (2026-12-07). Kinds move onto the Document Deliverables System in the firm's workspace one at a time. The
workspace decides; only the seat writes, through one root command per kind in the tasks venv. The records
kind wrote the first such command; this is what every kind's shares, lifted so there is one rule and no
copies: the gates, the digests, the saved plan, the exit codes.

ONCE. A live run starts writing only for an open take (``workspace_take.mine``, the row ``running`` with a
``workrunner`` reason); a write that record began is finished by its own confirm whatever the take reads
then (a kind's apply may end the task itself before ``written`` is saved). The record's digest and the plan are saved in the task's daemon state
(``writing``) BEFORE the first write, so a repeat of that confirm after a lost answer reuses the saved plan
and never re-plans: the kind's ``apply`` finishes what was cut short and writes nothing twice. When the
kind's ``apply`` returns, ``written`` holds the digest; asked again, with any record, the task writes nothing and says so. Once a
write began, its saved plan is finished keyed by the task alone (review item 8, 2026-12-09): the record handed
in is not read again, a dry run prints the saved digests (``"finishing": true``), and only a confirm that
repeats them writes, so a crash never strands the task until the identical record is sent and one record per
task holds. While ``writing`` is set and ``written`` is not, the take refuses a release or an end (``busy``):
only that confirm finishes it.

ONE AT A TIME (review item 7, 2026-12-09). A confirm holds the task's lock (``task_lock``) from its plan to its
last write; a second confirm of the task meanwhile writes nothing and exits 3, and the daemon's state writes
(``Daemon._write_state``) wait for it.

WHILE THE SEAT HOLDS (:func:`held`: the client has the Operator paused, or the seat's limit does not allow a save or
cannot be read) no confirm starts writing: exit 3 with ``"retry": true`` and the reason's word as ``"code"``
(``seat_paused``, ``seat_not_permitted``, ``seat_limit_unread``), the one retry that names a code. A write that had
begun stays begun, and the same confirm goes on when the seat no longer holds.

A dry run writes nothing, so it needs no take: it runs for a task still waiting (a hold-and-check run reads
one before anything is taken) or one the workspace holds.

EXIT: 0 done, a dry run printed, or already written (``"already": true``); 2 refused (nothing written:
SMD looks); 3 a write failed partway, or a read failed for now (``"retry": true``), and the same command
run again finishes it; 5 the seat changed since the workspace read it (``"changed": true``): nothing
written, the workspace reads again.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import logging
import os
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import hand_delivery, retention, task_lock, work_kind_proof, smd_stop, workspace_take
from document_deliverables.seat.wire import seat_bound
from document_deliverables.seat.wire.broker_client import BrokerError
from .hand_delivery import Refused

logger = logging.getLogger("tasks.workspace_write")

DOCUMENT_DELIVERABLES = workspace_take.STATE
DONE, REFUSED, PARTWAY, CHANGED = 0, 2, 3, 5
#: The daemon state's keys: the write begun (``{"digest", "plan"}``, saved before the first write) and the
#: record whose writes all landed.
WRITING, WRITTEN = "writing", "written"


class Changed(Exception):
    """What the seat would write now is not what the workspace read: nothing written, it reads again."""


class Transient(Exception):
    """A read of the seat failed for now (a 5xx, a 429, a timeout): the same command again goes on."""


class Paused(Transient):
    """The seat holds (``code``, the word of :func:`held`): nothing was started, and the same command goes on later."""

    def __init__(self, message: str, code: str) -> None:
        super().__init__(message)
        self.code = code


def held(work_kind: Any) -> str:
    """Why this kind may start no write on its seat now, or "": the client's pause, else the seat's limit for saves. The
    SDK is loaded when asked, as ``seat_probes.sticky_level`` loads it."""
    if work_kind_proof.seat_paused(work_kind):
        return work_kind_proof.SEAT_PAUSED
    from operator_connector_sdk import seat_limit

    return seat_limit.refused("internal_write")


@dataclass(frozen=True)
class Writer:
    """One kind's seat writer: its take binding and the four things only the kind of work knows."""

    #: The kind's take (``tasks.<kind>.workspace_task`` ``BINDING``).
    binding: workspace_take.Binding
    #: The record's values, checked (``Refused`` or ``ValueError`` when it is not one).
    parse: Callable[[Any, str, dict[str, Any]], dict[str, Any]]
    #: What the workspace decided, by whom, for which task: the digest a confirm repeats. Never the row's state.
    digest: Callable[[dict[str, Any], dict[str, Any]], str]
    #: Every read and check on the seat, and every write it would make (JSON, no bytes). Called as
    #: ``plan(lane, job_id, env, fields, scratch)``; raises ``Refused``, ``Changed`` or ``Transient``.
    plan: Callable[[Any, str, dict[str, Any], dict[str, Any], Path], dict[str, Any]]
    #: The writes, each idempotent against what the kind saved before it (a repeat finishes, never doubles).
    apply: Callable[[Any, str, dict[str, Any]], None]
    #: The one JSON object printed for a plan (what would be written, never bytes).
    shown: Callable[[dict[str, Any]], dict[str, Any]]
    #: The kind's verb, for a refusal's words ("enter", "send").
    verb: str = "write"

    def plan_digest(self, p: dict[str, Any]) -> str:
        """What the seat made of the record: the plan, as saved and as printed."""
        return hand_delivery.digest(p)


def busy(st: dict[str, Any]) -> str:
    """Why a taken task may be neither released nor ended (a ``Binding.busy``): a write begun and not
    finished is finished by its own confirm."""
    if st.get(WRITING) and not st.get(WRITTEN):
        return "a write from the firm's workspace began and is not finished; run its confirm again"
    return ""


def _gate(work_kind: Any, task_id: str, w: Writer, dig: str) -> None:
    """The open take, and no other record begun on it. Refused otherwise.

    A write this very record began is finished by its own confirm whatever the take now reads: it began
    under an open take (checked then), and a kind's apply may end the task itself (its delivered record and
    daemon state) before ``written`` is saved, so a crash between the two must not refuse the repeat."""
    st = work_kind._daemon_state(task_id)
    saved = st.get(WRITING) or {}
    if saved and saved.get("digest") == dig:
        return
    if saved:
        raise Refused(f"task {task_id} is already being written with another record; one record per task")
    row, _ = workspace_take.mine(work_kind, task_id, DOCUMENT_DELIVERABLES, w.binding)
    if not workspace_take.ours(row):
        raise Refused(f"task {task_id} is {row.get('state')}; only a task the workspace runs is written")


def _begun(st: dict[str, Any]) -> dict[str, Any] | None:
    """The write saved before its first write and not finished (``{"digest", "plan"}``), or None."""
    saved = st.get(WRITING)
    if isinstance(saved, dict) and isinstance(saved.get("plan"), dict) and st.get(WRITTEN) != saved.get("digest"):
        return saved
    return None


def drop_finished_plan(work_kind: Any, task_id: str, st: dict[str, Any]) -> bool:
    """A finished write keeps its digest and not its plan: only a write cut short is finished from the plan, and it is
    large (the negotiation watch's lists every file of every open matter). Every look at the kind's folders reads every
    state file whole, several times a pass, so the plans of finished runs slowed the pass by each run kept (2026-12-31).
    Tried again at the next pass while another run holds the task. True when a plan was dropped."""
    saved = st.get(WRITING)
    if not isinstance(saved, dict) or "plan" not in saved or not st.get(WRITTEN) or st[WRITTEN] != saved.get("digest"):
        return False
    try:
        with task_lock.held(work_kind.task_dir(task_id), wait=False):
            work_kind._write_state(task_id, **{WRITING: {"digest": saved["digest"]}})
    except (task_lock.Busy, OSError) as exc:
        logger.warning("%s task %s keeps its finished plan for now: %s", work_kind.WORK_KIND, task_id, exc)
        return False
    return True


def waiting_or_taken(work_kind: Any, task_id: str, b: workspace_take.Binding) -> None:
    """A read or a dry run writes nothing, so it needs no take: a task of this kind that is waiting (its row
    in the kind's waiting state, never claimed by the seat's own route) or that the workspace has taken.
    Refused for any other (one the seat's own route runs, or one already ended)."""
    row, st = workspace_take.row_of(work_kind, task_id, b), work_kind._daemon_state(task_id)
    taken = (
        st.get("state") == DOCUMENT_DELIVERABLES
        and st.get("taken_by") == DOCUMENT_DELIVERABLES
        and workspace_take.ours(row)
    )
    waiting = row.get("state") == b.waiting and not st.get("claimed") and st.get("state") != DOCUMENT_DELIVERABLES
    if not (taken or waiting):
        raise Refused(f"task {task_id} is {row.get('state')}; only a waiting task or one the workspace runs is checked")


def plan(work_kind: Any, task_id: str, rec: Any, w: Writer, *, by: str, scratch: Path, dry_run: bool) -> dict[str, Any]:
    """Every check, and what would be written: ``{"job_id", "digest", "plan"}`` (or ``"already"``). A saved
    plan is returned as it was saved: nothing is read again."""
    if by != DOCUMENT_DELIVERABLES:
        raise Refused(f"only the Document Deliverables System writes this way (--by {DOCUMENT_DELIVERABLES})")
    begun = _begun(work_kind._daemon_state(task_id))
    if begun is not None:
        # A write began and did not finish: the saved, fully vetted plan is finished, keyed by the task alone
        # (review item 8, 2026-12-09). The record handed in now is not read: a crash must not strand the task
        # until the identical record is sent again, and one record per task still holds, since only the saved
        # plan is ever written.
        return {"task_id": task_id, "digest": begun["digest"], "plan": begun["plan"], "finishing": True}
    if done := work_kind._daemon_state(task_id).get(WRITTEN):
        # Finished: keyed by the task alone too. The record may be in a form this version does not read (the workspace
        # and the seat are released apart), and whatever it says nothing is written from it.
        return {"task_id": task_id, "digest": done, "already": True}
    env = workspace_take.envelope(work_kind, task_id)
    if not env:
        raise Refused(f"task {task_id} has no envelope on this seat; nothing is written")
    fields = w.parse(rec, task_id, env)
    dig = w.digest(env, fields)
    st = work_kind._daemon_state(task_id)
    if dry_run and not st.get(WRITING):
        waiting_or_taken(work_kind, task_id, w.binding)
    else:
        _gate(work_kind, task_id, w, dig)
    saved = (st.get(WRITING) or {}).get("plan")
    if isinstance(saved, dict):
        return {"task_id": task_id, "digest": dig, "plan": saved}  # what the first confirm saved; nothing read again
    return {"task_id": task_id, "digest": dig, "plan": w.plan(work_kind, task_id, env, fields, scratch)}


def apply(work_kind: Any, task_id: str, p: dict[str, Any], w: Writer) -> None:
    """The plan saved, then the kind's writes, then ``written``: a crash between any two is finished by
    the same confirm."""
    if (work_kind._daemon_state(task_id).get(WRITING) or {}).get("digest") != p["digest"]:
        work_kind._write_state(task_id, **{WRITING: {"digest": p["digest"], "plan": p["plan"]}})
    w.apply(work_kind, task_id, p["plan"])
    work_kind._write_state(task_id, **{WRITTEN: p["digest"]})


#: Who the seat's own finish writes as. The daemon's environment names nobody, and the connector refuses an unnamed
#: writer's every write, which the negotiation entry would report to the firm as "not entered" for good. Named, its
#: writes are recorded, and held by a pause like any other writer's.
FINISHER = "tasks-daemon:finish"


@contextlib.contextmanager
def _named() -> Iterator[None]:
    before = os.environ.get(seat_bound.ACTOR_ENV)
    os.environ[seat_bound.ACTOR_ENV] = FINISHER
    try:
        yield
    finally:
        if before is None:
            os.environ.pop(seat_bound.ACTOR_ENV, None)
        else:
            os.environ[seat_bound.ACTOR_ENV] = before


def finish(work_kind: Any, task_id: str, w: Writer) -> bool:
    """The write a confirm began and never finished, finished on the seat from its saved plan, as that confirm
    run again would (:func:`plan` ``finishing``): the task's lock, SMD's stop, the same writes. True once every
    one landed. ``Busy`` while a confirm of it runs."""
    with task_lock.held(work_kind.task_dir(task_id), wait=False):
        begun = _begun(work_kind._daemon_state(task_id))
        if begun is None:
            return False
        try:
            _not_stopped(work_kind, task_id)
            with _named():
                apply(work_kind, task_id, begun, w)
        except Exception as exc:  # noqa: BLE001 - whatever stopped it, the write stays begun and is asked for again
            why = type(exc).__name__
            logger.warning("%s task %s: its begun write could not be finished now (%s)", w.binding.noun, task_id, why)
            return False
    return True


def shown(p: dict[str, Any], w: Writer, *, dry_run: bool) -> dict[str, Any]:
    base = {"dry_run": dry_run, "task_id": p["task_id"], "digest": p["digest"]}
    if p.get("finishing"):
        base["finishing"] = True
    if p.get("already"):
        return {**base, "already": True}
    return {**base, "plan": w.plan_digest(p["plan"]), **w.shown(p["plan"])}


def run(
    work_kind: Any,
    task_id: str,
    rec: Any,
    w: Writer,
    *,
    dry_run: bool,
    confirm: str | None,
    by: str,
    plan_seen: str | None = None,
) -> int:
    """Plan, print one JSON object, and (not a dry run) apply. See the module's EXIT."""
    try:
        if work_kind is None:
            raise Refused(f"this seat runs no {w.binding.noun} kind of work; nothing was written")
        if dry_run:
            # In the seat's run dir, root's own: a waiting task has no task dir yet, and the folder goes either way.
            with retention.workspace_scratch(work_kind, f"{w.verb}-{task_id}") as tmp:
                p = plan(work_kind, task_id, rec, w, by=by, scratch=Path(tmp), dry_run=True)
        else:
            if not confirm or not plan_seen:
                raise Refused("a live run needs --confirm <digest> and --plan <plan> from a dry run of the same record")
            scratch = work_kind.task_dir(task_id) / "data"
            scratch.mkdir(parents=True, exist_ok=True)
            # One confirm of a task at a time, and the daemon's state writes wait for it (review item 7,
            # 2026-12-09): the task's lock, held from the plan to the last write.
            with task_lock.held(work_kind.task_dir(task_id), wait=False):
                p = plan(work_kind, task_id, rec, w, by=by, scratch=scratch, dry_run=False)
                _confirm_ok(task_id, p, w, confirm, plan_seen)
                if not p.get("already"):
                    _not_stopped(work_kind, task_id)
                    return _write(work_kind, task_id, p, w)
    except task_lock.Busy as exc:
        print(json.dumps({"ok": False, "retry": True, "reason": f"{exc}; nothing was written by this run"}))
        return PARTWAY
    except Changed as exc:
        print(json.dumps({"ok": False, "changed": True, "reason": str(exc)}))
        return CHANGED
    except Transient as exc:
        print(json.dumps({"ok": False, "retry": True, "reason": str(exc), **_pause_code(work_kind, exc)}))
        return PARTWAY
    except (Refused, OSError, ValueError, BrokerError) as exc:
        print(json.dumps({"ok": False, "refused": str(exc)}))
        return REFUSED
    print(json.dumps(shown(p, w, dry_run=dry_run)))
    return DONE


def _not_stopped(work_kind: Any, task_id: str) -> None:
    """SMD's stop of the task (``smd_stop.MARKER``) refuses the writes, read under the task's lock right before
    them: a stop that landed while the confirm planned is never sent past (review of #4493, 2026-12-09). What
    the seat holds for only holds them."""
    if smd_stop.read(work_kind.task_dir(task_id)) is not None:
        raise Refused(f"SMD stopped task {task_id}; nothing was written")
    if why := held(work_kind):
        raise Paused(f"this seat starts no write now ({why}); task {task_id} goes on from here once it may", why)


def _pause_code(work_kind: Any, exc: Transient) -> dict[str, str]:
    """The word of a retry the seat's hold caused: one refused before it wrote, or one whose next write the seat
    refused because the hold came after it began."""
    why = exc.code if isinstance(exc, Paused) else held(work_kind)
    return {"code": why} if why else {}


def _confirm_ok(task_id: str, p: dict[str, Any], w: Writer, confirm: str, plan_seen: str) -> None:
    """The confirm repeats the dry run's two digests. A write already begun is finished only by its own."""
    if p.get("already"):
        return
    if p.get("finishing") and (confirm != p["digest"] or plan_seen != w.plan_digest(p["plan"])):
        raise Refused(
            f"task {task_id} is already being written with another record; one record per task: only its own "
            "confirm finishes it, with the digests a dry run now prints"
        )
    if confirm != p["digest"]:
        raise Refused("--confirm is not this record's digest; run the dry run again")
    if plan_seen != w.plan_digest(p["plan"]):
        raise Changed(f"what the seat would {w.verb} now is not what the dry run showed (--plan)")


def _write(work_kind: Any, task_id: str, p: dict[str, Any], w: Writer) -> int:
    """The writes, under the task's lock; a failure partway is finished by the same confirm (exit 3)."""
    try:
        apply(work_kind, task_id, p, w)
    except Transient as exc:
        print(json.dumps({"ok": False, "partway": str(exc), "retry": True, **_pause_code(work_kind, exc)}))
        return PARTWAY
    except (BrokerError, OSError) as exc:
        print(json.dumps({"ok": False, "partway": str(exc)}))
        return PARTWAY
    print(json.dumps({**shown(p, w, dry_run=False), "ok": True}))
    return DONE


def parser(prog: str, description: str) -> argparse.ArgumentParser:
    """The shared command line."""
    ap = argparse.ArgumentParser(prog=prog, description=description)
    ap.add_argument("task_id")
    ap.add_argument("record", help="JSON: what the workspace decided")
    ap.add_argument(
        "--by",
        required=True,
        help=f"'{DOCUMENT_DELIVERABLES}': the Document Deliverables System, from the firm's workspace",
    )
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="print what would be written and its digests")
    mode.add_argument("--confirm", default=None, help="the digest the dry run printed")
    ap.add_argument("--plan", default=None, help="with --confirm: the plan digest the dry run printed")
    return ap


def main(argv: list[str] | None, w: Writer, build_work_kind: Callable[[], Any], prog: str, description: str) -> int:
    """A kind's command line: its daemon environment read, its kind built, one record planned or written."""
    ap = parser(prog, description)
    a = ap.parse_args(argv)
    if a.plan and a.dry_run:
        ap.error("--plan goes with --confirm")
    exit_on_signals()
    workspace_take.daemon_env(w.binding)
    try:
        rec = hand_delivery.read_record(a.record)
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "refused": f"the record cannot be read: {exc}"}))
        return REFUSED
    return run(
        build_work_kind(), a.task_id, rec, w, dry_run=a.dry_run, confirm=a.confirm, by=a.by.strip(), plan_seen=a.plan
    )


def exit_on_signals() -> None:
    """SIGTERM and SIGHUP (the workspace's wall, a dropped ssh) end the run through ``SystemExit``, so a
    temporary folder holding the matter's bytes is removed by its own context manager."""
    import signal

    def stop(signum: int, _frame: Any) -> None:
        raise SystemExit(128 + signum)

    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, stop)


__all__ = [
    "CHANGED",
    "Changed",
    "DONE",
    "PARTWAY",
    "Paused",
    "REFUSED",
    "Transient",
    "DOCUMENT_DELIVERABLES",
    "WRITING",
    "WRITTEN",
    "Writer",
    "apply",
    "busy",
    "drop_finished_plan",
    "exit_on_signals",
    "finish",
    "held",
    "main",
    "parser",
    "plan",
    "run",
    "shown",
    "waiting_or_taken",
]


if __name__ == "__main__":  # pragma: no cover - each kind of work runs its own module
    sys.exit(2)
