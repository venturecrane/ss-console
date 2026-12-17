"""One $0 sweep: every switched-on kind's past real requests replayed through today's code, on the firm's ops
workspace, and each kind's READY gates read. Nothing is filed, sent or paid for.

    python -m workrunner_adapters.readiness_sweep --firm <slug> [--kinds k1,k2] [--limit N] --out <dir>
        [--home ~/workrunner] [--cases ~/cases] [--logs ~/logs] [--repo ~/dev/ss-console] [--timeout-s N]
        [--snapshots-dir ~/readiness/snapshots] [--snapshot-timeout-s N] [--refresh-snapshots]
        [--quick [--parallel 4]] [--jobs id1,id2] [--requests hash1,hash2]

Run it ON the firm's workspace (docs/runbooks/operator/readiness-sweep.md): the client's documents are read
there and never leave it. For every kind in the firm's ``workrunner.enabled_kinds`` (ops-machine/
workspaces.json), or the ``--kinds`` given:

1. THE REQUESTS, found by the sweep itself, read only (readiness_finder.py), each under its source:
   ``workspace_home`` (a seat job the work runner sat here, with its saved answers: ``--home``, and miss
   cases' job copies under ``--cases``), ``runner_only`` (a runner job no seat job is behind: a rehearsal, a
   hand-driven run), ``seat_envelope`` (a job the seat still keeps, listed by the seat's own read, with no
   home here) and ``seat_ledger`` (every other job the seat ran, from its lanes' ledgers: ids and codes only). A request that needed hand work comes first: a saved miss case, a job whose last sitting
   (``--logs``, ``WORKRUNNER_END``) ended any way but delivered or still going, or a runner job left waiting
   on help. ``--limit`` per kind and source (default 10), so a kind with a hand-work request always replays at
   least one, and the sweep can fail.
2. EACH REPLAY (readiness_replay.py), its own scratch under ``--out``: a seat job through the dry sitting on
   the stub (its saved answers only, or, a seat envelope with nothing saved, the stub's empty replies); a
   runner-only job through the runner, its kind's folder entry over what its home laid out
   (readiness_entries.py), on its saved answers. Its outcome: ``reached_filing`` (the dry sitting delivered,
   or the runner job finished: every filing made into scratch), ``reached_saved_cursor`` (a saved run that was
   not over, waiting on help, running or queued, reached its cursor again and ran out of saved answers there:
   counted by its old state in ``saved_cursor_by_state``), ``stopped`` (by its ending code: a declared stop,
   a question, a hold, ``could_not:<stage>``; ``replay_no_saved_answer``
   when today's code asked a call the old run never made), ``crashed`` (an exception escaped, or a step failed
   with one: its class and where, never its message), or ``not_replayable`` (``envelope_*``: the seat no
   longer keeps it; ``missing_input:<what>``: the home lacks what the kind's first step reads;
   ``no_runner_entry:<kind>``). A litigation job's child runs on the
   dry seat backend and the stub model client (litigation_dry.py), on a copy of the lane's data the sweep
   makes once in its own scratch (``<out>/lane-data``).
3. THE GATES (readiness_gates.py): load (refused at load is shown with its code), checkout against
   origin/main, lane proof, firm files, model key presence, the lane.

The answer: one line per kind on stdout and ``<out>/readiness.json``, codes, counts and job ids only. A kind's
verdict comes from its replays first: those with saved answers (``workspace_home``, ``runner_only``), else the
seat's envelopes and ledger rows, else any other replay (SMD's rehearsals alone read
``rehearsal_only:<worst>``, never a pass); with no replay it is ``untested`` when any source found
a request of the kind, and only with none found ``never_requested`` (the seat's ledgers read) or
``no_saved_requests`` (they could not be read): the gap is stated, never hidden. Every seat
call a replay makes is timed (``seat_ops`` in its row, readiness_bound ``Timed``). Exit 0 only when every
swept kind's verdict is ``reached_filing``.

Each replay's seat inputs are laid out ONCE into a kept snapshot on the workspace (``--snapshots-dir``) and
every replay reads them from there, through the same doorway reads the job makes, with no seat read inside
the replay (readiness_snapshot.py); a snapshot that could not be built ends the replay ``snapshot_<code>``.
``--quick`` is the short pass: one replay per kind, its newest replayable request, ``--parallel`` kinds at
once, each in its own process, the report rewritten as each kind ends (readiness_quick.py). The wide run is the
default.

The sweep cannot fill the workspace's disk (readiness_disk.py, readiness_run_disk.py): each replay's laid-out
scratch is removed once its row is had, a free-space floor refuses a run at start and stops one mid-way
(``disk_low``), the snapshots cache is held to its size, and each run ends with what it wrote and the space left.
"""

from __future__ import annotations

