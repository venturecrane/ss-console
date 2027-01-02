"""The runner's wheel, as a seat installs it: what it holds of ``document_deliverables`` and ``packs``, and every module of it a
workspace names to a seat, imported from it with no checkout in reach (2027-01-01).

CI's ``runner`` job installs the wheel beside the pins, as the bundle does, so there this is the seat's python. Where the
runner is installed editable, as on a laptop, there is no wheel to ask and this is skipped."""

from __future__ import annotations

import importlib.metadata
import json
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

OPERATOR = Path(__file__).resolve().parents[3]
TAKEN = ("document_deliverables", "packs")


def _shipped() -> list[str]:
    asked = subprocess.run(  # noqa: S603 - this repo's own program
        [sys.executable, "-I", str(OPERATOR / "runners/tasks/seat_shipped.py"), str(OPERATOR)],
        capture_output=True,
        text=True,
        check=True,
    )
    return asked.stdout.split()


@pytest.fixture(scope="module")
def wheel() -> importlib.metadata.Distribution:
    dist = importlib.metadata.distribution("tasks")
    if json.loads(dist.read_text("direct_url.json") or "{}").get("dir_info", {}).get("editable"):
        pytest.skip("the runner is installed editable here: no wheel to ask")
    return dist


def test_it_holds_what_the_runner_imports_beside_it_and_no_more(wheel: importlib.metadata.Distribution) -> None:
    files = [f.as_posix() for f in wheel.files or [] if "__pycache__" not in f.parts]
    assert sorted(f for f in files if f.split("/")[0] in TAKEN) == _shipped()
    for name in _shipped():
        if name.endswith(".toml"):
            tomllib.loads(Path(str(wheel.locate_file(name))).read_text(encoding="utf-8"))


def test_each_module_a_workspace_names_loads_with_no_checkout_in_reach(wheel: importlib.metadata.Distribution) -> None:
    listed = json.loads((OPERATOR / "document_deliverables/tests/rails_seat_names.json").read_text(encoding="utf-8"))
    said = [name.removeprefix("-m ").partition(":")[0] for name in listed]
    modules = sorted(
        {m for m in said if m.split(".")[0] == "tasks" and m != "tasks"} | {"tasks.daemon", "tasks.__main__"}
    )
    assert len(modules) > 20
    program = (
        "import importlib, sys\n"
        "for name in sys.argv[2:]:\n"
        "    importlib.import_module(name)\n"
        "ours = ('tasks', 'document_deliverables', 'packs')\n"
        "held = [m.__file__ for n, m in list(sys.modules.items()) if n.split('.')[0] in ours and getattr(m, '__file__', '')]\n"
        "assert held and not [f for f in held if f.startswith(sys.argv[1]) and 'site-packages' not in f], held\n"
        "print(len(held))\n"
    )
    done = subprocess.run(  # noqa: S603 - this python, on this repo's own modules
        [sys.executable, "-I", "-c", program, str(OPERATOR), *modules],
        cwd="/",
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr[-4000:]
