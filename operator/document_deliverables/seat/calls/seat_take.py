"""The seat calls every kind of work the firm's workspace takes shares: the take and its notes, the envelope, the
listing (mixed into seat_calls ``RealSeat`` through each kind's ops: seat_chron.py).

A kind of work the workspace runs keeps its waiting tasks on the seat; the workspace takes one, notes its progress,
gives it back, or ends it as a true could-not, through one root command in the tasks venv per kind of work
(runners/tasks/tasks/workspace_take.py, bound per kind of work: ``tasks.medchron.workspace_task``):

- ``take <task>``: the row RUNNING with a ``workrunner`` reason;
- ``progress <task> <marker> [--cents N]``: its stage note, with the task's recorded cost so far;
- ``release <task>``: given back to wait;
- ``end <task> could-not <reason_code> [--cents N]``: ended failed with a reason code;

each ``--by workrunner``, and each exits 0 done, 4 already so, 2 refused, or 3 failed partway (the same
command again finishes it: sent once more here). Every line is built in one function (``take_argv``).

A kind's own delivery (the chronology's record, a seat writer's record, runners/tasks/tasks/workspace_write.py) is a dry
run, then ``--confirm`` with the dry run's digest; ``confirmed_answer`` reads either answer.

While the client has the Operator paused the seat answers a take, and a writer's confirm, with the code
``seat_paused`` and starts nothing. That is no refusal of the task: the program waits and asks again (``Pause``).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from records_contract import plan_refusals

from bin.lib.seat_names import known_fields, task_file_paths
from document_deliverables.seat.calls.seat_errors import (
    CAUGHT,
    CRASHED,
    SeatUnreachable,
    call_seconds_left,
    error_code,
    extend_call_deadline,
    transport_codes,
)

#: Who every line names (``--by``): the workspace, the same on every command.
BY = "workrunner"
#: Exit codes: 0 done, 4 already so (nothing written), 2 refused (nothing written), 3 failed partway (the same
#: command again finishes it).
DONE, REFUSED, PARTWAY, ALREADY = 0, 2, 3, 4
#: The verbs every kind's take answers.
TAKE_VERBS = ("take", "progress", "release", "end")
#: A seat writer's exit when what it would write now is not what the workspace read (workspace_write.py).
CHANGED = 5
#: The seat's code while the client has the Operator paused (runners/tasks/tasks/work_kind_proof.py ``SEAT_PAUSED``).
SEAT_PAUSED = "seat_paused"
#: How long between two asks of a paused seat, and how many asks in a row may be lost on their way before the wait ends.
PAUSE_ASK_S, PAUSE_LOST_MOST = 120.0, 30
#: Set in a program the workspace started on its own (document_deliverables/coordinator/ready_made.py): no claim's wall stops it.
OWN_PROGRAM = "OPS_SIDE_RUN"
#: The seconds this process has waited on a paused seat, which are no part of its own working time.
_waited = [0.0]


def paused_s() -> float:
    """What a clock counted from this process's start adds for the time it waited on a paused seat."""
    return _waited[0]


class Pause:
    """One act's wait while the client has the Operator paused, for as long as that lasts. The time waited is given
    back to the task's own clocks (:func:`paused_s`, the call deadline). A task under a claim's wall cannot be given it:
    there the wait ends at the task's deadline. Hold no lock another task needs while waiting."""

    def __init__(self, log: Callable[[str], None]) -> None:
        self.log, self.seen, self.lost = log, False, 0

    def again(self, code: object, asked_at: float) -> bool:
        """Whether to ask again, once the wait is over: ``code`` is what the ask made at ``asked_at`` (monotonic)
        answered. An ask lost on its way ends no wait that has begun: a pause of days outlasts a release."""
        if code == SEAT_PAUSED:
            self.lost = 0
        elif self.seen and self.lost < PAUSE_LOST_MOST and str(code).split(":", 1)[0] in transport_codes():
            self.lost += 1
        else:
            return False
        own, left = bool(os.environ.get(OWN_PROGRAM)), call_seconds_left()
        if not own and (left is None or left <= PAUSE_ASK_S):
            return False
        if not self.seen:
            self.log("the Operator is paused on the seat: waiting for its resume")
        self.seen = True
        time.sleep(PAUSE_ASK_S)
        if own:
            spent = time.monotonic() - asked_at
            _waited[0] += spent
            extend_call_deadline(spent)
        return True


