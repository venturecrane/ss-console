"""A stand-in runner whose model port answers direct calls (``Ctx.model``, ``Ctx.model_batch``), for the chronology's
direct route (packs/law_ca/chronology/direct.py), and a made-up matter of any size.

A direct call is answered by the same stand-in agents a session is (visit_support's ``_made``): the call's message
is read back into the input files it carries (each ``=== inputs/<name> ===`` block, a page picture by its kept
reference), the stand-in makes its answer files, and the reply is the one file the brief asks for. A call whose key
and request match one already answered replays it, as the runner's settled calls do, and is not counted as a new
call. Every name, date and value is invented.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from packs.law_ca.tests import visit_support as vs
from document_deliverables.runs.api import ModelReply
from document_deliverables.runs.ports.model import window_elapsed

#: What a stand-in direct call costs, in micros (a session costs chron_support's 1000).
CALL_MICROS = 400
_BLOCK = re.compile(r"^=== inputs/(.+?) ===\n?", re.S)


def _answer_name(system: str) -> str:
    found = re.search(r"write OUT/(\S+?), write no file", system)
    assert found, "a direct call's brief says which file its reply is"
    return found.group(1)


class DirectCtx(vs.Ctx):
    """visit_support's runner over a workspace that makes direct calls (``model_route``), with the firm's batch
    setting ``batch`` (the kind's stage names)."""

    def __init__(self, tmp: Path, batch: tuple[str, ...] = (), direct: bool = True, **over: Any) -> None:
        super().__init__(tmp, **over)
        self.route = {"direct": direct, "batch": list(batch)}
        #: Every new direct call, (key, request, batched), in order; the answers by key and request.
        self.model_calls: list[tuple[str, dict[str, Any], bool]] = []
        self.batches: list[list[str]] = []
        self.settled: dict[tuple[str, str], ModelReply] = {}
        self.replays = 0
        #: The keys a batch round answers ``window_elapsed`` (its window ran out): kept nowhere, as the runner
        #: keeps nothing for them, so the step's own later call is a direct one.
        self.window_out: Callable[[str], bool] = lambda _key: False

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "model_route":
            return dict(self.route)
        if target == "page_image":
            self.reads.append((target, query))
            path = self.tmp / f"image-{Path(query['file']).stem}-{query['page']}.png"  # a picture, as the seat's
            path.write_text(vs.page_text(query["file"], query["page"]))
            return {"path": str(path)}
        return super().read(target, query)

    def sessions(self) -> list[str]:
        """The keys of the agent sessions the job ran."""
        return [k for k, _ in self.calls]

    def model(self, call_key: str, request: dict[str, Any]) -> ModelReply:
        return self._model(call_key, request, batched=False)

    def model_batch(self, calls: list[tuple[str, dict[str, Any]]]) -> list[ModelReply]:
        self.batches.append([k for k, _ in calls])
        return [window_elapsed() if self.window_out(k) else self._model(k, q, batched=True) for k, q in calls]

    def _model(self, call_key: str, request: dict[str, Any], batched: bool) -> ModelReply:
        memo = (call_key, json.dumps(request, sort_keys=True))
        if memo in self.settled:
            self.replays += 1
            return self.settled[memo]
        self.model_calls.append((call_key, request, batched))
        kept = self.files_of(request)
        self.given[call_key] = kept
        made = self._made(call_key, kept) if len(request["messages"]) == 1 else self._turn(call_key)
        data = made[_answer_name(request["system"])]
        data = json.loads(data) if isinstance(data, bytes) else data
        reply = ModelReply({"text": json.dumps(data), "json": data, "stop_reason": "end_turn"}, CALL_MICROS, {})
        self.settled[memo] = reply
        return reply

    def _turn(self, call_key: str) -> dict[str, Any]:
        """A second turn on a call's pages: the gap task, which the stand-in fact reader leaves nothing for."""
        for prefix, answer in self.over.items():
            if call_key.startswith(prefix):
                return answer({}) if callable(answer) else answer
        assert call_key.startswith("gap:"), call_key
        return {"rows.json": {"rows": []}}

    def files_of(self, request: dict[str, Any]) -> dict[str, bytes]:
        """The input files a direct call's first message carries, by name."""
        out: dict[str, bytes] = {}
        name = ""
        for b in request["messages"][0]["content"]:
            if b["type"] == "image":
                out[name] = self.blobs[b["kept"]["sha256"]]
                continue
            m = _BLOCK.match(b["text"])
            assert m, "every input is under its file's line"
            name = m.group(1)
            if b["text"][m.end() :] or b["text"].endswith("\n"):
                out[name] = b["text"][m.end() :].encode()
        return out

    def full_reads(self, text: str) -> list[str]:
        """The keys of the new direct calls that sent ``text`` as a first reading (not a cached follow-up turn)."""
        return [k for k, q, _b in self.model_calls if len(q["messages"]) == 1
                and any(text in b.get("text", "") for b in q["messages"][0]["content"])]  # fmt: skip


def big_matter(visits: int, pages_per_visit: int, pictures_every: int, prefix: str = "Clinic", year: int = 2025) -> tuple[dict[Any, str], set[Any], dict[Any, list[dict[str, Any]]]]:  # fmt: skip
    """A made-up matter of ``visits`` visits of ``pages_per_visit`` pages each, one file per visit, every
    ``pictures_every``-th page a picture with no text layer: (each page's text, the picture pages, its facts)."""
    texts: dict[Any, str] = {}
    pictures: set[Any] = set()
    facts: dict[Any, list[dict[str, Any]]] = {}
    n = 0
    for v in range(visits):
        name = f"{prefix}_{v:02d}_Notes.pdf"
        day = f"{(v % 12) + 1:02d}/{(v % 27) + 1:02d}/{year}"
        for p in range(1, pages_per_visit + 1):
            n += 1
            head = f"{vs.DESERT}\nDaily Treatment Notes{' (continued)' if p > 1 else ''}\n{vs.BANNER}\n"
            date = f"Date of Service: {day}\n" if p == 1 else ""
            texts[(name, p)] = f"{head}{date}Exercise item {n} reviewed for {n % 50 + 5} minutes."
            facts[(name, p)] = [{"cat": "treatment", "fact": f"exercise item {n} reviewed", "value": ""}]
            if n % pictures_every == 0 and p > 1:
                pictures.add((name, p))
    return texts, pictures, facts


def lay_out_big(folder: Path, texts: dict[Any, str], pictures: set[Any]) -> None:
    """``big_matter``'s records folder as the seat lays it out (visit_support ``lay_out``'s shape)."""
    files: dict[str, list[dict[str, Any]]] = {}
    for (name, n), text in texts.items():
        stem = f"{Path(name).stem}-{n}.txt"
        (folder / stem).write_text(text)
        page: dict[str, Any] = {"page": n, "has_text_layer": True, "text": stem}
        if (name, n) in pictures:
            page = {"page": n, "has_text_layer": False, "text": None, "image": stem}
        files.setdefault(name, []).append(page)
    for old in folder.glob("Northgate*"):
        old.unlink()
    for old in folder.glob("Desert*"):
        old.unlink()
    manifest = {"files": [{"file": f, "page_count": len(ps), "pages": ps} for f, ps in files.items()]}
    (folder / "manifest.json").write_text(json.dumps(manifest))
