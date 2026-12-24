"""An invented workspace beside the invented firm of world.py: the real Coordinator on a scratch store, the real tick,
flow and Library laying, a Lead that does what the test wrote for it and a check run to its end when it is started.
What is outside the tick (the Lead's runs, the firm's Profile) outlives a tick that dies."""

from __future__ import annotations

import io
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from typing import Any, cast

from control import checklist as cl
from control import supervisor_inputs as si
from control.corrections import ADDED, Added, Entry, Line, decide
from control.ports import Limit, Ports, PracticeSystem
from control.reasoners.scripted import Saved, Scripted
from control.supervisor_memory import ProposedLine
from control.tests import parts as pt
from control.tests.world import MATTER, PAT, REN, FakePractice, Killed, World
from control.workspace import acts, check
from control.workspace.home import Pass
from control.workspace.runs import Ended
from control.workspace.seat import NOT_REACHED, Answer, Seat
from control.workspace.tick import Tick
from control.workspace.wiring import Setup
from workrunner.standins.clock import ManualClock

KIND = "lamp-count"
NONE_TIME = datetime(2031, 1, 5, tzinfo=timezone.utc)

#: What the Lead does in one run: given its folder and the words it was told, its answer, or None for none.
Does = Callable[[Path, str], dict[str, Any] | None]

#: The shipped rows on what is done to a matter's own files, before and after.
ACTS = [r for r in cl.load().properties if r.list == cl.ACT and r.check == cl.CODE]


class Practice(FakePractice):
    """With a Library: one finished example of every kind."""

    def lead_attorney(self, matter_id: str, request: str, **_more: str) -> dict[str, Any]:
        self._maybe("lead_attorney")
        if _more.get("signer") == "Nobody":
            return {"ok": True, "whose": {"hold": "no_such_signer"}}
        return {"ok": True, "whose": {"key": "pat", "name": "Pat Quill"}}

    def library(self, kind: str, base_dir: str, examples_dir: str, whose: Any = None, **_more: Any) -> dict[str, Any]:
        self._maybe("library")
        (Path(examples_dir) / "one.docx").write_bytes(b"an example")
        return {"ok": True, "files": []}

    def voice(self, kind: str, whose: Any, dest: str) -> dict[str, Any]:
        return {"ok": True}


@dataclass
class FakeProfile:
    lines: list[Line] = field(default_factory=list)
    added: dict[str, Entry] = field(default_factory=dict)
    withdrawn: list[str] = field(default_factory=list)
    proposed: list[ProposedLine] = field(default_factory=list)
    fail: bool = False

    def add(self, entry: Entry) -> Added:
        if self.fail:
            raise RuntimeError("words of a client")
        self.added[entry.id] = entry
        return Added(ADDED, entry.id)

    def withdraw(self, entry_id: str, by: str, quote: str) -> Added:
        self.withdrawn.append(entry_id)
        return Added(ADDED, entry_id)

    def served(self, person: str, kind: str | None, matter: str | None = None) -> Sequence[Line]:
        return [ln for ln in self.lines if kind]

    def propose(self, line: ProposedLine) -> None:
        self.proposed.append(line)


class Fuse:
    """Kills the tick at the nth thing it does."""

    def __init__(self) -> None:
        self.left: int | None = None
        self.passed = 0

    def __call__(self) -> None:
        self.passed += 1
        if self.left is not None:
            self.left -= 1
            if self.left < 0:
                self.left = None
                raise Killed


@dataclass
class FakeLead:
    fuse: Fuse
    does: list[Does]
    root: Path
    told: list[str] = field(default_factory=list)
    sessions: set[str] = field(default_factory=set)
    given: list[float] = field(default_factory=list)
    over: dict[Path, Ended] = field(default_factory=dict)
    usd: float = 0.0
    each: float = 0.5
    slow: bool = False  # its run is over only when the test says so
    unreached: bool = False

    def start(self, run: Path, words: str, session: str, usd: float, wall_s: float) -> None:
        self.fuse()
        self.over.pop(run, None)
        if self.unreached:
            self.over[run] = Ended(self.usd, lost=True)
            return
        self.told.append(words)
        self.sessions.add(session)
        self.given.append(usd)
        self.usd += self.each
        got = self.does.pop(0)(self.root / "homes" / run.parent.name, words) if self.does else None
        if got is not None:
            (self.root / "homes" / run.parent.name / "answer.json").write_text(json.dumps(got), encoding="utf-8")
        self.over[run] = Ended(self.usd)
        self.fuse()

    def ended(self, run: Path) -> Ended | None:
        return None if self.slow else self.over.get(run, Ended(self.usd, lost=True))


