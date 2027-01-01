"""A litigation task's sitting on the firm's workspace: its kind row (sitting_work_kinds.py ``LANE_JOBS``) and driver.

One waiting litigation task (the seat's litigation kind, ``litigation-status`` and its reports: a status list
asked for by email or queued by the weekday schedule, the deadlines report, a staff reassignment, the
discovery breakdown) is run here by the SAME task the seat's route ran, unchanged: ``python -m tasks litigate
<job dir>`` (runners/tasks/tasks/litigation/), with its stages, its gates (a value the file does not support
prints "Not in file", #4367), its filing and its read-back. Only its two doors differ:

* the firm's Smokeball through the seat (``TASKS_SEAT=workspace``, runners/tasks/tasks/workspace_seat.py: the
  listing, the mint and the https fetch as before, the connector's client and its folder and file writes run
  on the seat, which names the writer);
* its model calls through the workspace's root wrapper (``TASKS_MODEL_CLIENT=wrapper``, wrapper_api.py), so
  the task never holds the firm's key.

The sitting, in order:

1. the envelope kept in the task's home, then the take (``litigation_take``: the seat's row RUNNING with a
   ``workrunner`` reason, so the seat's own route never runs it too);
2. ``litigation_inputs``: the task file the seat's route would have written (the envelope, the slug, the
   month's spend and the firm's two caps), the firm's litigation settings, and the kind's state the first
   time this workspace runs a litigation task (each matter's last delivered values; kept here after), and
   that first time too the seat's store of paid text (``litigation_textcache``), so the first lists here do
   not pay again to read what the firm already paid for;
3. a list the cycle's allowance stops is held on the seat as the seat's route held it
   (``litigation_allowance``: SMD paged, the firm told nothing): ``could_not:list_allowance``;
4. the task run in a child, bounded by the sitting's wall: a run cut short goes on from its own staged state
   at the next sitting (``continue:<stages done>``);
5. its verdict handed to the kind's own report on the seat (``litigation_deliver``): the ending, SMD paged
   on a hold or a failure as before, the DELIVER wake that replies to the firm. A delivered list ends
   ``delivered``; a held or failed one ends ``could_not:<stage>`` (the seat has it, paged).

A list somebody ASKED for is not run so: it is a request of the workspace's roles, and ``build`` (below) is the
ready-made run that makes every one a request asks for, each in its own ``job/<its id>``. It runs the same task from the
envelope the seat settled for the list, to its own stop before it files (tasks/proof_mode.py): the files are built and checked, and nothing is saved, sent or marked. The
roles' own code saves them, once litigation_accept.py has said they are the ones built here. The task's closing step,
each matter's last delivered values, waits for that save (``commit``).

Nothing here names a firm, a matter or a value from a file.
"""

from __future__ import annotations

import base64
import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from document_deliverables import save
from document_deliverables.runs.ports.worker import Worker
from document_deliverables.support.work_kind_sitting import WorkKindTask
from document_deliverables.support.seat_calls import SeatCall
from document_deliverables.support.seat_errors import type_code
from document_deliverables.support.seat_home import write_whole
from document_deliverables.support.seat_take import SEAT_PAUSED, Pause, paused_s
from document_deliverables.support.sitting_end import read_ending
from workspace_broker import handed

