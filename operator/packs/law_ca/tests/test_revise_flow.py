"""A revision changes only what was asked (design 2026-12-07): the request is pinned by code, the agent's changes
are admitted only against it, code writes and proves them, a separate check judges only the changed parts,
and a revision files all its changes or none. Invented documents (revise_support.py) against a stand-in Ctx.

The six real failure shapes of the 2026-12-07 practice run, as analogues: a revision that reversed answers it
was not asked about; one that replaced the signature and dropped the notes; one that added an address no
file states; one that renumbered items; one that built an exhibit past the ceiling; and the one that was
right (a targeted change, everything else byte for byte).
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.discovery import companion
from packs.law_ca.documents import job
from packs.law_ca.documents.revise import changes as ch
from packs.law_ca.documents.revise import named, units
from packs.law_ca.tests import revise_support as rs
from workrunner.api import MAX_KEPT_BYTES, Done, NeedHelp

KINDS = Path(__file__).resolve().parents[1] / "kinds"
SPEC = job.Spec(
    draft_brief=lambda **_: "draft",
    check_brief=lambda **_: "check",
    checker_codes=("rule_broken", "could_not_read"),
    need_codes=("example_needed",),
    numbered=True,
    exhibits=True,
)
MEMO_SPEC = job.Spec(
    draft_brief=lambda **_: "draft",
    check_brief=lambda **_: "check",
    checker_codes=("rule_broken",),
    need_codes=("example_needed",),
    numbered=False,
    exhibits=False,
)
DOC = "Responses to Special Interrogatories.docx"
BRIEF = "Mediation Brief.docx"
OBJ = "Responding Party objects to this interrogatory as vague and overbroad."
SHORT = "Responding Party objects to this interrogatory as vague."


class Ctx:
    """The runner's Ctx as the revision path uses it; each work run answers with the file the test scripted."""

    def __init__(self, tmp: Path, ask: str, runs: dict[str, Any], delivered: dict[str, bytes]) -> None:
        self.tmp, self.ask, self.runs = tmp, ask, runs
        self.blobs: dict[str, bytes] = {}
        self.effects: list[dict[str, Any]] = []
        self.results: dict[str, Any] = {}
        self.calls: list[str] = []
        self.briefs: dict[str, str] = {}
        self.work_reads: dict[str, list[Any]] = {}
        self.reads: list[str] = []
        for d in ("delivered", "matter"):
            (tmp / d).mkdir(parents=True, exist_ok=True)
        for name, data in delivered.items():
            (tmp / "delivered" / name).write_bytes(data)
        (tmp / "rules.txt").write_text("1. [layout] Use the caption.\n")
        self.saved: Any = None

    def inputs(self) -> dict[str, Any]:
        return {"matter": "M-1", "ask": self.ask, "revise": True}

    def read(self, target: str, query: dict[str, Any]) -> Any:
        self.reads.append(target)
        if target == "pdf_facts":
            if query["file"] in self.pdfs:
                size, pages = self.pdfs[query["file"]]
                return {"bytes": size, "pages": pages}
            return {"bytes": 2000 * 1024 * 1024, "pages": 10}  # a scan whose three pages pass the ceiling
        if target == "cut_pages":
            if query.get("file") not in self.pdfs:
                raise AssertionError("nothing may be cut once the estimate is past the ceiling")
            out = self.tmp / f"cut-{len(self.reads)}.pdf"
            out.write_bytes(b"%PDF " + json.dumps(query).encode())
            return {"path": str(out)}
        if target == "delivered_unchanged":  # the Doorway's check before filing: the firm changed none since
            return {"changed": [f for f in query["files"] if f in self.changed], "unknown": []}
        if target == "file_text":
            raise KeyError("no text read served")
        where = {"rules": "rules.txt", "matter_files": "matter", "delivered": "delivered"}[target]
        return {"path": str(self.tmp / where)}

    def keep(self, name: str, data: bytes) -> dict[str, Any]:
        sha = hashlib.sha256(data).hexdigest()
        self.blobs[sha] = data
        return {"name": name, "sha256": sha, "size": len(data)}

    #: Small PDFs on the matter, by name: (bytes, pages). Any other is a scan past the ceiling.
    pdfs: dict[str, tuple[int, int]] = {}
    #: Delivered files the firm changed after the revision read them.
    changed: tuple[str, ...] = ()

    def scratch(self) -> str:
        (self.tmp / "scratch").mkdir(exist_ok=True)
        return str(self.tmp / "scratch")

    def keep_file(self, name: str, file: str) -> dict[str, Any]:
        return self.keep(name, (self.tmp / "scratch" / file).read_bytes())

    def kept(self, ref: dict[str, Any]) -> bytes:
        assert ref["size"] <= MAX_KEPT_BYTES
        return self.blobs[ref["sha256"]]

    def work(self, call_key: str, brief: str, *, reads: list[Any], timeout_s: int, **_: Any) -> dict[str, Any]:
        self.calls.append(call_key)
        self.briefs[call_key] = brief
        self.work_reads[call_key] = reads
        name = "check.json" if call_key in ("check", "check_again", "recheck") else "changes.json"
        name = "located.json" if call_key == "locate" else name
        reply = self.runs[call_key]
        reply = reply(self) if callable(reply) else reply
        return {"ok": True, "files": [self.keep(name, json.dumps(reply).encode())], "usage_micros": 0}

    def answer(self, code: str) -> None:
        return None

    def second_note(self) -> dict[str, Any] | None:
        return getattr(self, "second", None)

    def result_of(self, step_id: str) -> Any:
        return self.results[step_id]

    def save(self, value: Any) -> None:
        self.saved = value

    def effect(self, key: str, target: str, payload: dict[str, Any]) -> None:
        self.effects.append(payload)

    def should_pause(self) -> bool:
        return False


def _through(ctx: Ctx, spec: job.Spec = SPEC, kind: str = "discovery_responses") -> Any:
    j = job.Job(spec, KINDS / kind)
    drafted = j.run_step("draft", ctx)
    if not isinstance(drafted, Done):
        return drafted
    ctx.results["draft"] = drafted.result
    checked = j.run_step("check", ctx)
    if isinstance(checked, Done):
        ctx.results["check"] = checked.result
        j.run_step("file", ctx)
    return checked


def _all_met(ctx: Ctx) -> dict[str, Any]:
    rows = ctx.results.get("draft", {}).get("changes") or []
    # The check sees only the changed parts: its brief names each change's id; every one met.
    ids = [int(x) for x in __import__("re").findall(r"- id (\d+):", ctx.briefs[ctx.calls[-1]])] or [
        r["id"] for r in rows
    ]
    # A stand-in for the checker: it says what it saw, as the brief asks of a new exhibit's pages.
    met = [{"id": i, "verdict": "met", "say": "The pages are what the request names."} for i in ids]
    # A located revision's check also judges the request whole (revise/flow.py ``_failures``): every ask made.
    return {"changes": met, "request": {"verdict": "complete", "say": ""}}


def _change(
    quote: str, target: str, part: str, kind: str, text: str = "", file: str = DOC, **more: Any
) -> dict[str, Any]:
    return {"quote": quote, "file": file, "target": target, "part": part, "kind": kind, "text": text, **more}


def _filed(ctx: Ctx, name: str) -> bytes:
    ref = next(p for p in ctx.effects if p["name"] == name)
    return ctx.blobs[ref["sha256"]]


def _same_except(before: bytes, after: bytes, changed: set[str]) -> None:
    """Every unit not in ``changed`` reads exactly as before, and every other part of the package is the same bytes."""
    ub, ua = units.read(before), units.read(after)
    for u in ub.units:
        if u.id in changed:
            continue
        assert ua.unit(u.id) is not None and ua.unit(u.id).parts == u.parts, u.id
    zb, za = zipfile.ZipFile(io.BytesIO(before)), zipfile.ZipFile(io.BytesIO(after))
    for name in zb.namelist():
        if name != "word/document.xml":
            assert zb.read(name) == za.read(name), name


# ---- section 5 ----------------------------------------------------------------------------------------


def test_shorten_the_objections_to_two_items_changes_those_two_and_nothing_else(tmp_path: Path) -> None:
    ask = "Please shorten the objections to 2 and 4."
    quote = "shorten the objections to 2 and 4"
    runs = {
        "propose": {
            "changes": [
                _change(quote, "item:2", "objections", "shorten", SHORT),
                _change(quote, "item:4", "objections", "shorten", SHORT),
            ]
        },
        "check": _all_met,
    }
    before = rs.responses()
    ctx = Ctx(tmp_path, ask, runs, {DOC: before})
    got = _through(ctx)
    assert isinstance(got, Done), got
    after = _filed(ctx, DOC)
    assert next(p for p in ctx.effects if p["name"] == DOC)["revises"] == DOC
    ua = units.read(after)
    assert ua.unit("item:2").parts["objections"] == SHORT and ua.unit("item:4").parts["objections"] == SHORT
    _same_except(before, after, {"item:2", "item:4"})
    assert ctx.calls == ["propose", "check"]  # one paid run, one check: no redraft exists
    assert "BEFORE" in ctx.briefs["check"] and "State whether fact number 1" not in ctx.briefs["check"]


def test_a_sentence_added_to_an_answer_from_the_request_is_written_after_the_answers_own(tmp_path: Path) -> None:
    ask = 'Add "Responding Party also saw Dr. Lee on March 3, 2026." to the answer to 3.'
    quote = 'Add "Responding Party also saw Dr. Lee on March 3, 2026." to the answer to 3'
    added = "Responding Party also saw Dr. Lee on March 3, 2026."
    runs = {"propose": {"changes": [_change(quote, "item:3", "answer", "add_sentence", added)]}, "check": _all_met}
    before = rs.responses()
    ctx = Ctx(tmp_path, ask, runs, {DOC: before})
    assert isinstance(_through(ctx), Done)
    after = units.read(_filed(ctx, DOC))
    assert after.unit("item:3").parts["answer"] == f"No. {added}"
    _same_except(before, _filed(ctx, DOC), {"item:3"})


