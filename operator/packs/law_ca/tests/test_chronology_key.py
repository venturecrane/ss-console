"""The fictional matter FX-0412 through the whole medical chronology kind, held to its answer key (key.json).

Every section of the key is asserted: pages read, visits found and none invented, the entries that reach
the writer, what must not appear, whose each page is, the value checks, the merges, the billing, and the
update (only the new file read and debited, the firm's own edits kept byte for byte, the new rows in order).
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from packs.law_ca.chronology import table, values
from packs.law_ca.tests import chron_support as s
from workrunner.api import Done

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


def test_every_visit_is_found_once_and_none_is_invented(tmp_path: Path) -> None:
    rows = _rows(_new(tmp_path))
    found = [(values.date_of(r[0]), s.provider_code(r[1])) for r in rows]
    assert found == [(v["date"], v["provider"]) for v in NEW["visits"]]


def test_the_key_entries_reach_the_writer_and_the_other_patients_never_does(tmp_path: Path) -> None:
    ctx = _new(tmp_path)
    kept = {e["id"].split(".", 1)[1]: e for e in ctx.results["whose"]["entries"]}
    assert set(kept) == {e["id"] for e in NEW["entries"]}
    for e in NEW["entries"]:
        assert kept[e["id"]]["date"] == e["date"] and kept[e["id"]]["cites"] == e["cites"]
    rows = _rows(ctx)
    for gone in NEW["must_not_appear"]:
        assert all(values.date_of(r[0]) != gone["date"] for r in rows), gone["why"]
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


def test_value_check_2_written_and_image_agree_against_a_text_misprint(tmp_path: Path) -> None:
    case = NEW["value_checks"][1]
    ctx = _new(tmp_path)
    got = _check(ctx, case["field"], case["file"], case["page"])
    assert (got["outcome"], got["value"], got["image_reads"]) == tuple(case["expect"].values())
    assert [k for k, _ in ctx.calls if k.startswith("images:")] == ["images:0"]  # one batched run, all pages
    row = next(r for r in _rows(ctx) if values.date_of(r[0]) == case["written"])
    assert "[Not confirmed" not in row[2]


def test_value_check_3_all_three_differ_marks_the_row_and_still_delivers(tmp_path: Path) -> None:
    case = NEW["value_checks"][2]
    ctx = _new(tmp_path, writer=s.writer("new", dates={case["entry"]: case["written"]}))
    got = _check(ctx, case["field"], case["file"], case["page"])
    assert (got["outcome"], got["value"], got["image_reads"]) == tuple(case["expect"].values())
    row = next(r for r in _rows(ctx) if values.date_of(r[0]) == case["written"])
    assert row[2].endswith(
        "[Not confirmed against Saguaro_Valley_Ortho_Notes.pdf p. 3: check this entry against its page.]"
    )
    assert "04/14/2025" in _text(s.filed(ctx, "Medical Chronology - Review Notes.docx"))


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


def test_merges_one_allowed_one_refused(tmp_path: Path) -> None:
    ctx = _new(tmp_path)
    held = ctx.results["whose"]
    allowed, refused = NEW["merges"]["allowed"][0], NEW["merges"]["refused"][0]
    assert [sorted(g) for g in held["groups"]] == [sorted([f"b0.{allowed['a']}", f"b0.{allowed['b']}"])]
    assert held["refused"] == [{"a": f"b0.{refused['a']}", "b": f"b0.{refused['b']}", "code": refused["code"]}]


def test_billing_lines_and_code_total(tmp_path: Path) -> None:
    ctx = _new(tmp_path)
    lines = ctx.results["cite"]["billing"]
    want = NEW["billing"]
    got = [(b["amount_cents"], b["entry"], b["file"], b["page"], b["unconfirmed"]) for b in lines]
    assert got == [(w["amount_cents"], f"b0.{w['matches_entry']}", w["file"], w["page"], False) for w in want["lines"]]
    assert sum(b["amount_cents"] for b in lines) == want["total_cents"]
    assert all((b["file"], b["page"]) not in [(x["file"], x["page"]) for x in want["no_amounts_on"]] for b in lines)
    sheet = _text(s.filed(ctx, "Medical Chronology - Billing Worksheet.docx"))
    assert "Total of the amounts listed: $550.00" in sheet


def test_every_row_cites_real_client_pages_and_the_files_are_filed_once(tmp_path: Path) -> None:
    ctx = _new(tmp_path)
    names = [e["name"] for e in ctx.effects]
    assert len(names) == len(set(names)) and [e["key"] for e in ctx.effects] == [f"file_document:{i}" for i in range(6)]
    notes = next(e for e in ctx.effects if e["name"] == "Medical Chronology - Review Notes.docx")
    assert notes["role"] == "attorney_notes"
    assert all(set(e) == {"key", "target", "name", "sha256", "size", "matter"} for e in ctx.effects if e is not notes)
    assert [r[3] for r in _rows(ctx)][0] == "Saguaro_Valley_Ortho_Notes.pdf pp. 1-2; Saguaro_Valley_Imaging.pdf pp. 1-2"


# -- the update --------------------------------------------------------------------------------------------


def _current() -> bytes:
    """The chronology as it stands on the matter: R2 deleted and R3 corrected by the firm since delivery."""
    rows = {r["id"]: r["cells"] for r in UPDATE["must_stay_byte_identical"]}
    return s.table_docx([rows[i] for i in ("R1", "R3", "R4", "R5")])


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
    xml_before, xml_after = table.read_xml(before), table.read_xml(after)
    old_rows = table.find(xml_before, s.COLUMNS).data()
    assert table.find(xml_after, s.COLUMNS).data()[:4] == old_rows  # the firm's rows, their bytes untouched
    filing = next(e for e in ctx.effects if e["name"] == s.CHRONOLOGY)
    assert filing["revises"] == s.CHRONOLOGY


def test_update_numbers_exhibits_on_from_the_delivered_ones(tmp_path: Path) -> None:
    ctx = _update(tmp_path)
    assert [e["name"] for e in ctx.effects if e["name"].startswith("Exhibit")] == [
        "Exhibit 4 - Palo_Verde_PT_Records_2.pdf"
    ]


def test_a_chronology_changed_while_the_job_ran_is_inserted_into_never_overwritten(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path, "update")
    (tmp_path / "delivered" / s.CHRONOLOGY).write_bytes(_current())
    s.run(ctx, until="exhibits")
    later = [r["cells"] for r in UPDATE["must_stay_byte_identical"]][:2]  # the firm deleted R4 and R5 meanwhile
    (tmp_path / "delivered" / s.CHRONOLOGY).write_bytes(s.table_docx(later))
    step, outcome = s.run(ctx)
    rows = s.docx_rows(s.filed(ctx, s.CHRONOLOGY))
    assert isinstance(outcome, Done) and rows[:2] == later and len(rows) == 4
