"""The demand's lay-out over a folder (jobs/demand/workspace_layout.py): the same free decisions the demand
lane's run makes, in the same order, from the same modules, on made-up matters. Each premise gate, each
variant answer, the wall, the held-out files, the signer, the figure and the stops. Every name and number is
invented."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from demand_testkit import make_inputs
from jobs.demand import firm as firm_mod, pull, workspace_layout as wl
from jobs_testkit import make_pdf
from operator_connector_sdk.library import roster as roster_mod

CARRIER = "Dear Counsel:\nRe: our insured Beta Driver.\nClaim number CLM-0001.\nWe have your letter."
BILL = "Exampletown ER itemized statement.\nTotal charges $1,200.00."
ABSENT = roster_mod.Roster(roster_mod.ABSENT)


def _facts(**over: Any) -> dict[str, Any]:
    facts = {
        "matter_number": "100001", "client_name": "Alpha Example", "responsible_attorney": "Example Lawyer",
        "defense_counsel": [], "client_emails": ["client@mail.example"], "insurer": "Example Mutual",
        "date_of_loss": "01/15/2026", "signer": "Example Attorney", "medicals": [], "errors": [],
    }  # fmt: skip
    facts.update(over)
    return facts


def _matter(tmp: Path, files: dict[str, bytes]) -> Path:
    src = tmp / "matter"
    for rel, data in files.items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_bytes(data)
    return src


def _lay(tmp: Path, files: dict[str, bytes], *, facts: dict[str, Any] | None = None, request: str = "Please draft the demand.",
         wants: tuple[str, ...] = ("gap_audit", "demand")) -> dict[str, Any]:  # fmt: skip
    firm = firm_mod.load(make_inputs(tmp / "inputs"))
    facts = facts or _facts()
    data = tmp / "data"
    wl.corpus_from_folder(_matter(tmp, files), data, firm, set(facts["client_emails"]))
    job = {"matter_number": "100001", "job_id": "J-000001", "pulled_on": "2026-12-09", "today": "December 9, 2026",
           "stamp": "12-09-26"}  # fmt: skip
    return wl.lay_out(data, firm=firm, facts=facts, request=request, roster=ABSENT, job=job, wants=wants, log=lambda _m: None)  # fmt: skip


def _files(**extra: bytes) -> dict[str, bytes]:
    return {"Medical/ER bill.pdf": make_pdf([BILL]), "Correspondence/Carrier letter.pdf": make_pdf([CARRIER]), **extra}


def test_a_live_pre_suit_file_is_laid_out_for_a_policy_limits_demand(tmp_path: Path) -> None:
    laid = _lay(tmp_path, _files())
    assert laid["stop"] is None and laid["coverage_md"] is None and laid["variant"] == "pre_suit"
    assert laid["signer"]["who"] == "Example Lawyer" and laid["figure_cents"] is None
    assert laid["record"] == {
        "client": "Alpha Example", "date_of_loss": "01/15/2026", "claim_number": None, "carrier": "Example Mutual",
        "addressee": "Example Mutual", "signer": "Example A. Lawyer", "figure": "FULL AVAILABLE POLICY LIMITS",
    }  # fmt: skip
    assert laid["names"]["gap_audit"] == "Gap Audit - 100001 - 12-09-26.docx"
    assert json.loads((tmp_path / "data" / wl.LAYOUT).read_text()) == laid


def test_g1_no_carrier_in_the_record_or_the_file_is_the_coverage_report(tmp_path: Path) -> None:
    laid = _lay(tmp_path, {"Medical/ER bill.pdf": make_pdf([BILL])}, facts=_facts(insurer=None))
    assert laid["coverage_md"] and not laid["premise"]["gates"][0]["passed"] and laid["variant"] is None


def test_g2_a_carriers_written_denial_is_the_coverage_report(tmp_path: Path) -> None:
    denial = make_pdf([CARRIER + "\nAfter review, coverage is denied for this loss."])
    laid = _lay(tmp_path, _files(**{"Correspondence/Carrier letter.pdf": denial}))
    assert laid["coverage_md"] and [g["passed"] for g in laid["premise"]["gates"]] == [True, False, True]


def test_g2_a_reservation_of_rights_that_is_not_a_denial_is_a_premise_fact(tmp_path: Path) -> None:
    ror = make_pdf([CARRIER + "\nThis letter is not a denial of coverage; we write under a reservation of rights."])
    laid = _lay(tmp_path, _files(**{"Correspondence/Carrier letter.pdf": ror}))
    assert laid["coverage_md"] is None and any("reservation of rights" in f for f in laid["premise"]["premise_facts"])


def test_g4_a_settlement_in_a_carriers_letter_is_the_coverage_report(tmp_path: Path) -> None:
    settled = make_pdf([CARRIER + "\nWe confirm your timely acceptance of our offer."])
    laid = _lay(tmp_path, _files(**{"Correspondence/Carrier letter.pdf": settled}))
    assert laid["coverage_md"] and [g["passed"] for g in laid["premise"]["gates"]] == [True, True, False]


def test_defense_counsel_of_record_is_litigation_addressed_to_them(tmp_path: Path) -> None:
    laid = _lay(tmp_path, _files(), facts=_facts(defense_counsel=["Example Defense Attorney"]))
    assert laid["variant"] == "litigation" and laid["record"]["addressee"] == "Example Defense Attorney"


def test_a_court_papers_own_words_are_litigation(tmp_path: Path) -> None:
    court = make_pdf(["SUPERIOR COURT OF CALIFORNIA\nAlpha Example v. Beta Driver"])
    laid = _lay(tmp_path, _files(**{"Pleadings/Filed paper.pdf": court}))
    assert laid["variant"] == "litigation" and laid["record"]["addressee"] is None  # no counsel of record: a blank


def test_a_lawsuit_named_only_in_a_file_name_is_unclear_and_stops(tmp_path: Path) -> None:
    named = make_pdf(["Notes for the file."])
    laid = _lay(tmp_path, _files(**{"Correspondence/Lawsuit plan.pdf": named}))
    assert laid["stop"]["code"] == "demand_kind_unclear" and laid["variant"] is None


def test_the_gap_audit_alone_decides_no_variant_and_never_stops_on_one(tmp_path: Path) -> None:
    named = make_pdf(["Notes for the file."])
    laid = _lay(tmp_path, _files(**{"Correspondence/Lawsuit plan.pdf": named}), wants=("gap_audit",))
    assert laid["stop"] is None and laid["variant"] is None


def test_mail_between_the_firm_and_the_client_is_walled_by_its_parties(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    msgs = {
        "to client": {"subject": "your case", "sender": "atty@firm.example", "recipients": ["client@mail.example"],
                      "date": "", "body": "Privileged words.", "attachments": []},
        "from carrier": {"subject": "claim CLM-0001", "sender": "adj@carrier.example",
                         "recipients": ["atty@firm.example"], "date": "", "body": "The carrier's position.",
                         "attachments": []},
    }  # fmt: skip
    monkeypatch.setattr(pull, "_open_msg", lambda path: msgs[path.stem])
    printed = make_pdf(["From: atty@firm.example\nSent: Monday\nTo: client@mail.example\nSubject: Hi\n\nWords."])
    files = _files(**{"Email/to client.msg": b"x", "Email/from carrier.msg": b"x", "Email/printed.pdf": printed})
    laid = _lay(tmp_path, files)
    assert sorted(w["name"] for w in laid["walled"]) == ["printed.pdf", "to client.msg"]
    assert "Email: claim CLM-0001" in [d["name"] for d in laid["documents"]]
    walled_text = tmp_path / "data" / next(w["text"] for w in laid["walled"] if w["name"] == "to client.msg")
    assert "Privileged words." in walled_text.read_text()


def test_a_page_with_no_text_layer_is_copied_for_transcription(tmp_path: Path) -> None:
    laid = _lay(tmp_path, _files(**{"Medical/Scanned bill.png": b"\x89PNG made up"}))
    scan = next(d for d in laid["documents"] if d["name"] == "Scanned bill.png")
    assert scan["transcribe"] == "all" and (tmp_path / "data" / scan["source"]).read_bytes() == b"\x89PNG made up"


def test_an_unread_matter_record_stops_before_anything_is_read(tmp_path: Path) -> None:
    laid = _lay(tmp_path, _files(), facts=_facts(client_name=None))
    assert laid["stop"]["code"] == "facts_unread" and "documents" not in laid


def test_the_figure_is_the_requests_own_words(tmp_path: Path) -> None:
    laid = _lay(tmp_path, _files(), request="Please send a $75,000 demand.")
    assert laid["figure_cents"] == 7_500_000 and laid["record"]["figure"] == "$75,000.00"


def test_two_figures_in_the_request_stop(tmp_path: Path) -> None:
    laid = _lay(tmp_path, _files(), request="A $75,000 demand, or a demand of $90,000.")
    assert laid["stop"]["code"] == "figure_unclear"


def test_an_unmapped_responsible_attorney_stops(tmp_path: Path) -> None:
    laid = _lay(tmp_path, _files(), facts=_facts(responsible_attorney="Other Attorney"))
    assert laid["stop"]["code"] == "no_signature" and "Other Attorney" in laid["stop"]["said"]


def test_the_attorney_the_request_names_signs(tmp_path: Path) -> None:
    laid = _lay(tmp_path, _files(), facts=_facts(responsible_attorney="Other Attorney"),
                request="Requesting attorney: Example A. Lawyer\nPlease draft the demand.")  # fmt: skip
    assert laid["signer"]["who"] == "Example Lawyer" and laid["signer"]["named"] is True