def test_the_second_agents_note_reaches_the_revisions_proposal_never_its_check(tmp_path: Path) -> None:
    ask = "Please shorten the objections to 2 and 4."
    quote = "shorten the objections to 2 and 4"
    changes = [
        _change(quote, "item:2", "objections", "shorten", SHORT),
        _change(quote, "item:4", "objections", "shorten", SHORT),
    ]
    ctx = Ctx(tmp_path, ask, {"propose": {"changes": changes}, "check": _all_met}, {DOC: rs.responses()})
    ctx.second = {"note": "Write changes.json before anything else.", "held": []}
    assert isinstance(_through(ctx), Done)
    assert "Write changes.json before anything else." in ctx.briefs["propose"]
    assert "Write changes.json before anything else." not in ctx.briefs["check"]


def test_an_added_fact_neither_the_request_nor_a_cited_file_states_is_asked_once_then_held_unfiled(
    tmp_path: Path,
) -> None:
    """Failure shape 3: unsourced addresses were added. Code's mode check fails it, the one re-ask fails it
    again, and nothing is filed."""
    ask = "Add the clinic's address to the answer to 5."
    quote = "Add the clinic's address to the answer to 5"
    bad = _change(quote, "item:5", "answer", "add_sentence", "Mesa Clinic is at 1400 North Central Avenue.")
    runs = {"propose": {"changes": [bad]}, "check": _all_met, "repropose": {"changes": [bad]}, "recheck": _all_met}
    ctx = Ctx(tmp_path, ask, runs, {DOC: rs.responses()})
    got = _through(ctx)
    assert isinstance(got, NeedHelp) and got.stop_code == ch.CHECK_FAILED
    assert "1400" in got.tried and ctx.effects == []
    assert ctx.calls == ["propose", "check", "repropose", "recheck"]


def test_an_added_fact_cited_to_a_matter_file_that_states_it_is_filed(tmp_path: Path) -> None:
    ask = "Add the clinic's address to the answer to 5."
    quote = "Add the clinic's address to the answer to 5"
    good = _change(
        quote, "item:5", "answer", "add_sentence", "Mesa Clinic is at 1400 North Central Avenue.", cites=["intake.txt"]
    )
    ctx = Ctx(tmp_path, ask, {"propose": {"changes": [good]}, "check": _all_met}, {DOC: rs.responses()})
    (tmp_path / "matter" / "intake.txt").write_text("Treated at Mesa Clinic, 1400 North Central Avenue.")
    assert isinstance(_through(ctx), Done)


def test_the_caption_changed_to_the_amended_complaints_values_confirmed_in_that_pleading(tmp_path: Path) -> None:
    ask = "Change the caption to the amended complaint's."
    quote = "Change the caption to the amended complaint's"
    cite = ["First Amended Complaint.txt"]
    runs = {
        "propose": {
            "changes": [
                _change(quote, "caption:case_number", "whole", "caption_field", "24CV0118-A", cites=cite),
                _change(
                    quote,
                    "caption:title",
                    "whole",
                    "caption_field",
                    "PLAINTIFF'S RESPONSES TO SPECIAL INTERROGATORIES, SET TWO",
                    cites=cite,
                ),
            ]
        },
        "check": _all_met,
    }
    before = rs.responses()
    ctx = Ctx(tmp_path, ask, runs, {DOC: before})
    (tmp_path / "matter" / "First Amended Complaint.txt").write_text(
        "Case No. 24CV0118-A\nPLAINTIFF'S RESPONSES TO SPECIAL INTERROGATORIES, SET TWO"
    )
    assert isinstance(_through(ctx), Done)
    after = units.read(_filed(ctx, DOC))
    assert after.unit("caption:case_number").parts["whole"] == "24CV0118-A"
    _same_except(before, _filed(ctx, DOC), {"caption:case_number", "caption:title"})


def test_a_caption_value_the_cited_pleading_does_not_hold_is_not_filed(tmp_path: Path) -> None:
    ask = "Change the case number in the caption."
    quote = "Change the case number in the caption"
    wrong = _change(quote, "caption:case_number", "whole", "caption_field", "99CV9999", cites=["FAC.txt"])
    runs = {"propose": {"changes": [wrong]}, "check": _all_met, "repropose": {"changes": [wrong]}, "recheck": _all_met}
    ctx = Ctx(tmp_path, ask, runs, {DOC: rs.responses()})
    (tmp_path / "matter" / "FAC.txt").write_text("Case No. 24CV0118-A")
    got = _through(ctx)
    assert isinstance(got, NeedHelp) and got.stop_code == ch.CHECK_FAILED and ctx.effects == []


def test_redo_the_whole_thing_is_no_revision_and_nothing_is_paid_for(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path, "Please redo the whole thing, it is wrong.", {}, {DOC: rs.responses()})
    got = _through(ctx)
    assert isinstance(got, NeedHelp) and got.stop_code == named.NOT_A_REVISION
    assert ctx.calls == [] and ctx.effects == []


def test_a_number_the_document_lacks_files_none_of_the_changes(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path, "Shorten the objections to 2 and 9.", {}, {DOC: rs.responses()})
    got = _through(ctx)
    assert isinstance(got, NeedHelp) and got.stop_code == named.NO_SUCH_NUMBER
    assert ctx.calls == [] and ctx.effects == []


def test_two_documents_a_number_in_one_resolves_to_it_and_in_both_asks_which(tmp_path: Path) -> None:
    other = rs.responses()  # items 1 to 5 in both; the brief has none
    docs = {DOC: rs.responses(), "Second Set.docx": other}
    docs_units = {k: units.read(v) for k, v in docs.items()}
    with pytest.raises(named.Unpinned) as which:
        named.pin("Shorten the objection to 2.", docs_units)
    assert which.value.code == named.WHICH_DOCUMENT
    mixed = {DOC: units.read(rs.responses()), BRIEF: units.read(rs.brief())}
    assert named.pin("Shorten the objection to 2.", mixed) == [named.Target(DOC, "item:2", "objections")]


def test_a_hand_edit_since_delivery_survives_the_revision(tmp_path: Path) -> None:
    """The changes apply to the file as the firm has it now: an edit made by hand to item 1 stays."""
    edited = rs.responses().replace(b"", b"")  # the delivered bytes are what the Doorway serves now
    raw = zipfile.ZipFile(io.BytesIO(edited))
    xml = (
        raw.read("word/document.xml")
        .decode()
        .replace("Responding Party saw the light turn red.", "Responding Party saw the light turn amber.")
    )
    from packs.law_ca.wordxml import with_xml

    edited = with_xml(edited, xml)
    quote = "shorten the objections to 4"
    ctx = Ctx(
        tmp_path,
        "Please shorten the objections to 4.",
        {"propose": {"changes": [_change(quote, "item:4", "objections", "shorten", SHORT)]}, "check": _all_met},
        {DOC: edited},
    )
    assert isinstance(_through(ctx), Done)
    assert "turn amber" in units.read(_filed(ctx, DOC)).unit("item:2").parts["answer"]


def test_a_revision_of_a_revision_reads_the_units_fresh(tmp_path: Path) -> None:
    quote = "shorten the objections to 4"
    first = Ctx(
        tmp_path / "a",
        "Please shorten the objections to 4.",
        {"propose": {"changes": [_change(quote, "item:4", "objections", "shorten", SHORT)]}, "check": _all_met},
        {DOC: rs.responses()},
    )
    assert isinstance(_through(first), Done)
    once = _filed(first, DOC)
    quote2 = "shorten the objections to 2"
    second = Ctx(
        tmp_path / "b",
        "Now shorten the objections to 2.",
        {"propose": {"changes": [_change(quote2, "item:2", "objections", "shorten", SHORT)]}, "check": _all_met},
        {DOC: once},
    )
    assert isinstance(_through(second), Done)
    twice = units.read(_filed(second, DOC))
    assert twice.unit("item:4").parts["objections"] == SHORT and twice.unit("item:2").parts["objections"] == SHORT
    _same_except(once, _filed(second, DOC), {"item:2"})


def test_insert_a_new_request_after_a_number_renumbers_and_is_held_before_any_paid_run(tmp_path: Path) -> None:
    """Failure shape 4: items were renumbered."""
    ctx = Ctx(tmp_path, "Insert a new interrogatory after 2 asking about the weather.", {}, {DOC: rs.responses()})
    got = _through(ctx)
    assert isinstance(got, NeedHelp) and got.stop_code == named.RENUMBERS and ctx.calls == []


def test_a_new_item_added_at_the_end_is_appended_as_the_next_number(tmp_path: Path) -> None:
    ask = "Add a new interrogatory asking whether fact number 6 is true."
    quote = "Add a new interrogatory asking whether fact number 6 is true"
    parts = {"request": "State whether fact number 6 is true.", "objections": OBJ, "answer": "No."}
    runs = {"propose": {"changes": [_change(quote, "item:6", "whole", "append_item", parts=parts)]}, "check": _all_met}
    before = rs.responses()
    ctx = Ctx(tmp_path, ask, runs, {DOC: before})
    assert isinstance(_through(ctx), Done), ctx.saved
    after = units.read(_filed(ctx, DOC))
    assert after.unit("item:6").parts["request"] == parts["request"]
    _same_except(before, _filed(ctx, DOC), {"item:6"})


# ---- the six real failure shapes, as analogues -------------------------------------------------------------


def test_shape_1_a_reply_that_reverses_an_answer_it_was_not_asked_about_is_refused(tmp_path: Path) -> None:
    quote = "shorten the objections to 2"
    runs = {
        "propose": {
            "changes": [
                _change(quote, "item:2", "objections", "shorten", SHORT),
                _change(quote, "item:1", "answer", "replace", "No."),  # yes made no: an unnamed unit
            ]
        }
    }
    ctx = Ctx(tmp_path, "Please shorten the objections to 2.", runs, {DOC: rs.responses()})
    got = _through(ctx)
    assert isinstance(got, NeedHelp) and got.stop_code == ch.CHANGE_REFUSED and ctx.effects == []
    assert "item:1" in got.tried


