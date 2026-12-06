"""The Model port over a command-line agent in print mode, for the workspace rehearsal.

Each turn is one run of the command, fed the neutral tool-call request and
required to answer with ONE JSON object: a tool call or a finish. The runner's
agent loop, not the command, runs the tools, so the command runs with every
tool off.

HOW A SCAN IS SEEN (the narrowest way the program offers). The default command
is ``claude -p`` reading one user message as stream-json on stdin
(``--input-format stream-json``), so the message carries content blocks: the
text of the turn, and each page image a tool kept as an image block (base64
PNG or JPEG). No tool is turned on to read a file: ``--tools=`` turns every
built-in tool off (the equals form; ``--tools ""`` fails on the workspace),
``--strict-mcp-config`` with no config loads no MCP server, and
``--no-session-persistence`` keeps nothing on disk. Output is stream-json
(which print mode accepts only with ``--verbose``); the last ``result`` line
carries the reply text and the token usage.

``input_mode="text"`` sends the turn as plain text instead (a command that
takes no stream-json). Then a page image cannot be shown, and a turn that
needs one ends the case as could-not-run ``scan_needs_image``, never a read.

A reply that is not one JSON object of the two shapes is asked again once; a
second bad reply, a failed command, or an error result marks the adapter
``unusable`` (a code) and raises, and the rehearsal reports the case as
could-not-run, never as a clean read. Usage is token counts only; never
dollars, because a print-mode run on a subscription has no price here.
"""

from __future__ import annotations

import base64
import json
import shlex
import subprocess
from collections.abc import Callable, Sequence
from typing import Any

from workrunner.ports.model import ModelReply
from workrunner_adapters.kept import KeptReader

