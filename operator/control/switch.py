"""The switch: ``workspaces.<slug>.monitor.control`` in ops-machine/workspaces.json, read as ``monitor.verify`` is
(workrunner_adapters/check_questions.py). Exactly true is on; absent, unreadable or anything else is off, and the
live route runs."""

from __future__ import annotations

from pathlib import Path

from workrunner_adapters import check_questions


def on(slug_file: Path | None = None, workspaces: Path | None = None) -> bool:
    return check_questions._monitor(slug_file, workspaces).get("control") is True


__all__ = ["on"]
