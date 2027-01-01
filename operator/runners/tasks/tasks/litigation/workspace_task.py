"""The firm's workspace takes a waiting litigation task from the seat, and gives it back.

    python -m tasks.litigation.workspace_task take <task_id> --by workrunner
    python -m tasks.litigation.workspace_task progress <task_id> <marker> --by workrunner [--cents N]
        [--counts JSON]
    python -m tasks.litigation.workspace_task release <task_id> --by workrunner
    python -m tasks.litigation.workspace_task end <task_id> could-not <reason_code> --by workrunner [--cents N]
    python -m tasks.litigation.workspace_task inputs <task_id> --by workrunner [--with-state] [--dry]   (read only)
    python -m tasks.litigation.workspace_task allowance <task_id> --by workrunner
    python -m tasks.litigation.workspace_task deliver <task_id> <verdict.json> --by workrunner
    python -m tasks.litigation.workspace_task textcache <job_id|seed> --by workrunner [--dry] > store.tar.gz   (read only)
    python -m tasks.litigation.workspace_task state <job_id|seed> --by workrunner [--dry]                (read only)

Root only, on the seat, with the tasks venv's python. Each prints one JSON line and exits 0 (done), 4
(already so: an idempotent repeat, nothing written), 2 (refused, nothing written) or 3 (a write failed
partway; the same command again finishes it).

WHY (2026-12-12, the Captain: the old runner removed completely). The litigation status list was the last
kind the seat's own task runner ran as a child. The firm's workspace now runs the same task, unchanged
(``tasks litigate`` and its stages, gates and filing), reading the firm's Smokeball through the seat
(``tasks/workspace_seat.py``) and its model through the workspace's wrapper; the seat keeps the request,
the ledger, the allowance, the record of the ending and the reply, as for every other kind. A task the old
route ran held on one item; this route runs the code that prints "Not in file" instead (#4367).

The take, progress, release and end are every kind's (``tasks.workspace_take``); this module binds them to
the litigation kind of work:

* the WAITING ROW is ``queued`` (the broker's ``litigation_task_submit`` queues a request or the weekday
  schedule's run), and the release edge ``running -> queued`` is the ledger's ``RELEASE_EDGE``
  (``workspace_broker/litigation_ledger.py``), admitted only off a ``workrunner`` reason;
* a stage note keeps 40 characters (the ledger's ``stage`` column).

``inputs`` is what the workspace runs the task from, read on the seat and never written: the task file the
seat's own route would have written (``LitigationWorkKind.job_doc``: the envelope, the slug, the month's spend
and the firm's two caps), the firm's litigation settings (sent whole so the workspace loads them with the
kind's own loader), whether the cycle's list allowance stops this list (``_allowance_reason``), and with
``--with-state`` the kind's state (each matter's last delivered values), which the workspace keeps from its
first task on. ``--dry`` (a $0 dry sitting of the workspace, document_deliverables/support/dry_sitting.py, which never
takes a task) reads any task the ledger holds without the take, still read only and still the workspace's own.
``allowance`` records that stop exactly as the seat's route did (held, SMD paged, the firm told
nothing). ``deliver`` hands the run's verdict to the kind's own report (``LitigationWorkKind._report``): the
ledger's ending, SMD paged on a hold or a failure, and the DELIVER wake that replies to the firm.
"""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path
from typing import Any, Callable

from records_contract import both_names

from .. import daemon as daemon_mod, litigation_work_kind, seat_config, smd_stop, task_lock, verdict as verdict_mod
from .. import workspace_take as wt
from ..hand_delivery import Refused
from ..matter import store as page_store
from ..workspace_take import ALREADY, DONE, PARTWAY, PREFIX, REFUSED, STATE, Already

