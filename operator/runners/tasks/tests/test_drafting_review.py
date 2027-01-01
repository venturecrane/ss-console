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
from drafting_testkit import ScriptedClient, standard_docs
from tasks.drafting import firm as firm_mod
from tasks.drafting import pleading, render, sets
from jobs_testkit import PRICING, make_pdf

CHECKER = Path(__file__).resolve().parents[3] / "templates" / "drafting" / "drafting_gate_check.py"
REQUEST = (
    "Please draft plaintiff's RFAs set one, RFPs set one and special interrogatories set one to the defendant, "
    "and put the requests into the caption so that they are on pleading paper."
)
KINDS = {
    "Requests for Admission": ("REQUEST FOR ADMISSION", "REQUESTS FOR ADMISSION", "Admit that YOU owned the PREMISES."),
    "Requests for Production": (
        "REQUEST FOR PRODUCTION",
        "REQUESTS FOR PRODUCTION",
        "All DOCUMENTS showing the PREMISES.",
    ),
    "Special Interrogatories": (
        "SPECIAL INTERROGATORY",
        "SPECIAL INTERROGATORIES",
        "IDENTIFY each PERSON who inspected the premises before the incident.",
    ),
}


@pytest.fixture(autouse=True)
def _checker(monkeypatch):
    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))


@pytest.fixture
def pricing(tmp_path: Path) -> Path:
    p = tmp_path / "pricing.json"
    p.write_text(json.dumps(PRICING), encoding="utf-8")
    return p


def one_set(label: str, n: int = 3) -> str:
    item, title, text = KINDS[label]
    items = "\n\n".join(f"{item} NO. {i}\n\n{text}" for i in range(1, n + 1))
    return (
        "| | |\n| --- | --- |\n| GAMMA EXAMPLE, Plaintiff, v. DELTA EXAMPLE, Defendant. | Case No. CV-0001 |\n"
        f"| | **PLAINTIFF GAMMA EXAMPLE'S {title} TO DEFENDANT DELTA EXAMPLE, SET ONE** |\n\n"
        "| | |\n| --- | --- |\n| PROPOUNDING PARTY: | GAMMA EXAMPLE |\n| RESPONDING PARTY: | DELTA EXAMPLE |\n"
        "| SET NO.: | ONE |\n\n"
        '# DEFINITIONS\n\n1. "INCIDENT" means the fall (ER record 1-15-26, p. 1).\n\n2. "PREMISES" means the store.\n\n'
        '3. "YOU" means DELTA EXAMPLE.\n\n4. "PERSON" means a natural person.\n\n'
        '5. "DOCUMENTS" means writings under Evidence Code section 250.\n\n'
        f"# {title}\n\n{items}\n\nDated: {{{{ATTORNEY: date}}}}\n\n=== ATTORNEY NOTES ===\n\n## REQUEST BASIS\n\nNone.\n"
    )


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


def docs_with_note():
    return [
        *standard_docs(),
        (
            "d9",
            "Note re discovery 3-1-26.pdf",
            make_pdf(["DRAFTED FORM ROGS, RFAS AND SPROGS UPLOADED TO THE TOOL."]),
            "f-plead",
        ),
    ]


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


def test_lower_case_defined_terms_are_capitalized_outside_quotations():
    doc = (
        '# DEFINITIONS\n\n1. "INCIDENT LOCATION" means the aisle.\n\n2. "INCIDENT" means the fall.\n\n'
        "# SPECIAL INTERROGATORIES\n\nSPECIAL INTERROGATORY NO. 1\n\nDescribe the incident location on the day of the "
        'incident, and quote the sign that read "incident area".\n\nDated: x\n\nAttorneys for the incident\n'
    )
    out, changes = sets.enforce_caps(doc)
    assert "Describe the INCIDENT LOCATION on the day of the INCIDENT" in out
    assert '"incident area"' in out and "Attorneys for the incident" in out
    assert len(changes) == 2 and sets.lowercase_uses(out) == []
    assert sets.lowercase_uses(doc) == ["INCIDENT LOCATION", "INCIDENT"]


def test_a_capitalized_term_never_defined_is_noted():
    doc = (
        '# DEFINITIONS\n\n1. "SURVEILLANCE VIDEO" means the store video.\n\n# SPECIAL INTERROGATORIES\n\n'
        "SPECIAL INTERROGATORY NO. 1\n\nIDENTIFY the custodian of the SURVEILLANCE FOOTAGE.\n\nDated: x\n"
    )
    assert sets.undefined_caps(doc) == ["SURVEILLANCE FOOTAGE"]


def test_a_word_the_records_own_name_prints_in_capitals_is_not_a_term():
    # 2026-11-05: a request naming the "Police Department CAD incident report"
    # failed the format check twice; a definition or lower case cannot fix a title.
    doc = (
        '# DEFINITIONS\n\n1. "SURVEILLANCE VIDEO" means the store video.\n\n# REQUESTS FOR ADMISSION\n\n'
        "REQUEST FOR ADMISSION NO. 1\n\nAdmit that the Police Department CAD incident report is genuine.\n\n"
        "REQUEST FOR ADMISSION NO. 2\n\nAdmit that the SURVEILLANCE FOOTAGE is genuine.\n\nDated: x\n"
    )
    names = ["CAD Report Galt", "Complaint - filed"]
    assert sets.undefined_caps(doc) == ["CAD", "SURVEILLANCE FOOTAGE"]
    assert sets.undefined_caps(doc, names) == ["SURVEILLANCE FOOTAGE"]
    assert sets.undefined_caps(doc, {"Complaint - filed": "text"}) == ["CAD", "SURVEILLANCE FOOTAGE"]


def test_an_abbreviation_is_never_told_to_be_written_in_lower_case():
    # 2026-11-05: the repair advice for an undefined abbreviation said "or write
    # it in lower case", which no repair can follow, and the set failed.
    doc = (
        '# DEFINITIONS\n\n1. "SURVEILLANCE VIDEO" means the store video.\n\n# REQUESTS FOR ADMISSION\n\n'
        "REQUEST FOR ADMISSION NO. 1\n\nAdmit that the CAD log is genuine.\n\n"
        "REQUEST FOR ADMISSION NO. 2\n\nAdmit that ALL of the SURVEILLANCE FOOTAGE is genuine, all of it.\n\nDated: x\n"
    )
    flagged = sets.undefined_caps(doc)
    assert "CAD" in flagged and "SURVEILLANCE FOOTAGE" in flagged
    assert sets.is_abbreviation("CAD", doc)
    assert not sets.is_abbreviation("ALL", doc)  # the set also writes "all"
    assert not sets.is_abbreviation("SURVEILLANCE FOOTAGE", doc)
    advice = sets.undefined_caps_advice(flagged, doc)
    phrase_part, abbrev_part = advice.split("; ")
    assert "SURVEILLANCE FOOTAGE" in phrase_part and "lower case" in phrase_part
    assert "CAD" in abbrev_part and "lower case" not in abbrev_part and "spell it out" in abbrev_part
    only = sets.undefined_caps_advice(["CAD"], doc)
    assert "lower case" not in only and "CAD" in only


def test_the_firm_pleading_block_is_validated():
    from drafting_testkit import firm_data

    data = {**firm_data(), "inputs": {}}
    data["format"]["pleading"] = {"lines": 28, "line_pitch_pt": 24, "margins_in": [0.5, 0.5, 2.0, 1.5], "x": 1}
    problems = firm_mod.validate(data)
    assert any("unknown key" in p for p in problems)
    data["format"]["pleading"].pop("x")
    assert any("do not fit" in p for p in firm_mod.validate(data))
