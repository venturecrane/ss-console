"""An invented firm for the Coordinator's tests: a practice system, a mailbox and a clock that do what the outside
does and no more, and can be told to fail. Every name, address, id and word is made up.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any, cast

from control.coordinator import read
from control.coordinator.coordinator import Coordinator
from control.coordinator.facts import Reading, Work
from control.intake.facts import Firm, Kind
from control.ports import (
    Answered,
    Ask,
    FileRow,
    Folder,
    Message,
    PortFailed,
    Ports,
    PracticeSystem,
    ReadBack,
    Reply,
)

PAT, REN = "pat@firm.example", "ren@firm.example"
MATTER, OTHER = "matter-1", "matter-2"
START = 1_900_000_000.0
MIN, HOUR = 60.0, 3600.0


class Killed(BaseException):
    """The seat went down here."""


class FakeClock:
    def __init__(self) -> None:
        self.at = START

    def now(self) -> float:
        return self.at

    def advance(self, seconds: float) -> None:
        self.at += seconds


@dataclass
class FakePractice:
    tree: dict[str, list[Folder]] = field(default_factory=dict)
    held: dict[str, tuple[str, FileRow, bytes]] = field(default_factory=dict)
    fail: dict[str, BaseException] = field(default_factory=dict)  # by call; "begun" is after the id, before the bytes
    uploads: int = 0
    moves: int = 0
    made: int = 0

    def _maybe(self, call: str) -> None:
        if call in self.fail:
            raise self.fail[call]

    def folders(self, matter: str) -> list[Folder]:
        self._maybe("folders")
        if matter not in self.tree:
            raise PortFailed("no_such_matter")
        return list(self.tree[matter])

    def files(self, matter: str) -> list[FileRow]:
        return [row for on, row, content in self.held.values() if on == matter and content]

    def make_folder(self, matter: str, name: str, parent_id: str) -> str:
        above = next((f.path for f in self.tree[matter] if f.folder_id == parent_id), "")
        self.made += 1
        new = Folder(f"made-{self.made}", name, parent_id, f"{above}/{name}" if above else name)
        self.tree[matter].append(new)
        return new.folder_id

    def move_file(self, matter: str, file_id: str, folder_id: str) -> None:
        self._maybe("move_file")
        on, row, content = self.held[file_id]
        assert on == matter
        self.moves += 1
        self.held[file_id] = (on, replace(row, folder_id=folder_id), content)
        self._maybe("moved")

    def fetch(self, matter: str, file_id: str, path: Path) -> None:
        self._maybe("fetch")
        assert self.held[file_id][0] == matter
        path.write_bytes(self.held[file_id][2])

    def add_file(self, matter: str, folder_id: str, name: str, path: Path, begun: Callable[[str], None]) -> str:
        self._maybe("add_file")
        file_id = f"file-{len(self.held) + 1}"
        self.held[file_id] = (matter, FileRow(file_id, folder_id, name, 0, "v1", "", ""), b"")
        begun(file_id)
        self._maybe("begun")
        self.uploads += 1
        self.put(matter, file_id, folder_id, name, path.read_bytes())
        self._maybe("landed")
        return file_id

    def put(self, matter: str, file_id: str, folder_id: str, name: str, content: bytes, version: str = "v1") -> None:
        self.held[file_id] = (matter, FileRow(file_id, folder_id, name, len(content), version, "", ""), content)

    def add_version(self, file_id: str, base_version: str, path: Path) -> None:
        matter, row, _content = self.held[file_id]
        if row.version != base_version:
            raise PortFailed("changed")
        self.uploads += 1
        self.put(matter, file_id, row.folder_id, row.name, path.read_bytes(), row.version + "+")

    def read_back(self, file_id: str) -> ReadBack:
        self._maybe("read_back")
        if file_id not in self.held:
            raise PortFailed("no_such_file")
        _matter, row, content = self.held[file_id]
        return ReadBack(sha256(content).hexdigest(), len(content), row.folder_id)

    def where(self) -> list[tuple[str, str, str]]:
        """Every file that has bytes: its matter, its folder's path and its name."""
        paths = {f.folder_id: f.path for folders in self.tree.values() for f in folders}
        return [(on, paths.get(row.folder_id, ""), row.name) for on, row, content in self.held.values() if content]


