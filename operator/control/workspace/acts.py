"""What the Lead's ``acts`` do to the matter's own files, done through the seat (coordinator/matter_acts.py), which
does the same act only once however often it is asked. A file to send goes with the reply (lead.py ``manifest``).

A name in the list that the seat could never do stops the whole list before anything is done: half of what was asked
is not done and then said to be all of it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from control.coordinator.matter_acts import NEVER, NO_RENAME, RENAME, SEND
from control.workspace import home as hm
from control.workspace.seat import Seat


def do(seat: Seat, p: hm.Pass, acts: Sequence[Mapping[str, Any]]) -> str:
    """Do them all; "" when done, or the code of the one that cannot be. ``NotLaid``: ask again on the next tick."""
    if any(a.get("do") == RENAME for a in acts):
        return NO_RENAME
    for one in acts:
        if one.get("do") == SEND:
            continue
        got = seat.act(p.request_id, p["token"], dict(one))
        if got.get("ok"):
            continue
        code = str(got.get("error"))
        if code in NEVER:
            return code
        raise hm.NotLaid(code)
    return ""


__all__ = ["do"]
