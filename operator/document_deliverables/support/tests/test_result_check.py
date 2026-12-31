"""CHECK (result_check.py), the third of the four steps, through handover_from_worker ``stage_result``: code's checks
on a worker's result before anything is held. Every value is invented: the matter, its pages, the amounts and
the documents (built with packs/law_ca/tests/revise_support.py)."""

from __future__ import annotations

import dataclasses
import fcntl
import hashlib
import io
import json
import os
import time
import zipfile
from pathlib import Path
from typing import Any

import pytest
from records_contract import first_copy

from records_contract import wordxml
from packs.law_ca.tests import revise_support as docs
from document_deliverables.support import (
    handover_from_worker,
    handover_job,
    handover_staged,
    library_lead,
    result_check,
    result_format,
    row_tools,
    voice_inputs,
)
from document_deliverables.support.lead_says import said
from document_deliverables.support.tests import voice_fake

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


RUN = "2"
ZONE = "America/Phoenix"
CLEAN_TALK = json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "read the pages"}]}})


def _home(
    tmp_path: Path, *, prepared: bool = True, pages: int = 3, live: bytes | None = None, runs: bool = True
) -> Path:
    home = tmp_path / "workrunner" / "owed-1"
    (home / "inputs" / "examples").mkdir(parents=True)
    (home / "inputs" / "examples" / "Mediation Brief.docx").write_bytes(EXAMPLE)
    for sub in ("", "pre_suit", "litigation"):  # laid out with the row, each slot's, before the draft (handed.py)
        voice_fake.laid(home / "inputs" / "examples" / sub)
    if runs:  # an earlier worker's run, as the earlier monitor kept it: nothing reads it now
        (home / "worker-runs").mkdir()
        (home / "worker-runs" / f"worker-{RUN}.json").write_text(json.dumps({"session_id": "sess-0417"}))
        (home / "worker-runs" / f"transcript-{RUN}.jsonl").write_text(CLEAN_TALK + "\n")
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
            (p / "word" / "Brief.docx").write_bytes(live)
            files.append({"name": "Brief.docx", "file_id": LIVE_ID, "sha256": hashlib.sha256(live).hexdigest(),
                          "kind": "docx"})  # fmt: skip
        (p / "index.json").write_text(
            json.dumps({"matter": MATTER, "files": files, "pages_read": {}, "timezone": ZONE})
        )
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
    assert check == {"ok": True, "repeat": False, "sha256": [entry["sha256"]], "findings": [], "notes": []}
    assert entry["name"] == "Its Own Name.docx"  # the lead's name for it, kept
    # The folder is titled by the document's own name, never by an example's (another matter's) file name.
    assert entry["folder_name"].startswith("Its Own Name ") and entry["folder_name"].endswith("(Operator owed-1)")
    held = home / result_check.CHECKED / entry["sha256"] / entry["name"]
    assert held.is_file()  # checked/<sha256>/<name>: a stale copy can never stand in for the checked bytes


def test_a_quote_not_on_its_cited_page_fails(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    moved = [CLAIMS[0], {**CLAIMS[1], "page": 3}]  # the charge is on page 2, cited to page 3
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), moved), monkeypatch)
    _refused(end, seat, home)
    assert (
        said({"code": "quote_not_on_page", "claim": 1, "file": RECORDS, "page": 3, "fixable": True})
        in _check(home)["findings"]
    )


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
    assert _codes(home) == {"amount_not_cited"}


def test_a_changed_digit_in_a_date_of_the_document_fails(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    text = (GOOD_TEXT[0], "Plaintiff was seen on March 8, 2025.", GOOD_TEXT[2])
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*text), CLAIMS), monkeypatch)
    _refused(end, seat, home)
    assert "date_not_cited" in _codes(home)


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


def test_the_format_is_checked_against_the_examples_the_lead_pulled_for_its_kind(tmp_path, monkeypatch) -> None:
    """FALSIFIER: check against the row's laid-out examples only and a brief in the format of the firm's own
    examples the lead pulled is refused."""
    home = _home(tmp_path)
    good = _brief(*GOOD_TEXT)
    single = wordxml.with_xml(good, wordxml.read_xml(good).replace(docs.DOUBLE, SINGLE))
    pulled = voice_fake.lead(home, "mediation_brief") / "examples"  # the lead's library call, its voice beside
    (pulled / "Brief of another matter.docx").write_bytes(
        wordxml.with_xml(EXAMPLE, wordxml.read_xml(EXAMPLE).replace(docs.DOUBLE, SINGLE))
    )
    row = {**_row(), "document_class": "mediation_brief"}
    end, _seat = _stage(tmp_path, home, row, _new(tmp_path, single, CLAIMS), monkeypatch)
    assert end == handover_staged.ENDING, _check(home)


def test_a_file_named_docx_that_is_no_word_file_fails(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, b"not a word file, invented", CLAIMS), monkeypatch)
    _refused(end, seat, home)
    assert "not_a_word_file" in _codes(home)


def test_a_document_with_no_library_example_or_no_claims_is_the_leads_to_judge(tmp_path, monkeypatch) -> None:
    """The lead judges what it starts from and what it cites; code refuses neither (plan step 2.4)."""
    home = _home(tmp_path)
    (home / "inputs" / "examples" / "Mediation Brief.docx").unlink()
    end, _seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(GOOD_TEXT[0]), []), monkeypatch)
    assert end == handover_staged.ENDING, _check(home)


