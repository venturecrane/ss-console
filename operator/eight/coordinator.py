"""The Hand-off Coordinator: one request from the Lead to the reply (README.md, component 2).

    python -m eight.coordinator <row> --seat-app A --repo R --model M

Lead, Worker, Checker; Worker and Checker once more when something was WRONG, and once when the save refused; the finish.
Each step's words are on the record before the next starts. When the client writes again, or a reply goes out, before
anything is saved, the Lead looks once more. What cannot go on is SMD's; a step that stopped is the Supervisor's.
"""

from __future__ import annotations

import argparse
import sys
import time
import traceback
from collections.abc import Callable
from functools import partial
from pathlib import Path

from workrunner_adapters import handover_finish, handover_from_worker, handover_job, lead_seat
from workrunner_adapters import row_recipe, side_run, still_ours
from workrunner_adapters.seat_calls import RealSeat, SeatCall
from workrunner_adapters.seat_errors import error_code

from eight import agents
from eight import finish as finishing
from eight.record import Place, Record

TRIES, WAIT_S = 30, 60.0
TOOLS = """
You run from the checkout {repo}. The request is laid out in {home}/inputs/ (the conversation in inputs/request/).
Your reach into the client's file, the conversation, the Document Library and the User Profile is row_tools; its verbs
are explained at the top of {repo}/operator/workrunner_adapters/row_tools.py:
  cd {repo}/operator && PYTHONPATH=$PWD:$PWD/runners/jobs runners/jobs/.venv/bin/python -m workrunner_adapters.row_tools <verb> {row}
Start with `thread {row}`, the whole conversation as it is now. `library {row}` names the Library's kinds, and
`library {row} <kind> --for "<person>"` lays one out: the person's own papers where they have them, else the firm-wide
ones, in base/ and examples/; other people's in others/, the last resort; the User Profile beside them in rules.txt and
examples/voice.txt. `prepare {row}` reads the whole file, and `recipe` makes some kinds of document whole: the top of
row_tools.py names them. Both run on in the background. The work goes in {work}/.
Nobody resumes you. Where a tool's line says to end, to be resumed, to give an OUTCOME or READY TO FILE, or to run
`check`, do not: wait and ask the tool again, or hand back."""
LEAD = """
Find the matter with `cases` and, when the request names none, set it with `matter`.
End with one last line, exactly one of:
LEAD: PLAN
LEAD: NOTHING ASKED
LEAD: ALREADY ANSWERED <the id of our sent message that did, from `thread`>
LEAD: CANNOT TELL THE MATTER"""
AGAIN = """
The work you planned is done, but the client has written again, or a reply has gone out, since: read the thread.
End with one last line, exactly one of:
LEAD: NO CHANGE (the new email changes nothing about what was asked: a thanks, or something the plan already covers)
LEAD: PLAN (it does: write the whole plan again, with what is new in it)
LEAD: ALREADY ANSWERED <the id of our sent message that did, from `thread`>"""
WORKER = """
Leave the documents in {work}/, your note of where each fact came from in {work}/sources.md, and the hand-back in
{work}/result.json:
  {{"form": "new_document", "files": [{{"path": "<full path>", "name": "<name to save it under>", "folder_name": "<folder>"}}], "message": "<the reply>"}}
A new version of a document already on the matter is "form": "revision" and its file {{"path": "<full path>", "file_id":
"<its id>"}}, made from the copy `fetch` gave you. A reply with no new document is "form": "answer" and no files.
Work you could not make is new_document with no files, never answer. The reply is plain text with no sign-off and names
every document by the name it is saved under. Code saves and sends it. Lasting preferences go in too, five at most:
  "preferences": [{{"quote": "<the signer's whole sentence, word for word>", "kind": "<the Library's kind>", "about": "<wording or layout>"}}]"""