def test_shape_2_a_reply_that_rewrites_the_signature_and_the_notes_is_refused(tmp_path: Path) -> None:
    quote = "shorten the objections to 2"
    runs = {
        "propose": {
            "changes": [
                _change(quote, "item:2", "objections", "shorten", SHORT),
                _change(quote, "signature", "whole", "replace", "By: Jane Roe"),
                _change(quote, "section:1", "whole", "replace", ""),
            ]
        }
    }
    ctx = Ctx(tmp_path, "Please shorten the objections to 2.", runs, {DOC: rs.responses()})
    got = _through(ctx)
    assert isinstance(got, NeedHelp) and got.stop_code == ch.CHANGE_REFUSED and ctx.effects == []


def test_shape_3_an_unsourced_address_is_never_filed(tmp_path: Path) -> None:
    test_an_added_fact_neither_the_request_nor_a_cited_file_states_is_asked_once_then_held_unfiled(tmp_path)


def test_shape_4_items_renumbered_are_held(tmp_path: Path) -> None:
    test_insert_a_new_request_after_a_number_renumbers_and_is_held_before_any_paid_run(tmp_path)


def test_shape_5_an_exhibit_whose_estimate_passes_the_ceiling_is_held_and_nothing_is_cut(tmp_path: Path) -> None:
    ask = "Add the Huge Scan records to Exhibit 1 as an exhibit."
    quote = "Add the Huge Scan records to Exhibit 1 as an exhibit"
    runs = {
        "propose": {
            "changes": [
                _change(
                    quote,
                    "",
                    "whole",
                    "exhibit_add",
                    exhibit="Exhibit 1 - Records.pdf",
                    mode="append",
                    source={"file": "104 Huge Scan.pdf", "pages": [1, 2, 3]},
                )
            ]
        }
    }
    ctx = Ctx(tmp_path, ask, runs, {DOC: rs.responses(), "Exhibit 1 - Records.pdf": b"%PDF the firm's exhibit"})
    got = _through(ctx)
    assert isinstance(got, NeedHelp) and got.stop_code == "revise_exhibit_too_large"
    assert "cut_pages" not in ctx.reads and ctx.effects == [] and ctx.calls == ["propose"]


def test_shape_6_the_targeted_change_is_filed_with_everything_else_byte_for_byte(tmp_path: Path) -> None:
    ask = "Change the answer to 5 to: Dr. Lee at Mesa Clinic, and Dr. Park at Desert Ortho."
    # The new names come from the request: the change quotes the words that give them.
    quote = "Change the answer to 5 to: Dr. Lee at Mesa Clinic, and Dr. Park at Desert Ortho"
    text = "Without waiving said objections, Responding Party responds as follows: Dr. Lee at Mesa Clinic, and Dr. Park at Desert Ortho."
    runs = {"propose": {"changes": [_change(quote, "item:5", "answer", "replace", text)]}, "check": _all_met}
    before = rs.responses()
    ctx = Ctx(tmp_path, ask, runs, {DOC: before})
    assert isinstance(_through(ctx), Done)
    _same_except(before, _filed(ctx, DOC), {"item:5"})
    assert [p["name"] for p in ctx.effects] == [DOC]  # no exhibit refiled, no note where the firm had none


# ---- the check, the re-ask and the note --------------------------------------------------------------------


def test_a_change_the_check_finds_not_met_is_asked_for_once_and_filed_when_it_then_passes(tmp_path: Path) -> None:
    quote = "shorten the objections to 2 and 4"
    longer = OBJ + " It is also unduly burdensome."
    runs = {
        "propose": {
            "changes": [
                _change(quote, "item:2", "objections", "shorten", SHORT),
                _change(quote, "item:4", "objections", "replace", longer),
            ]
        },
        "check": lambda c: {
            "changes": [{"id": 1, "verdict": "met"}, {"id": 2, "verdict": "not_met", "say": "not shorter"}]
        },
        "repropose": {"changes": [_change(quote, "item:4", "objections", "shorten", SHORT)]},
        "recheck": _all_met,
    }
    ctx = Ctx(tmp_path, "Shorten the objections to 2 and 4.", runs, {DOC: rs.responses()})
    got = _through(ctx)
    assert isinstance(got, Done) and got.result["revised"] is True
    assert (
        "item:4" in ctx.briefs["repropose"] and "item:2 objections" not in ctx.briefs["repropose"].split("refused")[1]
    )
    assert "id 1:" not in ctx.briefs["recheck"]  # only the re-asked change is checked again
    assert units.read(_filed(ctx, DOC)).unit("item:4").parts["objections"] == SHORT


def test_the_firms_note_keeps_its_lines_about_parts_the_revision_did_not_change(tmp_path: Path) -> None:
    note = companion.docx(
        [
            {"file": DOC, "request": "2", "code": "rule_broken", "rule": None},
            {"file": DOC, "request": "5", "code": "rule_broken", "rule": None},
        ],
        {"rule_broken": "The response may not follow one of the firm's recorded rules."},
        {},
    )
    quote = "shorten the objections to 2"
    runs = {"propose": {"changes": [_change(quote, "item:2", "objections", "shorten", SHORT)]}, "check": _all_met}
    ctx = Ctx(tmp_path, "Please shorten the objections to 2.", runs, {DOC: rs.responses(), companion.NAME: note})
    assert isinstance(_through(ctx), Done)
    filed = next(p for p in ctx.effects if p["name"] == companion.NAME)
    assert filed["revises"] == companion.NAME and filed["role"] == "attorney_notes"
    text = zipfile.ZipFile(io.BytesIO(_filed(ctx, companion.NAME))).read("word/document.xml").decode()
    assert "Request 5:" in text and "Request 2:" not in text and companion.TITLE in text


def test_a_note_with_no_line_about_a_changed_part_is_not_filed_again(tmp_path: Path) -> None:
    note = companion.docx(
        [{"file": DOC, "request": "5", "code": "rule_broken", "rule": None}], {"rule_broken": "x"}, {}
    )
    quote = "shorten the objections to 2"
    runs = {"propose": {"changes": [_change(quote, "item:2", "objections", "shorten", SHORT)]}, "check": _all_met}
    ctx = Ctx(tmp_path, "Please shorten the objections to 2.", runs, {DOC: rs.responses(), companion.NAME: note})
    assert isinstance(_through(ctx), Done)
    assert [p["name"] for p in ctx.effects] == [DOC]


def test_a_section_named_by_its_heading_is_the_one_changed_in_a_brief(tmp_path: Path) -> None:
    ask = "In the Damages section, say the bills total $51,900 instead."
    quote = "In the Damages section, say the bills total $51,900 instead"
    # A heading on a brief is located too (revise/located.py), so any other ask in the request is found.
    place = {"file": BRIEF, "target": "section:3", "words": "Plaintiff's medical bills total $48,200."}
    runs = {
        "locate": {"asks": [{"quote": quote, "places": [place]}], "no_change": [], "unclear": ""},
        "propose": {
            "changes": [
                _change(quote, "section:3", "whole", "replace", "Plaintiff's medical bills total $51,900.", file=BRIEF)
            ]
        },
        "check": _all_met,
    }
    before = rs.brief()
    ctx = Ctx(tmp_path, ask, runs, {BRIEF: before})
    assert isinstance(_through(ctx, MEMO_SPEC, "mediation_brief"), Done)
    _same_except(before, _filed(ctx, BRIEF), {"section:3"})


# ---- named.py and changes.py by themselves ------------------------------------------------------------------


@pytest.mark.parametrize(
    "ask,want",
    [
        ("Shorten the objections to 2 and 4.", {("item:2", "objections"), ("item:4", "objections")}),
        ("Fix No. 3.", {("item:3", "whole")}),
        ("Responses 1-3 need work", {("item:1", "whole"), ("item:2", "whole"), ("item:3", "whole")}),
        ("On 5, add the doctor's name.", {("item:5", "whole")}),
        ("Tighten all objections.", {(f"item:{n}", "objections") for n in range(1, 6)}),
        ("Please fix 2 and 4 for me", {("item:2", "whole"), ("item:4", "whole")}),
    ],
)
def test_named_reads_targets(ask: str, want: set[tuple[str, str]]) -> None:
    got = named.pin(ask, {DOC: units.read(rs.responses())})
    assert {(t.unit, t.part) for t in got} == want


@pytest.mark.parametrize(
    "ask",
    [
        "Case No. 24-01877 needs a look at the response to 2.",
        "We spent 5 hours on response 2.",
        "The bill was $4 for response 2.",
    ],
)
def test_a_figure_that_is_no_item_number_is_never_read_as_one(ask: str) -> None:
    got = named.pin(ask, {DOC: units.read(rs.responses())})
    assert {t.unit for t in got} == {"item:2"}


def test_a_quoted_string_in_exactly_one_paragraph_is_its_target() -> None:
    got = named.pin('Change "This case arises from a collision" to say intersection.', {BRIEF: units.read(rs.brief())})
    assert got == [named.Target(BRIEF, "section:1", "whole")]


def test_every_number_the_request_names_must_sit_inside_an_admitted_quote() -> None:
    docs = {DOC: units.read(rs.responses())}
    ask = "Shorten the objections to 2. Also look at response 4."
    pinned = named.pin(ask, docs)
    only_two = ch.parse({"changes": [_change("Shorten the objections to 2", "item:2", "objections", "shorten", SHORT)]})
    with pytest.raises(ch.Refused):
        ch.admit(only_two, ask, docs, pinned)


