"""A seat for the live control's tests: the real broker's verbs on a scratch database and an invented mailbox, the real
Coordinator and the real loop, with the practice system and the reader of tests/world.py. Every name is made up.
"""

from __future__ import annotations

import io
import json
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest

from control import live
from control.coordinator import read
from control.live import driver_loop, seat, switch
from control.live.listed import listed
from control.live.mail import LiveMail
from control.ports import Folder, PortFailed
from control.tests.world import MATTER, READING, FakeChecks, FakePractice, FakeReader, Killed
from workspace_broker import control_verbs
from workspace_broker.tests.test_reply_binding import ADMIN, AGENT_UID, GRAPH_ID, IMID, FakeMailbox, _broker

#: The overlay's modules, which stand on the path in the seat's own Python.
OVERLAY = Path(__file__).resolve().parents[2] / "hermes-smd-overlay"
if str(OVERLAY) not in sys.path:
    sys.path.append(str(OVERLAY))

READER = {"model": "a-model", "usd_per_read": 0.03}


def author(at: Path, ceiling: str | None) -> None:
    said = {} if ceiling is None else {switch.KEY: ceiling, switch.READER_KEY: READER, switch.REQUEST_KEY: 5.0}
    (at / switch.AUTHORED).write_text(json.dumps({"lanes": {}, **said}))


def go(at: Path, value: str, stamp: str = "2026-01-02T00:00:00Z") -> None:
    path = at / switch.RUNTIME
    events = json.loads(path.read_text())["events"] if path.is_file() else []
    path.write_text(json.dumps({"events": [*events, {"event": switch.EVENT, "value": value, "at": stamp}]}))


@dataclass
class Practice(FakePractice):
    def close(self) -> None: ...


@dataclass
class Woken:
    """The process that gives the Operator an email again."""

    exits: list[int] = field(default_factory=list)
    emails: list[str] = field(default_factory=list)

    def __call__(self, graph_id: str) -> Any:
        self.emails.append(graph_id)
        code = self.exits.pop(0) if self.exits else 0
        return type("P", (), {"poll": lambda _self: code})()


class LiveWorld:
    mailbox: type[FakeMailbox] = FakeMailbox

    def __init__(self, home: Path, monkeypatch: pytest.MonkeyPatch, email: str = "Please draft it.") -> None:
        self.home, self.jobs, self.skew = home / "control", home / "jobs", 0.0
        self.jobs.mkdir()
        monkeypatch.setenv(live.HOME_ENV, str(self.home))
        monkeypatch.setenv(switch.DIR_ENV, str(self.jobs))
        monkeypatch.setattr(control_verbs, "_now", self.now)
        monkeypatch.setattr(seat.SystemClock, "now", lambda _self: self.now())
        self.box = self.mailbox(
            subject="A request", body={"contentType": "text", "content": email}, attachments=[],
            internetMessageHeaders=[], toRecipients=[],
        )  # fmt: skip
        self.broker = _broker(home, self.box)
        self.practice = Practice({MATTER: [Folder("f-1", "Outgoing", "", "Outgoing")]})
        self.reader, self.checks, self.woken = FakeReader(), FakeChecks(), Woken()
        self.releasing = False
        #: The seat goes down before (False) or after (True) the nth call of a verb.
        self.down: tuple[str, int, bool] | None = None
        self.calls: dict[str, int] = {}
        self.loop = self._loop()

    def now(self) -> float:
        return time.time() + self.skew

    def ask(self, verb: str, **said: Any) -> dict[str, Any]:
        n = self.calls[verb] = self.calls.get(verb, 0) + 1
        if self.down == (verb, n, False):
            raise Killed
        try:
            asked = json.loads(json.dumps({"action": f"control_{verb}", **said}))
            got = self.broker.handle(asked, peer_pid=7, peer_uid=AGENT_UID if verb == "listed" else 0)
        except Exception as exc:  # noqa: BLE001 - as the socket answers it
            raise PortFailed(f"broker_{type(exc).__name__}") from None
        if self.down == (verb, n, True):
            raise Killed
        return json.loads(json.dumps(got))

    def _open(self, reasoner: Any, _by: Any) -> seat.Seat:
        reading = replace(READING, checks=self.checks)
        practice: Any = self.practice
        return seat.Seat(self.home, LiveMail(self.ask), practice, reading, reasoner or seat.ReadsNothing())

    def _loop(self) -> driver_loop.Loop:
        rewakes = driver_loop.Rewakes(self.woken, self.now)
        return driver_loop.Loop(
            self._open, lambda _h, _b: self.reader, lambda s: s.mail.ask, lambda: self.releasing, rewakes, self.now
        )

    def restart(self) -> None:
        """The seat came back: nothing is left but what was written down."""
        self.down, self.loop = None, self._loop()
        self.practice.fail.clear()
        self.reader.running.clear()

    def poll(self, graph_id: str = GRAPH_ID) -> str:
        """The mailbox poller asks what to do with the email."""
        refs = {"internet_message_id": IMID}
        return listed({"message_id": graph_id, "thread_ref": "CONV-1", "provider_refs": refs}, self.ask)

    def rounds(self, n: int = 3, seconds: float = 15.0) -> None:
        for _ in range(n):
            self.loop.round()
            self.skew += seconds

    def with_control(self, act: Callable[[Any], Any]) -> Any:
        """A command of the workspace's."""
        control = self._open(None, None).coordinator()
        try:
            return act(control)
        finally:
            control.close()

    def request(self) -> read.RequestView:
        [r] = read.requests(live.store(self.home))
        return r

    def why(self) -> str | None:
        end = read.closed(live.store(self.home), self.request().id)
        return end.why if end else None

    def work(self, content: bytes = b"a letter") -> None:
        """The workspace takes the one request and brings it back."""

        def act(control: Any) -> None:
            [offer] = control.offers()["offers"]
            taken = control.take(offer["request_id"], offer["pass_n"], "worker-1")
            sha = sha256(content).hexdigest()
            assert control.blob(taken["request_id"], taken["token"], sha, io.BytesIO(content))["ok"]
            item = {"name": "letter.txt", "sha256": sha, "bytes": len(content), "folder": {"path": "Outgoing"}}
            manifest = {
                "mail_seq_seen": taken["mail_seq"],
                "verdicts": {e["graph_id"]: "answered" for e in taken["emails"]},
                "reply_text": "The letter is in Outgoing.",
                "matter_id": MATTER,
                "items": [item],
            }
            assert (got := control.result(taken["request_id"], taken["token"], manifest))["ok"], got

        self.with_control(act)

    def turn_on(self) -> None:
        author(self.jobs, "on")
        go(self.jobs, "on")


__all__ = ["ADMIN", "GRAPH_ID", "IMID", "READER", "LiveWorld", "Practice", "Woken", "author", "go"]
