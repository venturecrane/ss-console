"""The programs smd-ops runs find every module they use with only what that machine has installed.

It holds this tree and PyYAML, and pulls new code without installing anything. On 2026-12-31 the hourly work check
stopped at an import and the miss collector failed at one it makes only while reading a seat; CI has every package
installed, so nothing there saw it."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

OPERATOR = Path(__file__).resolve().parents[2]
TRIAGE = OPERATOR / "ops-machine" / "bin" / "ops-triage"
PROGRAMS = sorted(set(re.findall(r"python3 (bin/[a-z_-]+\.py)", TRIAGE.read_text(encoding="utf-8"))))

#: Loads a program, then makes every import that it and bin's own modules leave until they run.
CHILD = """
import ast, importlib, runpy, sys
from pathlib import Path
root, program = Path(sys.argv[1]), sys.argv[2]
sys.argv = [program]
runpy.run_path(str(root / program), run_name="loaded_only")
sys.path.append(str(root / "hermes-smd-overlay"))  # as lib/work_health_could_not.py does before its own late import
elsewhere = {"anthropic"}  # the miss classifier's, which only a firm's workspace runs, in its task runner's Python
own = [getattr(m, "__file__", None) or "" for m in list(sys.modules.values())]
for path in [str(root / program), *(f for f in own if Path(f).is_relative_to(root / "bin"))]:
    for node in ast.walk(ast.parse(Path(path).read_bytes())):
        if isinstance(node, ast.Import):
            for name in {n.name for n in node.names} - elsewhere:
                importlib.import_module(name)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            exec(ast.unparse(node), {})
"""

#: Has the collector read one seat with nothing new in its record, through its own path to the hourly check's reader.
READS_A_SEAT = """
import runpy, sys
from bin.lib import seam_pull
row = {"id": "0", "ts": "2026-01-01T00:00:00Z", "event_type": "NOTHING", "payload_json": "{}"}
class Seat:
    def read_page(self, _kind, cursor=None, table=None):
        return {"entries": [] if cursor else [row], "cursor": None}
seam_pull.seam_client_from_env = lambda _slug: Seat()
program = sys.argv[1]
sys.argv = [program, "--seat", "seat-one", "--state", sys.argv[2], "--fixes", sys.argv[2] + "/fixes"]
runpy.run_path(program, run_name="__main__")
"""


def _run(tmp_path: Path, code: str, *args: str) -> subprocess.CompletedProcess[str]:
    packages = tmp_path / "installed"
    packages.mkdir()
    (packages / "yaml").symlink_to(Path(yaml.__file__).parent)
    env = {"PATH": os.defpath, "HOME": str(tmp_path), "PYTHONPATH": f"{OPERATOR}{os.pathsep}{packages}"}
    # -S: none of what this interpreter has installed.
    argv = [sys.executable, "-S", "-c", code, *args]
    return subprocess.run(  # noqa: S603 - a fixed argv: this interpreter on code written in this file
        argv, env=env, cwd=OPERATOR, capture_output=True, text=True, timeout=120
    )


def test_the_programs_are_read_from_the_machines_own_script() -> None:
    assert len(PROGRAMS) >= 2


@pytest.mark.parametrize("program", PROGRAMS)
def test_every_module_a_program_uses_is_found(program: str, tmp_path: Path) -> None:
    ran = _run(tmp_path, CHILD, str(OPERATOR), program)
    assert ran.returncode == 0, ran.stderr[-2000:]


def test_the_collector_reads_a_seat(tmp_path: Path) -> None:
    ran = _run(tmp_path, READS_A_SEAT, "bin/miss-collect.py", str(tmp_path / "state"))
    assert ran.returncode == 0, ran.stdout + ran.stderr[-2000:]