#: The broker's waiting state for a litigation task (``litigation_ledger.STATES``).
WAITING = "queued"
#: The longest stage note a litigation row carries (the ledger's ``stage`` column).
MARKER_MAX = 40
#: The most bytes ``inputs`` sends of the firm's settings, and of the kind's state: more is refused, never cut.
SETTINGS_MOST = 16 * 1024 * 1024
STATE_MOST = 256 * 1024 * 1024
#: The task id of a kind-wide read with no task (``state``, ``textcache``): the workspace's seed before its first list.
SEED = "seed"
#: The verbs this kind answers beside every kind's take (``workspace_take.VERBS``); the workspace binds the same set
#: (document_deliverables/support/seat_litigation.py ``LITIGATION``), and a test holds them equal.
EXTRA_VERBS = ("inputs", "allowance", "deliver", "textcache", "state")
#: The child's exit code for each verdict (``tasks/__main__.py`` ``_cmd_litigate``), as the kind reports it.
EXIT = {"delivered": 0, "held": 1, "failed": 2}

BINDING = wt.Binding(
    noun="litigation",
    waiting=WAITING,
    marker_max=MARKER_MAX,
    debit_now=False,
    keep_fields=("attempts", "cents"),
    env=(
        daemon_mod.SOCKET_ENV,
        seat_config.SLUG_VAR,
        daemon_mod.RUN_DIR_ENV,
        litigation_work_kind.QUEUE_ENV,
        litigation_work_kind.INPUTS_ENV,
        litigation_work_kind.STATE_ENV,
        page_store.ENV,
    ),
)


def build() -> Any:
    """The litigation kind of work as the seat runs it, or None when the seat runs none."""
    return litigation_work_kind.build_work_kind(daemon_mod.build())


def take(d: Any, task_id: str, *, by: str) -> dict[str, Any]:
    return wt.take(d, task_id, by=by, b=BINDING)


def progress(
    d: Any, task_id: str, *, by: str, marker: str, cents: int | None = None, counts: dict[str, Any] | None = None
) -> dict[str, Any]:
    """A taken task's stage note and cost; or, for a list the workspace was handed (``job_id`` is its own id on the
    request's handed row, nothing to take), its build's: the first opens its ledger row, ``cents`` is the list's
    total so far (all that a note after the request ended adds), ``counts`` what a finished build counted."""
    row = d.broker.status(task_id)
    if row is not None and not (row.get("row") or {}).get("handed"):
        if counts is not None:
            raise Refused("--counts is a handed request's only; a taken task's delivery carries its counts")
        return wt.progress(d, task_id, by=by, marker=marker, b=BINDING, cents=cents)
    if by != PREFIX or not BINDING.marker().match(marker):
        raise Refused(f"a handed request's note is the workspace's ({PREFIX}), with a plain marker")
    wt.cents_ok(cents)
    spent = {"cents": cents} if cents is not None else {}
    d.broker.record(task_id, "running", {**(counts or {}), "stage": marker, **spent})
    return {"ok": True, "task_id": task_id, "marker": marker, **spent}


def _counts(raw: str) -> dict[str, Any]:
    got = json.loads(raw)
    if not isinstance(got, dict):
        raise ValueError("--counts must be one JSON object")
    return got


def release(d: Any, task_id: str, *, by: str) -> dict[str, Any]:
    return wt.release(d, task_id, by=by, b=BINDING)


def end(d: Any, task_id: str, *, by: str, code: str, cents: int | None = None) -> dict[str, Any]:
    return wt.end(d, task_id, by=by, code=code, b=BINDING, cents=cents)


def files_of(root: Path, most: int, what: str) -> dict[str, str]:
    """Every regular file under ``root``, by its path relative to it, base64; refused past ``most`` bytes."""
    out, total = {}, 0
    for p in sorted(root.rglob("*")) if root.is_dir() else []:
        if not p.is_file():
            continue
        data = p.read_bytes()
        total += len(data)
        if total > most:
            raise Refused(f"the {what} under {root} is larger than {most} bytes; nothing was sent")
        out[p.relative_to(root).as_posix()] = base64.b64encode(data).decode("ascii")
    return out