def test_a_demand_amount_not_admitted_fails(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    letter = (*GOOD_TEXT, "Future care is estimated at $9,900.00.")  # an amount no bill or claim quotes
    result = _new(tmp_path, _brief(*letter), CLAIMS, bills=BILLS)
    end, seat = _stage(tmp_path, home, _row("demand"), result, monkeypatch)
    _refused(end, seat, home)
    assert _codes(home) == {"amount_not_admitted"}
    (said,) = [f.get("say") for f in _check(home)["findings"]]
    # The lead is told which amounts first, then what to change, naming the lists the check reads.
    assert said.startswith("The letter states $9,900.00, which is not") and said.endswith(result_check.AMOUNT_SAY)
    assert said.count("$9,900.00") == 1 and "Take every amount" not in said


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


def test_a_demands_exhibit_copy_is_held_to_no_letter_rule(tmp_path, monkeypatch) -> None:
    """A demand filed with exhibits (a ledger copied as it is): the letter states the bills' total, the exhibit does
    not and is never asked to. FALSIFIER: hold every file of a demand to the letter's amount rules and a copy of
    the firm's own bills is refused for not stating code's total (2026-12-17)."""
    home = _home(tmp_path)
    two = [*BILLS, {**BILLS[0], "date": "April 9, 2025", "amount": "$310.00", "page": 3, "quote": "Charges: $310.00."}]
    letter = (*GOOD_TEXT, "The follow-up was billed at $310.00.", "The bills total $1,594.50.")
    result = _new(tmp_path, _brief(*letter), CLAIMS, bills=two)
    pdf = tmp_path / "worker" / "ledger copy.pdf"
    pdf.write_bytes(b"%PDF-1.4 invented")
    monkeypatch.setattr(result_check.exhibit_check, "page_texts", lambda data: ["Ledger: one visit, $77.25 paid."])
    result["files"].append({"path": str(pdf), "name": "Exhibit B - Bills.pdf", "folder_name": "Demand"})
    end, _seat = _stage(tmp_path, home, _row("demand"), result, monkeypatch)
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


def _two_files(home: Path, extra: dict[str, list[str]]) -> None:
    """More matter files beside the records, each a list of page texts; a name in ``walled`` is behind the wall."""
    p = home / "prepared"
    index = json.loads((p / "index.json").read_text())
    for i, (name, pages) in enumerate(extra.items()):
        text = "".join(f"=== {name} | page {n} ===\n{t}\n" for n, t in enumerate(pages, 1))
        (p / "text" / f"extra-{i}.txt").write_text(text, encoding="utf-8")
        index["files"].append({"name": name, "sha256": str(i) * 64, "pages": len(pages), "kind": "pdf",
                               "read": list(range(1, len(pages) + 1)), "no_text": [], "not_read": None,
                               "text": f"text/extra-{i}.txt", "walled": name.startswith("WALLED")})  # fmt: skip
    (p / "index.json").write_text(json.dumps(index))


def test_a_value_the_record_lacks_passes_only_where_a_kept_document_states_it(tmp_path, monkeypatch) -> None:
    """Root cause: a value the record had none for was read as a mismatch, so any claim number was refused. Built
    from a claim number in an insurer's email; this varies it to every record key, each written another way in the
    document than in the letter, and to a value only a walled file or no file gives."""
    home = _home(tmp_path)
    (home / "prepared" / "record.json").write_text(json.dumps({"claim_number": "", "insurer": None}))
    _two_files(home, {
        "Adjuster email.pdf": ["From the adjuster: our claim # QX-70214-7 for Lindell Casualty, loss of 06/14/2024."],
        "WALLED notes.pdf": ["Internal: claim RR-11873 was the first number given."],
    })  # fmt: skip
    prep = result_check.prepared(home)
    assert prep is not None
    good = "Claim Number: QX-70214-7\nInsurer: Lindell Casualty\nDate of Incident: June 14, 2024"
    assert result_check._record_findings("L.docx", good, prep) == []
    wrong = "Claim No. QX-70214\nInsurer: Lindell Mutual\nDate of loss: June 15, 2024"
    assert {f["code"] for f in result_check._record_findings("L.docx", wrong, prep)} == {
        "claim_number_not_record", "insurer_not_record", "date_of_loss_not_record"}  # fmt: skip
    walled = "Claim #: RR-11873"
    assert [f["code"] for f in result_check._record_findings("L.docx", walled, prep)] == ["claim_number_not_record"]
    # Through the whole check: the demand letter with the number only the insurer's email gives is staged.
    letter = (*GOOD_TEXT, "Claim No.: QX-70214-7")
    result = _new(tmp_path, _brief(*letter), CLAIMS, bills=BILLS)
    end, _seat = _stage(tmp_path, home, _row("demand"), result, monkeypatch)
    assert end == handover_staged.ENDING, _check(home)


def test_one_files_bills_added_up_pass_and_no_other_sum_does(tmp_path, monkeypatch) -> None:
    """Root cause: only single bills and the grand total were admitted, so a provider's total added up from its own
    ledger's charges was refused. Built from a ledger whose pages each print a charge; this varies it to three
    charges in one file beside another file's bill, and holds a part of the file and a sum across files."""
    home = _home(tmp_path)
    ledger = "Northgate Therapy ledger.pdf"
    _two_files(home, {ledger: ["Charge $120.00.", "Charge $45.50.", "Charge $310.25."]})
    bills = [*BILLS] + [{"amount": a, "file": ledger, "page": n, "quote": f"Charge {a}."}
                        for n, a in enumerate(("$120.00", "$45.50", "$310.25"), 1)]  # fmt: skip
    base = (*GOOD_TEXT, "The bills total $1,760.25.")
    for said, ok in (("Northgate Therapy billed $475.75.", True), ("Two visits came to $165.50.", False),
                     ("Together they came to $1,404.50.", False)):  # fmt: skip
        result = _new(tmp_path, _brief(*base, said), CLAIMS, bills=bills)
        end, _seat = _stage(tmp_path, home, _row("demand"), result, monkeypatch)
        if ok:
            assert end == handover_staged.ENDING, _check(home)
        else:
            assert end == handover_from_worker.CHECK_FAILED and _codes(home) == {"amount_not_admitted"}, said


def _revision(tmp_path: Path, base: bytes, after: bytes) -> tuple[Path, dict[str, Any]]:
    home = _home(tmp_path, live=base)
    path = tmp_path / "worker" / "Brief.docx"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(after)
    return home, {"form": "revision", "files": [{"path": str(path), "revises": "Brief.docx"}], "claims": []}


def _single(data: bytes) -> bytes:
    return wordxml.with_xml(data, wordxml.read_xml(data).replace(docs.DOUBLE, SINGLE))


def test_a_format_only_revision_is_told_once_then_staged_and_code_names_its_base(tmp_path, monkeypatch) -> None:
    good = _brief(*GOOD_TEXT)
    home, result = _revision(tmp_path, _single(good), good)  # single spaced restyled to the firm's double
    end, seat = _stage(tmp_path, home, _asked(), result, monkeypatch)
    _refused(end, seat, home)
    assert _codes(home) == {"body_words_unchanged"}
    end, seat = _stage(tmp_path, home, _asked(), result, monkeypatch)  # the lead's word that it is what was asked
    assert end == handover_staged.ENDING, _check(home)
    entry = _held(home)
    assert entry["file_id"] == LIVE_ID and entry["base_sha256"] == hashlib.sha256(_single(good)).hexdigest()
    assert "file_version" not in seat.ops  # held by the staged seat, never sent
    result["files"][0] |= {"file_id": "some-id-the-worker-made-up"}  # an id no live file has: no base to revise
    end, seat = _stage(tmp_path, home, _asked(), result, monkeypatch)
    _refused(end, seat, home)
    assert _codes(home) == {"revise_base_not_fetched"}


def test_a_words_revision_is_swept_only_on_its_changed_lines(tmp_path, monkeypatch) -> None:
    base = _brief(*GOOD_TEXT, "Treated by Dr. Ines Calloway on March 3, 2025.")  # not claimed: the firm's own words
    home, result = _revision(tmp_path, base, _brief(*GOOD_TEXT, "Treated by Dr. Ines Calloway on March 3, 2025.",
                                                    "Plaintiff asks for $1,284.50."))  # fmt: skip
    end, _seat = _stage(tmp_path, home, _asked(), result, monkeypatch)
    assert end == handover_staged.ENDING, _check(home)
    home2, result = _revision(tmp_path / "2", base, _brief(*GOOD_TEXT, "Treated by Dr. Ines Calloway on March 3, 2025.",
                                                           "Plaintiff asks for $7,000.00."))  # fmt: skip
    end, seat = _stage(tmp_path, home2, _asked(), result, monkeypatch)
    _refused(end, seat, home2)
    assert _check(home2)["findings"] == [said({"code": "amount_not_cited", "file": "Brief.docx", "part": "body",
                                               "paragraph": 5, "fixable": True})]  # fmt: skip


def test_a_row_with_no_prepared_matter_runs_the_file_checks_only(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path, prepared=False)
    row = {**_row(), "reason": "stopped_job"}
    end, _seat = _stage(tmp_path, home, row, _new(tmp_path, _brief(*GOOD_TEXT)), monkeypatch)
    assert end == handover_staged.ENDING
    assert _check(home)["ok"] is True and _check(home)["skipped"] == ["document_sweep"]


def test_a_request_on_a_matter_nothing_prepared_is_checked_on_its_files(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path, prepared=False, runs=False)
    end, _seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), monkeypatch)
    assert end == handover_staged.ENDING and _check(home)["skipped"] == ["document_sweep"]


