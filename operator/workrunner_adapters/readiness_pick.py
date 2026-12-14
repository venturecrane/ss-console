"""Which request the quick pass replays for a kind, so that one result per kind means the job was TESTED.

The first quick pass picked one request per kind and two kinds told us nothing: the pick could not be laid
out at all (``envelope_not_found``, ``envelope_revise_set_not_rebuilt``) while the kind had dozens of requests
that could (2026-12-13). So, per kind (readiness_quick.py ``quick_kind``):

1. CANDIDATES (``candidates``), newest first: every request of the kind a replay could run.
2. A CHEAP CHECK before any lay-out (``rebuildable``), by the replay's own code with nothing laid out:
   a seat job's envelope read the way the replay reads it (the queue, the job dir's kept copy, else rebuilt from
   its ledger row and its request's words, readiness_rebuild ``RebuiltEnvelope``), or its home's kept lane
   envelope; a runner-only job's kind entry and its laid-out folders, else the seat record it is laid out again
   through (readiness_replay ``relay_record``). One that fails is skipped, counted by its code.
3. A replay that still ends on its INPUTS (``input_failure``: not replayable, an envelope, a snapshot, a missing
   input, before the runner started) goes on to the next candidate; the first that reaches the runner is the
   kind's result. None left: the kind is ``untested``, with each skip reason counted.

Only ids, codes and counts here; the request's words stay in memory.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from workrunner_adapters.readiness_finder import SOURCES, Saved

#: A replay ending that says its inputs could not be laid out: the job itself was never run.
INPUT_CODES = ("envelope_", "snapshot_", "missing_input:", "no_runner_entry:", "kind_not_built:",
               "inputs_not_pulled", "replay_timeout:before_runner", "continue:envelope")  # fmt: skip


def replayable(s: Saved) -> bool:
    """A request a replay can run at all: anything but a ledger row of a lane whose envelope is never rebuilt."""
    from workrunner_adapters.readiness_sweep import rebuilt_lanes

    return s.source != "seat_ledger" or s.lane in rebuilt_lanes()


def candidates(requests: list[Saved], kind: str) -> list[Saved]:
    """A kind's requests a replay could run, newest first (ids sort by time among equals; saved answers first
    where the times tie)."""
    mine = [s for s in requests if s.kind == kind and replayable(s)]
    order = {source: n for n, source in enumerate(SOURCES)}
    mine.sort(key=lambda s: s.job_id, reverse=True)
    mine.sort(key=lambda s: (-s.mtime, order.get(s.source, len(order))))
    return mine


def _seat_job_gap(s: Saved, seat: Any) -> str:
    """ "" when the seat job's envelope can be had as the replay has it; else the code it could not."""
    from workrunner_adapters.readiness_rebuild import RebuiltEnvelope, lanes
    from workrunner_adapters.readiness_replay import Asked, saved_request
    from workrunner_adapters.sitting_lanes import lane_of_home
    from workrunner_adapters.stub_worker import state_dbs

    if s.home is not None and lane_of_home(s.home) is not None:
        return ""  # its home keeps its lane's envelope: the sitting reads it from there
    lane = s.lane or "drafting"
    if lane not in lanes():
        return ""  # a lane whose envelope a replay never rebuilds: its queue or kept copy is read in the replay
    asked = saved_request(state_dbs(s.home), s.job_id) if s.home is not None else Asked()
    door = RebuiltEnvelope(seat, s.job_id, {"job": s.job_id}, asked.ask, asked.revise, lane=lane, wants=asked.wants)
    got = door(lanes()[lane].op, {"job": s.job_id})
    if got.get("ok") and isinstance(got.get("job"), dict):
        return ""
    return f"envelope_{door.rebuilt or got.get('error') or 'unread'}"


def _runner_gap(s: Saved, seat: Any) -> str:
    """ "" when a runner-only job can be laid out (its folders kept, or its seat record found); else its code."""
    from workrunner_adapters import readiness_entries as entries
    from workrunner_adapters.readiness_finder import rows_of
    from workrunner_adapters.readiness_replay import relay_record

    row = next((r for r in rows_of(s.db) if r.id == s.runner_job), None) if s.db is not None else None
    entry = entries.entry_of(row.kind) if row is not None else None
    if row is None or entry is None:
        return f"no_runner_entry:{row.kind if row else 'gone'}"
    if "matter" not in row.inputs:
        return entry.missing
    if entries.laid_out_root(s.db, entry.marker) is not None:
        return ""
    return "" if seat is not None and relay_record(row, seat) is not None else entry.missing


def rebuildable(s: Saved, seat: Any) -> str:
    """The cheap check: "" when the replay can lay this request out, else why not (a code). Reads, never a pull."""
    if s.source in ("seat_envelope", "kept_without_envelope"):
        return ""  # the seat's own listing found its envelope
    try:
        return _runner_gap(s, seat) if s.source in ("runner_only", "rehearsal") else _seat_job_gap(s, seat)
    except Exception as exc:  # noqa: BLE001 - a check that could not run is a skip by its class, never the kind's end
        return f"check_raised:{type(exc).__name__}"


def input_failure(got: dict[str, Any]) -> str:
    """The replay's input failure as its code, or "" when the job reached the runner (any job result)."""
    code = str(got.get("code") or "")
    if got.get("outcome") == "not_replayable":
        return code or "not_replayable"
    return code if code.startswith(INPUT_CODES) else ""


def where_of(out: Path, kind: str, n: int) -> Path:
    """The scratch of a kind's ``n``th tried candidate: each its own, never one over another."""
    return out / "quick-tries" / kind / f"{n:02d}"


__all__ = ["INPUT_CODES", "candidates", "input_failure", "rebuildable", "replayable", "where_of"]
