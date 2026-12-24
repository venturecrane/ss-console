"""The route where ``monitor.eight`` is ``standalone``: what the Coordinator asks of the plumbing, in one place.

Each answer is a plain code: ``ok``, ``delivered`` and ``already_delivered`` are what they say; ``not_yet:<why>`` is
asked again; ``read_again:<why>`` wants the Lead once more; ``elsewhere:<why>`` is nobody's here; any other is for the
Worker where :meth:`Route.sent_back` has words for it, and else for SMD.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from eight.plumbing import Row, Seat, check, cost, ready_made, reply, save, since, thread
from eight.plumbing.save import Stop, stop_for
from eight.plumbing.seat import open_seat
from eight.record import Record

#: What each refusal means to the Worker, and what to do. {n} is the file's place in the list handed back.
SAY = {
    "result_unreadable": "result.json is missing or is not whole JSON: write it again.",
    "not_checked": "something changed after it was checked: put the work as it should be and hand it back again.",
    "made_on_another_matter": "the request is now on another matter than the files you worked from: run `list`, fetch "
    "that matter's files and make the work from those.",
    "form_unknown": '"form" must be new_document, revision or answer.',
    "answer_with_files": 'an answer lists no files: take them out, or say new_document or revision in "form".',
    "form_does_not_fit_files": "every file of a revision has a file_id and no file of a new_document has one: put "
    "either all new files or all new versions in the hand-back.",
    "files_missing": '"files" must list each document you made.',
    "no_matter_set": "the request has no matter: find it with `cases`, set it with `matter`, and hand back again.",
    "file_missing_or_empty": "file {n} is not at the path you gave, or is empty.",
    "not_the_same_type": "file {n} is another type of file than the one it is a new version of: hand it back as that type.",
    "bad_name": "the name of file {n} has a / in it.",
    "no_folder_named": 'file {n} has no "folder_name".',
    "folder_name_ambiguous": "the matter has more than one folder of the name given for file {n}: name another folder.",
    "same_place_twice": "file {n} would be saved in the same place as another in your list: give it its own name.",
    "already_on_matter": "the matter already holds exactly these files: hand back an answer that says where they are.",
    "base_not_fetched": "file {n} is a new version of a document you never fetched: `fetch` it, make your changes in "
    "that copy, and hand that back.",
    "base_not_live": "the client has changed the document file {n} is a new version of: `fetch` it again, make your "
    "changes in the new copy, and hand that back. Keep every change of theirs.",
    "ssn_in_file": "file {n} has a full Social Security number in it: leave the number out.",
    "file_unreadable": "file {n} does not open: make it again.",
    "internal_mark_in_file": "file {n} keeps comments, tracked changes or an author's name that could not be taken out: make a "
    "clean copy.",
    "empty_message": "the reply has no words.",
    "ssn_in_message": "the reply has a full Social Security number in it: leave the number out.",
    "reply_misses_file": "the reply does not name file {n}: name every document by the name it is saved under.",
    "unworded": 'the reply was not taken as it is written: write "message" again, in plain words.',
}
SAY |= {"message_has_ssn": SAY["ssn_in_message"], "not_answered": SAY["unworded"]}
BAR = "work_not_accepted"
#: The seat's word for what SMD is asked to finish (plumbing ``END_CODES``); any other reason is work_not_finished.
ENDS = {"cost_limit": "cost_limit", "matter_not_found": "matter_not_settled"}


class Route:
    TOOLS = """
You run from the checkout {repo}. The request is laid out in {home}/inputs/request/.
Your reach into the client's file, the conversation, the Document Library and the User Profile is one command, eight.tool:
  cd {repo}/operator && runners/jobs/.venv/bin/python -m eight.tool <verb> {row}