import argparse
import functools
import json
import os
import re
import shutil
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from workrunner.core.registry import Registry
from workrunner_adapters import readiness_disk as disk
from workrunner_adapters import readiness_gates as gates
from workrunner_adapters import readiness_run_disk as run_disk
from workrunner_adapters.readiness_run_disk import snap_config  # noqa: F401 - the sweep's own name for it, as before
from workrunner_adapters import readiness_replay, seat_job
from workrunner_adapters.readiness_bound import (
    DEFAULT_TIMEOUT_S,
    DEFAULT_TOTAL_WALL_S,
    bounded,
    say,
    seat_ops,
    write_report,
)
from workrunner_adapters.seat_kept import JOB_ID
from workrunner_adapters.readiness_entries import BLOCKED_BASE, base_reading, blocked_of
from workrunner_adapters.readiness_pick import INPUT_CODES
from workrunner_adapters.readiness_finder import (
    Root,
    Saved,
    chosen,
    saved_requests,
    seat_kept_requests,
    seat_ledger_requests,
)
from workrunner_adapters.readiness_snapshot import DEFAULT_BUILD_TIMEOUT_S, DEFAULT_DIR, SnapConfig
from workrunner_adapters.readiness_snapshot import replayed

OPERATOR = Path(__file__).resolve().parents[1]
WORKSPACES = OPERATOR / "ops-machine" / "workspaces.json"
CODE = re.compile(r"^[a-z0-9_][a-z0-9_:.,+-]{0,95}$")
STEP_FAILED = re.compile(r"^step (\S+) failed: ([A-Za-z_][\w.]*):", re.M)
DEFECT = re.compile(r"^\d+ job \S+: ([A-Za-z_][\w.]*):", re.M)
#: SMD's own rehearsals (``--include-rehearsals``): counted apart, never as the firm's requests.
REHEARSAL = "rehearsal"
#: The sources whose replays have saved answers: a kind's verdict comes from these first.
SAVED_SOURCES = ("workspace_home", "runner_only")


def seat_read(line: dict[str, Any]) -> str:
    """The last seat read that refused, as its op and its fixed code (seat_take ``refusal_code``): never the
    reader's words."""
    refusals = [r for r in line.get("seat_refusals") or [] if r.get("error")]
    return f"{refusals[-1]['op']} {refusals[-1]['error']}" if refusals else ""


#: Every ending that is the replay's input, never the job's own: readiness_pick ``INPUT_CODES`` is the one list, so a
#: replay's outcome and the quick pass's pick cannot read one code two ways (review of #4623).
NOT_REPLAYABLE = INPUT_CODES
#: A replay that reached filing with any step answered by fallback: its own state, never ``reached_filing``.
WITH_FALLBACKS = "reached_filing_with_fallbacks"
#: A replay that reached filing with any model call answered from a request asked another way (served_changed).
WITH_STALE = "reached_filing_with_stale_answers"


# -- one replay's outcome -----------------------------------------------------------------------------


def step_crashes(home: Path) -> list[dict[str, str]]:
    """Each step that failed with an exception, and each runner defect, from the runner's own logs."""
    out = []
    for log in sorted(home.rglob("steps.log")):
        for step, exc in STEP_FAILED.findall(log.read_text(errors="replace")):
            out.append({"exception": exc, "first_frame": f"step:{step}"})
    for log in sorted(home.rglob("defects.log")):
        out += [{"exception": exc, "first_frame": "runner"} for exc in DEFECT.findall(log.read_text(errors="replace"))]
    return out


def outcome(line: dict[str, Any], home: Path) -> dict[str, Any]:
    """reached_filing, stopped (code), crashed (exception, frame) or not_replayable (code); a failure after a
    fallback answer is ``reached_fallback_wall:<step>`` (readiness_fallback ``judged``)."""
    from workrunner_adapters.readiness_fallback import judged

    return judged(_outcome(line, home), line, home)


#: The one way a replay's call counts as tested: served unchanged from the old run's saved answer.
EXACT = "served_exact"
#: A replay stopped on a stale saved answer after pages it could not render: its inputs, not the step.
UNRENDERED = "replay_pages_unrenderable"


def not_exact(line: dict[str, Any]) -> dict[str, int]:
    """Every call of a replay NOT served unchanged from a saved answer, by how it was served (stub_worker
    ``Answers.counts``: ``stubbed``, ``fallback``, ``served_changed``, ``saved_answer_stale:<step>``,
    ``no_saved_answer``, and any kind a later change adds): empty only when every call was ``served_exact``."""
    return {k: int(v) for k, v in (line.get("served") or {}).items() if k != EXACT and int(v or 0)}


def _unclean_state(unclean: dict[str, int]) -> str:
    """The state a replay that reached its end with calls not served unchanged reads, worst first."""
    if unclean.get("fallback"):
        return "with_fallbacks"
    if unclean.get("served_changed"):
        return "with_stale_answers"
    return "with_unsaved_answers"


