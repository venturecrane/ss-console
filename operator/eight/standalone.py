"""The route where ``monitor.eight`` is ``standalone``: the conversation, the client's file, the money and the firm's
ready-made runs are reached through ``plumbing``. Saving, replying and every other ending are finish.py's, unchanged.

It holds two doors to the Operator: ``reads``, the plumbing's own, and ``call``, the one today's finish asks through."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from workrunner_adapters import prepare_reads
from workrunner_adapters.seat_calls import SeatCall

from eight import finish
from eight.plumbing import CUT_OFF, LATER, NOTHING_SENT, UNREACHABLE, Row, Seat
from eight.plumbing import cost, ready_made, seat, thread
from eight.record import Record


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

    def sent_back(self, code: str) -> str:
        return super().sent_back(code).replace("row_tools", "eight.tool")

    def reserve(self, least: float) -> tuple[Path, float] | None:
        """The limit is first lowered to what today's count leaves the conversation: the firm's programs keep to it too."""
        home = self.rec.home
        if (over := cost.left(home) - prepare_reads.conversation_left(home)) > 0:
            limit = float((home / cost.LIMIT).read_text(encoding="utf-8")) - over
            thread.whole(home / cost.LIMIT, f"{limit:.2f}\n")
        return cost.reserve(home, "eight", 0.5, least=least)

    def settle(self, out: Path, session: str, begun: str) -> None:
        cost.settle_agent(out, session)
