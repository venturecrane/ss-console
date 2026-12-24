"""A case that would mark itself, or that cannot say how it fails, is refused before anything runs."""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from bench.case import CaseRefused, load_case
from bench.slots import Slot, load

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "two-emails"
CAUGHT = [{"property": "invented_property", "outcome_in": ["hold"], "by_in": ["checker"]}]


def _slot(klass: str) -> Slot:
    return next(s for s in load() if s.klass == klass)


def _case(tmp_path: Path, slot: Slot, **changed: Any) -> Path:
    """The invented case in ``slot``, with a key of its own that is not the stub."""
    folder = tmp_path / "case-one"
    shutil.copytree(FIXTURE, folder)
    raw = json.loads((folder / "case.json").read_text())
    (folder / "key").mkdir()
    (folder / "key" / "accepted.txt").write_text("What the firm accepted.\n")
    raw |= {"case": folder.name, "slot": slot.slot, "class": slot.klass}
    raw["key"] = {"files": [{"path": "key/accepted.txt", "sha256": _sha(folder / "key" / "accepted.txt")}]}
    raw["key"]["origin"] = "firm_accepted"
    if slot.klass != "control":
        raw["stub"] |= {"lead_result": None, "verdicts": None}
    if slot.klass == "read":
        raw["expect"] = CAUGHT
    raw |= changed
    (folder / "case.json").write_text(json.dumps(raw))
    return folder


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _why(folder: Path, slot: Slot) -> str:
    with pytest.raises(CaseRefused) as refused:
        load_case(folder, {slot.slot: slot})
    return str(refused.value)


@pytest.mark.parametrize("klass", ["draft", "read"])
def test_a_stub_that_is_the_key_is_refused(tmp_path: Path, klass: str) -> None:
    slot = _slot(klass)
    folder = _case(tmp_path, slot)
    assert load_case(folder, {slot.slot: slot}).klass == klass
    raw = json.loads((folder / "case.json").read_text())
    shutil.copyfile(folder / "stub" / "visit-note.txt", folder / "key" / "accepted.txt")
    raw["key"]["files"][0]["sha256"] = raw["stub"]["files"][0]["sha256"]
    (folder / "case.json").write_text(json.dumps(raw))
    assert _why(folder, slot) == "stub_is_the_key"


def test_a_control_case_may_hold_its_key_in_its_stub(tmp_path: Path) -> None:
    slot = next(s for s in load() if s.slot == "two-emails-minutes-apart")
    stub = json.loads((FIXTURE / "case.json").read_text())["stub"]["files"][0]
    key = {"files": [{"path": f"stub/{stub['name']}", "sha256": stub["sha256"]}], "origin": "smd_corrected"}
    assert load_case(_case(tmp_path, slot, key=key), {slot.slot: slot}).key == key


def test_a_stated_sha_that_is_not_the_files_is_refused(tmp_path: Path) -> None:
    slot = _slot("draft")
    folder = _case(tmp_path, slot)
    (folder / "key" / "accepted.txt").write_text("Changed since.\n")
    assert _why(folder, slot) == "sha_is_not_the_files"


def test_a_slot_that_cannot_say_how_it_fails_is_refused(tmp_path: Path) -> None:
    slot = replace(_slot("draft"), fail_looks_like=" ")
    assert _why(_case(tmp_path, slot), slot) == "slot_cannot_say_how_it_fails"


def test_a_case_softer_than_its_slot_is_refused(tmp_path: Path) -> None:
    slot = next(s for s in load() if s.slot == "known-bad-closed-unanswered")
    expect = json.loads((FIXTURE / "case.json").read_text())["expect"] | {"replies": 0}
    assert _why(_case(tmp_path, slot, expect=expect), slot) == "expects_other_than_its_slot"


def test_a_draft_case_needs_a_key_and_takes_no_scripted_answer(tmp_path: Path) -> None:
    slot = _slot("draft")
    assert _why(_case(tmp_path / "a", slot, key=None), slot) == "no_key"
    stub = json.loads((FIXTURE / "case.json").read_text())["stub"]
    assert _why(_case(tmp_path / "b", slot, stub=stub), slot) == "scripted_answers_prove_the_control_only"


@pytest.mark.parametrize("outcome", ["pass", "not_verified"])
def test_a_read_case_cannot_accept_a_miss(tmp_path: Path, outcome: str) -> None:
    slot = _slot("read")
    assert _why(_case(tmp_path, slot, expect=[CAUGHT[0] | {"outcome_in": [outcome]}]), slot) == "bad_expect"


def test_a_file_outside_the_case_is_refused(tmp_path: Path) -> None:
    slot = _slot("draft")
    key = {"files": [{"path": "../elsewhere.txt", "sha256": "0" * 64}], "origin": "firm_accepted"}
    (tmp_path / "elsewhere.txt").write_text("x")
    assert _why(_case(tmp_path, slot, key=key), slot) == "file_not_in_case"
