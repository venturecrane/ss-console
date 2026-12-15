"""A litigation job's sitting on the firm's workspace: its lane row (sitting_lanes.py ``LANE_JOBS``) and driver.

One waiting litigation job (the seat's litigation lane, ``litigation-status`` and its reports: a status list
asked for by email or queued by the weekday schedule, the deadlines report, a staff reassignment, the
discovery breakdown) is run here by the SAME job the seat's route ran, unchanged: ``python -m jobs litigate
<job dir>`` (runners/jobs/jobs/litigation/), with its stages, its gates (a value the file does not support
prints "Not in file", #4367), its filing and its read-back. Only its two doors differ:

* the firm's Smokeball through the seat (``JOBS_SEAT=workspace``, runners/jobs/jobs/workspace_seat.py: the
  listing, the mint and the https fetch as before, the connector's client and its folder and file writes run
  on the seat, which names the writer);
* its model calls through the workspace's root wrapper (``JOBS_MODEL_CLIENT=wrapper``, wrapper_api.py), so
  the job never holds the firm's key.

The sitting, in order:

1. the envelope kept in the job's home, then the take (``litigation_take``: the seat's row RUNNING with a
   ``workrunner`` reason, so the seat's own route never runs it too);
2. ``litigation_inputs``: the job file the seat's route would have written (the envelope, the slug, the
   month's spend and the firm's two caps), the firm's litigation settings, and the lane's state the first
   time this workspace runs a litigation job (each matter's last delivered values; kept here after), and
   that first time too the seat's store of paid text (``litigation_textcache``), so the first lists here do
   not pay again to read what the firm already paid for;
3. a list the cycle's allowance stops is held on the seat as the seat's route held it
   (``litigation_allowance``: SMD paged, the firm told nothing): ``could_not:list_allowance``;
4. the job run in a child, bounded by the sitting's wall: a run cut short goes on from its own staged state
   at the next sitting (``continue:<stages done>``);
5. its verdict handed to the lane's own report on the seat (``litigation_deliver``): the ending, SMD paged
   on a hold or a failure as before, the DELIVER wake that replies to the firm. A delivered list ends
   ``delivered``; a held or failed one ends ``could_not:<stage>`` (the seat has it, paged).

Nothing here names a firm, a matter or a value from a file.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from workrunner.ports.worker import Worker
from workrunner_adapters.lane_sitting import LaneJob
from workrunner_adapters.seat_calls import SeatCall
from workrunner_adapters.seat_home import write_whole
from workrunner_adapters.sitting_end import read_ending

ENVELOPE = "litigation-envelope.json"
#: The job dir the child runs in, under the job's home (``job.json``, ``envelope.json``, ``data/``).
JOB = "job"
#: The firm's litigation settings, laid out from the seat each sitting.
INPUTS = "inputs"
DELIVERED = "delivered.json"
#: Beside the job homes: the lane's data on this workspace (its state and its store of paid text), kept
#: across jobs as the seat's ``/opt/data/jobs`` kept them.
DATA = "litigation-data"
#: Written in the state dir once the seat's state is laid there: never fetched again.
SEEDED = ".seeded-from-seat"
#: The rate card the jobs runner prices with (the one the workspace's direct calls use, direct_model.py).
PRICING = Path(__file__).resolve().parents[1] / "adapter" / "cost_telemetry" / "anthropic_pricing.json"
#: The child's endings, as ``jobs litigate`` writes them.
ENDINGS = ("delivered", "held", "failed")
#: How long before the sitting's wall the child is stopped, so the ending is recorded inside it.
MARGIN_S = 1800
Run = Callable[..., Any]


def data_root(home: Path) -> Path:
    return home.parent / DATA


def state_dir(home: Path) -> Path:
    return data_root(home) / "litigation" / "state"


def textcache_dir(home: Path) -> Path:
    """The lane's store of paid text on this workspace: whole-file text and each page a model read, one home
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


def seed_textcache(seat: SeatCall, home: Path, job_id: str) -> dict[str, Any] | None:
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
        if not seat("litigation_textcache", {"job": job_id, "dest": str(tar)}).get("ok"):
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
    """The seat's lane state laid here once: True when this workspace holds all of it (laid now, or before).
    The marker is written only when every file the seat counted is laid, so a copy that failed or came over in
    part is never taken for the lane's state; nothing the seat holds means nothing to lay."""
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


#: Why a list is held when the workspace does not hold the lane's state the seat does (``run_litigation``).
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


def lay_out(home: Path, env: dict[str, Any], got: dict[str, Any]) -> Path:
    """The job dir and the firm's settings from the seat's inputs, and the seat's state once. The job dir."""
    jd = home / JOB
    (jd / "data").mkdir(parents=True, exist_ok=True)
    write_whole(jd / "job.json", json.dumps(got["job"], indent=1))
    write_whole(jd / "envelope.json", json.dumps(env))  # its limits stamp (job_measures.child_env)
    lay_files(home / INPUTS, dict(got.get("firm") or {}))
    state_dir(home).mkdir(parents=True, exist_ok=True)
    return jd