def _outcome(line: dict[str, Any], home: Path) -> dict[str, Any]:
    if "crash" in line:
        return {"outcome": "crashed", **line["crash"]}
    served = line.get("served") or {}
    stale = sorted(k for k in served if k.startswith("saved_answer_stale:"))
    if stale:  # a work run asked another way today: the replay's input failure, never the job's (stub_worker STALE)
        # Pictures the replay could not make changed what the step was shown: its own inputs, never a step that
        # changed (2026-12-14: a rehearsal's scans unrendered, the sorter shown 16 of 20 files, read as stale).
        code = f"{UNRENDERED}:{stale[0].split(':', 1)[1]}" if line.get("pages_unrenderable") else stale[0]
        return {"outcome": "not_replayable", "code": code}
    unclean = not_exact(line)
    if line.get("saved_cursor") is True and line.get("no_saved_answer_by_stage"):
        # A saved run that was not over has answers only to its cursor: today's code reaching that step again and
        # running out of answers there is its pass, only when every call before it was served unchanged. One that
        # stops on its own declared stop is counted stopped.
        cursor = {k: v for k, v in unclean.items() if k != "no_saved_answer"}  # the cursor's own stop
        name = "reached_saved_cursor" if not cursor else f"reached_saved_cursor_{_unclean_state(cursor)}"
        return {"outcome": name, "code": str(line.get("old_state") or "")}
    ending = str(line.get("ending") or "")
    code = ending if CODE.match(ending) else "unparsed_ending"
    if ending.startswith(NOT_REPLAYABLE):
        return {"outcome": "not_replayable", "code": code}
    if ending.startswith("delivered") or ending == "finished":
        # reached_filing ONLY when every model and work call was served unchanged from a saved answer
        # (``not_exact`` empty); anything else, a fallback, a changed request, a made-up reply, is its own state.
        if unclean or int((line.get("fallback_steps") or {}).get("n") or 0):
            return {"outcome": f"reached_filing_{_unclean_state(unclean or {'fallback': 1})}"}
        return {"outcome": "reached_filing"}
    if line.get("no_saved_answer_by_stage"):
        return {"outcome": "stopped", "code": "replay_no_saved_answer"}
    crashes = step_crashes(home)
    if crashes:
        return {"outcome": "crashed", **crashes[0]}
    why = {"seat_read": seat_read(line)} if seat_read(line) else {}
    if isinstance(line.get("base"), dict):  # a stop on the firm's base: the facts that say which base failed
        why["base"] = f"saved:{line['base'].get('saved')} today:{line['base'].get('today')}"
        read = base_reading(line["base"])
        if read:  # the live defect is a real stop; a base this replay could not judge is its input
            return {"outcome": "stopped" if read == BLOCKED_BASE else "not_replayable", "code": read, **why}
    return {"outcome": "stopped", "code": code, **why}


def scratch_lane_data(home_root: Path, out: Path) -> Path:
    """The litigation lane's data, copied once from the workspace (read, never written) into the sweep's own
    scratch; every litigation replay copies it from here into its own home (litigation_dry ``lay_scratch``).
    The workspace holding none: a path that does not exist, and each replay reads the seat as a first list."""
    from workrunner_adapters.litigation_sitting import DATA

    dest = out / "lane-data" / DATA
    if not dest.exists() and (home_root / DATA).is_dir():
        shutil.copytree(home_root / DATA, dest, symlinks=True)
    return dest


#: What a replay's line carries into its row beside its outcome: how it was laid out and its envelope found.
CARRIED = ("relaid", "envelope", "library", "fallback_steps", "fallback_questions", "as_of", "pages_unrenderable")


def replay_one(s: Saved, where: Path, seat: Any, timeout_s: float, lane_data: Path,
               snap: tuple[str, str] | None = None, fallback: bool = False) -> dict[str, Any]:  # fmt: skip
    """One request replayed; with ``snap`` (its mode and folder) every seat read goes through the snapshot
    doorway (readiness_snapshot ``Door``), recorded in a build, served in a replay."""
    if snap is not None:
        from workrunner_adapters.readiness_bound import Timed
        from workrunner_adapters.readiness_snapshot import Door

        seat = Door(Timed(seat, where), where, Path(snap[1]), snap[0])
    if s.source in ("runner_only", "rehearsal") and s.db is not None and s.runner_job is not None:
        line = readiness_replay.replay_runner(s.db, s.runner_job, where, timeout_s=timeout_s, seat=seat,
                                              lane_data=lane_data, fallback=fallback)  # fmt: skip
        home = where
    elif s.source == "seat_ledger" and s.lane not in rebuilt_lanes():
        # The lane's ledger keeps neither the request's words nor what its first step reads: named, never run.
        line, home = {"ending": f"envelope_not_rebuilt:{s.lane}"}, where
    else:
        line = readiness_replay.replay(s.home, s.job_id, where, seat, timeout_s=timeout_s, cap_usd=450.0,
                                       lane_data=lane_data, lane=s.lane or "drafting", fallback=fallback)  # fmt: skip
        home = where / "home" / s.job_id
    extra = {k: line[k] for k in CARRIED if k in line}
    return outcome(line, home) | {"served": line.get("served", {}), "seat_ops": seat_ops(where), **extra}


def rebuilt_lanes() -> set[str]:
    """The lanes whose envelope a replay rebuilds from the seat's record by the lane's own builder
    (readiness_rebuild ``lanes``), the request's words read from the seat's request index (or the lane's own copy).
    A ledger row of any other lane needs what neither source holds (a chronology's clients, a negotiation slot's
    inputs): ``envelope_not_rebuilt:<lane>``. A litigation list's is rebuilt from its resolved scope (2026-12-14)."""
    from workrunner_adapters.readiness_rebuild import lanes

    return set(lanes())


