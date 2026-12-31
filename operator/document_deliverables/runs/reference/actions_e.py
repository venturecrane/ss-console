"""What the harness does for the frame-addition rows (the agent loop and kept files): the lookup kind's
outside list, an item in it changing, and the moment after an agent turn (D33, D35, D36)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from document_deliverables.runs.core.runtime import StepRun
from document_deliverables.runs.reference.scenarios.schema_agent import ItemChanged, LookupWorld, parse_turn_moment
from document_deliverables.runs.standins.doorway import StandinDoorway

if TYPE_CHECKING:
    from document_deliverables.runs.reference.harness import Driver

# The lookup kind's plug-in reads its list here (reference/kinds/lookup/plugin.py TARGET).
ITEMS_TARGET = "items"
# The Ctx calls counted as turns: a model turn, or a work run (one batch of a many-run step, D42).
PAID_OPS = ("model", "work")


def _doorway(driver: Driver) -> StandinDoorway:
    doorway = driver.ports.doorway
    if not isinstance(doorway, StandinDoorway):
        raise TypeError("the harness changes the stand-in's items")
    return doorway


def seed(driver: Driver) -> None:
    """The lookup world's items, when the row has one."""
    world = driver.row.world
    if isinstance(world, LookupWorld):
        _doorway(driver).seed_items(ITEMS_TARGET, world.items)


def item_changed(driver: Driver, action: ItemChanged, index: int) -> None:
    _doorway(driver).change_item(ITEMS_TARGET, action.item, action.content)


class TurnCounter:
    """Paid calls served per attempt, so a should_pause() can be placed after turn (or batch) N (D33).

    Counted per attempt from the Ctx calls the harness sees, not from anything
    the runner keeps, because the moment belongs to the harness. The moment
    fires on the first attempt that reaches it: with no kill that is the step's
    first attempt, as D33 says; in a kill matrix a kill before turn N ends that
    attempt, and the resumed attempt (numbered 2, since a killed attempt is
    counted) is the first to reach it. It never fires twice: the driver saves
    its progress before performing an action.
    """

    def __init__(self) -> None:
        self._calls: dict[int, int] = {}

    def count(self, run: StepRun, op: str) -> None:
        """Count a paid call (a model turn or a work run, a batch's) of this attempt."""
        if op in PAID_OPS:
            self._calls[run.attempt_id] = self._calls.get(run.attempt_id, 0) + 1

    def calls(self, run: StepRun) -> int:
        return self._calls.get(run.attempt_id, 0)

    def at_moment(self, run: StepRun, op: str, when: str) -> bool:
        """Count this call; True when it is the should_pause() that moment ``when`` names."""
        if op in PAID_OPS:
            self.count(run, op)
            return False
        turn = parse_turn_moment(when)
        if op != "should_pause" or turn is None:
            return False
        return turn == (run.step.id, self._calls.get(run.attempt_id, 0))
