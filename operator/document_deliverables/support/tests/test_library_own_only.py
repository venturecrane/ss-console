"""Whose finished examples stay in a row once ``row_tools library`` has answered (library_lead.py ``retire``): the
claim lays out every attorney's in ``inputs/examples``; once the library gives the signer's own or the firm's of the
kind, the other attorneys' copies are taken out of the row, and the check refuses a new document while one is still
there (``whose_findings``). Every name and file is invented; no seat is reached."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.library.by_hand import library_lead
from document_deliverables.support import row_tools
from document_deliverables.library.by_hand import library_choice as lc
from document_deliverables.support.tests.test_library_lead import ANN, RFA, RFP, ROW, _e, _Seat

#: Kit has a memo, Lee has one; the firm has one of its own.
KIT, LEE, FIRM = _e(b"kit", None, "kit moss"), _e(b"lee", None, "lee park"), _e(b"firm", None, None)


class _Unread(_Seat):
    """The signer could not be read: every attorney's files are laid out."""

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        return {"ok": False, "error": "roster_unreadable"} if op == "lead_attorney" else super().__call__(op, args)


class _Revision(_Seat):
    """A revision row: it came with the documents already delivered."""

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        got = super().__call__(op, args)
        return got | {"row": {**got["row"], "delivered": ["f-1"]}} if op == "handover_row" else got


def _claim(home: Path, seat: _Seat) -> Path:
    """What the claim lays out (handover_job.prepare through handed.lay): every attorney's files, by the seat's own
    library call with no attorney chosen."""
    examples, base = home / "inputs" / "examples", home / "inputs" / "base"
    examples.mkdir(parents=True, exist_ok=True)
    base.mkdir(parents=True, exist_ok=True)
    seat.op_library(seat.kind, str(base), str(examples))
    return examples


def _library(tmp: Path, seat: _Seat, capsys: Any) -> tuple[str, Path, list[str]]:
    home = tmp / "workrunner" / ROW
    (tmp / "inbox").mkdir(exist_ok=True)
    (tmp / "inbox" / f"task-monitor-20261215T000000-{ROW}.md").write_text("A firm request.\n")
    capsys.readouterr()
    end = row_tools.run("library", seat, home, ROW, [])
    return end, home, capsys.readouterr().out.splitlines()


def _names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.glob("*.docx"))


def _record(home: Path, kind: str) -> dict[str, Any]:
    return json.loads((home / "library" / kind / "examples" / lc.CHOICE).read_text())


def _row(kind: str) -> dict[str, Any]:
    return {"id": ROW, "document_class": kind}


@pytest.mark.parametrize(
    ("entries", "kept"),
    [
        ([KIT, LEE, _e(b"ann", None, "ann roe")], ["example - any set - ann roe - 3.docx"]),  # the signer's own
        ([KIT, LEE, FIRM], ["example - any set - firm - 3.docx"]),  # the firm's only
    ],
)
def test_the_signers_own_or_the_firms_takes_the_other_attorneys_out_of_the_row(
    tmp_path: Path, capsys: Any, entries: list[dict[str, Any]], kept: list[str]
) -> None:
    """FALSIFIER: leave the claim's files where they are and Kit's and Lee's memos stay beside the signer's."""
    seat = _Seat(ANN, entries, kind="memo")
    home = tmp_path / "workrunner" / ROW
    examples = _claim(home, seat)
    assert len(_names(examples)) == 3
    end, home, out = _library(tmp_path, seat, capsys)
    assert end == "1" and _names(examples) == kept
    assert _names(home / "inputs" / "base") == []  # the form the claim made of Kit's example went too
    assert _record(home, "memo")[library_lead.REMOVED] == 3 == library_lead.removed(home / "library" / "memo")
    assert any(x.startswith("TAKEN OUT OF inputs/: 3 other attorneys'") for x in out)  # Kit's, Lee's, Kit's form
    assert library_lead.whose_findings(home, _row("memo"), ["Memo.docx"]) == ([], [])


