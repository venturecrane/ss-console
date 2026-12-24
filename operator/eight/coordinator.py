"""The Hand-off Coordinator: one request from the Lead to the reply (README.md, component 2).

    python -m eight.coordinator <row> --seat-app A --repo R --model M

Lead, Worker, Checker; Worker and Checker once more when something was WRONG, and once when the save refused; the finish.
Each step's words are on the record before the next starts. When the client writes again, or a reply goes out, the Lead
looks again. What cannot go on is SMD's; a step that stopped is the Supervisor's. All it asks of the seat, the money and
the firm's own programs goes through its route (finish.py ``Route``), which was settled when the request was taken.
"""

from __future__ import annotations

import argparse
import time
import traceback
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

from eight import agents
from eight.asks import AGAIN, AGAIN_SAVED, CHECKER, LEAD, REOPENED, REPLY_CHECK, REPLY_ONLY, WORKER
from eight.finish import Route
from eight.plumbing import take
from eight.plumbing.seat import error_code
from eight.record import Place, Record

TRIES, WAIT_S = 30, 60.0
DONE = ("delivered", "already_delivered")
NOT_FINISHED = "The work is done, but saving it or replying did not finish."


class ForSmd(Exception):
    """The request cannot be finished here: (the code, the plain line)."""


class Elsewhere(Exception):
    """The request was closed another way, or went back to SMD: nothing more is done on it."""


def route_of(name: str) -> type[Route]:
    """The route a request was taken on. The one before standalone is one file, loaded only for its own requests."""
    if name == take.STANDALONE:
        return Route
    from eight import old_route

    return old_route.Route


def last_line(said: str) -> str:
    return said.strip().splitlines()[-1].strip(" *`.")


def wrong(said: str) -> bool:
    return last_line(said) != "VERDICT: RIGHT"


