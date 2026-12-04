"""The off-switches of the visit-first shortening rules: one place, every one ON by default. $0.

A rule that fails on a real job is turned off without a rebuild: the firm's
``chronology.visits_off`` lists the switches to turn off (``config``), and
the measure CLI takes ``--off name,name`` for a $0 run. Off always restores
the safe form: a visit stays TREATMENT and is written, a page stays in its
window. ``relation.json`` records which switches were on (``on``).

* history_split: off, every visit is TREATMENT ("history split off").
* r5_unrelated / r5p_primary: off, an R5 / R5p visit is undecided (R6), TREATMENT.
* listing_titled_kinds: off, no page lists by its title (``listing.title_kind``).
* listing_signature_kinds: off, no page lists by its content (claim form,
  insurer letter, lab list, EEG figure: ``page_kinds.signature_kind``).
* listing_no_care: off, an untitled page without care stays in its window.
* listing_blank: off, a near-empty page stays in its window.
* listing_run_continuation: off, an untitled page never joins a listed run.
* window_copies: off, a residual page copying an earlier one is not set aside.
* nonvisit_demote: off, a dated bill or filing stays a visit (``nonvisits``).
* dated_care_attach: off, a dated residual care page stays residual (``carry.dated_care``).
* billing_left_out: off, billing pages are written in windows as before.
"""

from __future__ import annotations

from dataclasses import dataclass, fields, replace
from typing import Any, Iterable


@dataclass(frozen=True)
class Switches:
    history_split: bool = True
    r5_unrelated: bool = True
    r5p_primary: bool = True
    listing_titled_kinds: bool = True
    listing_signature_kinds: bool = True
    listing_no_care: bool = True
    listing_blank: bool = True
    listing_run_continuation: bool = True
    window_copies: bool = True
    nonvisit_demote: bool = True
    dated_care_attach: bool = True
    billing_left_out: bool = True

    def on(self) -> list[str]:
        return [n for n in NAMES if getattr(self, n)]

    def off(self, names: Iterable[str]) -> Switches:
        """These switches with `names` turned off (an unknown name raises ValueError)."""
        names = [n.strip() for n in names if n.strip()]
        bad = sorted(set(names) - set(NAMES))
        if bad:
            raise ValueError(f"unknown visit switch(es) {bad}; known: {list(NAMES)}")
        return replace(self, **{n: False for n in names})


NAMES: tuple[str, ...] = tuple(f.name for f in fields(Switches))
ALL_ON = Switches()


def from_cfg(cfg: Any, off: Iterable[str] = ()) -> Switches:
    """The firm's switches (``chronology.visits_off``), with `off` turned off too."""
    listed = (cfg.get("chronology", "visits_off") if cfg is not None else None) or []
    return ALL_ON.off([*listed, *off])
