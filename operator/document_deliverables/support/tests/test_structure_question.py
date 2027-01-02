"""The structure question (structure_question.py): its units, answer shape, posture and plants. Every value is
invented; the model's answers are fake strings handed to ``parse``, as the facts question's tests do."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.tests import test_format_named as docs
from document_deliverables.library.by_hand import paper_slot
from document_deliverables.support import check_bound, facts_plants
from document_deliverables.support import structure_question as sq
from document_deliverables.support.check_questions import Ctx, Unit
from document_deliverables.support.result_check import File
from document_deliverables.support.tests.check_support import Model, file_of, home_of, run, world

__all__ = ["world"]  # the fixture, used by name

ROW = {"id": "owed-4", "document_class": "harbor_brief"}
OWN = {"document_class": "harbor_brief"}  # the runner's row, of the kind its home's library holds
SENDER = "warden@beacons.invalid"
ASK = "Please leave out the closing remarks section from this brief for the tide hearing next week."
HEADS = ["OPENING", "THE TIDE RECORD", "WHY THE BEACON STANDS", "CLOSING REMARKS"]


def paper(heads: list[str], table: bool = True, columns: tuple[str, ...] = ("Date", "Keeper", "Lamps")) -> bytes:
    """An invented paper: each heading bold and underlined over a paragraph, and a table at the end."""
    part = "".join(docs.line(h, docs.B, docs.U) + docs.BLANK + docs.line(docs.OTHER) + docs.BLANK for h in heads)
    if table:
        head = [docs.a_cell(c, marks=(docs.B,)) for c in columns]
        part += docs.a_table(head, *[[docs.a_cell("3/4/2031"), docs.a_cell("Ines Varga"), docs.a_cell("7")]] * 2)
    return docs.made(part)


def _slot(home: Path, slot: str, base: bytes | None, examples: list[bytes]) -> None:
    lib = home / "library" / slot
    (lib / "examples").mkdir(parents=True)
    (lib / "base").mkdir()
    if base is not None:
        (lib / "base" / "form.docx").write_bytes(base)
    for n, data in enumerate(examples, 1):
        (lib / "examples" / f"final {n}.docx").write_bytes(data)
    listed = [{"name": f"final {n}.docx", "tier": "firm"} for n in range(len(examples), 0, -1)]
    (lib / "examples" / "choice.json").write_text(json.dumps({"attorney": {}, "examples": listed}))


def _home(tmp_path: Path, *, slots: int = 1, request: str = ASK) -> Path:
    home = tmp_path / "workrunner" / "owed-4"
    _slot(home, "harbor_brief", paper(HEADS), [paper(HEADS), paper(HEADS), paper(HEADS), paper(HEADS)])
    if slots > 1:
        _slot(home, "lamp_ledger", paper(["LEDGER", "SIGNATURES"], table=False), [paper(["LEDGER", "SIGNATURES"])])
        (home / "library" / "asked.json").write_text(json.dumps([["lamp_ledger", ""]]))
    folder = home / "inputs" / "request"
    folder.mkdir(parents=True)
    (folder / "request.txt").write_text(f"From: Warden <{SENDER}>\nReceived: 2031-03-03\nSubject: brief\n\n{request}\n")
    return home


def _ctx(home: Path) -> Ctx:
    return Ctx(home, ROW, {}, [], None, {}, {})


def _one(home: Path, data: bytes, name: str = "Tide Brief.docx") -> Unit:
    (unit,) = sq.units(_ctx(home), File("src", data, name))
    return unit


def _id(unit: Unit, said: str, ref: bool = False) -> str:
    return next(i.id for i in unit.context["items"].values() if i.said == said and i.id.startswith("R") == ref)


def _answer(*items: dict[str, Any]) -> str:
    return "Here is what differs:\n" + json.dumps(list(items))


def _item(where: str, code: str = "section_added", **more: Any) -> dict[str, Any]:
    return {"kind_slot": "harbor_brief", "code": code, "where": where, "firm_asked": None, "sure": True, **more}


def test_one_slot_unit_hands_base_and_three_examples_and_the_firm_s_words(tmp_path: Path) -> None:
    home = _home(tmp_path)
    unit = _one(home, paper([*HEADS[:2], "A SECTION OF OUR OWN", *HEADS[2:]]))
    labels = [m.label for m in unit.material]
    assert labels[0].startswith("harbor_brief | base | form.docx") and len(labels) == 5  # base, 3 examples, firm
    assert [lab.split(" | ")[2] for lab in labels[1:4]] == ["final 4.docx", "final 3.docx", "final 2.docx"]
    assert labels[-1] == sq.FIRM_LABEL and "closing remarks" in unit.material[-1].text
    assert "[D3] heading: A SECTION OF OUR OWN" in unit.text and 'header "date | keeper | lamps"' in unit.text


def test_a_row_naming_no_kind_with_two_kinds_laid_hands_both_for_the_reader_to_name(tmp_path: Path) -> None:
    home = _home(tmp_path, slots=2)
    (unit,) = sq.units(Ctx(home, {"id": "owed-4"}, {}, [], None, {}, {}), File("src", paper(HEADS), "Tide Brief.docx"))
    slots = {m.label.split(" | ")[0] for m in unit.material if m.label != sq.FIRM_LABEL}
    assert slots == {"harbor_brief", "lamp_ledger"}
    assert set(unit.context["slots"].values()) == slots


def test_no_library_makes_no_unit_and_one_note(tmp_path: Path) -> None:
    home = tmp_path / "workrunner" / "owed-4"
    home.mkdir(parents=True)
    f = File("src", paper(HEADS), "Tide Brief.docx")
    assert sq.units(_ctx(home), f) == []
    assert [n["code"] for n in sq.notes(_ctx(home), f)] == [paper_slot.EMPTY]
    assert sq.units(Ctx(home, {"id": "owed-4"}, {}, [], None, {}, {}), f) == []  # a row naming no kind, none laid
    assert [n["code"] for n in sq.notes(Ctx(home, {"id": "owed-4"}, {}, [], None, {}, {}), f)] == [sq.NO_LIBRARY]


def _other_kinds(home: Path) -> None:
    """Two other kinds of the firm's papers stocked, and the row's own slot pulled with nothing in it."""
    _slot(home, "lamp_ledger", paper(["LEDGER", "SIGNATURES"], table=False), [paper(["LEDGER", "SIGNATURES"])])
    _slot(home, "buoy_list", None, [paper(["BUOYS"]), paper(["BUOYS"])])
    _slot(home, "harbor_brief", None, [])
    (home / "library" / "asked.json").write_text(json.dumps([["buoy_list", ""]]))  # the last pull that held any


def test_an_empty_own_slot_beside_other_kinds_stocked_is_one_note_and_no_unit(tmp_path: Path) -> None:
    home = tmp_path / "workrunner" / "owed-4"
    _other_kinds(home)
    f = File("src", paper(HEADS), "Tide Brief.docx")
    assert sq.units(_ctx(home), f) == []
    assert sq.notes(_ctx(home), f) == [{"code": paper_slot.EMPTY, "file": "Tide Brief.docx", "slot": "harbor_brief",
                                        "say": paper_slot.SAY[paper_slot.EMPTY]}]  # fmt: skip


def test_a_row_naming_no_kind_whose_pulls_hold_nothing_is_the_slot_not_known_note(tmp_path: Path) -> None:
    home = tmp_path / "workrunner" / "owed-4"
    _slot(home, "lamp_ledger", None, [])
    _slot(home, "buoy_list", None, [])
    ctx, f = Ctx(home, {"id": "owed-4"}, {}, [], None, {}, {}), File("src", paper(HEADS), "Tide Brief.docx")
    assert sq.units(ctx, f) == [] and [n["code"] for n in sq.notes(ctx, f)] == [paper_slot.UNKNOWN]


def test_a_revision_an_exhibit_and_a_note_beside_it_are_not_read(tmp_path: Path) -> None:
    home = _home(tmp_path)
    ctx = _ctx(home)
    assert sq.units(ctx, File("src", paper(HEADS), "Tide Brief.docx", base=b"PK")) == []
    assert sq.units(ctx, File("src", paper(HEADS), "Exhibit 3.docx")) == []


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "{}",
        '[{"code": "section_gone", "where": "D1", "sure": true}]',
        '[{"code": "section_added", "where": "D1", "sure": "yes", "kind_slot": null}]',
        '[{"code": "section_added", "where": "D1", "sure": true, "kind_slot": "atlas"}]',
        '[{"code": "section_added", "where": "", "sure": true, "kind_slot": null}]',
        "[1]",
    ],
)
def test_a_malformed_answer_or_an_unknown_code_is_refused(tmp_path: Path, text: str) -> None:
    unit = _one(_home(tmp_path), paper(HEADS))
    with pytest.raises(ValueError):
        sq.parse(text, unit)


def test_a_waiver_whose_quote_is_not_the_firm_s_is_not_waived(tmp_path: Path) -> None:
    unit = _one(_home(tmp_path), paper(HEADS[:3]))
    gone = _id(unit, "CLOSING REMARKS", ref=True)
    made_up = "Please leave out the closing remarks section because the warden said so on the phone."
    (real, fake) = sq.parse(
        _answer(_item(gone, "section_missing", firm_asked=ASK), _item(gone, "section_missing", firm_asked=made_up)),
        unit,
    ).findings
    assert real["firm_asked"] == ASK and fake["firm_asked"] is None and fake["quote_unmatched"]
    refusals, notes = sq.posture(_ctx(tmp_path), unit, [real, fake])
    assert [n["code"] for n in notes] == [sq.DECLARED] and [r["code"] for r in refusals] == ["section_missing"]
    assert '"CLOSING REMARKS"' in refusals[0]["say"] and refusals[0]["section"] == "CLOSING REMARKS"


def test_posture_refuses_notes_unsure_and_a_paper_of_no_kind(tmp_path: Path) -> None:
    unit = _one(_home(tmp_path), paper([*HEADS, "A SECTION OF OUR OWN"]))
    added = _id(unit, "A SECTION OF OUR OWN")
    got = sq.parse(_answer(_item(added), _item("D1", "section_reordered", sure=False),
                           _item(added, kind_slot=None)), unit).findings  # fmt: skip
    refusals, notes = sq.posture(_ctx(tmp_path), unit, got)
    assert [r["code"] for r in refusals] == ["section_added"] and refusals[0]["key"]
    assert [n["code"] for n in notes] == [sq.UNSURE, sq.NOT_KIND]


def test_the_same_refusal_on_a_third_changed_check_passes_over(tmp_path: Path) -> None:
    home = _home(tmp_path)
    answer = None
    for k, heads in enumerate(([*HEADS, "OURS"], [*HEADS, "OURS", "OPENING NOTE"], ["OURS", *HEADS])):
        unit = _one(home, paper(heads))
        answer = sq.parse(_answer(_item(_id(unit, "OURS"))), unit).findings
        refusals, _n = sq.posture(_ctx(home), unit, answer)
        sent, stands, _q, _once = check_bound.bound(home, sq.QUESTION, refusals, True)
        assert (len(sent), len(stands)) == ((1, 0) if k < 2 else (0, 1))  # renumbered, it is the same finding
    assert stands[0]["code"] == "structure_passed_over" and stands[0]["was"] == "section_added"


def test_plants_drop_add_and_remove_and_a_reader_that_names_them_is_caught(tmp_path: Path) -> None:
    unit = _one(_home(tmp_path), paper(HEADS))
    (plant,) = sq.plants(_ctx(tmp_path), unit, "seed-1") or []
    assert len(plant.context["planted"]) == 3 and plant.key == f"{unit.key}:plant"
    draft = plant.context["draft"]
    assert len([i for i in draft if i.kind == "heading"]) == len(HEADS)  # one dropped, one added
    assert not [i for i in draft if i.kind == "table"]
    names = plant.context["names"]
    added = next(i for i in draft if i.name not in {x.name for x in unit.context["draft"]})
    dropped = next(i for i in unit.context["draft"] if i.kind == "heading" and i.name not in {x.name for x in draft})
    answer = _answer(_item(added.id), _item(_id(plant, dropped.said, ref=True), "section_missing"),
                     _item(_id(plant, unit.context["draft"][-1].said, ref=True), "table_missing"))  # fmt: skip
    got = sq.parse(answer, plant).findings
    assert sorted(facts_plants.caught(plant.context["planted"], got)) == sorted(plant.context["planted"])
    assert {names[f["n"] - 1] for f in got} >= {added.name, dropped.name}


def test_the_brief_holds_no_matter_or_firm_text(tmp_path: Path) -> None:
    unit = _one(_home(tmp_path), paper(HEADS))
    words = [*HEADS, "Ines Varga", "warden", "tide", "harbor_brief", "Tide Brief"]
    assert not [w for w in words if w.lower() in sq.BRIEF.lower()]
    assert sq.QUESTION.name == "structure" and sq.QUESTION.model_key == sq.MODEL_KEY
    assert sq.fulfil(_ctx(tmp_path), unit, []) is None


def test_a_structure_refusal_left_in_place_twice_ends_as_a_note_and_the_request_files(
    tmp_path: Path, world: Any
) -> None:
    """Through the runner: the reader finds the same added section on three attempts the lead staged; the first two
    are sent back, the third stands as ``structure_passed_over`` and nothing holds the filing."""
    home = home_of(tmp_path, {"tide.pdf": ["The tide record page."]})
    _slot(home, "harbor_brief", paper(HEADS), [paper(HEADS), paper(HEADS)])
    (home / "library" / "asked.json").write_text(json.dumps([["harbor_brief", ""]]))

    def rule(unit: Unit, _r: int) -> Any:
        if "#structure" not in unit.key:
            return {"findings": [], "asks": []}
        return [_item("OURS")]

    model = Model(rule, catches=True)
    for k, heads in enumerate(([*HEADS, "OURS"], ["OURS", *HEADS], [*HEADS[:2], "OURS", *HEADS[2:]])):
        found, notes, _s = run(home, [file_of(paper(heads))], model, row=OWN)
        said = [n["code"] for n in notes]
        if k < 2:
            assert [f["code"] for f in found] == ["section_added"] and f"Sent back {k + 1} of 2" in found[0]["say"]
        else:
            assert found == [] and "structure_passed_over" in said  # nothing holds it: the request files
    assert any("#structure" in key and m == "reader-s" for m, key, *_r in model.calls)


def _ran(tmp_path: Path, world: Any, spoil: Any) -> tuple[Model, list[dict[str, Any]], list[dict[str, Any]]]:
    """One check through the runner with the firm's library spoiled by ``spoil(home)``: the facts question answers
    nothing, the structure question nothing."""
    home = home_of(tmp_path, {"tide.pdf": ["The tide record page."]})
    _slot(home, "harbor_brief", paper(HEADS), [paper(HEADS), paper(HEADS)])
    (home / "library" / "asked.json").write_text(json.dumps([["harbor_brief", ""]]))
    spoil(home)
    model = Model(lambda unit, _r: [] if "#structure" in unit.key else {"findings": [], "asks": []}, catches=True)
    found, notes, _s = run(home, [file_of(paper([*HEADS, "The keeper rang the bell at noon."]))], model, row=OWN)
    return model, found, notes


def _facts_read(model: Model) -> bool:
    return any("#structure" not in key and ":plant" not in key for _m, key, *_r in model.calls)


def test_a_reference_that_is_not_a_word_file_is_skipped_and_noted(tmp_path: Path, world: Any) -> None:
    examples = Path("library") / "harbor_brief" / "examples"
    model, found, notes = _ran(tmp_path, world, lambda h: (h / examples / "final 1.docx").write_bytes(b"not a zip"))
    (note,) = [n for n in notes if n["code"] == sq.NOT_JUDGED]
    assert (note["file"], note["what"]) == ("Letter.docx", "Unreadable")  # the class name only, never its words
    assert _facts_read(model) and found == []
    structure = [labels for _m, key, _t, labels, _p in model.calls if key.endswith("#structure")]
    assert structure and not any("final 1.docx" in lab for lab in structure[0])  # the others still handed


def test_a_folder_that_cannot_be_listed_is_noted_and_the_facts_question_still_runs(tmp_path: Path, world: Any) -> None:
    base = tmp_path / "workrunner" / "owed-7" / "library" / "harbor_brief" / "base"  # read by this question alone
    try:
        model, found, notes = _ran(tmp_path, world, lambda h: base.chmod(0))
    finally:
        base.chmod(0o755)
    assert [n["what"] for n in notes if n["code"] == sq.NOT_JUDGED] == ["PermissionError"]
    assert _facts_read(model) and found == []
    structure = [labels for _m, key, _t, labels, _p in model.calls if key.endswith("#structure")]
    assert structure and not any("| base |" in lab for lab in structure[0])  # the examples still handed


def test_a_choice_record_that_is_a_list_is_read_as_none(tmp_path: Path, world: Any) -> None:
    record = Path("library") / "harbor_brief" / "examples" / "choice.json"
    model, _f, notes = _ran(tmp_path, world, lambda h: (h / record).write_text("[1, 2]"))
    assert _facts_read(model) and any(key.endswith("#structure") for _m, key, *_r in model.calls)
    assert not [n for n in notes if n["code"] == sq.NOT_JUDGED]


def test_a_fault_anywhere_in_the_question_is_a_note_never_the_check_s_fault(tmp_path: Path, world: Any,
                                                                           monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    def broken(*_a: Any) -> Any:
        raise KeyError("invented")

    monkeypatch.setattr(sq, "folders", broken)
    monkeypatch.setattr(sq, "_unit", broken)
    model, found, notes = _ran(tmp_path, world, lambda h: None)
    assert [n["what"] for n in notes if n["code"] == sq.NOT_JUDGED] == ["KeyError"]
    assert _facts_read(model) and found == [] and "verify_crashed" not in [n["code"] for n in notes]


def test_no_room_left_for_the_structure_question_is_a_partial_note_never_a_silent_pass(
    tmp_path: Path, world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from document_deliverables.support import check_agent

    monkeypatch.setattr(check_agent, "limit_of", lambda *_a, **_k: 0.01)  # the facts question's one call, no more
    model, found, notes = _ran(tmp_path, world, lambda h: None)
    assert _facts_read(model) and not any(key.endswith("#structure") for _m, key, *_r in model.calls)
    assert {"code": "checker_partial", "at": [0, 1]} in notes and found == []
    (said,) = [n for n in notes if n["code"] == sq.NOT_JUDGED]  # the paper nobody read is named, never passed
    assert (said["file"], said["what"]) == ("Letter.docx", "spend_cap")


def test_no_room_for_any_call_still_names_the_paper_structure_did_not_judge(
    tmp_path: Path, world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from document_deliverables.support import check_agent

    monkeypatch.setattr(check_agent, "limit_of", lambda *_a, **_k: 0.0)
    model, found, notes = _ran(tmp_path, world, lambda h: None)
    assert model.calls == [] and found == []
    assert [(n["file"], n["what"]) for n in notes if n["code"] == sq.NOT_JUDGED] == [("Letter.docx", "spend_cap")]


def test_a_firm_sentence_that_names_another_part_is_no_waiver(tmp_path: Path) -> None:
    """A real sentence of the firm's, but about a section, not the table the finding is at: the finding stands."""
    unit = _one(_home(tmp_path), paper(HEADS, columns=("Date", "Lamps")))
    table = _id(unit, next(i.said for i in unit.context["draft"] if i.kind == "table"))
    part = "from this brief for the tide hearing next week"
    (f,) = sq.parse(_answer(_item(table, "table_differs", firm_asked=part)), unit).findings
    assert f["firm_asked"] is None and f["quote_unmatched"]
    closing = _id(unit, "CLOSING REMARKS")
    (g,) = sq.parse(_answer(_item(closing, firm_asked=ASK)), unit).findings
    assert g["firm_asked"] == ASK  # the sentence that names that heading is one
    (h,) = sq.parse(_answer(_item("the part near the end", firm_asked=ASK)), unit).findings
    assert h["firm_asked"] is None  # a finding at no line code knows is never waived


