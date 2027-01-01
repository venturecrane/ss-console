"""Every command line the workspace writes for a lane's job, read by the seat's own command for that lane.

The lanes are the ones the code binds (each ``Lane`` beside a mixin of ``RealSeat``), held against the seat's
``tasks/<kind>/workspace_task.py`` files. Each of a lane's ops is called with what it must have, with each choice it offers,
and with all of them; the line it would send goes to the real ``main`` of the module it names, as far as its parser. A
verb, a count of words, an option or an order of words the two sides do not share is red. Every value is made up.
"""

from __future__ import annotations

import argparse
import dataclasses
import importlib
import inspect
import shlex
import subprocess
import sys
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from tasks import workspace_take
from document_deliverables.support.seat_calls import RealSeat
from document_deliverables.support.seat_take import WorkKind

REPO = Path(__file__).resolve().parents[4]
TASKS = REPO / "operator" / "runners" / "tasks" / "tasks"
_CONNECTOR = str(REPO / "operator" / "connectors" / "smokeball")  # the seat's commands import it
if _CONNECTOR not in sys.path:
    sys.path.append(_CONNECTOR)
#: Each lane the workspace takes a task of (one with a command on the seat), and the class whose ops use it.
WORK_KINDS: dict[str, tuple[WorkKind, type]] = {
    work_kind.module: (work_kind, cls)
    for cls in RealSeat.__mro__
    for work_kind in vars(sys.modules[cls.__module__]).values()
    if isinstance(work_kind, WorkKind) and work_kind.module
}
Line = tuple[str, list[str], dict[str, Any]]  # the module, its words, and what the op was given


class Sent(BaseException):
    """The first command an op sends, which goes no further. Past every handler of the code under test."""


class Read(BaseException):
    """What the seat's parser made of a line; nothing after it runs."""


class Seat(RealSeat):
    """The real seat's ops, each stopped at the first command it sends."""

    def _root(self, argv: list[str], stdin: bytes = b"", timeout_s: int = 0) -> Any:
        raise Sent(argv)

    @contextmanager
    def _placed(self, path: str, data: bytes, owner: str = "") -> Iterator[bool]:
        yield True


