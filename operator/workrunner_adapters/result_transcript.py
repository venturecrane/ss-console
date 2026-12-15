"""The worker's transcripts, for result_check: whether a page was handed to the model as a picture, and whether
the run that made the result can be read at all.

Each worker run is ``<row>/worker-runs/worker-<n>.json`` (``claude -p --output-format json``, its ``session_id``); a
run cut off leaves only ``worker-<n>.given``. Its transcript is the copy ops-monitor-worker keeps beside it
(``transcript-<n>.jsonl``), else Claude Code's own under ``~/.claude/projects`` (``OPS_CLAUDE_PROJECTS``).
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

#: Where the worker's session transcripts are (Claude Code's own folder); a test seam.
PROJECTS_ENV = "OPS_CLAUDE_PROJECTS"
#: A worker run's name (``worker-<n>.json``, ``worker-<n>.given``); read-* and monitor-* runs are not the worker's.
WORKER = "worker-"


def _blocks(node: Any) -> Iterator[dict[str, Any]]:
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _blocks(v)
    elif isinstance(node, list):
        for v in node:
            yield from _blocks(v)


def _transcripts(run: Path) -> list[Path]:
    """A worker run's transcript: the copy ops-monitor-worker keeps beside the run, else Claude Code's own."""
    kept = run.parent / f"transcript-{run.stem.removeprefix(WORKER)}.jsonl"
    if kept.is_file():
        return [kept]
    sid = ""
    for line in run.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            got = json.loads(line).get("session_id") if line.startswith("{") else None
        except ValueError:
            got = None
        if isinstance(got, str) and re.fullmatch(r"[\w-]+", got):
            sid = got
            break
    root = Path(os.environ.get(PROJECTS_ENV) or Path.home() / ".claude" / "projects")
    return [*root.glob(f"*/{sid}.jsonl"), *root.glob(f"*/{sid}/**/*.jsonl")] if sid else []


def _picture(b: dict[str, Any]) -> bool:
    """A page handed to the model as a picture: an image block, or a PDF passed as a document block."""
    media = str(b["source"].get("media_type") or "") if isinstance(b.get("source"), dict) else ""
    return b.get("type") == "image" or (b.get("type") == "document" and media == "application/pdf")


def _scan(paths: list[Path]) -> bool:
    for path in paths:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if '"image"' not in line and '"document"' not in line:
                continue
            try:
                if any(_picture(b) for b in _blocks(json.loads(line))):
                    return True
            except ValueError:
                continue
    return False


def image_findings(home: Path, required: bool = False) -> tuple[list[dict[str, Any]], list[dict[str, Any]], bool]:
    """(findings, notes, whether every run's transcript was read). ``image_read``: a page read as a picture in any
    run. ``transcript_unread`` (when ``required``, a request row): the run that made this result, the latest, has
    no run record, session or transcript. An earlier run cut off with none is the note ``earlier_run_unread``."""
    folder = home / "worker-runs"
    found = {p.stem for p in [*folder.glob(f"{WORKER}*.json"), *folder.glob(f"{WORKER}*.given")]}
    stems = sorted(found, key=lambda n: (int(n[len(WORKER) :]) if n[len(WORKER) :].isdigit() else -1, n))
    findings, notes, read_all = [], [], bool(stems)
    for stem in stems:
        run = folder / f"{stem}.json"
        paths = _transcripts(run) if run.is_file() else []
        read_all &= bool(paths)
        if _scan(paths):
            findings = [{"code": "image_read"}]
        if not paths and stem != stems[-1]:
            notes.append({"code": "earlier_run_unread"})
    latest = folder / f"{stems[-1]}.json" if stems else None
    if required and (latest is None or not latest.is_file() or not _transcripts(latest)):
        findings.append({"code": "transcript_unread"})
    return findings, notes, read_all


__all__ = ["PROJECTS_ENV", "image_findings"]