def _taken(d: Any, task_id: str, by: str) -> dict[str, Any]:
    """The row of a task ``by`` holds now (running, a ``workrunner`` reason). Raises Refused."""
    row, _st = wt.mine(d, task_id, by, BINDING)
    if not wt.ours(row):
        raise Refused(f"task {task_id} is {row.get('state')}; only the workspace's running take is read or ended here")
    return row


def _readable(d: Any, task_id: str, by: str, dry: bool) -> None:
    """A task's read is the workspace's own running take; or, ``dry``, any task the ledger holds, for the
    workspace's dry sitting, which never takes one (nothing is written either way). Raises Refused."""
    if not dry:
        _taken(d, task_id, by)
        return
    if by != wt.PREFIX:
        raise Refused(f"a dry read is the firm's workspace's ({wt.PREFIX}) only")
    wt.row_of(d, task_id, BINDING)


def _dry_envelope(d: Any, task_id: str) -> dict[str, Any]:
    """A task's envelope for a dry read: its task dir's copy once taken, else the queue's (never taken). Raises
    OSError or ValueError when neither can be read."""
    for path in (Path(d.task_dir(task_id)) / "envelope.json", Path(d.queue) / f"{task_id}.json"):
        if path.is_file():
            got = both_names.read_json(path)
            if not isinstance(got, dict):
                raise ValueError("the envelope is not an object")
            return got
    raise OSError(f"no envelope of task {task_id} in its job dir or the queue")