def test_a_failed_check_clears_the_last_staged_result(tmp_path, monkeypatch) -> None:
    """A worker sent back whose new result fails leaves nothing staged from its last one."""
    home = _home(tmp_path)
    end, _seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), monkeypatch)
    assert end == handover_staged.ENDING and (home / "staged").exists()
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*DIGIT_TEXT), CLAIMS), monkeypatch)
    _refused(end, seat, home)


def test_the_same_findings_twice_are_marked_repeat(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    bad = _new(tmp_path, _brief(*DIGIT_TEXT), CLAIMS)
    _stage(tmp_path, home, _row(), bad, monkeypatch)
    assert _check(home)["repeat"] is False
    _stage(tmp_path, home, _row(), bad, monkeypatch)
    assert _check(home)["repeat"] is True


def test_the_cli_prints_check_failed_and_exits_nonzero(tmp_path, monkeypatch, capsys) -> None:
    home = _home(tmp_path)
    result = tmp_path / "result.json"
    result.write_text(json.dumps(_new(tmp_path, _brief(*DIGIT_TEXT), CLAIMS)))
    monkeypatch.setenv("OPS_INBOX", str(tmp_path / "inbox"))
    seat = Seat(_row())
    import document_deliverables.support.seat_calls as seat_calls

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


def test_the_replay_counts_refusals_over_past_documents(tmp_path, capsys, monkeypatch) -> None:
    folder = tmp_path / "replay"
    home = _home(folder)
    for part in ("prepared", "inputs"):
        (home / part).rename(folder / part)
    (folder / "documents").mkdir()
    (folder / "documents" / "Accepted.docx").write_bytes(_brief(*GOOD_TEXT, "Seen by Dr. Ines Calloway."))
    (folder / "documents" / "Off.docx").write_bytes(_brief(*GOOD_TEXT, "Billed $7,000.00."))
    (folder / "documents" / "Broken.docx").write_bytes(_brief(*GOOD_TEXT))
    real = result_check.run

    def breaks_on_one(home: Path, row: dict[str, Any], result: dict[str, Any], **kw: Any) -> result_check.Checked:
        if result["files"][0]["name"] == "Broken.docx":
            raise RuntimeError("invented")
        return real(home, row, result, **kw)

    monkeypatch.setattr(result_check, "run", breaks_on_one)
    assert result_check.main(["replay", str(folder)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "documents 3 refused 1 crashed 1" and "amount_not_cited 1" in out


def test_a_name_no_source_gives_is_a_note_and_a_citation_is_nothing(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    cites = "Liability is clear (Code Civ. Proc., § 998; Howell v. Hamilton Meats &amp; Provisions, Inc. (2011) 52 Cal.4th 541)."
    named = "Plaintiff was treated by Dr. Okonkwo."
    result = _new(tmp_path, _brief(*GOOD_TEXT, cites, named), CLAIMS)
    end, _seat = _stage(tmp_path, home, _row(), result, monkeypatch)
    assert end == handover_staged.ENDING, _check(home)  # a name is for the agent to judge, never a refusal
    assert _check(home)["notes"] == [said({"code": "name_not_cited", "file": _held(home)["name"], "part": "body",
                                           "paragraph": 5})]  # fmt: skip


def _asked(**more: Any) -> dict[str, Any]:
    """A row that delivered the firm's Brief.docx: the one file a revision may replace."""
    return _row(delivered=[{"file_id": LIVE_ID, "name": "Brief.docx"}], **more)


def test_a_revision_made_from_a_copy_that_is_not_the_live_one_is_refused(tmp_path, monkeypatch) -> None:
    good = _brief(*GOOD_TEXT)
    home, result = _revision(tmp_path, _single(good), good)
    result["files"][0]["base_sha256"] = "f" * 64  # the bytes the worker edited are not the live copy
    end, seat = _stage(tmp_path, home, _asked(), result, monkeypatch)
    _refused(end, seat, home)
    assert _check(home)["findings"] == [said({"code": "base_not_live", "file": "Brief.docx", "fixable": True})]


def test_an_unchanged_result_is_refused_again_after_the_newer_copy_is_fetched_again(tmp_path: Path) -> None:
    """The lead states the copy it worked from; the client saves another; the refusal starts the work over, and the
    next fetch begins a new record, which must not make the same old work pass. FALSIFIER: let the record alone
    decide and the second round passes."""
    home = _home(tmp_path)
    theirs, newer = _brief(*GOOD_TEXT), _brief(*GOOD_TEXT, "The client's own new sentence.")
    held = home / row_tools.CASE_FILES / "files" / "f-1 Brief.docx"

    def fetch(data: bytes) -> str:
        held.parent.mkdir(parents=True, exist_ok=True)
        held.write_bytes(data)
        first_copy.keep(home, "f-1", hashlib.sha256(data).hexdigest())
        return hashlib.sha256(data).hexdigest()

    path = tmp_path / "edited.docx"
    path.write_bytes(_brief(*GOOD_TEXT, "Ours."))
    result = {"form": "revision", "files": [{"path": str(path), "file_id": "f-1", "base_sha256": fetch(theirs)}]}
    for _round in range(2):
        now = fetch(newer)
        result_check.run(home, _row(), result, owed="owed-1")
        assert "base_not_live" in _codes(home) and not held.exists()
    result["files"][0]["base_sha256"] = fetch(newer)
    path.write_bytes(_brief(*GOOD_TEXT, "The client's own new sentence.", "Ours."))  # done again
    result_check.run(home, _row(), result, owed="owed-1")
    assert "base_not_live" not in _codes(home) and held.exists()


def test_a_stop_before_the_refusal_is_saved_gives_the_same_refusal_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Killed once the work was marked to start over, asked again: the same refusal for both files, the one the client
    never changed too, and the work done again from the copies fetched then passes. FALSIFIER: leave ``marked`` out of
    ``resolve`` and the restart says revise_base_not_fetched."""
    home, copies = _home(tmp_path), tmp_path / "workrunner" / "owed-1" / row_tools.CASE_FILES / "files"
    copies.mkdir(parents=True)

    def fetch(fid: str, *words: str) -> None:
        data = _brief(*GOOD_TEXT, fid, *words)
        (copies / f"{fid} {fid}.docx").write_bytes(data)
        first_copy.keep(home, fid, hashlib.sha256(data).hexdigest())

    result: dict[str, Any] = {"form": "revision", "files": []}
    for fid in ("f-1", "f-2"):
        fetch(fid)
        (tmp_path / f"{fid}.docx").write_bytes(_brief(*GOOD_TEXT, fid, "Ours."))
        result["files"].append({"path": str(tmp_path / f"{fid}.docx"), "file_id": fid})
    fetch("f-1", "Theirs.")  # the client changed the first of the two

    def killed(*_a: Any, **_k: Any) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
        m.setattr(result_check, "_file_checks", killed)
        m.setattr(result_check, "_written", killed)
        result_check.run(home, _row(), result, owed="owed-1")
    assert not list(copies.iterdir()) and not (home / result_check.CHECK_JSON).exists()

    def codes() -> list[str]:
        result_check.run(home, _row(), result, owed="owed-1")
        return [f["code"] for f in _check(home)["findings"] if f["code"].startswith(("base_", "revise_"))]

    assert codes() == ["base_not_live"] * 2
    fetch("f-1", "Theirs.")
    fetch("f-2")
    (tmp_path / "f-1.docx").write_bytes(_brief(*GOOD_TEXT, "f-1", "Theirs.", "Ours."))
    assert codes() == []


@pytest.mark.parametrize("recorded", ["", "a" * 64])
def test_a_dry_count_over_a_saved_revision_leaves_its_files_and_counts_it(tmp_path: Path, recorded: str) -> None:
    """A home saved before the record was kept has none; one whose record names another copy is only looked at too.
    FALSIFIER: the dry counts without ``replay`` counted no document and, before, deleted the fetched copy."""
    from document_deliverables.support import check_dry, verify_dry

    home, result = _plain_named(tmp_path, _brief(*GOOD_TEXT, "The visit was on a Tuesday."))
    record = first_copy.path(home, "f-plain-1")
    record.write_text(recorded) if recorded else record.unlink()
    (home / "row.json").write_text(json.dumps(_row()))
    before = {p: p.read_bytes() for p in (home / row_tools.CASE_FILES).rglob("*") if p.is_file()}
    ctx = check_dry._ctx(home, result)
    assert ctx is not None and [f.file_id for f in ctx.files] == ["f-plain-1"]
    assert "documents 1" in verify_dry.dry(home, result)
    assert {p: p.read_bytes() for p in (home / row_tools.CASE_FILES).rglob("*") if p.is_file()} == before


def test_a_format_only_revision_is_read_on_the_bytes_that_are_held(tmp_path, monkeypatch) -> None:
    """The filing scrub's bytes are compared with the live file: a scrub that undoes the restyle leaves nothing to file."""
    good = _brief(*GOOD_TEXT)
    home, result = _revision(tmp_path, _single(good), good)
    real = result_check.flow.checks_for

    def undoing(*a: Any) -> Any:
        return dataclasses.replace(real(*a), ready=_single)

    monkeypatch.setattr(result_check.flow, "checks_for", undoing)
    end, seat = _stage(tmp_path, home, _asked(), result, monkeypatch)
    _refused(end, seat, home)
    assert _codes(home) >= {"conform_nothing_restyled"}


def test_a_revision_of_the_live_file_the_lead_names_is_filed_whatever_the_request_calls_it(
    tmp_path, monkeypatch
) -> None:
    """The lead judges which file the firm meant: a live file it names by id is revised, named in the request or not.
    FALSIFIER (origin/main): ``revise_target_not_requested`` refused it unless the request spelled the file name."""
    live = _brief("FIRM PLEADING", "Plaintiff was seen on March 3, 2025.")
    home = _home(tmp_path, live=live)
    path = tmp_path / "w.docx"
    path.write_bytes(
        _brief("FIRM PLEADING", "Plaintiff was seen on March 3, 2025.", "The visit was billed at $1,284.50.")
    )
    result = {"form": "revision", "files": [{"path": str(path), "file_id": LIVE_ID}], "claims": CLAIMS}
    end, _seat = _stage(tmp_path, home, _row(), result, monkeypatch)
    assert end == handover_staged.ENDING, _check(home)
    entry = _held(home)
    assert entry["file_id"] == LIVE_ID and entry["name"] == "Brief.docx"  # the live file's own name


def test_a_revision_of_no_live_file_is_refused(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    path = tmp_path / "worker" / "Other.docx"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(_brief(*GOOD_TEXT))
    result = {"form": "revision", "files": [{"path": str(path), "file_id": "not-a-live-file"}], "claims": CLAIMS}
    end, seat = _stage(tmp_path, home, _row(), result, monkeypatch)
    _refused(end, seat, home)
    assert _codes(home) == {"revise_base_not_fetched"}  # the lead fetches it (row_tools fetch) and tries again


def test_two_live_files_of_one_name_are_never_guessed_between(tmp_path, monkeypatch) -> None:
    good = _brief(*GOOD_TEXT)
    home, result = _revision(tmp_path, _single(good), good)
    row = _row(delivered=[{"file_id": "b0b1b2b3b4b5b6b7b8b9babb", "name": "Brief.docx"}])
    end, seat = _stage(tmp_path, home, row, result, monkeypatch)
    _refused(end, seat, home)
    assert _codes(home) == {"ambiguous_revise_target"}


def test_a_crash_in_the_check_leaves_check_json_failed_and_nothing_staged(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    end, _seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), monkeypatch)
    assert end == handover_staged.ENDING

    def broken(*a: Any, **k: Any) -> Any:
        raise RuntimeError("invented")

    monkeypatch.setattr(result_check, "resolve", broken)
    with pytest.raises(RuntimeError):
        _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), monkeypatch)
    assert not (home / handover_staged.OUT).exists()
    crashed = said({"code": "check_crashed", "fixable": False})
    assert _check(home)["findings"] == [crashed] and _check(home)["ok"] is False


def test_a_stage_never_runs_while_the_finish_holds_the_rows_lock(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    with open(home / handover_from_worker.STAGE_LOCK, "a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), monkeypatch)
    assert end == "stage_busy" and seat.ops == [] and not (home / result_check.CHECK_JSON).exists()


@pytest.mark.parametrize(("form", "code"), [("draft", "form_unknown")])
def test_a_result_of_no_known_form_fails(tmp_path, monkeypatch, form, code) -> None:
    home = _home(tmp_path)
    result = {**_new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), "form": form}
    end, seat = _stage(tmp_path, home, _row(), result, monkeypatch)
    _refused(end, seat, home)
    assert code in _codes(home)


def test_an_answer_is_swept_like_a_document(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    result = {"form": "answer", "files": [], "claims": CLAIMS, "answer": ["She was seen on July 9, 2024."]}
    end, seat = _stage(tmp_path, home, _row(), result, monkeypatch)
    _refused(end, seat, home)
    assert _check(home)["findings"] == [said({"code": "answer_not_cited", "answer": 0, "fixable": True})]


def test_a_highlighted_value_is_swept_and_only_a_placeholder_is_not(tmp_path, monkeypatch) -> None:
    def marked(text: str) -> str:
        return f'<w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t xml:space="preserve">{text}</w:t></w:r>'

    home = _home(tmp_path)
    data = docs.docx("".join(docs.para(docs.run(line)) for line in GOOD_TEXT) + docs.para(marked("[CLIENT NAME]")))
    end, _seat = _stage(tmp_path, home, _row(), _new(tmp_path, data, CLAIMS), monkeypatch)
    assert end == handover_staged.ENDING, _check(home)
    data = docs.docx("".join(docs.para(docs.run(line)) for line in GOOD_TEXT) + docs.para(marked("Billed $98,000.00.")))
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, data, CLAIMS), monkeypatch)
    _refused(end, seat, home)
    assert _codes(home) == {"amount_not_cited"}


def _with_footer(data: bytes, text: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as old, zipfile.ZipFile(buf, "w") as new:
        for item in old.infolist():
            new.writestr(item, old.read(item.filename))
        new.writestr("word/footer1.xml", '<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                     f"{docs.para(docs.run(text))}</w:ftr>")  # fmt: skip
    return buf.getvalue()


def test_a_footer_is_swept_and_its_finding_names_the_part(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    data = _with_footer(_brief(*GOOD_TEXT), "Served July 9, 2024.")
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, data, CLAIMS), monkeypatch)
    _refused(end, seat, home)
    (found,) = _check(home)["findings"]
    assert (found["code"], found["part"], found["paragraph"]) == ("date_not_cited", "footer", 1)


@pytest.mark.parametrize(
    "line",
    ["Executed on this 5th day of January, 2026.", "She was seen again on May 4.",
     "Damages of one hundred thousand dollars are owed."],
)  # fmt: skip
def test_dates_in_words_days_with_no_year_and_amounts_in_words_are_read(tmp_path, monkeypatch, line) -> None:
    home = _home(tmp_path)
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT, line), CLAIMS), monkeypatch)
    _refused(end, seat, home)
    assert _codes(home) & {"date_not_cited", "amount_not_cited"}