def test_a_second_library_call_removes_nothing_more_and_keeps_the_count(tmp_path: Path, capsys: Any) -> None:
    seat = _Seat(ANN, [KIT, LEE, FIRM], kind="memo")
    examples = _claim(tmp_path / "workrunner" / ROW, seat)
    _library(tmp_path, seat, capsys)
    before = (_names(examples), _record(tmp_path / "workrunner" / ROW, "memo"))
    end, home, out = _library(tmp_path, seat, capsys)
    assert (_names(examples), _record(home, "memo")) == before and end == "1"
    assert not [x for x in out if x.startswith("TAKEN OUT")]


def test_with_neither_the_signers_own_nor_the_firms_nothing_is_removed(tmp_path: Path, capsys: Any) -> None:
    """The others/ fallback stays: another attorney's is all there is."""
    seat = _Seat(ANN, [KIT, LEE], kind="memo")
    examples = _claim(tmp_path / "workrunner" / ROW, seat)
    end, home, _out = _library(tmp_path, seat, capsys)
    assert end == "2" and len(_names(examples)) == 2 and len(_names(home / "library" / "memo" / "others")) == 2
    assert library_lead.REMOVED not in _record(home, "memo")
    assert library_lead.whose_findings(home, _row("memo"), ["Memo.docx"]) == ([], [])


def test_a_signer_not_read_removes_nothing_and_the_check_notes_it(tmp_path: Path, capsys: Any) -> None:
    seat = _Unread(ANN, [KIT, LEE, _e(b"ann", None, "ann roe")], kind="memo")
    examples = _claim(tmp_path / "workrunner" / ROW, seat)
    end, home, _out = _library(tmp_path, seat, capsys)
    assert end == "3 signer_unread" and len(_names(examples)) == 3
    assert _record(home, "memo")[library_lead.UNREAD] is True
    findings, notes = library_lead.whose_findings(home, _row("memo"), ["Memo.docx", "Memo - attorney notes.docx"])
    assert findings == [] and [n["code"] for n in notes] == [library_lead.WHOSE_UNREAD]


def test_a_row_laid_out_before_this_is_refused_until_library_runs_again(tmp_path: Path, capsys: Any) -> None:
    """An older row: the library answered with the signer's own while the claim's copies stayed. A copy put back is
    the same case. FALSIFIER: read only the library's folder and the old row passes with Lee's memo beside it."""
    seat = _Seat(ANN, [KIT, LEE, _e(b"ann", None, "ann roe")], kind="memo")
    home = tmp_path / "workrunner" / ROW
    examples = _claim(home, seat)
    _library(tmp_path, seat, capsys)
    kept = _names(examples)
    _claim(home, seat)  # put back, as a row laid out before the removal holds them
    findings, notes = library_lead.whose_findings(home, _row("memo"), ["Memo.docx", "Exhibit 1 - invented.docx"])
    assert [(f["code"], f["file"]) for f in findings] == [(library_lead.PRESENT, "Memo.docx")] and notes == []
    _library(tmp_path, seat, capsys)
    assert _names(examples) == kept and _record(home, "memo")[library_lead.REMOVED] == 6
    assert library_lead.whose_findings(home, _row("memo"), ["Memo.docx"]) == ([], [])