@dataclass(frozen=True)
class WorkKind:
    """One kind's binding: where its waiting envelope is read (a layout key, and the task dir's copy once a task has
    run), and, for a kind the workspace takes a task of, its seat command, the verbs it answers and the marker its
    stage note keeps."""

    queue: str
    task_dir: str
    module: str = ""
    verbs: tuple[str, ...] = ()
    marker: re.Pattern[str] = re.compile(r"(?!)")


def take_argv(layout: dict[str, str], work_kind: WorkKind, verb: str, task: str, *args: str) -> list[str]:
    """THE ONE PLACE the seat's command lines for a task the workspace holds are written, root, in the tasks
    venv, each ``--by workrunner``."""
    if verb not in work_kind.verbs:
        raise ValueError(f"not a verb of {work_kind.module}: {verb}")
    return [layout["TASKS_PYTHON"], "-m", work_kind.module, verb, task, *args, "--by", BY]


def cents_args(cents: int | None) -> list[str]:
    """``--cents N``: the task's recorded cost so far, on a progress note or a could-not (optional)."""
    return [] if cents is None else ["--cents", str(max(int(cents), 0))]


#: A seat released before its refusals carried a ``code`` says why in these fixed words of the seat's own
#: code (workspace_plan ``gate``/``run``, workspace_write ``waiting_or_taken``, workspace_take ``row_of``);
#: they are matched only to name the code, and never reach an ending.
_OLD_SEAT_WORDS = (
    ("only the work runner reads this way", "bad_by"),
    ("this seat runs no ", "no_lane"),
    ("there is no ", "no_job"),
    ("only a waiting task or one the workspace runs", "not_waiting"),
    ("only a waiting job or one the workspace runs", "not_waiting"),  # the release before
    ("has no envelope on this seat", "no_envelope"),
)


def refusal_code(got: dict[str, Any]) -> str:
    """A plan read's refusal as a fixed code from THE registry (records_contract/plan_refusals.py ``CODES``):
    the seat's own ``code`` if the registry holds it; a code it does not hold is ``unlabelled``, never passed
    through; a pre-code seat's refusal is named from its fixed words, else ``unlabelled``. The refusal's words
    never leave this function."""
    if "code" in got:
        return plan_refusals.known(got.get("code"))
    said = str(got.get("refused") or "")
    return next((c for words, c in _OLD_SEAT_WORDS if words in said), plan_refusals.UNLABELLED)


def answer_of(done: subprocess.CompletedProcess[bytes]) -> dict[str, Any]:
    """The one JSON line a command printed, or {}."""
    for line in reversed(done.stdout.decode("utf-8", "replace").splitlines()):
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return {}


def dry_unknown(done: subprocess.CompletedProcess[bytes]) -> dict[str, Any] | None:
    """A dry read the seat's release does not know yet (its reader's argparse refuses ``--dry`` on stderr, exit
    2, no JSON): the fixed code ``dry_read_unknown``, never an unreachable seat."""
    if done.returncode == REFUSED and (
        b"unrecognized arguments: --dry" in done.stderr or b"unrecognized arguments: --envelope" in done.stderr
    ):
        return {"ok": False, "error": "dry_read_unknown"}
    return None


