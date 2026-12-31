"""A sentence no page supports (facts_question ``unsupported``): sent back to the lead once, then a note.

Every name, amount, date, file and page here is invented.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.tests import revise_support as docs
from document_deliverables.support import check_agent, check_bound, facts_question, facts_sections
from document_deliverables.support import verify_pool, verify_reader
from document_deliverables.support.check_questions import Unit
from document_deliverables.support.tests.check_support import (
    Confirm, Model, claim, doc, file_of, home_of, numbered, run, world, wrong_on,
)  # fmt: skip

__all__ = ["world"]  # the fixture, used by name

FILE = "ledger.pdf"
PAGES = ["Cover sheet.", "Northgate Clinic visit on April 3, 2025. Charge $640.00."]
LOOSE = "The fee was $275.40 on May 8, 2025."


def unsupported_on(*words: str) -> Any:
    """A checker that answers ``unsupported`` for every sentence holding one of ``words``."""

    def rule(unit: Unit, _r: int) -> dict[str, Any]:
        return {"findings": [{"n": n, "verdict": "unsupported", "what": "amount"}
                             for n, t in numbered(unit.text).items() if any(w in t for w in words)]}  # fmt: skip

    return rule


def facts(found: list[dict[str, Any]]) -> list[tuple[str, int]]:
    return [(f["code"], f["paragraph"]) for f in found]


def unsup_notes(notes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [n for n in notes if n["code"] == facts_question.UNSUPPORTED]


def note(*paragraphs: int, file: str = "Letter.docx") -> dict[str, Any]:
    return {"code": "facts_unsupported", "file": file, "paragraph": list(paragraphs),
            "say": facts_question.UNSUPPORTED_NOTE_SAY}  # fmt: skip


def test_a_first_unsupported_sentence_refuses_with_the_say(tmp_path: Path, world: Confirm) -> None:
    home = home_of(tmp_path, {FILE: PAGES})
    found, notes, _s = run(home, [file_of(doc("Opening.", LOOSE))], Model(unsupported_on("$275.40")))
    assert facts(found) == [("facts_unsupported", 2)]
    say = found[0]["say"]
    assert say.startswith(facts_question.UNSUPPORTED_SAY) and "Sent back 1 of 1." in say
    assert "did not happen or does not exist" in say and "facts-check.txt" not in say
    assert set(found[0]) == {"code", "file", "part", "paragraph", "what", "say"}
    assert "$275.40" not in json.dumps(found) and not (home / check_bound.QUOTES).exists()
    assert world.calls == [] and unsup_notes(notes) == []  # nothing to confirm: no page to read it against


def test_the_same_sentence_again_is_a_note_with_a_say(tmp_path: Path, world: Confirm) -> None:
    home = home_of(tmp_path, {FILE: PAGES})
    model = Model(unsupported_on("$275.40"))
    files = [file_of(doc("Opening.", LOOSE))]
    assert facts(run(home, files, model)[0]) == [("facts_unsupported", 2)]
    found, notes, _s = run(home, files, model)  # the lead judged the fact right and changed nothing
    assert found == [] and unsup_notes(notes) == [note(2)]
    assert "will not be refused" in unsup_notes(notes)[0]["say"]
    assert run(home, files, model)[:2] == (found, notes)  # a third check ends the same


def test_a_reworded_sentence_of_no_value_is_refused_once_then_a_note(tmp_path: Path, world: Confirm) -> None:
    home = home_of(tmp_path, {FILE: PAGES})
    model = Model(unsupported_on("never"))
    texts = ["The client never missed therapy.", "The client never skipped treatment.",
             "Treatment was never interrupted by the client."]  # fmt: skip
    out = [run(home, [file_of(doc("Opening.", t))], model) for t in texts]
    assert facts(out[0][0]) == [("facts_unsupported", 2)]
    assert [(o[0], unsup_notes(o[1])) for o in out[1:]] == [([], [note(2)]), ([], [note(2)])]


def test_a_checker_that_misses_it_on_one_read_does_not_send_it_back_again(tmp_path: Path, world: Confirm) -> None:
    home = home_of(tmp_path, {FILE: PAGES})
    out = []
    for i in range(4):  # another paragraph edited each time; the sentence flagged only on every other read
        model = Model(unsupported_on("$275.40") if i % 2 == 0 else unsupported_on("not in any sentence"))
        out.append(run(home, [file_of(doc("Opening.", LOOSE, f"Other {i}."))], model))
    assert facts(out[0][0]) == [("facts_unsupported", 2)]
    assert [(o[0], unsup_notes(o[1])) for o in out[1:]] == [([], []), ([], [note(2)]), ([], [])]


def test_a_value_taken_out_of_the_sentence_is_a_note(tmp_path: Path, world: Confirm) -> None:
    home = home_of(tmp_path, {FILE: PAGES})
    model = Model(unsupported_on("$275.40"))
    assert facts(run(home, [file_of(doc("Opening.", LOOSE))], model)[0]) == [("facts_unsupported", 2)]
    found, notes, _s = run(home, [file_of(doc("Opening.", "The fee was $275.40."))], model)
    assert found == [] and unsup_notes(notes) == [note(2)]


def test_a_sentence_whose_claim_now_cites_a_page_that_states_it_is_clean(tmp_path: Path, world: Confirm) -> None:
    home = home_of(tmp_path, {FILE: PAGES})
    sentence = "Northgate Clinic charged $640.00."

    def rule(unit: Unit, _r: int) -> dict[str, Any]:  # supported once a cited page prints the amount
        pages = " ".join(m.text for m in unit.material if not m.seeded)
        return {"findings": [{"n": n, "verdict": "unsupported", "what": "amount"}
                             for n, t in numbered(unit.text).items() if "$640.00" in t and "640.00" not in pages]}  # fmt: skip

    files = [file_of(doc(sentence))]
    assert facts(run(home, files, Model(rule, catches=True), {"claims": [claim("$640.00", FILE, 1)]})[0]) == [
        ("facts_unsupported", 1)
    ]
    found, notes, _s = run(home, files, Model(rule, catches=True), {"claims": [claim("$640.00", FILE, 2)]})
    assert found == [] and unsup_notes(notes) == []


def test_a_new_sentence_with_the_same_date_after_the_first_is_taken_out_is_a_note(
    tmp_path: Path, world: Confirm
) -> None:
    home = home_of(tmp_path, {FILE: PAGES})
    model = Model(unsupported_on("May 8, 2025"))
    first = "He was first seen at the clinic on May 8, 2025."
    assert facts(run(home, [file_of(doc("Opening.", "Middle.", first))], model)[0]) == [("facts_unsupported", 3)]
    other = "Surgery was then scheduled for May 8, 2025."
    found, notes, _s = run(home, [file_of(doc("Opening.", "Middle.", "More.", other))], model)
    assert found == [] and unsup_notes(notes) == [note(4)]


def test_an_unsupported_send_back_beside_a_wrong_fact_leaves_its_two_send_backs(tmp_path: Path, world: Confirm) -> None:
    home = home_of(tmp_path, {FILE: PAGES})
    wrong = wrong_on("$640.00", FILE, 2, "Charge $640.00.")
    both = Model(lambda u, r: {"findings": [*wrong(u, r)["findings"], *unsupported_on("$275.40")(u, r)["findings"]]})
    good = {"claims": [claim("$640.00", FILE, 2)]}
    texts = ["Northgate Clinic was paid $640.00.", LOOSE]
    staged = [[file_of(doc(*[f"Intro {j}." for j in range(i)], *texts))] for i in range(3)]
    one = run(home, staged[0], both, good)[0]
    assert sorted(f["code"] for f in one) == ["fact_differs_from_page", "facts_unsupported"]
    assert "Sent back 1 of 2" in next(f["say"] for f in one if f["code"] == "fact_differs_from_page")
    two, notes, _s = run(home, staged[1], both, good)
    assert [f["code"] for f in two] == ["fact_differs_from_page"] and "Sent back 2 of 2" in two[0]["say"]
    assert unsup_notes(notes) == [note(3)]
    three, notes, _s = run(home, staged[2], both, good)
    assert three == [] and [n["was"] for n in notes if n["code"] == facts_question.STANDS] == ["fact_differs_from_page"]


def _table(*rows: tuple[str, ...]) -> bytes:
    return docs.docx(docs.para(docs.run("The charges are set out below."))
                     + docs.table(*[[docs.cell(docs.para(docs.run(c))) for c in row] for row in rows]))  # fmt: skip


def test_a_table_cell_and_a_second_file_are_each_sent_back_once(tmp_path: Path, world: Confirm) -> None:
    home = home_of(tmp_path, {FILE: PAGES})
    model = Model(unsupported_on("$812.06"))
    table = _table(("Provider", "Billed"), ("Westbrook Therapy", "$812.06"))
    files = [file_of(table, "Summary.docx"), file_of(doc("Opening.", "Westbrook Therapy billed $812.06."), "Memo.docx")]
    found = run(home, files, model)[0]
    assert sorted((f["file"], f["part"]) for f in found) == [("Memo.docx", "body"), ("Summary.docx", "table 1 row 2")]
    cell = next(f for f in found if f["file"] == "Summary.docx")
    assert "this paragraph" not in cell["say"] and "for table 1 row 2 states" in cell["say"]
    found, notes, _s = run(home, list(reversed(files)), model)
    assert found == [] and sorted(n["file"] for n in unsup_notes(notes)) == ["Memo.docx", "Summary.docx"]
    later = file_of(doc("Westbrook Therapy billed $812.06 again."), "Exhibit list.docx")
    found = run(home, [*files, later], model)[0]  # a file new to the row gets its own round
    assert [(f["file"], f["paragraph"]) for f in found] == [("Exhibit list.docx", 1)]


LATER = {
    "cut short": check_agent._Late,
    "unreachable": lambda: verify_reader.Unavailable("unreachable"),
    "stopped": lambda: verify_pool.Stopped("stopped"),
}


@pytest.mark.parametrize("how", sorted(LATER))
def test_a_later_question_that_fails_never_spends_the_files_round(
    tmp_path: Path, world: Confirm, monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    home = home_of(tmp_path, {FILE: PAGES})
    files, model = [file_of(doc("Opening.", LOOSE))], Model(unsupported_on("$275.40"))
    real, asked = check_agent.ask_question, []
    later = dataclasses.replace(facts_question.QUESTION, name="later", units=lambda ctx, f: [Unit("later-1", "x")])
    monkeypatch.setattr(check_agent, "questions", lambda: [facts_question.QUESTION, later])

    def then_fails(run: Any, units: Any, ceiling: Any) -> Any:
        asked.append(run.q.name)
        if run.q.name != "facts":
            raise LATER[how]()
        return real(run, units, ceiling)

    monkeypatch.setattr(check_agent, "ask_question", then_fails)
    found, _n, _s = run(home, files, model)
    assert "facts" in asked and len(asked) > 1 and not any(f["code"] == "facts_unsupported" for f in found)
    monkeypatch.setattr(check_agent, "ask_question", real)
    monkeypatch.setattr(check_agent, "questions", lambda: [facts_question.QUESTION])
    found = run(home, files, model)[0]
    assert facts(found) == [("facts_unsupported", 2)] and "Sent back 1 of 1." in found[0]["say"]


def test_a_crash_after_the_questions_never_spends_the_files_round(
    tmp_path: Path, world: Confirm, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = home_of(tmp_path, {FILE: PAGES})
    files, model = [file_of(doc("Opening.", LOOSE))], Model(unsupported_on("$275.40"))
    real = facts_sections.unasked

    def boom(ctx: Any) -> Any:
        raise RuntimeError("invented fault")

    monkeypatch.setattr(facts_sections, "unasked", boom)
    assert run(home, files, model) == ([], [{"code": "verify_crashed"}], ["verify"])
    monkeypatch.setattr(facts_sections, "unasked", real)
    found = run(home, files, model)[0]
    assert facts(found) == [("facts_unsupported", 2)] and "Sent back 1 of 1." in found[0]["say"]


def test_two_sentences_with_one_value_in_one_check_are_each_sent_back_then_both_are_the_note(
    tmp_path: Path, world: Confirm
) -> None:
    home = home_of(tmp_path, {FILE: PAGES})
    one, two = "The pharmacy charged $275.40 for the prescription.", "Physical therapy sessions cost $275.40 overall."
    model = Model(unsupported_on("$275.40"))
    assert facts(run(home, [file_of(doc("Opening.", one, two))], model)[0]) == [
        ("facts_unsupported", 2),
        ("facts_unsupported", 3),
    ]
    found, notes, _s = run(home, [file_of(doc("Opening.", "Inserted.", one, two))], model)
    assert found == [] and unsup_notes(notes) == [note(3, 4)]
    seen = json.loads((home / check_bound.SEEN).read_text())
    assert [v[0] for k, v in seen.items() if k.startswith("once:")] == [1]  # one round for the file, no sentence
    assert "$275.40" not in json.dumps(seen) and "pharmacy" not in json.dumps(seen) and "Letter" not in json.dumps(seen)
