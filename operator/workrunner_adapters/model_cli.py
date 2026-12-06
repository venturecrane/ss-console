"""The Model port over a command-line agent in print mode, for the workspace rehearsal.

Each turn is one run of the command (default ``claude -p`` with every built-in
tool turned off and JSON output), fed the neutral tool-call request rendered
as one prompt on stdin, and required to answer with ONE JSON object: a tool
call or a finish. The runner's agent loop, not the command, runs the tools.

A reply that is not such an object is asked again once; a second bad reply
marks the adapter ``unusable`` and raises, and the rehearsal reports the case
as could-not-run, never as a clean read. Token usage is reported when the
command prints it (``--output-format json`` does), else zero; never dollars,
because a print-mode run on a subscription has no price this adapter knows.

Kept files reach the prompt by reference: text is inlined, and anything that
is not text (a real page image) is named, not shown, because a tools-off
print-mode run takes only text. A real scanned case needs an image-capable call.
"""

from __future__ import annotations

import json
import shlex
import subprocess
from collections.abc import Callable, Sequence
from typing import Any

from workrunner.ports.model import ModelReply
from workrunner_adapters.kept import KeptReader

DEFAULT_COMMAND = ("claude", "-p", "--output-format", "json", "--tools", "")
CALL_TIMEOUT_S = 900
Runner = Callable[[Sequence[str], str], str]

REPLY_RULES = """\
Reply with exactly ONE JSON object and nothing else, either
{"tool_call": {"name": "<one of the tools above>", "input": {<its arguments>}}}
or, when you have everything the brief asks for,
{"finish": <the JSON value the brief describes>}"""
AGAIN = "\nYour last reply was not one JSON object of either shape. Reply again with only the JSON object."


class ModelUnusable(Exception):
    """The command did not give a usable reply twice in a row."""


def _run(command: Sequence[str], prompt: str) -> str:
    done = subprocess.run(  # noqa: S603 - argv is the operator's --model-cmd or DEFAULT_COMMAND; no shell
        list(command), input=prompt, capture_output=True, text=True, timeout=CALL_TIMEOUT_S, check=False
    )
    if done.returncode != 0:
        raise ModelUnusable(f"the model command exited {done.returncode}")
    return done.stdout


def _strip_fence(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.rsplit("```", 1)[0]
    return text.strip()


def parse_reply(text: str) -> dict[str, Any] | None:
    """The one JSON object, when it is a tool call or a finish; None otherwise."""
    try:
        value = json.loads(_strip_fence(text))
    except json.JSONDecodeError:
        return None
    if not isinstance(value, dict) or len(value) != 1:
        return None
    if "finish" in value:
        return value
    call = value.get("tool_call")
    ok = isinstance(call, dict) and isinstance(call.get("name"), str) and isinstance(call.get("input", {}), dict)
    return value if ok else None


def unwrap(stdout: str) -> tuple[str, dict[str, int]]:
    """The reply text and token usage, from ``--output-format json`` output or plain text."""
    try:
        outer = json.loads(stdout)
    except json.JSONDecodeError:
        return stdout, {}
    if isinstance(outer, dict) and isinstance(outer.get("result"), str):
        found = outer.get("usage")
        usage: dict[str, Any] = found if isinstance(found, dict) else {}
        counted = {k: int(usage.get(k) or 0) for k in ("input_tokens", "output_tokens")}
        return outer["result"], counted
    return stdout, {}


class CliModel:
    def __init__(self, *, command: str | None, kept: KeptReader, run: Runner = _run) -> None:
        self.command: tuple[str, ...] = tuple(shlex.split(command)) if command else DEFAULT_COMMAND
        self.kept = kept
        self._run = run
        self.unusable = False

    def price(self, request: dict[str, Any]) -> int:
        return 0

    def call(self, idem_key: str, request: dict[str, Any]) -> ModelReply:
        prompt = self.render(idem_key, request)
        usage = {"input_tokens": 0, "output_tokens": 0}
        for attempt in range(2):
            try:
                out = self._run(self.command, prompt if attempt == 0 else prompt + AGAIN)
            except (ModelUnusable, OSError, subprocess.TimeoutExpired):
                self.unusable = True
                raise
            text, used = unwrap(out)
            for k in usage:
                usage[k] += used.get(k, 0)
            reply = parse_reply(text)
            if reply is not None:
                return ModelReply(content=reply, cost_micros=0, usage=usage)
        self.unusable = True
        raise ModelUnusable("two replies in a row were not one JSON tool call or finish")

    # -- the prompt ------------------------------------------------------------------------------

    def _shown(self, idem_key: str, result: dict[str, Any]) -> str:
        ref = result.get("ref")
        if not isinstance(ref, dict):
            return json.dumps(result, sort_keys=True)
        data = self.kept(idem_key, ref)
        try:
            return f"[{ref.get('name')}]\n{data.decode('utf-8')}"
        except UnicodeDecodeError:
            return f"[{ref.get('name')}: an image of {len(data)} bytes, which this command cannot show]"

    def render(self, idem_key: str, request: dict[str, Any]) -> str:
        brief = request["brief"] if isinstance(request["brief"], str) else json.dumps(request["brief"], indent=1)
        parts = [brief, "Tools:"]
        parts += [
            f"- {t['name']}: {t['description']} Arguments: {json.dumps(t['input_schema'])}" for t in request["tools"]
        ]
        if request["messages"]:
            parts.append("What happened so far:")
        for m in request["messages"]:
            if "tool_call" in m:
                parts.append(f"You called {m['tool_call']['name']} with {json.dumps(m['tool_call']['input'])}")
            elif m.get("role") == "tool":
                parts.append(f"Result:\n{self._shown(idem_key, m['result'])}")
            else:
                parts.append(f"You replied, not in the required shape: {json.dumps(m.get('content'))[:500]}")
        parts.append(REPLY_RULES)
        return "\n\n".join(parts)
