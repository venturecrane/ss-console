"""The runner core imports no kind of work (ADR 0103).

Until 2026-11-04 the chronology kind of work WAS the daemon's base class, so the core
imported the chronology's firm config, coverage, allowance and update modules,
and every kind of work inherited them. The core is generic now: each module below is
imported in a FRESH interpreter (nothing the test process already loaded can
hide an import), and afterwards no kind package (``tasks.medchron``,
``tasks.demand``, ``tasks.drafting``, ``tasks.litigation``, ``tasks.negotiation``,
``tasks.records``) and no kind module (``jobs.*_lane``)
may be in ``sys.modules``.

``tasks.work_kind_modules`` is in the list on purpose: it names every kind of work, but imports each
one only inside ``_module`` when the kind of work is started, never at import.

THE CHECK CAN FAIL: ``test_the_check_fails_on_a_core_module_that_imports_a_lane``
copies the package, adds ``from .medchron import config`` to the copy's
``daemon.py`` and asserts the same check reports it. Run by hand on 2026-11-04
before the extraction, the check named nine ``tasks.medchron.*`` modules under
``tasks.daemon`` and two under ``tasks.llm``.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

CORE = (
    "tasks.daemon",
    "tasks.work_kind_modules",
    "tasks.child",
    "tasks.llm",
    "tasks.firm_levers",
    "tasks.budget",
    "tasks.ledger",
    "tasks.limits",
    "tasks.proof_run",
    "tasks.proof_mode",
    "tasks.work_kind_proof",
)
WORK_KIND_PACKAGES = frozenset({"medchron", "demand", "drafting", "litigation", "negotiation", "records"})

_PROBE = r"""
import importlib, json, sys
root = sys.argv[2]
if root:
    sys.path.insert(0, root)
importlib.import_module(sys.argv[1])
lanes = set(json.loads(sys.argv[3]))
print(json.dumps(sorted(
    m for m in sys.modules
    if m.startswith("tasks.") and (m.split(".")[1] in lanes or m.split(".")[1].endswith("_work_kind"))
)))
"""


def work_kind_modules_after_import(module: str, root: Path | None = None) -> list[str]:
    """The kind modules in ``sys.modules`` after importing ``module`` alone, in
    a fresh interpreter (``root``: a package copy to import from instead)."""
    r = subprocess.run(  # noqa: S603 - argv is this interpreter, a literal script and module names from CORE
        [sys.executable, "-c", _PROBE, module, str(root or ""), json.dumps(sorted(WORK_KIND_PACKAGES))],
        capture_output=True,
        text=True,
        cwd=tempfile.gettempdir(),  # never the source tree: import what is installed
        timeout=120,
    )
    assert r.returncode == 0, f"importing {module} failed:\n{r.stderr[-2000:]}"
    return list(json.loads(r.stdout.strip().splitlines()[-1]))


@pytest.mark.parametrize("module", CORE)
def test_a_core_module_imports_no_work_kind(module: str) -> None:
    assert work_kind_modules_after_import(module) == [], f"{module} pulls in a lane"


def test_the_check_fails_on_a_core_module_that_imports_a_work_kind(tmp_path: Path) -> None:
    """FALSIFIER of the check above: the same probe on a copy whose daemon.py
    imports the chronology config must name it."""
    import tasks

    src = Path(tasks.__file__).resolve().parent
    dst = tmp_path / "pkg" / "tasks"
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__"))
    daemon_py = dst / "daemon.py"
    daemon_py.write_text(daemon_py.read_text(encoding="utf-8") + "\nfrom .medchron import config as _bad\n")
    found = work_kind_modules_after_import("tasks.daemon", root=tmp_path / "pkg")
    assert "tasks.medchron.config" in found