def sweep_kind(
    kind: str,
    picks: list[Saved],
    out: Path,
    seat: Any,
    timeout_s: float,
    lane_data: Path,
    deadline: float | None = None,
    progress: Callable[[dict[str, Any]], None] | None = None,
    snaps: SnapConfig | None = None,
    fallback: bool = False,
    guard: disk.Guard | None = None,
) -> dict[str, Any]:
    """Each pick replayed, bounded (readiness_bound ``bounded``): its start line on the screen first, and the
    kind's counts handed to ``progress`` after every one. Past ``deadline`` (the sweep's total wall) the rest
    are recorded ``not_run:sweep_wall``, never begun. With ``guard``, the disk is read before each replay: below
    its floor that replay ends ``disk_low`` (an input failure, never counted replayed or in a verdict), the rest
    ``not_run:disk_low``, and the kind says ``disk_low`` so the run stops. Each replay's laid-out scratch is
    removed once its row is had, in a ``finally`` (readiness_disk ``prune_replay``)."""
    t = run_disk.Tally()
    one = functools.partial(replay_one, fallback=True) if fallback else replay_one
    for n, s in enumerate(picks, 1):
        why, low = ("not_run:disk_low", {}) if t.disk_low else run_disk.not_begun(deadline, guard)
        if why:
            t.disk_low = t.disk_low or why == disk.DISK_LOW
            if why == disk.DISK_LOW:
                say(disk.low_line(low) + f" kind={kind} job={s.job_id}: the run stops")
            t.not_run(s, why, **low)
            continue
        say(f"REPLAY {kind} {n}/{len(picks)} source={s.source} job={s.job_id} hand_work={s.hand_work}")
        where = out / "replays" / kind / f"{n:02d}"
        # Written before it runs, so a sweep cut from outside mid-replay still names the job and what it was in.
        phase = "snapshot_building" if snaps is not None and not snap_ready(s, snaps) else "replaying"
        t.rows.append({"job": s.job_id, "source": s.source, "hand_work": s.hand_work, "outcome": "in_progress",
                       "code": phase})  # fmt: skip
        if progress is not None:
            progress(t.as_dict())
        t.rows.pop()
        try:
            got = _bounded_by_wall(one, s, where, seat, timeout_s, lane_data, snaps, deadline)
            built = int((got.get("snapshot") or {}).get("bytes_built") or 0)
            got = {**got, "bytes_written": disk.tree_bytes(where) + built}
            t.bytes_written += got["bytes_written"]
            say(f"REPLAYED {kind} {n}/{len(picks)} job={s.job_id} outcome={got['outcome']} code={got.get('code', '-')}")
            t.ended(s, got)
            if progress is not None:
                progress(t.as_dict())
        finally:  # its row had (or the replay raised): what it laid out goes, its small result files stay
            disk.prune_replay(where)
    return t.as_dict()


def snap_ready(s: Saved, snaps: SnapConfig) -> bool:
    """Whether this request's snapshot is built and fresh: else its replay starts with the snapshot's build."""
    from workrunner_adapters.readiness_snapshot import key_of, ready

    return not snaps.refresh and ready(snaps.root / key_of(s), snaps.max_age_s)


def _bounded_by_wall(one: Any, s: Saved, where: Path, seat: Any, timeout_s: float, lane_data: Path,
                     snaps: SnapConfig | None, deadline: float | None) -> dict[str, Any]:  # fmt: skip
    """One replay (and its snapshot's build), never running past the sweep's own wall: each limit is held to
    the time left, and a replay cut by the wall says so (``wall_reached:<what it was in>``)."""
    import time

    left = deadline - time.monotonic() if deadline is not None else None
    walled = left is not None and left < max(timeout_s, snaps.build_timeout_s if snaps is not None else 0.0)
    limit = min(timeout_s, left) if left is not None else timeout_s
    if snaps is not None:  # its inputs from its kept snapshot, laid out once (readiness_snapshot.py)
        cfg = replace(snaps, build_timeout_s=min(snaps.build_timeout_s, left)) if left is not None else snaps
        got = replayed(one, s, where, seat, limit, lane_data, cfg)
    else:
        got = bounded(one, (s, where, seat, limit, lane_data), where, limit)
    code = str(got.get("code") or "")
    if walled and code.startswith(("replay_timeout:", "snapshot_timeout:")):
        got = {**got, "outcome": "stopped", "code": f"wall_reached:{code}"}
    return got


def _worst(counts: dict[str, int]) -> str:
    for bad in ("crashed", "stopped", "not_replayable", "reached_fallback_wall", WITH_FALLBACKS, WITH_STALE):
        if counts.get(bad):
            return bad
    # Any other state that is not a clean pass (reached_filing_with_unsaved_answers, a cursor reached on calls
    # not served unchanged): never reached_filing.
    others = sorted(k for k, n in counts.items() if n and k.startswith(("reached_filing_", "reached_saved_cursor_")))
    return others[0] if others else "reached_filing"


def verdict(load: dict[str, Any], by_source: dict[str, dict[str, int]], seat_read: bool, found: int = 0) -> str:
    """From the kind's replays first: those with saved answers, else the seat's envelopes and ledger rows. A kind
    whose only replays are SMD's rehearsals reads ``rehearsal_only:<worst>``: counted apart, never the firm's
    request, so never ``reached_filing`` and never a pass. With no replay: ``untested`` when any source found a
    request of the kind (``found``), and only with none at all the gap named (``never_requested`` when the seat's
    ledgers were read, else ``no_saved_requests``)."""
    if load["state"] != "loaded":
        return str(load["state"])
    others = tuple(s for s in by_source if s != REHEARSAL)
    for sources in (SAVED_SOURCES, ("seat_envelope", "kept_without_envelope", "seat_ledger"), others, (REHEARSAL,)):
        tier: Counter[str] = Counter()
        for source in sources:
            tier.update(by_source.get(source) or {})
        if tier.get("replayed"):
            return f"{REHEARSAL}_only:{_worst(tier)}" if sources == (REHEARSAL,) else _worst(tier)
    if found:
        return "untested"
    return "never_requested" if seat_read else "no_saved_requests"