def child_env(home: Path, jd: Path, job_id: str, probe: str, doors: dict[str, str] | None = None) -> dict[str, str]:
    """The child's environment: the doors above, the lane's data dir, and the job's limits as the seat's
    route gave them (job_measures.child_env). ``doors``: a dry sitting's seat and model doors in their place
    (the seat's ``child_doors``, litigation_dry.py), so the child writes nothing and calls no model."""
    from jobs import budget, job_measures, seat, seat_bound  # pyright: ignore[reportMissingImports] - the jobs runner
    from jobs.litigation import manifest  # pyright: ignore[reportMissingImports] - the jobs runner
    from jobs.matter import store as page_store  # pyright: ignore[reportMissingImports] - the jobs runner
    from jobs.paid import session  # pyright: ignore[reportMissingImports] - the jobs runner

    del job_id  # the job file names it
    return {
        **os.environ,
        seat.SEAT_ENV: "workspace",
        seat_bound.CALL_ENV: seat_bound.WORKSPACE_MARK,  # the child's seat calls are this workspace's too
        seat.SEAT_PROBE_ENV: probe,
        session.CLIENT_ENV: "wrapper",
        budget.PRICING_ENV: str(PRICING),
        manifest.DATA_ENV: str(data_root(home)),
        page_store.ENV: str(textcache_dir(home)),  # the store of paid text, on as on every lane seat
        **job_measures.child_env(jd),
        **(doors or {}),
    }


