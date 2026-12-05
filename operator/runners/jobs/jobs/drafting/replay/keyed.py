"""Model calls in a rehearsal answered by KEY: a named stage and the words its
question must hold, from a supplied answers file. $0; never the vendor.

WHY (rule keeper R2, 2026-12-04). A recording answers exactly the call it was
made for (``recorded.request_sha``). When a change alters what one stage asks
(the grid is offered the exhibit letters of a plan it never saw before), every
saved recording of that stage stops matching and the rehearsal ends
``NeedsModelCall`` before it reaches the code the change is about. A keyed
answer lets the rehearsal go on past that call, at a price stated every time:

* a call a recording answers is answered by it, as before (that is proof);
* else a keyed answer for the call's stage whose ``contains`` words are ALL in
  the call's question answers it, and is counted as KEYED;
* else the call stops with ``NeedsModelCall``, as before.

A keyed answer is a fixture, not the model: the rehearsal that used one states
"<stage> unproven" (:func:`unproven`), so a run that passed on keyed answers is
never read as proof that the model answers that way.

The answers file is JSON lines, or one JSON object ``{"answers": [...]}``::

    {"id": "c6-22 grid", "stage": "rulebook-grid", "contains": ["REQUEST FOR PRODUCTION NO. 1"], "text": "<reply>"}

Two answers that both fit one call are refused (:class:`KeyedAmbiguous`): which
one the rehearsal used would be a guess.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from .recorded import NeedsModelCall, RecordedClient, request_sha


class KeyedAmbiguous(NeedsModelCall):
    """More than one keyed answer fits a call: the rehearsal stops, as for a missing recording."""

    def __init__(self, stage: str, sha: str, ids: list[str]) -> None:
        super().__init__(stage, sha)
        self.args = (f"{len(ids)} keyed answers fit one {stage or 'unnamed stage'} call: {', '.join(ids)}",)
        self.ids = ids


class KeyedFileError(ValueError):
    """The answers file cannot be read as keyed answers."""


def _row(raw: Any, n: int) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise KeyedFileError(f"answer {n}: not an object")
    stage, text, contains = raw.get("stage"), raw.get("text"), raw.get("contains")
    if not isinstance(stage, str) or not stage.strip():
        raise KeyedFileError(f"answer {n}: no stage named")
    if not isinstance(text, str):
        raise KeyedFileError(f"answer {n}: no text")
    if not isinstance(contains, list) or not contains or not all(isinstance(c, str) and c for c in contains):
        raise KeyedFileError(f"answer {n}: 'contains' must list the words its question holds")
    return {"id": str(raw.get("id") or f"answer {n}"), "stage": stage, "contains": list(contains), "text": text}


def load(path: Path) -> list[dict[str, Any]]:
    """The keyed answers in ``path``; a file that does not read is refused, never half used."""
    body = Path(path).read_text(encoding="utf-8")
    try:
        whole = json.loads(body)
    except json.JSONDecodeError:
        whole = None
    if isinstance(whole, dict) and "answers" in whole:
        raws = whole["answers"]
        if not isinstance(raws, list):
            raise KeyedFileError("an answers object must hold a list under 'answers'")
    else:  # JSON lines (one line alone also reads as one object: it is one answer)
        raws = []
        for i, line in enumerate(body.splitlines(), 1):
            if not line.strip():
                continue
            try:
                raws.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise KeyedFileError(f"line {i}: not JSON ({exc.msg})") from None
    return [_row(r, n) for n, r in enumerate(raws, 1)]


def question(params: dict[str, Any]) -> str:
    """Everything the call asks the model to read: the system and every text part of every message."""
    out = [str(params.get("system") or "")]
    for m in params.get("messages") or []:
        content = m.get("content") if isinstance(m, dict) else None
        if isinstance(content, str):
            out.append(content)
        elif isinstance(content, list):
            out += [str(b.get("text") or "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
    return "\n".join(out)


@dataclass
class KeyedClient(RecordedClient):
    """A recorded client that also answers from keyed answers (module docstring)."""

    answers: list[dict[str, Any]] = field(default_factory=list)
    #: Every call a keyed answer answered: stage, sha and the answer's id, in order.
    keyed: list[dict[str, Any]] = field(default_factory=list)

    def _msg(self, params: dict[str, Any]) -> Any:
        sha = request_sha(params)
        if sha in self.recordings:
            return super()._msg(params)
        asked = question(params)
        fits = [a for a in self.answers if a["stage"] == self.stage and all(c in asked for c in a["contains"])]
        if not fits:
            return super()._msg(params)  # no recording and no keyed answer: NeedsModelCall, recorded in ``needed``
        self.calls.append((self.stage, sha))
        if len(fits) > 1:
            self.needed.append({"stage": self.stage, "sha": sha, "model": params.get("model"), "ambiguous": True})
            raise KeyedAmbiguous(self.stage, sha, [a["id"] for a in fits])
        self.keyed.append({"stage": self.stage, "sha": sha, "id": fits[0]["id"]})
        usage = SimpleNamespace(input_tokens=0, output_tokens=0, cache_read_input_tokens=0,
                                cache_creation_input_tokens=0)  # fmt: skip
        content = [SimpleNamespace(type="text", text=fits[0]["text"])]
        return SimpleNamespace(content=content, stop_reason="end_turn", usage=usage)


def unproven(keyed: list[dict[str, Any]]) -> list[str]:
    """The stages a keyed answer stood in for, each once, in order of first use."""
    return list(dict.fromkeys(str(k["stage"]) for k in keyed))


#: A stage as a rehearsal's report names it ("grid unproven").
LABELS = {"rulebook-grid": "grid"}


def label(stage: str) -> str:
    return LABELS.get(stage, stage)


__all__ = ["LABELS", "KeyedAmbiguous", "KeyedClient", "KeyedFileError", "label", "load", "question", "unproven"]
