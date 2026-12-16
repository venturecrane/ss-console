"""The firm's drafting switches, read from its seat once per job (mixed into seat_calls ``RealSeat``).

``drafting_levers``: one read-only program on the seat, root, in the jobs venv: the ``levers`` section of the
firm's ``drafting-firm.yaml`` (runners/jobs/jobs/drafting/levers.py), each switch its value or the default, and
its ``response_scope`` and name (the patterns its jobs sort files by and its own rules for exhibit pages; row_tools'
bill rule and exhibits read them, exhibit_tool.py).
A seat whose jobs runner predates the switches, or holds no drafting settings, answers the defaults, so the
route runs as built. seat_job.py ``lay_out`` writes the answer beside the job's inputs as ``levers.json``
once, before the inputs are marked ready, so a job keeps the values it was planned with; the document job
reads it through the Doorway (packs/law_ca/documents/levers.py).

How a firm flips one: change ``levers`` in its ``drafting-firm.yaml`` (the engagements vault,
``vaults/<slug>/drafting/``), which reaches the seat with the vault, never with a release. Jobs planned after
that read the new value.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

#: The file a job's inputs carry the switches in, and the Doorway read that serves its path.
NAME = "levers.json"
TARGET = "levers"
#: The defaults, the same as the jobs runner's (runners/jobs/jobs/drafting/levers.py ``DEFAULTS``).
DEFAULTS = {"check_scope": "full", "fill_marks": "on"}

#: Run on the seat in the jobs venv (``JOBS_PYTHON``), root, read only. Prints one JSON document after the
#: sentinel; any failure to read the firm's settings is the defaults, said so.
LEVERS_SCRIPT = """
import json, sys
sentinel = sys.argv[1]
try:
    from jobs.drafting import firm, levers
    data = firm.load(None).data
    got, scope, source = levers.of(data), data.get("response_scope"), "firm"
    name = (data.get("firm") or {}).get("display_name")
except Exception as exc:
    got, scope, name, source = None, None, None, type(exc).__name__
print(sentinel + json.dumps({"ok": True, "levers": got, "response_scope": scope, "firm_name": name, "from": source}))
"""


def normal(raw: Any) -> dict[str, str]:
    """The switches as a job uses them: each a value the job knows, else its default."""
    got = raw if isinstance(raw, dict) else {}
    out = dict(DEFAULTS)
    if got.get("check_scope") in ("cited", "full"):
        out["check_scope"] = str(got["check_scope"])
    if got.get("fill_marks") in ("on", "off"):
        out["fill_marks"] = str(got["fill_marks"])
    return out


def write(inputs: Path, answer: dict[str, Any]) -> Path:
    """The job's switches beside its inputs, from the seat's answer (the defaults when it gave none)."""
    path = inputs / NAME
    path.write_text(json.dumps(normal(answer.get("levers")), sort_keys=True), encoding="utf-8")
    return path


class DraftingLeverOps:
    """The seat op; mixed into RealSeat, which supplies ``_root``, ``_payload`` and ``layout``."""

    layout: dict[str, str]

    def op_drafting_levers(self) -> dict[str, Any]:
        from workrunner_adapters.seat_calls import SENTINEL

        argv = [self.layout["JOBS_PYTHON"], "-I", "-c", LEVERS_SCRIPT, SENTINEL]
        return self._payload(self._root(argv).stdout)  # type: ignore[attr-defined]
