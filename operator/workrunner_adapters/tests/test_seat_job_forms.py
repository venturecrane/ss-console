"""Form interrogatories in a discovery-set job on the firm's workspace, start to finish against a fake seat and a
fake agent program (packs/law_ca/documents/forms_step.py, workrunner_adapters/form_sets.py, 2026-12-13).

The firm serves the court's form interrogatories (DISC-001) in nearly every matter where it serves discovery.
Before, the job refused them and read "form rogs" as special interrogatories. Here the seat driver runs the
discovery_set kind on the real runner: the planner plans the form lines, the ``forms`` step asks the Doorway's
``form_sets`` read for one filled form per line (its filling is the jobs runner's code, stood in for here: the
real fill runs in test_form_sets_fill.py, where the PDF library is installed), and the job files each form with
role ``form`` beside the Word sets, with one section per form in the note. Every name, matter and paper is
invented.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from records_contract import file_marks, set_names
from workrunner_adapters import form_sets, seat_job
from workrunner_adapters.tests.test_seat_job_planned import FAKE, JOB, PlannedSeat

COMPLAINT = (
    "ALEX CLIENT, Plaintiff, v. SAM DRIVER, an individual; ACME HAULING, INC., a California corporation; and "
    "DOES 1 through 20, Defendants. Superior Court of California, County of EXAMPLE. Case No. XX-0042\f"
    "1. Defendant SAM DRIVER was the driver of the vehicle that struck Plaintiff's vehicle.\n"
    "2. Defendant ACME HAULING, INC. was the owner of the vehicle.\n"
)
#: The fake planner's pick opens c-1 and c-2: the complaint, and a cover sheet that names nobody new.
LISTING = [
    {"id": "c-1", "name": "Complaint.txt", "folder": "Pleadings"},
    {"id": "c-2", "name": "Cover Sheet.txt", "folder": "Pleadings"},
]
COVER = "CIVIL CASE COVER SHEET. Auto (22).\n"
SAM, ACME = "SAM DRIVER", "ACME HAULING, INC."
RECORDS = {
    "parties": [
        {"name": "Alex Client", "side": "client", "roles": ["Plaintiff"]},
        {"name": "Sam Driver", "side": "other", "roles": ["Defendant"]},
        {"name": "Acme Hauling, Inc.", "side": "other", "roles": ["Defendant"]},
    ]
}
WORD = ["special_interrogatories", "requests_for_admission", "requests_for_production"]
FROGS = "form_interrogatories"


def _cite(page: int, quote: str, value: str | None = None) -> dict[str, Any]:
    return {**({"value": value} if value is not None else {}), "file_id": "c-1", "page": page, "quote": quote}


def _read(set_types: list[str], parties: Any = "all", scope_quote: str = "discovery",
          usual: tuple[str, ...] = (*WORD, FROGS), **more: Any) -> dict[str, Any]:  # fmt: skip
    """The planner's read of the invented complaint: two defendants, each with a role and a kind, and the caption.
    ``usual``: the firm's usual sets the read is told (the form among them where the library is ready for it)."""
    sam = {"name": SAM, **_cite(1, "SAM DRIVER, an individual"), "role": {"value": "driver", **_cite(2, "SAM DRIVER was the driver")},
           "kind": {"value": "person", **_cite(1, "SAM DRIVER, an individual")}}  # fmt: skip
    acme = {"name": ACME, **_cite(1, "ACME HAULING, INC., a California corporation"),
            "role": {"value": "owner", **_cite(2, "ACME HAULING, INC. was the owner")}, "kind": None}  # fmt: skip
    excluded = (
        [] if parties == "all" else [{"name": n, "reason": "not_requested"} for n in (SAM, ACME) if n not in parties]
    )
    got: dict[str, Any] = {
        "complaint": _cite(1, "v. SAM DRIVER, an individual; ACME HAULING, INC."),
        "caption_names": [SAM, ACME],
        "defendants": [sam, acme],
        "our_client": [{"name": "Alex Client"}],
        "scope": {"parties": parties, "set_types": set_types, "quote": scope_quote, "stated_count": None},
        "excluded": excluded,
        "dismissals": [],
        "doe_amendments": [],
        "unsure": [],
        "case": {
            "county": _cite(1, "County of EXAMPLE", "EXAMPLE"),
            "case_number": _cite(1, "Case No. XX-0042", "XX-0042"),
            "plaintiff_first": _cite(1, "ALEX CLIENT, Plaintiff", "ALEX CLIENT"),
            "case_class": _cite(2, "struck Plaintiff's vehicle", "motor_vehicle"),
        },
    }
    got.update(more)
    return _v5(got, set_types, parties, scope_quote, usual)