# -- the sweep ----------------------------------------------------------------------------------------


@dataclass
class Where:
    """Where the sweep reads: the firm, its workspace's folders and this checkout."""

    firm: str
    repo: Path
    home: Path
    cases: Path
    logs: Path
    secrets: Path
    workspaces: Path = WORKSPACES
    #: Every folder searched for saved runner state (``--home``, and SMD's rehearsals with
    #: ``--include-rehearsals``); none given: ``home`` alone.
    roots: list[Root] = field(default_factory=list)
    #: The interpreter the job children run (they are spawned with this process's own): asked where their code is.
    python: str = sys.executable


def enabled_kinds(workspaces: Path, firm: str) -> list[str]:
    data = json.loads(workspaces.read_text(encoding="utf-8"))
    ws = (data.get("workspaces") or {}).get(firm)
    if ws is None:
        raise SystemExit(f"no workspace {firm!r} in {workspaces}")
    return [str(k) for k in (ws.get("workrunner") or {}).get("enabled_kinds") or []]


def kind_gates(kind: str, seat: Any, common: dict[str, Any], enabled: list[str], out: Path) -> dict[str, Any]:
    return {
        "checkout_at_main": common["checkout"]["at_main"],
        "lane_proof": gates.lane_proof(common["proofs"], kind),
        "firm_files": {"library": gates.library_counts(seat, kind, out)},
        "model_key_present": common["model_key_present"],
        "lane": gates.lane_state(kind, enabled),
    }


def all_requests(w: Where, seat: Any, out: Path) -> tuple[list[Saved], dict[str, Any]]:
    """The workspace's saved requests and the seat's kept jobs that have no home here; what was found, in counts."""
    saved, census = saved_requests(w.roots or [Root(str(w.home), w.home)], w.cases, w.logs, skip=out)
    kept, listing = seat_kept_requests(seat, getattr(seat, "layout", None))
    ledger, ledger_read = seat_ledger_requests(seat)
    homes = {s.job_id for s in saved if s.source == "workspace_home"}
    extra = [s for s in kept or [] if s.job_id not in homes]
    known = homes | {s.job_id for s in extra}
    rows = [s for s in ledger or [] if s.job_id not in known]  # a job found nearer its saved answers is not twice
    markers = {s.job_id: s.seat_marker for s in ledger or []}  # the seat's record of each job: a snapshot's key
    found = {
        "roots": census["roots"],
        "seat_listing": listing,
        "seat_kept": len(kept or []),
        "seat_kept_without_envelope": sum(1 for s in kept or [] if s.source == "kept_without_envelope"),
        "seat_ledger": ledger_read,
        "seat_ledger_jobs": dict(Counter(s.kind for s in ledger or [])),
        "runner_jobs_of_no_switched_on_kind": census["runner_jobs_of_no_switched_on_kind"],
    }
    return [replace(s, seat_marker=markers.get(s.job_id, s.seat_marker)) for s in saved + extra + rows], found


@dataclass
class Prepared:
    """What every kind of one sweep shares: the report being kept, its path, the requests found, the gates read
    once, the lane's data copied once, and the sweep's deadline."""

    report: dict[str, Any]
    path: Path
    requests: list[Saved]
    registry: Registry
    common: dict[str, Any]
    enabled: list[str]
    lane_data: Path
    deadline: float
    #: The free-space floor read before every replay (readiness_disk ``Guard``); None reads none.
    guard: disk.Guard | None = None


def prepare(w: Where, seat: Any, out: Path, timeout_s: float, total_wall_s: float,
            pack_roots: list[Path] | None, guard: disk.Guard | None = None) -> Prepared:  # fmt: skip
    """The sweep's setup: the requests found, the shared gates read, the report's head written."""
    import time

    deadline = time.monotonic() + total_wall_s
    out.mkdir(parents=True, exist_ok=True)
    enabled = enabled_kinds(w.workspaces, w.firm)
    registry = Registry(pack_roots or [seat_job.PACK_KINDS])
    common = {
        "checkout": gates.checkout(w.repo),
        "proofs": gates.lane_proofs(w.repo, w.firm),
        "model_key_present": gates.model_key_present(w.secrets),
    }
    requests, found = all_requests(w, seat, out)
    report: dict[str, Any] = {"firm": w.firm, "checkout": common["checkout"], "found": found, "kinds": {},
                              "complete": False, "timeout_s": timeout_s, "total_wall_s": total_wall_s}  # fmt: skip
    report |= code_from(w.python)
    path = out / "readiness.json"
    write_report(path, report)
    for line in summary(report):
        say(line)
    lane_data = scratch_lane_data(w.home, out)  # the work runner's own root keeps the lane's data
    return Prepared(report, path, requests, registry, common, enabled, lane_data, deadline, guard)


