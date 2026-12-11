"""`dd_owner`: who wrote a Discovery Details row, the firm or SMD.

The screen is not only the firm's: SMD writes computed due dates into it. A
value read back from such a row is ours, so its label says "computed", not
"Discovery Details", and the coming filler updates it (a firm row it never
touches). This is the one place that decides.

A row is SMD's only when its Notes carry the marker SMD writes, "Due
(computed)". Nothing else claims a row: a firm entry whose Due happens to
equal the date SMD would compute is the firm's correct entry, and claiming it
would hand it to the filler to overwrite (2026-12-03 review; an equal-value
rule did that). SMD rows written by hand without the marker (35 of 93 before
the filler, the workspace's record) read as the firm's until a record of what
SMD wrote names them: the safe side, since the filler then leaves them alone.
"""

from __future__ import annotations

import re
from typing import Any

FIRM = "firm"
OPERATOR = "operator"
#: The marker SMD writes in a row's Notes when it computed the Due.
COMPUTED_MARK = re.compile(r"(?i)\bdue\s*\(\s*computed\s*\)")


def owner(row: dict[str, Any]) -> str:
    """``OPERATOR`` for a row whose Notes carry SMD's marker, else ``FIRM``."""
    return OPERATOR if COMPUTED_MARK.search(str(row.get("notes") or "")) else FIRM
