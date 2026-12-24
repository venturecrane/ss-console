"""A seat and its workspace in one process, joined by the workspace's own transport. Real: the poller's question, the
broker's verbs, Intake, the Coordinator, both doors, the seat's command, the workspace's own wiring, ports, tick and
flow, the shipped rows of the Checklist that code runs, and the Supervisor. Stand-ins: the mailbox, the practice
system, the Lead, and every model's answer. A kill at any step takes the whole of it down; what was written stays."""

from __future__ import annotations

import io
import json
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from control import checklist as cl
from control import flow, supervisor
from control import supervisor_inputs as si
from control.corrections import decide
from control.live import seat, seat_cmd, workspace
from control.ports import Answered, Ask, Limit
from control.supervisor_memory import Memory
from control.tests import parts as pt
from control.tests.live_world import ADMIN, GRAPH_ID, LiveWorld
from control.tests.test_supervisor import docx
from control.tests.workspace_world import KIND, Does, FakeChecks, FakeLead, FakeProfile, Fuse
from control.workspace.seat import over_ssh
from control.workspace.tick import Tick
from workspace_broker.tests.test_reply_binding import FakeMailbox

NAME = "lamp count.docx"
#: Nothing here is written: the reader found nothing wrong, and has nothing to keep.
CLEAN: list[dict[str, Any]] = [{"findings": [], "resolved": [], "remember": []}]


@cache
def paper(colour: str) -> bytes:
    """A letter as the firm's own finished one is laid out."""
    return docx("Lamp Count", f"There are nine lamps and all are {colour}.", "Pat Quill")


def ready(colour: str, *emails: str, again: bool = False) -> Does:
    """What the Lead gives back: the letter, new or in place of the one delivered, and the reply."""

    def does(home: Path, _words: str) -> dict[str, Any]:
        (home / NAME).write_bytes(paper(colour))
        where: dict[str, Any] = {"folder": {"path": "Outgoing"}, "started_from": f"library/{KIND}/examples/one.docx"}
        if again:
            (before,) = json.loads((home / "row.json").read_text())["delivered"]
            held = home / "case-files" / "files"  # where the Lead's own `fetch` puts the copy it starts from
            held.mkdir(parents=True, exist_ok=True)
            (held / f"{before['file_id']} {NAME}").write_bytes(paper("blue"))
            where = {"revises": before["file_id"], "base_sha256": before["sha256"]}
        verdicts = dict.fromkeys(emails, "answered")
        reply = f"{NAME} is in Outgoing."
        return {"say": "ready", "emails": verdicts, "reply": reply, "files": [{"path": NAME, "name": NAME, **where}]}

    return does


class Reader:
    """Answers every read of the work the same way, whichever run asks."""

    def __init__(self) -> None:
        self.asked: dict[str, Ask] = {}

    def start(self, ask: Ask) -> str:
        self.asked[ask.ask_id] = ask
        return ask.ask_id

    def result(self, handle: str) -> Answered | None:
        return Answered(handle, "answered", CLEAN, 0.0)


class Mailbox(FakeMailbox):
    """Each reply has its own id and time."""

    now: Callable[[], float]

    def __call__(self, request: Any, timeout: Any = None) -> Any:
        before = len(self.sent)
        got = super().__call__(request, timeout)
        if len(self.sent) > before:
            self.sent[-1] |= {"id": f"S{len(self.sent)}", "sentDateTime": seat_time(self.now())}
        return got


