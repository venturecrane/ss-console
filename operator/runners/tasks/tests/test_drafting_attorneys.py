"""The firm's authored attorney block (drafting/attorneys.py): validated with the
firm config, chosen per task (responsible attorney, then requester), and handed to
compose, audit and the drafting gate as a source. Fictional throughout."""

from __future__ import annotations

from pathlib import Path

import pytest

from drafting_testkit import make_inputs
from tasks.drafting import attorneys, firm as firm_mod

CHECKER = Path(__file__).resolve().parents[3] / "templates" / "drafting" / "drafting_gate_check.py"
LEAD = {
    "email": "Lead@Firm.example",
    "block": [
        "Lead Attorney, Esq. (SBN 123456)",
        "EXAMPLE & EXAMPLE, LLP",
        "100 Main Street",
        "Exampletown, California 90000",
        "Telephone: (555) 555-0100",
        "Email: lead@firm.example",
    ],
}
ADMIN = {"email": "admin@firm.example", "block": ["Admin Attorney (SBN 654321)", "Email: admin@firm.example"]}


@pytest.fixture(autouse=True)
def _checker(monkeypatch):
    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))


def test_a_valid_section_loads_and_a_bad_one_refuses_the_whole_config(tmp_path):
    assert attorneys.validate([LEAD, ADMIN]) == []
    assert firm_mod.load(str(make_inputs(tmp_path / "ok", attorneys=[LEAD]))).attorneys == [LEAD]
    assert firm_mod.load(str(make_inputs(tmp_path / "none"))).attorneys == []
    with pytest.raises(firm_mod.DraftingConfigError, match="attorneys"):
        firm_mod.load(str(make_inputs(tmp_path / "bad", attorneys=[{"email": "x", "block": []}])))


@pytest.mark.parametrize(
    "bad",
    [
        [],
        [{"email": "not-an-email", "block": ["x"]}],
        [{"email": "a@b.example", "block": []}],
        [{"email": "a@b.example", "block": ["ok", ""]}],
        [{"email": "a@b.example", "block": ["x"], "extra": 1}],
        [{"email": "a@b.example", "block": ["x"]}, {"email": "A@B.example", "block": ["y"]}],
    ],
)
def test_a_malformed_section_refuses(bad):
    assert attorneys.validate(bad)


def test_the_responsible_attorney_wins_then_the_requester_then_none():
    entries = [LEAD, ADMIN]
    assert attorneys.pick(entries, "lead@firm.example", "admin@firm.example")["email"] == "lead@firm.example"
    assert attorneys.pick(entries, "someone@firm.example", "Admin@Firm.example")["email"] == "admin@firm.example"
    assert attorneys.pick(entries, "", "nobody@firm.example") is None
    assert attorneys.pick([], "lead@firm.example", None) is None
