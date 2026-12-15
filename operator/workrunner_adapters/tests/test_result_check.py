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
LIVE_ID = "file-live-0417"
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


def _home(tmp_path: Path, *, prepared: bool = True, pages: int = 3) -> Path:
    home = tmp_path / "workrunner" / "owed-1"
    (home / "inputs" / "examples").mkdir(parents=True)
    (home / "inputs" / "examples" / "Example.docx").write_bytes(EXAMPLE)
    if prepared:
        p = home / "prepared"
        (p / "text").mkdir(parents=True)
        text = f"=== {RECORDS} | page 1 ===\nIntake form.\n=== {RECORDS} | page 2 ===\n{PAGE_2}\n"
        text += f"=== {RECORDS} | page 3 ===\n{PAGE_3}\n"
        (p / "text" / "records.txt").write_text(text, encoding="utf-8")
        entry = {"name": RECORDS, "sha256": "0" * 64, "pages": pages, "modified": "2026-01-01", "kind": "pdf",
                 "read": list(range(1, pages + 1)), "no_text": [], "not_read": None, "text": "text/records.txt",
                 "summary": "summary/records.md"}  # fmt: skip
        (p / "index.json").write_text(json.dumps({"matter": MATTER, "files": [entry], "pages_read": {}}))
        (p / "READY").touch()
    return home


def _new(tmp_path: Path, data: bytes, claims: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    path = tmp_path / "worker" / "Mediation Brief.docx"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(data)
    out: dict[str, Any] = {"form": "new_document",
                           "files": [{"path": str(path), "name": "Mediation Brief.docx", "folder_name": "Requested"}]}  # fmt: skip
    if claims is not None:
        out["claims"] = claims
    return out


def _stage(tmp_path: Path, home: Path, row: dict[str, Any], result: dict[str, Any], monkeypatch) -> tuple[str, Seat]:
    monkeypatch.setenv("OPS_INBOX", str(tmp_path / "inbox"))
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


def test_a_good_result_stages_and_holds_the_checked_bytes(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), monkeypatch)
    assert end == handover_staged.ENDING, _check(home)
    assert _check(home) == {"ok": True, "findings": []}
    held = json.loads((home / "staged" / "held.json").read_text())
    (entry,) = held.values()
    assert entry["name"] == "Mediation Brief.docx"
    checked = home / "checked" / "0" / "Mediation Brief.docx"
    assert entry["sha256"] == hashlib.sha256(checked.read_bytes()).hexdigest()  # the check's bytes are held


def test_a_quote_not_on_its_cited_page_fails(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    moved = [CLAIMS[0], {**CLAIMS[1], "page": 3}]  # the charge is on page 2, cited to page 3
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), moved), monkeypatch)
    _refused(end, seat, home)
    assert _check(home)["findings"] == [{"code": "quote_not_on_page", "claim": 1, "file": RECORDS, "page": 3}]


def _one_digit_changed() -> list[dict[str, Any]]:
    return [CLAIMS[0], {"text": "$1,284.60", "file": RECORDS, "page": 2, "quote": "Charges for the visit: $1,284.60."}]


def test_a_changed_digit_in_an_amount_fails(tmp_path, monkeypatch) -> None:
    """FALSIFIER: one digit of an invented amount changed in a claim's quote; the next test proves this result
    stages when the check is taken out of stage_result."""
    home = _home(tmp_path)
    text = (*GOOD_TEXT[:2], "The visit was billed at $1,284.60.")
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*text), _one_digit_changed()), monkeypatch)
    _refused(end, seat, home)
    assert _codes(home) == {"quote_not_on_page"}


def test_without_the_check_the_changed_digit_would_have_been_staged(tmp_path, monkeypatch) -> None:
    """The falsifier above can fail: with result_check.run passing everything, the same result is staged."""
    home = _home(tmp_path)
    text = (*GOOD_TEXT[:2], "The visit was billed at $1,284.60.")
    result = _new(tmp_path, _brief(*text), _one_digit_changed())

    def passes(_home: Path, _row: dict[str, Any], r: dict[str, Any], **_: Any) -> result_check.Checked:
        return result_check.Checked(ok=True, findings=[], files=list(r["files"]))

    monkeypatch.setattr(result_check, "run", passes)
    end, _seat = _stage(tmp_path, home, _row(), result, monkeypatch)
    assert end == handover_staged.ENDING and (home / "staged" / "staged.json").exists()


def test_a_value_not_in_its_own_quote_fails(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    claims = [CLAIMS[0], {**CLAIMS[1], "text": "$1,284.60"}]  # the quote is on its page; the value is not in it
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), claims), monkeypatch)
    _refused(end, seat, home)
    assert _codes(home) == {"value_not_in_quote"}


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


def test_a_new_document_with_no_example_to_measure_it_by_fails(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    (home / "inputs" / "examples" / "Example.docx").unlink()
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), monkeypatch)
    _refused(end, seat, home)
    assert _codes(home) == {"no_library_example"}


def test_zero_claims_on_a_new_document_fails(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), []), monkeypatch)
    _refused(end, seat, home)
    assert _codes(home) == {"no_claims"}


