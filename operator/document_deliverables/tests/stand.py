"""One request on an invented workspace, for the tests that run it whole: taken by take.py, stand-ins for the agents, and
the Coordinator over the route and one fake seat. Every value is invented."""

from __future__ import annotations

import json
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.delivery import save
from document_deliverables.coordinator import agents, coordinator, take, thread
from document_deliverables.matter_file import files
from document_deliverables.plumbing import firm
from document_deliverables.coordinator.record import Place, Record
from document_deliverables.tests.plumbing.fake_seat import ROW, FakeSeat
from document_deliverables.tests.test_strip import word

REPO, APP = Path(__file__).resolve().parents[3], "hermes-one"
LATER = "2026-01-05T11:30:00.000Z"
SENDS = ("make_folder", "send_file", "send_version")
#: An ``accept``: it prints the lines and leaves with the exit it is given, its question kept in a file.
JUDGE = (
    "import sys; open(sys.argv[1], 'a').write(sys.stdin.read() + '\\n'); print(sys.argv[3]); sys.exit(int(sys.argv[2]))"
)


#: The broker's verb -> the call it is, and its words in order.
VERBS = {"row": ("handover_row", "owed_id"), "mail": ("handover_mail", "owed_id"),
         "answered": ("handover_answered", "owed_id reclaim"), "stage": ("handover_stage", "owed_id"),
         "answers": ("answer_thread", "request_ref since")}  # fmt: skip
#: The claude shim's stand-in: the nth run says the nth line of ``script``, at its cost.
SHIM = """#!{py}
import json, pathlib, sys
t = pathlib.Path({t!r})
n = len((t / "asked").read_text().splitlines()) if (t / "asked").exists() else 0
with (t / "asked").open("a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
said, cost = json.loads((t / "script").read_text())[n]
print(json.dumps({{"total_cost_usd": cost, "result": said, "is_error": said == "", "subtype": "success"}}))
"""


#: What wakes an agent that has ended its turn: a command it left running has finished.
NOTICE = ("notice", "<task-notification>an invented command finished</task-notification>")


def session(home: Path, sid: str, *said: tuple[str, str], at: str = "2099-01-01T00:00:00.000Z", **more: Any) -> Path:
    """A session's transcript as Claude Code writes it, one line a block: ``("notice", text)`` is a notice that wakes the
    agent, and any other is its message, by why it stopped."""
    path = home / ".claude" / "projects" / "-invented" / f"{sid}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [] if path.exists() else [{"type": "user", "message": {"role": "user", "content": "Do it."}}]
    for n, (stop, text) in enumerate(said):
        if stop == "notice":
            rows.append({"type": "queue-operation", "operation": "dequeue"})
            rows.append({"type": "user", "message": {"content": text}, "origin": {"kind": "task-notification"}})
            continue
        blocks: list[dict[str, Any]] = [{"type": "thinking", "thinking": "Hm."}, {"type": "text", "text": text}]
        blocks += [{"type": "tool_use", "name": "Bash", "input": {}}] if stop == "tool_use" else []
        whole = {"id": f"msg_{n}", "role": "assistant", "model": "model-x", "stop_reason": stop, **more}
        rows += [{"type": "assistant", "message": {**whole, "content": [b]}} for b in blocks]
        rows += [{"type": "user", "message": {"content": [{"type": "tool_result"}]}}] if stop == "tool_use" else []
    with path.open("a", encoding="utf-8") as f:
        f.writelines(json.dumps({**r, "timestamp": at}, ensure_ascii=False) + "\n" for r in rows)
    return path


