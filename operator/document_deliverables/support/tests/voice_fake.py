"""A test seat's answer to the ``voice`` read (voice_inputs.VoiceOps.op_voice): the record and the brief laid out
beside the examples, as the seat's own read lays them, for the attorney asked. Every value is invented."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from document_deliverables.library.by_hand import voice_inputs

#: The words of the invented voice brief.
SAID = "## THE VOICE (invented)\nWrite as the invented firm writes."


def answer(args: dict[str, Any], code: str = "no_attorney") -> dict[str, Any]:
    """The voice laid out in ``args["dest"]``: ``voice.txt`` and ``voice.json`` for ``args["whose"]``'s attorney."""
    dest = Path(args["dest"])
    dest.mkdir(parents=True, exist_ok=True)
    key = (args.get("whose") or {}).get("key") or None
    record = {"": {"attorney": key, "code": code, "firm": {}, "own": {}}}
    (dest / voice_inputs.RECORD).write_text(json.dumps(record), encoding="utf-8")
    (dest / voice_inputs.TEXT).write_text(SAID + "\n", encoding="utf-8")
    return {"ok": True, "finals": 0, "codes": [code]}


def laid(folder: Path, key: str | None = None, *, ago_s: float = 3600.0) -> None:
    """A voice laid out in ``folder`` for ``key``'s attorney, ``ago_s`` seconds ago: before any draft a test writes."""
    answer({"dest": str(folder), "whose": {"key": key} if key else {}})
    then = time.time() - ago_s
    for name in (voice_inputs.RECORD, voice_inputs.TEXT):
        os.utime(Path(folder) / name, (then, then))


def lead(home: Path, kind: str, key: str | None = None, *, ago_s: float = 3600.0) -> Path:
    """The lead's own ``library`` call for ``kind`` (row_library.library) in the row's ``home``: its choice record
    for ``key``'s attorney, the voice beside it and the first time the voice was laid (handed.LAID), ``ago_s`` ago."""
    from document_deliverables.support import handed

    folder = Path(home) / "library" / kind
    (folder / "examples").mkdir(parents=True, exist_ok=True)
    (folder / "examples" / "choice.json").write_text(json.dumps({"attorney": {"key": key} if key else {}}))
    laid(folder / "examples", key, ago_s=ago_s)
    kept = handed.laid_at(folder)
    kept[key or ""] = min(kept.get(key or "", time.time()), time.time() - ago_s)
    (folder / handed.LAID).write_text(json.dumps(kept))
    return folder


__all__ = ["SAID", "answer", "laid", "lead"]