@dataclass
class FakeMail:
    clock: FakeClock
    messages: list[Message] = field(default_factory=list)
    sent: list[Reply] = field(default_factory=list)
    turns: list[str] = field(default_factory=list)
    headers_of: dict[str, dict[str, str]] = field(default_factory=dict)
    fail: BaseException | None = None  # raised by the next sends, after the message went or before it
    fail_after: bool = False
    turn_fails: bool = False

    def incoming(self, conversation_id: str | None = None) -> list[Message]:
        return [m for m in self.messages if conversation_id in (None, m.conversation_id)]

    def headers(self, message_id: str) -> dict[str, str]:
        return self.headers_of.get(message_id, {})

    def attachment(self, message_id: str, attachment_id: str, dest: str) -> dict[str, Any]:
        return {"ok": False}

    def send(self, reply: Reply) -> str:
        if self.fail and not self.fail_after:
            raise self.fail
        to = next(m for m in self.messages if m.message_id == reply.in_reply_to)
        self.sent.append(reply)
        self.arrive(f"sent-{len(self.sent)}", reply.text, conversation=to.conversation_id, sender="desk@seat.example")
        if self.fail:
            raise self.fail
        return f"sent-{len(self.sent)}"

    def sent_lookup(self, request_id: str) -> str | None:
        return next((f"sent-{n}" for n, r in enumerate(self.sent, 1) if r.request_id == request_id), None)

    def start_operator_turn(self, email: Message) -> None:
        if self.turn_fails:
            raise PortFailed("not_reached")
        self.turns.append(email.message_id)

    def arrive(
        self, message_id: str, text: str, *, conversation: str = "c-1", sender: str = PAT, **more: Any
    ) -> Message:
        at = datetime.fromtimestamp(self.clock.now(), timezone.utc).isoformat().replace("+00:00", "Z")
        said = {"internet_message_id": f"<{message_id}@x>", "subject": "Blue ledger", **more}
        ours = sender == "desk@seat.example"
        m = Message(
            message_id=message_id,
            conversation_id=conversation,
            sender=sender,
            received_at=at,
            text=text,
            ours=ours,
            **said,
        )
        self.messages.append(m)
        return m


@dataclass
class FakeReader:
    """Intake's reader. ``says`` is its next answers; None is never answering."""

    says: list[dict[str, Any] | None] = field(default_factory=list)
    asked: list[str] = field(default_factory=list)
    running: dict[str, Answered | None] = field(default_factory=dict)

    def start(self, ask: Ask) -> str:
        self.asked.append(ask.ask_id)
        said = self.says.pop(0) if self.says else {"asks": "work", "act": "", "joins": 0, "relation": "different"}
        handle = f"h-{len(self.asked)}"
        self.running[handle] = Answered(ask.ask_id, "answered", [said], 0.0) if said else None
        return handle

    def result(self, handle: str) -> Answered | None:
        if handle not in self.running:
            raise ValueError("no such handle")
        return self.running[handle]


@dataclass
class FakeChecks:
    """The seat's own safeguards: "" lets it go on; an error is the seat not able to say."""

    lists: str | BaseException = ""
    offers: str | BaseException = ""
    listed: list[str] = field(default_factory=list)
    offered: list[Work] = field(default_factory=list)

    def listing(self, message_id: str, sender: str) -> str:
        self.listed.append(message_id)
        return _say(self.lists)

    def offering(self, work: Work) -> str:
        self.offered.append(work)
        return _say(self.offers)


def _say(what: str | BaseException) -> str:
    if isinstance(what, BaseException):
        raise what
    return what


def said(asks: str, joins: int = 0, relation: str = "different", act: str = "") -> dict[str, Any]:
    return {"asks": asks, "act": act, "joins": joins, "relation": relation}


