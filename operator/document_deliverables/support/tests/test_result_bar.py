"""THE BAR AT CHECK (result_bar.py, through result_check.run): a chronology is staged only as a finished recipe run's
measured output, corrected. Every value is invented: the clients, providers, dates and file ids."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest


from packs.law_ca.chronology import paper
from packs.law_ca.tests import chron_support as cs
from packs.law_ca.tests import revise_support as docs
from document_deliverables.support import rehearse_seat, result_bar, result_check, row_home

MATTER = "matter-0812-invented"
CODES = set(result_bar.CODES)


def entries(n: int, *, first: int = 1) -> list[str]:
    return [
        f"0{1 + i % 9}/1{i % 10}/2024 Invented Clinic {i}: follow-up visit number {i}." for i in range(first, n + first)
    ]


def chronology(lines: list[str]) -> bytes:
    """A chronology in the firm's short form, its timeline the lines given."""
    return paper.docx([
        ("title", "Medical Chronology"),
        ("heading", "Records Reviewed and Limitations"), ("line", "The records listed below were reviewed."),
        ("heading", "1. Treatment Timeline"), *[("line", x) for x in lines],
        ("heading", "2. Past Treatment History"), ("table", [cs.SUMMARY_HEADS, ["a", "b", "c", "d"]]),
        ("heading", "3. Diagnostic Highlights"), ("table", [cs.DIAGNOSTIC_HEADS, ["e", "f", "g", "h"]]),
        ("heading", "4. Medical Summary"), ("table", [["Area", "Summary"]]),
        ("heading", "5. Exhibit List"), ("table", [cs.EXHIBIT_HEADS, ["1", "Invented Clinic records"]]),
    ])  # fmt: skip


MEASURED = entries(20)


def row(work_kind: str = "medchron", delivered: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"id": "owed-812", "reason": "request", "matter_id": MATTER, "document_class": "",
            "envelope": {"work_kind": work_kind}, "delivered": delivered or []}  # fmt: skip


def home_of(tmp_path: Path) -> Path:
    home = tmp_path / "workrunner" / "owed-812"
    home.mkdir(parents=True)
    return home


def recipe(home: Path, n: int, ending: str, data: bytes | None = None, bars: list[dict[str, Any]] | None = None,
           record: dict[str, Any] | None = None) -> None:  # fmt: skip
    """A recipe run as row_recipe leaves it: its ending, its filed Word file and its delivery record."""
    folder = home / "recipe" / f"recipe-{n}"
    (folder / "filed").mkdir(parents=True)
    if data is not None:
        (folder / "filed" / "Medical Chronology.docx").write_bytes(data)
        ending = f"done {folder / 'filed' / 'Medical Chronology.docx'}"
    (folder / "ending").write_text(ending)
    if ending.startswith("done "):
        doc = dict(record or {})
        doc["bar"] = bars if bars is not None else [{"met": True, "checked_by_smd": False, "basis": "pooled"}]
        (folder / "record.json").write_text(json.dumps(doc))


def staged(tmp_path: Path, *files: bytes, form: str = "new_document") -> dict[str, Any]:
    out = []
    for i, data in enumerate(files):
        path = tmp_path / "work" / f"chronology-{i}.docx"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
        out.append({"path": str(path), "name": f"Medical Chronology {i}.docx"})
    return {"form": form, "files": out, "message": "Filed " + ", ".join(f["name"] for f in out) + "."}


def bar_findings(home: Path) -> list[dict[str, Any]]:
    return [f for f in json.loads((home / result_check.CHECK_JSON).read_text())["findings"] if f["code"] in CODES]


def check(home: Path, r: dict[str, Any], result: dict[str, Any], **kw: Any) -> result_check.Checked:
    return result_check.run(home, r, result, **kw)


def test_a_measured_run_with_one_date_corrected_passes(tmp_path) -> None:
    home = home_of(tmp_path)
    recipe(home, 1, "", chronology(MEASURED))
    fixed = [*MEASURED[:4], MEASURED[4].replace("/2024", "/2023"), *MEASURED[5:]]
    check(home, row(), staged(tmp_path, chronology(fixed)))
    assert bar_findings(home) == []


