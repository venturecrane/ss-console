"""Everything a pass is handed, and the parts of the flow made of it. Nothing here has a value of its own: what a
workspace may spend, its models, its roster and its kinds are authored for it and passed in (:class:`Setup`).

Where a workspace gets its ``Setup`` live is ``control.live.workspace:setup``; one with nothing authored has none, and
ops-control does nothing.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Protocol

from control import checklist as cl
from control import checklist_run as cr
from control import flow, pricing, profile_lines
from control import pack as packs
from control import supervisor_inputs as si
from control.corrections import UserProfile, decide, found, proof
from control.items import code_inputs, reasoning_inputs
from control.ports import Limit, Message, Ports, Reasoner
from control.reasoners import asks
from control.reasoners import live as live_reader
from control.reasoners.route import Route
from control.state import FOLDER
from control.supervisor_memory import Memory, ProposedLine
from control.workspace import home as hm
from control.workspace.older import Older
from control.workspace.runs import Checks, Leads
from control.workspace.seat import Seat

LIVE = "control.live.workspace"


class Profile(UserProfile, Protocol):
    """The User Profile as this side needs it: its three calls, and a place for what only the Supervisor saw."""

    def propose(self, line: ProposedLine) -> None:
        """A habit nobody stated: for the Profile to take or refuse. The same line may be told twice."""
        ...


def readers(send: asks.Send, launch: live_reader.Launch, at_once: int) -> Callable[[Path], Reasoner]:
    """The control's one Reasoner, for one request's folder: Claude Code itself for an ask that is a folder, one plain
    call for one that carries its material, on the models of the pack its row names. ``at_once``: how many such calls
    one check makes together."""

    def of(home: Path) -> Reasoner:
        models = packs.load((hm.read_json(home / "row.json") or {}).get("pack")).models()
        prices = pricing.by_key(models, pricing.table())
        carried = asks.Asks(home / FOLDER / "reads", models, send, prices=prices, at_once=at_once)
        return Route(live_reader.Live(models, launch), carried)

    return of


@dataclass(frozen=True)
class Setup:
    root: Path  # on the workspace's volume: passes/ and homes/
    machine: str  # this workspace's own name, the same after a restart
    seat: Seat
    ports: Ports  # its reasoner is never asked: each request has its own (:meth:`ports_for`)
    reasoner: Callable[[Path], Reasoner]  # live, :func:`readers`
    leads: Leads
    checks: Checks
    profile: Profile
    people: decide.People
    kinds: tuple[str, ...]  # the kinds of document the Library may be asked for, by their keys
    pack: str
    lead_usd: float  # the Lead's, per request
    limits: flow.Limits
    checker: Mapping[str, Any]  # {"model_key", "read_usd", "wall_s"}: the first reader and one read's limits
    supervisor: Limit
    supervisor_model: str  # a key of the pack's models
    memory: Path
    eyes: Callable[[str], si.Eyes]  # by the pack's name: live, ``supervisor_inputs.live_eyes``
    is_forward: Callable[[Message], bool]
    #: Does a result's acts on the matter's own files and answers "", or the code of one that cannot be done (acts.py).
    #: It may be asked for the same ones again, and then does nothing. None: no act is done.
    act: Callable[[hm.Pass, Sequence[Mapping[str, Any]]], str] | None = None
    #: The older route's work on this workspace, while there is any to look out for. None: nothing is waited for.
    older: Older | None = None
    #: The parts of the flow, handed in by a rehearsal; None: the control's own.
    given: flow.Parts | None = None

    def parts_for(self, row: Mapping[str, Any]) -> flow.Parts:
        """For the request of this row (home.lay_row), by the pack it names."""
        if self.given is not None:
            return self.given
        name = str(row.get("pack") or "")
        return flow.Parts.own(
            models=packs.load(name).models(), limit=self.supervisor, model_key=self.supervisor_model, memory=Memory(self.memory),
            eyes=self.eyes(name), starting=_starting, lines=_lines,
        )  # fmt: skip

    def ports_for(self, home: Path) -> Ports:
        return replace(self.ports, reasoner=self.reasoner(home))


def _starting(ctx: cr.Ctx) -> Path | None:
    """The paper the work began as, by the build record."""
    if not ctx.files:
        return None
    began = [e["starting"] for e in code_inputs.built(ctx).values() if e.get("starting")]
    return code_inputs.under(ctx.row_home, began[0]) if began else None


def _lines(ctx: cr.Ctx) -> dict[str, str]:
    return {ln.entry_id: ln.text for ln in reasoning_inputs.served(ctx)}


def live() -> Setup | None:
    """This workspace's own, or None while there is none."""
    try:
        module = importlib.import_module(LIVE)
    except ModuleNotFoundError as err:
        if err.name in (LIVE, LIVE.rpartition(".")[0]):
            return None
        raise
    return module.setup()


