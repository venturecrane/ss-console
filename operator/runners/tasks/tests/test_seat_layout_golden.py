"""The seat-layout migration changed no path the task runner resolves (W2-W4).

Each default below was a string spelled in its module until it was pointed at
the generated ``tasks.seat_layout``. ``fixtures/seat_layout_golden.json`` holds the
value each one had BEFORE the change, captured by importing the modules at the
pre-migration commit; every one must still be exactly that.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import ModuleType

import pytest

import tasks.demand.firm
import tasks.drafting.firm
import tasks.drafting.firm_rules
import tasks.firm_wording
import tasks.litigation.firm
import tasks.medchron.config
import tasks.rewake

#: Imported by name (never from a string), one per golden module.
MODULES: dict[str, ModuleType] = {
    m.__name__: m
    for m in (
        tasks.demand.firm,
        tasks.drafting.firm,
        tasks.drafting.firm_rules,
        tasks.firm_wording,
        tasks.litigation.firm,
        tasks.medchron.config,
        tasks.rewake,
    )
}

GOLDEN = json.loads((Path(__file__).parent / "fixtures" / "seat_layout_golden.json").read_text("utf-8"))


@pytest.mark.parametrize("key", sorted(GOLDEN))
def test_a_module_default_is_the_literal_it_replaced(key: str) -> None:
    module, attr = key.split(":")
    assert getattr(MODULES[module], attr) == GOLDEN[key]


def test_the_golden_covers_every_migrated_default() -> None:
    # tasks/attorneys/roster.py keeps its literal: it is the connector SDK's
    # library/roster.py byte for byte (tests/test_attorney_roster.py).
    assert len(GOLDEN) == 7
    assert sorted(MODULES) == sorted({k.split(":")[0] for k in GOLDEN})
