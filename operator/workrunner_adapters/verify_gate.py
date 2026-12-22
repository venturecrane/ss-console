"""The door from result_check to the independent read (result_verify.py): only where it is switched on, and never a
reason a check fails to finish. A tree without the reader, or with it off, writes check.json as before; a fault inside
the reader is the note ``verify_crashed`` with ``verify`` skipped, and the filing goes on as it did before the reader
existed."""

from __future__ import annotations

from pathlib import Path
from typing import Any

Answer = tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]


def verified(home: Path, row: dict[str, Any], result: dict[str, Any], files: list[Any], saved: Any,
             good: dict[str, list[Any]], bases: Any, replay: bool) -> Answer:  # fmt: skip
    """(findings, notes, skipped) of the independent read, called only once nothing else refuses."""
    try:
        from workrunner_adapters import result_verify
    except ImportError:
        return [], [], []
    try:
        if not result_verify.enabled():
            return [], [], []
        return result_verify.check(home, row, result, files, saved, good, bases, replay=replay)
    except Exception:  # noqa: BLE001 - a fault in the reader never blocks a filing; recorded as verify_crashed
        return [], [{"code": "verify_crashed"}], ["verify"]


__all__ = ["verified"]