def test_the_sum_of_cited_amounts_passes(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    claims = [*CLAIMS, {"text": "$310.00", "file": RECORDS, "page": 3, "quote": "Charges: $310.00."}]
    letter = (*GOOD_TEXT, "The follow-up was billed at $310.00.", "Together the bills come to $1,594.50.")
    end, _seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*letter), claims), monkeypatch)
    assert end == handover_staged.ENDING, _check(home)


def test_a_name_only_in_the_firms_examples_is_a_note_unless_every_example_has_it(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    (home / "inputs" / "examples" / "Mediation Brief 2.docx").write_bytes(
        _brief("MEDIATION BRIEF", "Our last client was treated by Dr. Quorra.", "Its second paragraph.")
    )
    line = "Plaintiff was then treated by Dr. Quorra."
    end, _seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT, line), CLAIMS), monkeypatch)
    assert end == handover_staged.ENDING, _check(home)
    assert [n["code"] for n in _check(home)["notes"]] == ["only_in_example"]


def test_a_cite_to_a_walled_file_fails_and_is_never_a_source(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    index = json.loads((home / "prepared" / "index.json").read_text())
    index["files"][0]["walled"] = True
    (home / "prepared" / "index.json").write_text(json.dumps(index))
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), monkeypatch)
    _refused(end, seat, home)
    assert "cite_walled" in _codes(home) and "amount_not_cited" in _codes(home)


