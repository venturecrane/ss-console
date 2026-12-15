"""The firm's drafting switches as a job reads them: each part of the 2026-12-11 cost build that could change
what the firm receives can be turned back for one firm by its settings, never by a release.

- ``check_scope``: ``full`` (the default: the check is handed the whole prepared set, as the drafter is) or
  ``cited`` (the check reads only the pages the draft cites, prepared.py ``cited_reads``). Narrowing the check
  needs a measurement first (the seat monitor, 2026-12-11), so a firm opts into ``cited``.
- ``fill_marks``: ``on`` (code types served requests and the firm's own paragraphs, fill.py) or ``off`` (the
  drafter writes those passages itself, as before).

Read through the Doorway's ``levers`` read: the file the workspace wrote beside the job's inputs when it laid
them out, once (workrunner_adapters/drafting_levers.py, from the ``levers`` section of the firm's
``drafting-firm.yaml`` on its seat). So a job keeps the values it was planned with. No such read, or an
unreadable file (a rehearsal, a job laid out before the switches), is the defaults.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from workrunner.api import Ctx

DEFAULTS = {"check_scope": "full", "fill_marks": "on"}
VALUES = {"check_scope": ("cited", "full"), "fill_marks": ("on", "off")}


def read(ctx: Ctx) -> dict[str, str]:
    """The job's switches as it was planned with them, each its default where the file does not say."""
    try:
        found = ctx.read("levers", {"matter": ctx.inputs()["matter"]})
        raw: Any = json.loads(Path(str(found["path"])).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - no switches laid out: the defaults
        raw = {}
    got = raw if isinstance(raw, dict) else {}
    return {k: str(got[k]) if got.get(k) in VALUES[k] else v for k, v in DEFAULTS.items()}


def full_check(ctx: Ctx) -> bool:
    return read(ctx)["check_scope"] == "full"


def marks_on(ctx: Ctx) -> bool:
    return read(ctx)["fill_marks"] == "on"
