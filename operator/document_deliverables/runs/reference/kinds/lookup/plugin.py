"""The lookup kind: survey an outside list, let an agent open items until one matches, send one note.

The agent step is the shared loop (``run_agent``) with two tools. Each tool
keeps what it read and returns the kept file's reference, so the transcript
carries references, never the items themselves (D26). What ``open_item``
reads through ``ctx.read`` is fingerprinted, so a changed item runs ``find``
again on a re-run (D28); the listing comes from ``survey``'s result.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from typing import Any

from document_deliverables.runs.api import CheckVerdict, Ctx, Done, Outcome, Retry, Tool, ToolError, run_agent

TARGET = "items"
MAX_TURNS = 6


def _survey(ctx: Ctx) -> Outcome:
    return Done({"items": ctx.read(TARGET, {})})


def _list_items(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    listing = ctx.result_of("survey")["items"]
    return {"ref": ctx.keep("listing.json", json.dumps(listing, sort_keys=True).encode("utf-8"))}


def _open_item(ctx: Ctx, args: dict[str, Any]) -> dict[str, Any]:
    item = args.get("item")
    if not isinstance(item, str) or not item:
        raise ToolError("item_required")
    content = ctx.read(TARGET, {"item": item})
    if not isinstance(content, str):
        raise ToolError("no_such_item")
    return {"ref": ctx.keep(f"{item}.txt", content.encode("utf-8"))}


TOOLS = (
    Tool("list_items", "List the ids of every item.", {"type": "object", "properties": {}}, _list_items),
    Tool(
        "open_item",
        "Open one item by its id.",
        {"type": "object", "properties": {"item": {"type": "string"}}, "required": ["item"]},
        _open_item,
    ),
)


def _find(ctx: Ctx) -> Outcome:
    inputs = ctx.inputs()
    brief = {"wanted": inputs["wanted"], "turns": inputs["turns"]}
    return run_agent(ctx, brief=brief, tools=TOOLS, max_turns=MAX_TURNS)


def _send(ctx: Ctx) -> Outcome:
    data = ctx.kept(ctx.result_of("find")["ref"])
    # The item's identity, never its words: the runner's tables hold no document text.
    payload = {"note": ctx.inputs()["note"], "item_sha256": hashlib.sha256(data).hexdigest()}
    ctx.effect("send_note", "notes", payload)
    return Done({"sent": True})


_STEPS: dict[str, Callable[[Ctx], Outcome]] = {"survey": _survey, "find": _find, "send": _send}


def run_step(step_id: str, ctx: Ctx) -> Outcome:
    if ctx.should_pause():
        return Retry()
    return _STEPS[step_id](ctx)


def check_step(step_id: str, ctx: Ctx, result: Any) -> CheckVerdict:
    """Code decides: the item the agent finished with must hold what was asked for."""
    if step_id != "find":
        return CheckVerdict(ok=True)
    ref = result.get("ref") if isinstance(result, dict) else None
    if not isinstance(ref, dict):
        return CheckVerdict(ok=False, detail="find finished with no kept file")
    found = ctx.kept({"name": str(ref.get("name")), "sha256": str(ref.get("sha256")), "size": int(ref.get("size", -1))})
    wanted = str(ctx.inputs()["wanted"])
    return CheckVerdict(ok=wanted.encode("utf-8") in found, detail=f"the item found does not hold {wanted!r}")