def test_a_quote_that_is_not_the_requests_own_words_is_refused() -> None:
    docs = {DOC: units.read(rs.responses())}
    ask = "Shorten the objections to 2."
    proposed = ch.parse({"changes": [_change("rewrite the objections to 2", "item:2", "objections", "shorten", SHORT)]})
    with pytest.raises(ch.Refused):
        ch.admit(proposed, ask, docs, named.pin(ask, docs))


def test_a_shortened_text_that_adds_a_figure_or_is_not_shorter_fails_the_mode_check() -> None:
    p = ch.parse({"changes": [_change("q", "item:2", "objections", "shorten", "x")]})[0]
    assert ch.mode_problem(p, OBJ, OBJ + " More.", lambda f: None).startswith("not shorter")
    assert "2025" in ch.mode_problem(p, OBJ, "Responding Party objects (2025).", lambda f: None)
    assert ch.mode_problem(p, OBJ, SHORT, lambda f: None) == ""


def test_an_appended_item_makes_the_documents_stated_count_one_more_by_code(tmp_path: Path) -> None:
    """The second implied target: a document that states how many items it has says the new count."""
    from packs.law_ca.wordxml import read_xml, with_xml

    base = rs.responses()
    stated = with_xml(
        base,
        read_xml(base).replace(
            "Plaintiff responds to the interrogatories as follows.",
            "Plaintiff responds to the following 5 special interrogatories.",
        ),
    )
    ask = "Add a new interrogatory asking whether fact number 6 is true."
    quote = "Add a new interrogatory asking whether fact number 6 is true"
    parts = {"request": "State whether fact number 6 is true.", "objections": OBJ, "answer": "No."}
    runs = {"propose": {"changes": [_change(quote, "item:6", "whole", "append_item", parts=parts)]}, "check": _all_met}
    ctx = Ctx(tmp_path, ask, runs, {DOC: stated})
    assert isinstance(_through(ctx), Done)
    after = units.read(_filed(ctx, DOC))
    assert after.unit("para:3").parts["whole"] == "Plaintiff responds to the following 6 special interrogatories."
    _same_except(stated, _filed(ctx, DOC), {"item:6", "para:3"})


def test_two_new_items_in_one_revision_are_appended_in_order_each_numbered_on_from_the_last(tmp_path: Path) -> None:
    """The firm asks for several at once: each is appended after the one before, and each step is proven."""
    from packs.law_ca.wordxml import read_xml, with_xml

    base = rs.responses()
    stated = with_xml(
        base,
        read_xml(base).replace(
            "Plaintiff responds to the interrogatories as follows.",
            "Plaintiff responds to the following 5 special interrogatories.",
        ),
    )
    ask = "Add two new interrogatories asking whether facts number 6 and 7 are true."
    quote = "Add two new interrogatories asking whether facts number 6 and 7 are true"

    def item(n: int) -> dict[str, str]:
        return {"request": f"State whether fact number {n} is true.", "objections": OBJ, "answer": "No."}

    changes = [  # given out of order: code appends them in number order
        _change(quote, "item:7", "whole", "append_item", parts=item(7)),
        _change(quote, "item:6", "whole", "append_item", parts=item(6)),
    ]
    ctx = Ctx(tmp_path, ask, {"propose": {"changes": changes}, "check": _all_met}, {DOC: stated})
    assert isinstance(_through(ctx), Done), ctx.saved
    after = units.read(_filed(ctx, DOC))
    assert [u.number for u in after.items()] == ["1", "2", "3", "4", "5", "6", "7"]
    assert after.unit("item:7").parts["request"] == "State whether fact number 7 is true."
    assert after.unit("para:3").parts["whole"] == "Plaintiff responds to the following 7 special interrogatories."
    _same_except(stated, _filed(ctx, DOC), {"item:6", "item:7", "para:3"})


ARIAL = '<w:rPr><w:rFonts w:ascii="Arial" w:hAnsi="Arial"/><w:sz w:val="22"/></w:rPr>'
ARIAL_LABEL = '<w:rPr><w:rFonts w:ascii="Arial" w:hAnsi="Arial"/><w:b/><w:u w:val="single"/></w:rPr>'


def _firm_made() -> bytes:
    """A document this runner never made: the firm's own responses to requests for admission, in its own
    layout (no caption table, the answer in the response heading's paragraph, Arial, underlined labels)."""
    body = rs.para(rs.run("Case No. 23STCV04411", ARIAL), p_pr="<w:pPr/>") + rs.para(
        rs.run("DEFENDANT ACME CORP.'S RESPONSES TO REQUESTS FOR ADMISSION", ARIAL_LABEL), p_pr="<w:pPr/>"
    )
    for n, answer in ((1, "Admit."), (2, "Admit."), (3, "Deny.")):
        request = f" Admit that you received the letter dated March {n}, 2024."
        body += rs.para(rs.run(f"REQUEST FOR ADMISSION NO. {n}:", ARIAL_LABEL), rs.run(request, ARIAL), p_pr="<w:pPr/>")
        body += rs.para(
            rs.run(f"RESPONSE TO REQUEST FOR ADMISSION NO. {n}:", ARIAL_LABEL),
            rs.run(" " + answer, ARIAL),
            p_pr="<w:pPr/>",
        )
    return rs.docx(body + rs.para(rs.run("Dated: June 4, 2025", ARIAL), p_pr="<w:pPr/>"))


def test_a_revision_whose_draft_step_ran_on_the_old_version_is_made_on_the_new_path_at_its_check(
    tmp_path: Path,
) -> None:
    """A job resumed across the version bump: its draft step's result is the old redraft's (documents, no
    changes). Its check step reads the firm's files fresh and makes the revision here, never holding it."""
    quote = "shorten the objections to 2"
    runs = {"propose": {"changes": [_change(quote, "item:2", "objections", "shorten", SHORT)]}, "check": _all_met}
    before = rs.responses()
    ctx = Ctx(tmp_path, "Please shorten the objections to 2.", runs, {DOC: before})
    ctx.results["draft"] = {"result": {"documents": [{"file": DOC}]}, "documents": [], "usage_micros": 0}
    j = job.Job(SPEC, KINDS / "discovery_responses")
    checked = j.run_step("check", ctx)
    assert isinstance(checked, Done) and ctx.calls == ["propose", "check"]
    ctx.results["check"] = checked.result
    j.run_step("file", ctx)
    _same_except(before, _filed(ctx, DOC), {"item:2"})


def test_a_document_the_firm_made_itself_is_revised_like_any_other(tmp_path: Path) -> None:
    """Every document the firm has today was made by hand or by the old route: a revision of one works the
    same, the changed answer in the firm's own formatting and everything else byte for byte."""
    name = "Acme Responses to RFA.docx"
    ask = "Change the response to RFA 2 to: Deny."
    runs = {
        "propose": {
            "changes": [_change("Change the response to RFA 2", "item:2", "answer", "replace", "Deny.", file=name)]
        },
        "check": _all_met,
    }
    before = _firm_made()
    ctx = Ctx(tmp_path, ask, runs, {name: before})
    assert isinstance(_through(ctx), Done), ctx.saved
    after = _filed(ctx, name)
    assert units.read(after).unit("item:2").parts["answer"] == "Deny."
    from packs.law_ca.wordxml import read_xml, spans

    xml = read_xml(after)
    response = next(
        xml[s.start : s.end]
        for s in spans(xml, "w:p")
        if "RESPONSE TO REQUEST FOR ADMISSION NO. 2:" in xml[s.start : s.end]
    )
    assert ARIAL_LABEL in response and f"{ARIAL}<w:t" in response and "Deny." in response  # the firm's own formatting
    _same_except(before, after, {"item:2"})


# ---- review 2026-12-07 (each from the reviewer's failing case, made-up documents) ---------------------------

_BOLD = "<w:rPr><w:b/></w:rPr>"


def _set_doc(title: str, label: str, n: int, *, extra: str = "", index: str = "", first: int = 1) -> bytes:
    p, r = rs.para, rs.run
    body = p(r(title, _BOLD)) + extra
    for k in range(first, first + n):
        body += p(r(f"{label} NO. {k}:", _BOLD)) + p(r(f"Question {k}."))
    return rs.docx(body + p(r("Dated: December 1, 2026")) + index)


RFP = "Responses to RFP Set One.docx"


def _rfps(**more: Any) -> dict[str, Any]:
    return {
        RFP: units.read(_set_doc("RESPONSES TO REQUESTS FOR PRODUCTION, SET ONE", "REQUEST FOR PRODUCTION", 8, **more))
    }


@pytest.mark.parametrize(
    "ask,want",
    [
        ("Add the 3 photos the client sent to the response to RFP 6.", ["item:6"]),
        ("Shorten the answer to 6 and attach the 2 police reports.", ["item:6"]),
    ],
)
def test_finding_3_a_count_before_a_noun_is_never_read_as_an_item(ask: str, want: list[str]) -> None:
    assert [t.unit for t in named.pin(ask, _rfps())] == want


@pytest.mark.parametrize(
    "ask,count",
    [("Add 10 interrogatories about the cell phone.", 10), ("Add six interrogatories about the cell phone.", 6)],
)
def test_finding_3_an_append_takes_any_figure_and_number_words(ask: str, count: int) -> None:
    doc = {"SROGs.docx": units.read(_set_doc("SPECIAL INTERROGATORIES, SET ONE", "SPECIAL INTERROGATORY", 35))}
    assert [t.unit for t in named.pin(ask, doc)] == [f"item:{36 + k}" for k in range(count)]


def test_finding_4_a_set_no_delivered_document_is_never_another_sets_same_number() -> None:
    with pytest.raises(named.Unpinned) as held:
        named.pin("Please revise our response to Special Interrogatory No. 3 to add the treating doctor.", _rfps())
    assert held.value.code == named.NO_SUCH_NUMBER