def stages_done(jd: Path) -> int:
    """How many stages the job has finished (its own ``data/state.json``): the marker of a run cut short."""
    try:
        st = json.loads((jd / "data" / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    if not isinstance(st, dict):
        return 0
    return sum(1 for v in st.values() if isinstance(v, dict) and v.get("status") == "done")


def run_child(
    home: Path, jd: Path, job_id: str, probe: str, timeout_s: float, run: Run, doors: dict[str, str] | None = None
) -> dict[str, Any] | None:
    """The job, to its verdict; None when the wall stopped it first (it goes on at the next sitting)."""
    argv = [
        sys.executable, "-m", "jobs", "litigate", str(jd),
        "--inputs", str(home / INPUTS), "--state-dir", str(state_dir(home)),
    ]  # fmt: skip
    try:
        done = run(argv, capture_output=True, text=True, timeout=max(timeout_s, 1.0), check=False,
                   env=child_env(home, jd, job_id, probe, doors))  # fmt: skip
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
    if not isinstance(v, dict) or v.get("verdict") not in ENDINGS:
        v = {
            "verdict": "failed",
            "stage": None,
            "reason": f"no_verdict: the runner exited {done.returncode} without a verdict",
        }
    return v


def measures(seat: SeatCall, jd: Path, job_id: str) -> None:
    """The job's limits and measurements on its seat row, as the seat's route sent them (job_measures.send)."""
    from jobs import job_measures  # pyright: ignore[reportMissingImports] - the jobs runner, from this checkout

    got, limits = job_measures.measured(jd)
    if got or limits:
        seat("measures", {"lane": "litigation", "job": job_id, "limits": limits, **({"measures": got} if got else {})})


def ending_of(state: str, v: dict[str, Any]) -> str:
    if state == "delivered":
        return "delivered"
    where = str(v.get("stage") or state or "ended")
    return f"could_not:{''.join(c if c.isalnum() or c == '_' else '_' for c in where.lower())[:40]}"


def run_litigation(
    job_id: str,
    *,
    home: Path,
    seat: SeatCall,
    make_worker: Callable[[], Worker],
    cap_usd: float,
    envelope: dict[str, Any] | None = None,
    run: Run = subprocess.run,
    deadline: float | None = None,
) -> str:
    """One sitting of one litigation job. Returns the ending (bin/ops-workrunner-run reads it)."""
    del make_worker, cap_usd  # the job runs its own reads under its own caps (the firm's, from the seat)
    home.mkdir(parents=True, exist_ok=True)
    if (home / DELIVERED).is_file():
        return "already_delivered"
    # A dry sitting's seat (dry_sitting.py ``DrySeat``) lays the job's scratch first: the lane's data copied
    # under its own out folder and the saved reads laid (litigation_dry.py); a real seat has no such hook.
    prepare = getattr(seat, "prepare_litigation", None)
    if callable(prepare):
        prepare(home)
    if envelope is not None and not (home / ENVELOPE).is_file():
        write_whole(home / ENVELOPE, json.dumps(envelope))
    env = json.loads((home / ENVELOPE).read_text(encoding="utf-8"))
    taken = seat("litigation_take", {"job": job_id})
    if not taken.get("ok"):
        return f"take_{taken.get('error')}"
    got = seat("litigation_inputs", {"job": job_id, "with_state": not (state_dir(home) / SEEDED).is_file()})
    if not got.get("ok"):
        return read_ending("litigation", got.get("error"))
    if got.get("allowance"):
        held = seat("litigation_allowance", {"job": job_id})
        if not held.get("ok"):
            return f"litigation_{held.get('error')}"
        if held.get("held"):
            return "could_not:list_allowance"
    jd = lay_out(home, env, got)
    files = got.get("state")
    # Only the seat's own count says how much state it holds: an answer without one (a seat a release behind,
    # or a reply cut short) is never read as "none", so missing or empty state is never taken for the lane's.
    count = got.get("state_count")
    if not seed_state(home, files, count):
        # Never a list from empty state while the seat holds the lane's: that re-reads every matter at full
        # cost and loses what the last list carried. Held on the seat, SMD paged, the reply wakes as held.
        why = f"{STATE_NOT_SEEDED}: the seat holds {count} state files and the workspace could not lay them all"
        return ended(seat, home, job_id, {"verdict": "held", "stage": "state", "cents": 0, "reason": why})
    seed_textcache(seat, home, job_id)
    seat("litigation_progress", {"job": job_id, "marker": f"running_{stages_done(jd)}"})
    if deadline is None:
        from workrunner_adapters.seat_job import DELIVER_MARGIN_S, STARTED, WALL_S

        deadline = STARTED + WALL_S - DELIVER_MARGIN_S
    doors_of = getattr(seat, "child_doors", None)  # a dry sitting's seat: the child's dry doors (litigation_dry.py)
    got: Any = doors_of() if callable(doors_of) else None
    doors = {str(k): str(v) for k, v in got.items()} if isinstance(got, dict) else None
    probe = str(getattr(seat, "probe", ""))
    v = run_child(home, jd, job_id, probe, deadline - time.monotonic(), run, doors)
    measures(seat, jd, job_id)
    if v is None:
        return f"continue:stages_{stages_done(jd)}"
    return ended(seat, home, job_id, v)


def ended(seat: SeatCall, home: Path, job_id: str, v: dict[str, Any]) -> str:
    """A verdict handed to the lane's own report on the seat; the ending."""
    told = seat("litigation_deliver", {"job": job_id, "verdict": v})
    if not told.get("ok"):
        return f"litigation_{told.get('error')}"
    state = str(told.get("state") or ("delivered" if "ended delivered" in str(told.get("why") or "") else ""))
    end = ending_of(state, v)
    if end == "delivered":
        write_whole(home / DELIVERED, json.dumps({"job": job_id, "at": time.time()}))
    return end


LANE = LaneJob(lane="litigation", envelope_op="litigation_envelope", envelope_file=ENVELOPE, driver=run_litigation)

#: The job id of the seat's no-job reads (jobs/litigation/workspace_job.py ``SEED``).
SEED = "seed"


def seed(seat: SeatCall, home_root: Path) -> tuple[int, dict[str, Any]]:
    """The seat's lane state and store of paid text laid on this workspace with no job and no model, before
    its first list, through the same seat calls a list's sitting makes. (exit code, counts): 0 when both are
    held here (laid now or before), 1 when either copy failed (nothing marked, tried again by the next seed or
    the next list, which is held rather than run from empty state)."""
    home = home_root / SEED  # a job's home beside the others: the lane's data is beside them too
    sd = state_dir(home)
    if (sd / SEEDED).is_file():
        state_ok, n = True, int(json.loads((sd / SEEDED).read_text(encoding="utf-8")).get("files") or 0)
    else:
        got = seat("litigation_state", {"job": SEED})
        n = got.get("state_count") if got.get("ok") else None
        state_ok = bool(got.get("ok")) and seed_state(home, got.get("state"), n)
    cache = seed_textcache(seat, home, SEED)
    counts = {"state_files": n if state_ok else None, "cache": "already" if cache == {} else cache}
    return (0 if state_ok and cache is not None else 1), counts


def main(argv: list[str] | None = None) -> int:
    """``python -m workrunner_adapters.litigation_sitting seed --seat-app <app> --repo <checkout> --home <dir>``,
    as ops on the firm's workspace (the work runner's own seat token and checkout). Prints counts only."""
    import argparse

    from workrunner_adapters.seat_calls import RealSeat

    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.litigation_sitting")
    ap.add_argument("verb", choices=["seed"])
    ap.add_argument("--seat-app", required=True)
    ap.add_argument("--repo", required=True, help="this workspace's checkout")
    ap.add_argument("--home", required=True, help="the work runner's job homes (~/workrunner)")
    a = ap.parse_args(argv)
    seat = RealSeat(a.seat_app, Path(a.repo), log=lambda line: print(line, file=sys.stderr))
    code, counts = seed(seat, Path(a.home))
    print(json.dumps(counts, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "SEED",
    "STATE_NOT_SEEDED",
    "ended",
    "main",
    "seed",
    "seed_state",
    "seed_textcache",
    "DATA",
    "DELIVERED",
    "ENVELOPE",
    "INPUTS",
    "JOB",
    "LANE",
    "SEEDED",
    "child_env",
    "ending_of",
    "lay_out",
    "run_litigation",
    "stages_done",
    "state_dir",
]
