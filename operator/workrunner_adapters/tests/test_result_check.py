"""CHECK (result_check.py), the third of the four steps, through handover_from_worker ``stage_result``: code's checks
on a worker's result before anything is held. Every value is invented: the matter, its pages, the amounts and
the documents (built with packs/law_ca/tests/revise_support.py)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca import wordxml
from packs.law_ca.tests import revise_support as docs
from workrunner_adapters import handover_from_worker, handover_staged, result_check

MATTER = "matter-0417-invented"
RECORDS = "Harbor Urgent Care records.pdf"
LIVE_ID = "a1b2c3d4e5f60718293a4b5c"
PAGE_2 = "Visit of March 3, 2025. Charges for the visit: $1,284.50. Seen by Dr. Ines Calloway."
PAGE_3 = "Follow-up of April 9, 2025. Charges: $310.00."
SINGLE = '<w:pPr><w:spacing w:line="240" w:lineRule="auto"/></w:pPr>'


def _brief(*lines: str) -> bytes:
    return docs.docx("".join(docs.para(docs.run(line)) for line in lines))


EXAMPLE = _brief("MEDIATION BRIEF", "The firm's own finished example, invented.", "Its second paragraph.")
GOOD_TEXT = ("MEDIATION BRIEF", "Plaintiff was seen on March 3, 2025.", "The visit was billed at $1,284.50.")
CLAIMS = [
    {"text": "March 3, 2025", "file": RECORDS, "page": 2, "quote": "Visit of March 3, 2025."},
    {"text": "$1,284.50", "file": RECORDS, "page": 2, "quote": "Charges for the visit: $1,284.50."},
]
BILLS = [{"provider": "Harbor Urgent Care", "date": "March 3, 2025", "amount": "$1,284.50", "file": RECORDS,
          "page": 2, "quote": "Charges for the visit: $1,284.50."}]  # fmt: skip


class Seat:
    """The seat as the staged hand-over calls it: the row, the staged mark, and every other op counted."""

    def __init__(self, row: dict[str, Any]) -> None:
        self.row, self.ops = row, []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.ops.append(op)
        if op == "handover_row":
            return {"ok": True, "row": self.row}
        return {"ok": True}


def _row(lane: str = "drafting", delivered: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"id": "owed-1", "reason": "request", "matter_id": MATTER, "document_class": "",
            "envelope": {"lane": lane}, "delivered": delivered or []}  # fmt: skip


def _home(tmp_path: Path, *, prepared: bool = True, pages: int = 3, live: bytes | None = None) -> Path:
    home = tmp_path / "workrunner" / "owed-1"
    (home / "inputs" / "examples").mkdir(parents=True)
    (home / "inputs" / "examples" / "Example.docx").write_bytes(EXAMPLE)
    if prepared:
        p = home / "prepared"
        (p / "text").mkdir(parents=True)
        text = f"=== {RECORDS} | page 1 ===\nIntake form.\n=== {RECORDS} | page 2 ===\n{PAGE_2}\n"
        text += f"=== {RECORDS} | page 3 ===\n{PAGE_3}\n"
        (p / "text" / "records.txt").write_text(text, encoding="utf-8")
        files = [{"name": RECORDS, "sha256": "0" * 64, "pages": pages, "kind": "pdf", "read": list(range(1, pages + 1)),
                  "no_text": [], "not_read": None, "text": "text/records.txt"}]  # fmt: skip
        if live is not None:  # the firm's live Word file, as prepare lays it out under prepared/word/
            (p / "word").mkdir()
            (p / "word" / f"{LIVE_ID} Brief.docx").write_bytes(live)
            files.append({"name": f"{LIVE_ID} Brief.docx", "sha256": hashlib.sha256(live).hexdigest(), "kind": "docx"})
        (p / "index.json").write_text(json.dumps({"matter": MATTER, "files": files, "pages_read": {}}))
        (p / "READY").touch()
    return home


def _new(tmp_path: Path, data: bytes, claims: list[dict[str, Any]] | None = None, **more: Any) -> dict[str, Any]:
    path = tmp_path / "worker" / "whatever the worker called it.docx"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(data)
    out: dict[str, Any] = {"form": "new_document", "files": [{"path": str(path), "name": "Its Own Name.docx"}], **more}
    if claims is not None:
        out["claims"] = claims
    return out


def _stage(tmp_path: Path, home: Path, row: dict[str, Any], result: dict[str, Any], monkeypatch) -> tuple[str, Seat]:
    monkeypatch.setenv("OPS_INBOX", str(tmp_path / "inbox"))
    monkeypatch.setenv(result_check.PROJECTS_ENV, str(tmp_path / "projects"))
    seat = Seat(row)
    return handover_from_worker.stage_result(seat, home, "owed-1", result), seat


def _check(home: Path) -> dict[str, Any]:
    return json.loads((home / result_check.CHECK_JSON).read_text())


def _codes(home: Path) -> set[str]:
    return {f["code"] for f in _check(home)["findings"]}


def _refused(end: str, seat: Seat, home: Path) -> None:
    assert end == handover_from_worker.CHECK_FAILED
    assert not (home / handover_staged.OUT).exists()  # nothing held, nothing staged
    assert not {"file", "file_version", "handover_deliver", "handover_stage"} & set(seat.ops)
    assert _check(home)["ok"] is False


def _held(home: Path) -> dict[str, Any]:
    (entry,) = json.loads((home / "staged" / "held.json").read_text()).values()
    return entry


def test_a_good_result_stages_the_checked_bytes_under_codes_name(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    end, _seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), monkeypatch)
    assert end == handover_staged.ENDING, _check(home)
    entry, check = _held(home), _check(home)
    assert check == {"ok": True, "repeat": False, "sha256": [entry["sha256"]], "findings": []}  # ops-monitor's keys
    assert entry["name"].startswith("Document ") and entry["name"].endswith(".docx")  # code's name, not the worker's
    assert entry["folder_name"].startswith("Document ") and entry["folder_name"].endswith("(Operator owed-1)")


def test_a_quote_not_on_its_cited_page_fails(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    moved = [CLAIMS[0], {**CLAIMS[1], "page": 3}]  # the charge is on page 2, cited to page 3
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), moved), monkeypatch)
    _refused(end, seat, home)
    assert {"code": "quote_not_on_page", "claim": 1, "file": RECORDS, "page": 3, "fixable": True} in _check(home)[
        "findings"
    ]


def _one_digit_changed() -> list[dict[str, Any]]:
    return [CLAIMS[0], {"text": "$1,284.60", "file": RECORDS, "page": 2, "quote": "Charges for the visit: $1,284.60."}]


DIGIT_TEXT = (*GOOD_TEXT[:2], "The visit was billed at $1,284.60.")


def test_a_changed_digit_in_a_claims_quote_fails(tmp_path, monkeypatch) -> None:
    """FALSIFIER: one digit of an invented amount changed in a claim's quote (and the document); the test after
    the next proves this result stages when the check is taken out of stage_result."""
    home = _home(tmp_path)
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*DIGIT_TEXT), _one_digit_changed()), monkeypatch)
    _refused(end, seat, home)
    assert "quote_not_on_page" in _codes(home)


def test_a_changed_digit_in_the_document_alone_fails(tmp_path, monkeypatch) -> None:
    """FALSIFIER: every claim is right; the document states an amount one digit off."""
    home = _home(tmp_path)
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*DIGIT_TEXT), CLAIMS), monkeypatch)
    _refused(end, seat, home)
    assert _codes(home) == {"amount_not_cited", "claim_not_in_document"}


def test_a_changed_digit_in_a_date_of_the_document_fails(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    text = (GOOD_TEXT[0], "Plaintiff was seen on March 8, 2025.", GOOD_TEXT[2])
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*text), CLAIMS), monkeypatch)
    _refused(end, seat, home)
    assert "date_not_cited" in _codes(home)


def test_a_name_no_source_gives_fails_and_a_citation_does_not(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    cites = "Liability is clear (Code Civ. Proc., § 998; 123 Cal.App.4th 456)."
    end, _seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT, cites), CLAIMS), monkeypatch)
    assert end == handover_staged.ENDING, _check(home)  # a citation is no matter fact
    home2 = _home(tmp_path / "2")
    named = "Plaintiff was treated by Dr. Okonkwo."
    end, seat = _stage(tmp_path, home2, _row(), _new(tmp_path, _brief(*GOOD_TEXT, named), CLAIMS), monkeypatch)
    _refused(end, seat, home2)
    assert _codes(home2) == {"name_not_cited"}


def test_without_the_check_the_changed_digit_would_have_been_staged(tmp_path, monkeypatch) -> None:
    """The falsifiers above can fail: with result_check.run passing everything, the same result is staged."""
    home = _home(tmp_path)
    result = _new(tmp_path, _brief(*DIGIT_TEXT), _one_digit_changed())

    def passes(_home: Path, _row: dict[str, Any], r: dict[str, Any], **_: Any) -> result_check.Checked:
        files = [{"path": f["path"], "name": "x.docx", "folder_name": "f"} for f in r["files"]]
        return result_check.Checked(ok=True, findings=[], files=files)

    monkeypatch.setattr(result_check, "run", passes)
    end, _seat = _stage(tmp_path, home, _row(), result, monkeypatch)
    assert end == handover_staged.ENDING and (home / "staged" / "staged.json").exists()


def test_a_value_not_in_its_own_quote_fails(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    claims = [CLAIMS[0], {**CLAIMS[1], "text": "$1,284.60"}]  # the quote is on its page; the value is not in it
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), claims), monkeypatch)
    _refused(end, seat, home)
    assert "value_not_in_quote" in _codes(home)


def test_bad_format_against_the_firms_example_fails(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    good = _brief(*GOOD_TEXT)
    single = wordxml.with_xml(good, wordxml.read_xml(good).replace(docs.DOUBLE, SINGLE))
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, single, CLAIMS), monkeypatch)
    _refused(end, seat, home)
    assert _codes(home) == {"format_differs"}


def test_a_file_named_docx_that_is_no_word_file_fails(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, b"not a word file, invented", CLAIMS), monkeypatch)
    _refused(end, seat, home)
    assert "not_a_word_file" in _codes(home)


def test_setup_faults_are_marked_not_fixable(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    (home / "inputs" / "examples" / "Example.docx").unlink()
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT[1:]), CLAIMS), monkeypatch)
    _refused(end, seat, home)
    assert _check(home)["findings"] == [{"code": "no_library_example", "file": _check(home)["findings"][0]["file"],
                                         "fixable": False}]  # fmt: skip


def test_zero_claims_on_a_new_document_fails(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(GOOD_TEXT[0]), []), monkeypatch)
    _refused(end, seat, home)
    assert _codes(home) == {"no_claims"}


def test_a_demand_amount_not_admitted_fails(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    letter = (*GOOD_TEXT, "Future care is estimated at $9,900.00.")  # an amount no bill or claim quotes
    result = _new(tmp_path, _brief(*letter), CLAIMS, bills=BILLS)
    end, seat = _stage(tmp_path, home, _row("demand"), result, monkeypatch)
    _refused(end, seat, home)
    assert _codes(home) == {"amount_not_admitted"}


def test_a_demand_whose_letter_lacks_codes_total_of_the_bills_fails(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    two = [*BILLS, {**BILLS[0], "date": "April 9, 2025", "amount": "$310.00", "page": 3, "quote": "Charges: $310.00."}]
    letter = (*GOOD_TEXT, "The follow-up was billed at $310.00.")  # $1,594.50, code's total, is not stated
    end, seat = _stage(tmp_path, home, _row("demand"), _new(tmp_path, _brief(*letter), CLAIMS, bills=two), monkeypatch)
    _refused(end, seat, home)
    assert _codes(home) == {"total_not_codes"}
    letter = (*letter, "The bills total $1,594.50.")
    end, _seat = _stage(tmp_path, home, _row("demand"), _new(tmp_path, _brief(*letter), CLAIMS, bills=two), monkeypatch)
    assert end == handover_staged.ENDING, _check(home)


def test_a_demand_claim_number_unlike_the_record_fails(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    (home / "prepared" / "record.json").write_text(json.dumps({"claim_number": "CLM-55501"}))
    letter = (*GOOD_TEXT, "Claim No.: CLM-55510")
    end, seat = _stage(
        tmp_path, home, _row("demand"), _new(tmp_path, _brief(*letter), CLAIMS, bills=BILLS), monkeypatch
    )
    _refused(end, seat, home)
    assert "claim_number_not_record" in _codes(home)


CHRON_ROW = docs.table(
    [docs.cell(docs.para(docs.run(h), p_pr="<w:pPr/>")) for h in ("Date", "Provider", "Summary", "Source")],
    [docs.cell(docs.para(docs.run("x"), p_pr="<w:pPr/>")) for _ in range(4)],
)
ROWS = [{"date": "March 3, 2025", "provider": "Harbor Urgent Care", "facts": "Seen by Dr. Ines Calloway.",
         "file": RECORDS, "page": 2, "quote": "Visit of March 3, 2025."}]  # fmt: skip


def _chronology() -> bytes:
    return docs.docx(docs.para(docs.run("MEDICAL CHRONOLOGY")) + CHRON_ROW)


def _chron_home(tmp_path: Path, **kw: Any) -> Path:
    """A chronology row's home, with the firm's chronology base (its title and table) as the job lays it out."""
    home = _home(tmp_path, **kw)
    (home / "inputs" / "base").mkdir()
    (home / "inputs" / "base" / "Chronology base.docx").write_bytes(_chronology())
    return home


def test_a_chronologys_rows_are_written_by_code_from_the_checked_rows(tmp_path, monkeypatch) -> None:
    home = _chron_home(tmp_path)
    end, _seat = _stage(tmp_path, home, _row("medchron"), _new(tmp_path, _chronology(), rows=ROWS), monkeypatch)
    assert end == handover_staged.ENDING, _check(home)
    filed = (home / "staged" / "filed" / _held(home)["kept"]).read_bytes()
    words = wordxml.read_xml(filed)
    assert "03/03/2025" in words and "Harbor Urgent Care records.pdf p. 2" in words and ">x<" not in words


def test_a_chronology_cite_to_a_page_not_in_the_index_fails(tmp_path, monkeypatch) -> None:
    home = _chron_home(tmp_path, pages=2)  # the index lists two pages; the row cites page 3
    rows = [*ROWS, {**ROWS[0], "date": "April 9, 2025", "page": 3, "quote": "Follow-up of April 9, 2025."}]
    end, seat = _stage(tmp_path, home, _row("medchron"), _new(tmp_path, _chronology(), rows=rows), monkeypatch)
    _refused(end, seat, home)
    assert {"code": "cite_not_in_index", "row": 1, "file": RECORDS, "page": 3, "fixable": True} in _check(home)[
        "findings"
    ]


def test_a_chronology_rows_facts_not_on_its_page_fail(tmp_path, monkeypatch) -> None:
    home = _chron_home(tmp_path)
    rows = [{**ROWS[0], "facts": "Charged $9,100.00."}]
    end, seat = _stage(tmp_path, home, _row("medchron"), _new(tmp_path, _chronology(), rows=rows), monkeypatch)
    _refused(end, seat, home)
    assert "amount_not_cited" in _codes(home)


def _revision(tmp_path: Path, base: bytes, after: bytes) -> tuple[Path, dict[str, Any]]:
    home = _home(tmp_path, live=base)
    path = tmp_path / "worker" / "Brief.docx"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(after)
    return home, {"form": "revision", "files": [{"path": str(path), "revises": "Brief.docx"}], "claims": []}


def _single(data: bytes) -> bytes:
    return wordxml.with_xml(data, wordxml.read_xml(data).replace(docs.DOUBLE, SINGLE))


def test_a_format_only_revision_is_proven_by_conform_and_code_names_its_base(tmp_path, monkeypatch) -> None:
    good = _brief(*GOOD_TEXT)
    home, result = _revision(tmp_path, _single(good), good)  # single spaced restyled to the firm's double
    result["files"][0] |= {"file_id": "some-id-the-worker-made-up", "base_sha256": "f" * 64}  # never taken
    end, seat = _stage(tmp_path, home, _row(), result, monkeypatch)
    assert end == handover_staged.ENDING, _check(home)
    entry = _held(home)
    assert entry["file_id"] == LIVE_ID and entry["base_sha256"] == hashlib.sha256(_single(good)).hexdigest()
    assert "file_version" not in seat.ops  # held by the staged seat, never sent


def test_a_format_only_revision_that_restyles_nothing_the_firm_asked_for_is_refused(tmp_path, monkeypatch) -> None:
    """FALSIFIER: without conform's proof, a same-words copy whose format was already the firm's would be filed."""
    good = _brief(*GOOD_TEXT)
    restyled = wordxml.with_xml(good, wordxml.read_xml(good).replace(docs.PLAIN, docs.BOLD))
    home, result = _revision(tmp_path, good, restyled)
    end, seat = _stage(tmp_path, home, _row(), result, monkeypatch)
    _refused(end, seat, home)
    assert "conform_format_passed_before" in _codes(home)


def test_a_words_revision_is_swept_only_on_its_changed_lines(tmp_path, monkeypatch) -> None:
    base = _brief(*GOOD_TEXT, "Treated by Dr. Ines Calloway on March 3, 2025.")  # not claimed: the firm's own words
    home, result = _revision(tmp_path, base, _brief(*GOOD_TEXT, "Treated by Dr. Ines Calloway on March 3, 2025.",
                                                    "Plaintiff asks for $1,284.50."))  # fmt: skip
    end, _seat = _stage(tmp_path, home, _row(), result, monkeypatch)
    assert end == handover_staged.ENDING, _check(home)
    home2, result = _revision(tmp_path / "2", base, _brief(*GOOD_TEXT, "Treated by Dr. Ines Calloway on March 3, 2025.",
                                                           "Plaintiff asks for $7,000.00."))  # fmt: skip
    end, seat = _stage(tmp_path, home2, _row(), result, monkeypatch)
    _refused(end, seat, home2)
    assert _codes(home2) == {"amount_not_cited"}


def test_a_revision_of_no_live_file_is_filed_as_a_new_document(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    path = tmp_path / "worker" / "Other.docx"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(_brief(*GOOD_TEXT))
    result = {"form": "revision", "files": [{"path": str(path), "file_id": "not-a-live-file", "base_sha256": "0"}],
              "claims": CLAIMS}  # fmt: skip
    end, _seat = _stage(tmp_path, home, _row(), result, monkeypatch)
    assert end == handover_staged.ENDING, _check(home)
    assert _held(home)["kind"] == "new"


def test_a_row_with_no_prepared_matter_runs_the_file_checks_only(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path, prepared=False)
    row = {**_row(), "reason": "stopped_job"}
    end, _seat = _stage(tmp_path, home, row, _new(tmp_path, _brief(*GOOD_TEXT)), monkeypatch)
    assert end == handover_staged.ENDING
    assert _check(home)["ok"] is True and _check(home)["skipped"] == ["claims"]


def test_a_request_on_a_matter_with_no_prepared_pages_fails_unfixable(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path, prepared=False)
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), monkeypatch)
    _refused(end, seat, home)
    assert _check(home)["findings"] == [{"code": "not_prepared", "fixable": False}]


def test_a_failed_check_clears_the_last_staged_result(tmp_path, monkeypatch) -> None:
    """A worker sent back whose new result fails leaves nothing staged from its last one."""
    home = _home(tmp_path)
    end, _seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), monkeypatch)
    assert end == handover_staged.ENDING and (home / "staged").exists()
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(GOOD_TEXT[0]), []), monkeypatch)
    _refused(end, seat, home)


def test_the_same_findings_twice_are_marked_repeat(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    bad = _new(tmp_path, _brief(*DIGIT_TEXT), CLAIMS)
    _stage(tmp_path, home, _row(), bad, monkeypatch)
    assert _check(home)["repeat"] is False
    _stage(tmp_path, home, _row(), bad, monkeypatch)
    assert _check(home)["repeat"] is True


def test_a_page_read_as_a_picture_fails(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    (home / "worker-runs").mkdir()
    (home / "worker-runs" / "20261215T120000.json").write_text(
        json.dumps({"session_id": "sess-0417", "total_cost_usd": 1})
    )
    (home / "worker-runs" / "prepare-1.json").write_text(json.dumps({"total_cost_usd": 0.5}))
    talk = tmp_path / "projects" / "-home-ops" / "sess-0417.jsonl"
    talk.parent.mkdir(parents=True)
    block = {"type": "user", "message": {"content": [{"type": "tool_result", "content": [{"type": "image",
             "source": {"type": "base64", "data": "AAAA"}}]}]}}  # fmt: skip
    talk.write_text(json.dumps({"type": "assistant"}) + "\n" + json.dumps(block) + "\n")
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), monkeypatch)
    _refused(end, seat, home)
    assert _codes(home) == {"image_read"}
    talk.write_text(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "image"}]}}))
    end, _seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), monkeypatch)
    assert end == handover_staged.ENDING, _check(home)


def test_the_cli_prints_check_failed_and_exits_nonzero(tmp_path, monkeypatch, capsys) -> None:
    home = _home(tmp_path)
    result = tmp_path / "result.json"
    result.write_text(json.dumps(_new(tmp_path, _brief(GOOD_TEXT[0]), [])))
    monkeypatch.setenv("OPS_INBOX", str(tmp_path / "inbox"))
    seat = Seat(_row())
    import workrunner_adapters.seat_calls as seat_calls

    monkeypatch.setattr(seat_calls, "RealSeat", lambda *a, **k: seat)
    code = handover_from_worker.main(
        ["owed-1", str(result), "--seat-app", "hermes-x", "--repo", str(tmp_path), "--home", str(home.parent)]
    )
    assert code == 1 and capsys.readouterr().out.strip() == "STAGED owed-1 check_failed"


@pytest.mark.parametrize("bad", ["not a list", [{"text": 5}]])
def test_malformed_claims_fail(tmp_path, monkeypatch, bad) -> None:
    home = _home(tmp_path)
    result = {**_new(tmp_path, _brief(*GOOD_TEXT)), "claims": bad}
    end, seat = _stage(tmp_path, home, _row(), result, monkeypatch)
    _refused(end, seat, home)
    assert _codes(home) & {"claims_malformed", "claim_malformed"}


def test_the_replay_counts_refusals_over_past_documents(tmp_path, capsys) -> None:
    folder = tmp_path / "replay"
    home = _home(folder)
    for part in ("prepared", "inputs"):
        (home / part).rename(folder / part)
    (folder / "documents").mkdir()
    (folder / "documents" / "Accepted.docx").write_bytes(_brief(*GOOD_TEXT, "Seen by Dr. Ines Calloway."))
    (folder / "documents" / "Off.docx").write_bytes(_brief(*GOOD_TEXT, "Billed $7,000.00."))
    assert result_check.main(["replay", str(folder)]) == 0
    assert capsys.readouterr().out.splitlines() == ["documents 2 refused 1", "amount_not_cited 1"]
