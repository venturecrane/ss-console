"""From "the lead says it is done" to "ready to file" (docs/plans/job-runner/control/checklist-supervisor.md section 4,
its addendum, and decisions.md, which wins).

:func:`run` never blocks. It is called on every tick with the lead's attempt (one READY of the lead's is one attempt)
and files and sends nothing itself.

    ready       every property holds or is said not to be verified, and the Supervisor found nothing wrong in these
                exact bytes; ``ready.json`` is written, the only thing the gate reads (state.may_file)
    send_back   the lead can fix it; ``findings`` says what, each with its id, the words and where they are
    hold        the lead cannot, or has had its rounds; ``code`` says why, for SMD
    waiting     a reader is at work, or could not be had yet

:func:`after_act` is called by the finish once it has done what the result's ``acts`` say: ``done``, ``hold`` or
``waiting``. It never touches ``ready.json`` or the last ending.

Both are called every tick. :func:`run` first takes another matter's hidden values out of the files (staging.py), so no sha256 is ever taken of bytes that
were not staged; a caller has nothing to remember.

The same attempt on the same bytes gets the same ending again, before anything is cleared. While it waits it is run
from the top; what was already answered is kept, so that costs nothing.

HOW EACH ROAD ENDS. A finding made on three attempts holds. Bytes that come back unchanged end what they were sent
back for at once, unless the lead answered it. A request is sent back four times at most. A reader at work ends at its
own wall; a step that cannot be done (no reader, or any fault of the control itself) is tried again each tick and
holds after ``UNAVAILABLE_S`` with nothing new answered. Each step has its own mark, and only its own work clears it.
A wrong thing the Supervisor first sees in words that did not change goes back once; the next one in those words is
kept as a judgment, since a reader that finds something new in the same words each time would never let work go.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from control import asking as ask
from control import checklist as cl
from control import checklist_run as cr
from control import staging
from control.ports import Answered, Ask, Limit, Ports
from control.state import Outcome, State

if TYPE_CHECKING:  # these import this module, so the flow itself imports them where it uses them
    from control.supervisor_inputs import Eyes
    from control.supervisor_memory import Memory, ProposedLine

# -- every bound and every ending, in one place ---------------------------------------------------------------

READY, SEND_BACK, HOLD, WAITING = "ready", "send_back", "hold", "waiting"
#: How :func:`after_act` ends when every act was read back as done.
DONE = "done"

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

_CHECKLIST, _SUPERVISOR, _ACTED = "checklist", "supervisor", "acted"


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
    #: Of ready work: what the Supervisor saw the signer always do, for the User Profile to take or refuse
    #: (supervisor_memory.ProposedLine, as a dict).
    proposed: list[dict[str, Any]] = field(default_factory=list)


class Supervisor(Protocol):
    """control/supervisor.py. Both give the same for the same work, every time they are called."""

    def ask(self, ctx: cr.Ctx, done: cr.Checked, earlier: list[list[dict[str, Any]]]) -> Ask:
        """Lay out what it reads and make the one ask. ``earlier``: what it found wrong, read by read."""
        ...

    def findings(self, ctx: cr.Ctx, got: Answered, earlier: list[list[dict[str, Any]]]) -> list[dict[str, Any]] | None:
        """Its findings, or None when the answer is void. Each has ``id`` (the same finding keeps it from read to
        read), ``mark`` (:data:`WRONG` only when code found its words), ``property`` (an id or :data:`OPEN`),
        ``quote``, ``cause`` (state.py) and ``late`` (a new one, in words that did not change since its last read).
        Whether it accepts is not its to say: it does when none is wrong."""
        ...

    def remember(self, ctx: cr.Ctx, got: Answered, earlier: list[list[dict[str, Any]]]) -> Sequence[ProposedLine]:
        """Once the work is accepted: writes down what the next read must know, and hands back the lines it
        proposes. Twice for one answer writes once."""
        ...


@dataclass(frozen=True)
class Parts:
    """What reads and judges the work. :meth:`own` makes a workspace's own; a test hands in others."""

    listed: cl.Checklist
    plants: cr.Plants | None = None
    rebuttals: cr.Rebuttals | None = None
    supervisor: Supervisor | None = None
    #: What one read usually costs; without prices, all it is allowed.
    typical: Callable[[Ask], float] = lambda ask: ask.limit.usd

    @classmethod
    def own(
        cls,
        *,
        models: Mapping[str, str],
        limit: Limit,
        model_key: str,
        memory: Memory,
        eyes: Eyes,
        starting: Callable[[cr.Ctx], Path | None],
        lines: Callable[[cr.Ctx], Mapping[str, str]],
    ) -> Parts:
        """The real parts, from what the workspace authors: ``models`` (each model's name by the key the reads name it
        by), and what the Supervisor needs (supervisor.py): the limit and the model of its read, its memory, what
        draws the pages, the paper a work was started from and the profile lines served to it. Raises
        :class:`~control.checklist_run.Fault` for any that is missing: nothing here has a default."""
        from control import plants_gate, pricing, rebuttals, supervisor

        given = {"limit": limit, "model_key": model_key, "memory": memory, "eyes": eyes, "starting": starting, "lines": lines}  # fmt: skip
        if missing := [k for k, v in {"models": models, **given}.items() if v is None or v == "" or v == {}]:
            raise cr.Fault(f"not_set_up:{missing[0]}")
        prices = pricing.by_key(models, pricing.table())
        if model_key not in models or set(models) - set(prices):
            raise cr.Fault("not_priced")
        typical = partial(pricing.typical, prices=prices)
        return cls(cl.load(), plants_gate, rebuttals, supervisor.Supervisor(**given), typical)