def _v5(got: dict[str, Any], set_types: list[str], parties: Any, quote: str, usual: tuple[str, ...]) -> dict[str, Any]:
    """The read in the v5 shape (brief read_v5: the cell table), as an honest planner gives it for every eligible
    defendant: each set the request's words name, made for the parties they point at with those words; the usual
    sets ("send discovery") made as usual; a form the words mention and the test leaves undecided, unsure; the
    form's own per-party read where the test gives one (a refusal quoted); every other cell not asked. The words
    that point at the parties are the scope's quote."""
    form = got.pop("form_interrogatories", None)
    scope = {k: v for k, v in got["scope"].items() if k != "set_types"}
    named = set(set_names.types(quote))
    asks_usual = bool(set(set_types) - named - {FROGS})
    eligible = [d["name"] for d in got["defendants"]]
    covered = eligible if parties == "all" else [n for n in eligible if n in parties]
    cells = []
    for name in eligible:
        for st in (*WORD, FROGS):
            cell: dict[str, Any] = {"party": name, "set": st, "state": "not_made", "basis": "not_asked", "quotes": [],
                                    "ref": None}  # fmt: skip
            if name in covered and st == FROGS and isinstance(form, dict):
                if form.get("not_for"):
                    cell = {**cell, "basis": "refused", "quotes": [form["not_for_quote"]], "ref": 0}
                elif form.get("for"):
                    cell = {**cell, "state": "made", "basis": "named", "quotes": [form["for_quote"]], "ref": 0}
            elif name in covered and st in named and st in set_types:
                cell = {**cell, "state": "made", "basis": "named", "quotes": [quote], "ref": 0}
            elif name in covered and asks_usual and st in usual:
                cell = {**cell, "state": "made", "basis": "usual", "quotes": [quote], "ref": 0}
            elif name in covered and st == FROGS and st in named:
                cell = {**cell, "state": "unsure", "basis": None, "quotes": [quote]}
            cells.append(cell)
    refs = [{"quote": quote, "parties": "all" if parties == "all" else covered}]
    return {**got, "scope": scope, "excluded": [], "refs": refs, "cells": cells, "passing": []}


def _refuse(read: dict[str, Any], set_type: str, quote: str) -> None:
    """The firm's words refuse ``set_type`` for the covered parties: their cells say so, with the words."""
    covered = set(read["refs"][0]["parties"]) if read["refs"][0]["parties"] != "all" else None
    for cell in read["cells"]:
        if cell["set"] == set_type and (covered is None or cell["party"] in covered):
            cell.update(state="not_made", basis="refused", quotes=[quote], ref=0)


class FormSeat(PlannedSeat):
    """The planned seat with this matter's papers and records, and the firm's served court forms when stocked."""

    def __init__(self, ask: str, stocked: bool = True, attorney: str = "lee park") -> None:
        super().__init__(ask=ask)
        self.stocked = stocked
        #: Whose copy the firm stocked (the ledger's attorney key); the matter's attorney is "lee park".
        self.copy_of = attorney

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "pull_matter":
            self.ops.append(op)
            dest = Path(args["dest"])
            laid = []
            for row, text in zip(LISTING, (COMPLAINT, COVER), strict=True):
                name = file_marks.laid_name(row["id"], row["name"])
                (dest / name).write_text(text)
                laid.append((row["id"], name))
            file_marks.write_layout(dest, laid)
            return {"ok": True, "files": 2}
        if op == "order_listing":
            self.ops.append(op)
            Path(args["dest"]).write_text(json.dumps(LISTING))
            return {"ok": True, "files": 2}
        if op == "matter_parties":
            self.ops.append(op)
            Path(args["dest"]).write_text(json.dumps(RECORDS))
            return {"ok": True, "parties": 3}
        if op == "library" and args.get("forms_dir"):
            got = super().__call__(op, args)
            pdf = b"%PDF-1.7 a served set of the firm's"
            entry = {"data": base64.b64encode(pdf).decode(), "sha256": hashlib.sha256(pdf).hexdigest(),
                     "attorney": self.copy_of, "court_form": {"form": "DISC-001", "revision": "2024-01-01",
                     "case_class": "motor_vehicle", "answering_kind": "person"}}  # fmt: skip
            form_sets.write_stocked(Path(args["forms_dir"]), [entry] if self.stocked else [])
            return {**got, **form_sets.counts(Path(args["forms_dir"]), (args.get("whose") or {}).get("name"))}
        return super().__call__(op, args)