ENVELOPE = "litigation-envelope.json"
#: The task dir the child runs in, under the task's home (``job.json``, ``envelope.json``, ``data/``).
TASK = "job"
#: The firm's litigation settings, laid out from the seat each sitting. Never ``inputs``: the agents' finish deletes a
#: delivered request's, and ``commit`` still needs these.
INPUTS = "litigation-settings"
DELIVERED = "delivered.json"
#: Beside the task homes: the kind's data on this workspace (its state and its store of paid text), kept
#: across tasks as the seat's ``/opt/data/tasks`` kept them.
DATA = "litigation-data"
#: Written in the state dir once the seat's state is laid there: never fetched again.
SEEDED = ".seeded-from-seat"
#: In a request's home: how each of its lists' last build ended, what it said, and each file it made, by the list's id.
BUILT = "litigation-built.json"
#: The rate card the task runner prices with (the one the workspace's direct calls use, direct_model.py).
PRICING = Path(__file__).resolve().parents[2] / "adapter" / "cost_telemetry" / "anthropic_pricing.json"
#: The child's endings, as ``jobs litigate`` writes them.
ENDINGS = ("delivered", "held", "failed")
#: How long before the sitting's wall the child is stopped, so the ending is recorded inside it.
MARGIN_S = 1800
#: The longest one ``build`` may take: it has no sitting's wall, and one stopped here goes on from where it was.
BUILD_WALL_S = 86_400.0
Run = Callable[..., Any]


def data_root(home: Path) -> Path:
    return home.parent / DATA


def state_dir(home: Path) -> Path:
    return data_root(home) / "litigation" / "state"


def textcache_dir(home: Path) -> Path:
    """The kind's store of paid text on this workspace: whole-file text and each page a model read, one home
    for both, as the page store's setting makes it on the seat."""
    return data_root(home) / "litigation" / "textcache"


def unpack(tar: Path, root: Path) -> int:
    """Each regular file of a gzipped tar written under ``root``, one by one: a member that is not a plain
    file (a link, a device, a folder) is skipped, and one whose path leaves ``root`` is refused. The count."""
    base, n = root.resolve(), 0
    with tarfile.open(tar, "r:gz") as got:
        for member in got:
            if not member.isfile():
                continue
            dest = (root / member.name).resolve()
            if base not in dest.parents:
                raise tarfile.TarError(f"a file path leaves the store: {member.name!r}")
            src = got.extractfile(member)
            if src is None:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            with src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)
            n += 1
    return n


def seed_textcache(seat: SeatCall, home: Path, task_id: str) -> dict[str, Any] | None:
    """The seat's store of paid text laid here once (``litigation_textcache``), so the first lists here do not
    pay again to read what the firm already paid for: ``{"files", "pages"}`` laid, ``{}`` when it was laid
    before, None when the copy failed (tried again next time; a list runs either way and then pays for what
    it reads, as a first run on the seat did)."""
    tc = textcache_dir(home)
    if (tc / SEEDED).is_file():
        return {}
    tc.mkdir(parents=True, exist_ok=True)
    tar = data_root(home) / ".textcache-from-seat.tar.gz"
    try:
        if not seat("litigation_textcache", {"task": task_id, "dest": str(tar)}).get("ok"):
            return None
        files = unpack(tar, tc)
        write_whole(tc / SEEDED, json.dumps({"at": time.time(), "files": files}))
    except (OSError, tarfile.TarError):
        return None
    finally:
        tar.unlink(missing_ok=True)
    pages = sum(1 for p in (tc / "pages").rglob("*") if p.is_file()) if (tc / "pages").is_dir() else 0
    return {"files": files, "pages": pages}


def seed_state(home: Path, files: Any, count: Any) -> bool:
    """The seat's kind state laid here once: True when this workspace holds all of it (laid now, or before).
    The marker is written only when every file the seat counted is laid, so a copy that failed or came over in
    part is never taken for the kind's state; nothing the seat holds means nothing to lay."""
    sd = state_dir(home)
    if (sd / SEEDED).is_file():
        return True
    if not isinstance(files, dict) or not isinstance(count, int) or isinstance(count, bool) or len(files) != count:
        return False
    try:
        lay_files(sd, files)
    except (OSError, ValueError):
        return False
    write_whole(sd / SEEDED, json.dumps({"at": time.time(), "files": count}))
    return True


#: Why a list is held when the workspace does not hold the kind's state the seat does (``run_litigation``).
STATE_NOT_SEEDED = "state_not_seeded"


