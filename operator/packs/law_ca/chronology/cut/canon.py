"""The firm's facility names, as the visit cut reads a letterhead. $0.

A copy of the old route's ``AliasCanon`` (``tasks.medchron.visits.cut``): the firm's names as
{canonical facility: [spellings]}, each spelling matched as whole words with any spacing. ``brand`` gives
the canonical name a line names, or None; calling the canon on a name gives its canonical name, or the
name as written. The cut takes any object with these two (``api.visits``'s ``canon``); with none, a
letterhead's facility is the line as printed.
"""

from __future__ import annotations

import re

#: A letterhead line naming a facility carries one of these words.
FACILITY_WORD = re.compile(
    r"(?i)\b(department|dept|center|centre|clinic|hospital|medicine|medical|imaging|radiology|lab|laboratory|"
    r"therapy|surgery|surgical|health|orthoped|neurolog|chiropractic|emergency|urgent|care|associates|group|"
    r"institute|services|pharmacy|periop|oncology|cancer)\b"
)


class AliasCanon:
    """The firm's facility names, {canonical: [spellings]}."""

    def __init__(self, aliases: dict[str, list[str]]) -> None:
        self.rx = [
            (canon, re.compile(r"(?i)\b" + r"\s+".join(map(re.escape, sp.split())) + r"\b"))
            for canon, spellings in aliases.items()
            for sp in [canon, *spellings]
        ]

    def brand(self, line: str) -> str | None:
        return next((canon for canon, rx in self.rx if rx.search(line or "")), None)

    def __call__(self, name: str) -> str:
        return self.brand(name) or name
