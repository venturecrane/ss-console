"""The Doorway's ``form_sets`` read filling real forms (document_deliverables/support/form_sets.py over
tasks/drafting/forms/propound.py), in the venv that has the PDF library (the task runner's): the substrate suite
has none, so here these tests skip.

The firm's served sets are synthetic: the firm-style blank of the task runner's own tests (forms_firm_blank)
filled with invented names. They are laid out as the seat's library read lays them out (``write_stocked``), the
matter holds an earlier set to one party, and each line comes back as a filled, gated PDF named for its set and
party, or as a hold whose words name no value of the matter.
"""

from __future__ import annotations

import base64
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("pymupdf")
pytest.importorskip("numpy")
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "runners" / "tasks" / "tests"))

from forms_firm_blank import firm_served, firm_style_blank

from document_deliverables.support import form_sets

PERSON = ("1.1", "2.1", "2.2", "4.1", "12.1", "16.1", "20.1", "4(a)(1)")
COMPANY = ("1.1", "3.1", "4.1", "12.1", "16.1", "20.1", "4(a)(1)")
ATTORNEY = "Robin Q Sample"  # the invented attorney the synthetic sets print ("Robin Q. Sample")
SAM, ACME = "SAM DRIVER", "ACME HAULING, INC."


def _entry(pdf: bytes, kind: str) -> dict[str, Any]:
    desc = {"form": "DISC-001", "revision": "2024-01-01", "case_class": "motor_vehicle", "answering_kind": kind,
            "source_file_id": "m-0"}  # fmt: skip
    return {"data": base64.b64encode(pdf).decode(), "sha256": hashlib.sha256(pdf).hexdigest(),
            "attorney": "robin q sample", "court_form": desc}  # fmt: skip


