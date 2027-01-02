"""The caption corrects the matter record where the court's own paper settles
it: the misspelling and case-number rules, the two proven write paths (a
contact PUT and a layout PATCH that re-sends set dates), the restore when
anything else moves, and the task never blocked by any of it.

Every name and number here is invented."""

from __future__ import annotations

from pathlib import Path

import pytest

from tasks.drafting import caption

CHECKER = Path(__file__).resolve().parents[3] / "templates" / "drafting" / "drafting_gate_check.py"


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))


# ---- the comparison tags only what the rules settle ----------------------------------------------


def _v(value: str, verified: bool = True) -> dict:
    return {"value": value, "verified": verified, "quote": value if verified else ""}


def _fields(**over) -> dict:
    f = {
        "case_number": _v("24CV012345"),
        "court_name": _v("SUPERIOR COURT OF THE STATE OF CALIFORNIA"),
        "county": _v("EXAMPLETOWN"),
        "plaintiffs": [_v("GRETA BRANTOVEZ")],
        "defendants": [_v("DELTA EXAMPLE")],
    }
    f.update(over)
    return f


def _record(**over) -> dict:
    r = {
        "case_number": "",
        "court": "Superior Court",
        "county": "Exampletown",
        "attorney_email": None,
        "parties": [
            {"side": "client", "name": "Greta Brantorovez", "contact_id": "c-client"},
            {"side": "other", "name": "Delta Example", "contact_id": "c-other"},
        ],
    }
    r.update(over)
    return r


def test_the_client_side_is_whichever_caption_side_matches_the_client_roles():
    # a cross-complaint: the firm's client is printed as the defendant
    f = _fields(plaintiffs=[_v("DELTA EXAMPLE")], defendants=[_v("GRETA BRANTOVEZ")])
    assert caption.client_side(f, _record()) == "defendants"
