"""The Enforcer asks every check and answers with the first refusal.

That the pinned Hermes answers the same when it asks the checks itself is measured against its own code in
``hermes-smd-overlay/tests/test_enforcer_at_the_pinned_hermes.py``, where that code is checked out."""

from __future__ import annotations

import contextvars
import threading
from typing import Any

import pytest

from core.enforcer.ask import Act, Enforcer, row_name

ACT = Act("send_email", {"to": ["pat@client.example"]})
NO, NOT_YET = {"action": "block", "message": "no"}, {"action": "block", "message": "not yet"}


def _enforcer(*answers: Any) -> tuple[Enforcer, list[int]]:
    """One check for each answer; one that is an exception is raised. The list is which checks ran, in order."""
    ran: list[int] = []
    enforcer = Enforcer("the-overlay")
    for n, answer in enumerate(answers):

        def check(n: int = n, answer: Any = answer, **_facts: Any) -> Any:
            ran.append(n)
            if isinstance(answer, BaseException):
                raise answer
            return answer

        enforcer.add(f"plugin-{n}", check)
    return enforcer, ran


def test_every_check_runs_and_the_first_refusal_is_the_answer() -> None:
    enforcer, ran = _enforcer(None, NO, None, NOT_YET)
    decision = enforcer.ask(ACT, {})
    assert ran == [0, 1, 2, 3]
    assert decision.refusal is NO and decision.row == "plugin-1/check" and not decision.allowed


def test_nothing_refused_is_allowed() -> None:
    enforcer, ran = _enforcer(None, None)
    assert enforcer.ask(ACT, {}).allowed and enforcer.on_pre_tool_call(**ACT._asdict()) is None
    assert ran == [0, 1, 0, 1]
    assert Enforcer().ask(ACT, {}).allowed


@pytest.mark.parametrize(
    "said",
    [
        {"action": "block"},
        {"action": "block", "message": ""},
        {"action": "block", "message": 7},
        {"message": "no"},
        "no",
    ],
    ids=repr,
)
def test_an_answer_hermes_would_not_read_is_not_a_refusal(said: Any) -> None:
    assert _enforcer(said)[0].ask(ACT, {}).allowed
    assert _enforcer(said, NO)[0].ask(ACT, {}).row == "plugin-1/check"


def test_a_check_that_raises_between_two_refusals_changes_nothing() -> None:
    enforcer, ran = _enforcer(NO, RuntimeError("broke"), NOT_YET)
    assert enforcer.ask(ACT, {}) == _enforcer(NO, None, NOT_YET)[0].ask(ACT, {})
    assert ran == [0, 1, 2]


@pytest.mark.parametrize("broke", [RuntimeError("x" * 300), SystemExit("stop")], ids=["error", "exit"])
def test_a_check_that_raises_has_refused_in_its_place_and_the_rest_run(broke: BaseException) -> None:
    enforcer, ran = _enforcer(None, broke, NO)
    decision = enforcer.ask(ACT, {})
    assert ran == [0, 1, 2] and decision.row == "plugin-1/check"
    assert decision.refusal == {
        "action": "block",
        "message": f"pre_tool_call plugin callback check (plugin 'the-overlay') raised {type(broke).__name__}: "
        + str(broke)[:200],
    }


def test_each_check_has_its_own_thread_context_and_facts() -> None:
    here, asked = threading.local(), contextvars.ContextVar("asked", default="nobody")
    asked.set("the turn")
    found: list[Any] = []

    def check(**facts: Any) -> None:
        found.append((getattr(here, "left", None), asked.get(), facts.pop("session_id")))
        here.left, facts["tool_name"] = "something", "other"
        asked.set("a check")

    enforcer = Enforcer()
    enforcer.add("one", check)
    enforcer.add("two", check)
    enforcer.on_pre_tool_call(**ACT._asdict(), session_id="s-1")
    assert found == [(None, "the turn", "s-1")] * 2 and asked.get() == "the turn"


def test_a_check_is_named_by_its_plugins_folder_and_function() -> None:
    def on_pre_tool_call(**_facts: Any) -> None: ...

    for module, name in (
        ("hermes_plugins.hermes_smd_record_store", "hermes-smd-record-store/on_pre_tool_call"),
        ("hermes_plugins.hermes_smd_record_store.path_fence", "hermes-smd-record-store/path_fence.on_pre_tool_call"),
        ("core.enforcer.elsewhere", "hermes-smd-record-store/on_pre_tool_call"),
    ):
        on_pre_tool_call.__module__ = module
        assert row_name("hermes-smd-record-store", on_pre_tool_call) == name
