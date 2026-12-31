"""The fictional matter FX-0412 through the whole medical chronology kind, held to its answer key (key.json).

Asserted from the key: pages read, visits found and none invented, the other patient's visit never in the
chronology, whose each page is, the value checks, the billing, and the update (only the new file read and
debited, the firm's own edits kept byte for byte, the new rows in order). The key's entries and merges were
the retired gist method's reading and are not asserted: the one method cuts visits by code (visit_steps.py).
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from packs.law_ca.chronology import table, values
from packs.law_ca.tests import chron_support as s
from document_deliverables.runs.api import Done

NEW = s.KEY["new"]
UPDATE = s.KEY["update"]


def _new(tmp_path: Path, **over: object) -> s.Ctx:
    ctx = s.Ctx(tmp_path, "new", **over)
    step, outcome = s.run(ctx)
    assert (step, isinstance(outcome, Done)) == ("file", True), outcome
    return ctx


def _text(data: bytes) -> str:
    return table.text_of(zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode())


def _rows(ctx: s.Ctx) -> list[list[str]]:
    return s.docx_rows(s.filed(ctx, s.CHRONOLOGY))


def test_pages_read_are_every_page_the_left_out_one_included(tmp_path: Path) -> None:
    ctx = _new(tmp_path)
    assert ctx.results["file"]["pages_read"] == NEW["pages_read"] == ctx.results["pages"]["pages"]


#: The visit the text layer misdates: the one method dates it as the labeller reads the text (04/16), and the
#: image check marks it (test_value_check_2); the key's true date is the image's.
MISPRINT = ("2025-04-15", "2025-04-16")


def test_every_visit_is_found_once_and_none_is_invented(tmp_path: Path) -> None:
    rows = [r for r in _rows(_new(tmp_path)) if values.date_of(r[0])]
    found = [(values.date_of(r[0]), s.provider_code(r[1])) for r in rows]
    want = [(MISPRINT[1] if v["date"] == MISPRINT[0] else v["date"], v["provider"]) for v in NEW["visits"]]
    assert found == want


def test_the_other_patients_visit_never_reaches_the_chronology(tmp_path: Path) -> None:
    ctx = _new(tmp_path)
    lionel = next(g for g in NEW["must_not_appear"] if "Lionel" in g["why"])
    assert all(values.date_of(r[0]) != lionel["date"] for r in _rows(ctx)), lionel["why"]
    assert all(["Saguaro_Valley_Ortho_Notes.pdf", 4] not in v["pages"] for v in ctx.results["visits"]["visits"])
    assert "Lionel" not in _text(s.filed(ctx, "Medical Chronology - Review Notes.docx"))


def test_whose_each_page_is(tmp_path: Path) -> None:
    ctx = _new(tmp_path)
    verdicts = ctx.results["whose"]["verdicts"]
    left = ctx.results["whose"]["left_out"]
    want = NEW["whose"]["left_out"][0]
    assert [(x["file"], x["page"], x["code"]) for x in left] == [(want["file"], want["page"], want["code"])]
    assert left[0]["birth_date"] == want["printed_birth_date"]
    heir = NEW["whose"]["inherits"][0]
    assert verdicts[f"{heir['file']}#{heir['page']}"] == {"verdict": "client", "patient": None, "birth_date": None} | {
        "inherited": True
    }
    client = {k for k, v in verdicts.items() if v["verdict"] == "client"}
    assert client == {f"{c['file']}#{p}" for c in NEW["whose"]["client_pages"] for p in c["pages"]}
    notes = _text(s.filed(ctx, "Medical Chronology - Review Notes.docx"))
    assert "Saguaro_Valley_Ortho_Notes.pdf p. 4 names another patient" in notes


def _check(ctx: s.Ctx, field: str, file: str, page: int) -> dict:
    return next(c for c in ctx.results["cite"]["checks"] if (c["field"], c["file"], c["page"]) == (field, file, page))


def test_value_check_1_written_on_the_text_layer_stands(tmp_path: Path) -> None:
    # The key's case expects no image read. By the lead's decision of 2026-12-07 a visit date is confirmed
    # against the page image on every page (a text layer can misprint), so it gets the one image read.
    case = NEW["value_checks"][0]
    ctx = _new(tmp_path)
    got = _check(ctx, case["field"], case["file"], case["page"])
    assert (got["outcome"], got["value"]) == (case["expect"]["outcome"], case["expect"]["value"])
    assert got["image_reads"] == 1


def test_value_check_2_a_date_written_from_a_text_misprint_is_marked_by_the_image_read(tmp_path: Path) -> None:
    case = NEW["value_checks"][1]  # text layer 04/16, image 04/15; the one method writes the text's date
    ctx = _new(tmp_path)
    got = _check(ctx, case["field"], case["file"], case["page"])
    assert (got["outcome"], got["value"], got["image_reads"]) == ("unconfirmed", case["text_layer"], 1)
    assert [k for k, _ in ctx.calls if k.startswith("images:")] == ["images:0"]  # one batched run, all pages
    row = next(r for r in _rows(ctx) if values.date_of(r[0]) == case["text_layer"])
    assert row[2].endswith(
        "[Not confirmed against Saguaro_Valley_Ortho_Notes.pdf p. 3: check this entry against its page.]"
    )


def test_value_check_4_a_page_with_no_text_layer_gets_a_second_image_read_and_is_listed(tmp_path: Path) -> None:
    case = NEW["value_checks"][3]
    ctx = _new(tmp_path)
    got = _check(ctx, case["field"], case["file"], case["page"])
    expect = case["expect"]
    assert (got["outcome"], got["value"], got["image_reads"]) == (expect["outcome"], expect["value"], 1)
    assert got["from_image"] is expect["listed_as_from_image"]
    row = next(r for r in _rows(ctx) if values.date_of(r[0]) == case["written"])
    assert row[2].endswith("[Read from the page image.]")
    assert "was read from a page with no text layer" in _text(s.filed(ctx, "Medical Chronology - Review Notes.docx"))


def test_billing_lines_and_code_total(tmp_path: Path) -> None:
    ctx = _new(tmp_path)
    lines = ctx.results["cite"]["billing"]
    want = NEW["billing"]
    got = [(b["amount_cents"], b["file"], b["page"], b["unconfirmed"]) for b in lines]
    assert got == [(w["amount_cents"], w["file"], w["page"], False) for w in want["lines"]]
    assert sum(b["amount_cents"] for b in lines) == want["total_cents"]
    assert all((b["file"], b["page"]) not in [(x["file"], x["page"]) for x in want["no_amounts_on"]] for b in lines)
    sheet = _text(s.filed(ctx, "Medical Chronology - Billing Worksheet.docx"))
    assert "Total of the amounts listed: $550.00" in sheet


def test_every_row_cites_real_client_pages_and_the_files_are_filed_once(tmp_path: Path) -> None:
    ctx = _new(tmp_path)
    names = [e["name"] for e in ctx.effects]
    assert len(names) == len(set(names)) and [e["key"] for e in ctx.effects] == [f"file_document:{i}" for i in range(5)]
    notes = next(e for e in ctx.effects if e["name"] == "Medical Chronology - Review Notes.docx")
    assert notes["role"] == "attorney_notes"
    assert all(set(e) == {"key", "target", "name", "sha256", "size", "matter"} for e in ctx.effects if e is not notes)
    first = ctx.results["cite"]["rows"][0]["cells"][3]
    assert first == "Saguaro_Valley_Ortho_Notes.pdf pp. 1-2; Saguaro_Valley_Imaging.pdf pp. 1-2"
    # One exhibit for the provider: its notes (4 pages) then its imaging, so imaging p. 1-2 is p. 5-6 of it.
    assert _rows(ctx)[0][3] == "(Exhibit 1 - p. 1-2, 5-6)"


# -- the update --------------------------------------------------------------------------------------------


def _current() -> bytes:
    """The chronology as it stands on the matter: R2 deleted and R3 corrected by the firm since delivery."""
    rows = {r["id"]: r["cells"] for r in UPDATE["must_stay_byte_identical"]}
    return s.short_form_docx([rows[i] for i in ("R1", "R3", "R4", "R5")])


def _update(tmp_path: Path, current: bytes | None = None) -> s.Ctx:
    ctx = s.Ctx(tmp_path, "update")
    (tmp_path / "delivered" / s.CHRONOLOGY).write_bytes(current or _current())
    (tmp_path / "delivered" / "Exhibit 3 - Palo_Verde_PT_Records.pdf").write_bytes(b"%PDF")
    step, outcome = s.run(ctx)
    assert (step, isinstance(outcome, Done)) == ("file", True), outcome
    return ctx


def test_update_reads_and_debits_only_the_new_file(tmp_path: Path) -> None:
    ctx = _update(tmp_path)
    done = ctx.results["file"]
    assert [f["file"] for f in done["covered"]] == UPDATE["new_files"]
    assert done["pages_read"] == UPDATE["pages_read"] == UPDATE["pages_debited"]


def test_update_keeps_every_current_row_byte_for_byte_and_adds_the_new_rows_in_order(tmp_path: Path) -> None:
    before = _current()
    ctx = _update(tmp_path, before)
    after = s.filed(ctx, s.CHRONOLOGY)
    rows = s.docx_rows(after)
    old = [r["cells"] for r in UPDATE["must_stay_byte_identical"]]
    assert rows[:4] == old
    assert [(values.date_of(r[0]), s.provider_code(r[1])) for r in rows[4:]] == [
        (n["date"], n["provider"]) for n in UPDATE["new_rows"]
    ]
    assert len(rows) == len(UPDATE["expected_order"])
    gone = next(r for r in UPDATE["delivered_rows"] if r["id"] in UPDATE["must_not_reappear"])
    assert gone["cells"] not in rows
    from packs.law_ca.chronology import compose_check as CC

    assert CC.summary_rows(after)[:4] == CC.summary_rows(before)  # the firm's rows, untouched
    filing = next(e for e in ctx.effects if e["name"] == s.CHRONOLOGY)
    assert filing["revises"] == s.CHRONOLOGY


def test_update_numbers_exhibits_on_from_the_delivered_ones(tmp_path: Path) -> None:
    ctx = _update(tmp_path)
    assert [e["name"] for e in ctx.effects if e["name"].startswith("Exhibit")] == [
        "Exhibit 4 - Palo Verde Physical Therapy - 05-20-2025 - 06-10-2025 (Medical Records).pdf"
    ]


def test_a_chronology_changed_while_the_task_ran_is_inserted_into_never_overwritten(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path, "update")
    (tmp_path / "delivered" / s.CHRONOLOGY).write_bytes(_current())
    s.run(ctx, until="exhibits")
    later = [r["cells"] for r in UPDATE["must_stay_byte_identical"]][:2]  # the firm deleted R4 and R5 meanwhile
    (tmp_path / "delivered" / s.CHRONOLOGY).write_bytes(s.short_form_docx(later))
    step, outcome = s.run(ctx)
    assert isinstance(outcome, Done), (step, outcome)
    rows = s.docx_rows(s.filed(ctx, s.CHRONOLOGY))
    assert rows[:2] == later and len(rows) == 4
