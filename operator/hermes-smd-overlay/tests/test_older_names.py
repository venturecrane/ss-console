"""A skill of the release before keeps working on a new image: every renamed tool answers to its older name too.

A seat takes its image first and its skills after. The release before's router skill asks whether
``records_job_submit`` is among the tools and, when it is not, promises the papers and submits nothing (found in
review, 2026-12-30). Here: every renamed tool is offered under both names, one door turns the older name into
today's before any gate reads it, and one email that calls both names opens one request, through the lanes' real
tools and the broker's real verbs and ledger. The same on the pinned Hermes: tests_e2e/test_dispatch_contract.py.
Every value is invented."""

from __future__ import annotations

import json
from typing import Any

import pytest
from records_contract.older_names import by_older_name, older_name

from shared import own_state_writes, tool_registration
from shared.action_classes import TOOL_ACTION_CLASS_MAP, ActionClass, classify_tool
from shared.mcp_tool_names import canonical_tool_name
from shared.tasks_client import SOCKET_ENV, TasksBrokerClient
from tests import test_reply_turn_say as turn_say
from tests.conftest import FakePluginContext, load_plugin
from tests.test_mcp_tool_names import _FakeCtx, umbrella
from tests.test_relay_steps import mod  # noqa: F401 - the fixture
from tests.test_request_same_thread import (  # noqa: F401 - the fixtures
    ASKED,
    LETTER,
    MATTER_ID,
    MEMO,
    NUMBER,
    WORDS,
    Client,
    _rows,
    prepared,
    world,
)

RENAMED = by_older_name(TOOL_ACTION_CLASS_MAP)


def _offered() -> dict[str, dict[str, Any]]:
    """Every tool of every kind of work, registered through the one registrar."""
    ctx = FakePluginContext()
    plugin = load_plugin("hermes-smd-tasks")
    for tools in plugin.WORK_KIND_TOOLS.values():
        for name, (description, schema, handler) in tools.items():
            tool_registration.register_wrapped_tool(
                ctx, name=name, toolset="tasks", schema=schema, handler=handler, description=description,
                requires_env=["SMD_WORKSPACE_BROKER_SOCKET"],
            )  # fmt: skip
    return ctx.tools


def test_every_renamed_tool_is_offered_under_its_older_name_as_the_same_tool() -> None:
    """FALSIFIER: register only today's name and the older ones are missing."""
    tools = _offered()
    assert RENAMED["records_job_submit"] == "records_task_submit"
    for was, now in RENAMED.items():
        old, new = tools[was], tools[now]
        said = old["schema"]["description"]
        assert now in said and len(said) < 100 and "\n" not in said and old["description"] == said
        assert old["schema"]["parameters"] == new["schema"]["parameters"]
        assert old["handler"] is new["handler"]
        assert (old["toolset"], old["requires_env"]) == (new["toolset"], new["requires_env"])


def test_a_tool_that_was_never_renamed_is_offered_once() -> None:
    offered = set(_offered())
    kept = {n for n in TOOL_ACTION_CLASS_MAP if older_name(n) == n}
    assert "medchron_allowance" in offered & kept
    assert offered - kept == {*RENAMED, *RENAMED.values()} & offered
    # another system's own word is not ours to have renamed
    assert "practice_management_create_task_draft" in kept and "delegate_task" in kept


def test_a_tool_no_list_names_gets_its_older_name_by_the_same_rule() -> None:
    ctx = FakePluginContext()
    tool_registration.register_wrapped_tool(
        ctx, name="invented_task_open", toolset="t", schema={"type": "object"}, handler=print
    )
    assert set(ctx.tools) == {"invented_task_open", "invented_job_open"}


ALLOWANCES = ["medchron_allowance", "demand_allowance", "drafting_allowance"]


@pytest.mark.parametrize("tool", ALLOWANCES)
@pytest.mark.parametrize("given", ["include_recent_jobs", "include_recent_tasks"])
def test_a_renamed_argument_is_taken_under_its_older_name(monkeypatch, tool, given) -> None:
    """FALSIFIER: leave the older argument out and Hermes refuses the call, for the schema is closed."""
    offered = _offered()[tool]
    parameters = offered["schema"]["parameters"]
    assert parameters["additionalProperties"] is False and given in parameters["properties"]
    monkeypatch.setenv(SOCKET_ENV, "/invented.sock")
    monkeypatch.setattr(TasksBrokerClient, "_request", _broker_answer)
    assert json.loads(offered["handler"]({given: True}))["recent_tasks"] == [{"job_id": "01J"}]
    assert "recent_tasks" not in json.loads(offered["handler"]({}))


def _broker_answer(self, *_args: Any, **_kwargs: Any) -> dict[str, Any]:
    return {"ok": True, "jobs": [{"job_id": "01J"}]}