class Filler:
    """The Doorway's fill stood in for (the jobs runner's propound.fill_sets is test_form_sets_fill.py's): one
    PDF per line, or the hold it is told to give; every query it was asked is kept."""

    def __init__(self, hold: str | None = None) -> None:
        self.queries: list[dict[str, Any]] = []
        self.attorneys: list[str | None] = []
        self.hold = hold

    def __call__(self, query: dict[str, Any], folders: dict[str, Path], out_dir: Path, attorney: str | None) -> Any:
        self.queries.append(query)
        self.attorneys.append(attorney)
        assert len(form_sets.rows(folders.get(form_sets.FOLDER))) == 1
        out_dir.mkdir(parents=True, exist_ok=True)
        lines = []
        for ln in query["lines"]:
            if self.hold:
                lines.append({"n": ln["n"], "hold": self.hold, "why": f"{self.hold}: box 20.1"})
                continue
            pdf = f"%PDF-1.7 form for line {ln['n']}".encode()
            path = out_dir / f"line-{ln['n']}.pdf"
            path.write_bytes(pdf)
            boxes = ["1.1", "2.1", "16.1", "4(a)(1)"] + (["17.1"] if ln["answering_kind"] == "person" else [])
            lines.append({"n": ln["n"], "path": str(path), "sha256": hashlib.sha256(pdf).hexdigest(),
                          "name": f"Form Interrogatories, Set One - {ln['party'].rstrip('. ')}.pdf", "set_number": 1,
                          "earlier": 0, "boxes": boxes, "boxes_compact": "1.1, 2.1, 16.1",
                          "form_fingerprint": hashlib.sha256(b"says " + pdf).hexdigest()})  # fmt: skip
        return {"lines": lines}


def _run(tmp: Path, seat: FormSeat, read: dict[str, Any], filler: Filler, monkeypatch: pytest.MonkeyPatch) -> str:
    import os
    import sys

    from workrunner_adapters.worker_cli import CliWorker

    monkeypatch.setattr(form_sets, "serve", filler)
    # Whether a stocked copy gives the matter attorney's block is the fill's own test (the jobs runner's, run for
    # real in test_form_sets_fill.py): here, whether the copy was stocked for that attorney.
    monkeypatch.setattr(
        form_sets, "attorney_has_copy", lambda folder, name: " ".join(name.split()).casefold() == seat.copy_of
    )
    tmp.mkdir(parents=True, exist_ok=True)
    (tmp / "fake.py").write_text(FAKE)
    monkeypatch.setitem(os.environ, "FAKE_ORDER_READ", json.dumps(read))
    return seat_job.run_job(
        JOB,
        home_root=tmp / "workrunner",
        seat=seat,
        make_worker=lambda: CliWorker(f"{sys.executable} {tmp / 'fake.py'} {tmp}"),
        cap_usd=20.0,
    )


def _runs(tmp: Path) -> int:
    path = tmp / "runs.txt"
    return len(path.read_text().splitlines()) if path.exists() else 0


def _note(tmp: Path) -> str:
    """The filed note's text, as code wrote it into its Word file."""
    found = list((tmp / "workrunner" / JOB / "state").rglob("*"))
    for path in found:
        if path.is_file():
            data = path.read_bytes()
            if data.startswith(b"PK") and b"Check before serving" in _xml(data):
                return _xml(data).decode()
    raise AssertionError("no note kept")


def _xml(data: bytes) -> bytes:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return z.read("word/document.xml")
    except (KeyError, zipfile.BadZipFile):
        return b""