def test_a_revision_row_and_kinds_of_set_take_out_only_the_other_attorneys(tmp_path: Path, capsys: Any) -> None:
    """A variation the fix was not built from: a revision row of a kind with kinds of set, the signer's own of one
    and the firm's of another. Kit's of both go; the firm's of the set the signer has stays in the claim's folder,
    being nobody else's."""
    entries = [_e(b"ann rfa", RFA, "ann roe"), _e(b"firm rfa", RFA, None), _e(b"firm rfp", RFP, None),
               _e(b"kit rfa", RFA, "kit moss"), _e(b"kit rfp", RFP, "kit moss")]  # fmt: skip
    seat = _Revision(ANN, entries)
    examples = _claim(tmp_path / "workrunner" / ROW, seat)
    _end, home, _out = _library(tmp_path, seat, capsys)
    assert [n for n in _names(examples) if "kit moss" in n] == []
    assert len(_names(examples)) == 3 and _record(home, seat.kind)[library_lead.REMOVED] == 2
    assert _names(home / "inputs" / "base") == ["base - ann roe - 1.docx"]  # the claim's form, the signer's own: kept
    assert library_lead.whose_findings(home, {**_row(seat.kind), "delivered": ["f-1"]}, ["Responses.docx"]) == ([], [])


def test_a_kind_that_is_not_drafting_or_has_no_new_document_is_not_judged(tmp_path: Path, capsys: Any) -> None:
    seat = _Seat(ANN, [KIT, _e(b"ann", None, "ann roe")], kind="memo")
    home = tmp_path / "workrunner" / ROW
    _claim(home, seat)
    _library(tmp_path, seat, capsys)
    _claim(home, seat)
    assert library_lead.whose_findings(home, _row("memo"), []) == ([], [])
    assert library_lead.whose_findings(home, _row("medical_chronology"), ["Chronology.docx"]) == ([], [])


@pytest.mark.parametrize(
    ("name", "whose"),
    [("example - any set - lee park - 1.docx", "lee park"), ("base - firm - 2.docx", "firm"),
     ("example - requests for admission - jean-luc ode - 12.docx", "jean-luc ode"), ("Memo.docx", None),
     ("example - lee park - one.docx", None), ("example - any set - lee park - 1.pdf", None)],
)  # fmt: skip
def test_whose_a_laid_file_is_is_read_from_the_name_the_claim_gave_it(name: str, whose: str | None) -> None:
    from document_deliverables.seat.calls.seat_calls import library_name, library_whose

    assert library_whose(name) == whose
    entry = {"attorney": "Mary O'Brien", "set_type": "requests_for_admission"}
    assert library_whose(library_name("examples", 4, entry)) == "Mary O Brien"


def test_a_signer_whose_key_holds_the_separator_keeps_their_own(tmp_path):
    """A key with the name's own separator in it: the signer's and the firm's files stay, another's goes."""
    from document_deliverables.library.by_hand import library_lead
    from document_deliverables.seat.calls.seat_calls import library_name

    for n, who in enumerate(["dana lee - whitlow", "priya okafor", None], 1):
        (tmp_path / library_name("examples", n, {"attorney": who, "set_type": "special - sets"})).write_bytes(b"x")
    gone = [p.name for p in library_lead.others_laid(tmp_path, "dana lee - whitlow")]
    assert len(gone) == 1 and "priya okafor" in gone[0]


class _Named(_Seat):
    """A row whose class is the pack's kind word (2026-12-16: ``discovery_responses``), the library asked by the
    lead's own word for it."""

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        got = super().__call__(op, args)
        return got | {"row": {**got["row"], "document_class": "discovery_responses"}} if op == "handover_row" else got


def test_a_row_named_by_the_packs_kind_word_is_paired_with_the_library_slot_the_lead_asked_for(
    tmp_path: Path, capsys: Any
) -> None:
    """FALSIFIER: pair a library folder with the claim's by name alone and nothing is taken out, nor refused."""
    seat = _Named(ANN, [_e(b"ann rfa", RFA, "ann roe"), _e(b"kit rfa", RFA, "kit moss")])
    home = tmp_path / "workrunner" / ROW
    examples = _claim(home, seat)
    row = {"id": ROW, "document_class": "discovery_responses"}
    (tmp_path / "inbox").mkdir(exist_ok=True)
    (tmp_path / "inbox" / f"task-monitor-20261215T000000-{ROW}.md").write_text("A firm request.\n")
    row_tools.run("library", seat, home, ROW, ["discovery_response"])
    assert [n for n in _names(examples) if "kit moss" in n] == [] and _names(examples)
    _claim(home, seat)  # put back
    findings, _notes = library_lead.whose_findings(home, row, ["Responses.docx"])
    assert [f["code"] for f in findings] == [library_lead.PRESENT]


