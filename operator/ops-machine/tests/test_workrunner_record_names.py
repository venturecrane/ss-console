"""Waiting work is found whichever name the seat's Record stored each entry under: the older one, today's, or a task
submitted under the older name and ended under today's (docs/plans/product-definition/record-names.md)."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "document_deliverables" / "pickup"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import candidates as C

from bin.lib.work_kinds import both_actions

NOW = datetime(2031, 3, 4, 12, tzinfo=timezone.utc)
WAITS, RUNS, ENDED = "01HC" + "A" * 22, "01HC" + "B" * 22, "01HC" + "C" * 22
WORK_KINDS = [("MEDCHRON", C.CHRON), ("NEGOTIATION", C.NEGOTIATION), ("DEMAND", C.DEMAND), ("LITIGATION", C.LITIGATION)]
#: Which of an entry's two names it is stored under, by its place in the Record.
STORED = {"older": lambda n: 0, "today's": lambda n: -1, "a change part way": lambda n: 0 if n < 4 else -1}


def _record(entries: list[tuple[str, dict[str, object]]], stored) -> list[dict[str, object]]:
    return [
        {
            "ts": f"2031-03-04T10:{n:02d}:00Z",
            "action_type": both_actions(action)[stored(n)],
            "metadata": json.dumps(md),
        }
        for n, (action, md) in enumerate(entries)
    ]


@pytest.mark.parametrize("stored", STORED.values(), ids=STORED)
@pytest.mark.parametrize(("prefix", "work_kind"), WORK_KINDS, ids=[p for p, _ in WORK_KINDS])
def test_a_kinds_waiting_task_is_offered_and_an_ended_one_is_not(
    prefix: str, work_kind: C.WaitingWorkKind, stored
) -> None:
    """FALSIFIER: read one name, and a waiting task is never offered or a finished one is offered again."""
    key, kind = next(iter(work_kind.kinds.items()))
    hold = {"state": "submitted", "reason": C.WORK_KIND_HOLD + key}
    taken = {"state": "running", "reason": f"workrunner: taken by the firm's workspace ({key})"}
    entries = [(f"{prefix}_JOB_SUBMITTED", {"task_id": j, work_kind.first: "x"}) for j in (WAITS, RUNS, ENDED)]
    entries += [(f"{prefix}_JOB_LANE_HELD", {"task_id": j, **hold}) for j in (WAITS, RUNS, ENDED)]
    entries += [(f"{prefix}_JOB_RUNNING", {"task_id": j, **taken}) for j in (RUNS, ENDED)]
    entries += [(f"{prefix}_JOB_DELIVERED", {"task_id": ENDED, "state": "delivered"})]
    rows = _record(entries, stored)
    got = C.work_kind_waiting(rows, frozenset({kind}), NOW, work_kind)
    assert {c[0] for c in got} == {WAITS, RUNS} and {c[1] for c in got} == {kind}


@pytest.mark.parametrize("stored", STORED.values(), ids=STORED)
def test_a_draft_waiting_is_offered_and_a_delivered_one_is_not(stored) -> None:
    asked = {"document_class": "memo", "mode": "revise"}
    entries = [("DRAFTING_TASK_SUBMITTED", {"task_id": j, **asked}) for j in (WAITS, RUNS, ENDED)]
    entries += [("DRAFTING_TASK_QUEUED", {"task_id": WAITS}), ("DRAFTING_TASK_RUNNING", {"task_id": RUNS})]
    entries += [("DRAFTING_TASK_DELIVERED", {"task_id": ENDED})]
    assert C.queued(_record(entries, stored), frozenset({"revise_memo"}), NOW) == [
        (WAITS, "revise_memo", C.WORKRUNNER_REASON)
    ]