def code_from(python: str) -> dict[str, Any]:
    """Which checkout the job children's code comes from (readiness_code.py), against the repo this sweep runs
    from: ``this_checkout``, ``other_checkout`` (loud, and the sweep cannot pass) or ``unknown`` (the probe
    failed: it cannot pass either)."""
    from workrunner_adapters.readiness_code import code_roots

    roots = code_roots(OPERATOR.parent, python)
    failed = any("error" in roots[v] for v in ("runner_child", "isolated_child", "litigation_child"))
    where = (
        "other_checkout" if roots["outside_repo"]
        else "unknown" if failed or roots["unknown_root"]
        else "this_checkout"
    )  # fmt: skip
    if where != "this_checkout":
        say(f"READINESS CODE_FROM={where.upper()}: the job children import {', '.join(roots['outside_repo']) or 'unknown'}"
            f" from outside {roots['repo']}; this sweep does not measure this checkout's job code")  # fmt: skip
    return {"code_roots": roots, "code_from": where}


def kind_head(kind: str, load: dict[str, Any], requests: list[Saved], picks: list[Saved]) -> dict[str, Any]:
    mine = [s for s in requests if s.kind == kind]
    return {"load": load, "requests_found": dict(Counter(s.source for s in mine)),
            "hand_work_known": sum(s.hand_work for s in mine),
            "hand_work_included": sum(s.hand_work for s in picks)}  # fmt: skip


def kind_entry(kind: str, head: dict[str, Any], swept: dict[str, Any], p: Prepared, seat: Any,
               out: Path) -> dict[str, Any]:  # fmt: skip
    """A finished kind's whole entry: its replays, its verdict and its gates."""
    return {
        **head, **swept,
        # never_requested rests on the seat's own record of every job it ran: its ledgers, read.
        "verdict": blocked_of(swept) or verdict(head["load"], swept["by_source"], p.report["found"]["seat_ledger"] ==
                                                "read", sum((head.get("requests_found") or {}).values())),
        "gates": kind_gates(kind, seat, p.common, p.enabled, out),
    }  # fmt: skip


def end_report(p: Prepared) -> dict[str, Any]:
    """The run's end: complete, cut by its wall or stopped for the disk; what it wrote and the space left."""
    import time

    stopped = p.report.get("stopped") == disk.DISK_LOW
    p.report["complete"] = time.monotonic() < p.deadline and not stopped
    p.report["ended"] = disk.DISK_LOW if stopped else "complete" if p.report["complete"] else "sweep_wall"
    run_disk.ended(p)
    write_report(p.path, p.report)
    return p.report


def run(w: Where, seat: Any, out: Path, *, kinds: list[str] | None = None, limit: int = 10,
        timeout_s: float = DEFAULT_TIMEOUT_S, total_wall_s: float = DEFAULT_TOTAL_WALL_S,
        pack_roots: list[Path] | None = None, snaps: SnapConfig | None = None,
        fallback: bool = False, jobs: list[str] | None = None,
        guard: disk.Guard | None = None) -> dict[str, Any]:  # fmt: skip
    """The sweep: every kind's replays and gates, ``<out>/readiness.json`` written whole after every replay
    and every kind (``complete`` false until the end), each kind's line on the screen as it finishes. With
    ``snaps``, each replay's seat inputs come from its kept snapshot (readiness_snapshot.py). With ``jobs``
    (``--jobs``), exactly those job ids are replayed, from whatever source found them, and no kind's pick is
    made; an id no source found is named in ``jobs_not_found``."""
    p = prepare(w, seat, out, timeout_s, total_wall_s, pack_roots, guard)
    run_disk.evict_snapshots(p, snaps, kinds, jobs)
    named = [s for s in p.requests if s.job_id in set(jobs or ())]
    if jobs is not None:
        p.report["jobs_not_found"] = [j for j in jobs if j not in {s.job_id for s in named}]
        write_report(p.path, p.report)  # at once: a job not found is named before any replay runs
        kinds = list(dict.fromkeys(s.kind for s in named))
    todo = list(kinds or ([] if jobs is not None else p.enabled))
    for kind in todo:
        load = gates.load_state(kind, p.registry)
        picks = chosen(p.requests, kind, limit) if load["state"] == "loaded" else []
        if jobs is not None:
            picks = [s for s in named if s.kind == kind] if load["state"] == "loaded" else []
        head = kind_head(kind, load, p.requests, picks)

        def keep(swept: dict[str, Any], kind: str = kind, head: dict[str, Any] = head) -> None:
            p.report["kinds"][kind] = {**head, **swept, "verdict": "in_progress"}
            write_report(p.path, p.report)

        swept = sweep_kind(kind, picks, out, seat, timeout_s, p.lane_data, p.deadline, keep, snaps, fallback, p.guard)
        p.report["kinds"][kind] = kind_entry(kind, head, swept, p, seat, out)
        write_report(p.path, p.report)
        say(kind_line(kind, p.report["kinds"][kind]))
        if swept.get(disk.DISK_LOW):  # the disk below its floor: no further replay, no further kind
            run_disk.disk_low_stop(p, todo, kind)
            break
    return end_report(p)


