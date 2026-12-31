"""The one agent loop every kind's agent step uses: ``run_agent(ctx, *, brief, tools, max_turns)``.

It is plug-in-side code: it runs in the step's child and touches only Ctx, so
every guarantee Ctx gives holds through it with nothing added here. Each turn
is one ``ctx.model("t<N>", request)``, counted from 1 on every attempt (D25),
so it reserves before the call and settles once, and a retry or a resume that
asks the same requests replays its settled turns at no cost.

The request is a neutral tool-call exchange, naming no vendor, so a model
adapter can pass it through or translate it::

    {"brief": <str or JSON object>,
     "tools": [{"name", "description", "input_schema"}, ...],   # in the order given
     "messages": [                                              # every earlier turn, in order
         {"role": "assistant", "tool_call": {"id": "t1", "name": ..., "input": {...}}},
         {"role": "tool", "tool_call_id": "t1", "result": {...}},
         ...]}

A malformed turn is recorded as ``{"role": "assistant", "content": <the reply>}``.
A reply (``ModelReply.content``) is exactly one of ``{"tool_call": {"name",
"input"}}`` or ``{"finish": <JSON>}``. A name not offered, or anything else,
gets an error result and still counts as a turn (D29). A tool returns a small
JSON object, normally ``{"ref": <kept-file reference>}``; ``ToolError(code)``
becomes ``{"error": code}``; any other exception is the step's own fault (D30).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from document_deliverables.runs.api import Ctx, Outcome

# A transcript carries references, never documents: a tool result bigger than this is a fault in
# the tool, which should keep the bytes and return the reference.
MAX_TOOL_RESULT_BYTES = 16 * 1024


class ToolError(Exception):
    """Raised by a tool to answer the model with ``{"error": code}``; the loop goes on."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]  # JSON Schema of the tool's arguments
    run: Callable[[Ctx, dict[str, Any]], dict[str, Any]]

    def definition(self) -> dict[str, Any]:
        return {"name": self.name, "description": self.description, "input_schema": self.input_schema}


@dataclass(frozen=True)
class _Finish:
    value: Any


@dataclass(frozen=True)
class _Call:
    name: str
    input: dict[str, Any]


def _read_reply(content: Any) -> _Finish | _Call | None:
    """What the model asked for, or None when the reply is neither a tool call nor a finish."""
    if not isinstance(content, dict) or len(content) != 1:
        return None
    if "finish" in content:
        return _Finish(content["finish"])
    call = content.get("tool_call")
    if not isinstance(call, dict) or not isinstance(call.get("name"), str):
        return None
    args = call.get("input", {})
    return _Call(call["name"], args) if isinstance(args, dict) else None


def _tool_result(ctx: Ctx, tool: Tool, args: dict[str, Any]) -> dict[str, Any]:
    try:
        result = tool.run(ctx, args)
    except ToolError as exc:
        return {"error": exc.code}
    if not isinstance(result, dict):
        raise TypeError(f"tool {tool.name!r} returned {type(result).__name__}, not a JSON object")
    size = len(json.dumps(result, sort_keys=True).encode("utf-8"))
    if size > MAX_TOOL_RESULT_BYTES:
        raise ValueError(f"tool {tool.name!r} returned {size} bytes; keep the data and return its reference")
    return result


def _turn(ctx: Ctx, call_id: str, content: Any, tools: dict[str, Tool]) -> tuple[_Finish | None, list[dict]]:
    """One reply answered: a finish, or the two messages it adds to the exchange."""
    asked = _read_reply(content)
    if isinstance(asked, _Finish):
        return asked, []
    if asked is None:
        said: dict[str, Any] = {"role": "assistant", "content": content}
        result: dict[str, Any] = {"error": "malformed_reply"}
    else:
        said = {"role": "assistant", "tool_call": {"id": call_id, "name": asked.name, "input": asked.input}}
        tool = tools.get(asked.name)
        if tool is None:
            result = {"error": "unknown_tool", "tool": asked.name, "offered": list(tools)}
        else:
            result = _tool_result(ctx, tool, asked.input)
    return None, [said, {"role": "tool", "tool_call_id": call_id, "result": result}]


def run_agent(ctx: Ctx, *, brief: str | dict[str, Any], tools: Sequence[Tool], max_turns: int) -> Outcome:
    """Turn until the model finishes: Done(<finish value>); Retry() past max_turns (D31) or at a pause (D32)."""
    # Here, not at the top: document_deliverables.runs.api re-exports this module's names, so it imports this one.
    from document_deliverables.runs.api import Done, Retry

    offered = {t.name: t for t in tools}
    if len(offered) != len(tools):
        raise ValueError("two tools share a name")
    if max_turns < 1:
        raise ValueError("max_turns is at least 1")
    definitions = [t.definition() for t in tools]
    messages: list[dict[str, Any]] = []
    for turn in range(1, max_turns + 1):
        # A pause is a turn boundary, never mid-call: the resumed step replays every settled turn.
        if ctx.should_pause():
            return Retry()
        call_id = f"t{turn}"
        reply = ctx.model(call_id, {"brief": brief, "tools": definitions, "messages": messages})
        finished, added = _turn(ctx, call_id, reply.content, offered)
        if finished is not None:
            return Done(finished.value)
        messages = [*messages, *added]
    return Retry()
