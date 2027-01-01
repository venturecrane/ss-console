"""Each client ops workspace's lasting rules that never reached the seat, read by the hourly triage in the same listing
as its hand-work tasks (work_health_workspace_tasks.py, work-health.py --machines; 2026-12-23).

The seat keeps a rule by one route and tells SMD itself of one it took and could not keep. One it never took must not
vanish: the workspace's own checkout prints, with no seat call (operator/document_deliverables/support/result_preferences.py),

* ``PREFERENCE <epoch> <row> <code>``: one line for each rule of a row the seat did not take (``not_kept``), or for a
  record that cannot be read (``unreadable``, never read as clean); the epoch is when that record was last written.
  The other codes of :data:`_SAYS` are what a release before 2026-12-31 wrote: they stay listed until no workspace
  runs one and every row it wrote is past :data:`WITHIN`;
* ``PREFERENCESLISTED`` last, only when it ran.

Ids and codes only; no sentence is printed. Each is an item while its record is inside :data:`WITHIN`, with a
stable key per row and code, NEW once and "still open" after. A listing without ``PREFERENCESLISTED`` (an older
checkout, no tasks venv, a cut-off call) is the gap "signers' preferences not checked", never clean.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from bin.lib import work_health as wh
from bin.lib.workspace_python import run_in_checkout

KIND = "signer_preference_not_kept"
RANK = 23
#: How long after its record was written a preference not kept is listed.
WITHIN = timedelta(days=2)
GAP = "signers' preferences not checked: the listing did not run."
#: The listing, from the workspace's checkout and tasks venv, as the structure listing runs. ``listed`` prints its own
#: ``PREFERENCESLISTED`` last: a run that stops early prints none.
COMMAND = run_in_checkout("support.result_preferences", 'listed "$HOME/workrunner"')
_LINE = re.compile(r"^PREFERENCE ([0-9]{1,12}) ([0-9A-Za-z_.-]{1,80}) ([a-z_]{1,40})$")
_SAYS = {
    "not_store_kind": "names a kind the firm's rules cannot be kept for yet",
    "too_many": "was past the most one request keeps",
    "seat_refused": "was refused by the seat",
    "seat_unanswered": "was never answered by the seat",
    "not_checked": "could not be checked",
    "not_kept": "was not handed to the seat, or was not taken by it",
    "unreadable": "has a record that cannot be read",
}


def parse(text: str) -> Optional[list[dict[str, Any]]]:
    """[{row, at, code}] from the listing, or None when it did not run (no ``PREFERENCESLISTED``)."""
    lines = [ln.strip() for ln in text.strip().splitlines()]
    if "PREFERENCESLISTED" not in lines:
        return None
    found = (_LINE.match(line) for line in lines)
    return [{"row": m.group(2), "at": int(m.group(1)), "code": m.group(3)} for m in found if m and m.group(3) in _SAYS]


def items(ws: dict[str, str], reading: dict[str, Any], now: datetime) -> list[wh.Item]:
    """An item for each row and code of the listing whose record is inside :data:`WITHIN`."""
    out: list[wh.Item] = []
    seen: set[tuple[str, str]] = set()
    for got in reading.get("preferences") or []:
        row, code = str(got.get("row") or ""), str(got.get("code") or "")
        since = datetime.fromtimestamp(int(got.get("at") or 0), tz=timezone.utc)
        if (row, code) in seen or code not in _SAYS or now - since > WITHIN:
            continue
        seen.add((row, code))
        what = (
            f"MISS: row {row} on the ops workspace {ws['app']}: a lasting rule for a kind of document, "
            f"from the firm's own message, {_SAYS[code]} ({code}), so their next document of that kind may break it."
        )
        todo = (
            f"Read that row's rules (ops {ws['slug']}, preferences-dropped.json or finish/preferences.json in its home "
            "says which, and result.json in its work folder holds them) and keep the rule the firm's way, or fix what stopped it."
        )
        item = wh.item(ws["seat"], KIND, f"{ws['app']}:{row}:{code}", since, what, todo, task=row)
        item.rank = RANK
        out.append(item)
    return out


__all__ = ["COMMAND", "GAP", "KIND", "WITHIN", "items", "parse"]