def test_a_freehand_chronology_after_the_recipe_can_no_longer_resume_is_not_measured_and_is_smds(tmp_path) -> None:
    """FALSIFIER (the 2026-12-21 request): take the bar out of result_check.run and this stages."""
    home = home_of(tmp_path)
    recipe(home, 1, "failed:help_work_failed")
    recipe(home, 2, "failed:step_in:help_measure_void")
    check(home, row(), staged(tmp_path, chronology(entries(30, first=40))))
    (got,) = bar_findings(home)
    assert got["code"] == "chronology_not_measured" and got["fixable"] is False and "the measured run" in got["say"]
    assert not any(w in got["say"] for w in ("row_tools", "recipe", "READY TO FILE"))  # every route's agent reads it


@pytest.mark.parametrize("ends", [
    ["failed:deadline"],
    ["failed:help_work_failed", "failed:matter_listing_seat_unreachable"],  # a seat that did not answer is no failure
    ["failed:help_work_failed", "failed:no_client", "refused:over_cap"],  # nor a mistyped name, nor a refusal
    ["failed:step_in:help_measure_void", "failed:stalled"],  # a later run began afresh
])  # fmt: skip
def test_while_the_recipe_can_be_run_again_the_lead_is_sent_back_to_it(tmp_path, ends) -> None:
    home = home_of(tmp_path)
    for n, end in enumerate(ends, 1):
        recipe(home, n, end)
    check(home, row(), staged(tmp_path, chronology(entries(12, first=60))))
    (got,) = bar_findings(home)
    assert got["code"] == "chronology_not_measured" and got["fixable"] is True


@pytest.mark.parametrize("bar", [
    [{"met": False, "checked_by_smd": True}],  # a person's clearance is not a measurement
    [{"met": True, "checked_by_smd": True}],
    [],  # no bar in the record: the run was never measured
])  # fmt: skip
def test_a_run_not_measured_met_never_passes(tmp_path, bar) -> None:
    home = home_of(tmp_path)
    recipe(home, 3, "", chronology(MEASURED), bars=bar)
    check(home, row(), staged(tmp_path, chronology(MEASURED)))
    (got,) = bar_findings(home)
    assert got["code"] == "chronology_not_measured" and got["fixable"] is False


def test_a_joint_matter_needs_a_measured_run_per_clients_file(tmp_path) -> None:
    home = home_of(tmp_path)
    second = entries(18, first=200)
    recipe(home, 1, "", chronology(MEASURED))
    check(home, row(), staged(tmp_path, chronology(MEASURED), chronology(second)))
    assert [(f["code"], f["file"]) for f in bar_findings(home)] == [
        ("chronology_not_measured", "Medical Chronology 1.docx")
    ]
    recipe(home, 2, "", chronology(second))
    check(home, row(), staged(tmp_path, chronology(MEASURED), chronology(second)))
    assert bar_findings(home) == []


@pytest.mark.parametrize("out", [{7}, {3, 9, 10}, set(range(15)), set(range(20)) - {4, 11}])
def test_entries_left_out_are_not_the_bars_to_refuse(tmp_path, out) -> None:
    """One, three of the twenty ("leave out the psychiatric treatment"), fifteen ("only the last two years"), and all but
    two that are not side by side. FALSIFIER: count what was left out against the share."""
    home = home_of(tmp_path)
    recipe(home, 1, "", chronology(MEASURED))
    left = [x for i, x in enumerate(MEASURED) if i not in out]
    check(home, row(), staged(tmp_path, chronology(left)))
    assert bar_findings(home) == []


@pytest.mark.parametrize(
    "own",
    [
        entries(20, first=500),
        entries(5, first=500),
        entries(3, first=500),
        entries(1, first=500),
        [*MEASURED[:3], *entries(6, first=500)],
    ],
)
def test_a_freehand_rewrite_is_refused_however_short_it_is(tmp_path, own) -> None:
    """The 2026-12-21 failure. FALSIFIER: hold what is new to a share of the run's paragraphs, not of the shorter file's:
    the five entries written by hand then pass. Let none of the run's own entries be left: the one and the three pass."""
    home = home_of(tmp_path)
    recipe(home, 1, "", chronology(MEASURED))
    check(home, row(), staged(tmp_path, chronology(own)))
    assert [f["code"] for f in bar_findings(home)] == ["chronology_not_the_measured"]


MONTHS = [f"March 2024: Invented Clinic visit {n} follow-up" for n in range(40)]