CHECKER = """
The work is {work}/result.json (the reply, and the path of each document), with the Worker's sources in sources.md.
Change nothing. End with one last line: VERDICT: WRONG if any finding is WRONG, else VERDICT: RIGHT"""


class ForSmd(Exception):
    """The request cannot be finished here: (the code, the plain line)."""


class Elsewhere(Exception):
    """The request was closed another way, or went back to SMD: nothing more is done on it."""


def brief(rec: Record, page: str, own: str, *given: tuple[str, str]) -> str:
    where = {"repo": rec.place.repo, "home": rec.home, "row": rec.row, "work": rec.work}
    parts = [f"Read {agents.PAGES / page} and do what it says, for request {rec.row}.", TOOLS.format(**where),
             own.format(**where), *(f"\n--- {title} ---\n{text}" for title, text in given)]  # fmt: skip
    return "\n".join(parts)


def last_line(said: str) -> str:
    return said.strip().splitlines()[-1].strip(" *`.")


def wrong(said: str) -> bool:
    return last_line(said) != "VERDICT: RIGHT"


class Coordinator:
    def __init__(self, rec: Record, seat: SeatCall, sleep: Callable[[float], None] = time.sleep) -> None:
        self.rec, self.seat, self.sleep = rec, seat, sleep
        self.held = partial(still_ours.held_by_person, rec.place.home, rec.row)

    def settled(self, ask: Callable[[], str]) -> str:
        """The answer once it is one: a seat that cannot be reached now is asked again, for half an hour."""
        code = ""
        for n in range(TRIES):
            try:
                code = ask()
            except Exception as exc:  # noqa: BLE001 - a seat call that broke is its code, asked again or told to SMD
                traceback.print_exc()
                code = error_code(exc)
            if code.startswith("handover_row_") and code.removeprefix("handover_row_") in still_ours.CLOSED:
                raise Elsewhere
            if not finishing.not_yet(code):
                return code
            if n < TRIES - 1:
                self.sleep(WAIT_S)
        raise agents.Stopped(code)

    def ours(self) -> str:
        """``ok`` while the row is open, the workspace's, and the Operator's own turn on the email is over."""
        row = still_ours.read(self.seat, self.rec.row)
        if isinstance(row, str):
            return row
        if self.held():
            return "finish_held_by_person"
        return "seat_turn_open" if handover_job.seat_turn(row, self.rec.home) == "open" else "ok"

    def step(self, name: str, page: str, own: str, *given: tuple[str, str]) -> str:
        said = self.rec.state["said"]
        if name not in said:
            while (side_run.holder(self.rec.home) or ("",))[0] == row_recipe.KIND:  # left going, and the work needs it
                self.sleep(WAIT_S)
            self.rec.save(step=name, stopped="")
            code = self.settled(self.ours)
            if code != "ok":
                raise ForSmd(code, "The Operator would not give the request to the workspace.")
            words = agents.run(self.rec, name, brief(self.rec, page, own, *given))
            self.rec.save(said={**said, name: words})
        if page == "worker.md" and handover_from_worker.nothing_made(self.rec.work):
            raise ForSmd("not_made", "The Worker could not make the document. Its words are in the record.")
        return self.rec.state["said"][name]

    def work(self) -> str:
        """The request taken to its end; how it ended, for its task."""
        plan = self.step("lead", "lead.md", LEAD)
        if (ending := last_line(plan)).startswith("LEAD: ") and ending != "LEAD: PLAN":
            return self.nothing_to_do(ending.removeprefix("LEAD: "))
        if not self.rec.state.get("again"):
            self.make(plan)
            if not finishing.replied_since(self.rec):
                if (code := self.finish(plan)) not in (finishing.NEW_EMAIL, handover_finish.ANSWERED):
                    return self.filed(code)
            self.rec.save(again=True)  # before the thread is marked read: a kill never finishes the old work unread
        read = partial(finishing.read_now, self.rec, self.seat)
        if "lead again" not in self.rec.state["said"] and (code := self.settled(read)) != "ok":
            raise ForSmd(code, "The client wrote again and the conversation could not be read.")
        new = self.step("lead again", "lead.md", AGAIN, ("Your earlier plan", plan))
        if (ending := last_line(new)).startswith("LEAD: ALREADY ANSWERED"):
            return self.nothing_to_do(ending.removeprefix("LEAD: "))
        if not ending.startswith("LEAD: NO CHANGE"):
            self.make(plan := new, " again")
        return self.filed(self.finish(plan))

    def make(self, plan: str, again: str = "") -> None:
        """The plan's work, checked, and fixed once."""
        self.rec.work.mkdir(parents=True, exist_ok=True)
        self.step("worker" + again, "worker.md", WORKER, ("The Lead's plan", plan))
        found = self.step("checker" + again, "checker.md", CHECKER, ("The Lead's plan", plan))
        if wrong(found):
            self.fix(plan, found, again)

    def fix(self, plan: str, found: str, again: str) -> None:
        lead = ("The Lead's plan", plan)
        fixed = self.step("fix" + again, "worker.md", WORKER, lead, ("This was sent back: fix each WRONG", found))
        back = ("The work came back. Check only that each WRONG here was fixed", found)
        left = self.step("confirm" + again, "checker.md", CHECKER, lead, back, ("What the Worker changed", fixed))
        if wrong(left):
            raise ForSmd("still_wrong", "The Checker still finds something wrong after the Worker's one fix.")

    def finish(self, plan: str) -> str:
        """Saved and replied to; what the save refused is fixed once a request, its words on the record first."""
        while True:
            if told := self.rec.state.get("refused"):
                self.fix(plan, told, " refused")
            self.rec.save(step="finish", stopped="")
            code = self.settled(lambda: finishing.finish(self.rec, self.seat, self.held))
            if told or not (back := handover_from_worker.sent_back(self.rec.home, code)):
                return code
            self.rec.save(refused=back)

    def filed(self, code: str) -> str:
        if code in finishing.DONE:
            return "filed"
        raise ForSmd(code, "The work is done, but saving it or replying did not finish.")

    def nothing_to_do(self, ending: str) -> str:
        if ending == "NOTHING ASKED":
            code = self.settled(lambda: lead_seat.nothing_asked(self.seat, self.rec.row, self.rec.home))
            how = "closed:nothing_asked"
        elif ending.startswith("ALREADY ANSWERED"):
            sent = ending.removeprefix("ALREADY ANSWERED").strip()
            code = self.settled(lambda: lead_seat.quiet(self.seat, self.rec.row, sent, self.rec.home))
            how = "closed:already_answered"
        else:
            raise ForSmd("matter_not_found", "The Lead could not tell which matter the request is about.")
        if code not in ("ok", *still_ours.CLOSED):  # closed already: this run was killed just after closing it
            raise ForSmd(code, "The Lead says there is nothing to do, and the Operator did not close the request.")
        return how

    def run(self) -> str:
        """How the request ended, or ``stopped:<why>`` when the Supervisor is to look at it."""
        rec = self.rec
        try:
            if rec.state["told"]:  # killed between telling SMD and closing
                how = f"person:{rec.state['told']}"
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
        self.rec.tell_smd(code, line + handover_from_worker.refused(self.rec.home))
        self.rec.save(told=code)
        return f"person:{code}"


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
    if not place.switched_on() or a.row not in place.open_rows():
        print(f"EIGHT {a.row} off")
        return 0
    rec = Record(place, a.row)
    if not rec.take():
        print(f"EIGHT {a.row} running")
        return 0
    seat = RealSeat(place.seat_app, place.repo, log=lambda s: print(s, file=sys.stderr), scratch=rec.home / "readback")
    try:
        print(f"EIGHT {a.row} {Coordinator(rec, seat).run()}")
    finally:
        rec.drop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