#: 2026-12-14: a brief's revision that names discovery sets only as what its words are about (citations to remove)
#: was held as "no such number" though it named no number. Invented brief and requests (revise_support.brief).
_BRIEF_ASKS = [
    # the shape held live: sets named as citations to remove, a figure inserted, sections named by heading
    "Please revise the brief: remove the deposition, document production and interrogatory citations, add $12,500"
    " for future care in the Damages section, and rewrite the Statement of Facts as a narrative.",
    # variations the fix was not built from: other set names, other verbs, no correction word
    "Take the requests for admission and the form interrogatories out of the Introduction.",
    "Drop every cite to the special interrogatory answers from the Conclusion section.",
]


@pytest.mark.parametrize("ask", _BRIEF_ASKS)
def test_a_set_named_in_a_briefs_revision_without_a_number_pins_its_sections(ask: str) -> None:
    got = named.pin(ask, {BRIEF: units.read(rs.brief())})
    assert got and {t.file for t in got} == {BRIEF} and all(t.unit.startswith("section:") for t in got)


@pytest.mark.parametrize(
    "ask",
    [
        "Revise the brief to remove the interrogatory and production citations, and rewrite pain and suffering.",
        "Remove the deposition and document production cites, and add two figures for future care.",
    ],
)
def test_a_set_named_in_a_briefs_revision_that_pins_nothing_is_not_pinned_never_no_such_number(ask: str) -> None:
    with pytest.raises(named.Unpinned) as held:
        named.pin(ask, {BRIEF: units.read(rs.brief())})
    assert held.value.code == named.NOT_PINNED


def test_an_exhibit_falls_back_to_the_delivered_documents_when_a_named_set_was_not_delivered() -> None:
    ask = "Attach the scene photos as an exhibit and drop the special interrogatory cites."
    got = named.pin(ask, {BRIEF: units.read(rs.brief())})
    assert got == [named.Target(BRIEF, named.EXHIBIT, "whole")]
    # Delivered sets that are not the named one still hold: the exhibit never moves to another set's papers.
    with pytest.raises(named.Unpinned) as held:
        named.pin("Attach the scene photos as an exhibit to the special interrogatory responses.", _rfps())
    assert held.value.code == named.NO_SUCH_NUMBER


def test_a_brief_revision_naming_sets_reaches_the_agent_and_changes_only_its_section(tmp_path: Path) -> None:
    ask = "Remove the interrogatory citations and, in the Damages section, say the bills total $51,900 instead."
    quote = "in the Damages section, say the bills total $51,900 instead"
    from packs.law_ca.wordxml import read_xml, with_xml

    # The brief cites an interrogatory answer in its facts, so the first ask has something to remove. A brief's
    # heading is located (revise/located.py), so BOTH asks reach the agent: before, the first was dropped.
    plain = rs.brief()
    said, cited = "Two witnesses saw the collision.", "Two witnesses saw the collision (Resp. to Spec. Interrog. 4)."
    before = with_xml(plain, read_xml(plain).replace(said, cited))
    remove = "Remove the interrogatory citations and"  # a word joining two asks sits in one of their quotes
    located = {
        "asks": [
            {
                "quote": remove,
                "places": [{"file": BRIEF, "target": "section:2", "words": "Resp. to Spec. Interrog. 4"}],
            },
            {"quote": quote, "places": [{"file": BRIEF, "target": "section:3", "words": "$48,200"}]},
        ],
        "unclear": "",
    }
    facts = "The defendant ran the red light. Plaintiff was stopped.\n" + said
    changes = [
        _change(remove, "section:2", "whole", "shorten", facts, file=BRIEF),
        _change(quote, "section:3", "whole", "replace", "Plaintiff's medical bills total $51,900.", file=BRIEF),
    ]
    runs = {"locate": located, "propose": {"changes": changes}, "check": _all_met}
    ctx = Ctx(tmp_path, ask, runs, {BRIEF: before})
    assert isinstance(_through(ctx, MEMO_SPEC, "mediation_brief"), Done)
    _same_except(before, _filed(ctx, BRIEF), {"section:2", "section:3"})


def test_finding_5_an_exhibit_target_has_its_own_row_and_a_kind_without_exhibits_holds(tmp_path: Path) -> None:
    from packs.law_ca.documents.revise import flow

    docs = _rfps()
    pinned = named.pin("Please attach the scene photos as an exhibit to the response to RFP 1.", docs)
    rows = flow._target_rows(pinned, docs, "Exhibit 1 next")
    assert {"target": "exhibit", "label": "an exhibit", "text": "Exhibit 1 next"}.items() <= rows[-1].items()
    memo = {"memo.docx": units.read(rs.brief())}
    assert flow._target_rows([named.Target("memo.docx", named.EXHIBIT, "whole")], memo)[0]["target"] == "exhibit"
    # Review 2 R2-3: this request on a brief raised IndexError and retried until its attempts ran out.
    ask = "Please attach pages 3-5 of the police report as an exhibit to the brief."
    ctx = Ctx(tmp_path, ask, {}, {BRIEF: rs.brief()})
    held = _through(ctx, MEMO_SPEC, "mediation_brief")
    assert isinstance(held, NeedHelp) and held.stop_code == named.NOT_PINNED and ctx.calls == []


def _lettered(tmp_path: Path, mention: str, extra: str = "") -> Ctx:
    """A first draft's responses with lettered exhibits A and B and its index in the first draft's form."""
    p, r = rs.para, rs.run
    index = (
        p(r("INDEX OF EXHIBITS", _BOLD)) + p(r("EXHIBIT A: MEDICAL RECORDS")) + p(r("1. Mesa records.pdf (3 pages)"))
    )
    index += p(r("EXHIBIT B: MEDICAL BILLS")) + p(r("1. Mesa bill.pdf (1 page)"))
    doc = _set_doc(
        "RESPONSES TO REQUESTS FOR PRODUCTION, SET ONE", "REQUEST FOR PRODUCTION", 2, index=index, extra=extra
    )
    ask = "Please attach the scene photos as an exhibit to the response to RFP 1."
    quote = "attach the scene photos as an exhibit to the response to RFP 1"
    changes = [
        _change(quote, "item:1", "whole", "replace", mention, file=RFP),
        _change(
            quote,
            "",
            "whole",
            "exhibit_add",
            file=RFP,
            source={"file": "101 Scene Photos.pdf", "pages": ["1-2"]},
            responses=[1],
            thing="the scene photos",
        ),
    ]
    delivered = {RFP: doc, "Exhibit A - MEDICAL RECORDS.pdf": b"%PDF a", "Exhibit B - MEDICAL BILLS.pdf": b"%PDF b"}
    ctx = Ctx(tmp_path, ask, {"propose": {"changes": changes}, "check": _all_met}, delivered)
    ctx.pdfs = {"101 Scene Photos.pdf": (2_000, 2)}
    return ctx


def test_finding_6_a_new_exhibit_follows_the_first_drafts_letters_and_index(tmp_path: Path) -> None:
    """Review 1 finding 6: after lettered A and B a revision numbered its exhibit "Exhibit 1", its index line in
    another form, on whichever document came first. Now: Exhibit C, the first draft's name and index lines,
    after the index's own lines on the document whose change asked for it, the propose run told the label."""
    ctx = _lettered(tmp_path, "Responding Party produces the scene photographs as Exhibit C.")
    before = units.read((tmp_path / "delivered" / RFP).read_bytes())
    assert isinstance(_through(ctx), Done), ctx.saved
    assert "Exhibit C" in ctx.briefs["propose"]
    assert "Exhibit C - Scene Photos.pdf" in [p["name"] for p in ctx.effects]
    index = units.read(_filed(ctx, RFP)).unit("exhibit_index").parts["whole"].splitlines()
    assert (
        index[: len(before.unit("exhibit_index").parts["whole"].splitlines())]
        == before.unit("exhibit_index").parts["whole"].splitlines()
    )
    assert index[-2:] == ["EXHIBIT C: Scene Photos", "1. Scene Photos.pdf (2 pages; Request No. 1)"]


def test_finding_6_a_changed_text_naming_an_exhibit_no_one_made_is_refused(tmp_path: Path) -> None:
    ctx = _lettered(tmp_path, "Responding Party produces the scene photographs as Exhibit D.")
    held = _through(ctx)
    assert isinstance(held, NeedHelp) and held.stop_code == ch.CHANGE_REFUSED and "Exhibit D" in held.tried
    assert ctx.effects == []


def test_finding_7_an_index_kept_in_a_table_is_held_never_written_over() -> None:
    from packs.law_ca.documents.revise import implied

    p, r = rs.para, rs.run
    table = rs.table([rs.cell(p(r("Exhibit 1"))), rs.cell(p(r("Medical records")))])
    doc = units.read(
        _set_doc(
            "RESPONSES TO REQUESTS FOR PRODUCTION, SET ONE",
            "REQUEST FOR PRODUCTION",
            2,
            index=p(r("INDEX OF EXHIBITS", _BOLD)) + table,
        )
    )
    held = implied.index_change(doc, RFP, ["Exhibit 2: x"])
    assert isinstance(held, NeedHelp) and "table" in held.tried


@pytest.mark.parametrize(
    "said,result",
    [
        ("This set contains 35 special interrogatories.", "This set contains 36 special interrogatories."),
        (
            "This set contains thirty-five (35) special interrogatories.",
            "This set contains thirty-six (36) special interrogatories.",
        ),
        ("Thirty-five special interrogatories follow.", "Thirty-six special interrogatories follow."),
        ("THIRTY-FIVE (35) SPECIAL INTERROGATORIES", "THIRTY-SIX (36) SPECIAL INTERROGATORIES"),
        ("This set contains thirty-five (34) special interrogatories.", None),
        ("This set contains thirty-four special interrogatories.", None),
    ],
)
def test_finding_8_a_stated_count_is_changed_only_when_it_is_exact(said: str, result: str | None) -> None:
    """Second read: a count in words, the way firms write it, is restated too (it held before)."""
    from packs.law_ca.documents.revise import implied

    extra = rs.para(rs.run(said))
    doc = units.read(_set_doc("SPECIAL INTERROGATORIES, SET ONE", "SPECIAL INTERROGATORY", 35, extra=extra))
    got = implied.stated_counts(doc, 1)
    if result is None:
        assert isinstance(got, NeedHelp)
    else:
        assert [c.text for c in got] == [result]  # type: ignore[union-attr]