class Seat(LiveWorld):
    """The seat, which may be taken down before or after anything it does outside itself."""

    mailbox = Mailbox

    def __init__(self, home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.fuse = Fuse()
        super().__init__(home, monkeypatch)
        kept = self.practice._maybe
        self.box.now = self.now  # type: ignore[attr-defined]

        def maybe(call: str) -> None:
            self.fuse()
            kept(call)

        monkeypatch.setattr(self.practice, "_maybe", maybe)

    def ask(self, verb: str, **said: Any) -> dict[str, Any]:
        self.fuse()
        got = super().ask(verb, **said)
        self.fuse()
        return got


def seat_time(at: float) -> str:
    return datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _reads(verb: str, said: dict[str, Any]) -> dict[str, Any]:
    """The seat's older reads, which the workspace makes by a transport of their own."""
    if verb == "lead_attorney":
        one = {"name": "Pat Quill", "names": ["Pat Quill"], "marks": [], "letters": ["pq"], "firm": []}
        return {"ok": True, "whose": {"key": "pat", "name": "Pat Quill"}, "attorneys": [one]}
    if verb == "library":
        (Path(said["examples_dir"]) / "one.docx").write_bytes(paper("green"))
        return {"ok": True, "files": []}
    if verb == "voice":
        return {"ok": True}
    if verb == "matter_record":
        return {"ok": True, "record": {"matter_number": "0000-01"}}
    return {"ok": False, "error": "not_asked_here"}


class Whole:
    def __init__(self, tmp: Path, monkeypatch: pytest.MonkeyPatch, *does: Does) -> None:
        tmp.mkdir(exist_ok=True)
        monkeypatch.setenv("HOME", str(tmp / "home"))
        self.seat = Seat(tmp, monkeypatch)
        self.fuse = self.seat.fuse
        monkeypatch.setattr(seat, "open_seat", lambda near=(): self.seat._open(None, None))
        self.verbs: list[str] = []
        self.said: list[str] = []
        self.lead = FakeLead(self.fuse, list(does), workspace.root())
        self.reader = Reader()
        self.setup = self._setup(over_ssh(self._ssh, _payload(), ["seat-python"]))
        self.emails = [GRAPH_ID]

    def _ssh(self, argv: list[str], given: bytes) -> subprocess.CompletedProcess[bytes]:
        """Root's one command on the seat, its bytes in and out."""
        self.fuse()
        self.verbs.append(argv[-1])
        out = io.StringIO()
        with pytest.MonkeyPatch.context() as m:
            m.setattr(sys, "stdin", type("In", (), {"buffer": io.BytesIO(given)}))
            m.setattr(sys, "stdout", out)
            code = seat_cmd.main(argv[-1:])
        self.fuse()
        return subprocess.CompletedProcess(argv, code, out.getvalue().encode(), b"")

    def _setup(self, call: Any) -> Any:
        limit = Limit(1.0, 60, 1)
        people = decide.People((decide.Person("ann", (ADMIN,)),))
        authored = workspace.Authored(
            slug="desk-1", seat_app="a-seat", pack=PACK, lead_model="a-model", lead_usd=5.0, prepare_usd=1.0,
            checker={"model_key": "first", "read_usd": 0.1, "wall_s": 60}, supervisor=limit, supervisor_model="third",
            limits=pt.LIMITS, reads_at_once=1, people=people,
        )  # fmt: skip
        made = workspace.made(authored, call, _reads)
        eyes = si.Eyes(lambda _p, _n: {}, lambda _p: None)
        by_code = [r for r in cl.load().properties if r.check == cl.CODE and r.list != cl.READING]
        parts = flow.Parts(
            pt.listed(pt.prop("ink", "grey_ink"), *by_code),
            pt.Plants(0),
            pt.Rebuttals(),
            supervisor.Supervisor(limit, "third", Memory(made.memory), eyes),
        )
        ports = replace(made.ports, clock=_Clock(self.seat))
        checks = FakeChecks(self.fuse, self)  # type: ignore[arg-type]  # it reads ``setup`` and no more
        return replace(
            made, ports=ports, leads=self.lead, checks=checks, profile=FakeProfile(), kinds=(KIND,), given=parts,
            reasoner=lambda _home: self.reader, eyes=lambda _s: eyes,
        )  # fmt: skip

    # -- time passing --

    def step(self) -> None:
        """One turn of everything that turns by itself: the poller, the seat's loop, the workspace's tick."""
        for graph_id in self.emails:
            self.seat.poll(graph_id)
        self.seat.loop.round()
        Tick(self.setup, self.said.append)()
        self.seat.skew += 60.0

    def run(self, steps: int = 14) -> None:
        for _ in range(steps):
            self.step()

    def restart(self) -> None:
        self.seat.restart()

    def email(self, graph_id: str, text: str) -> None:
        """Another email in the same conversation."""
        body = {"contentType": "text", "content": text}
        at = seat_time(self.seat.now())
        self.seat.box.thread.append(
            {**self.seat.box.message, "id": graph_id, "body": body, "internetMessageId": f"<{graph_id}@x.example>",
             "receivedDateTime": at}
        )  # fmt: skip
        self.emails.append(graph_id)

    # -- what the firm sees --

    def replies(self) -> list[str]:
        return [json.dumps(b) for b in self.seat.box.bodies]

    def filed(self) -> list[bytes]:
        return [content for _on, _row, content in self.seat.practice.held.values() if content]


class _Clock:
    def __init__(self, of: Seat) -> None:
        self.of = of

    def now(self) -> float:
        return self.of.now()

    def advance(self, seconds: float) -> None:
        self.of.skew += seconds


def _payload() -> Callable[..., Any]:
    from workrunner_adapters.seat_calls import RealSeat

    return RealSeat._payload


#: The one pack that has the control's own parts today.
PACK = "law_ca"

__all__ = ["CLEAN", "GRAPH_ID", "NAME", "Reader", "Seat", "Whole", "paper", "ready"]
