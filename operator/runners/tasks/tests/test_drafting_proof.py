"""The drafting task's proven delivery (2026-10-13): the independent review on
its own model (never the drafter's), SMD's redo and release, and the read-back
by file id, size and sha256 before the verdict may say delivered.

The 2026-10-12 false section 2030.050 declaration is the standing falsifier: it
must still hold, now on a reviewer that is not the drafter. All names invented."""

from __future__ import annotations

from pathlib import Path

import pytest

from tasks.drafting import review

CHECKER = Path(__file__).resolve().parents[3] / "templates" / "drafting" / "drafting_gate_check.py"


@pytest.fixture(autouse=True)
def _checker(monkeypatch):
    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))


def test_the_hold_list_excludes_defined_terms_and_the_catch_all():
    assert 4 not in review.HOLD_CHECKS and 10 not in review.HOLD_CHECKS
    rows = review._rows("| MUST-FIX | 10 anything | A wrong date. | Doc 1 |\nVERDICT: 1 MUST-FIX")
    assert [f.grade for f in rows] == [review.SHOULD]
    rows = review._rows("| MUST-FIX | 1 statements | A false count. | Doc 1 |\nVERDICT: 1 MUST-FIX")
    assert [f.grade for f in rows] == [review.MUST]