@dataclass
class FakeChecks:
    """The check's own program, run to its end where it is started."""

    fuse: Fuse
    of: Workspace
    over: set[Path] = field(default_factory=set)
    dies: bool = False
    started: int = 0

    def start(self, run: Path, home: Path, attempt: str, wall_s: float) -> None:
        self.fuse()
        self.started += 1
        self.over.add(run)
        if not self.dies:
            check.run(self.of.setup, home, attempt)
        self.fuse()

    def ended(self, run: Path) -> Ended | None:
        return Ended()


class Workspace:
    def __init__(self, tmp: Path, *does: Does, answers: tuple[Saved, ...] = (), lines: Sequence[Line] = ()) -> None:
        self.firm = World(tmp)
        practice = Practice(self.firm.practice.tree)
        self.firm.practice = practice
        self.firm.restart()
        self.root, self.fuse, self.up = tmp / "workspace", Fuse(), True
        self.lead = FakeLead(self.fuse, list(does), self.root)
        self.profile = FakeProfile(list(lines))
        self.checks = FakeChecks(self.fuse, self)
        self.reads = Scripted(answers or (pt.verdict(1),), ManualClock(tmp / "reads.db"))
        self.calls: list[str] = []
        self.said: list[str] = []
        self.setup = self._setup()

    def call(self, verb: str, args: dict[str, Any], body: Path | None = None) -> Answer:
        """Over the wire and back: nothing but JSON and bytes crosses, and it may be cut before or after."""
        self.fuse()
        self.calls.append(verb)
        if not self.up:
            return {"ok": False, "error": NOT_REACHED}
        sent = json.loads(json.dumps(args)) | ({"source": io.BytesIO(body.read_bytes())} if body else {})
        got = json.loads(json.dumps(getattr(self.firm.control, verb)(**sent)))
        self.fuse()
        return got

    def _setup(self) -> Setup:
        firm, none = self.firm, cast(Any, None)
        parts = pt.flow.Parts(
            pt.listed(pt.prop("ink", "grey_ink"), *ACTS),
            pt.Plants(0),
            pt.Rebuttals(),
            pt.Supervisor("Dates are in full"),
        )
        seat = Seat(self.call)
        return Setup(
            root=self.root, machine="desk-1", seat=seat, act=partial(acts.do, seat),
            ports=Ports(cast(PracticeSystem, firm.practice), firm.mail, none, firm.clock),
            reasoner=lambda _home: self.reads, leads=self.lead, checks=self.checks, profile=self.profile,
            people=decide.People((decide.Person("pat", (PAT,)), decide.Person("ren", (REN,), attorney=False))),
            kinds=(KIND,), pack="law_ca", lead_usd=10.0, limits=pt.LIMITS,
            checker={"model_key": "first", "read_usd": 0.1, "wall_s": 60}, supervisor=Limit(1.0, 60, 1),
            supervisor_model="third", memory=self.root / "memory", eyes=lambda _: si.Eyes(lambda _p, _n: {}, lambda _p: None),
            is_forward=lambda _m: False, given=parts,
        )  # fmt: skip

    def tick(self, times: int = 1, seconds: float = 60.0) -> None:
        for _ in range(times):
            Tick(self.setup, self.said.append)()
            self.firm.control.advance()
            self.firm.clock.advance(seconds)

    def at(self, request_id: str) -> Pass:
        return Pass(self.root, request_id)


# -- what the Lead may do --------------------------------------------------------------------------------------


def lay(**over: Any) -> Does:
    return lambda _home, _words: {"say": "lay", "matter_id": MATTER, "kinds": [KIND], "signer": "Pat Quill", **over}


def ready(text: str = "blue", *emails: str, **over: Any) -> Does:
    """One letter filed and a reply."""

    def does(home: Path, _words: str) -> dict[str, Any]:
        (home / "letter.txt").write_text(text, encoding="utf-8")
        filed = {
            "path": "letter.txt", "name": "letter.txt", "folder": {"path": "Outgoing/Notes"},
            "started_from": f"library/{KIND}/examples/one.docx",
        }  # fmt: skip
        verdicts = dict.fromkeys(emails or ("m-1",), "answered")
        return {"say": "ready", "emails": verdicts, "reply": "The letter is in Notes.", "files": [filed], **over}

    return does
