"""Whether this seat's mail goes through the control: ``off``, ``shadow`` or ``on``. The one reader.

Two things must both say ``on``. The seat's authored lane-proofs hold a ceiling (``request_control``), which a merge
publishes; and root on the seat records its own go (``lane-proof.sh <slug> control on``) in the runtime file beside
it. A ceiling of ``on`` with no go is ``shadow``, so no merge turns the control on. A go counts only while the
ceiling stays: the loop notes when it finds the ceiling lowered (:func:`note_lowered`), and an older go is then dead.

A file that is there and cannot be read is ``off`` and not ``sure``: nothing new is taken, and nothing that is held
is let go on the strength of it.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

OFF, SHADOW, ON = "off", "shadow", "on"
VALUES = (OFF, SHADOW, ON)
KEY = "request_control"
EVENT = "control"
#: Beside it: who reads an email's words for Intake, and what one read may cost. No program names a model of its own.
READER_KEY = "request_control_reader"

#: And what the work on one request may cost: the firm is asked nothing before it is spent.
REQUEST_KEY = "request_control_usd"

DIR_ENV = "SMD_LANE_PROOFS_DIR"
AUTHORED = "lane-proofs.yaml"
RUNTIME = "lane-proofs.runtime.json"
LOWERED = "control-lowered.json"
#: The commit at which the firm's workspace said it was ready (ready_seat.py).
WORKSPACE_READY = "control-workspace-ready.json"


@dataclass(frozen=True)
class Reader:
    model: str
    usd: float  # the most one email's read may cost


@dataclass(frozen=True)
class Reading:
    value: str
    sure: bool = True
    why: str = ""
    ceiling: str = OFF
    since: str = ""  # when root's last word was given
    #: These two are there whenever the ceiling is not off.
    reader: Reader | None = None
    request_usd: float | None = None


def folder(directory: Path | str | None = None) -> Path:
    if said := directory or os.environ.get(DIR_ENV):
        return Path(said)
    from shared.seat_layout import JOBS_RUN

    return Path(JOBS_RUN)


def ceiling(document: Any) -> str:
    """The authored ceiling. YAML reads a bare ``on`` or ``off`` as true or false."""
    said = document.get(KEY, OFF) if isinstance(document, dict) else None
    said = {True: ON, False: OFF}.get(said, said) if isinstance(said, bool) else said
    if said not in VALUES:
        raise ValueError(f"{KEY} is none of {VALUES}")
    return said


def reader(document: Any) -> Reader:
    said = document.get(READER_KEY) if isinstance(document, dict) else None
    model, usd = (said.get("model"), said.get("usd_per_read")) if isinstance(said, dict) else (None, None)
    if isinstance(model, str) and model.strip() and isinstance(usd, int | float) and usd is not True and usd > 0:
        return Reader(model.strip(), float(usd))
    raise ValueError(f"{READER_KEY} needs a model and a positive usd_per_read")


def request_usd(document: Any) -> float:
    usd = document.get(REQUEST_KEY) if isinstance(document, dict) else None
    if isinstance(usd, int | float) and usd is not True and usd > 0:
        return float(usd)
    raise ValueError(f"{REQUEST_KEY} needs a positive amount")


def _authored(at: Path) -> tuple[str, Reader | None, float | None]:
    import yaml

    path = at / AUTHORED
    if not path.is_file():
        return OFF, None, None
    document = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    most = ceiling(document)
    return (most, None, None) if most == OFF else (most, reader(document), request_usd(document))


def _last(at: Path) -> dict[str, Any]:
    path = at / RUNTIME
    if not path.is_file():
        return {}
    events = json.loads(path.read_text(encoding="utf-8"))["events"]
    return next((e for e in reversed(events) if isinstance(e, dict) and e.get("event") == EVENT), {})


def _lowered(at: Path) -> str:
    path = at / LOWERED
    return str(json.loads(path.read_text(encoding="utf-8"))["at"]) if path.is_file() else ""


def read(directory: Path | str | None = None) -> Reading:
    at = folder(directory)
    try:
        most, by, usd = _authored(at)
        if most == OFF:
            return Reading(OFF, why="not_authored")
        last = _last(at)
        said, since = last.get("value"), str(last.get("at") or "")
        if most == ON and said == ON and since > _lowered(at):
            return Reading(ON, ceiling=most, since=since, reader=by, request_usd=usd)
        why = "no_go_on_the_seat" if most == ON else ""
        return Reading(SHADOW, why=why, ceiling=most, since=since, reader=by, request_usd=usd)
    except Exception as exc:  # noqa: BLE001 - every unreadable shape is one answer, and it takes nothing new
        return Reading(OFF, sure=False, why=f"unreadable:{type(exc).__name__}")


def note_lowered(directory: Path | str | None = None) -> bool:
    """Kill a standing go whose ceiling was lowered, so that raising the ceiling again does not revive it."""
    at = folder(directory)
    seen = read(at)
    if not seen.sure or seen.ceiling == ON:
        return False
    try:
        last = _last(at)
        if last.get("value") != ON or str(last.get("at") or "") <= _lowered(at):
            return False
    except (OSError, ValueError, KeyError, TypeError):
        return False
    part = at / f".{LOWERED}.tmp"
    stamp = max(datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), str(last["at"]))
    part.write_text(json.dumps({"at": stamp}), encoding="utf-8")
    part.chmod(0o644)
    part.replace(at / LOWERED)
    return True


__all__ = [
    "EVENT",
    "KEY",
    "OFF",
    "ON",
    "READER_KEY",
    "REQUEST_KEY",
    "SHADOW",
    "WORKSPACE_READY",
    "Reader",
    "Reading",
    "ceiling",
    "folder",
    "note_lowered",
    "read",
    "reader",
    "request_usd",
]