@pytest.mark.parametrize(
    ("made", "now"),
    [
        (entries(1), [x.replace("follow-up", "Follow up") for x in entries(1)]),
        (entries(2), [x.replace("follow-up", "Follow up") for x in entries(2)]),
        (entries(3), [*(x.replace("follow-up", "Follow up") for x in entries(3)[:2]), entries(3)[2]]),
        ([*MONTHS, "Date of birth 03/04/1980"], [*MONTHS, "Date of birth 03/05/1980"]),
    ],
)
def test_entries_corrected_in_place_are_not_new_however_few_there_are(tmp_path, made, now) -> None:
    """FALSIFIER: count every changed paragraph as new, or hold the dated ones to a half."""
    home = home_of(tmp_path)
    recipe(home, 1, "", chronology(made))
    check(home, row(), staged(tmp_path, chronology(now)))
    assert bar_findings(home) == []


@pytest.mark.parametrize("kept", [20, 90, 120])
def test_a_part_of_a_measured_run_without_its_later_sections_is_still_the_runs(tmp_path, kept) -> None:
    """FALSIFIER: ask that it keep half of the run's file."""
    made = entries(200)
    home = home_of(tmp_path)
    recipe(home, 1, "", chronology(made))
    part = docs.docx("".join(docs.para(docs.run(x)) for x in ["Treatment Timeline", *made[:kept]]))
    check(home, row(), staged(tmp_path, part))
    assert bar_findings(home) == []


def test_a_chronology_mostly_rewritten_is_not_the_measured_one(tmp_path) -> None:
    home = home_of(tmp_path)
    recipe(home, 1, "", chronology(MEASURED))
    check(home, row(), staged(tmp_path, chronology([*MEASURED, *entries(8, first=500)])))
    assert [f["code"] for f in bar_findings(home)] == ["chronology_not_the_measured"]


def test_a_short_form_chronology_on_a_drafting_row_is_held_to_the_bar_too(tmp_path) -> None:
    """A variation the fix was not built from: the row names no chronology; the file's own shape does."""
    home = home_of(tmp_path)
    check(home, row("drafting"), staged(tmp_path, chronology(entries(9, first=70))))
    assert [f["code"] for f in bar_findings(home)] == ["chronology_not_measured"]


def test_a_letter_on_a_drafting_row_checks_as_before(tmp_path) -> None:
    home = home_of(tmp_path)
    letter = docs.docx("".join(docs.para(docs.run(x)) for x in ("Dear Counsel:", "Invented demand text.")))
    check(home, row("drafting"), staged(tmp_path, letter))
    assert bar_findings(home) == []


def test_a_chronology_row_ended_with_no_file_is_smds_and_an_answer_is_not(tmp_path) -> None:
    home = home_of(tmp_path)
    recipe(home, 1, "failed:stalled")
    recipe(home, 2, "failed:stalled")
    check(home, row(), {"form": "new_document", "files": [], "message": "It could not be finished."})
    assert [(f["code"], f["fixable"]) for f in bar_findings(home)] == [("chronology_not_measured", False)]
    check(home, row(), {"form": "answer", "message": "The chronology covers the March records."})
    assert bar_findings(home) == []


def test_a_small_revision_of_a_delivered_chronology_is_exempt_and_a_rewrite_is_not(tmp_path) -> None:
    home = home_of(tmp_path)
    live = chronology(MEASURED)
    (home / "inputs" / "delivered").mkdir(parents=True)
    (home / "inputs" / "delivered" / "Medical Chronology.docx").write_bytes(live)
    r = row(delivered=[{"file_id": "live-0812", "name": "Medical Chronology.docx"}])

    def revised(lines: list[str]) -> dict[str, Any]:
        path = tmp_path / "work" / "revised.docx"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(chronology(lines))
        return {"form": "revision", "files": [{"path": str(path), "file_id": "live-0812"}],
                "message": "Revised Medical Chronology.docx."}  # fmt: skip

    check(home, r, revised([*MEASURED[:2], MEASURED[2] + " Added: physical therapy.", *MEASURED[3:]]))
    assert bar_findings(home) == []
    check(home, r, revised(MEASURED[12:]))  # eight of twenty kept, and nothing new
    assert bar_findings(home) == []
    check(home, r, revised(entries(20, first=300)))
    assert [f["code"] for f in bar_findings(home)] == ["chronology_not_measured"]


