"""A paid run a lead starts beside itself on a row (row_tools ``prepare`` and ``recipe``): one at a time per row,
its ceiling reserved before it starts, run detached to its own end.

ONE AT A TIME. ``side.pid`` in the row's home names the run that holds the row: its pid, its start time
(``ps -o lstart``, as bin/ops-supervisor's ``alive`` reads it), its kind and its reservation. It is created whole and
exclusively (written to a temporary file, then ``os.link``ed into place, which fails when one is there), under
``side.lock`` so a stale one is cleared by one starter only. A claim whose process is gone, or is another process
now, is stale. While one kind holds the row the other is refused.

ITS CEILING, BEFORE IT STARTS. The starter reserves ``worker-runs/<kind>-<n>.given`` at prepare_reads
``side_ceiling`` (half of what the conversation has left, as bin/ops-supervisor counts it) before the run is begun,
so the run never pulls or pays before its limit is on the row; a resumed recipe reserves what its task may still pay,
and is refused when the ceiling does not cover that. The run is told its reservation in ``OPS_SIDE_RUN``
(``<row> <kind>-<n>``), and a ``-run`` verb without it is refused: only the run a starter began is one.
"""

from __future__ import annotations

import fcntl
import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

CLAIM, LOCK, ENV = "side.pid", "side.lock", "OPS_SIDE_RUN"


def started_at(pid: int) -> str:
    """When the process began, as ``ps -o lstart=`` gives it (bin/ops-supervisor ``started_at``); "" when it is gone."""
    argv = ["ps", "-o", "lstart=", "-p", str(pid)]
    got = subprocess.run(argv, capture_output=True, text=True, check=False)  # noqa: S603 - ps on one pid, as bin/ops-supervisor asks it
    return " ".join(got.stdout.split())


def holder(home: Path) -> tuple[str, str] | None:
    """(kind, reservation) of the run that holds the row, alive and begun when its claim says; else None."""
    try:
        pid, at, kind, stem = (home / CLAIM).read_text(encoding="utf-8").strip().split("|")
        return (kind, stem) if at and started_at(int(pid)) == at else None
    except (OSError, ValueError):
        return None


def _write(home: Path, pid: int, kind: str, stem: str, *, new: bool) -> bool:
    tmp = home / f"{CLAIM}.{os.getpid()}"
    tmp.write_text(f"{pid}|{started_at(pid)}|{kind}|{stem}\n", encoding="utf-8")
    try:
        if new:
            os.link(tmp, home / CLAIM)  # fails when a claim is there: exclusive, and whole when it lands
        else:
            os.replace(tmp, home / CLAIM)
        return True
    except FileExistsError:
        return False
    finally:
        tmp.unlink(missing_ok=True)


def _claim(home: Path, kind: str) -> str:
    """ "" when this process now holds the row for ``kind``; else ``running`` or ``refused:<kind>_running``."""
    home.mkdir(parents=True, exist_ok=True)
    with (home / LOCK).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        held = holder(home)
        if held:
            return "running" if held[0] == kind else f"refused:{held[0]}_running"
        (home / CLAIM).unlink(missing_ok=True)  # stale: its run is gone
        return "" if _write(home, os.getpid(), kind, "", new=True) else "running"


def start(home: Path, kind: str, cmd: Sequence[str], log: Path, *, need: float | None = None) -> str:
    """The run begun detached, its ceiling reserved first: ``started``, ``running``, ``refused:<why>``. Never waits.
    ``need``: a resumed run's reservation, exactly what its task may still pay (its first cap less its spend); refused,
    nothing started, when the ceiling does not cover it."""
    from document_deliverables.support.prepare_reads import reserve, row_spent, settle, side_ceiling

    if why := _claim(home, kind):
        return why
    ceiling = side_ceiling(home)
    if ceiling <= 0 or (need is not None and ceiling + 0.005 < need):
        (home / CLAIM).unlink(missing_ok=True)
        return f"refused:over_cap {row_spent(home):.2f}"
    given = reserve(home, kind, ceiling if need is None else min(need, ceiling))
    try:
        with log.open("a", encoding="utf-8") as out:
            child = subprocess.Popen(  # noqa: S603 - row_tools' own run verb, on this row, with the arguments it was given
                [sys.executable, "-m", "document_deliverables.support.row_tools", *cmd],
                stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.DEVNULL, start_new_session=True,
                env={**os.environ, ENV: f"{home.name} {given.stem}"},
            )  # fmt: skip
    except OSError:
        settle(given, 0.0)
        (home / CLAIM).unlink(missing_ok=True)
        return "failed:not_started"
    _write(home, child.pid, kind, given.stem, new=False)
    return "started"


def given(home: Path, kind: str) -> Path | None:
    """This process's reservation (the ``<kind>-<n>.json`` it settles) when a starter began it for ``kind`` on this
    row and it is not yet settled."""
    from document_deliverables.support.prepare_reads import RUNS

    row, _, stem = os.environ.get(ENV, "").partition(" ")
    path = home / RUNS / f"{stem}.json"
    if row != home.name or not stem.startswith(f"{kind}-") or not path.with_suffix(".given").is_file():
        return None
    return None if path.exists() else path


def hold(home: Path, kind: str, given: Path) -> None:
    """The run's own claim, written by the run itself as it begins (its pid and start time), so no starter's late
    write or a reused pid stands for it."""
    _write(home, os.getpid(), kind, given.stem, new=False)


def release(home: Path) -> None:
    """The run's claim given up as it ends, when it is still its own; and when the row was delivered or closed while
    the run held it, the row's laid-out matter deleted now (seat_home ``drop_matter_side`` left it to the run)."""
    try:
        if (home / CLAIM).read_text(encoding="utf-8").split("|")[0] == str(os.getpid()):
            (home / CLAIM).unlink()
    except OSError:
        return
    if (home / ".DELIVERED").exists() or (home / "closed.json").exists():
        from document_deliverables.seat.calls.seat_home import drop_matter_side

        drop_matter_side(home)


def limit(path: Path) -> float:
    """A reservation's limit, from its ``.given``."""
    return float(path.with_suffix(".given").read_text(encoding="utf-8").strip())