def summary(report: dict[str, Any]) -> list[str]:
    """One line per kind: codes and counts only."""
    f = report["found"]
    lines = [f"READINESS {report['firm']} checkout_at_main={report['checkout']['at_main']} "
             f"seat_listing={f['seat_listing']} seat_kept={f['seat_kept']} "
             f"kept_without_envelope={f.get('seat_kept_without_envelope', 0)} seat_ledger={f.get('seat_ledger', '-')} "
             f"ledger_jobs={','.join(f'{k}={n}' for k, n in sorted((f.get('seat_ledger_jobs') or {}).items())) or '-'}"]  # fmt: skip
    for label, r in (f.get("roots") or {}).items():
        jobs = ",".join(f"{k}={n}" for k, n in sorted(r["runner_jobs_by_kind"].items())) or "-"
        lines.append(f"ROOT {label}{' (rehearsals)' if r['rehearsal'] else ''} state_files={r['state_files']} "
                     f"runner_jobs={jobs}")  # fmt: skip
    lines += [kind_line(kind, k) for kind, k in report["kinds"].items()]
    return lines


def kind_line(kind: str, k: dict[str, Any]) -> str:
    """One kind's line: codes and counts only."""
    c = k["counts"]
    found = ",".join(f"{s}={n}" for s, n in sorted(k["requests_found"].items())) or "-"
    stops = ",".join(f"{code}={n}" for code, n in sorted(k["stopped_by_code"].items())) or "-"
    crash = ",".join(f"{what}={n}" for what, n in sorted(k["crashed_by"].items())) or "-"
    return (
        f"{kind} verdict={k['verdict']} found={found} replayed={c.get('replayed', 0)} "
        f"reached_filing={c.get('reached_filing', 0)} with_fallbacks={c.get(WITH_FALLBACKS, 0)} "
        f"reached_fallback_wall={c.get('reached_fallback_wall', 0)} "
        f"fallback_steps={(k.get('fallback_steps') or {}).get('n', 0)} "
        f"reached_saved_cursor={c.get('reached_saved_cursor', 0)} "
        f"stopped={c.get('stopped', 0)} crashed={c.get('crashed', 0)} not_replayable={c.get('not_replayable', 0)} "
        f"not_run={c.get('not_run', 0)} hand_work={k['hand_work_included']}/{k['hand_work_known']} "
        f"stops={stops} crashes={crash}"
    )


def passed(report: dict[str, Any]) -> bool:
    """Every swept kind reached filing, and every request and job asked for was found and replayed."""
    asked_missing = report.get("requests_not_found") or report.get("jobs_not_found")
    if report.get("code_from", "this_checkout") != "this_checkout":
        return False  # the job children ran another checkout's code: this one was not measured
    return not asked_missing and all(k["verdict"] == "reached_filing" for k in report["kinds"].values())


def build_parser() -> argparse.ArgumentParser:
    home = Path.home()
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.readiness_sweep")
    ap.add_argument("--firm", required=True, help="the workspace's slug in workspaces.json")
    ap.add_argument("--kinds", default=None, help="comma-separated switched-on kinds (default: every one)")
    ap.add_argument("--limit", type=int, default=10, help="requests replayed per kind and source, hand work first")
    ap.add_argument("--out", required=True, help="an empty folder on the workspace: scratch homes and the report")
    ap.add_argument(
        "--home",
        action="append",
        default=None,
        help="a folder searched for saved runner state, repeatable (default ~/workrunner and ~/work/<firm>)",
    )
    ap.add_argument(
        "--include-rehearsals",
        action="store_true",
        help="also SMD's own rehearsals (--rehearsal-root), counted apart, never as the firm's requests",
    )
    ap.add_argument("--rehearsal-root", action="append", default=None,
                    help="a folder of SMD's rehearsals, repeatable (default ~/dry and ~/fmt-proof-out)")  # fmt: skip
    ap.add_argument("--cases", default=str(home / "cases"), help="saved miss cases (ops-case-save)")
    ap.add_argument("--logs", default=str(home / "logs"), help="the work runner's sitting logs")
    ap.add_argument("--repo", default=str(home / "dev" / "ss-console"), help="this workspace's checkout")
    ap.add_argument("--secrets", default=str(home / ".ops-secrets"), help="read for a model key's presence only")
    ap.add_argument(
        "--timeout-s",
        type=float,
        default=DEFAULT_TIMEOUT_S,
        help="one replay's wall: past it the replay is cut and recorded replay_timeout:<step>",
    )
    ap.add_argument("--total-wall-s", type=float, default=DEFAULT_TOTAL_WALL_S,
                    help="the whole sweep's wall: replays not begun by then are recorded not_run")  # fmt: skip
    ap.add_argument("--snapshots-dir", default=str(DEFAULT_DIR),
                    help="where each job's seat inputs are kept once, on the workspace (never under the repo)")  # fmt: skip
    ap.add_argument("--snapshot-timeout-s", type=float, default=DEFAULT_BUILD_TIMEOUT_S,
                    help="one snapshot build's wall: the seat reads a replay no longer makes")  # fmt: skip
    ap.add_argument("--refresh-snapshots", action="store_true", help="rebuild every replayed job's snapshot now")
    ap.add_argument("--snapshot-max-age-h", type=float, default=24.0, help="a snapshot older than this is rebuilt")
    run_disk.add_args(ap)  # the snapshots cache's cap and the free-space floor
    ap.add_argument("--quick", action="store_true",
                    help="one replay per kind (its newest replayable request), several kinds at once")  # fmt: skip
    ap.add_argument("--parallel", type=int, default=4, help="with --quick: how many kinds run at once")
    ap.add_argument("--jobs", default=None,
                    help="comma-separated job ids: replay exactly these, from any source, no per-kind pick")  # fmt: skip
    ap.add_argument("--requests", default=None,
                    help="comma-separated request card hashes: replay each one's latest delivered job")  # fmt: skip
    ap.add_argument("--worker", choices=("stub",), default="stub", help="the replay's worker: the stub, always")
    ap.add_argument("--no-fallback-answers", dest="fallback_answers", action="store_false",
                    help="a step with no saved answer stops the replay (replay_no_saved_answer), as before")  # fmt: skip
    return ap