FIRM = Firm(
    roster=("@firm.example",),
    admins=(),
    smd_domains=(),
    acts=(),
    kept=(Kind("lamp-count", "counts the lamps"),),
    read_usd=0.03,
    model_key="first",
)
READING = Reading(
    firm=FIRM,
    checks=FakeChecks(),
    is_automatic=lambda _m, headers: bool(headers and "auto-submitted" in headers),
    authenticated=lambda _m, _headers: True,
    split=lambda text: (text, ""),
    is_forward=lambda _m: False,
    answers_operator=lambda _m: False,
    request_usd=1.0,
)


class World:
    def __init__(self, home: Path) -> None:
        self.home, self.store = home, home / "records.db"
        self.clock, self.reader, self.checks = FakeClock(), FakeReader(), FakeChecks()
        self.mail = FakeMail(self.clock)
        self.practice = FakePractice(
            {
                MATTER: [Folder("f-1", "Outgoing", "", "Outgoing"), Folder("f-2", "Notes", "f-1", "Outgoing/Notes")],
                OTHER: [Folder("g-1", "Outgoing", "", "Outgoing")],
            }
        )
        self.control = self._control()

    def _control(self) -> Coordinator:
        ports = Ports(cast(PracticeSystem, self.practice), self.mail, self.reader, self.clock)
        return Coordinator(self.store, self.home / "spool", ports, replace(READING, checks=self.checks))

    def restart(self) -> None:
        """The seat came back: nothing is left but what was written down."""
        self.control.close()
        self.reader.running.clear()
        self.practice.fail.clear()
        self.mail.fail = None
        self.control = self._control()

    def email(self, message_id: str, text: str = "Please draft the blue ledger letter.", **more: Any) -> str:
        """An email arrives and is listed; the record it is on."""
        got = self.control.listed(self.mail.arrive(message_id, text, **more))
        assert got["ok"], got
        return got["request_id"]

    def wait(self, seconds: float, step: float = 100.0, beat: tuple[str, str] | None = None) -> None:
        """Time passes with the seat up; with ``beat``, the workspace keeps saying it is alive."""
        while seconds > 0:
            self.clock.advance(min(step, seconds))
            seconds -= step
            self.control.sync(*beat) if beat else self.control.advance()

    def take(self, request_id: str, taker: str = "worker-1") -> dict[str, Any]:
        offered = next(o for o in self.control.offers()["offers"] if o["request_id"] == request_id)
        got = self.control.take(request_id, offered["pass_n"], taker)
        assert got["ok"], got
        return got

    def give(self, taken: dict[str, Any], content: bytes | None = b"a letter", **over: Any) -> dict[str, Any]:
        """The workspace brings the work back: one file, unless told otherwise."""
        manifest: dict[str, Any] = {
            "mail_seq_seen": taken["mail_seq"],
            "verdicts": {e["graph_id"]: "answered" for e in taken["emails"]},
            "reply_text": "The letter is in Outgoing/Notes.",
            "matter_id": MATTER,
            "items": [] if content is None else [self.item(taken, content)],
        }
        return self.control.result(taken["request_id"], taken["token"], manifest | over)

    def item(self, taken: dict[str, Any], content: bytes, name: str = "letter.txt", **where: Any) -> dict[str, Any]:
        sha = sha256(content).hexdigest()
        assert self.control.blob(taken["request_id"], taken["token"], sha, io.BytesIO(content))["ok"]
        return {"name": name, "sha256": sha, "bytes": len(content), **(where or {"folder": {"path": "Outgoing/Notes"}})}

    def state(self, request_id: str) -> str:
        return next(r.state for r in read.requests(self.store) if r.id == request_id)

    def why(self, request_id: str) -> str | None:
        end = read.closed(self.store, request_id)
        return end.why if end else None

    def flags(self, request_id: str) -> tuple[str, ...]:
        return next(r.flags for r in read.requests(self.store) if r.id == request_id)