def test_findings_at_no_line_each_keep_their_own_ordinal(tmp_path: Path) -> None:
    unit = _one(_home(tmp_path), paper(HEADS))
    got = sq.parse(_answer(_item("somewhere early"), _item("somewhere late"), _item("D1")), unit).findings
    names = unit.context["names"]
    assert [f["n"] for f in got] == [len(names) + 1, len(names) + 2, 1]


def test_a_reader_that_rewords_or_renames_its_slot_cannot_reset_the_send_backs(tmp_path: Path) -> None:
    """Each check the reader finds something new, at no line or under another slot's name: the file's own count ends
    it on the third check."""
    home = _home(tmp_path, slots=2)
    row = {"id": "owed-4"}  # no kind: both slots handed, the reader may name either
    stands: list[dict[str, Any]] = []
    for k, (where, slot) in enumerate((("near the top", "harbor_brief"), ("a later part", "lamp_ledger"),
                                       ("D2", "harbor_brief"))):  # fmt: skip
        (unit,) = sq.units(Ctx(home, row, {}, [], None, {}, {}), File("src", paper([*HEADS, f"OURS {k}"]), "T.docx"))
        got = sq.parse(_answer(_item(where, kind_slot=slot)), unit).findings
        refusals, _n = sq.posture(_ctx(home), unit, got)
        sent, stands, _q, _once = check_bound.bound(home, sq.QUESTION, refusals, True)
        assert (len(sent), len(stands)) == ((1, 0) if k < 2 else (0, 1))
    assert stands[0]["code"] == "structure_passed_over"


