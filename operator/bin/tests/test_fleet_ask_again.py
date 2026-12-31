"""A connection that drops is asked again, so a seat's lease is never left behind for its two hours.

2026-12-30: a release of ap-staging passed its self-test, then one "fetch failed" lost the record of it, and the
next lost the delete of the seat's lease. FALSIFIER: ask once and the first two tests fail.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from bin.lib.fleet.d1 import ASK_AGAIN_AFTER, D1, FleetStore
from bin.lib.fleet.runner import Result, ToolingError

DROPPED = Result(1, '{"error": {"text": "fetch failed"}}', "")
ANSWERED = Result(0, json.dumps([{"success": True, "results": [{"n": 1}]}]), "")


class Line:
    def __init__(self, *answers: Result) -> None:
        self.answers, self.asked = list(answers), []

    def run(self, argv: list[str], **_: Any) -> Result:
        self.asked.append(argv[-1])
        return self.answers.pop(0)


def _d1(*answers: Result) -> tuple[D1, Line, list[float]]:
    line, waits = Line(*answers), []
    return D1(line, ".", waits.append), line, waits  # type: ignore[arg-type]


def test_a_lease_is_deleted_though_the_line_drops_twice() -> None:
    d1, line, waits = _d1(DROPPED, DROPPED, ANSWERED)
    FleetStore(d1).release_lease("me", "seat:twin")
    assert len(line.asked) == 3 and all(q.startswith("DELETE") for q in line.asked)
    assert waits == list(ASK_AGAIN_AFTER[:2])


def test_a_lease_is_taken_though_the_line_drops() -> None:
    d1, line, _ = _d1(DROPPED, ANSWERED, DROPPED, ANSWERED)
    assert FleetStore(d1).acquire_lease("me", "rel", "seat:twin") == {"n": 1}
    assert len(line.asked) == 4


def test_a_line_that_stays_down_ends_as_an_error() -> None:
    d1, line, _ = _d1(*[DROPPED] * (1 + len(ASK_AGAIN_AFTER)))
    with pytest.raises(ToolingError, match="fetch failed"):
        d1.query("SELECT 1")
    assert not line.answers


@pytest.mark.parametrize(
    ("sql", "answer"),
    [
        ("INSERT INTO fleet_rollouts (rollout_id) VALUES ('r')", DROPPED),  # it may have landed: never twice
        ("SELECT 1", Result(1, "", "no such table: x")),  # an answer, and no
    ],
)
def test_what_is_never_asked_again(sql: str, answer: Result) -> None:
    d1, line, waits = _d1(answer)
    with pytest.raises(ToolingError):
        d1.query(sql)
    assert len(line.asked) == 1 and waits == []
