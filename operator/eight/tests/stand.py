"""One request on the standalone route, taken by take.py, with stand-ins for the agents and the fake seat behind it.
Every value is invented."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from eight import agents
from eight.coordinator import Coordinator
from eight.plumbing import cost, files, take, thread, upload
from eight.record import Place, Record
from eight.tests.plumbing.fake_seat import ROW, SIGNER, FakeSeat
from jobs.proof import readback

SEAT_APP = "hermes-one"
RIGHT, PLAN, NO_CHANGE = "Good.\nVERDICT: RIGHT", "1. Write it.\nLEAD: PLAN", "A thanks.\nLEAD: NO CHANGE"
SSN = "219-09-9999"


class Stand:
    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch, **settings: Any) -> None:
        self.seat, self.home, self.repo = FakeSeat(), root / "home", root / "repo"
        for d in ("inbox", "outbox", "logs", f"workrunner/{ROW}"):
            (self.home / d).mkdir(parents=True)
        self.row_home = self.home / "workrunner" / ROW
        (self.home / "inbox" / f"task-monitor-20260105T100000-{ROW}.md").write_text("A request.\n")
        self.switch("standalone")
        monkeypatch.setenv("HOME", str(self.home))
        monkeypatch.setenv("OPS_WORKSPACE_SLUG", "x")
        monkeypatch.delenv("OPS_HC_URL", raising=False)
        monkeypatch.setattr(readback, "READBACK_PAUSE_SECONDS", 0.0)
        monkeypatch.setattr(upload, "read_limit", lambda: 1000)
        monkeypatch.setattr(agents, "launch", self.launch)
        self.settings = {"repo": str(self.repo), "seat_app": SEAT_APP, "ready_made": [], **settings}
        monkeypatch.setattr(cost, "settings", lambda _repo, _app: self.settings)
        monkeypatch.setattr(cost, "limit", lambda _settings, _row: 50.0)
        self.place = Place(self.repo, SEAT_APP, "model-x", self.home)
        assert take.take(self.seat, self.row_home, self.settings) == take.TAKEN
        self.work = Record(self.place, ROW).work
        #: What each step says, and what it does first. A step not named is a plan, some work, or a RIGHT.
        self.says: dict[str, str] = {}
        self.does: dict[str, Callable[[], None]] = {}
        self.ran: list[tuple[str, str, Path]] = []
        self.ended: list[str] = []

    def switch(self, eight: object) -> None:
        path = self.repo / "operator" / "ops-machine" / "workspaces.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        monitor = {"lead": True, "model": "model-x"} | ({} if eight is None else {"eight": eight})
        path.write_text(json.dumps({"workspaces": {"x": {"seat_app": SEAT_APP, "monitor": monitor}}}))

    # -- the agents ----------------------------------------------------------------------------------------------------

    def launch(
        self, _place: Place, settings: Path, message: str, _limit: float, _sid: str, out: Path, *_a: Any, lead: str = ""
    ) -> None:
        step = Record(self.place, ROW).state["step"]
        self.ran.append((step, message, settings))
        page = next(p for p in ("lead", "worker", "checker") if f"pages/{p}.md" in message)
        assert lead == (step if page == "lead" else "")
        if step in self.does:
            self.does[step]()
        elif page == "worker":
            self.new()
        said = self.says.get(step) or {"lead": PLAN, "worker": "Done.", "checker": RIGHT}[page]
        out.write_text(json.dumps({"total_cost_usd": 0.01, "result": said, "is_error": False}) + "\n")

    def steps(self) -> list[str]:
        return [step for step, _m, _s in self.ran]

    def told(self, step: str) -> str:
        return next(m for s, m, _p in self.ran if s == step)

    def back(self, form: str, message: str, *made: dict[str, Any], **more: Any) -> None:
        given = {"form": form, "message": message, "files": list(made), **more}
        (self.work / "result.json").write_text(json.dumps(given))

    def new(self, words: str = "the work", message: str = "Paper.txt is saved.", **more: Any) -> None:
        (self.work / "Paper.txt").write_text(words)
        made = {"path": str(self.work / "Paper.txt"), "name": "Paper.txt", "folder_name": "Invented"}
        self.back("new_document", message, made, **more)

    def answer(self, message: str = "The answer is four.") -> None:
        self.back("answer", message)

    def revise(self, fid: str, words: str = "their words and ours") -> None:
        row = thread.still_ours(self.seat, self.row_home)
        assert not isinstance(row, str) and files.fetch(self.seat, self.row_home, row, [fid], lambda _line: None)
        (self.work / "Draft.txt").write_text(words)
        self.back("revision", "Draft.txt is changed.", {"path": str(self.work / "Draft.txt"), "file_id": fid})

    # -- the client, and the request -----------------------------------------------------------------------------------

    def writes(self, text: str = "One more thing.") -> None:
        n = len(self.seat.mail["conv-1"])
        self.seat.mail["conv-1"].append(self.seat.message(f"late-{n}", text, f"2026-01-05T1{n}:30:00.000Z"))

    def go(self) -> str:
        """One run of the Coordinator; a stopped one is what the Supervisor starts again."""
        rec = Record(self.place, ROW)
        assert rec.take()
        try:
            self.ended.append(Coordinator(rec, self.seat, sleep=lambda _s: None).run())
        finally:
            rec.drop()
        return self.ended[-1]

    def saved(self) -> list[bytes]:
        """What the client has from us: every file of theirs with our words in it, oldest first."""
        kept = self.seat.matters["matter-1"]["files"].values()
        return [f["data"] for f in kept if f["name"] in ("Paper", "Paper.txt", "Draft", "Draft.txt")]

    def replies(self) -> list[str]:
        return [r["message"] for r in self.seat.replies]

    def smd(self) -> list[str]:
        return [p.read_text() for p in sorted((self.home / "inbox").glob("pending-*"))]

    def ready(self, *names: str) -> bool:
        return all((self.row_home / n).exists() for n in names)


__all__ = ["NO_CHANGE", "PLAN", "RIGHT", "ROW", "SIGNER", "SSN", "Stand"]
