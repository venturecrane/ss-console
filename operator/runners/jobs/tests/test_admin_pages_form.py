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
    (run / "map-01.md").write_text("## ENTRIES\n", encoding="utf-8")
    assert FORM.begin(tmp_path, "u1", cfg(ADMIN_OMIT), None) == ADMIN_INCLUDE


def test_window_inputs_on_disk_before_any_map_do_not_decide_the_form(tmp_path: Path) -> None:
    """CI on PR 4314: a replay copies a saved run's chunk files in before it
    maps, and recorded `include` where the serial run recorded the firm's
    setting. Only a written map says the form already began."""
    run = tmp_path / "runs" / "u1"
    run.mkdir(parents=True)
    for name in ("chunk-01.txt", "chunk-01.sha", "chunk-02-1.txt"):
        (run / name).write_text("x", encoding="utf-8")
    assert FORM.begin(tmp_path, "u1", cfg(ADMIN_OMIT), None) == ADMIN_OMIT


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
WINDOW = "=== FILE: ED Record.pdf (fileId f1) ===\n[p.1] text\n=== FILE: Intake.pdf (fileId f2) ===\n[p.1] text\n"
ROWS = [
    {"file": "ED Record.pdf", "page": 1, "class": "consent", "file_id": "f1"},
    {"file": "ED Record.pdf", "page": 2, "class": "registration", "file_id": "f1"},
    {"file": "ED Record.pdf", "page": 3, "class": "registration", "file_id": "f1"},
]


def _saved(d: Path, name: str = "map-01.md") -> list[dict[str, Any]]:
    return json.loads((d / name.replace(".md", ".left_out.json")).read_text(encoding="utf-8"))


def test_the_block_is_taken_off_the_map_and_saved_beside_it_with_each_files_id(tmp_path: Path) -> None:
    written = LO.write_map(tmp_path, "map-01.md", MAP + BLOCK, omit=True, source=WINDOW)
    assert written == MAP
    assert (tmp_path / "map-01.md").read_text(encoding="utf-8") == MAP
    assert _saved(tmp_path) == ROWS
    assert LO.classes_left_out(tmp_path) == ["consent", "registration"]
    # The include form writes the reply as it came and records nothing.
    LO.write_map(tmp_path, "map-01.md", MAP, omit=False)
    assert not (tmp_path / "map-01.left_out.json").exists()


def test_a_name_two_files_share_with_no_id_adds_nothing_and_an_id_marker_resolves_it(tmp_path: Path) -> None:
    window = "=== FILE: scan.pdf (fileId a1) ===\n[p.1] x\n=== FILE: scan.pdf (fileId b2) ===\n[p.1] y\n"
    block = "\n## LEFT-OUT\nconsent | (FILE: scan.pdf, p. 1)\nregistration | (FILE: scan.pdf (b2), p. 1)\n"
    LO.write_map(tmp_path, "map-01.md", MAP + block, omit=True, source=window)
    assert _saved(tmp_path) == [{"file": "scan.pdf", "page": 1, "class": "registration", "file_id": "b2"}]
    # A file the window does not hold adds nothing.
    LO.write_map(tmp_path, "map-02.md", MAP + BLOCK, omit=True, source=window)
    assert _saved(tmp_path, "map-02.md") == []


def test_a_record_whose_map_is_gone_is_not_counted(tmp_path: Path) -> None:
    LO.write_map(tmp_path, "map-02.md", MAP + BLOCK, omit=True, source=WINDOW)
    (tmp_path / "map-02.md").rename(tmp_path / "map-02.md.truncated")
    assert LO.rows_of(tmp_path) == []


NOTHING = MAP.replace(
    "03/04/2025\nExample Hospital | Medical Diagnoses\n\nMedical Diagnoses\n"
    "Acute cervical strain was diagnosed. (FILE: ED Record.pdf, p. 3)",
    "none in this chunk",
)


def test_only_a_map_that_accounts_for_nothing_is_refused() -> None:
    assert "itemizes nothing" in (LO.problem(NOTHING + "\n## LEFT-OUT\nnone in this chunk\n") or "")
    assert "itemizes nothing" in (LO.problem(NOTHING) or "")
    # A map with entries stands with no list, an unreadable list or an unknown class.
    assert LO.problem(MAP) is None
    assert LO.problem(MAP + "\n## LEFT-OUT\nconsent pages 1 to 2\n") is None
    assert LO.problem(MAP + "\n## LEFT-OUT\nmedication_list | (FILE: ED Record.pdf, p. 4)\n") is None
    # A window whose every page was administrative lists them and stands.
    assert LO.problem(NOTHING + BLOCK) is None