def test_a_demand_amount_not_admitted_fails(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    letter = (*GOOD_TEXT, "Future care is estimated at $9,900.00.")  # an amount no claim quotes
    end, seat = _stage(tmp_path, home, _row("demand"), _new(tmp_path, _brief(*letter), CLAIMS), monkeypatch)
    _refused(end, seat, home)
    assert _codes(home) == {"amount_not_admitted"}


def test_a_demand_that_states_only_quoted_amounts_and_their_sum_stages(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    claims = [*CLAIMS, {"text": "$310.00", "file": RECORDS, "page": 3, "quote": "Charges: $310.00."}]
    letter = (*GOOD_TEXT, "The follow-up was billed at $310.00.", "The bills total $1,594.50.")
    end, _seat = _stage(tmp_path, home, _row("demand"), _new(tmp_path, _brief(*letter), claims), monkeypatch)
    assert end == handover_staged.ENDING, _check(home)


def test_a_chronology_cite_to_a_page_not_in_the_index_fails(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path, pages=2)  # the index lists two pages; the claim cites page 3
    claims = [*CLAIMS, {"text": "$310.00", "file": RECORDS, "page": 3, "quote": "Charges: $310.00."}]
    end, seat = _stage(tmp_path, home, _row("medchron"), _new(tmp_path, _brief(*GOOD_TEXT), claims), monkeypatch)
    _refused(end, seat, home)
    assert _check(home)["findings"] == [{"code": "cite_not_in_index", "claim": 2, "file": RECORDS, "page": 3}]


def test_a_cite_to_a_file_not_in_the_index_fails(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    claims = [*CLAIMS, {**CLAIMS[0], "file": "Some other file.pdf"}]
    end, seat = _stage(tmp_path, home, _row("medchron"), _new(tmp_path, _brief(*GOOD_TEXT), claims), monkeypatch)
    _refused(end, seat, home)
    assert _codes(home) == {"cite_not_in_index"}


def _revision(tmp_path: Path, home: Path, base: bytes, after: bytes) -> tuple[dict[str, Any], dict[str, Any]]:
    (home / "inputs" / "delivered").mkdir(parents=True)
    (home / "inputs" / "delivered" / "Brief.docx").write_bytes(base)
    sha = hashlib.sha256(base).hexdigest()
    path = tmp_path / "worker" / "Brief.docx"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(after)
    row = _row(delivered=[{"file_id": LIVE_ID, "name": "Brief.docx", "sha256": sha}])
    return row, {"form": "revision", "files": [{"path": str(path), "file_id": LIVE_ID, "base_sha256": sha}],
                 "claims": []}  # fmt: skip


def _single(data: bytes) -> bytes:
    return wordxml.with_xml(data, wordxml.read_xml(data).replace(docs.DOUBLE, SINGLE))


def test_a_format_only_revision_is_proven_by_conform(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    good = _brief(*GOOD_TEXT)
    row, result = _revision(tmp_path, home, _single(good), good)  # single spaced restyled to the firm's double
    end, seat = _stage(tmp_path, home, row, result, monkeypatch)
    assert end == handover_staged.ENDING, _check(home)
    assert "file_version" not in seat.ops  # held by the staged seat, never sent


def test_a_format_only_revision_that_restyles_nothing_the_firm_asked_for_is_refused(tmp_path, monkeypatch) -> None:
    """FALSIFIER: without conform's proof, a same-words copy that moved formatting away from the firm's example
    (here: none was wrong before) would be filed as a revision."""
    home = _home(tmp_path)
    good = _brief(*GOOD_TEXT)
    restyled = wordxml.with_xml(good, wordxml.read_xml(good).replace(docs.PLAIN, docs.BOLD))
    row, result = _revision(tmp_path, home, good, restyled)
    end, seat = _stage(tmp_path, home, row, result, monkeypatch)
    _refused(end, seat, home)
    assert "conform_format_passed_before" in _codes(home)


def test_a_new_version_of_a_file_the_row_was_not_handed_fails(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    good = _brief(*GOOD_TEXT)
    row, result = _revision(tmp_path, home, good, _brief(*GOOD_TEXT, "One added sentence of March 3, 2025."))
    row["delivered"] = []
    end, seat = _stage(tmp_path, home, row, {**result, "claims": CLAIMS[:1]}, monkeypatch)
    _refused(end, seat, home)
    assert _codes(home) == {"file_not_handed_over"}


def test_a_row_with_no_prepared_matter_runs_the_file_checks_only(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path, prepared=False)
    row = {**_row(), "reason": "stopped_job"}
    end, _seat = _stage(tmp_path, home, row, _new(tmp_path, _brief(*GOOD_TEXT)), monkeypatch)
    assert end == handover_staged.ENDING
    assert _check(home) == {"ok": True, "findings": [], "skipped": ["claims"]}


def test_a_request_on_a_matter_with_no_prepared_pages_fails(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path, prepared=False)
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), monkeypatch)
    _refused(end, seat, home)
    assert _check(home) == {"ok": False, "findings": [{"code": "not_prepared"}], "skipped": ["claims"]}


def test_a_failed_check_clears_the_last_staged_result(tmp_path, monkeypatch) -> None:
    """A worker sent back whose new result fails leaves nothing staged from its last one."""
    home = _home(tmp_path)
    end, _seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), monkeypatch)
    assert end == handover_staged.ENDING
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), []), monkeypatch)
    _refused(end, seat, home)


def test_the_cli_prints_check_failed_and_exits_nonzero(tmp_path, monkeypatch, capsys) -> None:
    home = _home(tmp_path)
    result = tmp_path / "result.json"
    result.write_text(json.dumps(_new(tmp_path, _brief(*GOOD_TEXT), [])))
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