def test_a_bill_amount_compares_in_cents_and_a_bill_twice_fails(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    inside = [{**BILLS[0], "amount": "284.50"}]  # "284.50" is inside "$1,284.50", but it is not that amount
    end, seat = _stage(tmp_path, home, _row("demand"), _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS, bills=inside),
                       monkeypatch)  # fmt: skip
    _refused(end, seat, home)
    assert "value_not_in_quote" in _codes(home)
    twice = [BILLS[0], {**BILLS[0], "amount": "1,284.50"}]
    end, seat = _stage(tmp_path, home, _row("demand"), _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS, bills=twice),
                       monkeypatch)  # fmt: skip
    _refused(end, seat, home)
    assert "bill_duplicate" in _codes(home)


def test_a_file_that_is_no_word_file_is_filed_as_the_lead_made_it(tmp_path, monkeypatch) -> None:
    """A PDF keeps its own name, type and folder, with no Word check on it.
    FALSIFIER (origin/main): ``not_a_docx`` refused every file that was not a Word file."""
    home = _home(tmp_path)
    path = tmp_path / "worker" / "brief.pdf"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(b"%PDF-1.4 invented")
    # Its one page, as a PDF reader would give it: a photograph log names no patient.
    monkeypatch.setattr(result_check.exhibit_check, "page_texts", lambda data: ["Photograph 1: the intersection."])
    files = [{"path": str(path), "name": "Scene Photographs.pdf", "folder_name": "Photographs"}]
    result = {"form": "new_document", "files": files, "claims": CLAIMS}
    end, _seat = _stage(tmp_path, home, _row(), result, monkeypatch)
    assert end == handover_staged.ENDING, _check(home)
    entry = _held(home)
    assert (entry["name"], entry["folder_name"]) == ("Scene Photographs.pdf", "Photographs")


def test_a_full_number_in_a_filed_sheet_is_the_leads_to_judge_and_in_a_word_file_refused(tmp_path, monkeypatch) -> None:
    """FALSIFIER: refuse every file with a number and a record the firm keeps one in cannot be filed; note none
    and the lead never sees it."""
    home = _home(tmp_path)
    path = tmp_path / "worker" / "bills.csv"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(b"name,ssn\ninvented,123-45-6789\n")
    files = [{"path": str(path), "name": "Bills.csv", "folder_name": "Bills"}]
    end, _seat = _stage(tmp_path, home, _row(), {"form": "new_document", "files": files, "claims": CLAIMS}, monkeypatch)
    assert end == handover_staged.ENDING, _check(home)
    assert said({"code": "ssn_in_file", "file": "Bills.csv"}) in _check(home)["notes"]


def test_a_renamed_attorney_copy_is_revised_by_its_file_id(tmp_path, monkeypatch) -> None:
    """The attorney renamed and edited our draft: the lead names the live file by id, fetched by row_tools, and that
    file's own bytes are the base and its own name is filed. FALSIFIER: match by the name we gave and no base is found.
    """
    good = _brief(*GOOD_TEXT)
    home = _home(tmp_path)
    fetched = home / row_tools.CASE_FILES / "files"
    fetched.mkdir(parents=True)
    (fetched / "f-renamed-1 Brief FINAL edits.docx").write_bytes(_single(good))
    first_copy.keep(home, "f-renamed-1", hashlib.sha256(_single(good)).hexdigest())
    path = tmp_path / "worker" / "edited.docx"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(good)
    result = {"form": "revision", "files": [{"path": str(path), "file_id": "f-renamed-1"}], "claims": []}
    _stage(tmp_path, home, _row(), result, monkeypatch)  # only the look changed: told once
    end, _seat = _stage(tmp_path, home, _row(), result, monkeypatch)
    assert end == handover_staged.ENDING, _check(home)
    entry = _held(home)
    assert (entry["file_id"], entry["name"]) == ("f-renamed-1", "Brief FINAL edits.docx")
    assert entry["base_sha256"] == hashlib.sha256(_single(good)).hexdigest()


def test_a_quote_on_a_page_no_route_saved_is_a_note_and_one_the_lead_read_is_checked(tmp_path, monkeypatch) -> None:
    """A claim on a file prepare never read: unchecked, told to the lead, never refused; once ``row_tools read``
    saved that page, the quote is held to it. FALSIFIER (origin/main): every claim needed prepare's index."""
    home = _home(tmp_path, prepared=False)
    claim = [{"text": "March 3, 2025", "file": "Clinic Notes.pdf", "page": 2, "quote": "seen on March 3, 2025"}]
    result = _new(tmp_path, _brief(*GOOD_TEXT), claim)
    end, _seat = _stage(tmp_path, home, _row(), result, monkeypatch)
    assert end == handover_staged.ENDING, _check(home)
    assert _check(home)["notes"] == [
        said({"code": "quote_unchecked", "claim": 0, "file": "Clinic Notes.pdf", "page": 2})
    ]
    (home / "pages" / "f-5").mkdir(parents=True)
    (home / "pages" / "f-5" / "2.txt").write_text("=== Clinic Notes.pdf | page 2 ===\nNothing on that day.\n")
    end, seat = _stage(tmp_path, home, _row(), result, monkeypatch)
    _refused(end, seat, home)
    assert _codes(home) == {"quote_not_on_page"}


