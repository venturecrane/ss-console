"""Who started or filed a later version is on its audit row (2026-12-02). Every value is invented."""

from __future__ import annotations

import pytest


@pytest.mark.parametrize(
    ("state", "fields", "kept"),
    [
        ("delivered", {"by": "smd:pat"}, {"by": "smd:pat"}),
        ("delivered", {"finished_by": "operator"}, {"finished_by": "operator"}),
        ("delivered", {"by": "pat"}, {}),  # never a name without SMD's mark
        ("delivered", {"by": "smd:pat\nthe client said"}, {}),  # the audit row carries no text
        ("failed", {"by": "smd:pat"}, {}),
    ],
)
def test_who_filed_a_version_reaches_its_delivered_row_only(state, fields, kept) -> None:
    from workspace_broker import drafting_finish

    left = dict(fields)
    assert drafting_finish.take_finished_by(state, left) == kept
    assert "by" not in left and "finished_by" not in left  # never a ledger column