def test_finding_8_a_running_total_beside_the_count_is_held() -> None:
    from packs.law_ca.documents.revise import implied

    extra = rs.para(rs.run("This set contains 10 special interrogatories, for a total of 45 special interrogatories."))
    doc = units.read(_set_doc("SPECIAL INTERROGATORIES, SET TWO", "SPECIAL INTERROGATORY", 10, extra=extra, first=36))
    assert isinstance(implied.stated_counts(doc, 1), NeedHelp)


def test_finding_8_an_append_past_the_limit_with_no_declaration_is_held_by_the_first_drafts_checks(
    tmp_path: Path,
) -> None:
    """Review 1 finding 8: "Add 2 interrogatories" to a set of 35 filed 37 with no declaration. The revision now
    reads the written set with the first draft's own checks (propounded.made, set_findings) and holds."""
    name = "SROGs Set One.docx"
    ask = "Add 2 interrogatories about the cell phone."
    quote = "Add 2 interrogatories about the cell phone"
    changes = [
        _change(
            quote,
            f"item:{n}",
            "whole",
            "append_item",
            file=name,
            parts={"request": "State whether the cell phone was in use."},
        )
        for n in (36, 37)
    ]
    doc = _set_doc("SPECIAL INTERROGATORIES, SET ONE", "SPECIAL INTERROGATORY", 35)
    ctx = Ctx(tmp_path, ask, {"propose": {"changes": changes}, "check": _all_met}, {name: doc})
    held = _through(ctx)
    assert isinstance(held, NeedHelp) and held.stop_code == ch.UNPROVEN and "declaration_missing" in held.tried
    assert ctx.effects == []


def test_finding_9_a_caption_field_takes_only_a_caption_value_and_a_replace_adds_no_unsourced_fact() -> None:
    docs = {DOC: units.read(rs.responses())}
    ask = "Change the case number in the caption."
    wrong = ch.parse(
        {
            "changes": [
                _change("Change the case number in the caption", "caption:case_number", "whole", "replace", "99CV1")
            ]
        }
    )
    with pytest.raises(ch.Refused):
        ch.admit(wrong, ask, docs, named.pin(ask, docs))
    p = ch.parse({"changes": [_change("Change the answer to 5", "item:5", "answer", "replace", "x")]})[0]
    problem = ch.mode_problem(
        p, "Dr. Lee at Mesa Clinic.", "Dr. Lee at Mesa Clinic, 1400 North Central Avenue.", lambda f: None
    )
    assert "1400" in problem


def test_finding_12a_withdrawing_the_objections_leaves_the_part_empty(tmp_path: Path) -> None:
    quote = "withdraw the objections to 2"
    runs = {"propose": {"changes": [_change(quote, "item:2", "objections", "replace", "")]}, "check": _all_met}
    before = rs.responses()
    ctx = Ctx(tmp_path, "Please withdraw the objections to 2.", runs, {DOC: before})
    assert isinstance(_through(ctx), Done), ctx.saved
    assert units.read(_filed(ctx, DOC)).unit("item:2").parts["objections"] == ""
    _same_except(before, _filed(ctx, DOC), {"item:2"})


def test_review_2_a_delivered_file_the_firm_changed_since_the_revision_read_it_files_nothing(tmp_path: Path) -> None:
    quote = "shorten the objections to 2"
    runs = {"propose": {"changes": [_change(quote, "item:2", "objections", "shorten", SHORT)]}, "check": _all_met}
    ctx = Ctx(tmp_path, "Please shorten the objections to 2.", runs, {DOC: rs.responses()})
    ctx.changed = (DOC,)
    j = job.Job(SPEC, KINDS / "discovery_responses")
    ctx.results["draft"] = j.run_step("draft", ctx).result  # type: ignore[union-attr]
    ctx.results["check"] = j.run_step("check", ctx).result  # type: ignore[union-attr]
    held = j.run_step("file", ctx)
    assert isinstance(held, NeedHelp) and held.stop_code == job.DELIVERED_CHANGED and ctx.effects == []


def test_review_2_a_code_cut_exhibit_is_filed_with_its_role(tmp_path: Path) -> None:
    ctx = _lettered(tmp_path, "Responding Party produces the scene photographs as Exhibit C.")
    assert isinstance(_through(ctx), Done)
    exhibit = next(p for p in ctx.effects if p["name"].endswith(".pdf"))
    assert exhibit["role"] == "exhibit" and "role" not in next(p for p in ctx.effects if p["name"] == RFP)


_SOURCES = {
    "photos": ("101 Scene Photos.pdf", ["1-2"], (2_000, 2), "the scene photos"),
    "report": ("102 Police Report.pdf", ["1"], (1_000, 1), "the police report"),
    "bills": ("103 Bills.pdf", ["1"], (1_000, 1), "the bills"),
}


def _add(quote: str, source: str, paired: list[object], thing: str = "") -> dict[str, Any]:
    name, pages, _facts, words = _SOURCES[source]
    return _change(
        quote,
        "",
        "whole",
        "exhibit_add",
        file=RFP,
        source={"file": name, "pages": pages},
        responses=paired,
        thing=thing or words,
    )


def _exhibits_asked(
    tmp_path: Path, ask: str, changes: list[dict[str, Any]], again: list[dict[str, Any]] | None = None
) -> Ctx:
    """The lettered responses (A and B delivered) and a request for new exhibits; ``again``: the re-ask's reply."""
    ctx = _lettered(tmp_path, "unused")
    ctx.ask = ask
    ctx.runs["propose"]["changes"] = changes
    if again is not None:
        ctx.runs["propose_again"] = {"changes": again}
    for name, _pages, facts, _words in _SOURCES.values():
        ctx.pdfs[name] = facts
    return ctx


def _text(quote: str, target: str, text: str) -> dict[str, Any]:
    return _change(quote, target, "whole", "replace", text, file=RFP)


def _index_tail(ctx: Ctx, n: int) -> list[str]:
    return units.read(_filed(ctx, RFP)).unit("exhibit_index").parts["whole"].splitlines()[-n:]  # type: ignore[union-attr]


_ASK2 = "Please attach the scene photos and the police report as exhibits to the responses to RFP 1 and RFP 2."
_Q2 = "attach the scene photos and the police report as exhibits to the responses to RFP 1 and RFP 2"


def test_exhibits_listed_in_the_wrong_order_still_take_the_requests_order(tmp_path: Path) -> None:
    """Fourth read (t17): the run listed the police report first; it was cut as C and attached to No. 1.
    The letters and the pairing come from the request: the photos are C, on No. 1."""
    changes = [_add(_Q2, "report", [2]), _add(_Q2, "photos", [1])]
    changes += [_text(_Q2, "item:1", "Responding Party produces it as Exhibit C.")]
    changes += [_text(_Q2, "item:2", "Responding Party produces it as Exhibit D.")]
    ctx = _exhibits_asked(tmp_path, _ASK2, changes)
    assert isinstance(_through(ctx), Done), ctx.saved
    assert _index_tail(ctx, 4) == [
        "EXHIBIT C: Scene Photos",
        "1. Scene Photos.pdf (2 pages; Request No. 1)",
        "EXHIBIT D: Police Report",
        "1. Police Report.pdf (1 page; Request No. 2)",
    ]
    names = [p["name"] for p in ctx.effects]
    assert "Exhibit C - Scene Photos.pdf" in names and "Exhibit D - Police Report.pdf" in names
    checked = ctx.briefs["check"]
    assert "Exhibit C: pages 1-2 of Scene Photos.pdf, attached to the response No. 1" in checked
    assert "the request's words 'the scene photos'" in checked


def test_a_pairing_the_request_reverses_is_asked_again_once_then_held(tmp_path: Path) -> None:
    """t18: a reversed "respectively" pairing was filed. The run's pairing must equal code's reading."""
    ask = "Please attach the scene photos and the police report as exhibits to RFP 1 and RFP 2, respectively."
    quote = "attach the scene photos and the police report as exhibits to RFP 1 and RFP 2, respectively"
    wrong = [_add(quote, "photos", [2]), _add(quote, "report", [1])]
    wrong += [_text(quote, "item:1", "Responding Party produces it as Exhibit D.")]
    wrong += [_text(quote, "item:2", "Responding Party produces it as Exhibit C.")]
    ctx = _exhibits_asked(tmp_path, ask, wrong, again=wrong)
    held = _through(ctx)
    assert isinstance(held, NeedHelp) and held.stop_code == ch.CHANGE_REFUSED and "attaches it to No. 1" in held.tried
    assert ctx.calls[:2] == ["propose", "propose_again"] and ctx.effects == []


def test_a_pairing_corrected_on_its_one_re_ask_goes_through(tmp_path: Path) -> None:
    ask = "Please attach the scene photos and the police report as exhibits to RFP 1 and RFP 2, respectively."
    quote = "attach the scene photos and the police report as exhibits to RFP 1 and RFP 2, respectively"
    right = [_add(quote, "photos", [1]), _add(quote, "report", [2])]
    right += [_text(quote, "item:1", "Responding Party produces it as Exhibit C.")]
    right += [_text(quote, "item:2", "Responding Party produces it as Exhibit D.")]
    wrong = [_add(quote, "photos", [2]), _add(quote, "report", [1]), *right[2:]]
    ctx = _exhibits_asked(tmp_path, ask, wrong, again=right)
    assert isinstance(_through(ctx), Done), ctx.saved
    assert "attaches it to No. 1" in ctx.briefs["propose_again"]


