"""Which checkout's code a sweep's job children actually run (readiness_sweep.py ``prepare``).

WHY (2026-12-13). The workspace's jobs venv has ``jobs``, ``records_contract`` and ``operator_connector_sdk``
installed EDITABLE from the main checkout (~/dev/ss-console), and a job's step runs in a child Python that does not
take the sweep's own path: the work runner's child (workrunner/core/executor.py ``CHILD_ARGV``, ``-P`` with only
the runner's own package parent on PYTHONPATH) and an isolated child (``-I``, as the seat-side and litigation
children run). So a sweep run from a clone of a PR branch silently exercised MAIN's job and contract code: the proof
of a job-code PR measured the wrong code, with no sign of it.

So the sweep asks the interpreter its children run, both ways, where each of those packages (and the runner's own)
is imported from, and records it (``code_roots``). Any that is not under the repo the sweep itself runs from marks
the report ``code_from: other_checkout``, prints a loud line, and the sweep cannot pass. Paths and module names
only.
"""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

#: The packages a job's step imports whose code a branch changes.
PACKAGES = ("jobs", "records_contract", "operator_connector_sdk", "packs", "workrunner", "workrunner_adapters")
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


def code_roots(repo: Path, python: str = sys.executable, run: Callable[..., Any] = subprocess.run) -> dict[str, Any]:
    """Where the job children's interpreter imports each of ``PACKAGES`` from, as the runner's child (``-P`` and
    its environment) and as an isolated child (``-I``), and which of those are outside ``repo``."""
    from workrunner.core.executor import CHILD_ARGV, CHILD_ENV

    flags = [a for a in CHILD_ARGV[1:] if a.startswith("-") and a != "-m"]
    views = {
        "runner_child": _probe(python, flags, dict(CHILD_ENV), run),
        "isolated_child": _probe(python, ["-I"], None, run),
    }
    root = repo.resolve()
    outside = sorted(
        f"{view}:{name}"
        for view, got in views.items()
        for name, loc in got.items()
        if name != "error" and loc and not Path(str(loc)).resolve().is_relative_to(root)
    )
    return {"python": python, "repo": str(root), **views, "outside_repo": outside}


__all__ = ["PACKAGES", "code_roots"]
