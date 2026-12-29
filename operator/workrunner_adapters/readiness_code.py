"""Which checkout's code a sweep's job children actually run (readiness_sweep.py ``prepare``).

WHY (2026-12-13). The workspace's jobs venv has ``jobs``, ``records_contract`` and ``operator_connector_sdk``
installed EDITABLE from the main checkout (~/dev/ss-console), and a job's step runs in a child Python that does not
take the sweep's own path: the work runner's child (workrunner/core/executor.py ``CHILD_ARGV``, ``-P`` with only
the runner's own package parent on PYTHONPATH) and an isolated child (``-I``, as the seat-side and litigation
children run). So a sweep run from a clone of a PR branch silently exercised MAIN's job and contract code: the proof
of a job-code PR measured the wrong code, with no sign of it.

So the sweep asks the interpreter its children run, three ways, where each of those packages (and the runner's own)
is imported from, and records it (``code_roots``). Each location is placed by its own git top-level, never by being
under a folder: a worktree nested in the main checkout (.claude/worktrees/X) is another checkout. Any not of the
sweep's own checkout marks the report ``code_from: other_checkout``, prints a loud line, and the sweep cannot pass;
one git cannot place reads ``unknown`` and cannot pass either. Paths and module names only.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

#: The packages a job's step imports whose code a branch changes.
PACKAGES = ("tasks", "records_contract", "operator_connector_sdk", "packs", "workrunner", "workrunner_adapters")
_PROBE = (
    "import importlib.util, json\n"
    "out = {}\n"
    f"for name in {PACKAGES!r}:\n"
    "    try:\n"
    "        spec = importlib.util.find_spec(name)\n"
    "    except (ImportError, ValueError):\n"
    "        spec = None\n"
    "    loc = (spec.origin or (list(spec.submodule_search_locations or []) or [None])[0]) if spec else None\n"
    "    out[name] = loc\n"
    "print(json.dumps(out))\n"
)


def _probe(python: str, flags: list[str], env: dict[str, str] | None, run: Callable[..., Any]) -> dict[str, Any]:
    try:
        done = run([python, *flags, "-c", _PROBE], capture_output=True, text=True, timeout=60, env=env, check=False)
        got = json.loads(done.stdout.strip().splitlines()[-1])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return {"error": "probe_failed"}
    return got if isinstance(got, dict) else {"error": "probe_failed"}


def toplevel(path: Path, run: Callable[..., Any] = subprocess.run) -> str:
    """The git checkout ``path`` belongs to (``git rev-parse --show-toplevel`` from its folder), or "" when git
    cannot say (not in a checkout, git missing): a worktree nested in another checkout is its OWN top-level."""
    folder = path if path.is_dir() else path.parent
    try:
        done = run(["git", "-C", str(folder), "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                   timeout=30, check=False)  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return ""
    return str(Path(done.stdout.strip()).resolve()) if done.returncode == 0 and done.stdout.strip() else ""


def code_roots(repo: Path, python: str = sys.executable, run: Callable[..., Any] = subprocess.run) -> dict[str, Any]:
    """Where the job children's interpreter imports each of ``PACKAGES`` from, three ways: as the runner's child
    (``-P`` and its environment), as an isolated child (``-I``), and as the litigation lane's child (plain
    ``sys.executable -m tasks``, litigation_sitting ``run_child``: the caller's own environment and folder). Each
    location is judged by its own git top-level against the sweep's: the same one is this checkout; another (a
    worktree nested in it included) is ``outside_repo``; one git cannot place is ``unknown_root``."""
    from workrunner.core.executor import CHILD_ARGV, CHILD_ENV

    flags = [a for a in CHILD_ARGV[1:] if a.startswith("-") and a != "-m"]
    views = {
        "runner_child": _probe(python, flags, dict(CHILD_ENV), run),
        "isolated_child": _probe(python, ["-I"], None, run),
        "litigation_child": _probe(python, [], dict(os.environ), run),
    }
    mine = toplevel(repo)
    tops: dict[str, str] = {}
    outside, unknown = [], []
    for view, got in views.items():
        for name, loc in got.items():
            if name == "error" or not loc:
                continue
            place = str(Path(str(loc)).resolve())
            tops.setdefault(place, toplevel(Path(place)))
            if not tops[place] or not mine:
                unknown.append(f"{view}:{name}")
            elif tops[place] != mine:
                outside.append(f"{view}:{name}")
    return {"python": python, "repo": mine or str(repo.resolve()), **views, "outside_repo": sorted(outside),
            "unknown_root": sorted(unknown)}  # fmt: skip


__all__ = ["PACKAGES", "code_roots", "toplevel"]
