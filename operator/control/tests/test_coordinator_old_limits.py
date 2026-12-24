"""Each limit that restates an old one is the old one's own number, read from where the old route keeps it."""

from __future__ import annotations

import ast
import re
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from control.coordinator import limits, text

OPERATOR = Path(__file__).resolve().parents[2]


def _old(path: str, name: str) -> Any:
    """The constant, taken from its module's source: some of these modules load only inside the seat's own image."""
    tree = ast.parse((OPERATOR / path).read_text(encoding="utf-8"))
    (found,) = [
        n.value for n in tree.body if isinstance(n, ast.Assign) and [getattr(t, "id", "") for t in n.targets] == [name]
    ]
    return eval(compile(ast.Expression(found), path, "eval"), {"timedelta": timedelta, "re": re})


@pytest.mark.parametrize(
    ("limit", "path", "name"),
    [
        ("OPERATOR_ANSWER_S", "hermes-smd-overlay/shared/request_cards.py", "NO_REPLY_AFTER"),
        ("WORK_S", "workspace_broker/handover.py", "REQUEST_DEADLINE"),
    ],
)
def test_a_limit_is_the_old_routes_own(limit: str, path: str, name: str) -> None:
    assert limits.LIMITS[limit].seconds == _old(path, name).total_seconds()


@pytest.mark.parametrize(
    "path", ["workspace_broker/note_identifiers.py", "hermes-smd-overlay/shared/identifier_filter.py"]
)
def test_what_a_reply_may_never_carry_is_the_old_routes_own(path: str) -> None:
    assert text.SSN.pattern == _old(path, "_SSN_RE").pattern
