"""The firm's switches for its workspace drafting route: ``levers`` in ``drafting-firm.yaml`` (OPTIONAL).

Each turns back one part of the 2026-12-11 drafting cost build for one firm, by a change to its settings and
never a release (the same shape as the chronology's ``levers.chron_route`` in ``medchron-firm.yaml``):

    levers:
      check_scope: full    # full: the check reads the whole prepared set; cited: only the pages the draft cites
      fill_marks: on       # on: code types served requests and the firm's own paragraphs; off: the drafter does

Absent, or a key absent, means the default (``full``, ``on``). ``full`` is the default because narrowing the
check to the cited pages needs a measurement first (the seat monitor, 2026-12-11): ``cited`` is opted into.
The workspace reads them once, when a job's inputs are laid out (workrunner_adapters/drafting_levers.py, seat_job.py ``lay_out``), and a job keeps the
values it was planned with. A wrong value is refused when the firm's settings are checked, so a mistyped
switch never silently means the default.
"""

from __future__ import annotations

from typing import Any

KEY = "levers"
CHECK_SCOPES = ("cited", "full")
FILL_MARKS = ("on", "off")
DEFAULTS = {"check_scope": "full", "fill_marks": "on"}


def _fill(value: Any) -> Any:
    """YAML 1.1 reads a bare on/off as true/false: both spellings mean the same switch."""
    return {True: "on", False: "off"}.get(value, value) if isinstance(value, bool) else value


def validate(body: Any) -> list[str]:
    if not isinstance(body, dict):
        return [f"{KEY}: expected a map"]
    out = [f"{KEY}.{k}: unknown key (expected {sorted(DEFAULTS)})" for k in body if k not in DEFAULTS]
    if "check_scope" in body and body["check_scope"] not in CHECK_SCOPES:
        out.append(f"{KEY}.check_scope: expected one of {list(CHECK_SCOPES)}")
    if "fill_marks" in body and _fill(body["fill_marks"]) not in FILL_MARKS:
        out.append(f"{KEY}.fill_marks: expected one of {list(FILL_MARKS)}")
    return out


def of(data: dict[str, Any]) -> dict[str, str]:
    """The firm's switches, each its value or the default."""
    raw = data.get(KEY)
    body: dict[str, Any] = raw if isinstance(raw, dict) else {}
    got = {k: _fill(body[k]) for k in DEFAULTS if k in body}
    return {**DEFAULTS, **{k: str(v) for k, v in got.items()}}
