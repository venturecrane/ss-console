"""The visit-facts method reads no gist: each batch is a records run that reports who each page is of, for
whose, and the billed lines, for the worksheet, which code ties to their visits. Every file, name and date here is
invented.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.chronology import common
from packs.law_ca.tests import chron_support as cs, visit_support as vs
from workrunner.api import Done

#: The only parts of read_v3 the records brief leaves out: its entries, merges and the billed line's entry.
REMOVED = (
    '  "entries": [{"id": "e1", "date": "YYYY-MM-DD", "provider": "the practice and clinician as printed",\n               "gist": "one or two sentences of what happened at this visit",\n               "cites": [{"file": "...", "page": 1}],\n               "facts": [{"value": "a date or number the gist states", "file": "...", "page": 1}]}],\n  "merges": [["e1", "e2"]],\n',
    ', "entry": "e1 or null"',
    "- One entry per visit, test, procedure or report. Its date is the date of service printed on the page.\n- Every entry cites every page its facts come from, and only pages of this batch.\n- List as facts the dates and numbers the gist states, each with the page it is printed on.\n- Propose a merge only for two entries that are one visit (the same date and the same provider).\n",
    " Match a line to the\n  entry it bills when one of this batch is that visit.",
)


def test_the_records_brief_is_read_v3_with_only_its_entries_and_merges_removed() -> None:
    read, records = common.brief("read", "v3"), common.brief("records", "v4")
    for part in REMOVED:
        assert read.count(part) == 1, part
        read = read.replace(part, "")
    assert records == read


OTHER = {"name": "Sam Other", "birth_date": "1981-02-03"}


def _reader(other_pages: tuple[tuple[str, int], ...] = (), bill: bool = False) -> Any:
    """A reader that also returns a gist entry and a merge, names `other_pages` as the co-client's, and bills ED p. 2."""

    base = vs.read_answer

    def answer(batch: dict[str, Any]) -> dict[str, Any]:
        got = base(batch)
        for p in got["pages"]:
            if (p["file"], p["page"]) in other_pages:
                p.update(patient=OTHER["name"], birth_date="02/03/1981")
        got["entries"] = [{"id": "e1", "date": "2025-03-04", "provider": vs.NORTHGATE, "gist": "Seen.",
                           "cites": [{"file": vs.ED, "page": 1}], "facts": []}]  # fmt: skip
        got["merges"] = [["e1", "e2"]]
        if bill and any(p["file"] == vs.ED and p["page"] == 2 for p in batch["pages"]):
            got["billing"] = [{"date": "2025-03-04", "code": "99283", "description": "ED visit", "amount": "$120.00",
                               "file": vs.ED, "page": 2, "entry": "e1"}]  # fmt: skip
        return got

    return answer


def test_a_job_of_the_method_reads_no_gist_only_who_each_page_is_of_and_its_bills(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(vs, "read_answer", _reader(bill=True))
    ctx = vs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    keys = [k for k, _ in ctx.calls]
    assert not [k for k in keys if k.startswith("read:")] and "records:0" in keys
    brief = ctx.briefs["records:0"]
    assert '"pages"' in brief and '"billing"' in brief and "gist" not in brief and "merges" not in brief
    assert ctx.results["whose"]["entries"] == [] and ctx.results["whose"]["refused"] == []
    assert cs.filed(ctx, "Medical Chronology - Billing Worksheet.docx"), "the bills still make the worksheet"
    assert "$120.00" in cs.text_of(cs.filed(ctx, "Medical Chronology - Billing Worksheet.docx"))


def test_a_co_clients_pages_go_to_that_client_under_the_method(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vs, "read_answer", _reader(other_pages=((vs.PT, 1), (vs.PT, 2))))
    ctx = vs.Ctx(tmp_path, inputs={"co_clients": [OTHER]})
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    assert [v["vid"] for v in ctx.results["visits"]["visits"]] == ["v001"], "only the client's own visit"
    assert [r[0] for r in vs.rows_filed(ctx)] == ["03/04/2025"]
    assert "pages are Sam Other's records" in cs.text_of(cs.filed(ctx, "Medical Chronology - Review Notes.docx"))


def test_another_patients_page_is_left_out_and_listed_under_the_method(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(vs, "read_answer", _reader(other_pages=(vs.PICTURE,)))  # Sam Other is no client here
    ctx = vs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    assert all(list(vs.PICTURE) not in v["pages"] for v in ctx.results["visits"]["visits"])
    notes = cs.text_of(cs.filed(ctx, "Medical Chronology - Review Notes.docx"))
    assert f"{vs.PT} p. 2 names another patient" in notes


def test_a_billed_line_is_tied_by_code_to_the_visit_of_its_date_and_place_and_another_stays_unmatched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = vs.read_answer

    def answer(batch: dict[str, Any]) -> dict[str, Any]:
        got = base(batch)
        if any(p["file"] == vs.ED and p["page"] == 2 for p in batch["pages"]):
            line = {"code": "99283", "description": "ED visit", "file": vs.ED, "page": 2}
            got["billing"] = [{**line, "date": "2025-03-04", "amount": "$120.00"},
                              {**line, "date": "2025-05-01", "amount": "$80.00"},
                              {**line, "date": "2025-04-02", "amount": "$40.00"}]  # fmt: skip
        return got

    monkeypatch.setattr(vs, "read_answer", answer)
    ctx = vs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    # $80.00: no visit that day; $40.00: that day's visit is at another place.
    tied = {b["amount_cents"]: b["entry"] for b in ctx.results["cite"]["billing"]}
    assert tied == {12000: "v001", 8000: None, 4000: None}
    sheet = cs.text_of(cs.filed(ctx, "Medical Chronology - Billing Worksheet.docx"))
    assert "$120.00" in sheet and "$80.00" in sheet, "an unmatched line stays on the worksheet"
