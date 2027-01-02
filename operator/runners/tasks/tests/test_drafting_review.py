"""The 2026-10-12 incident, as falsifiers: each defect the delivered discovery
set carried, and the stage that now stops each one before an attorney sees it.

The delivered file combined three sets in one document with one proof of
service, carried a section 2030.050 declaration over a set of exactly 35
special interrogatories with no prior set served (a matter note about the
other side's discovery read as a prior set), ignored the request's pleading
paper, used defined terms in lower case, and filed notes that contradicted the
document. Every name and sentence below is invented (Example / Exampletown).
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from drafting_testkit import ScriptedClient
from tasks.drafting import firm as firm_mod
from tasks.drafting import pleading, render, sets
from jobs_testkit import PRICING

CHECKER = Path(__file__).resolve().parents[3] / "templates" / "drafting" / "drafting_gate_check.py"
REQUEST = (
    "Please draft plaintiff's RFAs set one, RFPs set one and special interrogatories set one to the defendant, "
    "and put the requests into the caption so that they are on pleading paper."
)


@pytest.fixture(autouse=True)
def _checker(monkeypatch):
    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))


@pytest.fixture
def pricing(tmp_path: Path) -> Path:
    p = tmp_path / "pricing.json"
    p.write_text(json.dumps(PRICING), encoding="utf-8")
    return p


#: The other side's discovery, mentioned in a matter note: the incident's prior "set".
MEMO_DIGEST = (
    "## MEDICAL | ER record 1-15-26 | 01/15/2026 | (/Medical)\nFall (FILE: ER record 1-15-26, p. 1)\n\n"
    "## DISCOVERY-SETS\nSprogs uploaded | not readable | Gamma Example -> Delta Example | special interrogatories | "
    "not readable | undated | FILE: Note re discovery 3-1-26, p. 1\n\n## FILES-SEEN\n- ER record 1-15-26 digested\n"
)


class Client(ScriptedClient):
    def __init__(self, *a, digest: str = MEMO_DIGEST, **kw) -> None:
        super().__init__(*a, **kw)
        self.digest = digest

    def _answer(self, params):
        if "DIGEST-PROMPT" in json.dumps(params.get("system")):
            return self.digest
        return super()._answer(params)

    def count(self, marker: str) -> int:
        return sum(1 for c in self.calls if marker in json.dumps(c.get("system")))


def _docx(path: Path):
    import docx

    return docx.Document(io.BytesIO(path.read_bytes()))


# ---- the request's words -----------------------------------------------------------------


def test_the_request_names_three_sets_in_its_own_order():
    assert [u.key for u in sets.variants(REQUEST)] == [
        "requests_for_admission",
        "requests_for_production",
        "special_interrogatories",
    ]
    assert [u.key for u in sets.variants("Draft SROGs set two")] == ["special_interrogatories"]
    assert sets.variants("Draft a memo on liability") == []


@pytest.mark.parametrize("abbrev", ["RFP", "RFPs", "RFPD", "RFPDs", "RPD"])
def test_every_short_form_of_production_requests_is_a_set(abbrev):
    # 2026-11-05: "We need RFA, RFPD and SROG" planned two sets, and the third
    # was never drafted while the reply had promised it.
    asked = sets.variants(f"We need RFA, {abbrev} and SROG")
    assert [u.key for u in asked] == ["requests_for_admission", "requests_for_production", "special_interrogatories"]


@pytest.mark.parametrize(
    "text, wants",
    [
        (REQUEST, True),
        ("Please prepare them on pleading paper.", True),
        ("Draft special interrogatories.", False),
        ("draft it as a plain Word .docx - not line-numbered pleading paper", False),
    ],
)
def test_a_pleading_request_is_read_from_the_words(text, wants):
    assert pleading.wants_pleading(text) is wants


# ---- wording and assembly defects ------------------------------------------------------------


def test_a_backticked_slot_renders_without_its_backticks(tmp_path):
    """(d) Stray backticks around a {{FILL}} slot."""
    from drafting_testkit import firm_data
    from tasks.drafting import format_check

    md = "# PROOF OF SERVICE\n\nOn `{{FILL: date of service | at service}}`, I served it.\n"
    path, _ = render.render(md, "memo", tmp_path / "x.docx", firm_data()["format"])
    text = format_check.doc_text(_docx(path))
    assert "`" not in text and "{{FILL: date of service | at service}}" in text


def test_the_firm_pleading_block_is_validated():
    from drafting_testkit import firm_data

    data = {**firm_data(), "inputs": {}}
    data["format"]["pleading"] = {"lines": 28, "line_pitch_pt": 24, "margins_in": [0.5, 0.5, 2.0, 1.5], "x": 1}
    problems = firm_mod.validate(data)
    assert any("unknown key" in p for p in problems)
    data["format"]["pleading"].pop("x")
    assert any("do not fit" in p for p in firm_mod.validate(data))
