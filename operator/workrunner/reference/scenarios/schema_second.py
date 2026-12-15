"""The table's words for the second agent: before a step that asked for help goes to a person, the runner may
consult a second agent, which answers rerun (with a note) or cannot (core/second.py).

schema.py, schema_agent.py and schema_batch.py stay as they were; this module adds to them, and the table is
checked against the union. Standard library only and nothing from the rest of workrunner, like the others.
g_rows.py holds the rows.

DECISIONS THE TABLE MAKES

D44 The reference kind ``advised``: ``draft`` (agent, paid) makes one work run keyed "draft" under the ceiling
    DRAFT_CEILING_MICROS; its brief is its inputs and the second agent's note when the step's newest
    clearance is the second agent's. A run that fails ends the step NeedHelp ``work_failed`` (marked
    ``second = true``) with the worker's error code as tried, or ``blocked`` (not marked) when the code is
    ``blocked``. ``deliver`` (code) files one note. Its [help] sets the consult's ceiling to
    SECOND_CEILING_MICROS.
D45 The stand-in worker reads the inputs: ``fails`` (how many draft runs fail), ``code`` (their error code),
    ``answers`` (the second agent's second.json for round 1, 2, ...; a string is written as it is, so a
    row can hand the runner something that is not JSON), ``second_codes`` (the first consults' error
    codes, e.g. usage_limit, before any answer). A draft run costs DRAFT_COST_MICROS whether it fails or
    not; a consult that gets to work costs SECOND_COST_MICROS; usage_limit costs nothing.
D46 SecondExpect adds what Expect cannot say: worker runs of ``draft`` and of consults (generation 1), how many
    help rows the second agent cleared, and whether the step's result carries the note it was given. The
    obstacles a row lists are the help rows a person sees; rows the second agent cleared are counted apart.
"""

from __future__ import annotations

from dataclasses import dataclass

from .schema import CRASH_POINTS, Expect, KindSketch, StepSketch
from .schema_batch import (
    BATCH_TABLE_ACTIONS,
    BATCH_TABLE_EVENTS,
    BATCH_TABLE_KIND_SKETCHES,
    BATCH_TABLE_REFERENCE_KINDS,
)

DRAFT_CEILING_MICROS = 100_000
DRAFT_COST_MICROS = 60_000
SECOND_CEILING_MICROS = 100_000
SECOND_COST_MICROS = 20_000

SECOND_REFERENCE_KINDS: dict[str, str] = {
    "advised": "one paid draft run whose failure the second agent may send back with a note, then one filing",
}

SECOND_KIND_SKETCHES: dict[str, KindSketch] = {
    "advised": KindSketch(
        steps=(
            StepSketch(
                "draft",
                "agent",
                paid=True,
                reads=("fails", "code", "answers", "second_codes"),
                check=True,
                timeout_s=60,
            ),
            StepSketch("deliver", "code", after=("draft",), effects=("file_note",)),
        ),
    ),
}

SECOND_EVENTS: dict[str, str] = {
    "second_cleared": "the second agent sent the step back to run again with its note (running -> queued)",
    "second_declined": "the second agent was consulted and answered cannot, or nothing usable: help opens",
}

SECOND_CRASH_POINTS: tuple[str, ...] = ("second_decided",)

# The advised kind's own stops: ``work_failed`` the second agent attends, ``blocked`` it never does.
SECOND_STOP_CODES: dict[str, str] = {
    "work_failed": "the advised kind's draft run failed (marked second = true)",
    "blocked": "the advised kind's draft run was blocked (not marked: straight to a person)",
}


@dataclass(frozen=True)
class SecondExpect(Expect):
    # Worker runs in generation 1 (D46).
    draft_runs: int | None = None
    second_runs: int | None = None
    # Help rows the second agent cleared itself (never a person's round trip).
    second_rounds: int | None = None
    # The draft step's result carries the note it was given.
    note_reached: bool | None = None


SECOND_TABLE_REFERENCE_KINDS: dict[str, str] = {**BATCH_TABLE_REFERENCE_KINDS, **SECOND_REFERENCE_KINDS}
SECOND_TABLE_KIND_SKETCHES: dict[str, KindSketch] = {**BATCH_TABLE_KIND_SKETCHES, **SECOND_KIND_SKETCHES}
SECOND_TABLE_ACTIONS: tuple[type, ...] = BATCH_TABLE_ACTIONS
SECOND_TABLE_EVENTS: dict[str, str] = {**BATCH_TABLE_EVENTS, **SECOND_EVENTS}
SECOND_TABLE_CRASH_POINTS: tuple[str, ...] = CRASH_POINTS + SECOND_CRASH_POINTS
