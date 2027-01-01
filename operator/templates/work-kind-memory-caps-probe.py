#!/usr/bin/env python3
"""Seat check: the runner kinds' memory caps leave the gateway its reserve.

Run with the tasks venv python (it imports the runner's own defaults). The
boot smoke sends this file's text to the Machine over ssh; the in-image
self-test runs the image's copy at /app/work-kind-memory-caps-probe.py. One program,
two transports (operator/templates/seat-checks.sh).

WHY. Every kind child runs under a memory cgroup cap and the gateway runs under
none, so the caps must leave the gateway room: the sum of every kind cgroup's
limit must not exceed the authored machine memory minus a 512 MiB gateway
reserve (the #2465 shape: a 1 GB guest went health-critical when a task and the
gateway shared it). A cgroup a kind of work has not made yet counts at the cap the
daemon WILL write: the authored machine.lane_memory_mb value when the
customer.yaml authors one, else the code default read from the runner itself.
The drafting and litigation kinds of work share the demand cgroup,
so it counts once. The negotiation kind of work shares it too but stages no firm
inputs, so it never makes the cgroup runnable on its own. A
kind of work that cannot run a task on this seat (no firm inputs staged) counts zero; a
cgroup that already exists has run a task and always counts at its live limit.

FALSIFIER: raise a kind default (or an authored lane_memory_mb value) or shrink
machine.memory_mb on a seat with that kind's inputs staged and this exits
non-zero naming the sum.

SMD_SEAT_ROOT prefixes every seat path; it is unset on a seat and set by the
tests to a fixture tree.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from pathlib import Path

import yaml

GATEWAY_RESERVE_MIB = 512
WORK_KINDS_SHARING_DEMAND = ("demand", "drafting", "litigation")


def _root() -> str:
    return os.environ.get("SMD_SEAT_ROOT", "")


def default_caps(doc: dict) -> dict[str, int]:
    """The cap each kind's daemon would write: authored bytes over code defaults."""
    import tasks.daemon as d
    import tasks.demand_work_kind as dl

    defaults = {"medchron": int(d.DEFAULT_MEMORY_MAX), "demand": int(dl.DEFAULT_MEMORY)}
    try:
        from tasks.work_kind_memory import authored_bytes
    except ImportError:
        return defaults
    defaults.update({k: int(v) for k, v in authored_bytes(doc).items()})
    return defaults


def runners_words() -> Callable[[dict], dict]:
    """What puts the settings under the words the runner reads, whichever the file uses.
    A bundle from before the runner translated them reads the file as written."""
    try:
        from tasks.seat_config import canonical
    except ImportError:
        return dict
    return canonical


def runnable_work_kinds(cfg: Path) -> dict[str, bool]:
    return {
        "medchron": (cfg / "medchron-firm.yaml").is_file(),
        "demand": any(
            (cfg / work_kind / f"{work_kind}-firm.yaml").is_file() for work_kind in WORK_KINDS_SHARING_DEMAND
        ),
    }


def live_cap(cgroup_root: Path, name: str) -> int | None:
    for f in (cgroup_root / name / "memory.max", cgroup_root / "memory" / name / "memory.limit_in_bytes"):
        if f.is_file():
            value = f.read_text().strip()
            return int(value) if value.isdigit() else None
    return None


def counted_caps(defaults: dict[str, int], runnable: dict[str, bool], cgroup_root: Path) -> dict[str, int]:
    caps: dict[str, int] = {}
    for name, default in defaults.items():
        live = live_cap(cgroup_root, name)
        if live is not None:
            caps[name] = live
        elif runnable.get(name):
            caps[name] = default
    return caps


def main() -> int:
    root = _root()
    cfg = Path(f"{root}/var/lib/smd-config")
    in_its_words = runners_words()
    with open(cfg / "customer.yaml", encoding="utf-8") as fh:
        doc = in_its_words(yaml.safe_load(fh) or {})
    mb = int((doc.get("machine") or {}).get("memory_mb") or 0)
    if mb <= 0:
        print("machine.memory_mb is not authored", file=sys.stderr)
        return 1
    caps = counted_caps(default_caps(doc), runnable_work_kinds(cfg), Path(f"{root}/sys/fs/cgroup"))
    budget = (mb - GATEWAY_RESERVE_MIB) * 1024 * 1024
    total = sum(caps.values())
    if total > budget:
        print(
            f"kind memory caps {caps} sum {total} > machine {mb} MiB minus {GATEWAY_RESERVE_MIB} MiB gateway reserve",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