def test_in_a_rehearsal_it_is_a_note(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv(rehearse_seat.ENV, "1")
    home = home_of(tmp_path)
    check(home, row(), staged(tmp_path, chronology(entries(9, first=80))))
    doc = json.loads((home / result_check.CHECK_JSON).read_text())
    assert bar_findings(home) == [] and "chronology_not_measured" in {n["code"] for n in doc["notes"]}


def test_a_replay_skips_it(tmp_path) -> None:
    home = home_of(tmp_path)
    got = check(home, row(), staged(tmp_path, chronology(entries(9, first=90))), replay=True)
    assert bar_findings(home) == [] and "chronology_bar" in got.skipped


def test_the_page_debit_is_the_recipes_reading_when_the_lead_read_little(tmp_path) -> None:
    """Before 2026-12-21 a lead that only checked the recipe's output was refused chronology_no_file_read_whole."""
    home = home_of(tmp_path)
    record = {"covered": {"covered": ["f-11", "f-12"], "uncovered": ["f-13"], "pulled": 3},
              "read": [{"file_id": "f-11", "pages": [1, 2, 3]}, {"file_id": "f-12", "pages": [1]}]}  # fmt: skip
    recipe(home, 1, "", chronology(MEASURED), record=record)
    recipe(home, 2, "failed:deadline", record={"covered": {"covered": ["f-99"]}})  # an unfinished run debits nothing
    assert row_home.chronology_now(home) == {
        "covered": {"covered": ["f-11", "f-12"], "uncovered": ["f-13"], "pulled": 3},
        "read": [{"file_id": "f-11", "pages": [1, 2, 3]}, {"file_id": "f-12", "pages": [1]}],
    }


LETTER = docs.docx("".join(docs.para(docs.run(x)) for x in ("Dear Counsel:", "Enclosed is the invented chronology.")))


def test_a_cover_letter_beside_a_measured_chronology_is_left_to_the_ordinary_checks(tmp_path) -> None:
    home = home_of(tmp_path)
    recipe(home, 1, "", chronology(MEASURED))
    check(home, row(), staged(tmp_path, chronology(MEASURED), LETTER))
    assert bar_findings(home) == []


def lines(*said: str) -> bytes:
    return docs.docx("".join(docs.para(docs.run(x)) for x in said))


SIXTY = entries(60)
EXTRACT = lines("Emergency visits", "Taken from the chronology.", *SIXTY[:10])
QUOTES_FIVE = lines("Dear Pat", "Key visits:", *SIXTY[:5], "Thank you.")
QUOTES_TWO = lines("Dear Pat", *SIXTY[:2], "Thank you.", "Ask us anything.", "Bye.")


@pytest.mark.parametrize("beside", [EXTRACT, QUOTES_FIVE, QUOTES_TWO])
@pytest.mark.parametrize("first", [True, False])
def test_a_part_of_the_run_beside_the_whole_of_it_is_the_checkers(tmp_path, beside, first) -> None:
    """An extract with its own title, a letter that quotes entries. FALSIFIER: hold each to a run of its own."""
    home = home_of(tmp_path)
    recipe(home, 1, "", chronology(SIXTY))
    both = (beside, chronology(SIXTY)) if first else (chronology(SIXTY), beside)
    check(home, row(), staged(tmp_path, *both))
    assert bar_findings(home) == []


@pytest.mark.parametrize(
    ("alone", "code"), [(QUOTES_FIVE, "chronology_not_the_measured"), (QUOTES_TWO, "chronology_not_measured")]
)
def test_a_part_with_too_much_of_its_own_is_still_refused_when_nothing_passed(tmp_path, alone, code) -> None:
    home = home_of(tmp_path)
    recipe(home, 1, "", chronology(SIXTY))
    check(home, row(), staged(tmp_path, alone))
    assert [f["code"] for f in bar_findings(home)] == [code]


TIMELINE = "Treatment Timeline"
SECOND = entries(30, first=300)


@pytest.mark.parametrize("head", [TIMELINE, "1. TREATMENT TIMELINE"])
@pytest.mark.parametrize("own", [SECOND, SECOND[:3], [*SIXTY[:20], *SECOND[:20]], [*SIXTY[:4], *SECOND[:3]]])
def test_a_second_chronology_with_a_timeline_of_its_own_is_held_beside_one_that_passed(tmp_path, head, own) -> None:
    """Not in the short form, all of it or part of it written by hand. FALSIFIER: hold the short form alone."""
    home = home_of(tmp_path)
    recipe(home, 1, "", chronology(SIXTY))
    check(home, row(), staged(tmp_path, chronology(SIXTY), lines("Bo Invented", head, *own)))
    assert [(f["code"], f["file"]) for f in bar_findings(home)] == [
        ("chronology_not_measured", "Medical Chronology 1.docx")
    ]


@pytest.mark.parametrize("plain", [True, False])
def test_a_joint_matter_where_each_clients_run_file_is_handed_back_passes(tmp_path, plain) -> None:
    """In either order of the runs, the second one in the short form or with its later sections gone."""
    home = home_of(tmp_path)
    recipe(home, 1, "", chronology(SECOND))
    recipe(home, 2, "", chronology(SIXTY))
    second = lines(TIMELINE, *SECOND) if plain else chronology(SECOND)
    check(home, row(), staged(tmp_path, chronology(SIXTY), second))
    assert bar_findings(home) == []


def test_a_second_chronology_in_the_short_form_is_held_whatever_passed_beside_it(tmp_path) -> None:
    home = home_of(tmp_path)
    recipe(home, 1, "", chronology(SIXTY))
    check(home, row(), staged(tmp_path, chronology(SIXTY), chronology([*SIXTY[:20], *entries(20, first=300)])))
    assert [(f["code"], f["file"]) for f in bar_findings(home)] == [
        ("chronology_not_measured", "Medical Chronology 1.docx")
    ]


def test_a_chronology_row_with_no_measured_chronology_in_its_files_is_refused(tmp_path) -> None:
    """A letter alone, or the chronology sent as a PDF: the row's work delivers no measured chronology."""
    home = home_of(tmp_path)
    recipe(home, 1, "", chronology(MEASURED))
    check(home, row(), staged(tmp_path, LETTER))
    assert [f["code"] for f in bar_findings(home)] == ["chronology_not_measured"]
    pdf = tmp_path / "work" / "Medical Chronology.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%invented\n")
    check(
        home, row(), {"form": "new_document", "files": [{"path": str(pdf)}], "message": "Filed Medical Chronology.pdf."}
    )
    assert [f["code"] for f in bar_findings(home)] == ["chronology_not_measured"]