class Coordinator:
    def __init__(self, rec: Record, seat: Any, sleep: Callable[[float], None] = time.sleep) -> None:
        self.rec, self.sleep, self.route = rec, sleep, route_of(rec.route)(rec, seat)

    def settled(self, ask: Callable[[], str]) -> str:
        """The answer once it is one: ``not_yet`` is asked again, for half an hour."""
        code = ""
        for n in range(TRIES):
            code = ask()
            if code.startswith("elsewhere:"):
                raise Elsewhere
            if not code.startswith("not_yet:"):
                return code
            if n < TRIES - 1:
                self.sleep(WAIT_S)
        raise agents.Stopped(code.removeprefix("not_yet:"))

    def brief(self, page: str, own: str, *given: tuple[str, str]) -> str:
        rec = self.rec
        where = {"repo": rec.place.repo, "home": rec.home, "row": rec.row, "work": rec.work}
        parts = [f"Read {agents.PAGES / page} and do what it says, for request {rec.row}.",
                 self.route.TOOLS.format(**where), own.format(**where),
                 *(f"\n--- {title} ---\n{text}" for title, text in given)]  # fmt: skip
        return "\n".join(parts)

    def step(self, name: str, page: str, own: str, *given: tuple[str, str]) -> str:
        """One agent's words, on the record before anything else happens."""
        said = self.rec.state["said"]
        if name not in said:
            while self.route.busy():  # a run left going, and the work needs what it makes
                self.sleep(WAIT_S)
            self.rec.save(step=name, stopped="")
            code = self.settled(self.route.ours)
            if code != "ok":
                raise ForSmd(code, "The Operator would not give the request to the workspace.")
            told, lead = self.brief(page, own, *given), page == "lead.md"
            run = partial(agents.run, self.rec, self.route, name, told, lead=lead)
            words = self.route.checked(name, run, lambda said: not wrong(said)) if page == "checker.md" else run()
            self.rec.save(said={**said, name: words})
        if page == "worker.md" and self.route.nothing_made():
            raise ForSmd("not_made", "The Worker could not make the document. Its words are in the record.")
        return self.rec.state["said"][name]

    def work(self) -> str:
        """The request taken to its end; how it ended, for its task."""
        n = int(self.rec.state.get("again") or 0)
        while (code := self.look(n)).startswith("read_again:"):
            if n >= self.route.LOOKS:
                raise ForSmd(code.removeprefix("read_again:"), NOT_FINISHED)
            n += 1
            self.rec.save(again=n)  # before the thread is marked read: a kill never finishes the old work unread
        return code

    def look(self, n: int) -> str:
        """The Lead's nth look at the conversation and what follows from it, to an ending or ``read_again``."""
        tag = "" if not n else " again" if n == 1 else f" again {n}"
        said = self.rec.state["said"]
        before = self.rec.state.get("plan") or said.get("lead", "")
        planned = any(name.startswith("worker") for name in said)
        own = LEAD if not planned else AGAIN_SAVED if self.route.saved() else AGAIN + self.route.TOOK_BACK
        plan = self.lead("lead" + tag, own, *([("Your earlier plan", before)] if n else []))
        if ending := self.nothing(plan, planned):
            if self.rec.state.get("reopened") != "lead" + tag:
                code = self.nothing_to_do(ending)
                if not code.startswith("refused:"):
                    return code
                self.rec.save(reopened="lead" + tag)
            plan = self.lead("lead refused", REOPENED, ("What you said", plan))
            if ending := self.nothing(plan, planned):
                return self.nothing_to_do(ending)
        if planned and last_line(plan).startswith("LEAD: NO CHANGE"):
            return self.finish(before)
        self.rec.save(plan=plan)
        self.make(plan, tag)
        return self.finish(plan)

    def lead(self, name: str, own: str, *given: tuple[str, str]) -> str:
        """Laid out by code before the Lead starts, and never again for the same step: its run may have ended just
        before a restart, and an email laid out since would pass for one that it had read."""
        begun = name in self.rec.state["said"] or (self.rec.state.get("run") or {}).get("step") == name
        if not begun and (code := self.settled(partial(self.route.lay, name))) != "ok":
            raise ForSmd(code, "The conversation could not be read.")
        return self.step(name, "lead.md", own, *given)

    def nothing(self, said: str, planned: bool) -> str:
        """The Lead's ending when it says there is nothing to do, else "". Once files are saved it is no ending: the
        client would find them with no word from us."""
        ending = last_line(said)
        if not planned:
            return ending.removeprefix("LEAD: ") if ending.startswith("LEAD: ") and ending != "LEAD: PLAN" else ""
        quiet = ("LEAD: ALREADY ANSWERED", *(["LEAD: NOTHING ASKED"] if self.route.TOOK_BACK else []))
        return ending.removeprefix("LEAD: ") if ending.startswith(quiet) and not self.route.saved() else ""

    def nothing_to_do(self, ending: str) -> str:
        """Closed with no reply. ``refused:`` once: the Lead is then told to treat it as a request."""
        if ending.startswith("NOTHING ASKED"):
            how, ask = "closed:nothing_asked", partial(self.route.quiet, "nothing_asked")
        elif ending.startswith("ALREADY ANSWERED"):
            sent = ending.removeprefix("ALREADY ANSWERED").strip()
            how, ask = "closed:already_answered", partial(self.route.quiet, "already_answered", sent)
        else:
            raise ForSmd("matter_not_found", "The Lead could not tell which matter the request is about.")
        code = self.settled(ask)
        if code in DONE:
            return how
        if code.startswith("read_again:") or (code.startswith("refused:") and not self.rec.state.get("reopened")):
            return code
        raise ForSmd(code, "The Lead says there is nothing to do, and the Operator did not close the request.")

    def make(self, plan: str, tag: str) -> None:
        """The plan's work, checked, and fixed once."""
        self.rec.work.mkdir(parents=True, exist_ok=True)
        worker, checker = self.own()
        self.step("worker" + tag, "worker.md", worker, ("The Lead's plan", plan))
        found = self.step("checker" + tag, "checker.md", checker, ("The Lead's plan", plan))
        if wrong(found):
            self.fix(plan, found, tag)

    def own(self) -> tuple[str, str]:
        """What the Worker and the Checker are told beside their pages. Once files are saved, the reply is all there is."""
        return (REPLY_ONLY, CHECKER + REPLY_CHECK) if self.route.saved() else (WORKER, CHECKER)

    def fix(self, plan: str, found: str, tag: str) -> None:
        lead, (worker, checker) = ("The Lead's plan", plan), self.own()
        fixed = self.step("fix" + tag, "worker.md", worker, lead, ("This was sent back: fix each WRONG", found))
        back = ("The work came back. Check only that each WRONG here was fixed", found)
        left = self.step("confirm" + tag, "checker.md", checker, lead, back, ("What the Worker changed", fixed))
        if wrong(left):
            raise ForSmd("still_wrong", "The Checker still finds something wrong after the Worker's one fix.")

    def finish(self, plan: str) -> str:
        """Saved and replied to; what the save refused is fixed once a request, its words on the record first."""
        while True:
            if told := self.rec.state.get("refused"):
                self.fix(plan, told, " refused")
            self.rec.save(step="finish", stopped="")
            code = self.settled(self.route.finish)
            if code in DONE:
                return "filed"
            if code.startswith("read_again:"):
                return code
            if told or not (back := self.route.sent_back(code)):
                raise ForSmd(code, NOT_FINISHED)
            self.rec.save(refused=back)

    def run(self) -> str:
        """How the request ended, or ``stopped:<why>`` when the Supervisor is to look at it."""
        rec = self.rec
        try:
            if rec.state["told"]:  # killed between telling SMD and closing
                how = self.given_back(rec.state["told"])
            else:
                how = "filed" if self.route.delivered() else self.work()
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
        self.route.closed()
        rec.close(how)
        return how

    def for_smd(self, code: str, line: str) -> str:
        """SMD told, whatever the reason, before the seat is asked for anything: it may be the seat that is gone."""
        self.rec.tell_smd(code, line + self.route.note())
        self.rec.save(told=code)
        return self.given_back(code)

    def given_back(self, code: str) -> str:
        """The row back to SMD on the seat too, so that nothing here can still reply to it."""
        try:
            ended = self.settled(partial(self.route.end, code))
        except (agents.Stopped, Elsewhere):  # nobody's here already, or the seat takes it back at its deadline
            ended = ""
        return "filed" if ended == "already_delivered" else f"person:{code}"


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
        seat = route_of(rec.route).open_seat(rec)
        print(f"EIGHT {a.row} {Coordinator(rec, seat).run()}")
    finally:
        rec.drop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
