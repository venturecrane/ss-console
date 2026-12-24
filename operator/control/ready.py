"""Whether this workspace could do a request through the control now, at no cost: ``python -m control.ready``.

Every gate is looked at and says so on a line of its own, ``ok <gate>`` or ``GAP <gate> <code>``. The last line is
``CONTROLREADY <commit>`` when every one is open, and is not there otherwise. Nothing is taken from the seat, no model
is asked, and what is made is thrown away. Before the last line the seat is told the commit, and its answer says
whether it runs the same one: its switch does not go on otherwise. The seat's own side is control/live/ready_seat.py.
"""

from __future__ import annotations

import importlib
import pkgutil
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable
from importlib import metadata
from pathlib import Path
from typing import TYPE_CHECKING, Any

from control.workspace import home as hm

if TYPE_CHECKING:
    from control.live.workspace import Authored
    from control.workspace.wiring import Setup

OPERATOR = Path(__file__).resolve().parents[1]
SENTINEL = "CONTROLREADY"
#: What this very folder's jobs venv is made of (ops-machine/bin/ops-jobs-venv installs these and no others).
PINS = OPERATOR / "requirements" / "jobs.txt"
READER_SETTINGS = Path("/opt/ops/finisher/reader-settings.json")
SIGNED_IN = ("sudo", "-n", "/opt/ops/bin/workrunner-agent", "--api-ready")
#: The parts of the control that run on the seat, with modules a workspace has not got.
ON_THE_SEAT = ("control.live", "control.tests")
PASS_TICKS = 12


class Gap(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def commit() -> str:
    got = subprocess.run(  # noqa: S603 - a fixed argv, no shell
        ["git", "-C", str(OPERATOR), "rev-parse", "HEAD"],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    if got.returncode or not re.fullmatch(r"[0-9a-f]{40}", got.stdout.strip()):
        raise Gap("no_commit")
    return got.stdout.strip()


def pins(path: Path = PINS) -> None:
    for name, version in re.findall(r"^([A-Za-z0-9._-]+)(?:\[[^\]]*\])?==([^\s;\\]+)", path.read_text(), re.MULTILINE):
        try:
            here = metadata.version(name)
        except metadata.PackageNotFoundError:
            raise Gap(f"not_installed:{name}") from None
        if here != version:
            raise Gap(f"another_version:{name}")


def imports() -> None:
    import control

    for found in pkgutil.walk_packages(control.__path__, "control."):
        if not found.name.startswith(ON_THE_SEAT) and not found.name.endswith("__main__"):
            importlib.import_module(found.name)
    importlib.import_module("control.live.workspace")


def the_checklist() -> None:
    from control import checklist

    checklist.load()


def writable(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryFile(dir=folder):
        pass


def signed_in(argv: tuple[str, ...] = SIGNED_IN) -> None:
    if subprocess.run(list(argv), capture_output=True, check=False).returncode:  # noqa: S603 - a fixed argv, no shell
        raise Gap("no_key")


def offers(setup: Setup) -> None:
    got = setup.seat.offers()
    if not got.get("ok"):
        raise Gap(str(got.get("error")))


def tell(setup: Setup, at: str) -> None:
    got = setup.seat.ready(at)
    if "release" not in got:
        raise Gap(str(got.get("error")))
    if got["release"] != at:
        raise Gap("the_seat_runs_another_commit")


def every_state() -> None:
    """One invented request, taken, laid out, worked, checked, filed on an invented firm and closed, by stand-ins."""
    from control.tests.workspace_world import Workspace, lay, ready

    with tempfile.TemporaryDirectory(prefix="control-ready-") as made:
        w = Workspace(Path(made), lay(), ready())
        one, seen = w.firm.email("m-1"), set[str]()
        for _ in range(PASS_TICKS):
            w.tick()
            seen |= {verb for verb in w.calls}
        if w.firm.state(one) != "closed" or w.at(one).step != hm.IDLE or len(w.lead.told) != 2:
            raise Gap(f"stopped_at:{w.at(one).step}")
        if not {"offers", "take", "sync", "result"} <= seen:
            raise Gap("a_call_not_made")


def main(say: Callable[[str], None] = print) -> int:
    gaps = 0

    def gate(name: str, look: Callable[[], Any]) -> Any:
        nonlocal gaps
        try:
            got = look()
        except Exception as exc:  # noqa: BLE001 - each gate says so by its own name, and codes only
            gaps += 1
            say(f"GAP {name} {getattr(exc, 'code', None) or type(exc).__name__}")
            return None
        say(f"ok {name}")
        return got

    at = gate("commit", commit)
    gate("pins", pins)
    gate("imports", imports)
    gate("checklist", the_checklist)
    a: Authored | None = gate("authored", _authored)
    setup: Setup | None = None
    if a is not None:
        setup = gate("setup", _setup)
        if setup is not None:
            gate("parts", lambda: setup.parts_for({"pack": setup.pack}))
            gate("memory", lambda: writable(setup.memory))
            gate("seat", lambda: offers(setup))
    gate("signed_in", signed_in)
    gate("reader_settings", lambda: READER_SETTINGS.stat())
    gate("every_state", every_state)
    if not gaps and setup is not None:
        gate("told_the_seat", lambda: tell(setup, at))
    if not gaps:
        say(f"{SENTINEL} {at}")
    return 1 if gaps else 0


def _authored() -> Authored:
    from control.live.workspace import of_this_workspace

    got = of_this_workspace()
    if got is None:
        raise Gap("no_control_set_up")
    return got


def _setup() -> Setup:
    from control.live.workspace import setup

    got = setup()
    if got is None:
        raise Gap("no_control_set_up")
    return got


if __name__ == "__main__":
    sys.exit(main())

__all__ = ["SENTINEL", "Gap", "every_state", "main"]