# -- the profile lines are proven ------------------------------------------------------------------------------


def _said_of(home: Path, ids: Sequence[str]) -> dict[str, str]:
    """The newest answer kept for each of these lines."""
    said: dict[str, str] = {}
    folder = home / FOLDER / "answers"
    for path in sorted(folder.glob("*.json"), key=lambda p: (p.stat().st_mtime_ns, p.name)):
        said |= {a["item"]: str(a["answer"]) for a in hm.read_json(path, []) if a.get("item") in ids and "answer" in a}
    return said


def proven(setup: Setup, home: Path) -> tuple[tuple[proof.Hold, ...], tuple[proof.Flag, ...]]:
    """Whether each line served to the documents was answered in their last check, and what looks wrong with a line.
    Work with no document of its own has no line to answer."""
    row = hm.read_json(home / "row.json") or {}
    ctx = cr.load_work(home, setup.ports, row)
    if not ctx.files or not code_inputs.drafted(ctx):
        return (), ()
    ids = [ln.entry_id for ln in reasoning_inputs.served(ctx)]
    outcome = hm.read_json(home / FOLDER / "outcome.json") or {}
    reads = setup.parts_for(row).listed.rows(cl.MAIN, cl.REASONING)
    of_lines = {r.id for r in reads if cl.built(r) is profile_lines.lines}
    rows = [r for r in outcome.get("properties") or [] if r["property"] in of_lines]
    # A reading there was no money for, or that could not be trusted, is one outcome for all the lines.
    unread = {r["item"] for r in rows if r["outcome"] == cr.NOT_VERIFIED}
    answers = _said_of(home, ids) | {i: proof.NOT_VERIFIED for i in ids if {i, ""} & unread}
    whole = proof.Answered(answers, tuple((a, b) for a, b in outcome.get("unable_both") or []))
    return proof.not_answered(ids, answers), proof.conflicts(whole)


# -- what is kept of a finished request ------------------------------------------------------------------------


def _message(setup: Setup, m: Message) -> decide.Message:
    return decide.Message(m.message_id, m.sender, m.text, hm.when(m.received_at), forwarded=setup.is_forward(m))


def correct(setup: Setup, p: hm.Pass, proposal: Mapping[str, Any]) -> list[decide.Refusal]:
    """The corrections the Lead read in the emails of this request, those code bears out handed to the Profile. Only the
    record's own emails are read: Intake settled who sent them. The same entry told twice is one entry."""
    threads = dict.fromkeys(e["conversation_id"] for e in p["emails"])
    ours = {e["graph_id"] for e in p["emails"]}
    mail = [m for c in threads for m in setup.ports.mail.incoming(c) if m.message_id in ours]
    got = found.gather(proposal, [_message(setup, m) for m in mail], (), str(p.get("matter_id") or ""))
    kinds = p.get("kinds") or []
    request = decide.Request(p.request_id, kinds[0] if len(kinds) == 1 else None, p.get("signer") or None)
    decided = decide.decide(got.corrections, got.messages, setup.people, request)
    lines = reasoning_inputs.served(cr.load_work(p.home, setup.ports, {}))
    served = [replace(ln, stated_on=hm.when(str(ln.stated_on))) for ln in lines]
    back = decide.withdraw(got.withdraws, got.messages, setup.people, served)
    for entry in decided.entries:
        setup.profile.add(entry)
    for w in back.accepted:
        setup.profile.withdraw(w.entry_id, w.by, w.quote)
    return [*decided.refused, *back.refused]


def propose(setup: Setup, lines: Sequence[Mapping[str, str]]) -> None:
    """The habits the Supervisor saw in work that was taken, to the Profile. Its own memory it wrote when the flow
    found the work ready."""
    for line in lines:
        setup.profile.propose(ProposedLine(**line))


def refusals(refused: Sequence[decide.Refusal]) -> list[dict[str, Any]]:
    """As they are kept: a place, a code and a message's id, never its words."""
    return [asdict(r) for r in refused]


__all__ = ["LIVE", "Profile", "Setup", "correct", "live", "propose", "proven", "readers", "refusals"]