DEFAULT_COMMAND = (
    "claude",
    "-p",
    "--input-format",
    "stream-json",
    "--output-format",
    "stream-json",
    "--verbose",
    "--tools=",
    "--strict-mcp-config",
    "--no-session-persistence",
)
INPUT_MODES = ("stream-json", "text")
CALL_TIMEOUT_S = 900
Runner = Callable[[Sequence[str], str], str]
_IMAGE_TYPES = ((b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"))

REPLY_RULES = """\
Reply with exactly ONE JSON object and nothing else, either
{"tool_call": {"name": "<one of the tools above>", "input": {<its arguments>}}}
or, when you have everything the brief asks for,
{"finish": <the JSON value the brief describes>}"""
AGAIN = "Your last reply was not one JSON object of either shape. Reply again with only the JSON object."


class ModelUnusable(Exception):
    """The command could not give a usable reply; ``code`` says why."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _run(command: Sequence[str], stdin: str) -> str:
    done = subprocess.run(  # noqa: S603 - argv is the operator's --model-cmd or DEFAULT_COMMAND; no shell
        list(command), input=stdin, capture_output=True, text=True, timeout=CALL_TIMEOUT_S, check=False
    )
    if done.returncode != 0:
        raise ModelUnusable("command_failed")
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


def _result_of(obj: dict[str, Any]) -> tuple[str, dict[str, int]]:
    if obj.get("is_error"):
        raise ModelUnusable("model_error")
    found = obj.get("usage")
    usage: dict[str, Any] = found if isinstance(found, dict) else {}
    return str(obj["result"]), {k: int(usage.get(k) or 0) for k in ("input_tokens", "output_tokens")}


def unwrap(stdout: str) -> tuple[str, dict[str, int]]:
    """The reply text and token usage from stream-json lines, one json object, or plain text."""
    results = []
    for line in stdout.splitlines():
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and isinstance(obj.get("result"), str):
            results.append(obj)
    if results:
        return _result_of(results[-1])
    return stdout, {}


def image_type(data: bytes) -> str | None:
    return next((kind for magic, kind in _IMAGE_TYPES if data.startswith(magic)), None)


class CliModel:
    def __init__(
        self, *, command: str | None, kept: KeptReader, input_mode: str = "stream-json", run: Runner = _run
    ) -> None:
        if input_mode not in INPUT_MODES:
            raise ValueError(input_mode)
        self.command: tuple[str, ...] = tuple(shlex.split(command)) if command else DEFAULT_COMMAND
        self.kept = kept
        self.input_mode = input_mode
        self._run = run
        self.unusable = ""  # a could-not-run code once the adapter gives up

    def price(self, request: dict[str, Any]) -> int:
        return 0

    def call(self, idem_key: str, request: dict[str, Any]) -> ModelReply:
        try:
            return self._call(idem_key, request)
        except ModelUnusable as exc:
            self.unusable = exc.code
            raise
        except (OSError, subprocess.TimeoutExpired):
            self.unusable = "command_failed"
            raise

    def _call(self, idem_key: str, request: dict[str, Any]) -> ModelReply:
        blocks = self.render(idem_key, request)
        usage = {"input_tokens": 0, "output_tokens": 0}
        for attempt in range(2):
            turn = blocks if attempt == 0 else [*blocks, {"type": "text", "text": AGAIN}]
            text, used = unwrap(self._run(self.command, self.stdin(turn)))
            for k in usage:
                usage[k] += used.get(k, 0)
            reply = parse_reply(text)
            if reply is not None:
                return ModelReply(content=reply, cost_micros=0, usage=usage)
        raise ModelUnusable("malformed_reply")

    def stdin(self, blocks: list[dict[str, Any]]) -> str:
        """What the command reads: one stream-json user message, or the text alone."""
        if self.input_mode == "stream-json":
            return json.dumps({"type": "user", "message": {"role": "user", "content": blocks}}) + "\n"
        if any(b["type"] != "text" for b in blocks):
            raise ModelUnusable("scan_needs_image")
        return "\n\n".join(b["text"] for b in blocks)

    # -- the turn as content blocks ----------------------------------------------------------------

    def _shown(self, idem_key: str, result: dict[str, Any]) -> list[dict[str, Any]]:
        ref = result.get("ref")
        if not isinstance(ref, dict):
            return [{"type": "text", "text": f"Result: {json.dumps(result, sort_keys=True)}"}]
        data = self.kept(idem_key, ref)
        kind = image_type(data)
        if kind is not None:
            source = {"type": "base64", "media_type": kind, "data": base64.b64encode(data).decode("ascii")}
            return [
                {"type": "text", "text": f"Result: [{ref.get('name')}], the page image:"},
                {"type": "image", "source": source},
            ]
        try:
            return [{"type": "text", "text": f"Result: [{ref.get('name')}]\n{data.decode('utf-8')}"}]
        except UnicodeDecodeError:
            return [
                {
                    "type": "text",
                    "text": f"Result: [{ref.get('name')}: {len(data)} bytes that are neither text nor an image]",
                }
            ]

    def render(self, idem_key: str, request: dict[str, Any]) -> list[dict[str, Any]]:
        """The turn: the brief, the tools, everything so far, and the reply rules, as content blocks."""
        brief = request["brief"] if isinstance(request["brief"], str) else json.dumps(request["brief"], indent=1)
        lines = [brief, "Tools:"]
        lines += [
            f"- {t['name']}: {t['description']} Arguments: {json.dumps(t['input_schema'])}" for t in request["tools"]
        ]
        blocks: list[dict[str, Any]] = [{"type": "text", "text": "\n\n".join(lines)}]
        if request["messages"]:
            blocks.append({"type": "text", "text": "What happened so far:"})
        for m in request["messages"]:
            if "tool_call" in m:
                said = f"You called {m['tool_call']['name']} with {json.dumps(m['tool_call']['input'])}"
                blocks.append({"type": "text", "text": said})
            elif m.get("role") == "tool":
                blocks += self._shown(idem_key, m["result"])
            else:
                said = f"You replied, not in the required shape: {json.dumps(m.get('content'))[:500]}"
                blocks.append({"type": "text", "text": said})
        blocks.append({"type": "text", "text": REPLY_RULES})
        return blocks
