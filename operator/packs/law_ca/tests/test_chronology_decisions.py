"""Each decision the chronology gives to code, with the input that shows it: without the decision, the test fails."""

from __future__ import annotations

import json
import re
import tomllib
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.chronology import cites, common, exhibits, filing, finish, pages, person, plan, update, whose
from packs.law_ca.tests import chron_support as s
from workrunner.api import Ask, NeedHelp, Retry, WorkDeferred

NAME, BORN = s.KEY["client"]["name"], s.KEY["client"]["birth_date"]


def _synthetic(ctx: s.Ctx, text_pages: int, image_pages: int = 0) -> None:
    """Replace the records with one file of ``text_pages`` text pages and ``image_pages`` image pages."""
    folder = ctx.records / "syn"
    folder.mkdir()
    listed = []
    for n in range(1, text_pages + image_pages + 1):
        has_text = n <= text_pages
        (folder / f"{n}.txt").write_text(f"Patient: {NAME} DOB: 03/17/1984\nDate of service: 01/02/2025\n")
        listed.append(
            {"page": n, "has_text_layer": has_text}
            | {"text": f"syn/{n}.txt" if has_text else None, "image": None if has_text else f"syn/{n}.txt"}
        )
    (ctx.records / "manifest.json").write_text(json.dumps({"files": [{"file": "Big.pdf", "pages": listed}]}))


def _reads(ctx: s.Ctx) -> list[str]:
    """The paid runs that read records past the sort: never one before the allowance allows it."""
    return [k for k, _ in ctx.calls if not k.startswith("sort:")]


def _names_everyone(batch: dict[str, Any]) -> dict[str, Any]:
    return {"pages": [{**p, "patient": NAME, "birth_date": "03/17/1984"} for p in batch["pages"]], "entries": []}


# -- library and pages -------------------------------------------------------------------------------------


def test_no_chronology_example_in_the_library_asks_before_anything_is_paid(tmp_path: Path, monkeypatch: Any) -> None:
    ctx = s.Ctx(tmp_path)
    monkeypatch.setattr(ctx, "read", lambda target, q: {"base": 1, "examples": 0})
    step, outcome = s.run(ctx)
    assert (step, outcome) == ("library", Ask("example_needed")) and ctx.calls == []


def test_over_the_allowance_asks_with_no_dollar_figure_and_reads_nothing(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path, inputs={"pages_left": 5})
    step, outcome = s.run(ctx)
    assert (step, outcome) == ("pages", Ask("over_page_allowance"))
    assert _reads(ctx) == [] and not any(b.startswith(b'{"batch"') for b in ctx.blobs.values())
    assert ctx.saved_value == {"pages": 12, "pages_left": 5, "approved_pages": None}
    text = tomllib.loads((s.KIND / "kind.toml").read_text())["questions"]["over_page_allowance"]["text"]
    assert "$" not in text and not any(ch.isdigit() for ch in text)


@pytest.mark.parametrize(
    ("answer", "stop"),
    [("no", "allowance_declined"), ("yes, but only the orthopedic records", "allowance_answer_unclear")],
)
def test_anything_but_a_plain_yes_goes_to_a_person_and_reads_nothing(tmp_path: Path, answer: str, stop: str) -> None:
    ctx = s.Ctx(tmp_path, inputs={"pages_left": 5, "approved_pages": None}, answers={"over_page_allowance": answer})
    step, outcome = s.run(ctx)
    assert step == "pages" and isinstance(outcome, NeedHelp) and outcome.stop_code == stop and _reads(ctx) == []


@pytest.mark.parametrize(
    ("left", "approved", "asks"), [(0, None, True), (-40, None, True), (-40, 11, True), (-40, 12, False), (5, 7, False)]
)
def test_an_allowance_already_past_asks_unless_smds_approval_covers_the_pages(
    tmp_path: Path, left: int, approved: int | None, asks: bool
) -> None:
    extra = {} if approved is None else {"allowance_approved_pages": approved}
    ctx = s.Ctx(tmp_path, inputs={"pages_left": left, **extra})
    step, outcome = s.run(ctx)
    assert ((step, outcome) == ("pages", Ask("over_page_allowance"))) is asks
    assert (_reads(ctx) == []) is asks


def test_the_file_result_lists_each_exhibit_with_its_pages(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path)
    s.run(ctx)
    assert ctx.results["file"]["exhibits"][0] == {
        "name": "Exhibit 1 - Saguaro_Valley_Ortho_Notes.pdf",
        "file": "Saguaro_Valley_Ortho_Notes.pdf",
        "pages": [1, 2, 3],
    }


def test_a_plain_yes_reads(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path, inputs={"pages_left": 5, "approved_pages": None}, answers={"over_page_allowance": "Yes."})
    assert s.run(ctx)[0] == "file"


def test_batches_hold_about_150_text_pages_or_40_image_pages() -> None:
    text = [pages.Page("a.pdf", n, True, "t", None) for n in range(1, 301)]
    images = [pages.Page("b.pdf", n, False, None, "i") for n in range(1, 81)]
    assert [len(b) for b in plan.batches(text)] == [150, 150]
    assert [len(b) for b in plan.batches(images)] == [40, 40]


def test_each_batch_is_its_own_run_with_its_own_ceiling_and_key(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path, reader=_names_everyone)
    _synthetic(ctx, 160, 2)
    s.run(ctx, until="read")
    assert _reads(ctx) == ["read:0", "read:1"]
    assert [c for k, c in ctx.calls if k.startswith("read:")] == [common.READ_CEILING_MICROS] * 2
    assert ctx.results["pages"]["briefs"] == common.BRIEFS