class Wire:
    """``fly ssh console`` to the fake seat: a real command line in, the broker's one line of answer out."""

    def __init__(self, seat: FakeSeat) -> None:
        self.seat, self.placed, self.verbs = seat, dict[str, bytes](), list[str]()

    def run(self, argv: list[str], **kw: Any) -> subprocess.CompletedProcess[Any]:
        if argv[0].endswith("seat-probe.sh"):  # the one thing asked as the agent user: what applies to the work
            assert argv[1] == APP.removeprefix("hermes-") and "workspace_broker.knowledge_for" in argv[-1]
            asked, _end = json.JSONDecoder().raw_decode(argv[-1].split("sys.argv=['seat',")[1])
            said = json.dumps(self.seat.call("knowledge_for", **json.loads(asked)))
            return subprocess.CompletedProcess(argv, 0, b"@@SEAT@@" + said.encode(), b"")
        assert argv[:5] == ["fly", "ssh", "console", "-a", APP], f"nothing but the seat may be reached: {argv[:5]}"
        words = shlex.split(argv[-1])
        if "umask 077" in argv[-1]:
            path = next(w for w in shlex.split(words[-1].replace(";", " ")) if w.startswith("/tmp/"))
            self.placed[path] = kw["input"]
        elif "rm" in words:
            self.placed.pop(words[-1])
        else:
            return subprocess.CompletedProcess(argv, 0, b"@@SEAT@@" + json.dumps(self._ask(words)).encode(), b"")
        return subprocess.CompletedProcess(argv, 0, b"", b"")

    def _ask(self, words: list[str]) -> dict[str, Any]:
        verb, *given = words[words.index("tasks.handed_seat") + 1 :]
        self.verbs.append(verb)
        if verb == "attach":
            return self.seat.call("handover_attach", **json.loads(self.placed[given[0]]))
        if verb == "deliver":
            return self.seat.call("handover_deliver", record=json.loads(self.placed[given[0]]))
        if verb == "stage":
            return self.seat.call("handover_stage", owed_id=given[0], **({"tasks": given[1:]} if given[1:] else {}))
        op, takes = VERBS[verb]
        return self.seat.call(op, **{k: v == "reclaim" or v for k, v in zip(takes.split(), given, strict=False)})