@pytest.fixture(autouse=True)
def _nothing_leaves(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def run(argv: list[str], **_kw: Any) -> Any:
        raise Sent(shlex.split(argv[-1]))

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.chdir(tmp_path)


# -- the workspace's lines ---------------------------------------------------------------------------------------------


def _value(n: int, name: str, kind: str) -> Any:
    """A value of the kind the op says it takes, its own for each argument, so that two swapped are seen."""
    made = {"str": f"{name}_{n}", "int": 100 + n, "bool": True, "float": 1.5, "dict": {"a": n}}
    made |= {"list[str]": [f"{name}_{n}", "more"], "list[list[str]]": [[f"{name}_{n}", "role"]]}
    kind = kind.split(" | ")[0]
    return made["dict" if kind.startswith("dict[") else kind]


def _calls(op: Callable[..., Any]) -> Iterator[dict[str, Any]]:
    """The arguments of an op: the ones it must have, then each choice it offers by itself, then all."""
    params = list(inspect.signature(op).parameters.values())
    full = {p.name: _value(n, p.name, str(p.annotation)) for n, p in enumerate(params)}
    choices = [p.name for p in params if p.default is not p.empty or "None" in str(p.annotation)]
    bare = {p.name: None if p.name in choices else full[p.name] for p in params if p.default is p.empty}
    yield bare
    for name in choices:
        yield bare | {name: full[name]}
    yield full


def _lines(cls: type) -> list[Line]:
    """Every line for a module of the seat's jobs that the class's own ops send first."""
    seat, out = Seat("hermes-example", REPO, log=lambda _line: None), []
    for name in (n for n in vars(cls) if n.startswith("op_")):
        for args in _calls(getattr(seat, name)):
            try:
                getattr(seat, name)(**args)
            except Sent as sent:
                argv = sent.args[0]
            except Exception as exc:
                # An op that runs the task runner's own code here first (a pull) stops in that code, on made-up input.
                # One that breaks anywhere else is an op this test cannot call, never one that sends nothing.
                if not Path(traceback.extract_tb(exc.__traceback__)[-1].filename).is_relative_to(TASKS):
                    raise
                continue
            else:
                pytest.fail(f"{name} sent nothing")
            if "-m" in argv:
                at = argv.index("-m") + 1
                out.append((argv[at], argv[at + 1 :], args))
    return out


# -- the seat's command ------------------------------------------------------------------------------------------------


def _read(module: str, words: list[str], monkeypatch: pytest.MonkeyPatch) -> argparse.Namespace:
    """The words as the module's own ``main`` parses them; ``SystemExit`` when it does not take them."""
    whole = argparse.ArgumentParser.parse_args

    def parse(self: argparse.ArgumentParser, *a: Any, **kw: Any) -> Any:
        raise Read(whole(self, *a, **kw))

    with monkeypatch.context() as patch:
        patch.setattr(argparse.ArgumentParser, "parse_args", parse)
        with pytest.raises(Read) as got:
            importlib.import_module(module).main(words)
    return got.value.args[0]  # type: ignore[no-any-return]


def _answered(module: str, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The verbs a lane's own ``main`` makes its command line with (``workspace_take.parser``)."""
    whole, made = workspace_take.parser, list[str]()

    def parser(prog: str, description: str, extra: tuple[str, ...] = ()) -> Any:
        ap, verbs = whole(prog, description, extra)
        made.extend(verbs)
        return ap, verbs

    with monkeypatch.context() as patch:
        patch.setattr(workspace_take, "parser", parser)
        _read(module, ["take", "a-job", "--by", "x"], monkeypatch)
    return made


def _same_verbs(work_kind: WorkKind, monkeypatch: pytest.MonkeyPatch) -> None:
    assert sorted(work_kind.verbs) == sorted(_answered(work_kind.module, monkeypatch))


def _taken(line: Line, monkeypatch: pytest.MonkeyPatch) -> None:
    module, words, given = line
    try:
        read = vars(_read(module, words, monkeypatch))
    except SystemExit:
        pytest.fail(f"{module} does not take: {words}")
    read["task"] = read.pop("task_id")
    # What a line leaves out reads None: a dry run names no plan, a plan of named files no job.
    named = {k: v for k, v in given.items() if type(v) in (int, str) and read.get(k) is not None}
    assert {k: read[k] for k in named} == named, words


# -- every lane --------------------------------------------------------------------------------------------------------


def test_the_workspace_binds_every_work_kind_the_seat_gives_it() -> None:
    assert WORK_KINDS and set(WORK_KINDS) == {
        f"tasks.{p.parent.name}.workspace_task"
        for p in TASKS.glob("*/workspace_task.py")
        # the demand's keeps its settings only, and takes no command
        if hasattr(importlib.import_module(f"tasks.{p.parent.name}.workspace_task"), "main")
    }


@pytest.mark.parametrize("module", WORK_KINDS)
def test_a_work_kinds_verbs_are_the_ones_the_seat_answers(module: str, monkeypatch: pytest.MonkeyPatch) -> None:
    _same_verbs(WORK_KINDS[module][0], monkeypatch)


@pytest.mark.parametrize("module", WORK_KINDS)
def test_the_seat_takes_every_line_a_work_kinds_ops_send(module: str, monkeypatch: pytest.MonkeyPatch) -> None:
    work_kind, cls = WORK_KINDS[module]
    lines = _lines(cls)
    assert {words[0] for at, words, _given in lines if at == module} == set(work_kind.verbs)  # and no verb goes unasked
    for line in lines:
        _taken(line, monkeypatch)


# -- it can fail -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("module", WORK_KINDS)
def test_a_verb_renamed_on_either_side_is_red(module: str, monkeypatch: pytest.MonkeyPatch) -> None:
    work_kind = WORK_KINDS[module][0]
    for n, verb in enumerate(work_kind.verbs):
        renamed = (*work_kind.verbs[:n], f"{verb}-renamed", *work_kind.verbs[n + 1 :])
        with pytest.raises(AssertionError):
            _same_verbs(dataclasses.replace(work_kind, verbs=renamed), monkeypatch)
    whole = workspace_take.parser
    monkeypatch.setattr(workspace_take, "parser", lambda prog, about, extra=(): whole(prog, about, (*extra, "new")))
    with pytest.raises(AssertionError):
        _same_verbs(work_kind, monkeypatch)


@pytest.mark.parametrize("module", WORK_KINDS)
def test_a_word_more_or_less_in_any_line_is_red(module: str, monkeypatch: pytest.MonkeyPatch) -> None:
    for at, words, given in _lines(WORK_KINDS[module][1]):
        if at != module:
            continue
        verb, task, *rest = words
        for changed in ([verb, *rest], [verb, task, "one-more", *rest], [f"{verb}-renamed", task, *rest]):
            with pytest.raises(pytest.fail.Exception):
                _taken((at, changed, given), monkeypatch)