def test_a_chronology_written_into_the_reply_is_refused_and_a_question_back_is_not(tmp_path) -> None:
    home = home_of(tmp_path)
    reply = "Here it is.\n\nTreatment Timeline\n" + "\n".join(entries(5)) + "\n\nMedical Summary\nInvented summary."
    check(home, row(), {"form": "answer", "message": reply})
    assert [f["code"] for f in bar_findings(home)] == ["chronology_not_measured"]
    check(
        home, row(), {"form": "answer", "message": "Which client is the chronology for, Ana Invented or Bo Invented?"}
    )
    assert bar_findings(home) == []


# -- the bar as a program, asked by a save that is not result_check's ----------------------------------------------------


def program(home: Path, r: dict[str, Any], result: dict[str, Any], monkeypatch, capsys, base: str = "") -> Any:
    """(its exit, the lines it printed)."""
    files = [{"path": f["path"], "name": f["name"], "file_id": "f-1" if base else "", "base": base,
              "task": f.get("task", "")} for f in result["files"]]  # fmt: skip
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"row": r, "result": result, "files": files})))
    capsys.readouterr()
    return result_bar.main([str(home)]), capsys.readouterr().out.splitlines()


def test_the_program_passes_a_measured_run_with_its_debit_and_other_work_with_none(
    tmp_path, monkeypatch, capsys
) -> None:
    home, debit = home_of(tmp_path), {"covered": {"covered": ["f"], "uncovered": []}, "read": []}
    recipe(home, 1, "", chronology(MEASURED))
    monkeypatch.setattr(row_home, "chronology_now", lambda _home: debit)
    result = staged(tmp_path, chronology(MEASURED))
    assert program(home, row(), result, monkeypatch, capsys) == (0, [json.dumps({"chronology": debit})])
    answer = {"form": "answer", "files": [], "message": "Yes."}
    assert program(home, row(), answer, monkeypatch, capsys) == (0, ["{}"])
    assert program(home, row("drafting"), answer, monkeypatch, capsys) == (0, ["{}"])
    monkeypatch.setattr(row_home, "chronology_now", lambda _home: "chronology_unread")
    code, (line,) = program(home, row(), result, monkeypatch, capsys)
    assert code == 3 and "chronology_unread" in line


