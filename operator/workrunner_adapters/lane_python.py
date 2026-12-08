"""Whether this python can run a job of a lane: every module the lane imports importable, and our own packages
read from this checkout, never a copy installed beside it.

    python -m workrunner_adapters.lane_python --check-kind <kind>     exit 0 yes, 1 no (one line why)
    python -m workrunner_adapters.lane_python --check-all             every lane's modules (ops-jobs-venv)

bin/ops-workrunner-run asks before it starts a job's driver, with the claim's kind. A job runs in the
workspace's jobs venv (operator/runners/jobs/.venv, made and kept current by ops-machine/bin/ops-jobs-venv),
and a step runs in a child that sees only that python's own site-packages (workrunner/core/executor.py
CHILD_ENV), so whatever the lane imports must be installed there. Each module is imported, not only found,
so an older install that lacks a module fails here, before anything is taken.

OUR OWN PACKAGES (``jobs``, ``smokeball_connector``, ``records_contract``) must resolve inside this checkout:
an install that COPIED them (not editable) goes stale at the next pull while the checkout moves on, and a job
then runs one version of the pack against another of the contract. Such a copy is reported as stale like a
missing module, so the run refreshes the venv (editable) once before it would hold the job.

THE PINS. ops-jobs-venv writes the sha256 of the pin file it installed (operator/requirements/jobs.txt)
beside the venv; a venv whose pins are not this checkout's is stale too, so a new pinned dependency is
installed before a job needs it, not discovered at an import inside a step.

tests/test_lane_python.py derives each lane's contract modules from the pack's own imports, so NEEDED is the
one place they are written.
"""

from __future__ import annotations

import hashlib
import importlib
import sys
from pathlib import Path

#: This checkout's operator tree: where our own packages must be read from.
OPERATOR = Path(__file__).resolve().parents[1]
#: The pin file the venv was installed from (ops-jobs-venv), and where the venv keeps its sha256.
PINS = OPERATOR / "requirements" / "jobs.txt"
PINS_STAMP = ".jobs-pins.sha256"
#: Our own packages: never a copy installed beside the checkout.
OURS = ("jobs", "smokeball_connector", "records_contract")
COMMON = ("jobs", "smokeball_connector")
NEEDED: dict[str, tuple[str, ...]] = {
    "drafting": (*COMMON, "docx"),
    "chron": (*COMMON, "docx", "olefile", "extract_msg"),
}
#: The work runner's kinds that are not a document class (seat_job KIND_OF): their lanes.
LANE_OF_KIND = {"medical_chronology": "chron", "revise_medical_chronology": "chron"}


def lane_of_kind(kind: str) -> str:
    """The lane a switched-on kind runs in (a document class and its revision are the drafting lane's)."""
    return LANE_OF_KIND.get(kind, "drafting")


def _copied(name: str, module: object) -> bool:
    """Whether one of our own packages was read from outside this checkout (an installed copy)."""
    if name.split(".")[0] not in OURS:
        return False
    path = getattr(module, "__file__", None)
    if not isinstance(path, str):
        return False  # a namespace or a stand-in: nothing on disk to compare
    return OPERATOR not in Path(path).resolve().parents


def pins_current(prefix: Path | None = None) -> bool:
    """Whether this python's venv was installed from this checkout's pin file (the stamp ops-jobs-venv wrote)."""
    stamp = (prefix or Path(sys.prefix)) / PINS_STAMP
    try:
        return stamp.read_text().strip() == hashlib.sha256(PINS.read_bytes()).hexdigest()
    except OSError:
        return False


def missing(lane: str) -> list[str]:
    """The modules a run of ``lane`` needs that this python cannot import, or reads from an installed copy, and
    the pins when the venv was installed from other ones."""
    out = [] if pins_current() else ["requirements/jobs.txt (the venv's pins are not this checkout's)"]
    return out + modules_missing(NEEDED[lane])


def modules_missing(names: tuple[str, ...]) -> list[str]:
    """Of ``names``, those this python cannot import, or reads from an installed copy of ours."""
    out = []
    for name in names:
        try:
            module = importlib.import_module(name)
        except ImportError:
            out.append(name)
            continue
        if _copied(name, module):
            out.append(f"{name} (an installed copy, not this checkout)")
    return out


def every_lane_missing() -> list[str]:
    """What any lane would find missing, the pins aside: ops-jobs-venv reads this (``--check-all``) to decide
    whether the venv already is what it would make, so a module a lane needs, ours or a pinned one, is
    installed by a refresh rather than reported current."""
    return modules_missing(tuple(dict.fromkeys(name for lane in NEEDED.values() for name in lane)))


def not_runnable_here(lane: str) -> str | None:
    """None when this python holds everything a run of ``lane`` needs; else the one line that says what is
    missing."""
    gone = missing(lane)
    if not gone:
        return None
    return f"cannot run {lane} in {sys.executable}: {', '.join(gone)} not importable; run it with the jobs venv"


def refused_here(lane: str) -> bool:
    """True, with its one line on stderr, when this python cannot run a job of ``lane``."""
    why = not_runnable_here(lane)
    if why:
        print(why, file=sys.stderr)
    return bool(why)


def main(argv: list[str]) -> int:
    """``--check-kind <kind>``: exit 0 when this python can run a job of that kind, else 1 with the one line.
    ``--check-all``: exit 0 when it holds every lane's modules (the pins aside), else 1 with what is missing."""
    if argv == ["--check-all"]:
        gone = every_lane_missing()
        if gone:
            print(f"missing for some lane in {sys.executable}: {', '.join(gone)}", file=sys.stderr)
        return 1 if gone else 0
    if len(argv) != 2 or argv[0] != "--check-kind":
        print("usage: python -m workrunner_adapters.lane_python --check-kind <kind> | --check-all")
        return 2
    return 1 if refused_here(lane_of_kind(argv[1])) else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
