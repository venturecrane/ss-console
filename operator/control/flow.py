"""From "the lead says it is done" to "ready to file" (docs/plans/job-runner/control/checklist-supervisor.md section 4,
its addendum, and decisions.md, which wins).

:func:`run` never blocks. It is called on every tick with the lead's attempt (one READY of the lead's is one attempt)
and files and sends nothing itself.

    ready       every property holds or is said not to be verified, and the Supervisor found nothing wrong in these
                exact bytes; ``ready.json`` is written, the only thing the gate reads (state.may_file)
    send_back   the lead can fix it; ``findings`` says what, each with its id, the words and where they are
    hold        the lead cannot, or has had its rounds; ``code`` says why, for SMD
    waiting     a reader is at work, or could not be had yet

The same attempt on the same bytes gets the same ending again, before anything is cleared. While it waits it is run
from the top; what was already answered is kept, so that costs nothing.

HOW EACH ROAD ENDS. A finding made on three attempts holds. Bytes that come back unchanged end what they were sent
back for at once, unless the lead answered it. A request is sent back four times at most. A reader at work ends at its
own wall; a step that cannot be done (no reader, or any fault of the control itself) is tried again each tick and
holds after ``UNAVAILABLE_S`` with nothing new answered. Each step has its own mark, and only its own work clears it.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol

from control import asking as ask
from control import checklist as cl
from control import checklist_run as cr
from control.ports import Answered, Ask, Ports
from control.state import Outcome, State

# -- every bound and every ending, in one place ---------------------------------------------------------------

READY, SEND_BACK, HOLD, WAITING = "ready", "send_back", "hold", "waiting"

#: How long a step may go with nothing new answered, from its first failure on this work; then a hold.
UNAVAILABLE_S = 40 * 60.0
#: How often one request goes back to the lead, whatever for; new mail in the thread is not such a time.
SEND_BACKS = 4
#: Set where they are used: the attempts one finding has (checklist_run.HOLD_ON_ROUND), the times a void answer is
#: asked again (asking.ASK_AGAIN) and how long past its wall a silent ask is waited for (asking.GRACE_S).

#: Hold codes. Besides these: checklist_run.PROPERTY_NOT_MET, and the id of the property that holds.
SEND_BACKS_SPENT = "send_backs_spent"
SUPERVISOR_NOT_ACCEPTED = "supervisor_not_accepted"
SUPERVISOR_UNFINISHED = "supervisor_unfinished"

#: The property of a Supervisor finding no property covers.
OPEN = "open"
#: What a Supervisor finding is: wrong, shown by words code found at their place; or a judgment, which stops nothing.
WRONG, JUDGMENT = "W", "B"

_CHECKLIST, _SUPERVISOR = "checklist", "supervisor"


@dataclass(frozen=True)
class Limits:
    """Authored per workspace; none has a default. The money is per request, over all its rounds."""

    checklist_usd: float
    supervisor_usd: float
    second_model: str  # the model key a reading is confirmed on


@dataclass(frozen=True)
class Ending:
    ending: str
    code: str = ""
    findings: list[dict[str, Any]] = field(default_factory=list)
    why: str = ""


class Supervisor(Protocol):
    """control/supervisor.py. Both give the same for the same work, every time they are called."""

    def ask(self, ctx: cr.Ctx, done: cr.Checked, earlier: list[list[dict[str, Any]]]) -> Ask:
        """Lay out what it reads and make the one ask. ``earlier``: what it found wrong, read by read."""
        ...

    def findings(self, ctx: cr.Ctx, got: Answered, earlier: list[list[dict[str, Any]]]) -> list[dict[str, Any]] | None:
        """Its findings, or None when the answer is void. Each has ``id`` (the same finding keeps it from read to
        read), ``mark`` (:data:`WRONG` only when code found its words), ``property`` (an id or :data:`OPEN`) and
        ``quote``. Whether it accepts is not its to say: it does when none is wrong."""
        ...


def _allowed(ask: Ask) -> float:
    return ask.limit.usd


@dataclass(frozen=True)
class Parts:
    """What later builders write, looked up by name; a test hands in its own."""

    listed: cl.Checklist
    plants: cr.Plants | None = None
    rebuttals: cr.Rebuttals | None = None
    supervisor: Supervisor | None = None
    #: What one read usually costs; until it is written, all it is allowed.
    typical: Callable[[Ask], float] = _allowed

    @classmethod
    def own(cls) -> Parts:
        parts = cls(cl.load(), *map(_module, ("plants_gate", "rebuttals", "supervisor")))
        pricing = _module("pricing")
        return replace(parts, typical=pricing.typical) if pricing else parts


def _module(name: str) -> Any:
    """The module, which is itself the part; None while it is not written."""
    full = f"control.{name}"
    try:
        return importlib.import_module(full)
    except ModuleNotFoundError as err:
        if err.name == full:
            return None
        raise


@dataclass
class _Flow:
    ctx: cr.Ctx
    attempt: str
    parts: Parts
    limits: Limits
    allow_unbuilt: bool
    reply_only: bool
    state: State
    step: str = _CHECKLIST
    outcomes: list[Outcome] = field(default_factory=list)

    # -- endings --

    def end(self, ending: str, code: str = "", findings: list[dict[str, Any]] | None = None, why: str = "") -> Ending:
        got = Ending(ending, code, findings or [], why)
        self.state.write_outcome({
            "sha256": sorted(f.sha256 for f in self.ctx.files), "reply_sha256": self.ctx.reply_sha256,
            "checklist_version": self.parts.listed.version, "ending": ending, "code": code, "why": why,
        }, self.outcomes)  # fmt: skip
        self.state.keep_ending({
            "attempt": self.attempt, "work": self.ctx.work, "bytes": self.ctx.bytes,
            "ending": ending, "code": code, "findings": got.findings, "why": why,
        })  # fmt: skip
        return got

    def back(self, findings: list[dict[str, Any]]) -> Ending:
        """To the lead, while the request has a send-back left."""
        if not any(f["counted"] for f in findings):
            self.state.forget_sent()  # the thread moved: what may change now is anything
            return self.end(SEND_BACK, findings=findings)
        if self.state.send_backs(self.attempt) > SEND_BACKS:
            return self.end(HOLD, SEND_BACKS_SPENT, findings)
        self.state.keep_sent(((f.name, f.path) for f in self.ctx.files if f.sha256), findings)
        return self.end(SEND_BACK, findings=findings)

    def unavailable(self, why: str) -> Ending:
        now = self.ctx.ports.clock.now()
        if now - self.state.waiting(self.step, self.ctx.work, now, why) < UNAVAILABLE_S:
            return self.end(WAITING, why=why)
        if self.step == _SUPERVISOR:
            return self.end(HOLD, SUPERVISOR_UNFINISHED, why=why)
        held = cr.reading_failed(self.parts.listed, ask.UNFINISHED)
        self.outcomes.append(held)
        return self.end(HOLD, held.property, why=why)

    # -- the road --

    def unchanged(self, last: dict[str, Any]) -> Ending | None:
        """The end of what was sent back and came back in the same bytes, with no answer from the lead."""
        if last.get("ending") != SEND_BACK or last["bytes"] != self.ctx.bytes:
            return None
        stands = [f for f in last["findings"] if f["counted"] and f["id"] not in self.ctx.kept]
        if not stands:
            return None
        self.outcomes = [Outcome(f["property"], f["item"], HOLD, f["by"], f["round"] + 1, f["quote"]) for f in stands]
        return self.end(HOLD, cr.PROPERTY_NOT_MET, stands, "unchanged")

    def go(self) -> Ending:
        done = cr.Run(
            self.parts.listed, self.asking(), self.state, self.attempt, self.limits.checklist_usd,
            self.limits.second_model, self.parts.plants, self.parts.rebuttals, self.allow_unbuilt, self.reply_only,
        )(self.ctx)  # fmt: skip
        self.outcomes = done.outcomes
        if done.ending == cl.HOLD:
            return self.end(HOLD, done.code, done.findings)
        if done.ending:
            return self.back(done.findings)
        self.state.done(_CHECKLIST)
        self.step = _SUPERVISOR
        return self.supervise(done)

    def asking(self) -> ask.Asking:
        ports = self.ctx.ports
        return ask.Asking(ports.reasoner, ports.clock, self.state, self.step, self.parts.typical)

    def supervise(self, done: cr.Checked) -> Ending:
        unbuilt = any(n.code == cr.NOT_BUILT for n in done.not_verified)
        who = self.parts.supervisor
        if who is None:
            if not self.allow_unbuilt:
                raise cr.Fault("not_built:supervisor")
            return self.ready(False, cr.NOT_BUILT)
        earlier = self.state.noes()
        put, asking = who.ask(self.ctx, done, earlier), self.asking()
        if self.state.spent(self.step) + asking.price([put]) > self.limits.supervisor_usd:
            return self.end(HOLD, SUPERVISOR_UNFINISHED, why=cr.OVER_SPEND)

        def valid(_: Ask, got: Answered) -> bool:
            return who.findings(self.ctx, got, earlier) is not None

        try:
            answers = asking.read([put], valid)[put.ask_id]
        except ask.Stop as stop:
            return self.end(HOLD, SUPERVISOR_UNFINISHED, why=stop.problem)
        found = who.findings(self.ctx, Answered(put.ask_id, "answered", answers, 0.0), earlier)
        if found is None:
            raise cr.Fault("findings_changed")
        self.state.done(_SUPERVISOR)
        wrong = [f for f in found if f["mark"] == WRONG]
        self.outcomes += [Outcome(f["property"], "", "judgment", _SUPERVISOR) for f in found if f["mark"] != WRONG]
        return self.refused(wrong, len(earlier) + 1) if wrong else self.ready(not unbuilt, put.ask_id)

    def refused(self, wrong: list[dict[str, Any]], read: int) -> Ending:
        """Back to the lead, or held when one of these was sent back twice and is still there."""
        findings, held = [], False
        for f in wrong:
            key = f"{_SUPERVISOR}:{f['id']}"
            nth = self.state.failed(key, self.attempt)
            held = held or nth >= cr.HOLD_ON_ROUND
            outcome = HOLD if nth >= cr.HOLD_ON_ROUND else SEND_BACK
            self.outcomes.append(Outcome(f["property"], "", outcome, _SUPERVISOR, nth, f["quote"]))
            findings.append({**f, "id": key, "item": "", "round": nth, "counted": True, "by": _SUPERVISOR})
        ending = self.end(HOLD, SUPERVISOR_NOT_ACCEPTED, findings) if held else self.back(findings)
        self.state.keep_no(self.ctx.work, wrong)
        return ending

    def ready(self, ok: bool, verdict: str) -> Ending:
        """Only for the bytes that were read: the work is looked at once more before it is called ready."""
        if cr.load_work(self.ctx.row_home, self.ctx.ports, self.ctx.row).work != self.ctx.work:
            return self.end(WAITING, why="work_changed")
        shas = [f.sha256 for f in self.ctx.files]
        if not all(shas):
            raise cr.Fault("file_unreadable")
        self.state.write_ready(
            ok=ok, shas=shas, reply=self.ctx.reply_sha256, checklist=self.parts.listed.sha256, verdict=verdict
        )
        self.state.forget_sent()
        return self.end(READY)


def run(
    row_home: Path,
    ports: Ports,
    limits: Limits,
    *,
    attempt: str,
    row: Mapping[str, Any] | None = None,
    reply_only: bool = False,
    parts: Parts | None = None,
    allow_unbuilt: bool = False,
) -> Ending:
    """One tick of one ``attempt``: any name that is new each time the lead says it is done.

    ``reply_only``: a new reply for files already filed; only the rows about a reply are checked, and the Supervisor
    reads it. ``allow_unbuilt`` lets a row with no callable yet pass as not verified, for a rehearsal of what is
    built; such work's ``ready.json`` says ``ok: false``, so the gate never opens for it."""
    state = State(row_home)
    ctx = cr.load_work(Path(row_home), ports, row or {})
    last = state.ending()
    same = (last.get("attempt"), last.get("work")) == (attempt, ctx.work)
    if same and last["ending"] != WAITING:
        return Ending(last["ending"], last["code"], last["findings"], last["why"])
    state.clear_ready()
    if state.sent.is_dir():
        ctx = replace(ctx, sent=state.sent, sent_back=tuple(state.sent_back()))
    flow = _Flow(ctx, attempt, parts or Parts.own(), limits, allow_unbuilt, reply_only, state)
    if last and last.get("attempt") != attempt and (ended := flow.unchanged(last)):
        return ended
    try:
        return flow.go()
    except ask.NotYet as wait:
        return flow.unavailable(wait.why) if wait.failed else flow.end(WAITING, why=wait.why)
    except cr.Fault as fault:
        return flow.unavailable(str(fault))
    except Exception as err:  # noqa: BLE001 - any fault in a part must end as a bounded wait, never a lost request
        return flow.unavailable(f"fault:{type(err).__name__}")  # the type only: a message may carry client text


__all__ = [
    "HOLD",
    "JUDGMENT",
    "OPEN",
    "READY",
    "SEND_BACK",
    "SEND_BACKS_SPENT",
    "SUPERVISOR_NOT_ACCEPTED",
    "SUPERVISOR_UNFINISHED",
    "WAITING",
    "WRONG",
    "Ending",
    "Limits",
    "Parts",
    "Supervisor",
    "run",
]
