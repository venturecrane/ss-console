"""The off-switches of the cut's rules: one place, every one ON by default. $0.

The switches of the old route's ``tasks.medchron.visits.switches`` that change a cut, with the same names
and the same meaning (the others name rules of the old route's later steps, which the cut never reads).
Off always restores the safe form: a page stays where the rule before it left it.

* listing_titled_kinds: off, no page is a non-visit kind by its title (``kinds.title_kind``).
* listing_signature_kinds: off, no page is a non-visit kind by its content (``kinds.signature``).
* window_copies: off, a residual page copying an earlier one is not set aside.
* nonvisit_demote: off, a dated bill or filing stays a visit (``nonvisits``).
* dated_care_attach: off, a dated residual care page stays residual (``carry.dated_care``).
"""

from __future__ import annotations

from dataclasses import dataclass, fields, replace
from typing import Iterable


@dataclass(frozen=True)
class Switches:
    listing_titled_kinds: bool = True
    listing_signature_kinds: bool = True
    window_copies: bool = True
    nonvisit_demote: bool = True
    dated_care_attach: bool = True

    def off(self, names: Iterable[str]) -> Switches:
        """These switches with `names` turned off (an unknown name raises ValueError)."""
        names = [n.strip() for n in names if n.strip()]
        bad = sorted(set(names) - set(NAMES))
        if bad:
            raise ValueError(f"unknown cut switch(es) {bad}; known: {list(NAMES)}")
        return replace(self, **{n: False for n in names})


NAMES: tuple[str, ...] = tuple(f.name for f in fields(Switches))
ALL_ON = Switches()
