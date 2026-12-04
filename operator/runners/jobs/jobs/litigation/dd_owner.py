"""`dd_owner`: who wrote a Discovery Details row, the firm or SMD.

The screen is not only the firm's: SMD writes computed due dates into it. A
value read back from such a row is ours, so its label says "computed", not
"Discovery Details", and the coming filler updates it (a firm row it never
touches). This is the one place that decides.

A row is SMD's when either holds:

* its Notes carry the marker SMD writes, "Due (computed)";
* its written values equal what SMD would propose for that row: the caller
  passes the due date this code computes for the same set (the row's own tab
  and set, matched by ``discsets``), and the row's Due is that date.

The second exists because the marker is on only 58 of the 93 rows written by
hand before the filler (2026-12-03, the workspace's record): by the marker
alone, 35 of SMD's own rows read as the firm's and would never be updated.
"""

from __future__ import annotations

import re
from typing import Any

from . import discdetails as dd

FIRM = "firm"
OPERATOR = "operator"
#: The marker SMD writes in a row's Notes when it computed the Due.
COMPUTED_MARK = re.compile(r"(?i)\bdue\s*\(\s*computed\s*\)")


def owner(row: dict[str, Any], proposed: str | None = None) -> str:
    """``OPERATOR`` for a row SMD wrote, else ``FIRM``. ``proposed``: the ISO
    due date SMD would write for this row's set, when there is one."""
    if COMPUTED_MARK.search(str(row.get("notes") or "")):
        return OPERATOR
    due = dd.to_iso(row.get("due"))
    return OPERATOR if proposed is not None and due is not None and due == proposed else FIRM
