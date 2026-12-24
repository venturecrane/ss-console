"""A document case run through the control's own checks: the Checklist, then the Supervisor (control/flow.py), on the
result a past request really ended with.

- :func:`saved`, class ``control``: at no cost. Every question is answered from the case, and nothing is ever made up:
  a check whose question the case has no answer to is not run.
- :func:`live`, class ``read``: the readers for real, paid. What they answer is kept in the case, whatever the ending,
  so the next run is at no cost and a run cut short pays only for the rest.

A GOOD case passes when the control finds the delivered result ready. A KNOWN-BAD one passes when the Checklist or the
Supervisor finds it wrong, both scored on the same bytes (``read_anyway``); the line says who caught it and who did
not. A reader that could not be had, or a limit reached, is never a catch: it is void.

WHAT A CASE LACKS stops only the checks that need it (bench/unshown.py). A good case some check of which was not run is
``partial``, never a pass, and says which and why. A failure is a failure all the same: the check that found it had all
it reads. A known-bad case nobody caught is void while a check was not run: that one might have. A case is void for
what it lacks only when no check could be run at all.

What is told is codes, property ids and counts. An item, a quote and a file's name may be a client's, and are not.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from bench import judge
from bench import unshown as un
from bench.case import ANSWERS, HOME, Case, read_json
from bench.ports import CaseMail, CasePractice
from control import checklist as cl
from control import flow
from control import pack as packs
from control.asking import NOT_SHOWN
from control.live.seat import SystemClock
from control.ports import Answered, Ask, Clock, Limit, Ports, Reasoner
from control.reasoners.scripted import NoSavedAnswer, Scripted
from control.state import State
from control.supervisor_inputs import Eyes
from control.supervisor_memory import Memory
from control.workspace import wiring
from workrunner.standins.clock import ManualClock
from workrunner_adapters.seat_home import write_whole

EYES = "control.supervisor_inputs:live_eyes"
#: How long between two looks at a check that is reading, and how many looks before it is given up.
STEP_S, LOOKS = 5.0, 5000
ATTEMPT = "bench"
CHECKLIST, SUPERVISOR = "checklist", un.SUPERVISOR
#: The control's own names for a reader that never finished: nothing was proven.
READING = "reading"
_SAFE = re.compile(r"[A-Za-z0-9_.:-]{1,120}")


class Void(RuntimeError):
    """Nothing was proven either way; its text is a code."""


def code(said: str) -> str:
    """A reason as the control gave it, when it is one of its codes."""
    return said if _SAFE.fullmatch(said) else "not_a_code"


# -- the answers -----------------------------------------------------------------------------------------------


def kept_answers(home: Path) -> dict[str, list[dict[str, Any]]]:
    """Every answer the control accepted on this row home, as a case keeps them. An ask whose items it answered itself,
    because a page could not be drawn, was never a reader's, and is kept apart."""
    state, asks = State(home), home / "control" / "asks.json"
    held: dict[str, list[dict[str, Any]]] = {"answers": [], "not_shown": []}
    for ask_id, a in sorted((json.loads(asks.read_text(encoding="utf-8")) if asks.is_file() else {}).items()):
        answers = state.answer(ask_id)
        if answers is None:
            continue
        own = any(NOT_SHOWN in x.values() for x in answers)
        record = {"ask_id": ask_id, "step": str(a.get("step") or ""), "answers": answers}
        more = {} if own else {"status": "answered", "spent_usd": float(a.get("usd") or 0)}
        held["not_shown" if own else "answers"].append(record | more)
    return held


def keep(case: Path, home: Path) -> int:
    """What this row home's readers answered, put beside what the case has; how many answers it holds now."""
    before = read_json(case / ANSWERS) if (case / ANSWERS).is_file() else {}
    now, out = kept_answers(home), {}
    for kind, new in now.items():
        ids = {a["ask_id"] for a in new}
        out[kind] = [a for a in before.get(kind) or [] if a["ask_id"] not in ids] + new
    write_whole(case / ANSWERS, json.dumps(out, indent=1, ensure_ascii=False))
    os.chmod(case / ANSWERS, 0o600)
    return sum(map(len, out.values()))


# -- the run ---------------------------------------------------------------------------------------------------


