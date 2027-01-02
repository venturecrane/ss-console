"""The firm's drafting switches, read from its seat (mixed into seat_calls ``RealSeat``).

``drafting_levers``: one read-only program on the seat, root, in the tasks venv: the ``levers`` section of the
firm's ``drafting-firm.yaml`` (runners/tasks/tasks/drafting/levers.py), each switch its value or the default, and
its ``response_scope`` and name (the patterns its tasks sort files by and its own rules for exhibit pages; row_tools'
bill rule and exhibits read them, exhibit_tool.py).
A seat whose task runner predates the switches, or holds no drafting settings, answers the defaults.

How a firm flips one: change ``levers`` in its ``drafting-firm.yaml`` (the engagements vault,
``vaults/<slug>/drafting/``), which reaches the seat with the vault, never with a release.
"""

from __future__ import annotations

from typing import Any

#: Run on the seat in the tasks venv (``TASKS_PYTHON``), root, read only. Prints one JSON document after the
#: sentinel; any failure to read the firm's settings is the defaults, said so.
LEVERS_SCRIPT = """
import json, sys
sentinel = sys.argv[1]
try:
    from tasks.drafting import firm, levers
    data = firm.load(None).data
    got, scope, source = levers.of(data), data.get("response_scope"), "firm"
    name = (data.get("firm") or {}).get("display_name")
except Exception as exc:
    got, scope, name, source = None, None, None, type(exc).__name__
print(sentinel + json.dumps({"ok": True, "levers": got, "response_scope": scope, "firm_name": name, "from": source}))
"""


class DraftingLeverOps:
    """The seat op; mixed into RealSeat, which supplies ``_root``, ``_payload`` and ``layout``."""

    layout: dict[str, str]

    def op_drafting_levers(self) -> dict[str, Any]:
        from document_deliverables.seat.calls.seat_calls import SENTINEL

        argv = [self.layout["TASKS_PYTHON"], "-I", "-c", LEVERS_SCRIPT, SENTINEL]
        return self._payload(self._root(argv).stdout)  # type: ignore[attr-defined]