def test_a_job_keeps_the_brief_version_it_was_planned_with(tmp_path: Path, monkeypatch: Any) -> None:
    briefs = tmp_path / "briefs"
    briefs.mkdir()
    (briefs / "read_v1.txt").write_text("read, version one")
    (briefs / "read_v2.txt").write_text("read, version two")
    (briefs / "sort_v1.txt").write_text("sort, version one")
    monkeypatch.setattr(common, "BRIEF_DIR", briefs)
    monkeypatch.setattr(common, "BRIEFS", "v1")
    ctx = s.Ctx(tmp_path, reader=_names_everyone)
    s.run(ctx, until="pages")
    monkeypatch.setattr(common, "BRIEFS", "v2")  # a release that edits the brief mid-job
    s.run(ctx, until="read")
    assert ctx.briefs["read:0"] == "read, version one"


def test_the_runner_is_asked_to_pause_between_batches(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path, reader=_names_everyone, pause_after=1)
    _synthetic(ctx, 300)
    step, outcome = s.run(ctx)
    assert (step, outcome) == ("read", Retry()) and _reads(ctx) == ["read:0"]


def test_a_usage_limit_is_left_to_the_runner_never_settled_as_a_failure(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path, reader=_names_everyone, raises={"read:1": WorkDeferred("usage_limit")})
    _synthetic(ctx, 300)
    with pytest.raises(WorkDeferred):
        s.run(ctx)


# -- whose ------------------------------------------------------------------------------------------------


TODAY = date(2026, 12, 7)
MARY = whose.client_names({"name": "Mary Ann Smith"})


def _verdict(patient: Any, born: Any, names: Any = None, client_born: str | None = BORN) -> str:
    names = names if names is not None else whose.client_names({"name": NAME})
    return whose.verdict({"patient": patient, "birth_date": born}, names, client_born, TODAY)


def test_whose_by_name_and_birth_date() -> None:
    assert _verdict("Dana Whitcombe", "03/17/1984") == "client"
    assert _verdict("WHITCOMBE, DANA M.", None) == "client"
    assert _verdict("Dana Whitcombe", "03/17/1985") == "other_patient"  # same name, another birth date
    assert _verdict("Lionel Whitcombe", "11/02/1951") == "other_patient"
    assert _verdict(None, "1984-03-17") == "client"
    assert _verdict("Whitcombe", None) == "name_unclear"
    assert _verdict(None, None) == "unnamed"
    assert whose.verdict(None, [], BORN, TODAY) == "not_reported"


@pytest.mark.parametrize(
    ("printed", "born", "want"),
    [
        ("Ann Smith", None, "name_unclear"),  # the client's mother: a shorter name of the same family
        ("Ann Smith", "07/01/1961", "other_patient"),
        ("Smith, Mary A.", None, "client"),
        ("MARY ANN SMITH", None, "client"),
        ("MARY SMITH-JONES", None, "name_unclear"),  # another surname that holds the client's
        ("Molly Smith", "03/04/1990", "client"),  # a nickname beside the client's birth date
        ("Mary Brown", "03/04/1990", "name_unclear"),  # the client's birth date beside another surname
        ("Mary Ann Smith and Tommy Smith", None, "name_unclear"),  # a page naming two people
        ("Tommy Smith", None, "name_unclear"),  # a child's record; the client is the parent and guarantor
        ("Robert Jones", None, "other_patient"),
    ],
)
def test_a_name_is_the_clients_only_with_her_first_and_last_name_or_her_birth_date(
    printed: str, born: str | None, want: str
) -> None:
    assert _verdict(printed, born, MARY, "1990-03-04") == want


def test_another_name_the_matter_records_for_the_client_counts_as_hers() -> None:
    names = whose.client_names({"name": "Mary Ann Smith", "other_names": ["Mary Smith-Jones"]})
    assert _verdict("MARY SMITH-JONES", None, names, "1990-03-04") == "client"


def test_an_unclear_page_is_taken_only_between_two_client_pages() -> None:
    files = [{"file": "F.pdf", "pages": [{"page": n} for n in (1, 2, 3, 4, 5)]}]
    reported = {
        "F.pdf#1": {"patient": "Mary Ann Smith", "birth_date": None},
        "F.pdf#2": {"patient": "Ann Smith", "birth_date": None},
        "F.pdf#3": {"patient": "Mary Ann Smith", "birth_date": None},
        "F.pdf#4": {"patient": "Ann Smith", "birth_date": None},  # one client neighbour only
        "F.pdf#5": {"patient": "Robert Jones", "birth_date": None},
    }
    got = whose.decide(files, reported, {"name": "Mary Ann Smith"}, TODAY)
    assert [got[f"F.pdf#{n}"]["verdict"] for n in range(1, 6)] == [
        "client",
        "client",
        "client",
        "name_unclear",
        "other_patient",
    ]
    assert got["F.pdf#2"]["inherited"] is True


def test_a_childs_record_naming_the_client_only_as_guarantor_is_left_out() -> None:
    files = [{"file": "Peds.pdf", "pages": [{"page": n} for n in (1, 2, 3)]}]
    reported = {f"Peds.pdf#{n}": {"patient": "Tommy Smith", "birth_date": "05/05/2015"} for n in (1, 2, 3)}
    got = whose.decide(files, reported, {"name": "Mary Ann Smith", "birth_date": "1990-03-04"}, TODAY)
    assert {v["verdict"] for v in got.values()} == {"other_patient"}


@pytest.mark.parametrize(
    ("printed", "client_born", "want"),
    [
        ("03/04/38", "1938-03-04", True),  # read with today's pivot this is 2038: never a mismatch for that
        ("3/4/38", "1938-03-04", True),
        ("03/04/39", "1938-03-04", False),
        ("03/04/1938", "1938-03-04", True),
        ("03/04/2038", "1938-03-04", None),  # in the future: a misread, not by itself someone else's
        ("March 4, 1938", "1938-03-04", True),
        ("03/05/1938", "1938-03-04", False),
    ],
)
def test_a_birth_date_with_a_two_digit_year_matches_a_client_born_before_1941(
    printed: str, client_born: str, want: bool | None
) -> None:
    assert person.born_match(printed, client_born, TODAY) is want