def test_the_reply_names_every_file_filed_and_carries_no_full_ssn(tmp_path, monkeypatch) -> None:
    """The reply is the only announcement of a filed document: one it does not name is refused by name, before
    anything is held; a full Social Security number in the reply or a Word file is refused."""
    home = _home(tmp_path)
    result = _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS, message="Attached is the brief you asked for.")
    end, seat = _stage(tmp_path, home, _row(), result, monkeypatch)
    _refused(end, seat, home)
    assert _check(home)["findings"] == [
        said({"code": "reply_misses_file", "file": "Its Own Name.docx", "fixable": True})
    ]
    result["message"] = "Its Own Name is filed. SSN 123-45-6789."
    end, seat = _stage(tmp_path, home, _row(), result, monkeypatch)
    _refused(end, seat, home)
    assert _codes(home) == {"ssn_in_message"}
    result["message"] = "Its Own Name is filed in the matter."
    end, _seat = _stage(tmp_path, home, _row(), result, monkeypatch)
    assert end == handover_staged.ENDING, _check(home)
    leaked = _new(tmp_path, _brief(*GOOD_TEXT, "SSN 123-45-6789."), CLAIMS, message="Its Own Name is filed.")
    end, seat = _stage(tmp_path, home, _row(), leaked, monkeypatch)
    _refused(end, seat, home)
    assert "ssn_in_file" in _codes(home)


def test_a_finding_in_a_changed_paragraph_is_no_repeat(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*DIGIT_TEXT), CLAIMS), monkeypatch)
    moved = (*GOOD_TEXT, "And again $1,284.60.")  # the same code, another paragraph
    _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*moved), CLAIMS), monkeypatch)
    assert _check(home)["repeat"] is False


def test_a_date_at_an_offset_the_firms_example_shows_passes(tmp_path, monkeypatch) -> None:
    import datetime as dt

    home = _home(tmp_path)
    (home / "inputs" / "examples" / "Mediation Brief.docx").write_bytes(
        _brief("MEDIATION BRIEF", "Dated January 4, 2020.", "Please answer by February 3, 2020.")
    )
    due = (result_check.rs.firm_today(ZONE) + dt.timedelta(days=30)).strftime("%B %-d, %Y")
    end, _seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT, f"Please answer by {due}."), CLAIMS),
                        monkeypatch)  # fmt: skip
    assert end == handover_staged.ENDING, _check(home)


def test_a_files_name_is_never_read_as_an_id_and_its_words() -> None:
    assert result_check.shown("Plaintiffs Responses.docx") == "Plaintiffs Responses.docx"
    assert result_check.shown("Defendants Responses.docx") == "Defendants Responses.docx"


def test_the_record_holds_a_claim_number_with_a_digit_the_first_date_and_the_insurer_either_way(tmp_path) -> None:
    prep_home = _home(tmp_path)
    (prep_home / "prepared" / "record.json").write_text(
        json.dumps({"claim_number": "CLM-55501", "insurer": "Harbor Mutual", "date_of_loss": "March 3, 2025"})
    )
    prep = result_check.prepared(prep_home)
    assert prep is not None
    good = "Claim No.: CLM-55501\nInsurer: Harbor Mutual Insurance Company\nDate of Loss: March 3, 2025; seen April 9, 2025"
    assert result_check._record_findings("L.docx", good, prep) == []
    bad = "Claim number: pending\nDate of loss: April 9, 2025 and March 3, 2025"
    assert [f["code"] for f in result_check._record_findings("L.docx", bad, prep)] == ["date_of_loss_not_record"]


def test_with_no_firm_timezone_the_date_written_is_never_the_machines(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    index = json.loads((home / "prepared" / "index.json").read_text())
    del index["timezone"]
    (home / "prepared" / "index.json").write_text(json.dumps(index))
    today = time.strftime("%B %-d, %Y")
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT, f"Dated {today}."), CLAIMS),
                       monkeypatch)  # fmt: skip
    _refused(end, seat, home)
    assert _codes(home) == {"date_not_cited"} and said({"code": "date_written_unchecked"}) in _check(home)["notes"]


def test_every_drafting_class_has_its_packs_format_check() -> None:
    """A class the drafting lane names (tasks/drafting/firm.py CLASSES) with no packs/law_ca/kinds folder would be
    filed with no format check of its kind: every one maps to a folder."""
    from tasks.drafting import firm

    kinds = Path(result_check.__file__).resolve().parents[2] / "packs" / "law_ca" / "kinds"
    missing = [c for c in firm.CLASSES if not (kinds / handover_job.row_kind({"document_class": c})).is_dir()]
    assert firm.CLASSES and missing == []


def test_a_revision_that_drops_a_paragraph_nobody_asked_to_drop_is_a_note(tmp_path, monkeypatch) -> None:
    """A reworded paragraph reads as dropped, so a drop is the agent's to judge, never a refusal."""
    base = _brief(*GOOD_TEXT, "Treated by Dr. Ines Calloway on March 3, 2025.")
    home, result = _revision(tmp_path, base, _brief(*GOOD_TEXT))
    end, _seat = _stage(tmp_path, home, _asked(), result, monkeypatch)
    assert end == handover_staged.ENDING, _check(home)
    assert _check(home)["notes"] == [said({"code": "base_text_removed", "file": "Brief.docx", "part": "body",
                                           "paragraph": 4})]  # fmt: skip
    home2, result = _revision(tmp_path / "2", base, _brief(*GOOD_TEXT))
    (home2 / "inputs" / "request").mkdir()
    (home2 / "inputs" / "request" / "request.txt").write_text(
        'Please take out "Treated by Dr. Ines Calloway on March 3, 2025." from the brief.'
    )
    end, _seat = _stage(tmp_path, home2, _asked(), result, monkeypatch)
    assert end == handover_staged.ENDING and _check(home2)["notes"] == []  # the request asked for it


def test_a_format_finding_refuses_once_and_its_repeat_passes_for_the_agent_to_judge(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    good = _brief(*GOOD_TEXT)
    single = wordxml.with_xml(good, wordxml.read_xml(good).replace(docs.DOUBLE, SINGLE))
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, single, CLAIMS), monkeypatch)
    _refused(end, seat, home)  # the first time it is the worker's to fix
    assert _codes(home) == {"format_differs"}
    end, _seat = _stage(tmp_path, home, _row(), _new(tmp_path, single, CLAIMS), monkeypatch)
    assert end == handover_staged.ENDING, _check(home)
    check = _check(home)
    assert check["ok"] is True and check["repeat"] is True and check["findings"] == []
    assert {n["code"] for n in check["notes"]} == {"format_differs"}


def test_a_repeat_with_more_than_format_still_refuses(tmp_path, monkeypatch) -> None:
    home = _home(tmp_path)
    good = _brief(*DIGIT_TEXT)
    single = wordxml.with_xml(good, wordxml.read_xml(good).replace(docs.DOUBLE, SINGLE))
    for _ in range(2):
        end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, single, CLAIMS), monkeypatch)
        _refused(end, seat, home)
    assert _check(home)["repeat"] is True and "format_differs" not in _codes(home)  # only the other refuses now
    assert "format_differs" in {n["code"] for n in _check(home)["notes"]}