def test_an_unreadable_line_records_nothing_and_never_empties_the_map(tmp_path: Path) -> None:
    block = "\n## LEFT-OUT\nconsent pages 1 to 2\nmedication_list | (FILE: ED Record.pdf, p. 4)\n"
    assert LO.write_map(tmp_path, "map-01.md", MAP + block, omit=True, source=WINDOW) == MAP
    assert _saved(tmp_path) == []


def test_a_bulleted_none_and_an_en_dash_range_are_read() -> None:
    rest, rows = LO.split(MAP + "\n## LEFT-OUT\n- none in this chunk\n")
    assert (rest, rows) == (MAP, [])
    _rest, rows = LO.split(MAP + "\n## LEFT-OUT\n- registration | (FILE: ED Record.pdf, p. 2–3)\n")
    assert [r["page"] for r in rows] == [2, 3]
    assert LO.problem(NOTHING + "\n## LEFT-OUT\n- registration | (FILE: ED Record.pdf, p. 2–3)\n") is None


def _composer(tmp_path: Path, omit: bool) -> Any:
    from jobs.stages import compose

    sr = SimpleNamespace(log=lambda _m: None)
    return compose._Composer(sr, tmp_path, {}, "system", 1000, omit=omit)  # type: ignore[arg-type]


def _result(text: str, stop: str = "end_turn") -> llm.Result:
    usage = SimpleNamespace(input_tokens=1, output_tokens=1)
    return llm.Result(text=text, message=None, stop_reason=stop, usage=usage)


def test_the_writer_refuses_only_a_reply_that_accounts_for_nothing(tmp_path: Path) -> None:
    from jobs.stages.compose import Chunk

    comp = _composer(tmp_path, omit=True)
    c = Chunk(1, WINDOW)
    assert comp.handle(c, _result(NOTHING), None) == "empty"
    assert not (tmp_path / "map-01.md").exists()
    assert comp.handle(c, _result(MAP + "\n## LEFT-OUT\nnot a row\n"), None) == "ok"
    assert (tmp_path / "map-01.md").read_text(encoding="utf-8") == MAP
    assert comp.handle(Chunk(2, WINDOW), _result(MAP + BLOCK), None) == "ok"
    assert _saved(tmp_path, "map-02.md") == ROWS  # resolved against the window's own headers
    # The include form never asks for the list.
    (tmp_path / "inc").mkdir()
    inc = _composer(tmp_path / "inc", omit=False)
    assert inc.handle(c, _result(MAP), None) == "ok"
    assert (tmp_path / "inc" / "map-01.md").read_text(encoding="utf-8") == MAP


# ---- the Limitations sentence (Example 6) ---------------------------------------------
def test_the_limitations_sentence_names_only_the_classes_left_out(tmp_path: Path) -> None:
    from jobs.stages.limitations_rules import _admin_left_out_lines

    run = tmp_path / "runs" / "u1"
    run.mkdir(parents=True)
    assert _admin_left_out_lines(tmp_path, "u1") == []
    LO.write_map(run, "map-01.md", MAP + BLOCK, omit=True, source=WINDOW)
    lines = _admin_left_out_lines(tmp_path, "u1")
    assert lines == [
        "",
        wording.ADMIN_LEFT_OUT.format(
            classes=f"{wording.ADMIN_LEFT_OUT_CLASSES['consent']}; {wording.ADMIN_LEFT_OUT_CLASSES['registration']}"
        ),
    ]
    assert "insurance" not in lines[1]
    assert _admin_left_out_lines(tmp_path, None) == lines  # the whole matter reads every unit


# ---- the entry read keeps every omitted finding ------------------------------------------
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


def test_an_omitted_finding_is_never_filtered_by_what_the_map_left_out() -> None:
    """The bug review of PR 4314: an ``omitted`` finding names a clinical fact
    (an allergy printed on an intake form is still stated), so no page list
    the writer kept can discard it. The entry read's parse takes no such list."""
    import inspect

    from jobs.stages import entry_audit

    assert "left_out" not in inspect.signature(ER.parse).parameters
    assert "left_out" not in entry_audit.Ctx.__dataclass_fields__
    finding = {"line": "S1", "class": "omitted", "exhibit": 1, "page": 2, "quote": "Acute cervical strain",
               "action": "add", "replacement": "A penicillin allergy was recorded. (Exhibit 1 - p. 2)",
               "problem": "the allergy on the intake page is not stated"}  # fmt: skip
    text = json.dumps({"lines": {"D": "ok", "P": "ok", "S1": "ok"}, "findings": [finding], "complete": True})
    assert [f.page for f in ER.parse(text, _unit()).findings] == [2]