def test_a_client_born_in_1938_keeps_her_pages() -> None:
    files = [{"file": "F.pdf", "pages": [{"page": 1}, {"page": 2}]}]
    reported = {k: {"patient": "Edna Marsh", "birth_date": "DOB: 03/04/38"} for k in ("F.pdf#1", "F.pdf#2")}
    got = whose.decide(files, reported, {"name": "Edna Marsh", "birth_date": "1938-03-04"}, TODAY)
    assert {v["verdict"] for v in got.values()} == {"client"}


def test_more_than_half_the_pages_naming_another_patient_stops_rather_than_deliver_a_thin_chronology(
    tmp_path: Path,
) -> None:
    ctx = s.Ctx(tmp_path, inputs={"client_birth_date": "1990-01-01"})  # the matter's record is wrong
    step, outcome = s.run(ctx)
    assert step == "whose" and isinstance(outcome, NeedHelp) and outcome.stop_code == "client_identity_unclear"


def test_an_unnamed_page_in_a_file_that_names_only_the_client_is_hers() -> None:
    files = [{"file": "F.pdf", "pages": [{"page": n} for n in (1, 2, 3, 4)]}]
    reported = {
        "F.pdf#1": {"patient": None, "birth_date": None},  # one neighbour only
        "F.pdf#2": {"patient": NAME, "birth_date": None},
        "F.pdf#3": {"patient": None, "birth_date": None},
        "F.pdf#4": {"patient": "Lionel Whitcombe", "birth_date": None},  # the surname alone: unclear
    }
    got = whose.decide(files, reported, {"name": NAME, "birth_date": BORN}, TODAY)
    # The file names the client and no other patient (page 4 is unclear, not another's): pages 1 and 3 print
    # no name and are the client's.
    assert {k: v["verdict"] for k, v in got.items()} == {
        "F.pdf#1": "client",
        "F.pdf#2": "client",
        "F.pdf#3": "client",
        "F.pdf#4": "name_unclear",
    }


# -- dates and amounts confirmed only against their own kind on the page image ---------------------------


def test_a_visit_date_matching_only_a_date_of_injury_is_not_confirmed() -> None:
    seen = {
        "service_dates": [{"date": "02/20/2025", "label": "Date of service"}],
        "other_dates": [{"date": "01/15/2025", "kind": "injury"}, {"date": "03/04/38", "kind": "birth"}],
    }
    text = {"2025-01-15", "2025-02-20"}
    got = cites.judge_seen("date", "2025-01-15", True, text, seen)
    assert (got["outcome"], got["matched"]) == ("unconfirmed", "injury")
    assert cites.judge_seen("date", "2025-02-20", True, text, seen)["outcome"] == "stands"
    assert cites.judge_seen("date", "2025-03-20", True, text, {"dates": ["03/20/2025"]})["outcome"] == "unconfirmed"


def test_a_row_dated_with_the_pages_birth_date_is_marked_and_the_notes_say_which_date_it_is(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path, writer=s.writer("new", dates={"E4": "1984-03-17"}))
    assert s.run(ctx)[0] == "file"
    check = next(c for c in ctx.results["cite"]["checks"] if c["field"] == "date" and c["written"] == "1984-03-17")
    assert (check["outcome"], check["matched"]) == ("unconfirmed", "birth")
    row = next(r for r in s.docx_rows(s.filed(ctx, s.CHRONOLOGY)) if r[0] == "03/17/1984")
    assert "[Not confirmed against" in row[2]
    notes = s.text_of(s.filed(ctx, "Medical Chronology - Review Notes.docx"))
    assert "the date as written (03/17/1984) is the page's date of birth" in notes


def test_a_billing_amount_is_confirmed_only_against_a_charge_of_its_own_line() -> None:
    seen = {
        "charges": [{"amount": "$385.00", "date": "03/04/2025"}],
        "other_amounts": [{"amount": "$165.00", "kind": "payment"}, {"amount": "$220.00", "kind": "balance"}],
    }
    assert cites.judge_seen("amount", 38500, True, set(), seen, "2025-03-04")["outcome"] == "stands"
    assert cites.judge_seen("amount", 38500, True, set(), seen, "2025-04-15")["outcome"] == "unconfirmed"
    paid = cites.judge_seen("amount", 16500, True, set(), seen, "2025-04-15")
    assert (paid["outcome"], paid["matched"]) == ("unconfirmed", "payment")