def test_what_the_seat_would_refuse_after_filing_began_is_refused_before_anything_is_filed(
    tmp_path, monkeypatch
) -> None:
    """FALSIFIER: leave an answer with files, or files on a row with no case, to the seat and the finish stops part
    way: a document filed and no reply, or nothing filed after the check passed."""
    home = _home(tmp_path)
    answer = {**_new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), "form": "answer"}
    end, seat = _stage(tmp_path, home, _row(), answer, monkeypatch)
    _refused(end, seat, home)
    assert "answer_files_nothing" in _codes(home)
    home = _home(tmp_path / "b")
    end, seat = _stage(
        tmp_path, home, {**_row(), "matter_id": ""}, _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), monkeypatch
    )
    _refused(end, seat, home)
    assert "no_case_set_it_first_with_row_tools_matter" in _codes(home)


def _listed(home: Path, *names: str) -> None:
    """The matter's listing as ``row_tools list`` saves it: names without their extension, as the firm's system has them."""
    rows = [{"id": f"file-{i}", "name": n, "ext": ".docx", "updated": f"2026-01-0{i + 1}T00:00:00Z", "folder": "BRIEFS"}
            for i, n in enumerate(names)]  # fmt: skip
    (home / row_tools.CASE_FILES).mkdir(parents=True, exist_ok=True)
    (home / row_tools.CASE_FILES / "listing.json").write_text(json.dumps(rows))


def _named(result: dict[str, Any], name: str) -> dict[str, Any]:
    result["files"][0]["name"] = name
    return result


def test_a_later_draft_filed_as_a_new_file_is_refused_naming_the_file_it_revises(tmp_path, monkeypatch) -> None:
    """Each revision is a new version of the newest draft, so the folder keeps one copy (firm, 2026-12-18: four drafts
    sat side by side). FALSIFIER (origin/main): a "Revision 3" beside Revisions 1 and 2 was filed as a fourth file."""
    home = _home(tmp_path)
    _listed(home, "Draft - Opening Statement", "Draft - Opening Statement - Revision 1",
            "Draft - Opening Statement - Revision 2")  # fmt: skip
    result = _named(_new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), "Draft - Opening Statement - Revision 3.docx")
    end, seat = _stage(tmp_path, home, _row(), result, monkeypatch)
    _refused(end, seat, home)
    (found,) = [f for f in _check(home)["findings"] if f["code"] == "revision_filed_as_new"]
    assert found["reference"] == "Draft - Opening Statement - Revision 2.docx"  # the newest draft is the base
    assert '"file_id": "file-2"' in found["say"]


@pytest.mark.parametrize("name", ["Witness Outline (v2).docx", "Amended Witness Outline.docx"])
def test_any_mark_of_a_later_draft_is_a_revision(tmp_path, monkeypatch, name: str) -> None:
    home = _home(tmp_path)
    _listed(home, "Witness Outline")
    end, seat = _stage(tmp_path, home, _row(), _named(_new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), name), monkeypatch)
    _refused(end, seat, home)
    assert "revision_filed_as_new" in _codes(home)


@pytest.mark.parametrize(
    "name", ["Client Questions - 03-04-26.docx", "Witness Outline - attorney notes.docx", "Witness Outline.docx"]
)
def test_a_new_document_of_its_own_is_filed_beside_the_others(tmp_path, monkeypatch, name: str) -> None:
    """A second set's checklist dated another day, a draft's notes, or a file of the same name the lead made new, is its
    own document: only a name marked as a later draft is a revision."""
    home = _home(tmp_path)
    _listed(home, "Client Questions - 02-01-26", "Witness Outline")
    end, _seat = _stage(tmp_path, home, _row(), _named(_new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), name), monkeypatch)
    assert end == handover_staged.ENDING, _check(home)


def _plain_named(tmp_path: Path, body: bytes) -> tuple[Path, dict[str, Any]]:
    """A live Word file fetched under the name the practice system lists, which carries no extension."""
    home = _home(tmp_path)
    fetched = home / row_tools.CASE_FILES / "files"
    fetched.mkdir(parents=True)
    live = _single(_brief(*GOOD_TEXT))
    (fetched / "f-plain-1 Opening Statement - second draft").write_bytes(live)
    first_copy.keep(home, "f-plain-1", hashlib.sha256(live).hexdigest())
    path = tmp_path / "worker" / "edited.docx"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(body)
    return home, {"form": "revision", "files": [{"path": str(path), "file_id": "f-plain-1"}], "claims": []}


def test_a_revision_of_a_file_listed_without_its_extension_is_filed_and_checked_as_a_word_file(
    tmp_path, monkeypatch
) -> None:
    """The practice system lists names without extensions (2026-12-18: a brief's version refused as another kind of
    file, its Word checks skipped). FALSIFIER (origin/main): held as "... second draft", no extension."""
    home, result = _plain_named(tmp_path, _brief(*GOOD_TEXT, "The visit was on a Tuesday."))
    end, _seat = _stage(tmp_path, home, _row(), result, monkeypatch)
    assert end == handover_staged.ENDING, _check(home)
    assert _held(home)["name"] == "Opening Statement - second draft.docx"


def test_a_full_number_in_such_a_revision_is_refused_as_in_any_word_file(tmp_path, monkeypatch) -> None:
    home, result = _plain_named(tmp_path, _brief(*GOOD_TEXT, "Social Security number 078-05-1120."))
    end, seat = _stage(tmp_path, home, _row(), result, monkeypatch)
    _refused(end, seat, home)
    assert "ssn_in_file" in _codes(home)


def _voiceless(home: Path) -> None:
    """The row's layout as one made before the voice was handed with the library (before this release)."""
    for sub in ("", "pre_suit", "litigation"):
        for name in (voice_inputs.RECORD, voice_inputs.TEXT):
            (home / "inputs" / "examples" / sub / name).unlink(missing_ok=True)


def test_a_new_document_drafted_without_the_leads_library_is_refused_every_run_until_run_and_redrafted(
    tmp_path, monkeypatch
) -> None:
    """FALSIFIER: downgrade it to a note on the second run, as a format finding is, or accept the voice laid out with
    the row, and a lead that drafted without ``library`` (or --for another signer) has it filed."""
    home = _home(tmp_path)
    row = {**_row(), "document_class": "mediation_brief"}
    result = _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS)
    for _run in range(2):
        end, seat = _stage(tmp_path, home, row, result, monkeypatch)
        _refused(end, seat, home)
        assert _codes(home) == {result_format.VOICE_NOT_HELD}
    voice_fake.lead(home, "mediation_brief", ago_s=0.0)  # library run now: the draft was written before it
    end, seat = _stage(tmp_path, home, row, result, monkeypatch)
    _refused(end, seat, home)
    draft = Path(result["files"][0]["path"])
    draft.write_bytes(_brief(*GOOD_TEXT))  # written again, from the voice
    later = time.time() + 5
    os.utime(draft, (later, later))
    end, _seat = _stage(tmp_path, home, row, result, monkeypatch)
    assert end == handover_staged.ENDING, _check(home)