class _Kept(Scripted):
    """The case's own answers. An ask it has none to never ends, and whose it was is told: the run is then made again
    without that check."""

    def __init__(self, case: Case, clock: Clock) -> None:
        super().__init__(case.answers, clock)
        self.unanswered: set[str] = set()

    def start(self, ask: Ask) -> str:
        try:
            return super().start(ask)
        except NoSavedAnswer:
            self.unanswered |= {SUPERVISOR} if ask.step == SUPERVISOR else {i.property for i in ask.items}
            return ""

    def result(self, handle: str) -> Answered | None:
        return super().result(handle) if handle else None


class _Again(Exception):
    """This much more the case lacks, found out by the run."""

    def __init__(self, why: str, checks: set[str]) -> None:
        super().__init__(why)
        self.why, self.checks = why, checks


def laid(case: Case, made: Path) -> Path:
    """The row home alone in its folder, so that no other request's is taken for a sibling of it."""
    row = case.document.row if case.document else case.id
    home = made / "homes" / (row if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", row) else case.id)
    shutil.copytree(case.folder / HOME, home)
    result = read_json(home / "result.json")
    for f in result.get("files") or []:
        f["path"] = str((home / str(f["path"])).resolve())
    write_whole(home / "result.json", json.dumps(result, indent=1, ensure_ascii=False))
    return home


def _parts(settings: dict[str, Any], made: Path, eyes: Eyes) -> tuple[flow.Parts, flow.Limits]:
    try:
        who, most = settings["supervisor"], settings["limits"]
        models = packs.load(settings["pack"]).models()
        parts = flow.Parts.own(
            models=models, limit=Limit(float(who["usd"]), float(who["wall_s"]), int(who["rounds"])), model_key=who["model_key"],
            memory=Memory(made / "memory"), eyes=eyes, starting=wiring._starting, lines=wiring._lines,
        )  # fmt: skip
        return parts, flow.Limits(float(most["checklist_usd"]), float(most["supervisor_usd"]), most["second_model"])
    except Exception as exc:  # whatever is wrong with them, the case was not run
        raise Void(f"settings_not_usable:{type(exc).__name__}") from exc


def _read(
    case: Case, home: Path, ports: Ports, parts: flow.Parts, limits: flow.Limits, look: Callable[[], None]
) -> flow.Ending:
    """Look after look, until the control ends. ``look``: raises once the case is found to lack something."""
    assert case.document is not None
    row, bad = read_json(home / "row.json"), case.document.known_bad is not None
    whole = parts.supervisor is not None
    for _ in range(LOOKS):
        got = flow.run(
            home, ports, limits, attempt=ATTEMPT, parts=parts, row=row, read_anyway=bad, allow_unbuilt=not whole
        )
        look()
        if got.ending != flow.WAITING:
            return got
        if got.why != READING:
            raise Void(f"could_not_run:{code(got.why)}")
        ports.clock.advance(STEP_S)
    raise Void("never_ended")


def _once(
    case: Case, made: Path, setup: tuple[flow.Parts, flow.Limits], clock: Clock, who: Reasoner, home: Path,
    gone: set[str],
) -> flow.Ending:  # fmt: skip
    """One run without the checks in ``gone``."""
    parts, limits = setup
    parts = replace(parts, listed=un.without(parts.listed, gone))
    if SUPERVISOR in gone:
        parts = replace(parts, supervisor=None)
        if unbuilt := [p.id for p in parts.listed.properties if cl.built(p) is None]:
            raise Void(f"could_not_run:not_built:{unbuilt[0]}")  # let by, it would read as one that found nothing
    practice, mail = CasePractice(case.folder, clock, made), CaseMail(case, clock, made)

    def look() -> None:
        if isinstance(who, _Kept) and who.unanswered:
            raise _Again(un.NO_ANSWER, who.unanswered)
        if practice.missing:  # each check was run alone before, so this is the Supervisor's folder
            raise _Again(un.NO_READ, {SUPERVISOR})

    return _read(case, home, Ports(practice, mail, who, clock), parts, limits, look)


def _run(case: Case, made: Path, eyes: Any, clock: Clock, reasoner: Callable[[Path], Reasoner]) -> tuple[str, str]:
    assert case.document is not None
    document = case.document

    def lay(name: str) -> Path:
        home = laid(case, made / name)
        for a in document.not_shown:
            State(home).keep_answer(a["ask_id"], a["answers"])
        return home

    setup = _parts(document.settings, made, eyes(document.settings.get("pack")))
    # What the control's parts print may be a client's words, and this runs where a person or an agent reads along.
    with open(os.devnull, "w", encoding="utf-8") as nowhere:
        with contextlib.redirect_stdout(nowhere), contextlib.redirect_stderr(nowhere):
            lacks = un.found(case, lay, setup[0].listed, clock)
            for n in range(len(setup[0].listed.properties) + 2):
                home, gone = lay(f"run-{n}"), un.ids(lacks)
                who = reasoner(home)
                try:
                    got = _once(case, home.parent.parent, setup, clock, who, home, gone)
                    return _score(case, home, got, lacks)
                except _Again as more:
                    if more.checks <= gone or not isinstance(who, _Kept):
                        raise Void(f"{more.why}:{','.join(sorted(more.checks))}") from None
                    lacks.setdefault(more.why, set()).update(more.checks - gone)
    raise Void("never_ended")


def saved(case: Case, made: Path, eyes: Any) -> tuple[str, str]:
    clock = ManualClock(made / "clock.db", start=case.as_of)
    return _run(case, made, eyes, clock, lambda _home: _Kept(case, clock))


def live(case: Case, made: Path, eyes: Any, reasoner: Callable[[Path], Reasoner]) -> tuple[str, str]:
    """Paid. The caller has seen that it may be (bench/run.py ``How.may_pay``)."""
    homes: list[Path] = []

    def make(home: Path) -> Reasoner:
        homes.append(home)
        for a in case.answers:
            _keep_paid(State(home), a.answered)
        return reasoner(home)

    try:
        got = _run(case, made, eyes, SystemClock(), make)
        _answered(case.folder)
        return got
    finally:
        for home in homes:
            keep(case.folder, home)


def _answered(folder: Path) -> None:
    """Every question it asks has an answer now: from here on the case is run at no cost."""
    write_whole(folder / "case.json", json.dumps({**read_json(folder / "case.json"), "class": "control"}, indent=1))


def _keep_paid(state: State, got: Answered) -> None:
    if got.status == "answered":
        state.keep_answer(got.ask_id, got.answers)


# -- the score -------------------------------------------------------------------------------------------------


def _score(case: Case, home: Path, got: flow.Ending, lacks: un.Unshown) -> tuple[str, str]:
    assert case.document is not None
    unread = {p.id for p in cl.load().properties if p.when == cl.READING}
    if got.code == flow.SUPERVISOR_UNFINISHED or got.code in unread:
        raise Void(f"a_reader_never_finished:{code(got.why or got.code)}")
    rows = read_json(home / judge.OUTCOME).get("properties") or []
    more = [un.told(lacks)] if lacks else []
    if not rows:
        raise Void(";".join(["nothing_could_be_judged", *more]))
    stopped = [r for r in rows if r["outcome"] in (cl.SEND_BACK, cl.HOLD)]
    if case.document.known_bad is None:
        if got.ending == flow.READY:
            return ("partial", more[0]) if more else ("pass", "")
        why = sorted({f"{r['property']}:{r['by']}" for r in stopped}) or [code(got.code or got.why)]
        return "fail", ";".join([f"{got.ending}:{','.join(why)}", *more])
    verdict, told = _caught(case, home, stopped, un.ids(lacks))
    if verdict == "fail" and lacks:  # a check that was not run might have caught it
        raise Void(";".join([told, *more]))
    return verdict, ";".join([told, *more])


def _caught(case: Case, home: Path, stopped: list[dict[str, Any]], gone: set[str]) -> tuple[str, str]:
    by = {SUPERVISOR if r["by"] == SUPERVISOR else CHECKLIST for r in stopped}
    missed = [w for w in (CHECKLIST, SUPERVISOR) if w not in by and w not in gone]
    told = [f"{word}:{','.join(who)}" for word, who in (("caught_by", sorted(by)), ("missed_by", missed)) if who]
    if not by:
        return "fail", ";".join(told)
    if case.expect:
        known = {p.id for p in cl.load().properties}
        if why := judge.reading(case, known, home, [], []):
            return "fail", ";".join([why, *told])
    return "pass", ";".join(told)


__all__ = ["EYES", "Void", "code", "keep", "kept_answers", "laid", "live", "saved"]