def inputs(
    d: Any,
    task_id: str,
    *,
    by: str,
    with_state: bool = False,
    dry: bool = False,
    envelope: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """What the workspace runs a taken task from (``dry``: any task, for a dry sitting; ``envelope``: with ``dry``
    only, the one the workspace hands it for a list inside a request, which the seat keeps no envelope of).
    Read only. Raises Refused."""
    from . import firm as firm_mod

    _readable(d, task_id, by, dry)
    try:
        firm_mod.load(d.inputs_dir)
    except firm_mod.LitigationConfigError as exc:
        raise Refused(f"the firm's litigation settings are not usable: {exc}") from exc
    try:
        handed = envelope if dry and envelope else None
        given = {"envelope": handed or _dry_envelope(d, task_id)} if dry else {}  # a task never taken: its queue copy
        doc = d.task_doc(task_id, **given)
        allowance = d._allowance_reason(task_id, **given)
    except (OSError, ValueError) as exc:
        raise Refused(f"task {task_id}'s file could not be read: {exc}") from exc
    out: dict[str, Any] = {
        "ok": True,
        "task_id": task_id,
        "job": doc,
        "firm": files_of(Path(firm_mod.resolve_dir(d.inputs_dir)), SETTINGS_MOST, "litigation settings"),
        "allowance": allowance,
    }
    if with_state:
        out["state"] = _state_files(d)
        out["state_count"] = len(out["state"])  # what the workspace must lay before it runs from it
    return out


def _work_kind_read(d: Any, task_id: str, by: str, dry: bool = False) -> None:
    """A kind-wide read (the kind's state, its store of paid text) is for the workspace's own take, or with
    ``SEED`` for no task at all: the workspace laying both before its first list (litigation_sitting ``seed``).
    Read only either way. Raises Refused."""
    if task_id == SEED:
        if by != wt.PREFIX:
            raise Refused(f"the no-task read is the firm's workspace's ({wt.PREFIX}) only")
        return
    _readable(d, task_id, by, dry)


def _state_files(d: Any) -> dict[str, str]:
    return files_of(Path(d.state_dir or ""), STATE_MOST, "litigation state") if d.state_dir else {}


def state(d: Any, task_id: str, *, by: str, dry: bool = False) -> dict[str, Any]:
    """The kind's state (each matter's last delivered values), every file, and how many: read only."""
    _work_kind_read(d, task_id, by, dry)
    files = _state_files(d)
    return {"ok": True, "state": files, "state_count": len(files)}


def textcache(d: Any, task_id: str, *, by: str, out: Any, dry: bool = False) -> int:
    """The kind's store of paid text (``textcache.cache_dir``, as the kind runs it) written to ``out`` as one
    gzipped tar, so the workspace's first tasks do not pay again to read what the firm already paid for. Read
    only; the workspace's own take, or ``SEED``. Returns the number of files sent. Raises Refused."""
    import tarfile

    _work_kind_read(d, task_id, by, dry)
    root = Path(d.textcache_dir or "")
    n = 0
    with tarfile.open(fileobj=out, mode="w|gz") as tar:
        for p in sorted(root.rglob("*")) if d.textcache_dir and root.is_dir() else []:
            if p.is_file() and not p.is_symlink():
                tar.add(p, arcname=p.relative_to(root).as_posix(), recursive=False)
                n += 1
    return n


def allowance(d: Any, task_id: str, *, by: str) -> dict[str, Any]:
    """The cycle's list allowance stops this list: held before anything is spent, as the seat's route holds
    it (SMD paged ``limit_held``, the firm told nothing). ``held`` None: the allowance does not stop it."""
    _taken(d, task_id, by)
    with task_lock.held(d.task_dir(task_id)):  # as ``deliver``: never beside the seat's own finish
        state = d._allowance_hold(task_id)
        if state == "deferred":
            raise Refused(f"the broker could not meter task {task_id}'s list allowance; nothing was written")
        _ended(d, task_id, "held by its list allowance")
    return {"ok": True, "task_id": task_id, "held": state}


def _ended(d: Any, task_id: str, why: str) -> None:
    """A list whose attempt ended (its daemon state stamped ``finished_at``) leaves no queue copy behind."""
    if d._daemon_state(task_id).get("finished_at") is not None:
        smd_stop.set_aside_queue_copy(d, task_id, f"{why} in the firm's workspace")


def deliver(d: Any, task_id: str, verdict_path: str, *, by: str) -> dict[str, Any]:
    """The run's verdict, recorded by the kind's own report: the ending, SMD paged on a hold or a failure,
    and the DELIVER wake that replies to the firm. Once: a task whose ending is already recorded is Already. One
    whose row ended and was cut short before its state and wake is finished here when this verdict is the row's own
    ending with the row's own files, and refused when it is not. The task's lock is held throughout, so the seat's
    own finish (``workspace_take.finish_ended``) never runs beside it."""
    if not d.task_dir(task_id).is_dir():
        _taken(d, task_id, by)  # refused, in its own words
    with task_lock.held(d.task_dir(task_id)):
        return _deliver(d, task_id, verdict_path, by=by)


def _saved(row: dict[str, Any]) -> tuple[Any, ...]:
    """An ending and what it saved, as the ledger row or a verdict names it: the state, the folder, each file."""
    files = [f for f in row.get("files") or [] if isinstance(f, dict)]
    named = sorted((str(f.get("name") or ""), f.get("size"), str(f.get("sha256") or "")) for f in files)
    return row.get("state") or row.get("verdict"), row.get("folder_id") or None, named


def _deliver(d: Any, task_id: str, verdict_path: str, *, by: str) -> dict[str, Any]:
    st = d._daemon_state(task_id)
    if st.get("state") in EXIT and st.get("finished_at"):
        raise Already(f"task {task_id} already ended {st.get('state')}")
    row, _st = wt.mine(d, task_id, by, BINDING)
    if row.get("state") not in EXIT:
        _taken(d, task_id, by)
    try:
        v = json.loads(Path(verdict_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Refused(f"the verdict could not be read: {exc}") from exc
    if not isinstance(v, dict) or v.get("verdict") not in EXIT:
        raise Refused("the verdict names no ending (delivered, held or failed)")
    if row.get("state") in EXIT:
        kept = json.loads((row.get("row") or {}).get("delivery_json") or "{}")
        if _saved({**row, "files": kept.get("files")}) != _saved(v):
            raise Refused(f"job {task_id} is {row['state']} already, and not with this verdict's files")
        if not wt.settled(d, task_id, row):
            d.finish_taken(task_id, row)
        return {"ok": True, "task_id": task_id, "state": row["state"]}
    verdict_mod.write(d.task_dir(task_id), json.dumps(v))
    state = d._report(task_id, EXIT[str(v["verdict"])], "")
    _ended(d, task_id, f"ended {state}")
    return {"ok": True, "task_id": task_id, "state": state}


def _stdin_envelope(a: Any) -> dict[str, Any] | None:
    """The envelope on stdin, for ``inputs --dry --envelope-stdin`` only; refused (ValueError) when it is not one
    JSON object, or asked for outside a dry read."""
    if not getattr(a, "envelope_stdin", False):
        return None
    if not getattr(a, "dry", False):
        raise ValueError("--envelope-stdin is a dry read's only")
    got = json.loads(sys.stdin.read())
    if not isinstance(got, dict):
        raise ValueError("--envelope-stdin must be one JSON object")
    return got


def run(d: Any, act: Callable[[Any], Any]) -> int:
    return wt.run(d, act, BINDING)


def main(argv: list[str] | None = None) -> int:
    ap, verbs = wt.parser(
        "tasks.litigation.workspace_task",
        (__doc__ or "").split("\n\n")[0],
        EXTRA_VERBS,
    )
    verbs["inputs"].add_argument("--with-state", action="store_true")
    verbs["inputs"].add_argument(
        "--envelope-stdin", action="store_true",
        help="with --dry: the task's envelope, one JSON object on stdin",
    )  # fmt: skip
    for verb in ("inputs", "state", "textcache"):
        verbs[verb].add_argument("--dry", action="store_true", help="a dry sitting's read: any task, never taken")
    verbs["deliver"].add_argument("verdict")
    verbs["progress"].add_argument("--counts", type=_counts, help="a handed request's finished build: its counts")
    a = ap.parse_args(argv)
    by = a.by.strip()
    if a.verb == "textcache":  # the stream is the whole of stdout: no JSON line after it; the count on stderr
        wt.daemon_env(BINDING)
        try:
            d = build()
            if d is None:
                raise Refused("this seat has no litigation kind running; nothing was sent")
            print(
                json.dumps({"ok": True, "files": textcache(d, a.task_id, by=by, out=sys.stdout.buffer, dry=a.dry)}),
                file=sys.stderr,
            )
        except (Refused, ValueError, OSError) as exc:
            print(json.dumps({"ok": False, "error": "refused", "why": str(exc)}), file=sys.stderr)
            return REFUSED
        return DONE
    acts = {
        **wt.acts(a, BINDING),
        "progress": lambda d: progress(d, a.task_id, by=by, marker=a.marker, cents=a.cents, counts=a.counts),
        "inputs": lambda d: inputs(
            d,
            a.task_id,
            by=by,
            with_state=bool(getattr(a, "with_state", False)),
            dry=bool(getattr(a, "dry", False)),
            envelope=_stdin_envelope(a),
        ),  # fmt: skip
        "allowance": lambda d: allowance(d, a.task_id, by=by),
        "state": lambda d: state(d, a.task_id, by=by, dry=bool(getattr(a, "dry", False))),
        "deliver": lambda d: deliver(d, a.task_id, getattr(a, "verdict", ""), by=by),
    }
    wt.daemon_env(BINDING)
    return run(build(), acts[a.verb])


__all__ = [
    "ALREADY",
    "Already",
    "BINDING",
    "DONE",
    "EXIT",
    "EXTRA_VERBS",
    "MARKER_MAX",
    "PARTWAY",
    "PREFIX",
    "REFUSED",
    "Refused",
    "STATE",
    "SEED",
    "WAITING",
    "allowance",
    "build",
    "deliver",
    "end",
    "files_of",
    "inputs",
    "main",
    "progress",
    "release",
    "state",
    "take",
    "textcache",
]


if __name__ == "__main__":
    sys.exit(main())