def test_a_new_document_beside_another_attorneys_examples_is_refused_until_library_takes_them_out(
    tmp_path, monkeypatch
) -> None:
    """The check holds whose example (library_lead.whose_findings), wired into the check. FALSIFIER: leave it out of
    result_check and a row whose claim copies of another attorney's paper stayed is filed."""
    home = _home(tmp_path)
    row = {**_row(), "document_class": "mediation_brief"}
    folder = voice_fake.lead(home, "mediation_brief", "ann roe")
    record = {"attorney": {"key": "ann roe"}, "examples": [{"name": "example - any set - ann roe - 1.docx",
              "set_type": None, "tier": "attorney"}]}  # fmt: skip
    (folder / "examples" / "choice.json").write_text(json.dumps(record))
    other = home / "inputs" / "examples" / "example - any set - kit moss - 9.docx"
    other.write_bytes(_brief(*GOOD_TEXT))
    result = _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS)
    end, seat = _stage(tmp_path, home, row, result, monkeypatch)
    _refused(end, seat, home)
    assert library_lead.PRESENT in _codes(home)
    other.unlink()
    end, _seat = _stage(tmp_path, home, row, result, monkeypatch)
    assert library_lead.PRESENT not in _codes(home), _check(home)


def test_a_row_laid_out_before_the_voice_was_kept_is_filed_as_before(tmp_path, monkeypatch) -> None:
    """FALSIFIER: judge a row with no voice anywhere, and every row claimed before this release is refused for ever."""
    home = _home(tmp_path)
    _voiceless(home)
    row = {**_row(), "document_class": "mediation_brief"}
    end, _seat = _stage(tmp_path, home, row, _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), monkeypatch)
    assert end == handover_staged.ENDING, _check(home)


def test_a_revision_and_a_new_cover_letter_of_a_row_with_no_kind_are_held_to_no_voice(tmp_path, monkeypatch) -> None:
    good = _brief(*GOOD_TEXT)
    home, result = _revision(tmp_path, good, _brief(*GOOD_TEXT, "One more line."))
    end, _seat = _stage(tmp_path, home, {**_asked(), "document_class": "mediation_brief"}, result, monkeypatch)
    assert result_format.VOICE_NOT_HELD not in _codes(home), _check(home)
    bare = _home(tmp_path / "bare")
    letter = _new(tmp_path / "bare", _brief(*GOOD_TEXT), CLAIMS)
    letter["files"][0]["name"] = "Cover Letter.docx"
    end, _seat = _stage(tmp_path / "bare", bare, _row(), letter, monkeypatch)
    assert end == handover_staged.ENDING, _check(bare)


# The independent read (result_verify.py), wired in last. A stand-in module is put where the lazy import finds it, so
# these tests hold the wiring alone, whatever the real reader answers.
DIFFERS = {"code": "fact_differs_from_page", "file": "Its Own Name.docx", "paragraph": 3, "reference": RECORDS,
           "page": 2, "what": "amount", "say": "Correct it to what the page prints, cite the page, or take it out."}  # fmt: skip


def _reader(monkeypatch, *, on: bool = True, answer: Any = None, crash: bool = False) -> list[dict[str, Any]]:
    import sys
    import types

    import document_deliverables.support

    calls: list[dict[str, Any]] = []
    fake = types.ModuleType("document_deliverables.support.result_verify")

    def check(home: Path, row: Any, result: Any, files: Any, saved: Any, good: Any, bases: Any, *, replay: bool,
              asked: list[int] | None = None) -> Any:  # fmt: skip
        if asked is not None:
            asked.append(1)  # the fake read its one item
        calls.append({"home": home, "row": row, "result": result, "files": files, "saved": saved, "good": good,
                      "bases": bases, "replay": replay})  # fmt: skip
        if crash:
            raise RuntimeError("invented fault inside the reader")
        return answer if answer is not None else ([], [], [])

    fake.enabled = lambda: on  # type: ignore[attr-defined]
    fake.check = check  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "document_deliverables.support.result_verify", fake)
    monkeypatch.setattr(document_deliverables.support, "result_verify", fake, raising=False)
    return calls


def test_a_statement_the_readers_find_differs_from_its_page_is_refused(tmp_path, monkeypatch) -> None:
    """FALSIFIER: drop the call before ``_written`` and a paid amount stated as billed is filed."""
    from document_deliverables.support.result_cites import Saved

    calls = _reader(monkeypatch, answer=([{**DIFFERS, "fixable": True}], [], []))
    home = _home(tmp_path)
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), monkeypatch)
    _refused(end, seat, home)
    assert {**DIFFERS, "fixable": True} in _check(home)["findings"]
    (call,) = calls
    assert call["replay"] is False and isinstance(call["saved"], Saved)
    assert [f.name for f in call["files"]] == ["Its Own Name.docx"]
    assert [c["text"] for c in call["good"]["claims"]] == ["March 3, 2025", "$1,284.50"]  # the claims that held


def test_the_reader_is_never_asked_about_a_document_already_refused(tmp_path, monkeypatch) -> None:
    calls = _reader(monkeypatch)
    home = _home(tmp_path)
    moved = [CLAIMS[0], {**CLAIMS[1], "page": 3}]
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), moved), monkeypatch)
    _refused(end, seat, home)
    assert calls == []


def test_switched_off_the_reader_is_not_asked_and_the_check_is_as_before(tmp_path, monkeypatch) -> None:
    calls = _reader(monkeypatch, on=False, answer=([{**DIFFERS}], [], []))
    home = _home(tmp_path)
    end, _seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), monkeypatch)
    assert end == handover_staged.ENDING, _check(home)
    assert calls == [] and _check(home) == {
        "ok": True, "repeat": False, "sha256": [_held(home)["sha256"]], "findings": [], "notes": []}  # fmt: skip


def test_a_reading_that_could_not_be_had_holds_nothing_and_is_not_the_leads(tmp_path, monkeypatch) -> None:
    """FALSIFIER: end it ``check_failed`` and the monitor resumes the lead to fix a document with nothing wrong."""
    unread = {"code": "facts_not_verified", "file": "Its Own Name.docx", "fixable": False}
    _reader(monkeypatch, answer=([unread], [], []))
    home = _home(tmp_path)
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), monkeypatch)
    assert end == handover_from_worker.VERIFY_UNAVAILABLE
    assert not (home / handover_staged.OUT).exists()
    assert not {"file", "file_version", "handover_deliver", "handover_stage"} & set(seat.ops)
    assert _check(home)["findings"] == [said(unread)]


def test_an_unread_statement_beside_one_that_differs_is_the_leads_to_fix(tmp_path, monkeypatch) -> None:
    unread = {"code": "facts_not_verified", "file": "Its Own Name.docx", "fixable": False}
    _reader(monkeypatch, answer=([unread, {**DIFFERS, "fixable": True}], [], []))
    home = _home(tmp_path)
    end, seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), monkeypatch)
    _refused(end, seat, home)


def test_a_fault_inside_the_reader_never_blocks_the_filing(tmp_path, monkeypatch) -> None:
    _reader(monkeypatch, crash=True)
    home = _home(tmp_path)
    end, _seat = _stage(tmp_path, home, _row(), _new(tmp_path, _brief(*GOOD_TEXT), CLAIMS), monkeypatch)
    assert end == handover_staged.ENDING, _check(home)
    check = _check(home)
    assert check["notes"] == [said({"code": "verify_crashed"})] and check["skipped"] == ["verify"]