def test_full_discovery_to_both_defendants_files_a_form_for_each_beside_the_word_sets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Example 1: "send discovery to both defendants" with the firm's served sets stocked: a form for each (the
    person read as a person, the company by its designator), the three Word sets for each, and one note."""
    seat, filler = FormSeat("Please send discovery to both defendants."), Filler()
    end = _run(
        tmp_path, seat, _read([*WORD, FROGS], scope_quote="send discovery to both defendants"), filler, monkeypatch
    )
    assert end == "delivered"
    forms = [n for n in seat.filed if n.startswith("Form Interrogatories")]
    assert forms == [
        "Form Interrogatories, Set One - SAM DRIVER.pdf",
        "Form Interrogatories, Set One - ACME HAULING, INC.pdf",
    ]
    assert len([n for n in seat.filed if n.startswith("Set ")]) == 6  # three Word sets to each
    (query,) = filler.queries
    assert [(ln["party"], ln["answering_kind"]) for ln in query["lines"]] == [(SAM, "person"), (ACME, "company")]
    assert query["clients"] == ["Alex Client"] and filler.attorneys == ["Lee Park"]
    assert {k: v["verified"] for k, v in query["case"].items()} == {
        "county": True, "case_number": True, "plaintiff_first": True, "case_class": True,
    }  # fmt: skip
    assert query["caption"] == {"first_defendant": SAM, "names": 2}
    assert query["admissions_to"] == [ACME, SAM]
    roles = {f["name"]: f["role"] for f in seat.delivered[-1]["files"]}
    assert all(roles[n] == "form" for n in forms) and roles["Check before serving.docx"] == "attorney_notes"
    assert sum(r == "draft" for r in roles.values()) == 6
    note = _note(tmp_path)
    assert note.count("It checks the interrogatories most of your firm") == 2
    assert "Interrogatory 17.1 is checked" in note and "the requests for admission it asks about" in note
    assert "Interrogatory 17.1 is left unchecked" in note  # the company's form, in this stand-in fill
    assert note.count("left empty for the attorney to sign and date") == 2
    # The drafter is told only the Word lines; the form is code's.
    brief = (tmp_path / "drafter-brief.txt").read_text()
    assert "form interrogatories to" not in brief and "special interrogatories to SAM DRIVER" in brief


def test_form_interrogatories_alone_to_the_owner_file_one_form_and_its_note_with_no_draft_or_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Example 2: form interrogatories only, to the owner: the planner's two runs and nothing else; one PDF and
    the note, filed with no Word draft; the delivery counts the form as the job's document."""
    seat, filler = FormSeat("Form interrogatories only to the owner, Acme."), Filler()
    read = _read([FROGS], parties=[ACME], scope_quote="Form interrogatories only to the owner")
    assert _run(tmp_path, seat, read, filler, monkeypatch) == "delivered"
    assert _runs(tmp_path) == 3  # the planner's pick and read and read B: no draft, no check
    assert not (tmp_path / "drafter-brief.txt").exists()
    assert seat.filed == ["Form Interrogatories, Set One - ACME HAULING, INC.pdf", "Check before serving.docx"]
    assert [f["role"] for f in seat.delivered[-1]["files"]] == ["form", "attorney_notes"]
    # The filing record keeps the form's fill fingerprint, where the stock tool looks for our own sets.
    filed = json.loads((tmp_path / "workrunner" / JOB / "filed.json").read_text())
    prints = [r.get("form_fingerprint") for r in filed.values() if r.get("role") == "form"]
    assert prints == [hashlib.sha256(b"says %PDF-1.7 form for line 1").hexdigest()]
    assert all("form_fingerprint" not in f for f in seat.delivered[-1]["files"])  # never in the delivery record
    note = _note(tmp_path)
    assert "filled on your firm's own copy of the court's form" in note  # the form-only lead
    assert "An independent check of this first draft" not in note
    assert "Interrogatory 17.1 is left unchecked" in note


