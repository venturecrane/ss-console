"""A discovery set's parts in the order the firm's example puts them (PR #4611, design D (C)).

A delivered set put the proof of service before the declaration for additional discovery; the firm's own
example has the declaration first. Code reads each part's heading (a short line that is the part's name, the
law's names for a set's parts, ``PARTS``) in the made document and in the example the set was made from, and
the parts both hold must come in the example's order. A set out of order is the hold ``PARTS_OUT_OF_ORDER``,
with the same one fix round as any code check. A part the example lacks, or the made set lacks, is not judged
here. No rule names a party, a matter or a document.
"""

from __future__ import annotations

import re
from typing import Any

from records_contract import set_names

PARTS_OUT_OF_ORDER = "parts_out_of_order"
#: The parts of a propounded set whose order the firm's example settles, each by its heading.
PARTS = {
    "declaration": r"declaration\s+(?:of\s+[a-z .,']+\s+)?(?:for|re|regarding|in\s+support\s+of)\s+(?:propounding\s+)?additional\s+discovery",
    "proof_of_service": r"proof\s+of\s+(?:electronic\s+)?service",
    "verification": r"verification",
}
_HEADING = {k: re.compile(rf"^\W*(?:{v})\b") for k, v in PARTS.items()}
#: A heading is a short line.
MAX_HEADING = 90


def order_of(text: Any) -> list[str]:
    """The parts whose heading ``text`` holds, in the order of each one's first heading."""
    seen: list[str] = []
    for line in str(text or "").splitlines():
        flat = set_names.norm(line)
        if not flat or len(flat) > MAX_HEADING:
            continue
        for part, rx in _HEADING.items():
            if part not in seen and rx.search(flat):
                seen.append(part)
    return seen


def check(made: Any, example: Any) -> str | None:
    """``PARTS_OUT_OF_ORDER`` when the parts both texts hold are not in the example's order; None otherwise."""
    want = order_of(example)
    got = [p for p in order_of(made) if p in want]
    want = [p for p in want if p in got]
    return PARTS_OUT_OF_ORDER if got != want else None


__all__ = ["PARTS", "PARTS_OUT_OF_ORDER", "check", "order_of"]
