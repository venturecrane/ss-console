"""The route where ``monitor.eight`` is ``standalone``: the conversation, the client's file, the money and the firm's
ready-made runs are reached through ``plumbing``. Saving, replying and every other ending are finish.py's, unchanged.

It holds two doors to the Operator: ``reads``, the plumbing's own, and ``call``, the one today's finish asks through."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from workrunner_adapters import handover_from_worker, handover_staged, prepare_reads, result_check
from workrunner_adapters.seat_calls import SeatCall

from eight import finish
from eight.plumbing import CASE_FILES, CUT_OFF, LATER, NOTHING_SENT, UNREACHABLE, Row, Seat
from eight.plumbing import cost, files, ready_made, seat, thread
from eight.record import Record

#: The seat's word that the client changed a file after it was fetched, nothing saved.
CHANGED = ("revise_delivered_changed", "file_delivered_file_changed")
FETCH_AGAIN = (
    "WRONG: not saved: the client has changed a document you made a new version of. `fetch` each document you revise "
    "again, make your changes in the new copy, and hand that back. Keep every change of theirs."
)


class Route(finish.Route):
    TOOLS = """
You run from the checkout {repo}. The request is laid out in {home}/inputs/request/.
Your reach into the client's file, the conversation, the Document Library and the User Profile is one command, eight.tool:
  cd {repo}/operator && runners/jobs/.venv/bin/python -m eight.tool <verb> {row}
Its verbs are thread, new, related, cases, matter, list, fetch, read, save, library and ready, each explained at the top
of {repo}/operator/eight/tool.py. Start with `thread {row}`, the whole conversation as it is now. `library {row}` names
the Library's kinds, and `library {row} <kind> --for "<person>"` lays one out for the person who signs. `ready {row}`
names the ready-made runs there are, and where your page or a tool says `recipe` or `prepare` it means the run of that
name. Where your page says row_tools it means eight.tool. When the request names the person who signs, give that name to
`library` with `--for`, and say in the plan whose papers the work takes. The work goes in {work}/.
Nobody resumes you. When a tool says to wait, wait and ask it again, or hand back."""

    def __init__(self, rec: Record, seat: tuple[Seat, SeatCall]) -> None:
        self.reads, call = seat
        super().__init__(rec, call)
        self.settings = cost.settings(rec.place.repo, rec.place.seat_app)

    @staticmethod
    def open_seat(rec: Record) -> Any:
        return seat.open_seat(rec.place.seat_app, rec.place.repo, rec.home), finish.Route.open_seat(rec)

    @staticmethod
    def agent_settings(repo: Path) -> Path:
        return repo / "operator" / "eight" / "settings.json"

    def _row(self) -> Row | str:
        """The row while it is ours to work on; else why not, in the words the Coordinator knows from finish.py."""
        row = thread.still_ours(self.reads, self.rec.home)
        if isinstance(row, Row):
            return "seat_turn_open" if row.raw.get("seat_turn_open") is True else row
        if row == "held_by_person":
            return "finish_held_by_person"
        if row in NOTHING_SENT or row.partition(":")[0] in UNREACHABLE | CUT_OFF | LATER:
            return f"seat_error_{row}"
        return f"handover_row_{'not_the_workspaces' if row == 'not_here' else row}"  # its task closed meanwhile

    def ours(self) -> str:
        row = self._row()
        return row if isinstance(row, str) else "ok"

    def lay(self, step: str) -> str:
        """Before every Lead's step, and never again for one whose run was started: it may have ended just before a
        restart, and an email laid out since would pass for one it had read."""
        if (self.rec.state.get("run") or {}).get("step") == step:
            return "ok"
        row = self._row()
        if isinstance(row, str):
            return row
        return "ok" if thread.lay(self.reads, self.rec.home, row, lambda _line: None) else "mailbox_unread"

    def busy(self) -> bool:
        return ready_made.awaited(self.rec.home, self.settings)

    def finish(self) -> str:
        self._bases()
        return super().finish()

    def _revised(self) -> tuple[dict[str, Any], list[tuple[dict[str, Any], str]]]:
        """The Worker's result, and each new version in it with the id of the file here it stands for."""
        try:
            made = json.loads((self.rec.work / "result.json").read_text(encoding="utf-8"))
            listed = [f for f in made.get("files") or [] if f.get("file_id") or f.get("revises")]
        except (OSError, ValueError, TypeError, AttributeError):
            return {}, []  # not whole: the finish says so
        here = [p.name.partition(" ") for p in (self.rec.home / CASE_FILES).glob("* *")]
        out = []
        for f in listed:  # by its id, else by the name it revises, as result_check ``_target`` finds it
            wanted = result_check.shown(str(f.get("revises") or ""))
            ids = [i for i, _, name in here if (i == str(f["file_id"]) if f.get("file_id") else name == wanted)]
            out += [(f, ids[0])] if len(ids) == 1 else []
        return made, out

    def _bases(self) -> None:
        """What each new version was made from is code's to say: the first copy fetched here. A copy fetched since may
        hold changes of the client's that the work never saw, and one with no record of a first fetch is no base at all."""
        made, revised = self._revised()
        for f, fid in revised:
            f["base_sha256"] = files.first_sha(self.rec.home, fid) or "unrecorded"
        if revised:
            thread.whole(self.rec.work / "result.json", json.dumps(made, indent=1))

    def sent_back(self, code: str) -> str:
        """Where the client changed a file, its copy here is forgotten, so the next one fetched is the base."""
        back = super().sent_back(code).replace("row_tools", "eight.tool")
        if "not saved, base_not_live" not in back and not (code in CHANGED and self._nothing_saved()):
            return back
        for _f, fid in self._revised()[1]:
            files.start_over(self.rec.home, fid)
        return "\n".join([*(line for line in back.splitlines() if "base_not_live" not in line), FETCH_AGAIN])

    def _nothing_saved(self) -> bool:
        done = self.rec.home / handover_staged.FINISH_HOME
        cut = (self.rec.home / handover_from_worker.RESTAGE).exists()
        return not cut and (not done.exists() or handover_from_worker.nothing_reached(done))

    def reserve(self, least: float) -> tuple[Path, float] | None:
        """The limit is first lowered to what today's count leaves the conversation: the firm's programs keep to it too."""
        home = self.rec.home
        if (over := cost.left(home) - prepare_reads.conversation_left(home)) > 0:
            limit = float((home / cost.LIMIT).read_text(encoding="utf-8")) - over
            thread.whole(home / cost.LIMIT, f"{limit:.2f}\n")
        return cost.reserve(home, "eight", 0.5, least=least)

    def settle(self, out: Path, session: str, begun: str) -> None:
        cost.settle_agent(out, session)