@pytest.mark.parametrize(("ending", "code"), [("failed:deadline", 1), ("failed:step_in:help_measure_void", 3)])
def test_the_program_says_who_puts_an_unmeasured_one_right(tmp_path, monkeypatch, capsys, ending, code) -> None:
    home = home_of(tmp_path)
    recipe(home, 1, ending)
    got, (line,) = program(home, row(), staged(tmp_path, chronology(MEASURED)), monkeypatch, capsys)
    assert got == code and line.startswith("WRONG: not saved, chronology_not_measured Medical Chronology 0.docx: ")


def test_the_program_reads_the_clients_copy_of_a_small_correction(tmp_path, monkeypatch, capsys) -> None:
    home, base = home_of(tmp_path), tmp_path / "theirs.docx"
    base.write_bytes(chronology(MEASURED))
    monkeypatch.setattr(row_home, "chronology_now", lambda _home: {})
    result = staged(tmp_path, chronology([MEASURED[0].replace("/2024", "/2023"), *MEASURED[1:]]), form="revision")
    assert program(home, row(), result, monkeypatch, capsys, str(base))[0] == 0
    assert program(home, row(), result, monkeypatch, capsys)[0] == 1


def test_a_program_that_breaks_prints_no_judgment(tmp_path, monkeypatch, capsys) -> None:
    result = {
        "form": "new_document",
        "message": "",
        "files": [{"path": str(tmp_path / "gone.docx"), "name": "gone.docx"}],
    }
    with pytest.raises(FileNotFoundError):
        program(home_of(tmp_path), row(), result, monkeypatch, capsys)
    assert capsys.readouterr().out == ""


# -- a chronology among several tasks ------------------------------------------------------------------------------------


@pytest.mark.parametrize("order", [("memo", "chron"), ("chron", "memo")])
def test_each_file_is_held_to_its_own_task_whatever_opened_the_request(tmp_path, monkeypatch, capsys, order) -> None:
    """FALSIFIER: go by the row's one kind: a memo handed back alone is refused, or a chronology that joined a memo's
    request goes out with no debit. Or go by the task it names, and one named for the memo is never measured."""
    home, debit = home_of(tmp_path), {"covered": {"covered": ["f"], "uncovered": []}, "read": []}
    monkeypatch.setattr(row_home, "chronology_now", lambda _home: debit)
    work_kinds = {"memo": "drafting", "chron": "medchron"}
    r = row(work_kinds[order[0]])
    r["tasks"] = [{"id": t, "work_kind": work_kinds[t], "matter_id": MATTER, "envelope": {}} for t in order]
    measured, letter = chronology(MEASURED), LETTER

    def asked(*files: tuple[str, bytes]) -> tuple[int, str]:
        result = staged(tmp_path, *(data for _task, data in files))
        for f, (task, _data) in zip(result["files"], files, strict=True):
            f["task"] = task
        code, out = program(home, r, result, monkeypatch, capsys)
        return code, " ".join(out)

    recipe(home, 1, "failed:deadline")
    assert asked(("memo", letter)) == (0, "{}")  # the memo alone: the seat tells of the chronology not made
    assert asked(("memo", letter), ("chron", letter))[0] == 1  # a letter is no chronology
    assert asked(("chron", chronology(entries(12, first=60))), ("memo", letter))[0] == 1  # nor one made by hand
    recipe(home, 2, "", measured)
    assert asked(("memo", letter), ("chron", measured)) == (0, json.dumps({"chronology": debit}))
    assert asked(("memo", measured)) == (
        0,
        json.dumps({"chronology": debit}),
    )  # its pages count, whoever it is named for
    assert asked(("memo", chronology(entries(12, first=60))))[0] == 1  # and it is held to the run all the same