class _Demand(_Seat):
    """A demand row: one slot for each variant, each laid out in its own sub-folder."""

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        got = super().__call__(op, args)
        if op != "handover_row":
            return got
        row = {k: v for k, v in got["row"].items() if k != "document_class"}
        return got | {"row": row | {"envelope": {"work_kind": "demand"}}}


def test_a_demand_rows_variant_is_paired_by_its_folder_whatever_name_the_lead_asked_by(
    tmp_path: Path, capsys: Any
) -> None:
    """A shape the fix was not built from: the claim's sub-folder per variant, the lead asking by the kind's name.
    The other variant, which the library answered nothing for, keeps what the claim laid out."""
    seat = _Demand(ANN, [KIT, FIRM], kind="demand_letter.pre_suit")
    home = tmp_path / "workrunner" / ROW
    pre, lit = home / "inputs" / "examples" / "pre_suit", home / "inputs" / "examples" / "litigation"
    for folder in (pre, lit):
        base = home / "inputs" / "base" / folder.name
        folder.mkdir(parents=True)
        base.mkdir(parents=True)
        seat.op_library(seat.kind, str(base), str(folder))
    (tmp_path / "inbox").mkdir(exist_ok=True)
    (tmp_path / "inbox" / f"task-monitor-20261215T000000-{ROW}.md").write_text("A firm request.\n")
    row_tools.run("library", seat, home, ROW, ["demand"])
    assert _names(pre) == ["example - any set - firm - 2.docx"] and len(_names(lit)) == 2


class _Unreached(_Seat):
    """The seat answers the library and never the voice: the call stops after the slot's record was rewritten."""

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        return {"ok": False, "error": "seat_unreachable"} if op == "voice" else super().__call__(op, args)


def test_the_count_of_what_was_taken_out_outlives_a_call_that_stops_early(tmp_path: Path, capsys: Any) -> None:
    """FALSIFIER: keep the count in the choice record alone and a call that stops after rewriting it loses it."""
    seat = _Seat(ANN, [KIT, LEE, FIRM], kind="memo")
    _claim(tmp_path / "workrunner" / ROW, seat)
    _library(tmp_path, seat, capsys)
    stopped = _Unreached(ANN, [KIT, LEE, FIRM], kind="memo")
    end, home, _out = _library(tmp_path, stopped, capsys)
    assert end.startswith("voice_") and library_lead.removed(home / "library" / "memo") == 3
    assert _record(home, "memo")[library_lead.REMOVED] == 3
    _library(tmp_path, seat, capsys)
    assert _record(home, "memo")[library_lead.REMOVED] == 3


def test_once_the_library_answered_the_check_reads_none_of_the_claims_forms(tmp_path: Path, capsys: Any) -> None:
    """result_structure.references: a slot whose examples the library emptied falls back to no form of the claim's,
    every attorney's. FALSIFIER: read the claim's base once its examples are gone and Kit's form stands as the paper."""
    from document_deliverables.support import result_structure

    seat = _Seat(ANN, [_e(b"ann", None, "ann roe")], base=[_e(b"kit form", None, "kit moss")], kind="memo")
    home = tmp_path / "workrunner" / ROW
    _claim(home, seat)
    (home / "inputs" / "examples" / "example - any set - ann roe - 1.docx").unlink()
    assert home / "inputs" / "base" in result_structure.references(home, _row("memo"))
    _library(tmp_path, seat, capsys)
    _claim(home, seat)  # put back
    assert not [p for p in result_structure.references(home, _row("memo")) if "inputs" in p.parts]
