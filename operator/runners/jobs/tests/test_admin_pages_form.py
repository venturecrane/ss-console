"""Administrative pages left out of a chronology (``chronology.admin_pages``).

The firm asked (2026-12-02) for consent, registration, insurance, privacy and
release forms, signature pages and similar administrative pages to be left
out of the entries, and every clinical page kept. These tests pin what code
owns around that writer decision: the form a job is written in is recorded
once and kept across a resume; an update follows the delivered chronology's
form from its ledger row; the writer's LEFT-OUT list is a value code reads,
saves and checks; the Limitations sentence names only what was left out; and
the entry read cannot add a left-out page back. Every value is invented.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from jobs import llm, wording
from jobs.medchron import form as FORM, left_out as LO
from jobs.medchron.config import ADMIN_INCLUDE, ADMIN_OMIT
from jobs.medchron.covered import delivery_fields
from jobs.medchron.job import _delivered_forms
from jobs.medchron.update import entry_read as ER

MAP = (
    "## ENTRIES\n03/04/2025\nExample Hospital | Medical Diagnoses\n\nMedical Diagnoses\n"
    "Acute cervical strain was diagnosed. (FILE: ED Record.pdf, p. 3)\n\n"
    "## INDEX\n2025-03-04 | Example Hospital | -- | ED Record.pdf\n\n"
    "## BILLING-DATES\nnone in this chunk\n\n"
    "## CONFLICTS / REFERENCED-BUT-ABSENT\nnone observed\n\n"
    "## FILES-SEEN\n=== FILE: ED Record.pdf (fileId f1, 100 bytes) === | entries: 1\n"
)
BLOCK = "\n## LEFT-OUT\nconsent | (FILE: ED Record.pdf, p. 1)\nregistration | (FILE: ED Record.pdf, p. 2-3)\n"


def cfg(admin: str = ADMIN_INCLUDE) -> Any:
    return SimpleNamespace(admin_pages=admin)


# ---- the form, recorded once ---------------------------------------------------------
def test_a_new_job_records_the_firms_setting_and_keeps_it_after_the_setting_changes(tmp_path: Path) -> None:
    assert FORM.begin(tmp_path, "u1", cfg(ADMIN_OMIT), None) == ADMIN_OMIT
    # The firm turns the setting off mid-job: the resumed job finishes as it began.
    assert FORM.begin(tmp_path, "u1", cfg(ADMIN_INCLUDE), None) == ADMIN_OMIT
    assert FORM.read(tmp_path, "u1") == ADMIN_OMIT


def test_a_job_whose_map_began_before_the_record_finishes_in_the_include_form(tmp_path: Path) -> None:
    run = tmp_path / "runs" / "u1"
    run.mkdir(parents=True)
    (run / "chunk-01.txt").write_text("text", encoding="utf-8")
    assert FORM.begin(tmp_path, "u1", cfg(ADMIN_OMIT), None) == ADMIN_INCLUDE


def test_no_record_reads_as_include(tmp_path: Path) -> None:
    assert FORM.read(tmp_path, "u1") == ADMIN_INCLUDE


# ---- an update follows the delivered chronology (Example 7) -------------------------
def test_an_update_follows_the_form_on_the_delivered_ledger_row(tmp_path: Path) -> None:
    job = SimpleNamespace(update=object(), delivered_forms={"u1": ADMIN_INCLUDE})
    assert FORM.begin(tmp_path, "u1", cfg(ADMIN_OMIT), job) == ADMIN_INCLUDE
    job2 = SimpleNamespace(update=object(), delivered_forms={"u2": ADMIN_OMIT})
    assert FORM.begin(tmp_path, "u2", cfg(ADMIN_INCLUDE), job2) == ADMIN_OMIT
    # A delivered row that records no form is the include form.
    assert FORM.begin(tmp_path, "u3", cfg(ADMIN_OMIT), SimpleNamespace(update=object(), delivered_forms={})) == (
        ADMIN_INCLUDE
    )


def test_the_delivery_record_carries_the_form_and_the_envelope_reads_it_back() -> None:
    outcomes = [
        {"unit": "u1", "outcome": "delivered", "admin_pages": ADMIN_OMIT},
        {"unit": "u2", "outcome": "held", "admin_pages": ADMIN_OMIT},
    ]
    fields = delivery_fields({"folder_id": "f", "files": []}, outcomes)
    assert fields["delivery"]["admin_pages"] == {"u1": ADMIN_OMIT}
    assert _delivered_forms(fields["delivery"]["admin_pages"]) == {"u1": ADMIN_OMIT}
    assert _delivered_forms({"u1": "short", "u2": ADMIN_INCLUDE}) == {"u2": ADMIN_INCLUDE}
    # A delivery with no recorded form writes no key (older rows read as include).
    assert "admin_pages" not in delivery_fields({"files": []}, [{"unit": "u1", "outcome": "delivered"}])["delivery"]


# ---- the LEFT-OUT list ------------------------------------------------------------------
def test_the_block_is_taken_off_the_map_and_saved_beside_it(tmp_path: Path) -> None:
    written = LO.write_map(tmp_path, "map-01.md", MAP + BLOCK, omit=True)
    assert written == MAP
    assert (tmp_path / "map-01.md").read_text(encoding="utf-8") == MAP
    rows = json.loads((tmp_path / "map-01.left_out.json").read_text(encoding="utf-8"))
    assert rows == [
        {"file": "ED Record.pdf", "page": 1, "class": "consent"},
        {"file": "ED Record.pdf", "page": 2, "class": "registration"},
        {"file": "ED Record.pdf", "page": 3, "class": "registration"},
    ]
    assert LO.classes_left_out(tmp_path) == ["consent", "registration"]
    # The include form writes the reply as it came and records nothing.
    LO.write_map(tmp_path, "map-01.md", MAP, omit=False)
    assert not (tmp_path / "map-01.left_out.json").exists()


def test_a_record_whose_map_is_gone_is_not_counted(tmp_path: Path) -> None:
    LO.write_map(tmp_path, "map-02.md", MAP + BLOCK, omit=True)
    (tmp_path / "map-02.md").rename(tmp_path / "map-02.md.truncated")
    assert LO.rows_of(tmp_path) == []


@pytest.mark.parametrize(
    ("reply", "why"),
    [
        (MAP, "no LEFT-OUT block"),
        (MAP + "\n## LEFT-OUT\nmedication_list | (FILE: ED Record.pdf, p. 4)\n", "class is not one of"),
        (MAP + "\n## LEFT-OUT\nconsent pages 1 to 2\n", "is not `<class>"),
        (
            MAP.replace(
                "03/04/2025\nExample Hospital | Medical Diagnoses\n\nMedical Diagnoses\n"
                "Acute cervical strain was diagnosed. (FILE: ED Record.pdf, p. 3)",
                "none in this chunk",
            )
            + "\n## LEFT-OUT\nnone in this chunk\n",
            "itemizes nothing and lists nothing",
        ),
    ],
)
def test_an_omit_form_reply_without_an_account_is_refused(reply: str, why: str) -> None:
    assert why in (LO.problem(reply) or "")


def test_a_window_of_only_admin_pages_lists_them_and_passes() -> None:
    reply = MAP.replace(
        "03/04/2025\nExample Hospital | Medical Diagnoses\n\nMedical Diagnoses\n"
        "Acute cervical strain was diagnosed. (FILE: ED Record.pdf, p. 3)",
        "none in this chunk",
    )
    assert LO.problem(reply + BLOCK) is None
    assert LO.problem(MAP + "\n## LEFT-OUT\nnone in this chunk\n") is None


def _composer(tmp_path: Path, omit: bool) -> Any:
    from jobs.stages import compose

    sr = SimpleNamespace(log=lambda _m: None)
    return compose._Composer(sr, tmp_path, {}, "system", 1000, omit=omit)  # type: ignore[arg-type]


def _result(text: str, stop: str = "end_turn") -> llm.Result:
    usage = SimpleNamespace(input_tokens=1, output_tokens=1)
    return llm.Result(text=text, message=None, stop_reason=stop, usage=usage)


def test_the_writer_refuses_an_omit_form_reply_with_no_list_and_keeps_one_with_it(tmp_path: Path) -> None:
    from jobs.stages.compose import Chunk

    comp = _composer(tmp_path, omit=True)
    c = Chunk(1, "=== FILE: ED Record.pdf (fileId f1, 100 bytes) ===\n[p.1] text")
    assert comp.handle(c, _result(MAP), None) == "empty"
    assert not (tmp_path / "map-01.md").exists()
    assert comp.handle(c, _result(MAP + BLOCK), None) == "ok"
    assert (tmp_path / "map-01.md").read_text(encoding="utf-8") == MAP
    # A reply that ran out is repair's: kept as compose always kept it.
    assert comp.handle(Chunk(2, c.text), _result(MAP, stop="max_tokens"), None) == "ok"
    # The include form never asks for the list.
    inc = _composer(tmp_path / "inc", omit=False)
    (tmp_path / "inc").mkdir()
    assert inc.handle(c, _result(MAP), None) == "ok"
    assert (tmp_path / "inc" / "map-01.md").read_text(encoding="utf-8") == MAP


# ---- the Limitations sentence (Example 6) ---------------------------------------------
def test_the_limitations_sentence_names_only_the_classes_left_out(tmp_path: Path) -> None:
    from jobs.stages.limitations_rules import _admin_left_out_lines

    run = tmp_path / "runs" / "u1"
    run.mkdir(parents=True)
    assert _admin_left_out_lines(tmp_path, "u1") == []
    LO.write_map(run, "map-01.md", MAP + BLOCK, omit=True)
    lines = _admin_left_out_lines(tmp_path, "u1")
    assert lines == [
        "",
        wording.ADMIN_LEFT_OUT.format(
            classes=f"{wording.ADMIN_LEFT_OUT_CLASSES['consent']}; {wording.ADMIN_LEFT_OUT_CLASSES['registration']}"
        ),
    ]
    assert "insurance" not in lines[1]
    assert _admin_left_out_lines(tmp_path, None) == lines  # the whole matter reads every unit


# ---- the entry read cannot add a left-out page back ----------------------------------
E1 = (
    "03/04/2025\nExample Hospital | Medical Diagnoses\n\nMedical Diagnoses\n"
    "Acute cervical strain was diagnosed. (Exhibit 1 - p. 3)"
)


def _unit() -> ER.Unit:
    md = (
        "Alpha Example - Medical Chronology\n\n## Treatment Timeline\n\n## Diagnostic Highlights\n\n"
        "## Medical Chronology\n\n" + E1 + "\n\n## Exhibit List\n"
    )
    return ER.plan(md, {1}, {"Medical Diagnoses"}, lambda _ex: 5)[0]


def _omitted(page: int) -> dict[str, Any]:
    return {"line": "S1", "class": "omitted", "exhibit": 1, "page": page, "quote": "Acute cervical strain",
            "action": "add", "replacement": "The patient signed a consent form. (Exhibit 1 - p. 2)",
            "problem": "the consent is not stated"}  # fmt: skip


def test_an_omitted_finding_on_a_left_out_page_is_discarded() -> None:
    u = _unit()
    text = json.dumps({"lines": {"D": "ok", "P": "ok", "S1": "ok"}, "findings": [_omitted(2), _omitted(4)],
                       "complete": True})  # fmt: skip
    kept = ER.parse(text, u)
    assert [f.page for f in kept.findings] == [2, 4]
    got = ER.parse(text, u, left_out=frozenset({(1, 2)}))
    assert [f.page for f in got.findings] == [4]
    assert got.dropped["left_out"] == 1


def test_left_out_pages_resolve_to_exhibit_pages(tmp_path: Path) -> None:
    run = tmp_path / "runs" / "u1"
    run.mkdir(parents=True)
    LO.write_map(run, "map-01.md", MAP + BLOCK, omit=True)
    out = tmp_path / "out" / "u1"
    out.mkdir(parents=True)
    (tmp_path / "units").mkdir()
    (tmp_path / "units" / "u1.json").write_text(json.dumps([{"id": "f1", "name": "ED Record.pdf"}]), encoding="utf-8")
    page_map = [
        {"exhibit": 1, "total_pages": 9, "files": [{"file": "Other.pdf", "start_page": 1, "pages": 4}]},
        {"exhibit": 1, "total_pages": 9, "files": [{"file": "ED Record.pdf", "id": "f1", "start_page": 5, "pages": 5}]},
    ]
    (out / "page_map.json").write_text(json.dumps(page_map), encoding="utf-8")
    assert LO.exhibit_pages(tmp_path, "u1") == {(1, 5), (1, 6), (1, 7)}