def lay_files(root: Path, files: dict[str, str]) -> None:
    """Each ``relative path -> base64`` under ``root``; a path that leaves ``root`` is refused."""
    root.mkdir(parents=True, exist_ok=True)
    base = root.resolve()
    for rel, b64 in files.items():
        dest = (root / rel).resolve()
        if base not in dest.parents:
            raise ValueError(f"a file path leaves its folder: {rel!r}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(f".{dest.name}.tmp")
        tmp.write_bytes(base64.b64decode(b64))
        os.replace(tmp, dest)  # whole or not at all, as write_whole


def lay_out(home: Path, env: dict[str, Any], got: dict[str, Any], jd: Path | None = None) -> Path:
    """The task dir and the firm's settings from the seat's inputs, and the seat's state once. The task dir."""
    jd = jd or home / TASK
    (jd / "data").mkdir(parents=True, exist_ok=True)
    write_whole(jd / "job.json", json.dumps(got["task"], indent=1))
    write_whole(jd / "envelope.json", json.dumps(env))  # its limits stamp (task_measures.child_env)
    lay_files(home / INPUTS, dict(got.get("firm") or {}))
    state_dir(home).mkdir(parents=True, exist_ok=True)
    return jd


def child_env(home: Path, jd: Path, task_id: str, probe: str, doors: dict[str, str] | None = None) -> dict[str, str]:
    """The child's environment: the doors above, the kind's data dir, and the task's limits as the seat's
    route gave them (task_measures.child_env). ``doors``: a dry sitting's seat and model doors in their place
    (the seat's ``child_doors``, litigation_dry.py), so the child writes nothing and calls no model."""
    from tasks import budget, task_measures, seat, seat_bound  # pyright: ignore[reportMissingImports] - the task runner
    from tasks.litigation import manifest  # pyright: ignore[reportMissingImports] - the task runner
    from tasks.matter import store as page_store  # pyright: ignore[reportMissingImports] - the task runner
    from tasks.paid import session  # pyright: ignore[reportMissingImports] - the task runner

    del task_id  # the task file names it
    return {
        **os.environ,
        seat.SEAT_ENV: "workspace",
        seat_bound.CALL_ENV: seat_bound.WORKSPACE_MARK,  # the child's seat calls are this workspace's too
        seat.SEAT_PROBE_ENV: probe,
        session.CLIENT_ENV: "wrapper",
        budget.PRICING_ENV: str(PRICING),
        manifest.DATA_ENV: str(data_root(home)),
        page_store.ENV: str(textcache_dir(home)),  # the store of paid text, on as on every kind of work seat
        **task_measures.child_env(jd),
        **(doors or {}),
    }


def stages_done(jd: Path) -> int:
    """How many stages the task has finished (its own ``data/state.json``): the marker of a run cut short."""
    try:
        st = json.loads((jd / "data" / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    if not isinstance(st, dict):
        return 0
    return sum(1 for v in st.values() if isinstance(v, dict) and v.get("status") == "done")


def run_child(
    home: Path, jd: Path, task_id: str, probe: str, timeout_s: float, run: Run, doors: dict[str, str] | None = None
) -> dict[str, Any] | None:
    """The task, to its verdict; None when the wall stopped it first (it goes on at the next sitting). The stop before
    filing is an ending only of a run whose ``doors`` asked for it."""
    from tasks import proof_mode  # pyright: ignore[reportMissingImports] - the task runner

    ends = (*ENDINGS, proof_mode.OUTCOME) if proof_mode.PROOF_ENV in (doors or {}) else ENDINGS
    argv = [
        sys.executable, "-m", "tasks", "litigate", str(jd),
        "--inputs", str(home / INPUTS), "--state-dir", str(state_dir(home)),
    ]  # fmt: skip
    try:
        done = run(argv, capture_output=True, text=True, timeout=max(timeout_s, 1.0), check=False,
                   env=child_env(home, jd, task_id, probe, doors))  # fmt: skip
    except subprocess.TimeoutExpired:
        return None
    try:
        v = json.loads((jd / "verdict.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        lines = [ln for ln in str(done.stdout or "").splitlines() if ln.strip()]
        try:
            v = json.loads(lines[-1]) if lines else {}
        except ValueError:
            v = {}
    if not isinstance(v, dict) or v.get("verdict") not in ends:
        from tasks.litigation.reassign.write import no_verdict  # pyright: ignore[reportMissingImports] - the task runner

        v = no_verdict(jd, done.returncode)
    return v


def measures(seat: SeatCall, jd: Path, task_id: str) -> None:
    """The task's limits and measurements on its seat row, as the seat's route sent them (task_measures.send)."""
    from tasks import task_measures  # pyright: ignore[reportMissingImports] - the task runner, from this checkout

    got, limits = task_measures.measured(jd)
    if got or limits:
        seat(
            "measures",
            {"work_kind": "litigation", "task": task_id, "limits": limits, **({"measures": got} if got else {})},
        )


def ending_of(state: str, v: dict[str, Any]) -> str:
    if state == "delivered":
        return "delivered"
    where = str(v.get("stage") or state or "ended")
    return f"could_not:{''.join(c if c.isalnum() or c == '_' else '_' for c in where.lower())[:40]}"


def child_doors(seat: SeatCall) -> dict[str, str]:
    """A dry sitting's seat gives the child its dry doors (litigation_dry.py); a real seat has none to give."""
    doors_of = getattr(seat, "child_doors", None)
    got: Any = doors_of() if callable(doors_of) else None
    return {str(k): str(v) for k, v in got.items()} if isinstance(got, dict) else {}


def lay_scratch(seat: SeatCall, home: Path) -> None:
    """A dry sitting's seat (dry_sitting.py ``DrySeat``) lays the task's scratch first: the kind's data copied under its
    own out folder and the saved reads laid (litigation_dry.py); a real seat has no such hook."""
    prepare = getattr(seat, "prepare_litigation", None)
    if callable(prepare):
        prepare(home)


@contextlib.contextmanager
def alone(home: Path) -> Iterator[None]:
    """One litigation run at a time on this workspace, whoever started it: they share the kind's state. A second one
    waits. Each begins by marking what was delivered since the last (``commit``)."""
    data_root(home).mkdir(parents=True, exist_ok=True)
    with (data_root(home) / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        commit(home.parent)
        yield


def run_litigation(
    task_id: str,
    *,
    home: Path,
    seat: SeatCall,
    make_worker: Callable[[], Worker],
    cap_usd: float,
    envelope: dict[str, Any] | None = None,
    run: Run = subprocess.run,
    deadline: float | None = None,
) -> str:
    """One sitting of one litigation task. Returns the ending (bin/ops-coordinator-run reads it)."""
    del make_worker, cap_usd  # the task runs its own reads under its own caps (the firm's, from the seat)
    home.mkdir(parents=True, exist_ok=True)
    if (home / DELIVERED).is_file():
        return "already_delivered"
    lay_scratch(seat, home)
    if envelope is not None and not (home / ENVELOPE).is_file():
        write_whole(home / ENVELOPE, json.dumps(envelope))
    pause = Pause(lambda line: print(line, file=sys.stderr))
    while True:  # a pause is waited out here, with the lock let go: a request's own list may be built meanwhile
        asked_at = time.monotonic()
        with alone(home):
            taken = seat("litigation_take", {"task": task_id, "wait": False})
            code = taken.get("code") or taken.get("error")
            if taken.get("ok"):
                try:
                    return _sit(task_id, home, seat, run, deadline)
                except Held as why:  # waited out as a pause, whatever its word; its work until then was work
                    taken, code, asked_at = {"error": str(why)}, SEAT_PAUSED, time.monotonic()
        if not pause.again(code, asked_at):
            return f"take_{taken.get('error') or code}"


class Held(Exception):
    """A run the seat holds; its message is the word why (:func:`_paused`)."""


def _paused(v: dict[str, Any]) -> str:
    """The word of a run whose write the seat held (``seat_paused``, or its limit's word), or "". Nothing of that write
    was sent, and the task goes on from the stage it was in. Its verdict names the class that was raised: any class of
    a held write is one (tasks/workspace_seat.py ``hold_named``)."""
    from tasks import workspace_seat  # pyright: ignore[reportMissingImports] - the task runner

    said = re.match(r"unexpected: (\w+) at ", str(v.get("reason") or "")) if v.get("verdict") == "failed" else None
    kind = workspace_seat.hold_named(said[1]) if said else None
    return type_code(kind) if kind else ""


def _sit(task_id: str, home: Path, seat: SeatCall, run: Run, deadline: float | None) -> str:
    env = json.loads((home / ENVELOPE).read_text(encoding="utf-8"))
    got = seat("litigation_inputs", {"task": task_id, "with_state": not (state_dir(home) / SEEDED).is_file()})
    if not got.get("ok"):
        return read_ending("litigation", got.get("error"))
    if got.get("allowance"):
        held = seat("litigation_allowance", {"task": task_id})
        if not held.get("ok"):
            return f"litigation_{held.get('error')}"
        if held.get("held"):
            return "could_not:list_allowance"
    jd = lay_out(home, env, got)
    files = got.get("state")
    # Only the seat's own count says how much state it holds: an answer without one (a seat a release behind,
    # or a reply cut short) is never read as "none", so missing or empty state is never taken for the kind's.
    count = got.get("state_count")
    if not seed_state(home, files, count):
        # Never a list from empty state while the seat holds the kind's: that re-reads every matter at full
        # cost and loses what the last list carried. Held on the seat, SMD paged, the reply wakes as held.
        why = f"{STATE_NOT_SEEDED}: the seat holds {count} state files and the workspace could not lay them all"
        return ended(seat, home, task_id, {"verdict": "held", "stage": "state", "cents": 0, "reason": why})
    seed_textcache(seat, home, task_id)
    seat("litigation_progress", {"task": task_id, "marker": f"running_{stages_done(jd)}"})
    if deadline is None:
        from document_deliverables.support.seat_task import DELIVER_MARGIN_S, STARTED, WALL_S

        deadline = STARTED + WALL_S - DELIVER_MARGIN_S + paused_s()
    probe = str(getattr(seat, "probe", ""))
    v = run_child(home, jd, task_id, probe, deadline - time.monotonic(), run, child_doors(seat))
    measures(seat, jd, task_id)
    if v is None:
        return f"continue:stages_{stages_done(jd)}"
    if why := _paused(v):
        raise Held(why)
    return ended(seat, home, task_id, v)


def ended(seat: SeatCall, home: Path, task_id: str, v: dict[str, Any]) -> str:
    """A verdict handed to the kind's own report on the seat; the ending."""
    told = seat("litigation_deliver", {"task": task_id, "verdict": v})
    if not told.get("ok"):
        return f"litigation_{told.get('error')}"
    state = str(told.get("state") or ("delivered" if "ended delivered" in str(told.get("why") or "") else ""))
    end = ending_of(state, v)
    if end == "delivered":
        write_whole(home / DELIVERED, json.dumps({"job": task_id, "at": time.time()}))
    return end


class Stopped(Exception):
    """A list that was not made: why, on one line, and its whole cost so far where this start knows it."""

    def __init__(self, why: str, cents: int | None = None) -> None:
        super().__init__(why)
        self.cents = cents


def build(blocks: list[dict[str, Any]], *, home: Path, seat: SeatCall, run: Run = subprocess.run) -> tuple[int, str]:
    """The lists a request asked for (``blocks``, :func:`lists_of`), each built and checked in turn, nothing saved or
    marked: (0, what to hand back) or (1, why there is nothing to), one line either way: an agent is shown a run's last
    line only. One that stops keeps no other from being built. Started again after a stop, each goes on from its own staged state."""
    home.mkdir(parents=True, exist_ok=True)
    lay_scratch(seat, home)
    with alone(home):
        kept: dict[str, dict[str, Any]] = {}
        for b in blocks:  # a kill from here on leaves a stop, never the last build's files
            kept[b["id"]] = {"at": time.time(), "ended": "stopped", "say": "The run was cut short.", "files": []}
        write_whole(home / BUILT, json.dumps(kept))
        spent: list[int] = []
        for b in blocks:
            now = kept[b["id"]]
            try:
                made = _built(b["id"], b["envelope"], home, seat, run, spent)
                made["files"] = [{**f, "task": b["id"]} for f in made["files"]]
                now |= {**made, "ended": "finished", "say": _hand_back(made, b["id"])}
            except Stopped as why:
                now["say"] = f"Stopped, and nothing may be handed back: {' '.join(str(why).split())}"
                # The last word on the list's own record: it holds no place in the month's allowance.
                cents = {} if why.cents is None else {"cents": why.cents}
                if not seat("litigation_progress", {"task": b["id"], "marker": "stopped", **cents}).get("ok"):
                    now["say"] += " The seat could not be told that it stopped, or what it cost."
            write_whole(home / BUILT, json.dumps(kept))
        ends = kept.values()
        return int(any(k["ended"] != "finished" for k in ends)), " ".join(k["say"] for k in ends)


def lists_of(row: dict[str, Any]) -> list[dict[str, Any]]:
    """The lists among a request's tasks, each ``{"id": its own row in the kind's ledger, "envelope": what the seat
    settled, ...}``."""
    tasks = row.get("tasks") or handed.tasks_of(row.get("envelope") or {})  # the second: a seat not updated yet
    return [t for t in tasks if t["work_kind"] == WORK_KIND.work_kind]


def built(home: Path) -> dict[str, dict[str, Any]]:
    """How the last build of each list of a request ended, by the list's id (:data:`BUILT`)."""
    return json.loads((home / BUILT).read_text(encoding="utf-8")) if (home / BUILT).is_file() else {}


def _built(row: str, env: dict[str, Any], home: Path, seat: SeatCall, run: Run, spent: list[int]) -> dict[str, Any]:
    from tasks import proof_mode  # pyright: ignore[reportMissingImports] - the task runner

    jd = home / TASK / row
    # The seat opens the list's row in the kind's ledger on this first note; ``inputs`` refuses an id with none.
    if not seat("litigation_progress", {"task": row, "marker": f"running_{stages_done(jd)}"}).get("ok"):
        raise Stopped("the seat did not open the list's record. Start it again.")
    # Read as the dry sitting reads one: the workspace never takes a request's row.
    asked = {"task": row, "with_state": not (state_dir(home) / SEEDED).is_file(), "dry": True, "envelope": env}
    got = seat("litigation_inputs", asked)
    if not got.get("ok"):
        raise Stopped(f"the seat did not give the list its inputs ({got.get('error')}).")
    if got.get("allowance"):
        raise Stopped(str(got["allowance"]))
    lay_out(home, env, got, jd)
    if not seed_state(home, got.get("state"), got.get("state_count")):
        raise Stopped(f"{STATE_NOT_SEEDED}: the seat's record of the last lists could not all be laid here.")
    seed_textcache(seat, home, SEED)
    seat(
        "litigation_progress", {"task": row, "marker": f"running_{stages_done(jd)}"}
    )  # the first copy can take an hour
    before = _cents(jd, 0)
    (jd / "verdict.json").unlink(missing_ok=True)  # an earlier start's is never read as this one's
    doors = {**child_doors(seat), proof_mode.PROOF_ENV: "1"}
    v = run_child(home, jd, row, str(getattr(seat, "probe", "")), BUILD_WALL_S, run, doors)
    cents = _cents(jd, (v or {}).get("cents"))
    spent.append(cents - before)
    _own_cost(home, sum(spent) / 100)
    measures(seat, jd, row)
    finished = v is not None and v["verdict"] == proof_mode.OUTCOME
    if v is None or not finished:
        raise Stopped(str((v or {}).get("reason") or "the run ended without a word."), cents)
    totals = {k: v.get(k) or 0 for k in ("matters_total", "matters_reread", "flags_new")}
    named = v.get("counts") or {}
    # The whole cost so far, never what this start added: told twice, it counts once.
    told = {"task": row, "marker": "built", "cents": cents, "counts": {**totals, "counts": named}}
    if not seat("litigation_progress", told).get("ok"):
        raise Stopped("the seat could not be told what the run cost. Start it again: what is done is kept.", cents)
    folder = str(json.loads((jd / "job.json").read_text(encoding="utf-8"))["folder_name"])
    paths = [jd / "data" / "out" / str(f["name"]) for f in v["files"]]
    files = [{"path": str(p), "name": p.name, "folder_name": folder, "sha256": sha256(p)} for p in paths]
    return {"files": files, "counts": {**named, **totals}}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _hand_back(made: dict[str, Any], task: str) -> str:
    files = "; ".join(f'{f["path"]} in the folder "{f["folder_name"]}" (sha256 {f["sha256"]})' for f in made["files"])
    counts = ", ".join(f"{k} {n}" for k, n in sorted(made["counts"].items()))
    how = f'Hand back all of these as they are, each a new file with "task": "{task}"'
    return f"Built and checked. {how}: {files}. Counts: {counts}."


def _cents(jd: Path, reported: Any) -> int:
    from tasks import spend  # pyright: ignore[reportMissingImports] - the task runner

    return spend.recorded_cents(jd, "litigation", reported)


def _own_cost(home: Path, usd: float) -> None:
    """What this start added, for the request's own cost limit (document_deliverables/plumbing/ready_made.py)."""
    row, _, name = os.environ.get("OPS_SIDE_RUN", "").partition(" ")
    if row == home.name and name:
        write_whole(home / "worker-runs" / f"{name}.json", json.dumps({"total_cost_usd": max(usd, 0.0)}))


def commit(home_root: Path) -> None:
    """The task's closing step, once, for every request here whose built list the agents have delivered: each matter's
    last delivered values, which the next list goes by. In the order they were built. One that cannot be marked stops
    no list: it is tried again at the next, which until then reads those matters over."""
    done = [(json.loads(p.read_text(encoding="utf-8")), p) for p in home_root.glob(f"*/{BUILT}")]
    built = [(one["at"], n, name, kept, p) for kept, p in done for n, (name, one) in enumerate(kept.items())]
    for _at, _n, name, kept, path in sorted(built, key=lambda b: b[:3]):
        home = path.parent
        if kept[name]["ended"] != "finished" or kept[name].get("marked"):
            continue
        try:
            if not _delivered(home, name):
                continue
            _mark(home, home / TASK / name)
        except Exception as exc:  # noqa: BLE001 - said, and tried again; the list that waits is not this one
            print(f"{name}: its delivered list was not marked: {type(exc).__name__}: {exc}", file=sys.stderr)
            continue
        kept[name]["marked"] = True
        write_whole(path, json.dumps(kept))


def _delivered(home: Path, task: str) -> bool:
    """Whether the request's one reply went with this list's files: one built and not handed back was never the firm's."""
    record = save.load(home / save.SENT)
    for_tasks = {f.get("task") or "" for f in record.get("files") or []} if record else {""}
    return (home / DELIVERED).is_file() and bool(for_tasks & {task, ""})  # "": a request kept as one piece of work


def _mark(home: Path, jd: Path) -> None:
    from tasks.litigation import task  # pyright: ignore[reportMissingImports] - the task runner
    from tasks.litigation.discovery12.run import Discovery12Run  # pyright: ignore[reportMissingImports] - the same
    from tasks.litigation.run import LitigationRun  # pyright: ignore[reportMissingImports] - the same

    kinds: dict[str, Any] = {"status": LitigationRun, "discovery12": Discovery12Run}
    made = kinds.get(task.load(jd).report)
    if made is None:
        return  # a report that keeps nothing for the next one
    r = made(jd, inputs_dir=str(home / INPUTS), pricing=str(PRICING), state_dir=state_dir(home),
             textcache_dir=textcache_dir(home), log=lambda line: print(line, file=sys.stderr))  # fmt: skip
    r._stage("report", r._report)


WORK_KIND = WorkKindTask(
    work_kind="litigation", envelope_op="litigation_envelope", envelope_file=ENVELOPE, driver=run_litigation
)

#: The task id of the seat's reads with no task (tasks/litigation/workspace_task.py ``SEED``).
SEED = "seed"


def seed(seat: SeatCall, home_root: Path) -> tuple[int, dict[str, Any]]:
    """The seat's kind state and store of paid text laid on this workspace with no task and no model, before
    its first list, through the same seat calls a list's sitting makes. (exit code, counts): 0 when both are
    held here (laid now or before), 1 when either copy failed (nothing marked, tried again by the next seed or
    the next list, which is held rather than run from empty state)."""
    home = home_root / SEED  # a task's home beside the others: the kind's data is beside them too
    sd = state_dir(home)
    if (sd / SEEDED).is_file():
        state_ok, n = True, int(json.loads((sd / SEEDED).read_text(encoding="utf-8")).get("files") or 0)
    else:
        got = seat("litigation_state", {"task": SEED})
        n = got.get("state_count") if got.get("ok") else None
        state_ok = bool(got.get("ok")) and seed_state(home, got.get("state"), n)
    cache = seed_textcache(seat, home, SEED)
    counts = {"state_files": n if state_ok else None, "cache": "already" if cache == {} else cache}
    return (0 if state_ok and cache is not None else 1), counts


def main(argv: list[str] | None = None) -> int:
    """``python -m document_deliverables.support.litigation_sitting seed | build <row> | commit --seat-app <app> --repo
    <checkout> --home <dir>``, as ops on the firm's workspace (the workspace's own seat token and checkout).
    ``seed`` prints counts only; ``build`` its one line; ``commit`` nothing."""
    import argparse

    from tasks import budget  # pyright: ignore[reportMissingImports] - the task runner

    from document_deliverables.support.seat_calls import RealSeat

    ap = argparse.ArgumentParser(prog="python -m document_deliverables.support.litigation_sitting")
    ap.add_argument("verb", choices=["seed", "build", "commit"])
    ap.add_argument("row", nargs="?", default="")
    ap.add_argument("--seat-app", required=True)
    ap.add_argument("--repo", required=True, help="this workspace's checkout")
    ap.add_argument("--home", required=True, help="the workspace's task homes (~/workrunner)")
    a = ap.parse_args(argv)
    if (a.verb == "build") != bool(a.row):
        ap.error("build takes the request's row, and nothing else does")
    os.environ.setdefault(budget.PRICING_ENV, str(PRICING))  # what ``build`` prices a run cut short with
    root = Path(a.home)
    if a.verb == "commit":
        with alone(root / SEED):  # its first act
            return 0
    seat = RealSeat(a.seat_app, Path(a.repo), log=lambda line: print(line, file=sys.stderr))
    if a.verb == "seed":
        code, counts = seed(seat, root)
        print(json.dumps(counts, sort_keys=True))
        return code
    got = seat("handover_row", {"owed_id": a.row})
    blocks = [t for t in lists_of(got.get("row") or {}) if t["envelope"]]
    if not blocks:
        print(f"Nothing was started: {got.get('error') or 'the seat settled no list for this request'}.")
        return 1
    code, line = build(blocks, home=root / a.row, seat=seat)
    print(line)
    return code


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "BUILT",
    "SEED",
    "STATE_NOT_SEEDED",
    "build",
    "commit",
    "ended",
    "main",
    "seed",
    "seed_state",
    "seed_textcache",
    "DATA",
    "DELIVERED",
    "ENVELOPE",
    "INPUTS",
    "TASK",
    "WORK_KIND",
    "SEEDED",
    "child_env",
    "ending_of",
    "lay_out",
    "run_litigation",
    "stages_done",
    "state_dir",
]
