"""The faults the first rehearsal on real papers found, each pinned by a test on a small fictional case.

R1 a paper that is not a set calling for written responses never stops the job;
R2 form sets are read from page images and recognised by their printed title;
R4 a matter with no court filing takes its parties from the record; R5 an ask
naming no set answers every awaiting set; R6 byte-identical copies are one
paper. R3 (emails) and the rest of R2 and R6 are in workrunner_adapters/tests.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from packs.law_ca.discovery import owed, reading
from workrunner_adapters.compare import compare
from workrunner_adapters.model_scripted import ScriptedModel
from workrunner_adapters.rehearse import run_case, same_files

CASES = Path(__file__).resolve().parent / "cases"
TIMEOUT_S = 120.0
NOTICE = (
    " 1  NOTICE OF DEPOSITION OF ROWAN PELL\n 2  "
    + "Please appear and testify under oath at the time set out below. " * 5
) + "\nNOTICE OF DEPOSITION - 1\n"


def _run(case: Path, state: Path, ask: str | None = None) -> dict[str, Any]:
    return run_case(case, state, lambda a, kept: ScriptedModel(case, ask=a, kept=kept), ask=ask, timeout_s=TIMEOUT_S)


def _copy(tmp_path: Path, name: str) -> tuple[Path, dict[str, Any]]:
    case = tmp_path / "case"
    shutil.copytree(CASES / name, case)
    return case, json.loads((case / "key.json").read_text())


def _save(case: Path, key: dict[str, Any]) -> None:
    (case / "key.json").write_text(json.dumps(key))


def test_r1_a_deposition_notice_is_listed_apart_and_stops_only_when_the_ask_names_it(tmp_path: Path) -> None:
    case, key = _copy(tmp_path, "02_one_owed_among_three")
    (case / "files" / "f06" / "pages").mkdir(parents=True)
    (case / "files" / "f06" / "meta.json").write_text(
        json.dumps({"name": "Notice.pdf", "folder": "", "date": "2026-10-09"})
    )
    (case / "files" / "f06" / "pages" / "1.txt").write_text(NOTICE)
    notice = {"file": "f06", "propounded_by": "TESSALY FREIGHT, INC.", "propounded_to": "ROWAN PELL", "set_type": None}
    key["candidates"].append(
        {
            **notice,
            "kind": "deposition_notice",
            "set_number": None,
            "date_served": "2026-10-09",
            "response_on_matter": False,
            "owed": None,
            "not_owed_because": None,
        }
    )
    key["variants"] = [{"ask": "the deposition notice", "outcome": {}, "answers": ["f06"]}]
    _save(case, key)
    observed = _run(case, tmp_path / "a")
    assert observed["outcome"] == {"kind": "read"}
    assert observed["reading"]["other_papers"] == [{"file": "f06", "kind": "deposition_notice"}]
    assert compare(key, observed["outcome"], observed["reading"], None).summary()["failing"] == []
    named = _run(case, tmp_path / "b", ask="the deposition notice")
    assert named["outcome"] == {"kind": "help", "code": "set_type_unknown"}


def test_r2_a_form_set_is_flagged_and_recognised_by_its_printed_title(tmp_path: Path) -> None:
    observed = _run(CASES / "04_form_interrogatories_scan", tmp_path)
    form = observed["reading"]["owed_sets"][0]
    assert form["form_selection_unverified"] is True and {r["checked_by"] for r in form["requests"]} == {"agent"}
    untyped = {"file": "f9", "set_type": "other"}
    title = {1: "FORM INTERROGATORIES - GENERAL, SET ONE " + "word " * 50}
    assert reading._typed(untyped, lambda f: title)["set_type"] == "form_interrogatories"
    assert reading._typed(untyped, lambda f: {1: "word " * 60})["set_type"] == "other"


def test_r4_no_court_filing_takes_the_parties_from_the_record(tmp_path: Path) -> None:
    case, key = _copy(tmp_path, "01_special_interrogatories_22")
    shutil.rmtree(case / "files" / "f01")
    key.update(caption=None, caption_differences=[])
    _save(case, key)
    observed = _run(case, tmp_path / "run")
    assert observed["outcome"] == {"kind": "read"}
    assert observed["reading"]["caption"] is None and observed["reading"]["caption_from_record"] is True
    assert compare(key, observed["outcome"], observed["reading"], None).summary()["failing"] == []


def test_r5_an_ask_naming_no_set_answers_every_awaiting_set(tmp_path: Path) -> None:
    case, key = _copy(tmp_path, "03_two_owed_sets")
    key["outcome"] = {"kind": "read"}
    _save(case, key)
    observed = _run(case, tmp_path / "run")
    assert observed["outcome"] == {"kind": "read"}
    assert [s["file"] for s in observed["reading"]["owed_sets"]] == ["f02", "f03"]
    assert compare(key, observed["outcome"], observed["reading"], None).summary()["failing"] == []
    # which_set only when one thing the ask names fits more than one awaiting set.
    assert owed.select(["f02", "f03"], [], [["f02", "f03"]]).question == "which_set"
    assert owed.select(["f02", "f03"], [], [["f02"], ["f03"]]).files == ("f02", "f03")


def test_r6_a_byte_identical_copy_is_one_paper(tmp_path: Path) -> None:
    case, key = _copy(tmp_path, "01_special_interrogatories_22")
    shutil.copytree(case / "files" / "f02", case / "files" / "f03")
    assert same_files(case)["f03"] == "f02"
    copy = dict(key["candidates"][0], file="f03")
    survey = {"our_client": "Rowan Pell", "parties": [{"name": "Tessaly Freight, Inc.", "role": "defendant"}]}
    survey["files"] = [{"id": "f02", "sha256": "same"}, {"id": "f03", "sha256": "same"}]
    rows = reading._candidates({"candidates": [key["candidates"][0], copy]}, survey, lambda f: {}).rows
    assert [(r["owed"], r.get("duplicate_of")) for r in rows] == [(True, None), (False, "f02")]
    observed = _run(case, tmp_path / "run")
    on_copy = {**key, "owed_sets": [dict(key["owed_sets"][0], file="f03")], "candidates": [copy]}
    assert compare(on_copy, observed["outcome"], observed["reading"], None).summary()["failing"]
    assert compare(on_copy, observed["outcome"], observed["reading"], None, same_files(case)).summary()["failing"] == []
