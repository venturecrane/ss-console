"""The Hand-off Coordinator: one request from the Lead to the reply (README.md, component 2).

    python -m eight.coordinator <row> --seat-app A --repo R --model M

Lead, Worker, Checker; Worker and Checker again when something was WRONG or the save refused, twice at most; the finish.
Each step's words are on the record before the next starts. When the client writes again, or a reply goes out, before
anything is saved, the Lead looks once more. What cannot go on is SMD's; a step that stopped is the Supervisor's.
A scheduled run (take.py ``--routine``) has none of these: its program is started, and waited for.
"""

from __future__ import annotations

import argparse
import re
import time
import traceback
from collections.abc import Callable
from functools import partial
from pathlib import Path

from records_contract import first_copy

from eight import agents, changes, finish, reply, save
from eight.asks import AGAIN, CHECKER, LEAD, LINE, SINCE, WORKER, ending
from eight.finish import Route
from eight.plumbing import LISTING, PAUSED, WORKED_FROM, Seat, files, ready_made, take
from eight.plumbing.seat import error_code
from eight.record import Place, Record

TRIES, WAIT_S = 30, 60.0
ROUTINE_DONE, RIGHT = "closed:routine_done", "verdict: right"


class ForSmd(Exception):
    """The request cannot be finished here: (the code, the plain line)."""


class Elsewhere(Exception):
    """The request was closed another way, or went back to SMD: nothing more is done on it."""


def brief(rec: Record, tools: str, page: str, own: str, *given: tuple[str, str]) -> str:
    where = {"repo": rec.place.repo, "home": rec.home, "row": rec.row, "work": rec.work}
    parts = [f"Read {agents.PAGES / page} and do what it says, for request {rec.row}.", tools.format(**where),
             own.format(**where), *(f"\n--- {title} ---\n{text}" for title, text in given)]  # fmt: skip
    return "\n".join(parts)


def verdict(said: str) -> str:
    """The last line that is not blank, without marks and capitals."""
    return re.sub(r"[*_#>`.-]", "", said.lower()).strip().rpartition("\n")[2].strip()


