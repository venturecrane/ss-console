"""The Supervisor's look (README.md, component 6), run by bin/ops-monitor on its timer where the switch is on.

    python -m document_deliverables.supervisor --seat-app A --repo R --model M

Starts the Coordinator on a new request. Shows the Supervisor (pages/supervisor.md) every open one, when one has stopped
or else hourly, and carries out its order: start the stopped step again, once, or tell SMD. No order means the same.
A scheduled run is never shown to it: :func:`again` starts a stopped one, and after :data:`STARTS` starts tells SMD.
"""

from __future__ import annotations

import re
import subprocess
import sys
import time
import traceback
import uuid

from document_deliverables import agents
from document_deliverables.coordinator import place_from
from document_deliverables.finish import Route, not_yet
from document_deliverables.plumbing import AWAITING, PAUSED, ready_made, take, thread
from document_deliverables.record import Place, Record

LOOK_EVERY_S, LOOK_USD = 3600.0, 1.00
LOOK_S = 600.0  # it runs inside bin/ops-monitor's tick, which nothing else may wait on
STARTS, UNFINISHED = 3, "routine_unfinished"  # the code SMD is told a scheduled run under
ORDER = re.compile(r"^(RESTART|SMD) ([0-9A-HJKMNP-TV-Z]{26})\b:? ?(.*)$", re.M)
ASK = """
You need no tools. Every open request, and where it stands:
{lines}
Give one line for each request that needs something, and nothing for one you leave alone:
RESTART <request>
SMD <request> <the one plain line for SMD>"""


def start(place: Place, row: str) -> None:
    """The request's Coordinator, on its own, under ops-job so the workspace is not stopped beneath it."""
    cmd = [agents.OPS_TASK, sys.executable, "-m", "document_deliverables.coordinator", row,
           "--seat-app", place.seat_app, "--repo", str(place.repo), "--model", place.model]  # fmt: skip
    with (place.home / "logs" / "monitor.log").open("a", encoding="utf-8") as log:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)  # noqa: S603 - no shell: fixed program paths, and a row id matched as one


def running(rec: Record) -> bool:
    if free := rec.take():
        rec.drop()
    return not free


def stands(rec: Record, moving: bool) -> str:
    s, now = rec.state, time.time()
    how = "moving" if moving else f"stopped ({s['stopped'] or 'killed'})"
    return (f"{rec.row}: step {s['step'] or 'not begun'}, {how}; open {(now - s['opened']) / 60:.0f} minutes, last step "
            f"begun {(now - s['at']) / 60:.0f} minutes ago; started again {s['restarts']} times")  # fmt: skip


def orders(place: Place, lines: list[str]) -> dict[str, tuple[str, str]]:
    out = place.home / "state" / "monitor" / "eight" / "look.json"
    message = f"Read {agents.PAGES / 'supervisor.md'} and do what it says.\n" + ASK.format(lines="\n".join(lines))
    try:
        agents.launch(place, message, LOOK_USD, str(uuid.uuid4()), out, seconds=LOOK_S)
        said = agents.words(agents.answer(out))
    except (agents.Stopped, agents.CostLimit):
        return {}
    return {row: (verb, line.strip()) for verb, row, line in ORDER.findall(said)}


def begin(rec: Record, rows: list[str]) -> None:
    """A new request started, once no other of its conversation is open before it: the second reads the first's reply.
    One that waits is read on the seat at each look: the seat ends a request nobody reads (its deadline). One that waits
    for the firm's yes holds up no other."""
    same = [Record(rec.place, r) for r in rows if take.conversation(rec.home.parent / r) == take.conversation(rec.home)]
    same = [r for r in same if r.row == rec.row or r.state["stopped"] != AWAITING]
    if same[0].row == rec.row and not any("at" in r.state for r in same[1:]):
        rec.save(stopped="")
        start(rec.place, rec.row)
    else:
        Route(rec, Route.open_seat(rec)).ours()


def carry_out(rec: Record, moving: bool, verb: str, line: str) -> None:
    if moving:
        slow = rec.dir / "slow"  # told once, beside the state its Coordinator is writing; the request goes on
        if verb == "SMD" and not slow.exists():
            rec.tell_smd("supervisor", line)
            slow.touch()
    elif verb != "SMD" and not rec.state["restarts"]:
        rec.save(restarts=1)
        start(rec.place, rec.row)
    else:
        rec.tell_smd("supervisor", line or f"Stopped twice at the step {rec.state['step']}: {rec.state['stopped']}.")
        rec.close("person:supervisor")


def again(rec: Record, name: str) -> None:
    if (starts := rec.state["restarts"] + 1) < STARTS:
        rec.save(restarts=starts)
        return start(rec.place, rec.row)
    if not rec.state["told"]:
        line = f"The scheduled {name} run {rec.row} did not finish after {STARTS} starts ({rec.state['stopped'] or 'killed'}). "
        rec.tell_smd(UNFINISHED, line + "The seat's record of that run says where it stands.")
        rec.save(told=UNFINISHED)
    rec.close(f"person:{UNFINISHED}")


def resume(rec: Record, why: str, rows: list[str]) -> None:
    """A request a pause holds, begun again at every look, and it goes on when the pause is over. Its row is read first, as
    ``begin`` does: a Coordinator with only the reply left does not. No agent is asked and no restart is counted. One that
    waits for the firm's yes has not begun: it takes its turn once the seat no longer holds it."""
    if why not in ("seat_paused", AWAITING) and not (told := rec.dir / why).exists():
        rec.tell_smd(why, f"Its seat lets nothing be saved or sent ({why}). Mend that on the seat, then end this task.")
        told.touch()
    code = Route(rec, Route.open_seat(rec)).ours()
    if why != AWAITING:
        start(rec.place, rec.row)
    elif not not_yet(code):
        begin(rec, rows)


def look(place: Place) -> bool:
    """False when a request could not be looked at: the others were, and bin/ops-monitor tells SMD."""
    recs, well, rows = list[tuple[Record, bool]](), True, place.open_rows()
    for row in rows:
        try:
            if thread.held_by_person(place.home / "workrunner" / row):
                continue
            rec = Record(place, row)
            if "at" not in rec.state:
                begin(rec, rows)
            elif (why := rec.state["stopped"].removeprefix("seat_error_")) in PAUSED and not running(rec):
                resume(rec, why, rows)
            elif name := take.routine(rec.home):
                if not running(rec):
                    again(rec, name)
            else:
                recs.append((rec, running(rec)))
        except Exception:  # noqa: BLE001 - one bad request never holds up the rest
            traceback.print_exc()
            well = False
    last = place.home / "state" / "monitor" / "eight" / "look.json"
    due = not last.exists() or time.time() - last.stat().st_mtime > LOOK_EVERY_S
    if not recs or (all(moving for _r, moving in recs) and not due):
        return well
    given = orders(place, [stands(rec, moving) for rec, moving in recs])
    for rec, moving in recs:
        try:
            carry_out(rec, moving, *given.get(rec.row, ("", "")))
        except Exception:  # noqa: BLE001 - one bad request never holds up the rest
            traceback.print_exc()
            well = False
    return well


def main(argv: list[str] | None = None) -> int:
    place, _a = place_from(argv, "document_deliverables.supervisor")
    well = not place.open_rows() or look(place)
    ready_made.report(place.repo, place.seat_app, place.home)
    return 0 if well else 1


if __name__ == "__main__":
    raise SystemExit(main())