def confirmed_answer(done: subprocess.CompletedProcess[bytes], already: tuple[str, ...]) -> dict[str, Any] | None:
    """The dry-run-then-confirm half every kind's delivery shares: ``already_delivered`` when the seat says the
    record is already the task's (exit 0 with "Nothing was written" and one of ``already``, or a refusal saying
    so), the exit code on any other refusal; None when the answer is the kind's own to read (exit 0)."""
    out = done.stdout.decode("utf-8", "replace")
    if (lost := unanswered(done)) is not None:
        return lost
    if done.returncode != DONE:
        said = done.stderr.decode("utf-8", "replace")
        hit = any(a in said for a in already)
        return {"ok": hit, "error": "already_delivered" if hit else f"deliver_exit_{done.returncode}"}
    if re.search(r"Nothing was written: (task|job)\b", out) and any(a in out for a in already):
        return {"ok": True, "error": "already_delivered"}
    return None


def written_answer(
    done: subprocess.CompletedProcess[bytes], already: tuple[str, ...], changed: str, extra: tuple[str, ...] = ()
) -> dict[str, Any]:
    """A kind's seat writer's answer (runners/tasks/tasks/workspace_write.py, dry run then ``--confirm <digest>
    --plan <plan>``): on a dry run its two digests (and the kind's own ``extra`` keys), ``ok`` on a confirm,
    ``already_delivered`` when the record is already the task's, ``changed`` (the kind's code for it) when the
    seat moved since the workspace read it (exit 5: nothing written)."""
    if done.returncode == CHANGED:
        return {"ok": False, "error": changed}
    got = answer_of(done)
    if done.returncode == DONE and got.get("already"):
        return {"ok": True, "error": "already_delivered"}
    shared = confirmed_answer(done, already)
    if shared is not None:
        return shared
    return {"ok": True, "digest": got.get("digest"), "plan": got.get("plan"), **{k: got.get(k) for k in extra}}


def never_answered(done: subprocess.CompletedProcess[bytes], got: dict[str, Any]) -> bool:
    """A take command whose answer never came back: no JSON line, an exit the take never gives (0, 2, 3, 4),
    and no Python traceback (the command crashing on the seat is the seat's own failure): the ssh connection
    failing, as while a release restarts the Machine (2026-12-14)."""
    seat_own = done.returncode in (DONE, REFUSED, PARTWAY, ALREADY)
    return not got and not seat_own and CRASHED not in done.stderr


def unanswered(done: subprocess.CompletedProcess[bytes]) -> dict[str, Any] | None:
    """A seat writer's answer that never came back (``never_answered``: the ssh connection dropped, as while a
    release restarts the Machine) as the seat out of reach, never as the writer's own exit: a dry run cut off
    by a restart read as ``deliver_exit_1`` and held a negotiation watch for a person (2026-12-15), where the
    workspace's rerun (seat_errors ``unreached_delivery``) asks the same delivery again. None otherwise."""
    if never_answered(done, answer_of(done)):
        return {"ok": False, "error": "seat_unreachable"}
    return None