@pytest.mark.parametrize("beside", [[], ["drafting"]])
@pytest.mark.parametrize("named", ["", "another"])
def test_a_file_that_names_no_task_is_held_and_debited_as_the_chronologys(
    tmp_path, monkeypatch, capsys, beside, named
) -> None:
    """The seat gives every row a task with an id, and SMD's own hand finish names none on its file. FALSIFIER: look the
    file's task up and it breaks; pass over one not found and a letter ends a chronology's request, unmeasured."""
    home, debit = home_of(tmp_path), {"covered": {"covered": ["f"], "uncovered": []}, "read": []}
    monkeypatch.setattr(row_home, "chronology_now", lambda _home: debit)

    def asked(work_kinds: list[str], data: bytes) -> tuple[int, str]:
        r = row(work_kinds[0])
        r["tasks"] = [
            {"id": f"t-{n}", "work_kind": x, "matter_id": MATTER, "envelope": {}} for n, x in enumerate(work_kinds)
        ]
        result = staged(tmp_path, data)
        result["files"][0]["task"] = named
        code, out = program(home, r, result, monkeypatch, capsys)
        return code, " ".join(out)

    recipe(home, 1, "failed:deadline")
    assert asked(["medchron", *beside], LETTER)[0] == 1
    assert asked(["drafting", *beside], LETTER) == (0, "{}")
    recipe(home, 2, "", chronology(MEASURED))
    assert asked(["medchron", *beside], chronology(MEASURED)) == (0, json.dumps({"chronology": debit}))


def test_a_small_correction_that_names_no_task_is_debited_too(tmp_path, monkeypatch, capsys) -> None:
    home, base, debit = home_of(tmp_path), tmp_path / "theirs.docx", {"covered": {}, "read": []}
    base.write_bytes(chronology(MEASURED))
    monkeypatch.setattr(row_home, "chronology_now", lambda _home: debit)
    result = staged(tmp_path, chronology([MEASURED[0].replace("/2024", "/2023"), *MEASURED[1:]]), form="revision")
    r = {**row(), "tasks": [{"id": "t-1", "work_kind": "medchron", "matter_id": MATTER, "envelope": {}}]}
    assert program(home, r, result, monkeypatch, capsys, str(base)) == (0, [json.dumps({"chronology": debit})])


# -- what the bar loads --------------------------------------------------------------------------------------------------

OLD_ROUTE = ("result_check", "handed_task", "seat_job")


def loaded(code: str, *args: str, stdin: str = "") -> tuple[str, set[str]]:
    """What the code prints in a process of its own, and the modules of ours it has loaded by its end."""
    tell = "print('LOADED', *(m.rpartition('.support.')[2] for m in sys.modules if m.startswith('document_deliverables.support.')))"
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
    run = subprocess.run(  # noqa: S603 - this python, on code written in the tests below
        [sys.executable, "-c", f"import sys\n{code}\n{tell}", *args],
        input=stdin, capture_output=True, text=True, check=True, env=env, timeout=120,
    )  # fmt: skip
    said, _, modules = run.stdout.rpartition("LOADED ")
    return said, set(modules.split())


def test_the_bar_judges_and_debits_a_chronology_with_none_of_the_older_route(tmp_path) -> None:
    """Loaded, and then run as the save runs it. FALSIFIER: import one of these at the top of the module, or inside what
    it calls, and taking the older route away would stop every chronology."""
    home = home_of(tmp_path)
    record = {"covered": {"covered": ["f-11"], "uncovered": []}, "read": [{"file_id": "f-11", "pages": [1]}]}
    recipe(home, 1, "", chronology(MEASURED), record=record)
    files = [{**f, "name": Path(f["path"]).name, "file_id": "", "base": ""}
             for f in staged(tmp_path, chronology(MEASURED))["files"]]  # fmt: skip
    asked = json.dumps(
        {"row": row(), "result": {"form": "new_document", "message": "", "files": files}, "files": files}
    )
    _, on_import = loaded("import document_deliverables.support.result_bar")
    said, on_run = loaded(
        "from document_deliverables.support import result_bar as b\nassert b.main() == 0", str(home), stdin=asked
    )
    assert json.loads(said)["chronology"]["covered"]["covered"] == ["f-11"]
    assert "result_bar" in on_import <= on_run
    assert sorted(on_run & set(OLD_ROUTE)) == []


@pytest.mark.parametrize(
    ("module", "never"),
    [
        ("sitting_work_kinds", {"handover_from_worker", "result_check"}),
        ("row_tools", {"row_library", "row_files", "thread_lines"}),
    ],
)
def test_a_live_runs_module_loads_an_older_tool_only_when_it_is_used(module: str, never: set[str]) -> None:
    _, on_import = loaded(f"import document_deliverables.support.{module}")
    assert module in on_import and sorted(on_import & never) == []
