"""The bench's runner: ``python -m bench run [--class control] [--case <id>] [--cases-dir <path>]``, from operator/.

One line per case, ``CASE <id> <slot> <class> pass|fail|void|unfilled <reason>``, then ``BENCH <n>/<total>``: the
slots passed out of the slots asked for. Nothing else is stored: each case runs in a folder that is deleted after.

- ``pass``: the judge found exactly what the case expects.
- ``fail``: the control ran and did something else, or raised.
- ``void``: nothing was proven either way: the case was refused, asked for something it did not save, or has nothing
  to run it.
- ``unfilled``: the slot has no case.

THE CONTROL is a callable given by dotted path (``--entry``), ``handle(ports, record_store_path)``: one pass over
whatever has arrived, called again as the clock moves, until every record is closed and then once more (a finished
request must not be acted on twice). The finished files a case saved are laid in ``staged/`` beside the store.

A READ CASE runs only when it is given both ``--read-entry`` and ``--reasoner``, because it is paid and scripted
answers would prove nothing: ``read_entry(ports, home)`` leaves ``home/control/outcome.json``, and
``reasoner(home)`` makes the live Reasoner. A draft case has no judge yet, so it is void.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib
import shutil
import sys
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bench import judge
from bench.case import Case, CaseRefused, load_case, read_json
from bench.ports import CaseMail, CasePractice, NotSaved
from bench.slots import CLASSES, SET, Slot, load
from control.ports import Ports
from control.reasoners.scripted import NoSavedAnswer, Scripted
from workrunner.standins.clock import ManualClock

ENTRY = "control.entry:handle"
READ_API = "control.coordinator.read"
#: The clock's step between passes, and how long a case may stay open after its last message: past the control's own
#: longest limit (24 hours), so a request that only a limit ends is seen to end.
TICK_S = 60.0
HORIZON_S = 25 * 3600.0


class Void(RuntimeError):
    """Nothing was proven either way; its text is a code."""


@dataclass(frozen=True)
class How:
    entry: str = ENTRY
    read_api: str = READ_API
    read_entry: str | None = None
    reasoner: str | None = None


@dataclass(frozen=True)
class Line:
    case: str
    slot: str
    klass: str
    verdict: str
    reason: str = ""

    def __str__(self) -> str:
        return " ".join(["CASE", self.case, self.slot, self.klass, self.verdict, self.reason]).rstrip()


def named(path: str) -> Any:
    """The module, or the ``module:name`` in it, that ``path`` names; :class:`Void` when it is not there."""
    module, _, name = path.partition(":")
    try:
        found = importlib.import_module(module)
        return getattr(found, name) if name else found
    except ModuleNotFoundError as exc:
        if not f"{module}.".startswith(f"{exc.name}."):
            raise  # it is there, and something it needs is not
        raise Void(f"not_there:{path}") from exc
    except AttributeError as exc:
        raise Void(f"not_there:{path}") from exc


def run_case(case: Case, how: How) -> tuple[str, str]:
    """The case's verdict and why."""
    if case.klass == "draft":
        return "void", "no_judge_for_a_draft_yet"
    try:
        with tempfile.TemporaryDirectory(prefix="bench-") as made:
            why = (_control if case.klass == "control" else _reading)(case, how, Path(made))
    except (Void, CaseRefused) as exc:
        return "void", str(exc)
    except Exception as exc:  # noqa: BLE001 - a control that raises anything has failed its case; only the type is told
        return "fail", f"raised:{type(exc).__name__}"
    return ("fail", why) if why else ("pass", "")


def _stage(case: Case, home: Path) -> None:
    (home / "staged").mkdir()
    for name, _sha in case.stub_files:
        shutil.copyfile(case.folder / "stub" / name, home / "staged" / name)


def _control(case: Case, how: How, home: Path) -> str:
    handle, read = named(how.entry), named(how.read_api)
    _stage(case, home)
    clock, store = ManualClock(home / "clock.db", start=case.as_of), home / "records.db"
    practice, mail = CasePractice(case.folder, clock, home), CaseMail(case, clock, home)
    reasoner = Scripted(case.answers, clock)
    raised: Exception | None = None
    try:
        with contextlib.redirect_stdout(sys.stderr):
            _drive(handle, Ports(practice, mail, reasoner, clock), mail, read, store, case.seat_down)
    except Exception as exc:  # noqa: BLE001 - kept until what the case had not saved is known, then raised below
        raised = exc
    # What a case did not save voids it even when the control swallowed the refusal.
    unsaved = [f"no_saved_answer:{n}" for n in reasoner.missing] + [f"no_saved_read:{n}" for n in practice.missing]
    if unsaved or isinstance(raised, (NoSavedAnswer, NotSaved)):
        raise Void(",".join(dict.fromkeys(unsaved)))
    if raised is not None:
        raise raised
    return judge.control(case, read, store, practice.filed, [m.message_id for _reply, m in mail.sent])


