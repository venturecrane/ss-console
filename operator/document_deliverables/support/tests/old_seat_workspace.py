"""The workspace's half of test_negotiation_old_seat.py, run as a program in the interpreter of a tree that holds one
version of the workspace: that version's own layout, steps and delivery (negotiation_sitting.py, the kind's task.py)
over a seat's plan, the model's answers supplied, at $0.

stdin, one run: ``plan``, ``task``, ``cap`` (what the task may spend, in micros), ``entries`` (what a reader lists of a
matter's papers), ``dead`` (model calls that answer nothing), ``bad`` (matters whose readers answer no lists),
``pause`` (stop once this many calls are paid) and ``held`` (a file with a paused run to take up, and to leave one in).
stdin with ``caps``: only what each cap plans."""

from __future__ import annotations

import hashlib
import json
import pickle
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from document_deliverables.runs.api import Done, Retry
from document_deliverables.runs.ports.model import ModelReply
from document_deliverables.support import negotiation_sitting as sitting
from packs.law_ca.negotiation import batches, task

LOOK_MICROS, READ_MICROS = 700, 9_000


class Ctx:
    """One run: the real doorway, kept files by sha256, and a model that answers a settled call as it did before."""

    def __init__(self, doorway: Any, ask: dict[str, Any], held: dict[str, Any] | None) -> None:
        self.door, self.ask = doorway, ask
        self.kept_in: dict[str, Any] = held or {"files": {}, "results": {}, "calls": []}

    def inputs(self) -> dict[str, Any]:
        return {"job": self.ask["task"], "cap_left_micros": self.ask["cap"]}

    def read(self, target: str, query: dict[str, Any]) -> Any:
        return self.door.read(target, query)

    def keep(self, name: str, data: bytes) -> dict[str, Any]:
        sha = hashlib.sha256(data).hexdigest()
        self.kept_in["files"][sha] = data
        return {"name": name, "sha256": sha, "size": len(data)}

    def kept(self, ref: dict[str, Any]) -> bytes:
        return self.kept_in["files"][ref["sha256"]]

    def result_of(self, step: str) -> Any:
        return self.kept_in["results"][step]

    def should_pause(self) -> bool:
        return self.ask.get("pause") is not None and len(self.kept_in["calls"]) >= self.ask["pause"]

    def effect(self, verb: str, _target: str, payload: dict[str, Any]) -> None:
        self.door.perform("once", verb, "seat", payload)

    def model(self, key: str, request: dict[str, Any]) -> ModelReply:
        settled = {k: q for k, q, _a in self.kept_in["calls"]}
        if key not in settled:
            self.kept_in["calls"].append((key, request, self._answer(key, request)))
        assert settled.get(key, request) == request, f"{key} was paid for with another request"
        content = next(a for k, _q, a in self.kept_in["calls"] if k == key)
        return ModelReply(content=content, cost_micros=LOOK_MICROS if key.startswith("look") else READ_MICROS)

    def _answer(self, key: str, request: dict[str, Any]) -> dict[str, Any]:
        """What the model says, from the words of the request alone, so each version's is the same."""
        if key in (self.ask.get("dead") or []):
            return {"error": "OverloadedError"}
        blocks = [b["text"].partition("\n")[::2] for b in request["messages"][0]["content"]]
        files = {n.removeprefix("=== inputs/").removesuffix(" ==="): t for n, t in blocks}
        if key.startswith("look"):
            asked = json.loads(files["emails.json"])
            said: Any = {"emails": [{"n": e["n"], "moves": "will not pay" in e["email"]}
                                    for e in asked if "No answer is given" not in e["email"]]}  # fmt: skip
            return {"json": said, "stop_reason": "end_turn"}
        index = json.loads(files["index.json"])
        (mid,) = {e["matter"] for e in index}
        entry = self.ask["entries"][mid]
        source = entry["sources"][0]
        at = [{"doc": e["doc"], "message": source["message"]} for e in index if source["says"] in files[e["file"]]]
        matter = {"matter": mid, "events": [{**entry, "sources": at}] if at else [], "set_aside": []}
        return {"json": {"matters": [] if mid in (self.ask.get("bad") or []) else [matter]}, "stop_reason": "end_turn"}


class Sitting(SimpleNamespace):
    """What the kind's pieces use of a sitting; the seat's answers are the plan, and a yes to what is delivered."""

    def seat(self, op: str, ask: dict[str, Any]) -> dict[str, Any]:
        if op == "negotiation_plan":
            return {"ok": True, **self.plan}
        self.sent.append(ask)
        return {"ok": True, "digest": "d", "plan": "p"}

    def cents(self) -> int:
        return 7


def _caps(ctx: Ctx, caps: list[int]) -> list[Any]:
    """Under each cap: what is looked at, what is read and what waits."""
    out: list[Any] = []
    for cap in caps:
        ctx.ask["cap"] = cap
        got = task.run_step("documents", ctx)  # type: ignore[arg-type]
        if not isinstance(got, Done):
            out.append([type(got).__name__])
            continue
        looks = [fid for call in got.result["emails"] for fid in call["file_ids"]]
        read = [e["file_id"] for b in got.result["batches"] for e in b["index"]]
        out.append([looks, read, [d["file_id"] for d in got.result["documents"] if "later" in d]])
    return out


def _steps(ctx: Ctx) -> str:
    results = ctx.kept_in["results"]
    for step in ("documents", "read", "stage"):
        if step in results:
            continue
        got = task.run_step(step, ctx)  # type: ignore[arg-type]
        if isinstance(got, Retry):
            return "paused"
        if not isinstance(got, Done):
            return f"stopped: {got.stop_code}"
        results[step] = json.loads(json.dumps(got.result))  # as the runner saves it
    return "done"


def main() -> None:
    ask = json.load(sys.stdin)
    held = Path(ask["held"]) if ask.get("held") else None
    with tempfile.TemporaryDirectory() as home:
        s = Sitting(home=Path(home), task_id=ask["task"], plan=ask["plan"], route={"direct": True}, sent=[], env={})
        assert sitting.lay_out(s) is None  # type: ignore[arg-type]
        before = pickle.loads(held.read_bytes()) if held and held.is_file() else None  # the test's own file
        ctx = Ctx(sitting.doorway(s), ask, before)  # type: ignore[arg-type]
        said: dict[str, Any] = {"at": [sitting.__file__, task.__file__]}
        if "caps" in ask:
            laid = json.loads((Path(home) / sitting.DOCUMENTS / "documents.json").read_text())
            room = task.BATCH_CHARS - len(json.dumps(laid["about"], ensure_ascii=False))
            sizes = [[batches.size_of(c) for c in batches.calls_of(m, room)] for m in batches.matters_of(laid["documents"])]  # fmt: skip
            costs = [batches.estimate_micros(each, laid["readers"]) for each in sizes]
            print(json.dumps({**said, "costs": costs, "caps": _caps(ctx, ask["caps"])}))
            return
        said["ended"] = _steps(ctx)
        said["calls"] = [[k, q] for k, q, _a in ctx.kept_in["calls"]]
        said["results"] = ctx.kept_in["results"]
        if said["ended"] == "done":
            assert sitting.deliver(s) == "delivered"  # type: ignore[arg-type]
            said["record"] = s.sent[0]["record"]
        if held:
            held.write_bytes(pickle.dumps(ctx.kept_in))
        print(json.dumps(said))


if __name__ == "__main__":
    main()
