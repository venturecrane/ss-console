"""The plug-in side of one step attempt: ``python -m document_deliverables.runs.core.child``.

The runner never runs step code. It starts this process per attempt, writes
one JSON line naming the plug-in and the step, and then answers every Ctx call
the step makes, one JSON line each way. This process imports only
``document_deliverables.runs.api``, the registry's loader and the plug-in, so a later privilege
drop or memory cap on it needs no change to the interface.

The real stdout is kept for the protocol and ``sys.stdout`` is pointed at
stderr, so a ``print`` in a plug-in cannot corrupt a reply. A thread watches
the parent: if the runner dies (a kill), this process exits rather than run on.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import sys
import threading
import time
from pathlib import Path
from typing import IO, Any

from document_deliverables.runs.api import (
    CheckVerdict,
    MAX_KEPT_BYTES,
    CostLimitReached,
    KeptRef,
    LeaseLost,
    ModelReply,
    StopRequested,
    WorkDeferred,
    outcome_to_wire,
)
from document_deliverables.runs.core.registry import load_plugin
from document_deliverables.runs.ports.kept import PIECE_BYTES

_RAISES = {
    "cost_limit": CostLimitReached,
    "stop": StopRequested,
    "lease_lost": LeaseLost,
    "deferred": WorkDeferred,
}


class StepCallRefused(Exception):
    """The runner refused a Ctx call (an undeclared read, an undeclared verb)."""


class _Pipe:
    def __init__(self, reader: IO[str], writer: IO[str]) -> None:
        self._reader, self._writer = reader, writer

    def call(self, op: str, **args: Any) -> Any:
        self._writer.write(json.dumps({"op": "ctx", "name": op, "args": args}) + "\n")
        self._writer.flush()
        line = self._reader.readline()
        if not line:
            os._exit(3)  # the runner is gone; there is nobody to finish this step for
        reply = json.loads(line)
        if "raise" in reply:
            raise _RAISES[reply["raise"]](reply.get("detail", ""))
        if "error" in reply:
            raise StepCallRefused(reply["error"])
        return reply["ok"]


class _Library:
    def __init__(self, pipe: _Pipe) -> None:
        self._pipe = pipe

    def examples(self, document_kind: str) -> list[dict[str, Any]]:
        return self._pipe.call("library.examples", document_kind=document_kind)

    def read(self, doc_id: str) -> dict[str, Any]:
        return self._pipe.call("library.read", doc_id=doc_id)


class PipeCtx:
    """The Ctx a plug-in receives. Every method is one round trip to the runner."""

    def __init__(self, pipe: _Pipe) -> None:
        self._pipe = pipe
        self.library = _Library(pipe)

    def inputs(self) -> dict[str, Any]:
        return self._pipe.call("inputs")

    def result_of(self, step_id: str) -> Any:
        return self._pipe.call("result_of", step_id=step_id)

    def answer(self, question_code: str) -> str | None:
        return self._pipe.call("answer", code=question_code)

    def clearance(self) -> str | None:
        return self._pipe.call("clearance")

    def second_note(self) -> dict[str, Any] | None:
        return self._pipe.call("second_note")

    def saved(self) -> Any:
        return self._pipe.call("saved")

    def save(self, value: Any) -> None:
        self._pipe.call("save", value=value)

    def model(self, call_key: str, request: dict[str, Any]) -> ModelReply:
        return ModelReply.from_wire(self._pipe.call("model", call_key=call_key, request=request))

    def model_batch(self, calls: list[tuple[str, dict[str, Any]]]) -> list[ModelReply]:
        wire = [{"call_key": key, "request": request} for key, request in calls]
        return [ModelReply.from_wire(r) for r in self._pipe.call("model_batch", calls=wire)]

    def work(
        self,
        call_key: str,
        brief: str,
        *,
        reads: list[Any],
        timeout_s: int,
        max_cost_micros: int | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {"call_key": call_key, "brief": brief, "reads": reads, "timeout_s": timeout_s}
        if max_cost_micros is not None:
            args["max_cost_micros"] = max_cost_micros
        if model is not None:
            args["model"] = model
        reply = self._pipe.call("work", **args)
        return dict(ModelReply.from_wire(reply).content)

    def effect(self, key: str, target: str, payload: dict[str, Any]) -> None:
        self._pipe.call("effect", key=key, target=target, payload=payload)

    def read(self, target: str, query: dict[str, Any]) -> Any:
        return self._pipe.call("read", target=target, query=query)

    def keep(self, name: str, data: bytes) -> KeptRef:
        if not isinstance(data, bytes | bytearray):
            raise TypeError("keep takes bytes")
        if len(data) > MAX_KEPT_BYTES:
            raise ValueError(f"a kept file is at most {MAX_KEPT_BYTES} bytes")
        view, extra = memoryview(data), {}
        if len(data) > PIECE_BYTES:  # in pieces: the runner never holds more than one at a time
            part, offset = secrets.token_hex(16), 0
            while len(data) - offset > PIECE_BYTES:
                piece = _b64(view[offset : offset + PIECE_BYTES])
                offset = int(self._pipe.call("keep.piece", part=part, offset=offset, data=piece))
            view, extra = view[offset:], {"part": part, "offset": offset}
        ref = self._pipe.call("keep", name=name, data=_b64(view), **extra)
        return {"name": str(ref["name"]), "sha256": str(ref["sha256"]), "size": int(ref["size"])}

    def scratch(self) -> str:
        return str(self._pipe.call("scratch"))

    def keep_file(self, name: str, file: str) -> KeptRef:
        ref = self._pipe.call("keep_file", name=name, file=file)
        return {"name": str(ref["name"]), "sha256": str(ref["sha256"]), "size": int(ref["size"])}

    def kept(self, ref: KeptRef) -> bytes:
        size = int(ref.get("size") or 0)
        if size <= PIECE_BYTES:
            return base64.b64decode(self._pipe.call("kept", ref=dict(ref)), validate=True)
        whole = bytearray()
        while len(whole) < size:
            piece = base64.b64decode(self._pipe.call("kept", ref=dict(ref), offset=len(whole)), validate=True)
            if not piece:
                break
            whole += piece
        if len(whole) != size or hashlib.sha256(whole).hexdigest() != ref.get("sha256"):
            raise StepCallRefused(f"kept file {str(ref.get('sha256'))[:12]} no longer matches its reference")
        return bytes(whole)

    def should_pause(self) -> bool:
        return bool(self._pipe.call("should_pause"))

    def now(self) -> float:
        return float(self._pipe.call("now"))


def _b64(data: bytes | memoryview) -> str:
    return base64.b64encode(data).decode("ascii")


def run(plugin: Any, step: str, check: bool, ctx: PipeCtx) -> dict[str, Any]:
    """Run the step (and its check) and return the outcome in wire form. Never raises."""
    try:
        wire = outcome_to_wire(plugin.run_step(step, ctx))
        if wire["type"] == "done" and check:
            verdict = plugin.check_step(step, ctx, wire["result"])
            if not isinstance(verdict, CheckVerdict):
                raise TypeError("check_step must return a CheckVerdict")
            wire["verdict"] = {"ok": verdict.ok, "detail": verdict.detail}
        return wire
    except CostLimitReached:
        return {"type": "raised", "what": "cost_limit"}
    except StopRequested:
        return {"type": "raised", "what": "stop"}
    except LeaseLost:
        return {"type": "raised", "what": "lease_lost"}
    except WorkDeferred:
        return {"type": "raised", "what": "deferred"}
    except Exception as exc:  # noqa: BLE001 - a plug-in's own error is reported as an outcome; the runner counts the attempt
        detail = f"{type(exc).__name__}: {exc}"
        # The step's log is this process's stderr: what failed it is read there, never in the runner's tables.
        print(f"step {step} failed: {detail}", file=sys.stderr, flush=True)
        return {"type": "error", "detail": detail}


def _watch_parent() -> None:
    parent = os.getppid()

    def watch() -> None:
        while os.getppid() == parent:
            time.sleep(0.5)
        os._exit(4)

    threading.Thread(target=watch, daemon=True).start()


def main() -> int:
    protocol_out = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)  # anything written to fd 1 from here on, even by C code, lands on stderr
    sys.stdout = sys.stderr
    _watch_parent()
    start = json.loads(sys.stdin.readline())
    plugin = load_plugin(Path(start["plugin"]), start["module"])
    outcome = run(plugin, start["step"], bool(start["check"]), PipeCtx(_Pipe(sys.stdin, protocol_out)))
    protocol_out.write(json.dumps({"op": "outcome", "outcome": outcome}) + "\n")
    protocol_out.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