def _drive(
    handle: Callable[[Ports, Path], Any],
    ports: Ports,
    mail: CaseMail,
    read: Any,
    store: Path,
    down: tuple[float, float] | None,
) -> None:
    """Pass after pass, the clock moved between them, until the work is over or the horizon is reached. While the
    seat is down no pass is made: the control learns of it only from the clock."""
    clock, waited = ports.clock, 0.0
    while waited <= HORIZON_S:
        if down and down[0] <= clock.now() < down[1]:
            clock.advance(down[1] - clock.now())
        handle(ports, store)
        arrival = mail.next_arrival()
        if arrival is None and all(read.closed(store, r.id) for r in read.requests(store)):
            break
        step = TICK_S if arrival is None else min(TICK_S, arrival - clock.now())
        clock.advance(step)
        waited = 0.0 if arrival is not None else waited + step
    clock.advance(TICK_S)
    handle(ports, store)


def _reading(case: Case, how: How, home: Path) -> str:
    if not how.read_entry or not how.reasoner:
        raise Void("needs_the_live_reasoner")
    read_entry, make_reasoner = named(how.read_entry), named(how.reasoner)
    known = {p.id for p in named("control.checklist:load")().properties}
    _stage(case, home)
    clock = ManualClock(home / "clock.db", start=case.as_of)
    practice, mail = CasePractice(case.folder, clock, home), CaseMail(case, clock, home)
    with contextlib.redirect_stdout(sys.stderr):
        read_entry(Ports(practice, mail, make_reasoner(home), clock), home)
    if practice.missing:
        raise Void(",".join(f"no_saved_read:{n}" for n in dict.fromkeys(practice.missing)))
    return judge.reading(case, known, home, practice.filed, [m.message_id for _reply, m in mail.sent])


def _found(cases_dir: Path | None) -> dict[str, list[Path]]:
    """Each slot's case folders, by the slot the case itself names."""
    out: dict[str, list[Path]] = {}
    for path in sorted(cases_dir.glob("*/case.json")) if cases_dir else []:
        try:
            slot = str(read_json(path).get("slot"))
        except CaseRefused:
            slot = "unreadable"
        out.setdefault(slot, []).append(path.parent)
    return out


def _fill(slot: Slot, folders: list[Path], slots: dict[str, Slot], how: How) -> list[Line]:
    if not folders:
        reason = "waiting_on_kinds_list" if slot.waiting_on_kinds_list else "no_case"
        return [Line(slot.case or "-", slot.slot, slot.klass, "unfilled", reason)]
    if len(folders) > 1:
        return [Line(f.name, slot.slot, slot.klass, "void", "two_cases_for_one_slot") for f in folders]
    try:
        case = load_case(folders[0], slots)
    except CaseRefused as exc:
        return [Line(folders[0].name, slot.slot, slot.klass, "void", str(exc))]
    return [Line(case.id, slot.slot, slot.klass, *run_case(case, how))]


def bench(
    slots: Sequence[Slot], cases_dir: Path | None, how: How, klass: str | None = None, only: str | None = None
) -> tuple[list[Line], int]:
    """Every line, and how many slots were asked for. A case that names no slot is told, and fills none."""
    by_name, found = {s.slot: s for s in slots}, _found(cases_dir)
    lines, total = [], 0
    for slot in slots:
        folders = found.pop(slot.slot, [])
        if (klass and slot.klass != klass) or (only and only not in {f.name for f in folders}):
            continue
        total += 1
        lines += _fill(slot, folders, by_name, how)
    strays = [f.name for folders in found.values() for f in folders if only in (None, f.name)]
    return lines + [Line(name, "-", "-", "void", "no_such_slot") for name in strays], total


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bench")
    run = parser.add_subparsers(dest="command", required=True).add_parser("run")
    run.add_argument("--class", dest="klass", choices=CLASSES)
    run.add_argument("--case")
    run.add_argument("--cases-dir", type=Path)
    run.add_argument("--set", type=Path, default=SET)
    run.add_argument("--entry", default=ENTRY)
    run.add_argument("--read-api", default=READ_API)
    run.add_argument("--read-entry")
    run.add_argument("--reasoner")
    args = parser.parse_args(argv)
    if args.cases_dir and not args.cases_dir.is_dir():
        parser.error("--cases-dir is not a folder")
    how = How(args.entry, args.read_api, args.read_entry, args.reasoner)
    lines, total = bench(load(args.set), args.cases_dir, how, args.klass, args.case)
    if args.case and not lines:
        parser.error("no such case")
    passed = sum(line.verdict == "pass" for line in lines)
    print(*lines, f"BENCH {passed}/{total}", sep="\n")
    return 0 if passed == total and total == len(lines) else 1


__all__ = ["How", "Line", "bench", "main", "run_case"]