def test_form_rogs_to_the_driver_is_one_form_never_special_interrogatories(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Example 3: "Please send form rogs to the driver": one form to the driver (before: special interrogatories)."""
    seat, filler = FormSeat("Please send form rogs to the driver."), Filler()
    read = _read([FROGS], parties=[SAM], scope_quote="form rogs to the driver")
    assert _run(tmp_path, seat, read, filler, monkeypatch) == "delivered"
    assert [n for n in seat.filed if n.endswith(".pdf")] == ["Form Interrogatories, Set One - SAM DRIVER.pdf"]
    assert not any(n.startswith("Set ") for n in seat.filed)
    # 17.1 checked and no requests for admission to the driver in this job: the note says so.
    assert "no requests for admission go to this party in this job" in _note(tmp_path)


def test_rfas_and_rfps_to_the_driver_are_exactly_the_two_word_sets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Example 6: with the firm's served sets stocked, a request naming two Word sets makes exactly those two."""
    seat, filler = FormSeat("RFAs and RFPs to the driver."), Filler()
    read = _read(WORD[1:], parties=[SAM], scope_quote="RFAs and RFPs to the driver")
    assert _run(tmp_path, seat, read, filler, monkeypatch) == "delivered"
    assert sorted(n for n in seat.filed if n.startswith("Set ")) == [
        "Set 1 - SAM DRIVER.docx", "Set 2 - SAM DRIVER.docx",
    ]  # fmt: skip
    assert filler.queries == [] and not any(n.endswith(".pdf") for n in seat.filed)


def test_send_discovery_with_no_served_set_stocked_is_the_three_word_sets_and_nothing_said_of_the_form(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Example 7: a request naming no set, the library holding none of the firm's served form sets: the three
    Word sets as before, the planner told so, and the note says nothing of the form (no "add one and ask again":
    SMD stocks the library itself). FALSIFIER: the old note's "Add one and ask again for them" line."""
    seat, filler = FormSeat("Send discovery to the driver.", stocked=False), Filler()
    read = _read(WORD, parties=[SAM], scope_quote="Send discovery to the driver", usual=tuple(WORD))
    assert _run(tmp_path, seat, read, filler, monkeypatch) == "delivered"
    assert len([n for n in seat.filed if n.startswith("Set ")]) == 3 and filler.queries == []
    assert "orm interrogatories" not in _note(tmp_path) and "ask again" not in _note(tmp_path)


def test_form_rogs_with_word_sets_and_no_served_set_stocked_files_the_word_sets_and_one_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Form rogs asked together with a Word set while the library holds none of the firm's served form sets: the
    Word set is drafted and filed, the note has the one fixed line, and the firm is asked nothing. FALSIFIER: the
    old step ends asked_firm:form_example_needed with nothing drafted."""
    seat, filler = FormSeat("Form rogs and RFAs to the driver.", stocked=False), Filler()
    read = _read([WORD[1], FROGS], parties=[SAM], scope_quote="Form rogs and RFAs to the driver")
    assert _run(tmp_path, seat, read, filler, monkeypatch) == "delivered"
    assert [n for n in seat.filed if n.startswith("Set ")] == ["Set 1 - SAM DRIVER.docx"]
    assert filler.queries == [] and not any(n.endswith(".pdf") for n in seat.filed)
    assert "ask:dry" not in seat.ops and seat.asked == []
    note = _note(tmp_path)
    assert note.count("Form interrogatories were not prepared.") == 1 and "ask again" not in note


def test_a_named_form_the_doorway_holds_stops_the_job_on_its_declared_stop_before_anything_is_drafted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seat, filler = FormSeat("Form rogs and RFAs to both defendants."), Filler(hold="form_pattern_unsettled")
    read = _read([WORD[1], FROGS], scope_quote="Form rogs and RFAs to both defendants")
    end = _run(tmp_path, seat, read, filler, monkeypatch)
    assert end == "help_form_pattern_unsettled"
    assert (
        _runs(tmp_path) == 3 and not (tmp_path / "drafter-brief.txt").exists()
    )  # the plan's three reads; nothing drafted
    assert not {"file", "deliver:dry", "deliver:confirm", "ask:dry"} & set(seat.ops)


@pytest.mark.parametrize("hold", ["form_pattern_unsettled", "form_caption_unverified"])
def test_a_form_the_request_never_named_that_cannot_be_filled_never_costs_the_word_sets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, hold: str
) -> None:
    """Bug review of #4611: "send discovery" brought the form in by default, a form hold stopped the job, and the
    three Word sets the firm did ask for were lost. Now the form is dropped with a note line naming the party and
    why, in fixed words, and the Word sets are drafted and filed. FALSIFIER: the old step ends help_<hold>."""
    seat, filler = FormSeat("Please send discovery to both defendants."), Filler(hold=hold)
    read = _read([*WORD, FROGS], scope_quote="send discovery to both defendants")
    assert _run(tmp_path, seat, read, filler, monkeypatch) == "delivered"
    assert len([n for n in seat.filed if n.startswith("Set ")]) == 6 and not any(n.endswith(".pdf") for n in seat.filed)
    note = _note(tmp_path)
    assert note.count("Form interrogatories were not prepared for this party") == 2
    assert f"{SAM}: " in note and f"{ACME}: " in note and "{" not in note


def test_another_attorneys_copy_does_not_make_the_library_ready_for_this_matter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """forms_ready is the matter attorney's: a current copy of another attorney's leaves "send discovery" as the
    three Word sets with nothing said of the form, and a request naming the form alone is SMD's hand work,
    nothing asked and nothing drafted."""
    seat, filler = FormSeat("Send discovery to the driver.", attorney="robin sample"), Filler()
    read = _read(WORD, parties=[SAM], scope_quote="Send discovery to the driver", usual=tuple(WORD))
    assert _run(tmp_path / "a", seat, read, filler, monkeypatch) == "delivered"
    assert filler.queries == [] and "orm interrogatories" not in _note(tmp_path / "a")
    seat = FormSeat("FROGs to the driver.", attorney="robin sample")
    read = _read([FROGS], parties=[SAM], scope_quote="FROGs to the driver")
    assert _run(tmp_path / "b", seat, read, filler, monkeypatch) == "could_not:form_not_stocked"
    assert seat.asked == [] and "ask:dry" not in seat.ops
    assert (
        _runs(tmp_path / "b") == 3 and not (tmp_path / "b" / "drafter-brief.txt").exists()
    )  # the plan's three reads; no draft


def test_a_planner_that_leaves_the_mentioned_form_undecided_asks_the_firm_before_any_draft(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A request that mentions the form, whose read does not say who it is for, asks the fixed question
    (set_unclear, form interrogatories among its choices) before any draft: never a guess either way."""
    seat, filler = FormSeat("Form rogs and RFAs to the driver."), Filler()
    read = _read(WORD[1:2], parties=[SAM], scope_quote="Form rogs and RFAs to the driver")
    assert _run(tmp_path, seat, read, filler, monkeypatch) == "asked_firm:set_unclear"
    assert filler.queries == [] and "file" not in seat.ops and not (tmp_path / "drafter-brief.txt").exists()


@pytest.mark.parametrize(
    ("ask", "form"),
    [
        # A refusal: the Word sets go out, and the form is neither filled nor noted as not prepared.
        (
            "Send discovery to the driver but no form rogs.",
            {"for": [], "for_quote": None, "not_for": "all", "not_for_quote": "no form rogs"},
        ),
        (
            "Discovery to the driver, but we already did FROGs.",
            {"for": [], "for_quote": None, "not_for": "all", "not_for_quote": "we already did FROGs"},
        ),
    ],
)
def test_a_mentioned_form_the_firm_refused_is_never_filed_and_the_word_sets_go_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ask: str, form: dict[str, Any]
) -> None:
    """Second review of #4611: a refusal cleared only the reader's flag, and the defaults put the form back."""
    seat, filler = FormSeat(ask), Filler()
    read = _read(WORD, parties=[SAM], scope_quote=ask.split(" but")[0].split(",")[0], form_interrogatories=form)
    assert _run(tmp_path, seat, read, filler, monkeypatch) == "delivered"
    assert len([n for n in seat.filed if n.startswith("Set ")]) == 3 and filler.queries == []
    assert not any(n.endswith(".pdf") for n in seat.filed)


@pytest.mark.parametrize(
    ("ask", "refused", "said"),
    [
        # main_f7 (design of #4611): the drafter was told the refused set, and code's check asked for it.
        ("Send discovery to the driver, but no RFAs this time.", ("requests_for_admission", "no RFAs this time"),
         "special interrogatories; requests for production."),
        # Not built from: the form refused beside the usual sets, on a library ready for it.
        ("Send discovery to the driver, but no form rogs.", (FROGS, "no form rogs"),
         "special interrogatories; requests for admission; requests for production."),
    ],
)  # fmt: skip
def test_told_check_and_note_all_follow_the_orders_lines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ask: str, refused: tuple[str, str], said: str
) -> None:
    """One home: the drafter's brief names exactly the lines' Word sets, code's own check finds no set "not asked"
    or "missing", and the note never says a set may not be one the firm asked for."""
    seat, filler = FormSeat(ask), Filler()
    read = _read(WORD, parties=[SAM], scope_quote="Send discovery to the driver")
    _refuse(read, refused[0], refused[1])
    assert _run(tmp_path, seat, read, filler, monkeypatch) == "delivered"
    brief = (tmp_path / "drafter-brief.txt").read_text()
    assert f"Make these sets and no other (" in brief and brief.count(said) == 1, brief[:2000]
    made = sorted(n for n in seat.filed if n.startswith("Set "))
    assert len(made) == said.count(";") + 1
    # The form only where the order holds it: brought in by the usual sets when only a Word set was refused.
    assert bool(filler.queries) == (refused[0] != FROGS)
    try:
        note = _note(tmp_path)
    except AssertionError:
        note = ""  # nothing left for the attorney: no note at all, so nothing in it about the sets
    assert "may not be one the firm" not in note and "may not have been made" not in note