class Stand:
    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.seat, self.home, self.repo = FakeSeat(), root / "home", root / "repo"
        for d in ("inbox", "outbox", "logs", f"workrunner/{ROW}"):
            (self.home / d).mkdir(parents=True)
        self.row_home = self.home / "workrunner" / ROW
        (self.home / "inbox" / f"task-monitor-20260105T100000-{ROW}.md").write_text("A request.\n")
        layout = Path("operator") / "templates" / "_seat-layout.generated.sh"
        (self.repo / layout).parent.mkdir(parents=True)
        shutil.copy(REPO / layout, self.repo / layout)
        spaces = self.repo / "operator" / "ops-machine" / "workspaces.json"
        spaces.parent.mkdir(parents=True)
        monitor = {"model": "model-x", "eight": "standalone"}
        spaces.write_text(json.dumps({"workspaces": {"x": {"seat_app": APP, "monitor": monitor}}}))
        monkeypatch.setenv("HOME", str(self.home))
        monkeypatch.setenv("OPS_WORKSPACE_SLUG", "x")
        monkeypatch.setenv("FLY_API_TOKEN", "invented")
        for name in ("OPS_HC_URL", "OPS_REHEARSAL_CASE", "CLAUDE_CONFIG_DIR"):
            monkeypatch.delenv(name, raising=False)
        self.root, self.patch, self.real = root, monkeypatch, agents.launch
        monkeypatch.setattr(agents, "launch", self.launch)
        monkeypatch.setattr(save.time, "sleep", lambda _s: None)
        self.settings: dict[str, Any] = {"repo": str(REPO), "seat_app": APP, "ready_made": [], "limit_usd": 50.0}
        monkeypatch.setattr(firm, "settings", lambda _repo, _app: self.settings)
        self.door: Any = self.seat  # what the Coordinator reaches it through
        self.place = Place(self.repo, APP, "model-x", self.home)
        assert take.take(self.seat, self.row_home, self.settings) == take.TAKEN
        self.does: dict[str, Callable[[], Any]] = {}
        self.ran: list[tuple[str, str]] = []

    @property
    def rec(self) -> Record:
        return Record(self.place, ROW)

    def launch(self, _place: Place, message: str, _usd: float, sid: str, out: Path, *_a: Any) -> None:
        step = self.rec.state["step"]
        self.ran.append((step, message))
        page = next(p for p in ("lead", "worker", "checker") if f"/{p}.md and do" in message)
        said = {"lead": "1. Do it.\nLEAD: PLAN", "worker": "Done.", "checker": "Good.\nVERDICT: RIGHT"}[page]
        if step in self.does and isinstance(told := self.does[step](), str | list):
            said = told
        turns = [said] if isinstance(said, str) else said
        said = turns[-1]
        session(self.home, sid, *[x for t in turns for x in (("end_turn", t), NOTICE)][:-1])
        out.write_text(json.dumps({"total_cost_usd": 0.01, "result": said, "is_error": False}) + "\n")

    def shim(self, *says: tuple[str, float]) -> None:
        """The agents started as they really are, by a stand-in of the claude shim that says each of these in turn."""
        for name, text in (("claude", SHIM.format(py=sys.executable, t=str(self.root))),
                           ("ops-job", '#!/bin/sh\nexec "$@"\n')):  # fmt: skip
            (self.root / name).write_text(text)
            (self.root / name).chmod(0o755)
        (self.root / "script").write_text(json.dumps(says))
        self.patch.setattr(agents, "OPS_TASK", str(self.root / "ops-job"))
        self.patch.setattr(agents, "CLAUDE", str(self.root / "claude"))
        self.patch.setattr(agents, "launch", self.real)

    def asked(self) -> list[list[str]]:
        """The words each run of the shim was started with."""
        at = self.root / "asked"
        return [json.loads(x) for x in at.read_text().splitlines()] if at.exists() else []

    def switch(self, **monitor: Any) -> None:
        spaces = {"workspaces": {"x": {"seat_app": APP, "monitor": monitor}}}
        (self.repo / "operator" / "ops-machine" / "workspaces.json").write_text(json.dumps(spaces))

    def go(self) -> str:
        """The Coordinator, as its command starts it."""
        rec = self.rec
        assert rec.take()
        try:
            return coordinator.Coordinator(rec, self.door, sleep=lambda _s: None).run()
        finally:
            rec.drop()

    # -- what the Worker does ------------------------------------------------------------------------------------------

    def back(self, form: str, message: str, *made: dict[str, Any], **more: Any) -> None:
        self.rec.work.mkdir(parents=True, exist_ok=True)
        result = {"form": form, "message": message, "files": [*made], **more}
        (self.rec.work / "result.json").write_text(json.dumps(result))

    def fetch(self, fid: str) -> Path:
        row = thread.still_ours(self.seat, self.row_home)
        assert not isinstance(row, str) and files.fetch(self.seat, self.row_home, row, [fid], lambda _line: None)
        path = files.fetched(self.row_home, fid)
        assert path is not None
        return path

    def work(self, name: str = "Work.docx", words: str = "The work.") -> str:
        self.rec.work.mkdir(parents=True, exist_ok=True)
        path = self.rec.work / name
        path.write_bytes(word(words))
        return str(path)

    def makes(
        self, step: str = "worker", words: str = "The work.", folder: str = "Work", message: str = "It is there."
    ) -> None:
        self.does[step] = lambda: self.back(
            "new_document", message, {"path": self.work(words=words), "folder_name": folder}
        )

    def revises(self, step: str = "worker", fid: str = "", words: str = "Theirs and ours.") -> None:
        self.does[step] = lambda: (
            self.fetch(fid), self.back("revision", "It is changed.", {"path": self.work(words=words), "file_id": fid})
        )  # fmt: skip

    def judged(self, code: int, said: str) -> Path:
        asked = self.home / "asked"
        self.settings["ready_made"] = [
            {"name": "recipe", "describe": "An invented run.", "start": ["{python}"], "share_of_limit": 0.5,
             "work_waits": True, "accept": ["{python}", "-c", JUDGE, str(asked), str(code), said]}
        ]  # fmt: skip
        return asked

    # -- what came of it -----------------------------------------------------------------------------------------------

    def sent(self) -> list[str]:
        return [c.op for c in self.seat.calls if c.op in SENDS]

    def replies(self) -> list[str]:
        return [r["message"] for r in self.seat.replies]

    def steps(self) -> list[str]:
        return [step for step, _message in self.ran]

    def given(self, step: str) -> str:
        return next(m for s, m in self.ran if s == step)

    def mail(self, text: str, at: str = LATER) -> None:
        self.seat.mail["conv-1"].append(self.seat.message(f"late-{at}", text, at))

    def smds(self) -> str:
        """Why the request went to SMD, told once however often it is started again, closed here, open on the seat for them
        to finish, and nothing said to the client."""
        how = self.go()
        assert how.startswith("person:") and not self.seat.replies and self.place.open_rows() == []
        told = self.told()
        row = self.seat.rows[ROW]
        assert row["taker"] == "workspace"
        assert self.go() == how and self.told() == told
        return how.removeprefix("person:")

    def told(self) -> str:
        """SMD's one task for it."""
        (task,) = (self.home / "inbox").glob(f"pending-*-{ROW}-person.md")
        return task.read_text()


@pytest.fixture
def stand(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Stand:
    return Stand(tmp_path, monkeypatch)
