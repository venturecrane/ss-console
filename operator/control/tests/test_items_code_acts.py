"""Acts before and after, and the rules a pack supplies. All invented."""

from __future__ import annotations

import sys
from types import ModuleType
from typing import Any

import pytest

from control import acts, code_items
from control import checklist_run as cr
from control.items.code_pack import PackRule
from control.ports import Attachment, Folder
from control.tests.test_items_code_result import ROW, Desk, mail, sha
from control.tests.test_items_code_result import desk as desk


def move(**over: Any) -> dict[str, Any]:
    return {"do": "move_file", "file_id": "f1", "sha256": sha(b"log"), "to": "d2", **over}


def test_a_move(desk: Desk) -> None:
    desk.office.put("f1", "Boat log.pdf", b"log")
    desk.result["acts"] = [move()]
    assert desk.ok(acts.target_is_one)
    assert desk.wrong(acts.read_back)
    desk.office.put("f1", "Boat log.pdf", b"log", "d2")
    assert desk.ok(acts.read_back)
    assert desk.wrong(acts.target_is_one)  # it is there already


@pytest.mark.parametrize("bad", [{"file_id": "f9"}, {"sha256": ""}, {"to": "d9"}, {"do": "burn"}, {"do": None}])
def test_a_target_that_is_not_one(desk: Desk, bad: dict[str, Any]) -> None:
    desk.office.put("f1", "Boat log.pdf", b"log")
    desk.result["acts"] = [move(**bad)]
    assert len(desk.wrong(acts.target_is_one)) == 1


def test_an_act_listed_twice_or_unknown(desk: Desk) -> None:
    desk.office.put("f1", "Boat log.pdf", b"log")
    desk.result["acts"] = [move(), move(), "tidy up"]
    assert len(desk.wrong(acts.target_is_one)) == 2
    assert "act" in desk.wrong(acts.read_back)


def test_a_new_name_and_a_new_folder(desk: Desk) -> None:
    desk.office.put("f1", "Boat log.pdf", b"log")
    name = {"do": "rename_file", "file_id": "f1", "sha256": sha(b"log"), "to": "Log 1.pdf"}
    make = {"do": "make_folder", "parent_id": "d1", "to": "Yard"}
    desk.result["acts"] = [name, make]
    assert desk.ok(acts.target_is_one)
    assert len(desk.wrong(acts.read_back)) == 2
    desk.office.put("f1", "Log 1.pdf", b"log")
    desk.office.tree.append(Folder("d3", "Yard", "d1", "Letters/Yard"))
    assert desk.ok(acts.read_back)
    desk.office.tree.append(Folder("d4", "Yard", "d1", "Letters/Yard"))
    assert len(desk.wrong(acts.read_back)) == 1


def test_a_file_sent(desk: Desk) -> None:
    desk.office.put("f1", "Boat log.pdf", b"log")
    desk.result["acts"] = [{"do": "send_file", "file_id": "f1", "sha256": sha(b"log")}]
    assert desk.ok(acts.target_is_one)
    assert desk.wrong(acts.read_back)
    desk.office.reply = "s1"
    desk.office.inbox = [mail("2030-01-02T12:00:00Z", True, "s1")]
    assert desk.wrong(acts.read_back)
    carried = (Attachment("a1", "Boat log.pdf", "application/pdf", 3),)
    desk.office.inbox = [mail("2030-01-02T12:00:00Z", True, "s1", attachments=carried)]
    assert desk.ok(acts.read_back)


# -- a pack's rules --------------------------------------------------------------------------------------------


def yard(monkeypatch: pytest.MonkeyPatch) -> None:
    pack = ModuleType("packs.boatyard")
    vars(pack)["__path__"] = []
    monkeypatch.setitem(sys.modules, "packs.boatyard", pack)


def test_a_pack_with_no_rules_written_is_never_met(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    yard(monkeypatch)
    desk.row["pack"] = "boatyard"
    for call in (code_items.pack_rules, code_items.pack_rules_past_fixing):
        assert [(f.status, f.code) for f in desk.says(call)] == [(cr.NOT_VERIFIED, cr.NOT_BUILT)]
    desk.row["pack"] = ""
    with pytest.raises(cr.Fault):
        code_items.pack_rules(desk.ctx(), ROW)
    desk.row["pack"] = "no_such_pack"
    with pytest.raises(ModuleNotFoundError):
        code_items.pack_rules(desk.ctx(), ROW)


def test_a_packs_rules_are_run_and_told_apart(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(_ctx: cr.Ctx) -> list[cr.Found]:
        return [cr.Found("broken", "hull")]

    pack = ModuleType("packs.boatyard.control_rules")
    vars(pack)["rules"] = lambda _ctx: [PackRule("dry", True, broken), PackRule("late", False, broken)]
    yard(monkeypatch)
    monkeypatch.setitem(sys.modules, "packs.boatyard.control_rules", pack)
    desk.row["pack"] = "boatyard"
    assert desk.wrong(code_items.pack_rules) == ["dry:hull"]
    assert desk.wrong(code_items.pack_rules_past_fixing) == ["late:hull"]
    vars(pack)["rules"] = lambda _ctx: [PackRule("dry", True, lambda _c: [])]
    with pytest.raises(cr.Fault):
        code_items.pack_rules(desk.ctx(), ROW)