class Coordinator:
    def __init__(self, rec: Record, seat: Seat, sleep: Callable[[float], None] = time.sleep) -> None:
        self.rec, self.sleep, self.route = rec, sleep, Route(rec, seat)

    def settled(self, ask: Callable[[], str]) -> str:
        """The answer once it is one: a seat out of reach is asked again for half an hour, a paused one by the Supervisor."""
        code = ""
        for n in range(TRIES):
            try:
                code = ask()
            except Exception as exc:  # noqa: BLE001 - a seat call that broke is its code, asked again or told to SMD
                traceback.print_exc()
                code = error_code(exc)
            if code.startswith("handover_row_") and code.removeprefix("handover_row_") in take.CLOSED:
                raise Elsewhere
            if not finish.not_yet(code):
                return code
            if code.removeprefix("seat_error_") in PAUSED:
                break
            if n < TRIES - 1:
                self.sleep(WAIT_S)
        raise agents.Stopped(code)

    def wait(self, going: Callable[[], bool]) -> None:
        waits = 0
        while going():
            self.sleep(WAIT_S)
            if (waits := waits + 1) % 10 == 0:
                self.rec.save()  # it moves: the hourly check reads when it last did
                self.route.ours()  # read now and then, or the seat ends the request as one nobody works on

    def step(self, name: str, page: str, own: str, *given: tuple[str, str]) -> str:
        said = self.rec.state["said"]
        if name not in said:
            self.wait(lambda: ready_made.awaited(self.rec.home, self.route.settings))  # the work needs what is going
            self.rec.save(step=name, stopped="")
            code = self.settled(self.route.ours)
            if code != "ok":
                raise ForSmd(code, "The Operator would not give the request to the workspace.")
            told = brief(self.rec, self.route.TOOLS, page, own, *given)
            words = agents.run(self.rec, name, told)
            at, kept = self.rec.home / LISTING, self.rec.home / WORKED_FROM
            if name.startswith("worker") and at.exists() and not kept.exists():  # a later one may be the Checker's
                save.keep(kept, at.read_bytes())
            self.rec.save(said={**said, name: words})
        made = self.rec.result() if page == "worker.md" else {}
        if made and made.get("form") != "answer" and not made.get("files"):  # the Worker's own word that it could not
            raise ForSmd("not_made", "The Worker could not make the document. Its words are in the record.")
        return self.rec.state["said"][name]

    def work(self) -> str:
        """The request taken to its end; how it ended, for its task."""
        plan = self.planned("lead", LEAD, "The conversation could not be read.")
        if (end := ending(plan, "LEAD:")) and not end.startswith("PLAN"):
            return self.nothing_to_do(end)
        if not self.rec.state.get("again"):
            self.make(plan)
            if (code := self.finish(plan)) not in (finish.NEW_EMAIL, finish.ANSWERED):
                return self.filed(code)
            self.rec.save(again=True)  # before the thread is marked read: a kill never finishes the old work unread
        unread = "The client wrote again and the conversation could not be read."
        new = self.planned("lead again", AGAIN, unread, ("Your earlier plan", plan))
        if (end := ending(new, "LEAD:")).startswith("ALREADY ANSWERED"):
            return self.nothing_to_do(end)
        if not end.startswith("NO CHANGE"):
            self.make(plan := new, " again")
        return self.filed(self.finish(plan))

    def planned(self, name: str, own: str, unread: str, *given: tuple[str, str]) -> str:
        """The Lead's plan. An open request it says has to end first is waited for, and it plans from the file as that
        one left it. Only one that came before this is, so no two wait for each other."""
        waited = set[str]()
        while first := re.match(r"AFTER\W+(\w+)", ending(plan := self.lead(name, own, unread, *given), "LEAD:")):
            if (row := first[1]) in waited:
                raise agents.Stopped("waits_for_an_ended_request")
            waited.add(row)
            self.wait(lambda row=row: row < self.rec.row and row in self.rec.place.open_rows())
            name += " after"  # a to z alone, as every step's name is: the hourly check reads it
            if name not in self.rec.state["said"]:
                if str(Record(self.rec.place, row).state.get("ended")).startswith("person:"):
                    raise ForSmd("waits_for_smd", f"It needs papers of request {row}, which SMD has to finish first.")
                if "worker" not in self.rec.state["said"]:  # work begun is held to the copy it was begun from
                    files.clear(self.rec.home, first_copy.FIRST)
            given = (*given, ("Since you last looked", f"Request {row} has ended. `list` and `fetch` afresh."))
        return plan

    def lead(self, name: str, own: str, unread: str, *given: tuple[str, str]) -> str:
        """The Lead's words on the conversation, laid out by code just before; ``unread``: SMD's line when it cannot."""
        if name not in self.rec.state["said"] and (code := self.settled(partial(self.route.lay, name))) != "ok":
            raise ForSmd(code, unread)
        return self.step(name, "lead.md", own, *given)

    def make(self, plan: str, again: str = "") -> None:
        """The plan's work, checked, and fixed."""
        self.rec.work.mkdir(parents=True, exist_ok=True)
        self.step("worker" + again, "worker.md", WORKER, ("The Lead's plan", plan))
        new = changes.listed(self.rec, self.route.settings, "worker" + again)
        found = self.step("checker" + again, "checker.md", CHECKER, ("The Lead's plan", plan), *new)
        listed = re.search(r"^(?:[\s>*`_#+•-]|\d+[.)])*WRONG\b", found, re.M)  # whatever its last line says
        if listed or not self.right("checker" + again, found):
            self.fix(plan, found, again)

    def right(self, step: str, said: str) -> bool:
        """The verdict, the whole of the last line; when that is neither, the Checker is asked once for the line alone."""
        if verdict(said) not in (RIGHT, "verdict: wrong"):
            said = self.step(f"verdict of {step}", "checker.md", LINE, ("What you wrote", said))
        return verdict(said) == RIGHT

    def fix(self, plan: str, found: str, again: str) -> None:
        """What was found WRONG put right and checked: twice at most, as a fix can bring a slip of its own."""
        lead = ("The Lead's plan", plan)
        for n in (again, " 2" + again):
            changes.keep_read(self.rec, "fix" + n)
            fixed = self.step("fix" + n, "worker.md", WORKER, lead, ("This was sent back: fix each WRONG", found))
            back = ("The work came back. Check only that each WRONG here was fixed, and what code lists", found)
            new = changes.listed(self.rec, self.route.settings, "fix" + n)
            given = (lead, back, ("What the Worker changed", fixed), *new)
            said = self.step("confirm" + n, "checker.md", CHECKER, *given)
            if self.right("confirm" + n, said):
                return
            found += f"\n\nThe Checker said this after that fix. Put right what it still finds wrong:\n{said}"
        raise ForSmd("still_wrong", "The Checker still finds something wrong after the Worker's second fix.")

    def finish(self, plan: str) -> str:
        """Saved and replied to; what the save refused is fixed once a request, its words on the record first."""
        while True:
            if told := self.rec.state.get("refused"):
                self.fix(plan, told, " refused")
            self.rec.save(step="finish", stopped="")
            if (code := self.settled(self.route.finish)) == reply.PAPERS_SINCE:
                self.look()
                code = self.settled(self.route.finish)
            if told or not (back := self.route.sent_back()):
                return code
            self.rec.save(refused=back)

    def look(self) -> None:
        """The Worker over the reply once more (reply.py ``true_now``), run once. However it breaks, the reply goes: only
        its code is kept. Started, it has the one new start of the Supervisor's a step has, so a kill costs no reply."""
        rec, name, words, why = self.rec, reply.LAST_LOOK, "", ""
        if (rec.state.get("run") or {}).get("step") != name:
            (rec.work / reply.CORRECTED).unlink(missing_ok=True)
            rec.save(restarts=0)
        rec.save(step=name, stopped="")
        written = ("The reply, as it is to go", save.load(rec.home / save.PLAN)["message"])
        try:
            words = agents.run(rec, name, brief(rec, self.route.TOOLS, "worker.md", SINCE, written), once=True)
        except Exception as exc:  # noqa: BLE001 - whatever stopped it, a cost limit too, the reply is written and checked already
            why = f"not_taken:{exc if isinstance(exc, agents.Stopped) else error_code(exc)}"
        rec.save(said={**rec.state["said"], name: words}, last_look=why)

    def filed(self, code: str) -> str:
        if code == "delivered":
            return "filed"
        raise ForSmd(code, "The work is done, but saving it or replying did not finish.")

    def nothing_to_do(self, end: str) -> str:
        if end.startswith("NOTHING ASKED"):
            code, how = self.settled(self.route.quiet), "closed:nothing_asked"
        elif end.startswith("ALREADY ANSWERED"):
            sent = " ".join(end.removeprefix("ALREADY ANSWERED").strip(": ").split()[:1]).strip("*`.,")
            code = self.settled(partial(self.route.quiet, sent)) if sent else "answered_by_missing"
            how = "closed:already_answered"
        else:
            raise ForSmd("matter_not_found", "The Lead could not tell which matter the request is about.")
        if code == "save_refused_not_the_workspaces":  # it went back to SMD as we asked
            raise Elsewhere
        if code != "ok":  # asked again after a kill, the seat answers ok to a request it has closed
            raise ForSmd(code, "The Lead says there is nothing to do, and the Operator did not close the request.")
        return how

    def routine(self, name: str) -> str:
        """A scheduled run: its program started when none is alive, once; over when the seat says so, however that was."""
        settings, started = self.route.settings, False
        self.rec.save(step=take.ROUTINE, stopped="")
        while True:
            while ready_made.running(self.rec.home):  # a Coordinator before this may have left it going
                self.sleep(WAIT_S)
            at = self.settled(partial(ready_made.standing, self.rec.home, name, settings))
            if at in ready_made.OVER:
                return ROUTINE_DONE
            if started:
                raise agents.Stopped(f"routine_still_{at}")
            started = ready_made.start_routine(self.rec.home, name, settings)

    def run(self) -> str:
        """How the request ended, or ``stopped:<why>`` when the Supervisor is to look at it."""
        rec = self.rec
        try:
            if rec.state["told"]:  # killed between telling SMD and closing
                how = f"person:{rec.state['told']}"
            elif name := take.routine(rec.home):  # before the look below: its program leaves that file too
                how = self.routine(name)
            elif (rec.home / "delivered.json").exists():
                how = "filed"
            else:
                how = self.work()
        except Elsewhere:
            how = "closed:elsewhere"
        except agents.CostLimit:
            how = self.for_smd("cost_limit", f"The request reached its cost limit at the step: {rec.state['step']}.")
        except ForSmd as end:
            how = self.for_smd(*end.args)
        except Exception as exc:  # noqa: BLE001 - whatever stopped the step, the Supervisor is shown it
            if not isinstance(exc, agents.Stopped):
                traceback.print_exc()
            rec.save(stopped=str(exc) if isinstance(exc, agents.Stopped) else error_code(exc))
            return f"stopped:{rec.state['stopped']}"
        rec.close(how)
        return how

    def for_smd(self, code: str, line: str) -> str:
        refused = self.route.sent_back(finish.FOR_SMD)
        self.rec.tell_smd(code, f"{line}\nThe save refused:\n{refused}" if refused else line)
        self.rec.save(told=code)
        return f"person:{code}"  # still ours on the seat, so SMD can finish it through the Operator


def place_from(argv: list[str] | None, prog: str, *more: str) -> tuple[Place, argparse.Namespace]:
    ap = argparse.ArgumentParser(prog=f"python -m {prog}")
    for name in more:
        ap.add_argument(name)
    for flag in ("--seat-app", "--repo", "--model"):
        ap.add_argument(flag, required=True)
    ap.add_argument("--home", default="", help="as bin/ops-monitor names it: ~/workrunner")
    a = ap.parse_args(argv)
    return Place(Path(a.repo), a.seat_app, a.model), a


def main(argv: list[str] | None = None) -> int:
    place, a = place_from(argv, "eight.coordinator", "row")
    if a.row not in place.open_rows():
        print(f"EIGHT {a.row} off")
        return 0
    rec = Record(place, a.row)
    if not rec.take():
        print(f"EIGHT {a.row} running")
        return 0
    try:
        print(f"EIGHT {a.row} {Coordinator(rec, Route.open_seat(rec)).run()}")
    finally:
        rec.drop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