@dataclass
class _Flow:
    ctx: cr.Ctx
    attempt: str
    parts: Parts
    limits: Limits
    allow_unbuilt: bool
    reply_only: bool
    read_anyway: bool
    state: State
    step: str = _CHECKLIST
    outcomes: list[Outcome] = field(default_factory=list)
    #: Beside the outcomes in outcome.json (state.py).
    judgment: list[dict[str, Any]] = field(default_factory=list)
    unable_both: tuple[tuple[str, str], ...] = ()

    # -- endings --

    def end(
        self, ending: str, code: str = "", findings: list[dict[str, Any]] | None = None, why: str = "",
        proposed: Sequence[dict[str, Any]] = (),
    ) -> Ending:  # fmt: skip
        got = Ending(ending, code, findings or [], why, list(proposed))
        self.state.write_outcome({
            "sha256": sorted(f.sha256 for f in self.ctx.files), "reply_sha256": self.ctx.reply_sha256,
            "checklist_version": self.parts.listed.version, "ending": ending, "code": code, "why": why,
            "judgment": self.judgment, "unable_both": self.unable_both,
        }, self.outcomes)  # fmt: skip
        self.state.keep_ending({
            "attempt": self.attempt, "work": self.ctx.work, "bytes": self.ctx.bytes,
            "ending": ending, "code": code, "findings": got.findings, "why": why,
            "proposed": got.proposed,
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
        self.outcomes = [
            Outcome(f["property"], f["item"], HOLD, f["by"], f["round"] + 1, f["quote"], f.get("cause", ""))
            for f in stands
        ]
        return self.end(HOLD, cr.PROPERTY_NOT_MET, stands, "unchanged")

    def go(self) -> Ending:
        done = cr.Run(
            self.parts.listed, self.asking(), self.state, self.attempt, self.limits.checklist_usd,
            self.limits.second_model, self.parts.plants, self.parts.rebuttals, self.allow_unbuilt, self.reply_only,
        )(self.ctx)  # fmt: skip
        self.outcomes, self.unable_both = done.outcomes, self.clashes(done)
        if done.ending == cl.HOLD and not self.read_anyway:
            return self.end(HOLD, done.code, done.findings)
        if done.ending and not self.read_anyway:
            return self.back(done.findings)
        self.state.done(_CHECKLIST)
        self.step = _SUPERVISOR
        return self.supervise(done)

    def clashes(self, done: cr.Checked) -> tuple[tuple[str, str], ...]:
        """The pairs of served lines the reader of the lines said cannot both be met (corrections/proof.py)."""
        from control import profile_lines
        from control.items.reasoning_inputs import served

        rows = self.parts.listed.rows(cl.MAIN, cl.REASONING)
        said = [a for r in rows if cl.built(r) is profile_lines.lines for a in done.answers.get(r.id, [])]
        return profile_lines.unable_both(said, served(self.ctx)) if said else ()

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
        put, asking = who.ask(self.ctx, _told(done), earlier), self.asking()
        if self.state.spent(self.step) + asking.price([put]) > self.limits.supervisor_usd:
            return self.end(HOLD, SUPERVISOR_UNFINISHED, why=cr.OVER_SPEND)

        def valid(_: Ask, got: Answered) -> bool:
            return who.findings(self.ctx, got, earlier) is not None

        try:
            answers = asking.read([put], valid)[put.ask_id]
        except ask.Stop as stop:
            return self.end(HOLD, SUPERVISOR_UNFINISHED, why=stop.problem)
        got = Answered(put.ask_id, "answered", answers, 0.0)
        found = who.findings(self.ctx, got, earlier)
        if found is None:
            raise cr.Fault("findings_changed")
        self.state.done(_SUPERVISOR)
        self.judgment = [f for f in found if f["mark"] != WRONG or (f.get("late") and self.late_again(f, earlier))]
        wrong = [f for f in found if f not in self.judgment]
        self.outcomes += [Outcome(f["property"], "", "judgment", _SUPERVISOR) for f in self.judgment]
        if self.read_anyway:
            return self.scored(done, wrong, put.ask_id)
        if wrong:
            return self.refused(wrong, len(earlier) + 1)
        return self.ready(not unbuilt, put.ask_id, lambda: who.remember(self.ctx, got, earlier))

    def late_again(self, f: dict[str, Any], earlier: list[list[dict[str, Any]]]) -> bool:
        """Whether something else first seen late in the same words was sent back before."""
        now = self.words(f, len(earlier))
        return any(e.get("late") and self.words(e, n) == now for n, read in enumerate(earlier) for e in read)

    def words(self, f: dict[str, Any], read: int) -> tuple[str, str]:
        """The file and the whole passage a finding is in, as that read had it (from 0). A passage may move, so its
        place alone says nothing."""
        from control.supervisor_inputs import read_paper

        path = self.state.home / _SUPERVISOR / "reads" / str(read) / Path(str(f.get("paper") or "none")).name
        passage = read_paper(path).get(str(f.get("place")), "") if path.is_file() else ""
        return str(f.get("file")), " ".join((passage or f["quote"]).split())

    def refused(self, wrong: list[dict[str, Any]], read: int) -> Ending:
        """Back to the lead, or held when one of these was sent back twice and is still there."""
        findings, held = [], False
        for f in wrong:
            key = f"{_SUPERVISOR}:{f['id']}"
            nth = self.state.failed(key, self.attempt)
            held = held or nth >= cr.HOLD_ON_ROUND
            outcome = HOLD if nth >= cr.HOLD_ON_ROUND else SEND_BACK
            self.outcomes.append(Outcome(f["property"], "", outcome, _SUPERVISOR, nth, f["quote"], f.get("cause", "")))
            findings.append({**f, "id": key, "item": "", "round": nth, "counted": True, "by": _SUPERVISOR})
        ending = self.end(HOLD, SUPERVISOR_NOT_ACCEPTED, findings) if held else self.back(findings)
        self.state.keep_no(self.ctx.work, wrong)
        return ending

    def scored(self, done: cr.Checked, wrong: list[dict[str, Any]], verdict: str) -> Ending:
        """Both readers' findings on the same bytes, for the Proof Bench: never to file, and no round of anything."""
        for f in wrong:
            self.outcomes.append(Outcome(f["property"], "", SEND_BACK, _SUPERVISOR, 1, f["quote"], f.get("cause", "")))
        self.write_ready(False, verdict)
        ending = done.ending or (SEND_BACK if wrong else READY)
        return self.end(ending, done.code, [*done.findings, *wrong])

    def write_ready(self, ok: bool, verdict: str) -> None:
        shas, listed = [f.sha256 for f in self.ctx.files], self.parts.listed.sha256
        self.state.write_ready(ok=ok, shas=shas, reply=self.ctx.reply_sha256, checklist=listed, verdict=verdict)

    def ready(self, ok: bool, verdict: str, remember: Callable[[], Sequence[ProposedLine]] = tuple) -> Ending:
        """Only for the bytes that were read: the work is looked at once more before it is called ready."""
        if cr.load_work(self.ctx.row_home, self.ctx.ports, self.ctx.row).work != self.ctx.work:
            return self.end(WAITING, why="work_changed")
        if not all(f.sha256 for f in self.ctx.files):
            raise cr.Fault("file_unreadable")
        proposed = [asdict(line) for line in remember()]  # before the gate opens: a fault here must leave it shut
        self.write_ready(ok, verdict)
        self.state.forget_sent()
        return self.end(READY, proposed=proposed)


def _told(done: cr.Checked) -> cr.Checked:
    """The same, each property not verified said with what its row could not settle and in which file: a layout or a
    cover code could not judge is for the Supervisor to look at."""
    more: dict[str, list[str]] = {}
    for n in done.not_verified:
        if n.why or n.file:
            more.setdefault(n.property, []).append(": ".join(x for x in (n.file, n.why) if x))
    said = {i: f" ({'; '.join(dict.fromkeys(every))})" for i, every in more.items()}
    return replace(done, not_verified=[replace(n, says=n.says + said.get(n.property, "")) for n in done.not_verified])


def _why(err: Exception) -> str:
    """The type only of what is not the control's own word: a message may carry client text."""
    return str(err) if isinstance(err, cr.Fault) else f"fault:{type(err).__name__}"


def _staged(row_home: Path) -> str:
    """Stages the files; "" or why they could not be."""
    try:
        staging.stage(row_home)
    except Exception as err:  # noqa: BLE001 - as in run: any fault ends as a bounded wait, never a lost request
        return _why(err)
    return ""


def run(
    row_home: Path,
    ports: Ports,
    limits: Limits,
    *,
    attempt: str,
    parts: Parts,
    row: Mapping[str, Any] | None = None,
    reply_only: bool = False,
    allow_unbuilt: bool = False,
    read_anyway: bool = False,
) -> Ending:
    """One tick of one ``attempt``: any name that is new each time the lead says it is done.

    ``reply_only``: a new reply for files already filed; only the rows about a reply are checked, and the Supervisor
    reads it. ``allow_unbuilt`` lets a row with no callable yet pass as not verified, for a rehearsal of what is
    built; such work's ``ready.json`` says ``ok: false``, so the gate never opens for it.

    ``read_anyway`` is the Proof Bench's alone: the Supervisor reads the work though the Checklist failed it, so both
    are scored on one known-bad case. Its ``ready.json`` says ``ok: false`` whatever they found."""
    state, unstaged = State(row_home), _staged(Path(row_home))
    ctx = cr.load_work(Path(row_home), ports, row or {})
    last = state.ending()
    same = (last.get("attempt"), last.get("work")) == (attempt, ctx.work)
    if same and last["ending"] != WAITING:
        return Ending(last["ending"], last["code"], last["findings"], last["why"], last["proposed"])
    state.clear_ready()
    if state.sent.is_dir():
        ctx = replace(ctx, sent=state.sent, sent_back=tuple(state.sent_back()))
    flow = _Flow(ctx, attempt, parts, limits, allow_unbuilt, reply_only, read_anyway, state)
    if unstaged:
        return flow.unavailable(unstaged)
    if last and last.get("attempt") != attempt and (ended := flow.unchanged(last)):
        return ended
    try:
        return flow.go()
    except ask.NotYet as wait:
        return flow.unavailable(wait.why) if wait.failed else flow.end(WAITING, why=wait.why)
    except Exception as err:  # noqa: BLE001 - any fault in a part must end as a bounded wait, never a lost request
        return flow.unavailable(_why(err))


def after_act(row_home: Path, ports: Ports, *, listed: cl.Checklist, row: Mapping[str, Any] | None = None) -> Ending:
    """Whether what the acts say is so in the matter, read back now. Called by the finish after it has done them, and
    again each tick while it waits. An act not found done holds at once: it was done once and is not done again."""
    state, ctx = State(row_home), cr.load_work(Path(row_home), ports, row or {})
    if not ctx.acts:
        return Ending(DONE)
    asking = ask.Asking(ports.reasoner, ports.clock, state, _ACTED, _no_read)
    try:
        done = cr.Run(listed, asking, state, _ACTED, 0.0, "").acted(ctx)
        if not done.outcomes:
            raise cr.Fault("nothing_reads_an_act_back")
    except Exception as err:  # noqa: BLE001 - as in run: a mailbox or a matter that cannot be had is asked again
        now, why = ports.clock.now(), _why(err)
        if now - state.waiting(_ACTED, ctx.work, now, why) < UNAVAILABLE_S:
            return Ending(WAITING, why=why)
        rows = listed.rows(cl.ACTED, cl.CODE, (cl.ACT,))
        state.add_outcomes([Outcome(r.id, "", HOLD, "code") for r in rows])
        return Ending(HOLD, rows[0].id if rows else why, why=why)
    state.done(_ACTED)
    state.add_outcomes(done.outcomes)
    return Ending(HOLD, done.code, done.findings) if done.ending else Ending(DONE)


def _no_read(_ask: Ask) -> float:
    raise cr.Fault("no_reader_after_an_act")


__all__ = [
    "DONE",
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
    "after_act",
    "run",
]