class TakeOps:
    """The take's ops for any kind of work; mixed into RealSeat, which supplies ``_root``, ``_read_file``,
    ``_ssh_seat`` and ``layout``."""

    layout: dict[str, str]
    log: Callable[[str], None] = staticmethod(lambda _line: None)

    def work_kind_call(
        self, work_kind: WorkKind, verb: str, task: str, *args: str, wait: bool = True
    ) -> dict[str, Any]:
        """One take command's answer; with ``wait``, a paused seat's is waited out (:class:`Pause`)."""
        pause = Pause(self.log)
        while True:
            asked_at = time.monotonic()
            try:
                got = self._work_kind_asked(work_kind, verb, task, *args)
            except CAUGHT as exc:
                if not pause.again(error_code(exc), asked_at):
                    raise
                continue
            if not (wait and pause.again(got.get("code"), asked_at)):
                return got

    def _work_kind_asked(self, work_kind: WorkKind, verb: str, task: str, *args: str) -> dict[str, Any]:
        argv = take_argv(self.layout, work_kind, verb, task, *args)
        done = self._root(argv)  # type: ignore[attr-defined]
        if done.returncode == PARTWAY:
            done = self._root(argv)  # type: ignore[attr-defined] - the same command finishes a write cut short
        got = answer_of(done)
        if never_answered(done, got):
            raise SeatUnreachable(f"no {verb} answer from the seat")  # asked again through a restart (seat_calls)
        if done.returncode in (DONE, ALREADY):
            return {**got, "ok": True}
        if got.get("code") == SEAT_PAUSED:
            return {"ok": False, "error": f"{verb}_{SEAT_PAUSED}", "code": SEAT_PAUSED}
        why = "refused" if done.returncode == REFUSED else f"exit_{done.returncode}"
        return {"ok": False, "error": f"{verb.replace('-', '_')}_{why}"}

    def work_kind_take(self, work_kind: WorkKind, task: str, wait: bool = True) -> dict[str, Any]:
        return self.work_kind_call(work_kind, "take", task, wait=wait)

    def work_kind_progress(
        self, work_kind: WorkKind, task: str, marker: str, cents: int | None = None
    ) -> dict[str, Any]:
        """The stage note, with the task's recorded cost so far (the month budget sees a running task)."""
        if not work_kind.marker.match(marker):
            return {"ok": False, "error": "progress_not_a_marker"}  # never sent: the seat would refuse it
        return self.work_kind_call(work_kind, "progress", task, marker, *cents_args(cents))

    def work_kind_release(self, work_kind: WorkKind, task: str) -> dict[str, Any]:
        return self.work_kind_call(work_kind, "release", task)

    def work_kind_end(self, work_kind: WorkKind, task: str, code: str, cents: int | None = None) -> dict[str, Any]:
        return self.work_kind_call(work_kind, "end", task, "could-not", code, *cents_args(cents))

    def work_kind_envelope(self, work_kind: WorkKind, task: str) -> dict[str, Any]:
        """The task's waiting envelope, root: its queued copy alone. The copy its task dir keeps once the task was
        claimed is never a real read's (``lane_kept_envelope``): a task the seat's daemon claimed is never run
        again from it (review of #4608)."""
        data = self._read_file(f"{self.layout[work_kind.queue]}/{task}.json")  # type: ignore[attr-defined]
        if data is None:
            return {"ok": False, "error": "not_queued"}
        return {"ok": True, "task": known_fields(json.loads(data))}

    def _read_task_file(self, path: str) -> bytes | None:
        """A file in a task's own folder on the seat, by the folder's known name; None when the seat says it is under
        neither name (``seat_names``)."""
        found = (self._read_file(p) for p in task_file_paths(path))  # type: ignore[attr-defined]
        return next((data for data in found if data is not None), None)

    def work_kind_kept_envelope(self, work_kind: WorkKind, task: str) -> dict[str, Any]:
        """The copy a kind task's dir keeps once it was claimed. A dry sitting's read, or one a caller follows
        with the seat's own claim check (the kind's take answers the workspace holds the task)."""
        data = self._read_task_file(work_kind.task_dir.format(task=task, **self.layout))  # type: ignore[attr-defined]
        if data is None:
            return {"ok": False, "error": "not_queued"}
        return {"ok": True, "task": known_fields(json.loads(data))}

    def op_matter_listing(self, matter_id: str) -> dict[str, Any]:
        seat = self._ssh_seat()  # type: ignore[attr-defined]
        rows = [f for f in seat.list_files(matter_id) if not f.get("deleted")]
        # ``folder``: each file's folder path, as seat_order.py ``op_order_listing`` reads it (the bill rule reads it).
        folders = {str(f.get("id")): str(f.get("path") or "").strip("/") for f in seat.folder_tree(matter_id)}
        keep = ("id", "name", "ext", "size", "folderId")
        # ``updated``: the file's last change as the task runner's rows name it (seat/wire/seat.py ``normalize_file``:
        # ``modified``, else ``created``), never read under a key those rows do not have; ``created`` as it is;
        # ``modified`` alone, None when the system gave no change time (matter_copies keeps no read without one).
        return {"ok": True, "files": [{**{k: r.get(k) for k in keep}, "updated": r.get("modified") or r.get("created"),
                                       "modified": r.get("modified"),
                                       "created": r.get("created"), "folder": folders.get(str(r.get("folderId")), "")}
                                      for r in rows]}  # fmt: skip
