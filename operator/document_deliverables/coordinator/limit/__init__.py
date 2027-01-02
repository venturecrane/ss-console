"""Every amount our code will let be spent, and the one pair each request's paid runs go through: :func:`give` sets a
run's share aside before it starts, :func:`settle` writes what it took.

THE TABLE. One name for each amount, all in dollars; :func:`micros` is the one conversion, for a caller that counts in
millionths of a dollar. An amount is raised only with the Captain's yes in the pull request
(``scripts/captain-approval-proof.mjs``, which knows a limit by a name that says both ``LIMIT`` and ``USD``).
Not here, because each is somebody's setting: a firm's own numbers (``ops-machine/workspaces.json``, each Operator's
``customer.yaml``), the cap a kind of work declares (its ``kind.toml``), and the Operator's daily pause
(``core/enforcer/pause.py``). Three programs that cannot import this file say their amount again, held equal by
``tests/test_limit.py``: the Broker, ``walled-agent`` and ``ops-triage``.

ON DISK, under a request's home: ``cap_usd``, its limit, written once when it is taken; and for each paid run
``worker-runs/<run>-<n>.given``, what it was given, with ``<run>-<n>.json`` beside it once what it spent is known.
Whatever ran for the request counts, one that left no spend at all it was given. Spend that cannot be read leaves nothing.

Shipped to an Operator, where the look at new emails asks it for the day's amount: the standard library only.
"""

from __future__ import annotations

import fcntl
import json
import math
import os
import re
from pathlib import Path
from typing import Any, NamedTuple

# -- One request, and the agents that work on it -----------------------------------------------------------------------
#: One request, everything in it, where the firm's settings name no ``limit_usd``. Reached: no run starts, and the
#: request goes to SMD (``cost_limit``).
REQUEST_LIMIT_USD = 200.0
#: The least a request must have left for another agent to start. Below it: as if the limit were reached.
AGENT_START_LIMIT_USD = 0.50
#: One look of the Supervisor over the open requests. Reached: the look ends with no order.
SUPERVISOR_LOOK_LIMIT_USD = 1.00
#: One task the older claim runs by itself, where ``--cap-usd`` is not given. Reached: the task stops over its cap.
CLAIMED_TASK_LIMIT_USD = 30.0
#: One walled agent on the client's key. A run that asks for more is given this; the wrapper refuses more.
WALLED_AGENT_LIMIT_USD = 50.0
#: The walled agent's own trial run on the client's key, before a new image's first real one.
WALLED_TRIAL_LIMIT_USD = 0.50
#: One consult of the second agent, where a kind declares no amount. Reached: the consult comes back unfinished.
SECOND_AGENT_LIMIT_USD = 1.50

# -- The Document Library's reader -------------------------------------------------------------------------------------
#: One pass over a firm's files. A pass is given this or what the first fill has left, whichever is less.
LIBRARY_PASS_LIMIT_USD = 3.0
#: The least the first fill must have left for another pass. Below it: the fill is finished, ``capped``.
LIBRARY_PASS_START_LIMIT_USD = 1.0

# -- One run of a chronology, by what it does --------------------------------------------------------------------------
# Set aside from the task's own cap before the run starts, and the run's own stop: one that reaches it comes back unfinished.
#: About 150 text pages or 40 image pages, measured at about 5 cents an image page (2026-12-07), with room to write.
CHRONOLOGY_READ_LIMIT_USD = 8.0
#: About 20 files, at most 40 first pages.
CHRONOLOGY_SORT_LIMIT_USD = 4.0
#: About 20 cited pages (about 1 dollar measured), only the values each shows.
CHRONOLOGY_IMAGE_LIMIT_USD = 3.0
#: 10 pages labelled.
CHRONOLOGY_LABEL_LIMIT_USD = 3.0
#: About 20 page pictures.
CHRONOLOGY_TRANSCRIBE_LIMIT_USD = 4.0
#: At most 12 pages, their facts or the gaps in them.
CHRONOLOGY_FACTS_LIMIT_USD = 4.0
#: One entry written or shortened.
CHRONOLOGY_WRITE_LIMIT_USD = 4.0
#: One entry put right after a check.
CHRONOLOGY_REPAIR_LIMIT_USD = 4.0
#: The firm's form.
CHRONOLOGY_FORM_LIMIT_USD = 6.0
#: One chunk of at most 12 pages against one entry.
CHRONOLOGY_MEASURE_LIMIT_USD = 3.0
#: The whole short-form document, or its repair.
CHRONOLOGY_COMPOSE_LIMIT_USD = 12.0
#: The provider groups of the exhibited files.
CHRONOLOGY_GROUP_LIMIT_USD = 3.0

