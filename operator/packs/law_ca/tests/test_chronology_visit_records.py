"""Each batch is a records run that reports who each page is of, for whose, and the billed lines, for the
worksheet; anything else its answer holds is not read. Every file, name and date here is invented.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.chronology import common
from packs.law_ca.tests import chron_support as cs, visit_support as vs
from document_deliverables.runs.core import declaration
from document_deliverables.runs.api import Done


def test_the_records_brief_asks_only_who_each_page_is_of_and_the_billed_lines() -> None:
    brief = common.brief("records", common.BRIEFS)
    assert '"pages"' in brief and '"billing"' in brief and "{out_dir}/read.json" in brief
    assert not any(w in brief for w in ('"entries"', '"merges"', "gist", '"entry"')), "no visit is read here"


OTHER = {"name": "Sam Other", "birth_date": "1981-02-03"}


def _reader(other_pages: tuple[tuple[str, int], ...] = (), bill: bool = False) -> Any:
    """A records run that also returns an entry and a merge (not read), names `other_pages` as the co-client's,
    and bills ED p. 2."""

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


def test_a_records_run_gives_whose_its_pages_and_the_worksheet_its_bills_and_nothing_else_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(vs, "read_answer", _reader(bill=True))
    ctx = vs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    keys = [k for k, _ in ctx.calls]
    assert "records:0" in keys
    assert set(ctx.results["read"]["batches"][0]) == {"pages", "billing", "unread_billing"}, (
        "the entry and the merge are not read"
    )
    assert set(ctx.results["whose"]) >= {"verdicts", "billing"} and "entries" not in ctx.results["whose"]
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


def test_cite_reads_what_it_read_before_the_method_and_every_billed_line_reaches_the_worksheet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    decl = declaration.load(cs.KIND / "kind.toml")
    assert next(s.after for s in decl.steps if s.id == "cite") == ("pages", "whose", "write", "check", "measure"), (
        "cite's inputs as declared before the method's own steps"
    )
    base = vs.read_answer

    def answer(batch: dict[str, Any]) -> dict[str, Any]:
        got = base(batch)
        if any(p["file"] == vs.ED and p["page"] == 2 for p in batch["pages"]):
            line = {"code": "99283", "description": "ED visit", "file": vs.ED, "page": 2}
            got["billing"] = [{**line, "date": "2025-03-04", "amount": "$120.00"},
                              {**line, "date": "2025-05-01", "amount": "$80.00"}]  # fmt: skip
        return got

    monkeypatch.setattr(vs, "read_answer", answer)
    ctx = vs.Ctx(tmp_path)
    step, outcome = cs.run(ctx)
    assert step == "file" and isinstance(outcome, Done), (step, outcome)
    sheet = cs.text_of(cs.filed(ctx, "Medical Chronology - Billing Worksheet.docx"))
    assert "$120.00" in sheet and "$80.00" in sheet