def test_things_named_in_the_reverse_order_of_their_files(tmp_path: Path) -> None:
    ask = "Please attach the police report and the scene photos as exhibits to RFP 1 and RFP 2."
    quote = "attach the police report and the scene photos as exhibits to RFP 1 and RFP 2"
    changes = [_add(quote, "photos", [2]), _add(quote, "report", [1])]
    changes += [_text(quote, "item:1", "Responding Party produces it as Exhibit C.")]
    changes += [_text(quote, "item:2", "Responding Party produces it as Exhibit D.")]
    ctx = _exhibits_asked(tmp_path, ask, changes)
    assert isinstance(_through(ctx), Done), ctx.saved
    assert _index_tail(ctx, 4)[::2] == ["EXHIBIT C: Police Report", "EXHIBIT D: Scene Photos"]


def test_a_thing_whose_words_stand_twice_in_the_sentence_is_held(tmp_path: Path) -> None:
    ask = "Please attach the photos and the photos of the car as exhibits to RFP 1 and RFP 2."
    quote = "attach the photos and the photos of the car as exhibits to RFP 1 and RFP 2"
    changes = [_add(quote, "photos", [1], "the photos"), _add(quote, "photos", [2], "the photos of the car")]
    changes += [_text(quote, "item:1", "Responding Party produces it as Exhibit C.")]
    changes += [_text(quote, "item:2", "Responding Party produces it as Exhibit D.")]
    ctx = _exhibits_asked(tmp_path, ask, changes)
    held = _through(ctx)
    assert isinstance(held, NeedHelp) and held.stop_code == ch.CHANGE_REFUSED and ctx.effects == []
    assert "more than once" in held.tried and ctx.calls == ["propose"]


def test_exhibits_and_responses_in_separate_sentences_are_held(tmp_path: Path) -> None:
    """Third read: the exhibits in one sentence, the responses in another: which goes where cannot be read."""
    ask = (
        "Please attach the scene photos and the police report as new exhibits. Revise RFP 1 and RFP 2 to refer to them."
    )
    q_ex = "attach the scene photos and the police report as new exhibits"
    q_it = "Revise RFP 1 and RFP 2 to refer to them"
    changes = [_add(q_ex, "photos", [1]), _add(q_ex, "report", [2])]
    changes += [_text(q_it, "item:1", "Responding Party produces it as Exhibit C.")]
    changes += [_text(q_it, "item:2", "Responding Party produces it as Exhibit D.")]
    ctx = _exhibits_asked(tmp_path, ask, changes)
    held = _through(ctx)
    assert isinstance(held, NeedHelp) and "names no response" in held.tried and ctx.effects == []


def test_a_response_naming_the_other_new_exhibit_is_held(tmp_path: Path) -> None:
    changes = [_add(_Q2, "photos", [1]), _add(_Q2, "report", [2])]
    changes += [_text(_Q2, "item:1", "Responding Party produces it as Exhibit C.")]
    changes += [_text(_Q2, "item:2", "Responding Party produces it as Exhibit C.")]
    ctx = _exhibits_asked(tmp_path, _ASK2, changes)
    held = _through(ctx)
    assert isinstance(held, NeedHelp) and "paired with it are D" in held.tried and ctx.effects == []


def test_three_exhibits_for_two_responses(tmp_path: Path) -> None:
    ask = "Please attach the scene photos and the police report to RFP 1 and the bills to RFP 2 as exhibits."
    quote = "attach the scene photos and the police report to RFP 1 and the bills to RFP 2 as exhibits"
    changes = [_add(quote, "photos", [1]), _add(quote, "report", [1]), _add(quote, "bills", [2])]
    changes += [_text(quote, "item:1", "Responding Party produces them as Exhibits C and D.")]
    changes += [_text(quote, "item:2", "Responding Party produces it as Exhibit E.")]
    ctx = _exhibits_asked(tmp_path, ask, changes)
    assert isinstance(_through(ctx), Done), ctx.saved
    assert _index_tail(ctx, 6)[::2] == ["EXHIBIT C: Scene Photos", "EXHIBIT D: Police Report", "EXHIBIT E: Bills"]
    assert _index_tail(ctx, 6)[5] == "1. Bills.pdf (1 page; Request No. 2)"


def test_one_exhibit_for_two_responses(tmp_path: Path) -> None:
    ask = "Please attach the scene photos as an exhibit to the responses to RFP 1 and RFP 2."
    quote = "attach the scene photos as an exhibit to the responses to RFP 1 and RFP 2"
    changes = [_add(quote, "photos", [1, 2])]
    changes += [_text(quote, "item:1", "Responding Party produces it as Exhibit C.")]
    changes += [_text(quote, "item:2", "Responding Party also produces it as Exhibit C.")]
    ctx = _exhibits_asked(tmp_path, ask, changes)
    assert isinstance(_through(ctx), Done), ctx.saved
    assert _index_tail(ctx, 2) == ["EXHIBIT C: Scene Photos", "1. Scene Photos.pdf (2 pages; Request Nos. 1, 2)"]


@pytest.mark.parametrize("paired,thing", [([], "the scene photos"), (["x"], "the scene photos"), ([1], "")])
def test_a_new_exhibit_without_its_words_or_its_responses_is_asked_again_then_held(
    tmp_path: Path, paired: list[object], thing: str
) -> None:
    ask = "Please attach the scene photos as an exhibit to the response to RFP 1."
    quote = "attach the scene photos as an exhibit to the response to RFP 1"
    bad = [_add(quote, "photos", paired), _text(quote, "item:1", "Responding Party produces it as Exhibit C.")]
    bad[0]["thing"] = thing
    ctx = _exhibits_asked(tmp_path, ask, bad, again=bad)
    held = _through(ctx)
    assert isinstance(held, NeedHelp) and held.stop_code == ch.CHANGE_REFUSED and "request's words" in held.tried
    assert ctx.calls[:2] == ["propose", "propose_again"] and ctx.effects == []


# ---- a sentence that opens with an ordinary capitalised word names no one (lead, 2026-12-07) ----

_FIRM_WORDS = (
    "Hale & Mason, attorneys for Plaintiff. Treatment continued through March. Responding Party responds as "
    "well as it can; the bill rose with each young lane of care under a mason."
)


@pytest.mark.parametrize(
    "after,held",
    [
        ("Produced as Exhibit C.", ""),
        ("Will supplement.", ""),
        ("Treatment continued after the crash.", ""),
        ("Garcia treated Plaintiff.", "Garcia"),
        ("Dr. Garcia treated Plaintiff.", "Dr"),
        ("Mesa Clinic treated Plaintiff.", "Clinic"),
        ("Wells treated Plaintiff.", "Wells"),
        ("Rose treated Plaintiff.", "Rose"),
        ("Young treated Plaintiff.", "Young"),
        ("Mason treated Plaintiff.", "Mason"),
        ("Lane treated Plaintiff.", "Lane"),
    ],
)
def test_a_sentence_opening_with_an_ordinary_word_names_no_one_and_a_name_still_holds(after: str, held: str) -> None:
    """A capital at a sentence's start is ordinary only when it is a response opener or the firm's papers
    begin a sentence with it: "Produced as Exhibit C." held as a new name; then "Mason treated Plaintiff."
    went through because the papers write "mason" somewhere (and the firm's own name has it)."""
    p = ch.parse({"changes": [_change("q", "item:1", "whole", "replace", after)]})[0]
    got = ch.mode_problem(p, "Responding Party will produce.", after, lambda f: None, "", ch.openers(_FIRM_WORDS))
    assert (held in got and "name" in got) if held else got == "", got


def test_a_name_the_part_already_names_may_open_a_sentence() -> None:
    p = ch.parse({"changes": [_change("q", "item:1", "whole", "replace", "Mason treated Plaintiff.")]})[0]
    assert ch.mode_problem(p, "Plaintiff saw Dr. Mason.", "Mason treated Plaintiff.", lambda f: None) == ""


def test_the_firms_own_papers_say_which_words_are_ordinary(tmp_path: Path) -> None:
    """Through the check step: the delivered responses begin a sentence with "Treatment", so a changed
    response may too; nothing else is told the code."""
    ctx = _lettered(tmp_path, "Treatment is shown in Exhibit C.", extra=rs.para(rs.run(_FIRM_WORDS)))
    assert isinstance(_through(ctx), Done), ctx.saved


_ONE_ASK = "Please attach the scene photos as an exhibit to the response to RFP 1."
_ONE_Q = "attach the scene photos as an exhibit to the response to RFP 1"


def _report_as_photos() -> list[dict[str, Any]]:
    """t18: the police report's file attached as "the scene photos"."""
    wrong = _change(
        _ONE_Q,
        "",
        "whole",
        "exhibit_add",
        file=RFP,
        source={"file": "102 Police Report.pdf", "pages": ["1"]},
        responses=[1],
        thing="the scene photos",
    )
    return [wrong, _text(_ONE_Q, "item:1", "Responding Party produces it as Exhibit C.")]


def _checker_on_exhibits(verdict: str, say: str) -> Any:
    """A stand-in checker: every change met, each new exhibit given ``verdict`` and ``say``."""

    def answer(ctx: Ctx) -> dict[str, Any]:
        brief = ctx.briefs[ctx.calls[-1]]
        rows = re.findall(r"- id (\d+): .*?\((\w+)\)", brief)
        return {
            "changes": [
                {"id": int(i), "verdict": verdict, "say": say}
                if kind == "exhibit_add"
                else {"id": int(i), "verdict": "met", "say": "Done as asked."}
                for i, kind in rows
            ]
        }

    return answer


def test_the_checker_opens_each_new_exhibits_cut_pages(tmp_path: Path) -> None:
    ctx = _exhibits_asked(tmp_path, _ONE_ASK, [_add(_ONE_Q, "photos", [1])] + _report_as_photos()[1:])
    assert isinstance(_through(ctx), Done), ctx.saved
    # Beside the matter's prepared text (all of it, the default check_scope: full), the exhibit's cut pages.
    opened = [
        r for r in ctx.work_reads["check"] if isinstance(r, dict) and str(r.get("name", "")).startswith("exhibits/")
    ]
    assert [r["name"] for r in opened] == ["exhibits/Exhibit C - Scene Photos.pdf"]
    assert "Its cut pages: exhibits/Exhibit C - Scene Photos.pdf" in ctx.briefs["check"]
    assert "open its cut pages" in ctx.briefs["check"] and "A file name proves nothing" in ctx.briefs["check"]