def roots_of(a: argparse.Namespace) -> list[Root]:
    """Every folder searched, labelled as given: ``--home`` (default the work runner's own and the firm's hand
    runs, ``~/work/<firm>``), then SMD's rehearsals with ``--include-rehearsals``."""
    home = Path.home()

    def label(p: Path) -> str:
        return f"~/{p.relative_to(home)}" if p.is_relative_to(home) else str(p)

    homes = [Path(h).expanduser() for h in a.home] if a.home else [home / "workrunner", home / "work" / a.firm]
    roots = [Root(label(p), p) for p in homes]
    if a.include_rehearsals:
        given = [Path(h).expanduser() for h in a.rehearsal_root] if a.rehearsal_root else [home / "dry",
                                                                                            home / "fmt-proof-out"]  # fmt: skip
        roots += [Root(label(p), p, rehearsal=True) for p in given]
    return roots


def real_seat(app: str, checkout: Path, scratch: Path) -> Any:
    """The firm's seat from its workspace, read only through the dry doorway (dry_sitting ``DrySeat``)."""
    from workrunner_adapters.seat_calls import RealSeat

    return RealSeat(app, checkout, log=lambda line: print(line, file=sys.stderr), scratch=scratch)


def main(argv: list[str] | None = None, seat_of: Callable[[str, Path, Path], Any] | None = None) -> int:
    a = build_parser().parse_args(argv)
    from workrunner_adapters.readiness_bound import install_cleanup

    install_cleanup()  # stopped from outside, the sweep takes its replay children with it
    ws = json.loads(WORKSPACES.read_text(encoding="utf-8"))["workspaces"].get(a.firm) or {}
    out, repo = Path(a.out), Path(a.repo)
    gate = run_disk.gate(a, out, repo)  # its folders, the disk's floor and the snapshots' lock, before anything else
    if isinstance(gate, int):
        return gate
    snaps, guard, lock = gate
    try:
        return _sweep(a, ws, out, repo, snaps, guard, seat_of)
    finally:
        os.close(lock)


def _sweep(a: argparse.Namespace, ws: dict[str, Any], out: Path, repo: Path, snaps: SnapConfig, guard: disk.Guard,
           seat_of: Callable[[str, Path, Path], Any] | None) -> int:  # fmt: skip
    """The run itself, once its folders, its floor and its lock are had (``main``)."""
    seat = (seat_of or real_seat)(str(ws.get("seat_app") or f"hermes-{a.firm}"), repo, out / "readback")
    w = Where(a.firm, repo, Path.home() / "workrunner", Path(a.cases), Path(a.logs), Path(a.secrets),
              roots=roots_of(a))  # fmt: skip
    kinds = [k.strip() for k in a.kinds.split(",") if k.strip()] if a.kinds else None
    jobs = [j.strip() for j in a.jobs.split(",") if j.strip()] if a.jobs else None
    if jobs is not None and not all(JOB_ID.match(j) for j in jobs):
        raise SystemExit("--jobs takes job ids only")
    unmapped: list[dict[str, str]] | None = None
    if a.requests:
        from workrunner_adapters.readiness_requests import HASH, jobs_for_requests

        hashes = [h.strip().lower()[:64] for h in a.requests.split(",") if h.strip()]
        if not all(HASH.match(h) for h in hashes):
            raise SystemExit("--requests takes request card hashes only")
        mapped, unmapped = jobs_for_requests(seat, hashes)
        jobs = [str(j) for j in dict.fromkeys([*(jobs or []), *mapped])]
    if a.quick and jobs is None:
        from workrunner_adapters.readiness_quick import run_quick

        report = run_quick(w, seat, out, kinds=kinds, parallel=a.parallel, timeout_s=a.timeout_s,
                           total_wall_s=a.total_wall_s, snaps=snaps, fallback=a.fallback_answers,
                           guard=guard)  # fmt: skip
    else:
        report = run(w, seat, out, kinds=kinds, limit=a.limit, timeout_s=a.timeout_s, total_wall_s=a.total_wall_s,
                     snaps=snaps, fallback=a.fallback_answers, jobs=jobs, guard=guard)  # fmt: skip
    if unmapped is not None:  # a request the seat's records do not tie to a delivered job: named, never a pass
        report["requests_not_found"] = unmapped
        write_report(out / "readiness.json", report)
    say(f"READINESS done ended={report['ended']} report={out / 'readiness.json'}")
    if report.get("ended") == disk.DISK_LOW:
        return disk.EXIT_DISK_LOW
    return 0 if passed(report) else 1


if __name__ == "__main__":
    raise SystemExit(main())
