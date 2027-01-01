"""Read-only probes of the seat a runner kind of work checks before it spends: the
persisted sticky-stop level and which memory controller the guest offers.
Lifted out of ``daemon`` so the kinds of work share them without growing it."""

from __future__ import annotations

from pathlib import Path

CGROUP_ROOT = Path("/sys/fs/cgroup")


def sticky_level(db_path: str) -> str | None:
    """The seat's worst persisted sticky-stop level, read-only; None when no
    state file exists yet (a fresh Machine); 'unknown' on a read error (never
    a fabricated OK). The connector SDK's reader, the one every caller outside
    the gateway shares. Loaded when asked, not with this module: the kind-proofs
    validator loads ``work_kind_proof`` (which loads this) where the SDK is not
    installed (the Deploy publish step, the overlay's tests), and reads no seat."""
    from operator_connector_sdk import seat_stop

    return seat_stop.level(db_path)


def memory_cap_mode(cgroup_root: Path = CGROUP_ROOT) -> str:
    """Which memory controller this guest offers: ``cgroup2`` (unified root),
    ``cgroup1`` (the hybrid layout Fly Machines run: v2 mounted bare at
    /sys/fs/cgroup/unified with no controllers, memory on the v1 mount), or
    ``none``. Probed live on a firm seat 2026-08-31: no
    ``cgroup.controllers`` at the root, ``cgroup ... memory`` in /proc/mounts."""
    try:
        if "memory" in (cgroup_root / "cgroup.controllers").read_text().split():
            return "cgroup2"
    except OSError:
        pass
    if (cgroup_root / "memory" / "cgroup.procs").exists():
        return "cgroup1"
    return "none"
