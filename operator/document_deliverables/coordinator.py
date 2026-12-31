"""The Hand-off Coordinator: one request from the Lead to the reply (README.md, component 2).

    python -m document_deliverables.coordinator <row> --seat-app A --repo R --model M

Each step's words are on the record before the next starts. What cannot go on is SMD's; a step that stopped is the
Supervisor's. A scheduled run (take.py ``--routine``) has no steps: its program is started, and waited for."""

from __future__ import annotations

import re
import time
import traceback
from collections.abc import Callable
from functools import partial

from records_contract import first_copy

from document_deliverables import PYTHON, agents, changes, finish, reply, save
from document_deliverables.asks import AGAIN, CHANGES, CHECKER, LEAD, LINE, RULES, SINCE, WORKER, ending, verdict
from document_deliverables.finish import Route
from document_deliverables.plumbing import LISTING, PAUSED, WORKED_FROM, Seat, files, library, ready_made, take
from document_deliverables.plumbing.seat import error_code
from document_deliverables.record import Record, place_from

TRIES, WAIT_S = 30, 60.0
ROUTINE_DONE, RIGHT, BACK = "closed:routine_done", "verdict: right", "This was sent back: fix each WRONG"


class ForSmd(Exception):
    """The request cannot be finished here: (the code, the plain line)."""


class Elsewhere(Exception):
    """The request was closed another way, or went back to SMD: nothing more is done on it."""


def brief(rec: Record, tools: str, page: str, own: str, *given: tuple[str, str]) -> str:
    where = {"repo": rec.place.repo, "home": rec.home, "row": rec.row, "work": rec.work, "python": PYTHON}
    parts = [f"Read {agents.PAGES / page} and do what it says, for request {rec.row}.", tools.format(**where),
             own.format(**where), *(f"\n--- {title} ---\n{text}" for title, text in given)]  # fmt: skip
    return "\n".join(parts)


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

    def wait(self, going: Callable[[], bool] | None = None) -> None:
        waits, going = 0, going or (lambda: ready_made.awaited(self.rec.home, self.route.settings))
        while going():
            self.sleep(WAIT_S)
            if (waits := waits + 1) % 10 == 0:
                self.rec.save()  # it moves: the hourly check reads when it last did
                self.route.ours()  # read now and then, or the seat ends the request as one nobody works on

    def step(self, name: str, page: str, own: str, *given: tuple[str, str]) -> str:
        said = self.rec.state["said"]
        if name not in said:
            self.wait()  # the work needs what is going
            self.rec.save(step=name, stopped="")
            if (code := self.settled(self.route.ours)) != "ok":
                raise ForSmd(code, "The Operator would not give the request to the workspace.")
            told = brief(self.rec, self.route.TOOLS, page, own, *given)
            words, at, kept = agents.run(self.rec, name, told), self.rec.home / LISTING, self.rec.home / WORKED_FROM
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
        said = self.step(name, "lead.md", own, *given)
        if (change := ending(said, "CHANGE:").lower()) and not ending(said, "LEAD:").startswith("NO CHANGE"):
            self.rec.save(change=next((c for c in CHANGES if change.startswith(c)), "unclear"))
        return said

    def make(self, plan: str, again: str = "") -> None:
        self.rec.work.mkdir(parents=True, exist_ok=True)
        self.step("worker" + again, "worker.md", WORKER, lead := ("The Lead's plan", plan))
        self.wait()  # a ready-made run may still be writing the paper handed back
        if "checker" + again not in self.rec.state["said"] and (back := self.route.unfit()):  # sent back once
            self.step("worker back" + again, "worker.md", WORKER, lead, (BACK, back))
        new = changes.listed(self.rec, self.route.settings, "worker" + again)
        found, right = self.checked("checker" + again, lead, *new)
        if not right:
            self.fix(plan, found, again)

    def checked(self, step: str, *given: tuple[str, str]) -> tuple[str, bool]:
        """The Checker's words, and whether the work is right: no finding listed WRONG at the first check, no stated rule
        marked NOT FOLLOWED. A first check that has no line of a rule goes back to it once for those lines alone."""
        said, more, first = self.step(step, "checker.md", CHECKER, *given), "", step.startswith("checker")
        if first and (left := changes.rules(self.rec, said)[0]):
            asked = (("What you wrote", said), ("The rules with no line", "\n".join(left)))
            try:
                more = self.step("rules of " + step, "checker.md", RULES, *asked)
            except (agents.CostLimit, agents.Stopped) as why:
                if isinstance(why, agents.Stopped) and not str(why).startswith("agent_"):
                    raise  # the seat, not the Checker: without its lines the work stands as it was judged
                self.rec.save(said={**self.rec.state["said"], "rules of " + step: ""})
        found = f"{said}\n{more}"
        broken = [f"WRONG: rule {r} was stated and is not followed" for r in changes.rules(self.rec, found)[1]]
        listed = first and re.search(r"^(?:[\s>*`_#+•-]|\d+[.)])*WRONG\b", found, re.M)  # whatever its last line says
        wrong = listed or broken or verdict(more) == "verdict: wrong" or not self.right(step, said)
        return "\n".join([found, *broken]), not wrong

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
            fixed = self.step("fix" + n, "worker.md", WORKER, lead, (BACK, found))
            back = ("The work came back. Check only that each WRONG here was fixed, and what code lists", found)
            new = changes.listed(self.rec, self.route.settings, "fix" + n)
            said, right = self.checked("confirm" + n, lead, back, ("What the Worker changed", fixed), *new)
            if right:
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
                return "closed:routine_failed" if at == "failed" else ROUTINE_DONE
            if started:
                raise agents.Stopped(f"routine_still_{at}")
            library.scheduled(self.route.seat, self.rec.home, name, settings)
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


def main(argv: list[str] | None = None) -> int:
    place, a = place_from(argv, "document_deliverables.coordinator", "row")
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
        ready_made.report(place.repo, place.seat_app, place.home)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