def test_a_draft_with_no_heading_or_table_is_compared_with_the_firm_s_papers(tmp_path: Path) -> None:
    unit = _one(_home(tmp_path), docs.made(docs.line(docs.OTHER)))
    assert unit.context["draft"] == [] and "(no headings or tables)" in unit.text
    (f,) = sq.parse(_answer(_item(_id(unit, "OPENING", ref=True), "section_missing")), unit).findings
    refusals, _n = sq.posture(_ctx(tmp_path), unit, [f])
    assert [r["code"] for r in refusals] == ["section_missing"] and refusals[0]["section"] == "OPENING"


def test_a_reference_that_raises_on_read_is_skipped_and_noted(tmp_path: Path, world: Any,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    real = Path.read_bytes

    def flaky(self: Path) -> bytes:
        if self.name == "final 1.docx" and sys._getframe(1).f_globals["__name__"] == sq.__name__:
            raise OSError("invented")  # this question's read alone: the facts question reads its own way
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", flaky)
    model, found, notes = _ran(tmp_path, world, lambda h: None)
    assert [n["what"] for n in notes if n["code"] == sq.NOT_JUDGED] == ["OSError"]
    assert _facts_read(model) and found == []
    structure = [labels for _m, key, _t, labels, _p in model.calls if key.endswith("#structure")]
    assert structure and not any("final 1.docx" in lab for lab in structure[0])