# -- The negotiation watch ---------------------------------------------------------------------------------------------
#: One run of its readers, and so how much is put before one run. Reached: the run comes back unfinished.
NEGOTIATION_READ_LIMIT_USD = 3.0
#: One slot's readings, where the sitting says nothing of what is left. Reached: the rest wait (``over_cap``).
NEGOTIATION_TASK_LIMIT_USD = 10.0
#: One day's looks at new emails (the Captain, 2026-12-30). Reached: the emails wait for the next day.
NEGOTIATION_DAY_LIMIT_USD = 7.0

# -- Our own tools -----------------------------------------------------------------------------------------------------
#: A replay of a saved task, and a rehearsal of one, where ``--cap-usd`` is not given.
REPLAY_LIMIT_USD = 450.0
REHEARSAL_LIMIT_USD = 20.0
#: One run of the sorter of past misses. Priced before any call; over it, no call is made.
MISS_SORTER_LIMIT_USD = 1.00
#: SMD's hourly look over its own machines.
TRIAGE_LIMIT_USD = 5.0

LIMIT, RUNS = "cap_usd", "worker-runs"


def micros(usd: float) -> int:
    """Dollars in millionths of a dollar, whole."""
    return round(usd * 1_000_000)


def amount(given: Any) -> float:
    """A limit that a firm's settings name, or ValueError for anything that is none."""
    if isinstance(given, bool) or not isinstance(given, int | float) or not 0 < given < math.inf:
        raise ValueError("a cost limit in the settings is not an amount")
    return float(given)


class Given(NamedTuple):
    result: Path  # where what the run spent goes, by its own program or by :func:`settle`
    usd: float


def give(request: Path, run: str, share: float, least: float = 0.0) -> Given | None:
    """``share`` of what the request has left, set aside before the run starts. None when that is nothing, or when less
    than ``least`` is left: start nothing. A share, so that a run which starts another leaves it a part."""
    if not re.fullmatch(r"[a-z][a-z0-9_]*", run) or not 0 < share <= 1:
        raise ValueError("a paid run needs a plain name and a share of at most the whole")
    runs = request / RUNS
    runs.mkdir(parents=True, exist_ok=True)
    with (runs / ".lock").open("a") as lock:  # two starters at once would each be given a share of the same money
        fcntl.flock(lock, fcntl.LOCK_EX)
        if (given := (rest := left(request)) * share) <= 0 or rest < least:
            return None
        taken = (re.fullmatch(rf"{run}-(\d+)\.(?:given|json)", p.name) for p in runs.iterdir())
        n = max((int(m.group(1)) for m in taken if m), default=0) + 1
        _keep(runs / f"{run}-{n}.given", f"{given:.6f}\n")
    return Given(runs / f"{run}-{n}.json", given)


def settle(run: Path, spent: dict[str, float] | None) -> None:
    """What a run given its share took, in dollars by model, for one that could not write it itself: a killed agent's.
    ``None``, or no amount: it stays counted at all it was given."""
    if spent is not None and 0 <= (total := sum(spent.values())) < math.inf:
        split = {model: {"costUSD": round(usd, 6)} for model, usd in spent.items()}
        _keep(run, json.dumps({"total_cost_usd": round(total, 6), "modelUsage": split}) + "\n")


def _keep(path: Path, text: str) -> None:
    """On the disk, name and all, before this returns. Cut short it does no harm: a share is not yet handed to its run,
    and half a settlement is no amount, which counts the run at all it was given."""
    with path.open("w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    folder = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)


def spent(request: Path) -> float:
    """Everything the request's paid runs cost, one not settled at all it was given."""
    runs = request / RUNS
    stems = {p.stem for p in runs.iterdir() if p.suffix in (".json", ".given")} if runs.is_dir() else set[str]()
    took = ((_settled(runs / f"{stem}.json"), runs / f"{stem}.given") for stem in stems)
    return math.fsum(_given(given) if usd is None else usd for usd, given in took)


def _settled(path: Path) -> float | None:
    """What a run cost, None when its file does not say. NaN and a minus are no amounts: either would lift the limit."""
    try:
        said = path.read_text(encoding="utf-8", errors="replace").splitlines()
        usd = [float(json.loads(line)["total_cost_usd"]) for line in said if line.startswith("{")]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return sum(usd) if usd and all(0 <= x < math.inf for x in usd) else None


def _given(path: Path) -> float:
    try:
        # none, or empty: cut short before its run was started
        usd = float(path.read_text(encoding="utf-8", errors="replace").strip() or 0) if path.is_file() else 0.0
    except (OSError, ValueError):
        return math.inf
    return usd if 0 <= usd < math.inf else math.inf


def left(request: Path) -> float:
    """What the request may still cost; 0 when its limit or its spend cannot be read."""
    try:
        rest = float((request / LIMIT).read_text(encoding="utf-8")) - spent(request)
    except (OSError, ValueError):
        return 0.0
    return rest if 0 < rest < math.inf else 0.0