@pytest.fixture(scope="module")
def folders(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    tmp = tmp_path_factory.mktemp("forms")
    blank = firm_style_blank()
    entries = [_entry(firm_served(PERSON, case_number=f"XX-10{i}", answering=f"PAT DRIVER{i}", blank=blank), "person")
               for i in range(3)]  # fmt: skip
    entries += [_entry(firm_served(COMPANY, case_number=f"XX-20{i}", answering=f"ACME {i} INC", blank=blank), "company")
                for i in range(3)]  # fmt: skip
    stocked = tmp / form_sets.FOLDER
    assert form_sets.write_stocked(stocked, entries) == 6
    matter = tmp / "matter"
    matter.mkdir()
    # The firm's own Set One to the driver, already in the matter's files; a paper that is no form beside it.
    (matter / "Served set.pdf").write_bytes(firm_served(PERSON, answering=SAM, case_number="XX-0042", blank=blank))
    (matter / "notes.txt").write_text("not a PDF")
    return {form_sets.FOLDER: stocked, "matter_files": matter}


def _case(**over: Any) -> dict[str, Any]:
    case = {
        "county": {"value": "EXAMPLE", "verified": True},
        "case_number": {"value": "XX-0042", "verified": True},
        "plaintiff_first": {"value": "ALEX CLIENT", "verified": True},
        "case_class": {"value": "motor_vehicle", "verified": True},
    }
    return {**case, **over}


def _query(**over: Any) -> dict[str, Any]:
    q = {
        "matter": "M-1",
        "lines": [
            {"n": 1, "party": SAM, "answering_kind": "person"},
            {"n": 3, "party": ACME, "answering_kind": "company"},
        ],
        "clients": ["ALEX CLIENT"],
        "case": _case(),
        "caption": {"first_defendant": SAM, "names": 2},
        "admissions_to": [SAM],
    }
    return {**q, **over}


def test_each_line_is_a_filled_set_on_the_firms_copy_numbered_after_the_matters_earlier_set(
    folders: dict[str, Path], tmp_path: Path
) -> None:
    # Ready means a current copy that gives this attorney's block, by the fill's own test (caption.attorney_block).
    assert form_sets.counts(folders[form_sets.FOLDER], "Robin Q  SAMPLE") == {
        "forms": 6, "forms_ready": True, "forms_state": form_sets.READY}  # fmt: skip
    # Current copies, none giving his block: its own state, never "holds none" (second review of #4611).
    other = form_sets.counts(folders[form_sets.FOLDER], "Lee Park")
    assert other["forms_ready"] is False and other["forms_state"] == form_sets.NONE_FOR_ATTORNEY
    # No responsible attorney known: any current copy is ready, and the fill holds on the attorney block.
    assert form_sets.counts(folders[form_sets.FOLDER])["forms_ready"] is True
    nobody = form_sets.serve(_query(), folders, tmp_path / "x", None)["lines"]
    assert {h["hold"] for h in nobody} == {"form_attorney_block_missing"}
    got = form_sets.serve(_query(), folders, tmp_path / "a", ATTORNEY)["lines"]
    sam, acme = got
    assert (sam["n"], sam["name"], sam["set_number"], sam["earlier"]) == (
        1, "Form Interrogatories, Set Two - SAM DRIVER.pdf", 2, 1,
    )  # fmt: skip  # example 5: the matter already holds Set One to the driver
    assert (acme["name"], acme["set_number"], acme["earlier"]) == (
        "Form Interrogatories, Set One - ACME HAULING, INC.pdf",
        1,
        0,
    )
    assert tuple(sam["boxes"]) == PERSON and tuple(acme["boxes"]) == COMPANY  # each kind of party's own pattern
    assert sam["boxes_compact"].startswith("1.1, 2.1-2.2, 4.1") and "4(a)(1)" in sam["boxes_compact"]
    from tasks.drafting.forms import propound
    from tasks.library_setup import filed_records

    assert form_sets.FINGERPRINT == propound.FINGERPRINT_KEY
    for line in got:
        data = Path(line["path"]).read_bytes()
        assert data.startswith(b"%PDF-") and hashlib.sha256(data).hexdigest() == line["sha256"]
        assert len(line[form_sets.FINGERPRINT]) == 64
    # A filing record written as the seat's doorway writes it (filed.json) gives the stock tool each fingerprint.
    record = tmp_path / "filed.json"
    rows = {f"k{n}": {"name": x["name"], "sha256": x["sha256"], "file_id": f"f{n}", "role": "form",
                      "form_fingerprint": x[form_sets.FINGERPRINT]} for n, x in enumerate(got)}  # fmt: skip
    record.write_text(json.dumps(rows))
    assert filed_records.read([record]).fingerprints == {x[form_sets.FINGERPRINT] for x in got}
    # The same inputs give the same bytes on every run (a step run again keeps the same file).
    again = form_sets.serve(_query(), folders, tmp_path / "b", ATTORNEY)["lines"]
    assert [x["sha256"] for x in again] == [x["sha256"] for x in got]


def test_an_unchecked_case_number_or_no_attorney_holds_naming_no_value_of_the_matter(
    folders: dict[str, Path], tmp_path: Path
) -> None:
    unchecked = _query(case=_case(case_number={"value": "XX-0042", "verified": False}))
    holds = form_sets.serve(unchecked, folders, tmp_path / "c", ATTORNEY)["lines"]
    assert [h["hold"] for h in holds] == ["form_caption_unverified"] * 2
    nobody = form_sets.serve(_query(), folders, tmp_path / "d", None)["lines"]
    assert {h["hold"] for h in nobody} == {"form_attorney_block_missing"}
    for h in [*holds, *nobody]:
        assert not any(v in h["why"] for v in ("XX-0042", "SAM", "ACME", "ALEX", "EXAMPLE", "Robin")), h["why"]
        assert "path" not in h
    # A line that names no party is refused before anything is read.
    bad = form_sets.serve(_query(lines=[{"n": 1, "party": " "}]), folders, tmp_path / "e", ATTORNEY)["lines"]
    assert bad == [{"n": 1, "hold": form_sets.BAD_QUERY, "why": "a form line names no party"}]


def test_no_stocked_copy_on_the_current_form_holds_and_counts_say_not_ready(tmp_path: Path) -> None:
    empty = tmp_path / form_sets.FOLDER
    form_sets.write_stocked(empty, [])
    assert form_sets.counts(empty) == {"forms": 0, "forms_ready": False, "forms_state": form_sets.NONE_CURRENT}
    got = form_sets.serve(_query(), {form_sets.FOLDER: empty, "matter_files": tmp_path}, tmp_path / "o", ATTORNEY)
    assert {h["hold"] for h in got["lines"]} == {"form_current_copy_missing"}


def test_a_firm_level_copy_kept_under_no_attorney_makes_the_library_ready_for_the_attorney_it_prints(
    tmp_path: Path,
) -> None:
    """Second review of #4611: readiness keyed on the ledger's attorney missed copies the stock tool keeps at the
    firm level (attorney null), though the fill would use them. One test now: would the copy give the block."""
    blank = firm_style_blank()
    entries = [_entry(firm_served(PERSON, case_number=f"XX-30{i}", blank=blank), "person") for i in range(3)]
    for e in entries:
        e["attorney"] = None
    stocked = tmp_path / form_sets.FOLDER
    form_sets.write_stocked(stocked, entries)
    assert form_sets.counts(stocked, ATTORNEY)["forms_ready"] is True
    assert form_sets.counts(stocked, "Dana Other")["forms_state"] == form_sets.NONE_FOR_ATTORNEY
