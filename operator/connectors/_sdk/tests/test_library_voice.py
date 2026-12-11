"""The voice a firm's document is written in: the firm's baseline, varied for its attorney (library/voice.py).

Every firm, attorney, file and preference here is invented.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from operator_connector_sdk.library import voice

SROG = "special_interrogatories"
EXAMPLES = [
    {"file_id": "firm-1", "set_type": SROG, "attorney": None},
    {"file_id": "firm-2", "set_type": SROG, "attorney": None},
    {"file_id": "ann-1", "set_type": SROG, "attorney": "ann field"},
    {"file_id": "bo-1", "set_type": SROG, "attorney": "bo grant"},
    {"file_id": "bo-rfa", "set_type": "requests_for_admission", "attorney": "bo grant"},
]
RULES = [
    {"rule_id": "f0000001", "attorney": None},
    {"rule_id": "a0000001", "attorney": "Ann Field"},
]


def _prefs(spec: Path, person: str, body: str, *, tamper: bool = False) -> voice.Pref:
    blob = json.dumps({"schema_version": 1, "person": person, "body": body}).encode()
    slug = person.split("@")[0]
    (spec / "preferences").mkdir(parents=True, exist_ok=True)
    (spec / "preferences" / f"{slug}.json").write_bytes(blob + (b" " if tamper else b""))
    digest = hashlib.sha256(blob).hexdigest()
    manifest = {"preferences": {slug: {"person": person, "rel_path": f"preferences/{slug}.json", "sha256": digest}}}
    (spec / voice.PREFS_MANIFEST).write_text(json.dumps(manifest))
    return voice.Pref(slug, digest, body)


def test_two_attorneys_with_different_finals_get_different_voices() -> None:
    ann = voice.select(EXAMPLES, SROG, "ann field", RULES)
    bo = voice.select(EXAMPLES, SROG, "bo grant", RULES)
    assert ann.code == bo.code == voice.OWN
    assert ann.own.finals == ("ann-1",) and bo.own.finals == ("bo-1",)
    assert ann.firm.finals == bo.firm.finals == ("firm-1", "firm-2")
    assert ann.own.rules == ("a0000001",) and ann.firm.rules == ("f0000001",)


def test_an_attorney_with_no_finals_gets_the_firm_baseline_and_the_record_says_so() -> None:
    v = voice.select(EXAMPLES, SROG, "cy hale", RULES[:1])
    assert v.code == voice.BASELINE_ONLY
    assert v.own.finals == () and v.firm.finals == ("firm-1", "firm-2")
    assert v.to_json()["code"] == "attorney_has_no_finals"
    assert voice.record_problems({"u1": v.to_json()}) == []


def test_never_another_kind_of_sets_finals_and_no_attorney_is_the_firms() -> None:
    v = voice.select(EXAMPLES, "requests_for_admission", "ann field")
    assert v.code == voice.NO_FINALS and v.firm.finals == () and v.own.finals == ()
    assert voice.select(EXAMPLES, SROG, None).code == voice.NO_ATTORNEY
    assert voice.select(EXAMPLES, "form_interrogatories", None).code == voice.NO_FINALS


def test_the_attorneys_preferences_by_their_email_and_a_changed_file_is_never_none(tmp_path: Path) -> None:
    pref = _prefs(tmp_path, "ann@firm.example", "Short sentences.\nNo Latin.")
    assert voice.preferences(tmp_path, ["ANN@firm.example"]).items == (pref,)
    assert voice.preferences(tmp_path, ["bo@firm.example"]).status == voice.PREFS_NONE
    assert voice.preferences(tmp_path / "nothing", ["ann@firm.example"]).status == voice.PREFS_NONE
    _prefs(tmp_path, "ann@firm.example", "Short sentences.", tamper=True)
    assert voice.preferences(tmp_path, ["ann@firm.example"]).status == voice.PREFS_UNUSABLE


def test_the_brief_names_the_files_and_quotes_the_preferences_and_states_no_trait(tmp_path: Path) -> None:
    pref = _prefs(tmp_path, "ann@firm.example", "Short sentences.\nNo Latin.")
    v = voice.select(EXAMPLES, SROG, "ann field", RULES, [pref])
    labels = {"firm-1": "F1.docx", "firm-2": "F2.docx", "ann-1": "A1.docx"}
    said = voice.brief(v, "Ann Field", labels, [pref])
    assert said.startswith(voice.HEADING)
    assert "(F1.docx; F2.docx)" in said and "(A1.docx)" in said and "follow Ann Field's" in said
    assert "> Short sentences.\n> No Latin." in said
    # Nothing but the cited files and the attorney's own words: no style claim of ours.
    ours = said.split("\n> ")[0]
    for word in ("formal", "concise", "plain", "tone", "aggressive", "warm"):
        assert word not in ours.lower()
    baseline = voice.brief(voice.select(EXAMPLES, SROG, "cy hale"), "Cy Hale", labels)
    assert "no finished document of Cy Hale's" in baseline and "A1.docx" not in baseline
    assert voice.brief(voice.select([], SROG, "cy hale"), "Cy Hale", labels) == ""


def test_a_preference_reaches_the_brief_only_for_its_attorney(tmp_path: Path) -> None:
    pref = _prefs(tmp_path, "ann@firm.example", "No Latin.")
    nobody = voice.select(EXAMPLES, SROG, None, prefs=[pref])
    assert nobody.own.preferences == () and "No Latin" not in voice.brief(nobody, None, {}, [pref])


UNTYPED = [
    {"file_id": "firm-memo", "set_type": None, "attorney": None},
    {"file_id": "ann-memo", "set_type": None, "attorney": "ann field"},
]


def test_a_kind_with_no_set_types_takes_both_layers_from_files_that_name_none() -> None:
    """A memo, a mediation brief or a deposition outline names no kind of set, and its finals name none."""
    ann = voice.select(UNTYPED, None, "ann field")
    assert ann.code == voice.OWN and ann.own.finals == ("ann-memo",) and ann.firm.finals == ("firm-memo",)
    cy = voice.select(UNTYPED, None, "cy hale")
    assert cy.code == voice.BASELINE_ONLY and cy.firm.finals == ("firm-memo",)
    assert voice.select(UNTYPED, None, None).code == voice.NO_ATTORNEY


def test_a_typed_document_with_none_of_its_kind_takes_the_files_that_name_none_never_another_kind() -> None:
    """The drafter's own fall (pick.drafted_from): its kind of set's files, else those naming none."""
    mixed = [*UNTYPED, {"file_id": "firm-rfa", "set_type": "requests_for_admission", "attorney": None}]
    v = voice.select(mixed, SROG, "ann field")
    assert v.own.finals == ("ann-memo",) and v.firm.finals == ("firm-memo",)
    assert "firm-rfa" not in (*v.own.finals, *v.firm.finals)