Its verbs are thread, new, related, cases, matter, list, fetch, read, save, library and ready, each explained at the top
of {repo}/operator/eight/tool.py. Start with `thread {row}`, the whole conversation as it is now. `library {row}` names
the Library's kinds, and `library {row} <kind> --for "<person>"` lays one out for the person who signs. `ready {row}`
names the ready-made runs there are, and where your page says `recipe` or `prepare` it means the run of that name.
A new version of a document is handed back with its file id alone: `fetch` keeps which copy it was made from.
The work goes in {work}/. Nobody resumes you. When a tool says to wait, wait and ask it again, or hand back."""
    LOOKS = 3  # how often a new email or somebody else's reply is read before the request is SMD's
    TOOK_BACK = "\nLEAD: NOTHING ASKED (the client has taken the request back, or answered it themselves)"

    def __init__(self, rec: Record, seat: Seat) -> None:
        self.rec, self.seat, self.home = rec, seat, rec.home
        self.result = rec.work / "result.json"
        self.settings = cost.settings(rec.place.repo, rec.place.seat_app)
        self.barred = ""

    @staticmethod
    def open_seat(rec: Record) -> Any:
        return open_seat(rec.place.seat_app, rec.place.repo, rec.home)

    @staticmethod
    def agent_settings(repo: Path) -> Path:
        return repo / "operator" / "eight" / "settings.json"

    # -- before and after an agent -------------------------------------------------------------------------------------

    def _row(self) -> Row | str:
        """The row while it is open, the workspace's, and the Operator's own turn on the email is over."""
        row = thread.still_ours(self.seat, self.home)
        if isinstance(row, Row):
            return "not_yet:seat_turn_open" if row.raw.get("seat_turn_open") is True else row
        if row in ("already_delivered", "not_the_workspaces", "not_here"):
            return f"elsewhere:{row}"
        return f"not_yet:{row}" if row == "held_by_person" else _shared(stop_for(row).code)

    def ours(self) -> str:
        row = self._row()
        return row if isinstance(row, str) else "ok"

    def lay(self, step: str) -> str:
        """The conversation laid out for the Lead's ``step``: what the work is made from, however the Lead reads it."""
        row = self._row()
        if isinstance(row, str):
            return row
        return "ok" if since.lay(self.seat, self.home, row, lambda _line: None, step) else "not_yet:thread_unread"

    def checked(self, step: str, run: Callable[[], str], right: Callable[[str], bool]) -> str:
        """The Checker's words. Only what it was shown, unchanged since, may be saved."""
        return check.checked(self.home, self.result, step, run, right)

    def busy(self) -> bool:
        return ready_made.awaited(self.home, self.settings)

    # -- the ending ----------------------------------------------------------------------------------------------------

    def saved(self) -> bool:
        """Whether files went out: from then on only the reply's words can change."""
        return save.began(self.home)

    def nothing_made(self) -> bool:
        """Whether the hand-back is a document's with no document in it: work the Worker could not make."""
        given = self._given()
        return not self.saved() and given.get("form", "answer") != "answer" and not given.get("files")

    def _given(self) -> dict[str, Any]:
        try:
            given = json.loads(self.result.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}  # none, or half of one: the finish says so
        return given if isinstance(given, dict) else {}

    def delivered(self) -> bool:
        return (self.home / reply.DONE).exists() and self._reply() == "already_delivered"

    def finish(self) -> str:
        """One try. The firm's ready-made runs are asked about the work first, and never again once a file went out:
        a second judgement could refuse what the client already has."""
        self.barred = ""
        return (not self.saved() and self._barred()) or self._reply()

    def _reply(self) -> str:
        return _shared(reply.finish(self.seat, self.home, self.result, settings=self.settings))

    def _barred(self) -> str:
        """Why the work may not be saved, "" when it may."""
        try:
            row = since.ours(self.seat, self.home)
        except Stop as exc:  # closed: nothing can be saved any more, and the reply may still have to go
            return "" if exc.code == "already_delivered" else _shared(exc.code)
        given = self._given()
        files = [f for f in given.get("files") or [] if isinstance(f, dict)]
        for _ in range(2):
            try:
                found = ready_made.accept(self.home, row, given, files, self.settings)
            except ready_made.Unanswered:
                continue
            self.barred = "\n".join(f"WRONG: not saved: {f.line}" for f in found)
            return "" if not found else BAR if all(f.fixable for f in found) else f"{BAR}_for_good"
        return "work_not_judged"

    def sent_back(self, code: str) -> str:
        """What was refused, one line each, for the Worker to put right; "" when it is not the Worker's to."""
        if code == BAR:
            return self.barred
        if not code.startswith("refused:"):
            return ""
        what, lines = "the reply did not go" if self.saved() else "not saved", []
        for one in code.removeprefix("refused:").split(","):
            name, _, n = one.partition(":")
            if name not in SAY:
                return ""
            lines.append(f"WRONG: {what}: {SAY[name].format(n=n or 1)}")
        return "\n".join(lines)

    def quiet(self, form: str, answered_by: str = "") -> str:
        return _shared(reply.end_quietly(self.seat, self.home, form, answered_by=answered_by))

    def end(self, code: str) -> str:
        """The row back to SMD, or ``already_delivered`` when it had closed after all."""
        return reply.end(self.seat, self.home, ENDS.get(code, "work_not_finished"))

    def note(self) -> str:
        """What SMD must know before doing the work by hand."""
        if not self.saved():
            return f"\n{self.barred}" if self.barred else ""
        names = ", ".join(f.name for f in save.pinned(self.home)["files"])
        return f" Saved on the matter already, or on the way, so look there and never save them again: {names}."

    # -- the money, and the record's age -------------------------------------------------------------------------------

    def reserve(self, least: float) -> tuple[Path, float] | None:
        return cost.reserve(self.home, "eight", 0.5, least=least)

    def settle(self, out: Path, session: str, begun: str) -> None:
        """A run that was killed: one that ended says what it cost itself, in the same file."""
        cost.settle_agent(out, session)

    def closed(self) -> None:
        """The record holds the agents' words, so the daily sweep takes it on the day it takes the request's folder."""
        if (mark := self.home / reply.SWEEP).is_file():
            shutil.copyfile(mark, self.rec.dir / reply.SWEEP)


def _shared(code: str) -> str:
    """A plumbing ending in the words above."""
    if code.startswith(("new_email", "answered_meanwhile")):
        return f"read_again:{code}"
    return (
        re.sub(r"^for_smd:|:ended$|^elsewhere:(?=begun_by)", "", code) or "no_ending"
    )  # begun by the old code: SMD's, nobody has it