def test_an_argument_no_tool_has_gets_its_older_name_by_the_same_rule() -> None:
    """Today's name wins when both are given, and an argument that was never renamed is left alone."""
    ctx, seen = FakePluginContext(), []
    schema = {"type": "object", "properties": {"skip_tasks": {"type": "boolean"}, "task_id": {}}}
    tool_registration.register_wrapped_tool(
        ctx, name="invented_task_open", toolset="t", schema=schema, handler=lambda args, **_: seen.append(args)
    )  # fmt: skip
    for tool in ctx.tools.values():
        assert set(tool["schema"]["parameters"]["properties"]) == {
            "skip_tasks",
            "skip_jobs",
            "task_id",
        }
        tool["handler"]({"skip_jobs": True, "task_id": "1"}, session_id="s")
        tool["handler"]({"skip_jobs": True, "skip_tasks": False})
    assert seen == [{"skip_tasks": True, "task_id": "1"}, {"skip_tasks": False}] * 2
    assert set(schema["properties"]) == {"skip_tasks", "task_id"}  # the plugin's own is not changed


def test_a_fixed_sentence_answered_under_an_older_name_is_still_required(mod, monkeypatch) -> None:  # noqa: F811
    """The reply plugin notes a tool's required sentence by the tool's name (``SAY_TOOLS``), through the door.

    FALSIFIER: leave the older names out of the door and any other reply goes out."""
    say_tools = {was: now for was, now in RENAMED.items() if now in mod.relay_checks.SAY_TOOLS}
    assert len(say_tools) > 2
    ctx = umbrella._CanonicalizingCtx(_FakeCtx())
    ctx.register_hook("post_tool_call", mod.on_post_tool_call)
    for was in say_tools:
        turn_say._clear()
        origin = turn_say._email()
        ctx._inner.registered[0][1](
            tool_name=was, session_id=turn_say.SESSION, result=json.dumps({"say": turn_say.ACK})
        )
        assert turn_say._check(mod, origin, text=turn_say.ACK) is True, was
        assert turn_say._check(mod, origin, text="Your task is queued.") is False, was
    turn_say._clear()


@pytest.mark.parametrize("hook", ["pre_tool_call", "post_tool_call", "transform_tool_result"])
def test_no_gate_ever_sees_an_older_name(hook: str) -> None:
    """FALSIFIER: leave the older names out of the door and the trust gate refuses each as unknown."""
    seen: list[str] = []
    ctx = umbrella._CanonicalizingCtx(_FakeCtx())
    ctx.register_hook(hook, lambda **kw: seen.append(kw["tool_name"]))
    for was in RENAMED:
        ctx._inner.registered[0][1](tool_name=was, args={})
        assert classify_tool(was).action_class is ActionClass.REFUSED  # why the door matters
    assert seen == list(RENAMED.values())


def test_the_lists_the_gates_read_by_name_hold_todays_names_only() -> None:
    """The door gives them today's name, so an older one written into a list would match nothing."""
    say = load_plugin("hermes-smd-reply").relay_checks.SAY_TOOLS
    for names in (say, own_state_writes.OWN_STATE_WRITES, TOOL_ACTION_CLASS_MAP):
        assert not set(names) & set(RENAMED)
    assert {canonical_tool_name("records_job_submit"), "drafting_task_submit"} <= set(say)


@pytest.mark.parametrize("tool, args", [MEMO, LETTER])
@pytest.mark.parametrize("older_first", [True, False])
def test_both_names_called_for_one_email_open_one_request(
    world,  # noqa: F811
    monkeypatch,
    tool,
    args,
    older_first,
) -> None:
    """The world's own ``turn``, with the handler found by the name the model called."""
    world["switch"](True)
    was = older_name(tool)
    assert was != tool
    offered: dict[str, Any] = {}

    class Registry(FakePluginContext):
        def register_tool(self, *, name: str, **kwargs: Any) -> None:
            offered[name] = kwargs["handler"]

    def calls(name: str) -> tuple[str, dict]:
        return name, args

    module = world["module"](tool)
    tool_registration.register_wrapped_tool(
        Registry(), name=tool, toolset="tasks", schema={"type": "object"}, handler=getattr(module, tool)
    )  # fmt: skip
    monkeypatch.setattr(module, was, offered[was], raising=False)
    order = (was, tool) if older_first else (tool, was)
    out = world["turn"](ASKED, WORDS, *(calls(n) for n in order))
    assert [r.get("reason") or r.get("code") for r in out] == ["handed_to_workspace"] * 2, out
    (row,) = _rows(world["db"])
    env = json.loads(row["envelope_json"])
    assert row["request_ref"] == ASKED and env["matter"] == {"id": MATTER_ID, "number": NUMBER}
    assert "also" not in env and len(env.get("tasks") or [1]) == 1