def test_a_job_keeps_the_image_brief_of_the_version_it_started_with(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(common, "BRIEFS", "v1")
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    old = s.Ctx(tmp_path / "a")
    s.run(old)
    assert old.briefs["images:0"] == (common.BRIEF_DIR / "image_v1.txt").read_text()
    monkeypatch.setattr(common, "BRIEFS", "v2")
    new = s.Ctx(tmp_path / "b")
    s.run(new)
    assert new.briefs["images:0"] == (common.BRIEF_DIR / "image_v2.txt").read_text()
    assert new.briefs["read:0"] == (common.BRIEF_DIR / "read_v1.txt").read_text()  # unchanged at v2


def test_an_entry_citing_a_left_out_page_never_reaches_the_writer(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path)
    s.run(ctx)
    entries = json.loads(next(b for b in ctx.blobs.values() if b.startswith(b'{"entries"')))
    assert "b0.L1" not in {e["id"] for e in entries["entries"]}
    assert {"entry": "b0.L1", "code": "cites_left_out_page"} == {
        k: v for k, v in ctx.results["whose"]["dropped"][0].items() if k != "pages"
    }


def test_a_merge_across_providers_is_refused() -> None:
    entries = {
        "a": {"date": "2025-01-02", "provider": "Clinic One"},
        "b": {"date": "2025-01-02", "provider": "clinic one."},
        "c": {"date": "2025-01-02", "provider": "Clinic Two"},
    }
    groups, refused = whose._groups(entries, [["a", "b"], ["a", "c"]])
    assert groups == [["a", "b"]] and refused == [{"a": "a", "b": "c", "code": "different_providers"}]


# -- cite -------------------------------------------------------------------------------------------------


def _writer_rows(change: Any) -> Any:
    base = s.writer("new")

    def write(entries: dict[str, Any]) -> dict[str, Any]:
        out = base(entries)
        change(out)
        return out

    return write


@pytest.mark.parametrize(
    ("change", "stop"),
    [
        (lambda out: out["rows"][0].update(entries=[]), "citation_missing"),
        (lambda out: out["rows"][0].update(entries=["b0.E9"]), "citation_impossible"),
        (lambda out: out["rows"][1].update(entries=["b0.E3", "b0.E4"]), "citation_impossible"),  # not one visit
        (lambda out: out["rows"][1].update(entries=["b0.L1"]), "citation_impossible"),  # another patient's
    ],
)
def test_a_missing_or_impossible_citation_holds_and_files_nothing(tmp_path: Path, change: Any, stop: str) -> None:
    ctx = s.Ctx(tmp_path, writer=_writer_rows(change))
    step, outcome = s.run(ctx)
    assert step == "cite" and isinstance(outcome, NeedHelp) and outcome.stop_code == stop and ctx.effects == []


def test_the_source_cell_is_codes_whatever_the_writer_put(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path, writer=_writer_rows(lambda out: out["rows"][1]["cells"].__setitem__(3, "Made_up.pdf p. 99")))
    s.run(ctx)
    assert "Made_up.pdf" not in json.dumps(s.docx_rows(s.filed(ctx, s.CHRONOLOGY)))


def _copies_the_text_layer(case: str) -> Any:
    """A reader that copies a page's text layer as it is, misprint and all (04/16 for the 04/15 visit)."""
    base = s.reader(case)

    def read(batch: dict[str, Any]) -> dict[str, Any]:
        out = base(batch)
        for e in out["entries"]:
            if e["id"] == "E4":
                e["date"] = "2025-04-16"
        return out

    return read


def test_a_text_layer_misprint_the_reader_copied_is_caught_on_the_page_image_and_marked(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path, reader=_copies_the_text_layer("new"))
    assert s.run(ctx)[0] == "file"
    check = next(c for c in ctx.results["cite"]["checks"] if c["field"] == "date" and c["page"] == 3)
    assert (check["outcome"], check["written"], check["image_reads"]) == ("unconfirmed", "2025-04-16", 1)
    row = next(r for r in s.docx_rows(s.filed(ctx, s.CHRONOLOGY)) if r[0] == "04/16/2025")
    assert "[Not confirmed against Saguaro_Valley_Ortho_Notes.pdf p. 3" in row[2]


def test_a_visit_date_an_image_read_could_not_show_is_never_confirmed(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path, images=lambda kept: {"pages": []})  # the run saw nothing on any page
    assert s.run(ctx)[0] == "file"
    dates = [c for c in ctx.results["cite"]["checks"] if c["field"] == "date"]
    assert dates and all(c["outcome"] == "unconfirmed" for c in dates)
    assert all(b["unconfirmed"] for b in ctx.results["cite"]["billing"])


def test_image_reads_go_in_groups_of_about_20_pages_each_under_its_own_ceiling(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path)
    s.run(ctx)
    runs = [(k, c) for k, c in ctx.calls if k.startswith("images:")]
    assert runs == [("images:0", common.IMAGE_CEILING_MICROS)]
    listed = json.loads(next(b for b in ctx.blobs.values() if b.startswith(b'[{"file"') and b"numbers_too" in b))
    assert len(listed) <= finish.IMAGE_GROUP and {(p["file"], p["page"]) for p in listed} >= {
        ("Saguaro_Valley_Ortho_Notes.pdf", 1),
        ("Saguaro_Valley_Billing.pdf", 1),
        ("Palo_Verde_PT_Records.pdf", 4),
    }


def test_a_number_the_page_does_not_show_is_marked_in_the_chronology(tmp_path: Path) -> None:
    def change(out: dict[str, Any]) -> None:
        row = next(r for r in out["rows"] if r["entries"] == ["b0.E3"])
        row["cells"][2] = row["cells"][2].replace("115", "125")
        row["facts"] = [{"value": "125", "file": "Palo_Verde_PT_Records.pdf", "page": 1}]

    ctx = s.Ctx(tmp_path, writer=_writer_rows(change))
    assert s.run(ctx)[0] == "file"
    row = next(r for r in s.docx_rows(s.filed(ctx, s.CHRONOLOGY)) if "125" in r[2])
    assert "[Not confirmed against Palo_Verde_PT_Records.pdf pp. 1-3" in row[2]


def test_a_billing_amount_its_page_does_not_show_is_marked_and_totalled_by_code(tmp_path: Path) -> None:
    base = s.reader("new")

    def read(batch: dict[str, Any]) -> dict[str, Any]:
        out = base(batch)
        out["billing"][0]["amount"] = "$358.00"
        return out

    ctx = s.Ctx(tmp_path, reader=read)
    s.run(ctx)
    sheet = s.text_of(s.filed(ctx, "Medical Chronology - Billing Worksheet.docx"))
    lines = ctx.results["cite"]["billing"]
    assert [b["unconfirmed"] for b in lines] == [True, False]
    assert "$358.00 (not confirmed against its page)" in sheet and "Total of the amounts listed: $523.00" in sheet


# -- check ------------------------------------------------------------------------------------------------


def test_a_check_that_leaves_no_file_is_run_once_more_then_noted_never_silent(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path, check=None)
    assert s.run(ctx)[0] == "file"
    assert [k for k, _ in ctx.calls if k.startswith("check")] == ["check", "check:again"]
    assert ctx.results["check"]["findings"] == [{"row": None, "code": "could_not_read"}]


def test_the_checkers_findings_go_into_the_notes_in_the_kinds_words(tmp_path: Path) -> None:
    ctx = s.Ctx(
        tmp_path, check={"findings": [{"row": 2, "code": "wrong_date", "say": "SECRET WORDS"}, {"code": "odd"}]}
    )
    s.run(ctx)
    found = ctx.results["check"]["findings"]
    assert found == [{"row": 2, "code": "wrong_date"}, {"row": None, "code": "unclassified"}]


# -- exhibits, file, update -------------------------------------------------------------------------------


def test_an_exhibit_over_the_keep_ceiling_is_split_and_a_single_page_over_it_is_named(
    tmp_path: Path, monkeypatch: Any
) -> None:
    ctx = s.Ctx(tmp_path)
    s.run(ctx, until="cite")
    monkeypatch.setattr(exhibits, "MAX_KEPT_BYTES", 200)  # a cut of 3 pages is over; one of 1 or 2 is not
    got = exhibits.make(ctx, "FX-0412", ctx.results["cite"]["rows"], s.load_words(), 1)
    ortho = [x for x in got["exhibits"] if x["file"] == "Saguaro_Valley_Ortho_Notes.pdf"]
    assert [x["pages"] for x in ortho] == [[1], [2, 3]] and ortho[0]["name"].endswith("(part 1).pdf")
    monkeypatch.setattr(exhibits, "MAX_KEPT_BYTES", 10)
    assert exhibits.make(ctx, "FX-0412", ctx.results["cite"]["rows"], s.load_words(), 1)["exhibits"] == []


def test_a_file_is_covered_only_when_every_page_is_in_a_settled_batch() -> None:
    planned = {
        "files": [
            {"file": "A.pdf", "file_id": "1", "pages": [{"page": 1}, {"page": 2}]},
            {"file": "B.pdf", "file_id": "2", "pages": [{"page": 1}]},
        ],
        "batches": [{"pages": [{"file": "A.pdf", "page": 1}, {"file": "A.pdf", "page": 2}]}],
    }
    assert [f["file"] for f in filing._covered(planned, {"batches": [{}]})] == ["A.pdf"]
    assert filing._covered(planned, {"batches": []}) == []  # no batch settled: nothing is covered


def test_an_insertion_that_would_change_a_firms_row_is_refused_and_nothing_filed(
    tmp_path: Path, monkeypatch: Any
) -> None:
    rows = {r["id"]: r["cells"] for r in s.KEY["update"]["must_stay_byte_identical"]}
    ctx = s.Ctx(tmp_path, "update")
    (tmp_path / "delivered" / s.CHRONOLOGY).write_bytes(s.table_docx([rows["R1"], rows["R3"]]))
    real = update._placed
    monkeypatch.setattr(update, "_placed", lambda old, new: real(old[1:], new))  # loses the firm's first row
    step, outcome = s.run(ctx)
    assert step == "file" and isinstance(outcome, NeedHelp) and outcome.stop_code == "chronology_rows_changed"
    assert ctx.effects == []


def test_an_update_with_no_new_records_asks_for_them(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path, "update")
    (tmp_path / "covered.json").write_text(json.dumps({"covered": [f["file"] for f in s.manifest("update")["files"]]}))
    assert s.run(ctx) == ("inventory", Ask("no_new_records"))


def test_the_kind_declares_every_question_and_stop_the_code_returns() -> None:
    decl = tomllib.loads((s.KIND / "kind.toml").read_text())
    code = "".join(p.read_text() for p in (s.KIND.parents[1] / "chronology").glob("*.py"))

    asked = set(re.findall(r'Ask\("([a-z_]+)"\)', code))
    stopped = set(re.findall(r'NeedHelp\(\s*"([a-z_]+)"', code)) | {"allowance_declined", "allowance_answer_unclear"}
    stopped |= {"citation_missing", "citation_impossible"}
    assert asked <= set(decl["questions"]) and stopped <= set(decl["stops"])


# -- sort -------------------------------------------------------------------------------------------------


def test_a_file_that_is_not_a_medical_record_is_not_read_or_counted_and_is_listed(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path)
    s.add_files(ctx, letter=True, photo=True)
    assert s.run(ctx)[0] == "file"
    read = {p["file"] for b in ctx.results["pages"]["batches"] for p in b["pages"]}
    assert s.LETTER["file"] not in read and s.PHOTO["file"] not in read
    assert ctx.results["pages"]["pages"] == ctx.results["file"]["pages_read"] == 12  # letter and photo not counted
    aside = ctx.results["pages"]["set_aside"]
    assert aside == [
        {"file": s.LETTER["file"], "file_id": None, "reason": "correspondence"},
        {"file": s.PHOTO["file"], "file_id": None, "reason": "photograph"},
    ]
    notes = s.text_of(s.filed(ctx, "Medical Chronology - Review Notes.docx"))
    assert f"{s.LETTER['file']} was not read: it looks like correspondence" in notes
    assert f"{s.PHOTO['file']} was not read: it looks like a photograph" in notes
    assert s.LETTER["file"] not in [f["file"] for f in ctx.results["file"]["covered"]]


def test_the_sorter_sees_each_files_name_and_first_two_pages_a_picture_where_there_is_no_text(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path)
    s.add_files(ctx, letter=True, photo=True)
    s.run(ctx, until="sort")
    shown = json.loads(next(b for b in ctx.blobs.values() if b.startswith(b'{"files"')))["files"]
    letter = next(f for f in shown if f["file"] == s.LETTER["file"])
    assert [p["page"] for p in letter["first_pages"]] == [1, 2] and "Dear adjuster" in letter["first_pages"][0]["text"]
    photo = next(f for f in shown if f["file"] == s.PHOTO["file"])
    assert photo["first_pages"] == [{"page": 1, "image": "images/00000.txt"}]
    assert ctx.results["inventory"]["todo"][-2]["parent_file_id"] == s.LETTER["parent_file_id"]


@pytest.mark.parametrize("judged", [None, "maybe"], ids=["not_judged", "unknown_word"])
def test_a_file_the_sorter_did_not_judge_is_read_as_a_record(tmp_path: Path, judged: Any) -> None:
    def judge(listed: dict[str, Any]) -> dict[str, Any]:
        out = s.sorter()(listed)
        out["files"] = [
            {**f, "kind": judged} if f["file"] == s.LETTER["file"] else f
            for f in out["files"]
            if judged or f["file"] != s.LETTER["file"]
        ]
        return out

    ctx = s.Ctx(tmp_path, sorter=judge)
    s.add_files(ctx, letter=True)
    s.run(ctx, until="pages")
    read = {p["file"] for b in ctx.results["pages"]["batches"] for p in b["pages"]}
    assert s.LETTER["file"] in read and ctx.results["pages"]["pages"] == 14


def test_an_update_sorts_only_the_files_the_covered_record_lacks(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path, "update")
    (tmp_path / "delivered" / s.CHRONOLOGY).write_bytes(
        s.table_docx([r["cells"] for r in s.KEY["update"]["must_stay_byte_identical"]])
    )
    s.run(ctx, until="sort")
    shown = json.loads(next(b for b in ctx.blobs.values() if b.startswith(b'{"files"')))["files"]
    assert [f["file"] for f in shown] == s.KEY["update"]["new_files"]


# -- files the driver could not open -----------------------------------------------------------------------

VIDEO = {"file": "Intake_interview.mp4", "file_id": "f-901", "why": "not_a_record_format"}
GONE = {"file": "Old_ER_Records.pdf", "file_id": "f-902", "why": "not_held"}
ODD = {"file": "Scan.iso", "file_id": "f-903", "why": "a word code does not know"}


def test_a_file_that_could_not_be_opened_is_listed_never_counted_or_covered(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path)
    s.add_not_read(ctx, VIDEO, GONE, ODD)
    assert s.run(ctx)[0] == "file"
    assert ctx.results["pages"]["pages"] == ctx.results["file"]["pages_read"] == 12
    assert [u["reason"] for u in ctx.results["pages"]["not_read"]] == ["not_a_record_format", "not_held", "unreadable"]
    covered = {f["file"] for f in ctx.results["file"]["covered"]}
    assert covered.isdisjoint({VIDEO["file"], GONE["file"], ODD["file"]})
    notes = s.text_of(s.filed(ctx, "Medical Chronology - Review Notes.docx"))
    assert "Files that could not be opened" in notes
    assert "Intake_interview.mp4 is on the matter in a form that cannot be read as pages" in notes
    assert "Old_ER_Records.pdf is listed on the matter but the practice system no longer holds it" in notes
    assert "Scan.iso could not be opened; it was not read." in notes


@pytest.mark.parametrize("ask", ["Chronology please, including Old_ER_Records.pdf", "Please add the old ER records"])
def test_a_request_naming_a_file_that_could_not_be_opened_asks_before_anything_is_read(
    tmp_path: Path, ask: str
) -> None:
    ctx = s.Ctx(tmp_path, inputs={"ask": ask})
    s.add_not_read(ctx, GONE)
    assert s.run(ctx) == ("inventory", Ask("named_file_not_read")) and ctx.calls == []
    assert ctx.saved_value == {"named_not_read": [GONE["file"]]}


@pytest.mark.parametrize(("answer", "ends"), [("yes", "file"), ("only if you can find it", "inventory")])
def test_after_the_question_only_a_plain_yes_goes_on_without_the_file(tmp_path: Path, answer: str, ends: str) -> None:
    ctx = s.Ctx(tmp_path, inputs={"ask": "include Old_ER_Records.pdf"}, answers={"named_file_not_read": answer})
    s.add_not_read(ctx, GONE)
    step, outcome = s.run(ctx)
    assert step == ends
    if ends == "inventory":
        assert isinstance(outcome, NeedHelp) and outcome.stop_code == "named_file_not_read"


def test_a_request_that_names_no_unread_file_does_not_ask(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path)
    s.add_not_read(ctx, VIDEO)
    assert s.run(ctx)[0] == "file"


# -- the manifest as the seat lays it out -------------------------------------------------------------------


def test_a_page_with_no_text_layer_is_rendered_by_the_seat_on_request(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path)
    s.as_seat_lays_it_out(ctx, tmp_path)
    assert s.run(ctx)[0] == "file"
    asked = {(q["file"], q["page"]) for t, q in ctx.reads if t == "page_image"}
    assert ("Palo_Verde_PT_Records.pdf", 4) in asked  # for the sorter, the read batch, the check and the cite
    check = next(c for c in ctx.results["cite"]["checks"] if c["field"] == "date" and c["page"] == 4)
    assert check["outcome"] == "stands"


def test_a_word_file_is_shown_to_the_sorter_never_paged_or_counted_and_is_listed(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path)
    s.add_word_and_duplicate(ctx)
    assert s.run(ctx)[0] == "file"
    shown = json.loads(next(b for b in ctx.blobs.values() if b.startswith(b'{"files"')))["files"]
    word = next(f for f in shown if f["file"] == "Request_letter.docx")
    assert word["page_count"] == 0 and len(word["first_pages"][0]["text"]) == 2000
    assert ctx.results["pages"]["pages"] == ctx.results["file"]["pages_read"] == 12
    notes = s.text_of(s.filed(ctx, "Medical Chronology - Review Notes.docx"))
    assert "Request_letter.docx is a Word file of correspondence; it was not read." in notes


def test_a_word_file_the_sorter_calls_a_record_is_named_for_the_attorney(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path, sorter=s.sorter({"Request_letter.docx": "medical_record"}))
    s.add_word_and_duplicate(ctx)
    assert s.run(ctx)[0] == "file"
    notes = s.text_of(s.filed(ctx, "Medical Chronology - Review Notes.docx"))
    assert "Request_letter.docx is a Word file that looks like a medical record or bill" in notes


def test_a_duplicate_is_read_once_listed_and_covered_with_its_kept_file(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path)
    s.add_word_and_duplicate(ctx)
    assert s.run(ctx)[0] == "file"
    read = {p["file"] for b in ctx.results["pages"]["batches"] for p in b["pages"]}
    assert "Imaging copy (from email).pdf" not in read
    covered = {f["file_id"] for f in ctx.results["file"]["covered"]}
    assert {"id-Saguaro_Valley_Imaging.pdf", "e-9#1"} <= covered
    notes = s.text_of(s.filed(ctx, "Medical Chronology - Review Notes.docx"))
    assert "Imaging copy (from email).pdf holds the same pages as Saguaro_Valley_Imaging.pdf" in notes


def test_an_email_attachment_is_cited_by_its_own_name_and_carries_its_place_in_the_email(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path)
    data = json.loads((ctx.records / "manifest.json").read_text())
    imaging = next(f for f in data["files"] if f["file"] == "Saguaro_Valley_Imaging.pdf")
    imaging |= {"file_id": "e-7#2", "parent_file_id": "e-7", "page_offset": 3}
    (ctx.records / "manifest.json").write_text(json.dumps(data))
    assert s.run(ctx)[0] == "file"
    row = next(r for r in ctx.results["file"]["read"] if r["file_id"] == "e-7#2")
    assert row == {"file": "Saguaro_Valley_Imaging.pdf", "file_id": "e-7#2", "pages": [1, 2]} | {
        "parent_file_id": "e-7",
        "page_offset": 3,
    }
    assert "Saguaro_Valley_Imaging.pdf pp. 1-2" in s.docx_rows(s.filed(ctx, s.CHRONOLOGY))[0][3]


# -- named files and unnamed pages (review, 2026-12-07) -----------------------------------------------------


@pytest.mark.parametrize(
    ("ask", "file", "named"),
    [
        ("Please add the new records to the chronology", "Records.pdf", False),  # one word: never a name
        ("Please include the bills", "Bills.pdf", False),
        ("Please include Records.pdf", "Records.pdf", True),
        ("the old ER records please", "Old_ER_Records.pdf", True),
        ("the bold er records", "Old_ER_Records.pdf", False),  # not on word boundaries
    ],
)
def test_a_request_names_an_unread_file_only_by_its_full_name_or_a_two_word_name(
    ask: str, file: str, named: bool
) -> None:
    assert pages.named_in(ask, file) is named


def test_a_request_mentioning_records_does_not_stop_on_an_unread_file_called_records(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path, inputs={"ask": "Please add the new records to the chronology"})
    s.add_not_read(ctx, {"file": "Records.pdf", "file_id": "f-1", "why": "pdf_unreadable"})
    assert s.run(ctx)[0] == "file"


def _decide(rows: dict[int, Any]) -> list[str]:
    files = [{"file": "ER.pdf", "pages": [{"page": n} for n in rows]}]
    reported = {f"ER.pdf#{n}": {"patient": p, "birth_date": None} for n, p in rows.items()}
    got = whose.decide(files, reported, {"name": NAME, "birth_date": BORN}, TODAY)
    return [got[f"ER.pdf#{n}"]["verdict"] for n in rows]


def test_continuation_pages_after_the_clients_first_page_are_hers() -> None:
    assert _decide({1: NAME, 2: None, 3: None}) == ["client", "client", "client"]
    assert _decide({1: None, 2: NAME}) == ["client", "client"]  # a cover page before her record


def test_in_a_file_naming_two_patients_an_unnamed_page_follows_the_page_it_continues() -> None:
    other = "Robert Jones"
    assert _decide({1: NAME, 2: None, 3: other, 4: None}) == ["client", "client", "other_patient", "unnamed_page"]
    assert _decide({1: None, 2: NAME, 3: other}) == ["unnamed_page", "client", "other_patient"]


def test_a_file_that_names_nobody_is_the_clients_and_is_listed(tmp_path: Path) -> None:
    assert _decide({1: None, 2: None}) == ["client", "client"]
    ctx = s.Ctx(tmp_path, reader=_no_names_in("Saguaro_Valley_Imaging.pdf"))
    assert s.run(ctx)[0] == "file"
    assert ctx.results["whose"]["unnamed_files"] == ["Saguaro_Valley_Imaging.pdf"]
    notes = s.text_of(s.filed(ctx, "Medical Chronology - Review Notes.docx"))
    assert "Saguaro_Valley_Imaging.pdf prints no patient name on any page" in notes


def _no_names_in(file: str) -> Any:
    base = s.reader("new")

    def read(batch: dict[str, Any]) -> dict[str, Any]:
        out = base(batch)
        out["pages"] = [{**p, "patient": None, "birth_date": None} if p["file"] == file else p for p in out["pages"]]
        return out

    return read


# -- the chronology's own earlier delivery (manifest own_delivery) ----------------------------------------


def _with_own_delivery(ctx: s.Ctx, *names: str) -> None:
    data = json.loads((ctx.records / "manifest.json").read_text())
    data["own_delivery"] = list(names)
    (ctx.records / "manifest.json").write_text(json.dumps(data))


def test_an_update_naming_the_delivered_chronology_runs_without_asking_and_never_lists_it(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path, "update", inputs={"ask": f"Please add the new PT records to {s.CHRONOLOGY}"})
    rows = [r["cells"] for r in s.KEY["update"]["must_stay_byte_identical"]]
    (tmp_path / "delivered" / s.CHRONOLOGY).write_bytes(s.table_docx(rows))
    _with_own_delivery(ctx, s.CHRONOLOGY, "Medical Chronology - Review Notes.docx", "Exhibit 7 - Old.pdf")
    assert s.run(ctx)[0] == "file"
    assert ctx.results["pages"]["pages"] == 2 and ctx.results["pages"]["not_read"] == []
    notes = s.text_of(s.filed(ctx, "Medical Chronology - Review Notes (added records).docx"))
    assert "earlier delivered chronology" not in notes and "Exhibit 7 - Old.pdf" not in notes
    assert [e["name"] for e in ctx.effects if e["name"].startswith("Exhibit")] == [
        "Exhibit 8 - Palo_Verde_PT_Records_2.pdf"
    ]


# -- joint matters, and pages whose name was not reported (re-read, 2026-12-07) ----------------------------

HUSBAND = {"name": "Lionel Whitcombe", "birth_date": "1951-11-02"}


def _joint(pages_of_his: int) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    files = [
        {"file": "Hers.pdf", "pages": [{"page": n} for n in (1, 2, 3)]},
        {"file": "His.pdf", "pages": [{"page": n} for n in range(1, pages_of_his + 1)]},
    ]
    reported = {f"Hers.pdf#{n}": {"patient": NAME, "birth_date": "03/17/1984"} for n in (1, 2, 3)}
    reported |= {
        f"His.pdf#{n}": {"patient": "Lionel Whitcombe", "birth_date": "11/02/1951"} for n in range(1, pages_of_his + 1)
    }
    return files, reported


def test_a_co_clients_pages_are_theirs_and_never_stop_this_clients_job() -> None:
    files, reported = _joint(6)
    reported["His.pdf#2"] = {"patient": None, "birth_date": None}  # his continuation page
    client = {"name": NAME, "birth_date": BORN}
    got = whose.decide(files, reported, client, TODAY, [HUSBAND])
    assert [got[f"His.pdf#{n}"]["verdict"] for n in range(1, 7)] == ["co_client"] * 6
    assert got["His.pdf#1"]["co_client"] == "Lionel Whitcombe"
    assert not whose.mostly_others(got)  # six of his pages to three of hers
    without = whose.decide(files, reported, client, TODAY)
    assert whose.mostly_others(without)  # the stop this replaces: his pages read as another patient's


def test_on_a_joint_matter_the_job_delivers_lists_the_co_client_and_reports_pages_by_verdict(tmp_path: Path) -> None:
    ctx = s.Ctx(tmp_path, inputs={"co_clients": [HUSBAND]})
    assert s.run(ctx)[0] == "file"
    assert ctx.results["whose"]["verdicts"]["Saguaro_Valley_Ortho_Notes.pdf#4"]["verdict"] == "co_client"
    assert ctx.results["whose"]["left_out"] == []
    done = ctx.results["file"]
    assert done["pages_read_by_verdict"] == {"client": 11, "co_client": 1}
    assert done["co_client_pages"] == {"Lionel Whitcombe": [{"file": "Saguaro_Valley_Ortho_Notes.pdf", "pages": [4]}]}
    notes = s.text_of(s.filed(ctx, "Medical Chronology - Review Notes.docx"))
    assert "1 pages are Lionel Whitcombe's records and are in that client's chronology" in notes
    assert "names another patient" not in notes


def test_the_stop_counts_only_pages_of_neither_client() -> None:
    files, reported = _joint(4)
    reported |= {f"Stranger.pdf#{n}": {"patient": "Robert Jones", "birth_date": None} for n in range(1, 5)}
    files.append({"file": "Stranger.pdf", "pages": [{"page": n} for n in range(1, 5)]})
    got = whose.decide(files, reported, {"name": NAME, "birth_date": BORN}, TODAY, [HUSBAND])
    assert whose.mostly_others(got)  # 4 strangers' pages of the 7 that are not his: more than half


def test_a_page_the_reader_did_not_report_is_settled_like_an_unnamed_page_and_listed(tmp_path: Path) -> None:
    files = [{"file": "Scan.pdf", "pages": [{"page": n} for n in (1, 2, 3)]}]
    reported = {
        "Scan.pdf#1": {"patient": None, "birth_date": None},
        "Scan.pdf#3": {"patient": None, "birth_date": None},
    }
    got = whose.decide(files, reported, {"name": NAME, "birth_date": BORN}, TODAY)  # page 2 not reported
    assert [got[f"Scan.pdf#{n}"]["verdict"] for n in (1, 2, 3)] == ["client"] * 3
    assert all(got[f"Scan.pdf#{n}"].get("no_name_in_file") for n in (1, 2, 3))
    assert whose.unreported_kept(got) == [{"file": "Scan.pdf", "page": 2}]

    base = s.reader("new")

    def read(batch: dict[str, Any]) -> dict[str, Any]:
        out = base(batch)
        out["pages"] = [p for p in out["pages"] if (p["file"], p["page"]) != ("Palo_Verde_PT_Records.pdf", 3)]
        return out

    ctx = s.Ctx(tmp_path, reader=read)
    assert s.run(ctx)[0] == "file"
    notes = s.text_of(s.filed(ctx, "Medical Chronology - Review Notes.docx"))
    assert "Palo_Verde_PT_Records.pdf p. 3: the reader did not report a patient name for this page" in notes


def test_every_reason_a_file_is_not_read_has_its_sentence_and_a_word_reader_missing_is_listed(tmp_path: Path) -> None:
    said = s.load_words()
    assert all(f"not_read_{code}" in said for code in pages.NOT_READ)
    ctx = s.Ctx(tmp_path)
    s.add_not_read(ctx, {"file": "Intake notes.docx", "file_id": "w-2", "why": "word_reader_missing"})
    assert s.run(ctx)[0] == "file"
    assert ctx.results["pages"]["not_read"][0]["reason"] == "word_reader_missing"
    notes = s.text_of(s.filed(ctx, "Medical Chronology - Review Notes.docx"))
    assert "Intake notes.docx is a Word file that could not be opened here; it was not read." in notes