def test_a_wrong_file_the_checker_finds_from_its_pages_is_asked_again_then_held(tmp_path: Path) -> None:
    """t18, report.pdf as "the scene photos": no file name tells code so; the checker reads the pages."""
    ctx = _exhibits_asked(tmp_path, _ONE_ASK, _report_as_photos())
    seen = _checker_on_exhibits("not_met", "The pages are a police report, not photographs.")
    ctx.runs |= {"check": seen, "repropose": {"changes": _report_as_photos()[:1]}, "recheck": seen}
    held = _through(ctx)
    assert isinstance(held, NeedHelp) and held.stop_code == ch.CHECK_FAILED and "police report" in held.tried
    assert ctx.calls == ["propose", "check", "repropose", "recheck"] and ctx.effects == []


def test_a_checker_that_says_nothing_of_the_pages_counts_as_not_met(tmp_path: Path) -> None:
    ctx = _exhibits_asked(tmp_path, _ONE_ASK, [_add(_ONE_Q, "photos", [1])] + _report_as_photos()[1:])
    silent = _checker_on_exhibits("met", "")
    ctx.runs |= {"check": silent, "repropose": {"changes": [_add(_ONE_Q, "photos", [1])]}, "recheck": silent}
    held = _through(ctx)
    assert isinstance(held, NeedHelp) and "did not say what the exhibit's pages show" in held.tried
    assert ctx.effects == []


def test_a_wrong_file_is_FILED_when_the_checker_says_met_with_a_sentence_the_checkers_call_not_a_code_guarantee(
    tmp_path: Path,
) -> None:
    """Stated plainly: code cannot tell a file from what the firm named when the request names only one thing.
    The checker's reading of the pages is the guard; a checker that wrongly says met files it."""
    ctx = _exhibits_asked(tmp_path, _ONE_ASK, _report_as_photos())
    ctx.runs["check"] = _checker_on_exhibits("met", "The pages are photographs of the scene.")
    assert isinstance(_through(ctx), Done), ctx.saved
    assert any(p["name"] == "Exhibit C - Police Report.pdf" for p in ctx.effects)  # the wrong file, filed


def test_a_file_named_for_the_other_thing_the_request_names_is_held_by_code(tmp_path: Path) -> None:
    """The swap code can see: the report's file attached as the photos, the request naming both."""
    photos_as_report = _change(
        _Q2,
        "",
        "whole",
        "exhibit_add",
        file=RFP,
        source={"file": "101 Scene Photos.pdf", "pages": ["1-2"]},
        responses=[2],
        thing="the police report",
    )
    report_as_photos = _change(
        _Q2,
        "",
        "whole",
        "exhibit_add",
        file=RFP,
        source={"file": "102 Police Report.pdf", "pages": ["1"]},
        responses=[1],
        thing="the scene photos",
    )
    changes = [report_as_photos, photos_as_report]
    changes += [_text(_Q2, "item:1", "Responding Party produces it as Exhibit C.")]
    changes += [_text(_Q2, "item:2", "Responding Party produces it as Exhibit D.")]
    ctx = _exhibits_asked(tmp_path, _ASK2, changes)
    held = _through(ctx)
    assert isinstance(held, NeedHelp) and "a file named for" in held.tried and ctx.effects == []
    assert ctx.calls == ["propose"]


@pytest.mark.parametrize(
    "file,thing",
    [
        ("103 Banner Health billing statement.pdf", "the medical bills"),
        ("104 Desert Imaging 2024-03-01.pdf", "her MRI"),
        ("105 IMG_2041.pdf", "the scene photos"),
    ],
)
def test_a_provider_named_file_is_no_hold_for_code(tmp_path: Path, file: str, thing: str) -> None:
    """Last read: providers name their records and bills after themselves; the checker reads the pages."""
    ask = f"Please attach {thing} as an exhibit to the response to RFP 1."
    quote = f"attach {thing} as an exhibit to the response to RFP 1"
    add = _change(
        quote, "", "whole", "exhibit_add", file=RFP, source={"file": file, "pages": ["1"]}, responses=[1], thing=thing
    )
    ctx = _exhibits_asked(tmp_path, ask, [add, _text(quote, "item:1", "Responding Party produces it as Exhibit C.")])
    ctx.pdfs[file] = (1_000, 1)
    assert isinstance(_through(ctx), Done), ctx.saved


def test_two_exhibits_for_one_response(tmp_path: Path) -> None:
    ask = "Please attach the scene photos and the police report as exhibits to our response to RFP 1."
    quote = "attach the scene photos and the police report as exhibits to our response to RFP 1"
    changes = [_add(quote, "report", [1]), _add(quote, "photos", [1])]
    changes += [_text(quote, "item:1", "Responding Party produces them as Exhibits C and D.")]
    ctx = _exhibits_asked(tmp_path, ask, changes)
    assert isinstance(_through(ctx), Done), ctx.saved
    assert _index_tail(ctx, 4)[::2] == ["EXHIBIT C: Scene Photos", "EXHIBIT D: Police Report"]


def test_responses_named_before_their_exhibits(tmp_path: Path) -> None:
    ask = "Please attach to RFP 1 the scene photos, and to RFP 2 the police report, as exhibits."
    quote = "attach to RFP 1 the scene photos, and to RFP 2 the police report, as exhibits"
    changes = [_add(quote, "photos", [1]), _add(quote, "report", [2])]
    changes += [_text(quote, "item:1", "Responding Party produces it as Exhibit C.")]
    changes += [_text(quote, "item:2", "Responding Party produces it as Exhibit D.")]
    ctx = _exhibits_asked(tmp_path, ask, changes)
    assert isinstance(_through(ctx), Done), ctx.saved
    assert _index_tail(ctx, 4)[1::2] == [
        "1. Scene Photos.pdf (2 pages; Request No. 1)",
        "1. Police Report.pdf (1 page; Request No. 2)",
    ]


def test_a_part_that_writes_the_word_in_lower_case_does_not_name_the_person() -> None:
    """ "The mason was paid." names no one called Mason: only the same capitalised word counts as named."""
    p = ch.parse({"changes": [_change("q", "item:1", "whole", "replace", "Mason treated Plaintiff.")]})[0]
    got = ch.mode_problem(p, "The mason was paid.", "Mason treated Plaintiff.", lambda f: None)
    assert "Mason" in got and "name" in got, got


# ---- multi-paragraph objections: shortened into fewer lines, or written out into more ------------------------

MERGED = "Responding Party objects to this interrogatory as vague and as seeking private information."
INDENTED = '<w:pPr><w:spacing w:line="480" w:lineRule="auto"/><w:ind w:left="720"/></w:pPr>'


def _objection_props(data: bytes, number: int) -> list[str]:
    from packs.law_ca.wordxml import first

    doc = units.read(data)
    return [first(doc.xml[p.span.start : p.span.end], "w:pPr") for p in doc.pieces(f"item:{number}", "objections")]


def test_two_objection_paragraphs_shortened_into_one_keep_their_own_properties(tmp_path: Path) -> None:
    """The day's most common revision: every objection paragraph changes, none anchors the plan, and the two
    carry the same properties, so the line takes the first one's place and the second goes (2026-12-14)."""
    before = rs.responses({2: ((rs.PRIVACY, rs.DOUBLE),)})
    assert units.read(before).unit("item:2").parts["objections"].count("\n") == 1
    quote = "shorten the objections to 2"
    runs = {"propose": {"changes": [_change(quote, "item:2", "objections", "shorten", MERGED)]}, "check": _all_met}
    ctx = Ctx(tmp_path, "Please shorten the objections to 2.", runs, {DOC: before})
    got = _through(ctx)
    assert isinstance(got, Done), got
    after = _filed(ctx, DOC)
    assert units.read(after).unit("item:2").parts["objections"] == MERGED
    assert _objection_props(after, 2) == [rs.DOUBLE]
    _same_except(before, after, {"item:2"})


def test_objection_paragraphs_in_different_formats_merged_into_one_are_held(tmp_path: Path) -> None:
    """Which paragraph's properties the merged line keeps would change what a reader sees: held, never picked."""
    before = rs.responses({2: ((rs.PRIVACY, INDENTED),)})
    quote = "shorten the objections to 2"
    runs = {"propose": {"changes": [_change(quote, "item:2", "objections", "shorten", MERGED)]}, "check": _all_met}
    ctx = Ctx(tmp_path, "Please shorten the objections to 2.", runs, {DOC: before})
    held = _through(ctx)
    assert isinstance(held, NeedHelp) and held.stop_code == ch.UNPROVEN and ctx.effects == []


def test_two_objection_paragraphs_written_out_into_three_add_the_third_alike(tmp_path: Path) -> None:
    before = rs.responses({2: ((rs.PRIVACY, rs.DOUBLE),)})
    three = "\n".join(
        [
            "Responding Party objects to this interrogatory as vague.",
            "Responding Party objects to this interrogatory as overbroad.",
            "Responding Party objects on the ground that the interrogatory seeks private information.",
        ]
    )
    quote = "rewrite the objections to 2"
    runs = {"propose": {"changes": [_change(quote, "item:2", "objections", "replace", three)]}, "check": _all_met}
    ctx = Ctx(tmp_path, "Please rewrite the objections to 2.", runs, {DOC: before})
    got = _through(ctx)
    assert isinstance(got, Done), got
    after = _filed(ctx, DOC)
    assert units.read(after).unit("item:2").parts["objections"] == three
    assert _objection_props(after, 2) == [rs.DOUBLE] * 3
