"""The Supervisor's look (README.md, component 6), run by bin/ops-monitor on its timer where the switch is on.

    python -m eight.supervisor --seat-app A --repo R --model M

Starts the Coordinator on a new request. Then shows the Supervisor (pages/supervisor.md) every open request and carries
out its one order for each: start the stopped step again, once, or tell SMD. It is asked when a request has stopped, and
otherwise once an hour while any is open. A stopped request it gives no order for is never left silent: it is started
again once, then SMD's.
"""

from __future__ import annotations

import re
import subprocess
import sys
import time
import traceback
import uuid

from workrunner_adapters import handover_job, still_ours

from eight import agents
from eight.coordinator import place_from
from eight.record import Place, Record

LOOK_EVERY_S, LOOK_USD = 3600.0, 1.00
LOOK_S = 600.0  # it runs inside bin/ops-monitor's tick, which nothing else may wait on
ORDER = re.compile(r"^(RESTART|SMD) ([0-9A-HJKMNP-TV-Z]{26})\b:? ?(.*)$", re.M)
ASK = """
You need no tools. Every open request, and where it stands:
{lines}
Give one line for each request that needs something, and nothing for one you leave alone:
RESTART <request>
SMD <request> <the one plain line for SMD>"""


def start(place: Place, row: str) -> None:
    """The request's Coordinator, on its own, under ops-job so the workspace is not stopped beneath it."""
    cmd = [agents.OPS_JOB, sys.executable, "-m", "eight.coordinator", row,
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
    """A new request started, once no other of its conversation is open before it or running: one at a time, so the
    second reads what the first replied."""

    def talk(row: str) -> str:
        path = rec.home.parent / row / handover_job.CONVERSATION
        return path.read_text(encoding="utf-8").strip() if path.is_file() else row

    same = [row for row in rows if talk(row) == talk(rec.row)]
    if same[0] == rec.row and not any("at" in Record(rec.place, row).state for row in same):
        rec.save()
        start(rec.place, rec.row)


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


def look(place: Place) -> bool:
    """False when a request could not be looked at: the others were, and bin/ops-monitor tells SMD."""
    recs: list[tuple[Record, bool]] = []
    well, rows = True, place.open_rows()
    for row in rows:
        try:
            if still_ours.held_by_person(place.home, row):
                continue
            rec = Record(place, row)
            if "at" in rec.state:
                recs.append((rec, running(rec)))
            else:
                begin(rec, rows)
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
    place, _a = place_from(argv, "eight.supervisor")
    return 0 if not place.switched_on() or look(place) else 1


if __name__ == "__main__":
    raise SystemExit(main())
