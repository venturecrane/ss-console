"""The contract is what today's door takes, reads but for one call, and the fake seat keeps the seat's own promises."""

from __future__ import annotations

import ast
import importlib
import inspect
from functools import partial
from pathlib import Path
from types import FunctionType
from typing import Any

import pytest

from document_deliverables import plumbing
from document_deliverables.plumbing import OPS
from document_deliverables.coordinator import scripts
from document_deliverables.seat import ops, reads
from document_deliverables.tests.plumbing import fake_seat
from document_deliverables.tests.plumbing.fake_seat import AFTER, BEFORE, CLAIMED, HALF, MATTER, ROSTER, ROW, SIGNER
from document_deliverables.tests.plumbing.fake_seat import FakeSeat, Killed, NotInTheContract, killed_everywhere, sha

#: What library.py alone asks for: today's door has no call of the same shape.
RAW_READS = {"library", "firm_files", "responsible_attorney", "working_notes", "knowledge_for"}


@pytest.fixture
def seat() -> FakeSeat:
    return FakeSeat()


def record(seat: FakeSeat, **more: Any) -> dict[str, Any]:
    """The delivery of one file that is on the matter."""
    data = b"invented words"
    named = {
        "file_id": seat.add_file("draft.docx", data),
        "name": "draft.docx",
        "bytes": len(data),
        "sha256": sha(data),
    }
    return {"owed_id": ROW, "form": "new_document", "files": [named | more], "message": "It is on the matter."}


def deliver(seat: FakeSeat, what: dict[str, Any]) -> dict[str, Any]:
    return seat.call("handover_deliver", record=what)


def _args(fn: Any) -> str:
    params = [p for p in inspect.signature(fn).parameters.values() if p.name != "self"]
    return " ".join(p.name + ("" if p.default is p.empty else "?") for p in params)


def _today(module: str) -> Any:
    """Today's own module; skipped only once its file is deleted, never because it did not import."""
    operator, file = Path(__file__).resolve().parents[3], module.replace(".", "/") + ".py"
    if not any((root / file).exists() for root in (operator, operator / "runners" / "tasks")):
        pytest.skip(f"{module} is gone")
    return importlib.import_module(module)


# -- the contract ------------------------------------------------------------------------------------------------------


#: Each call that changes anything -> the modules that may ask it. Saving and replying have one home each, which holds
#: what keeps either from happening twice.
WRITES = {
    **dict.fromkeys(("make_folder", "send_file", "send_version"), {"save"}),
    "handover_deliver": {"reply"},
    **dict.fromkeys(("handover_stage", "handover_answered", "handover_rule", "handover_prefer"), {"finish"}),
    "handover_matter": {"files"},
    "usage_report": set(),  # document_deliverables/support/usage_report.py alone, a program of the firm's settings
}


def _op(function: str) -> str:
    """The call a function of ``ops`` makes: ``handed_*`` is the seat's ``handover_*``."""
    return function.replace("handed_", "handover_")


def test_each_call_that_changes_anything_is_asked_from_one_place() -> None:
    """FALSIFIER: ask for a send or a delivery from a second module."""
    assert {op for op, o in OPS.items() if not o.read} == set(WRITES)
    asks: dict[str, set[str]] = {op: set() for op in WRITES}
    system = Path(ops.__file__).parents[1]
    for path in system.rglob("*.py"):
        if "tests" in path.parts or path.relative_to(system).parts[0] in ("runs", "support", "pickup"):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Attribute) and ast.unparse(node.value) == "ops":
                asks.get(_op(node.attr), set()).add(path.stem)
    assert asks == WRITES


def test_every_call_has_one_way_to_the_seat() -> None:
    own = {_op(n) for n, f in vars(ops).items() if isinstance(f, FunctionType | partial) and not n.startswith("_")}
    assert own <= set(OPS)
    ours = {op.replace("handover_", "handed_"): op for op in OPS}
    assert {name for name in ours if callable(getattr(ops, name))} == set(ours)
    rest = {name: op for name, op in ours.items() if op not in own}
    assert {name: getattr(ops, name).keywords["op"] for name in rest} == rest
    assert not hasattr(ops, "no_such_call")
    told = {
        n
        for n, f in vars(reads).items()
        if inspect.isfunction(f)
        and f.__module__ == reads.__name__
        and list(inspect.signature(f).parameters)[:1] == ["seat"]
    }
    assert {n for n in told if not n.startswith("_")} | {op for op, o in OPS.items() if o.way} == set(OPS)
    assert {op: (o.way, o.name) for op, o in OPS.items() if o.way} == {
        "handover_row": ("broker", "row"),
        "handover_mail": ("broker", "mail"),
        "answer_thread": ("broker", "answers"),
        "handover_matter": ("record", "matter"),
        "handover_answered": ("broker", "answered"),
        "handover_stage": ("broker", "stage"),
        "handover_attach": ("record", "attach"),
        "handover_deliver": ("record", "deliver"),
        "handover_rule": ("record", "rule"),
        "handover_prefer": ("record", "prefer"),
        "usage_report": ("record", "usage-report"),
        "cases": ("connector", "cases"),
        **{op: ("write", op) for op in ("make_folder", "send_file", "send_version")},
    }
    there = "cases responsible_attorney files_meta page_readings library working_notes knowledge_for ways_before"
    there += " file_meta make_folder begin_send_file begin_send_version end_upload"
    assert set(scripts.PROGRAMS) == set(there.split())
    asked = set()
    for node in ast.walk(ast.parse(inspect.getsource(reads))):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr in ("broker", "program", "connector"):
                asked.add((node.func.attr, ast.unparse(node.args[0])))
        if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "ask":
            asked.add(("ask", ast.unparse(node.value)))
    assert asked == {
        ("broker", "*ask"),
        ("ask", "('answer-file', graph_message_id, attachment_id)"),
        ("program", "'page_readings'"),
        ("program", "'library'"),
        ("program", "'working_notes'"),
        ("connector", "'responsible_attorney'"),
        ("connector", "'files_meta'"),
        ("connector", "'knowledge_for'"),
        ("connector", "'ways_before'"),
        ("connector", "'file_meta'"),
    }


def test_the_fake_takes_what_the_contract_says() -> None:
    takes = {op: o.args for op, o in OPS.items()}
    assert {n.removeprefix("_op_") for n in dir(FakeSeat) if n.startswith("_op_")} == set(takes)
    assert {op: _args(getattr(FakeSeat, f"_op_{op}")) for op in takes} == takes


def test_todays_door_takes_what_the_contract_says() -> None:
    """Until today's code is gone: its names, its arguments, and nothing it writes with called a read."""
    today = _today("document_deliverables.seat.calls.seat_calls")
    held = {
        op: o
        for op, o in OPS.items()
        if op
        not in RAW_READS
        | {
            "send_file",
            "send_version",
            "handover_attach",
            "handover_stage",
            "matter_listing",
            "usage_report",
            "handover_rule",
            "handover_prefer",
        }
    }
    assert {op: _args(getattr(today.RealSeat, f"op_{op}")) for op in held} == {op: o.args for op, o in held.items()}
    assert {op for op, o in held.items() if o.read} <= today.READS | {"matter_folders"}
    assert not {op for op, o in held.items() if not o.read} & today.READS


def test_the_error_codes_are_todays() -> None:
    errors = _today("document_deliverables.seat.calls.seat_errors")
    assert plumbing.UNREACHABLE == errors.UNREACHABLE and errors.NOTHING_PLACED in plumbing.NOTHING_SENT
    assert not any(errors.unreachable(code) for code in plumbing.CUT_OFF | plumbing.LATER)


# -- the fake can fail -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("op", "args", "said"),
    [
        ("handover_rows", {"owed_id": ROW}, "no seat call is named 'handover_rows'"),
        ("cases", {"word": "f"}, r"does not take \['word'\], was not given \['words'\]"),
        ("handover_row", {}, r"was not given \['owed_id'\]"),
        ("handover_row", {"owed_id": ROW, "dry": True}, r"does not take \['dry'\]"),
    ],
)
def test_a_call_no_seat_takes_is_refused_past_every_handler(
    seat: FakeSeat, op: str, args: dict[str, Any], said: str
) -> None:
    seat.unreachable(1)  # even while the seat is out of reach
    for ask in (lambda: seat.call(op, **args), lambda: seat(op, args)):
        with pytest.raises(NotInTheContract, match=said):
            try:
                ask()
            except Exception:  # noqa: BLE001 - the point: a broad handler in the code under test must not catch it
                pytest.fail("a misspelled call was swallowed")
    assert seat.calls == []


SET = {"owed_id": ROW, "number": "1001", "id": MATTER}


def test_a_lost_answer_happened_and_a_call_that_never_arrived_did_not(seat: FakeSeat) -> None:
    seat.rows[ROW]["matter_id"] = ""
    for when, there in ((BEFORE, ""), (AFTER, MATTER)):
        seat.fail(when, "connection_reset_error", "handover_matter")
        assert seat.call("handover_matter", **SET) == {"ok": False, "error": "connection_reset_error"}
        assert seat.rows[ROW]["matter_id"] == there and seat.calls[-1].answer is None
    assert [w["landed"] for w in seat.writes()] == [False, True] and len(seat.writes(landed=True)) == 1


def test_a_death_is_raised_past_every_handler(seat: FakeSeat) -> None:
    seat.fail(AFTER)
    with pytest.raises(Killed):
        try:
            seat.call("handover_matter", **SET)
        except Exception:  # noqa: BLE001 - the point: a broad handler in the code under test must not catch a death
            pytest.fail("a death was swallowed")
    assert seat.calls[-1].landed


def test_out_of_reach_and_restarting_last_as_many_calls_as_told(seat: FakeSeat) -> None:
    seat.unreachable(2)
    seat.restarting(1)
    said = [seat.call("handover_row", owed_id=ROW).get("error") for _ in range(4)]
    assert said == ["seat_unreachable", "seat_unreachable", "seat_draining", None]
    assert set(said[:3]) <= plumbing.UNREACHABLE


# -- the row -----------------------------------------------------------------------------------------------------------


def test_a_delivery_closes_once_and_replies_once(seat: FakeSeat) -> None:
    what = record(seat)
    first, second = deliver(seat, what), deliver(seat, {**what, "message": "Other words."})
    assert first == {"ok": True, "delivered": True, "already": False, "reply": "sent"}
    assert second == {"ok": True, "delivered": False, "already": True, "reply": "already_sent"}
    assert [r["message"] for r in seat.replies] == ["It is on the matter."] and not seat.repeated()
    assert seat.call("handover_row", owed_id=ROW)["error"] == "already_delivered"
    seat.replies *= 2
    assert seat.repeated() == [ROW]


def test_a_row_closed_with_no_reply_is_replied_to_on_the_next_try(seat: FakeSeat) -> None:
    what = record(seat)
    seat.fail(HALF, op="handover_deliver")
    with pytest.raises(Killed):
        deliver(seat, what)
    assert seat.deliveries and not seat.replies
    seat.reply_outcomes = ["failed"]
    assert [deliver(seat, what)["reply"] for _ in range(3)] == ["failed", "sent", "already_sent"]


def test_a_file_not_there_as_named_ends_the_row_and_nothing_is_said(seat: FakeSeat) -> None:
    assert deliver(seat, record(seat, sha256=sha(b"not these")))["error"] == "unproven_on_matter" and not seat.replies
    assert seat.call("handover_row", owed_id=ROW)["error"] == "not_the_workspaces"


def test_a_file_named_without_its_size_is_refused_and_ends_nothing(seat: FakeSeat) -> None:
    for size in (None, 0, True, "14"):
        assert deliver(seat, record(seat, bytes=size))["error"] == "unproven_filing"
    assert deliver(seat, record(seat))["reply"] == "sent"


def test_one_work_kinds_documents_need_their_own_block(seat: FakeSeat) -> None:
    own, name = _today("workspace_broker.handed_chron"), fake_seat._block_name()
    seat.rows[ROW]["envelope"] = {"work_kind": own.WORK_KIND}
    what = record(seat)
    refused = [
        deliver(seat, what | more)["error"] for more in ({}, {name: {}}, {name: {"covered": {"covered": ["f"]}}})
    ]
    assert len(set(refused)) == 2 and not seat.replies and not seat.deliveries
    good = {"covered": {"covered": ["f"], "uncovered": []}, "read": [{"file_id": "f", "pages": [1]}]}
    assert deliver(seat, what | {name: good, "unheard_of": 1})["reply"] == "sent"
    assert seat.deliveries[ROW][name] == good and "unheard_of" not in seat.deliveries[ROW]


def test_the_record_holds_what_the_seat_passes_on(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (tmp_path / "customer.yaml").write_text(fake_seat.SETTINGS.format(exposure=fake_seat.ALLOWS))
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(tmp_path / "customer.yaml"))
    theirs, asked = _today("tasks.handed_seat"), []
    monkeypatch.setattr(theirs.handed_attach, "prepare", lambda *_a, **_k: {"ok": True, "files": [{"file_id": "f"}]})
    known = {*fake_seat.RECORD, fake_seat._block_name()}
    given = {k: "x" for k in known} | {"files": [], "form": "answer", "unheard_of": 1}
    theirs._deliver(lambda ask: asked.append(ask) or {"ok": False}, given, lambda: None)
    assert set(asked[-1]) - {"action"} == known


def test_a_refused_reply_never_goes_on_a_later_try(seat: FakeSeat) -> None:
    what, seat.reply_outcomes = {"owed_id": ROW, "form": "answer", "message": "Yes."}, ["refused"]
    assert [deliver(seat, what)["reply"] for _ in range(3)] == ["refused"] * 3 and not seat.replies


def test_a_reply_is_refused_once_somebody_answered_after_the_row_closed(seat: FakeSeat) -> None:
    what, seat.reply_outcomes = {"owed_id": ROW, "form": "answer", "message": "Yes."}, ["failed"]
    assert deliver(seat, what)["reply"] == "failed"
    assert seat.sent is not None
    seat.sent.append(seat.message("m-9", "By hand.", "2026-01-05T12:00:00.000Z", ours=True))
    assert [deliver(seat, what)["reply"] for _ in range(2)] == ["refused"] * 2 and not seat.replies


def test_a_reply_waits_for_a_mailbox_that_cannot_be_reached(seat: FakeSeat) -> None:
    what, sent, seat.sent = {"owed_id": ROW, "form": "answer", "message": "Yes."}, seat.sent, None
    assert deliver(seat, what)["reply"] == "failed" and not seat.replies
    seat.sent = sent
    assert deliver(seat, what)["reply"] == "sent" and len(seat.replies) == 1


def test_a_matter_changed_after_the_save_ends_the_row_at_the_delivery(seat: FakeSeat) -> None:
    what = record(seat)
    seat.add_matter("matter-2", "1002", "Invented Two")
    assert seat.call("handover_matter", owed_id=ROW, number="1002", id="matter-2")["set"]
    assert deliver(seat, what)["error"] == "unproven_on_matter" and not seat.replies


def test_a_quiet_ending_says_nothing_and_an_open_turn_holds_only_a_reply(seat: FakeSeat) -> None:
    seat.rows[ROW]["seat_turn_open"] = True
    assert deliver(seat, {"owed_id": ROW, "form": "answer", "message": "Yes."})["error"] == "seat_turn_open"
    assert deliver(seat, {"owed_id": ROW, "form": "nothing_asked", "message": "Hi."})["error"] == "unworded"
    assert deliver(seat, {"owed_id": ROW, "form": "nothing_asked"})["reply"] == "none"
    again = deliver(seat, {"owed_id": ROW, "form": "nothing_asked"})
    assert not again["delivered"] and not again["already"] and not seat.replies


def test_the_matter_is_set_only_before_the_row_is_staged(seat: FakeSeat) -> None:
    row = "01HZZZZZZZZZZZZZZZZZZZZZZ2"
    seat.add_row(row)
    ask = {"owed_id": row, "number": "1001", "id": MATTER}
    assert seat.call("handover_matter", **{**ask, "id": "matter-9"})["error"] == "matter_mismatch"
    assert seat.call("handover_matter", **ask)["set"]
    assert [seat.call("handover_stage", owed_id=row)["staged"] for _ in range(2)] == [True, False]
    assert seat.call("handover_matter", **ask)["error"] == "staged"


# -- the reads ---------------------------------------------------------------------------------------------------------


def test_the_conversation_ends_at_the_claim_and_later_mail_is_told_apart(seat: FakeSeat, tmp_path: Path) -> None:
    row = seat.call("handover_row", owed_id=ROW)["row"]
    assert row["claimed_at"] == CLAIMED
    seat.mail["conv-1"].append(seat.message("m-2", "One more thing.", "2026-01-05T10:30:00.000Z"))
    assert len(seat.call("handover_mail", owed_id=ROW)["thread"]) == 1
    later = {"request_ref": row["request_ref"], "since": row["claimed_at"]}
    assert [m["text"] for m in seat.call("answer_thread", **later)["messages"]] == ["One more thing."]
    seat.sent = None
    assert "sent" not in seat.call("answer_thread", **later)  # unread, never "nothing was sent"
    seat.attachments[("m-2", "a-1")] = ("note.pdf", b"page")
    ask = {"graph_message_id": "m-2", "attachment_id": "a-1", "dest": str(tmp_path / "note.pdf")}
    assert seat.call("answer_file", **ask)["sha256"] == sha((tmp_path / "note.pdf").read_bytes())
    assert seat.call("handover_answered", owed_id=ROW, reclaim=True)["claimed_at"] > "2026-01-05T10:30"
    assert len(seat.call("handover_mail", owed_id=ROW)["thread"]) == 2


def test_a_listed_name_has_its_extension_apart_and_its_folders_whole_path(seat: FakeSeat) -> None:
    seat.matters[MATTER]["folders"]["folder-2"] = {"name": "Sent", "parent": "folder-1"}
    seat.add_file("a.b.docx", b"d", folder="folder-2")
    seat.add_file("begun.docx", None)
    (row,) = seat.call("matter_listing", matter_id=MATTER)["files"]
    assert (row["name"], row["ext"], row["folder"]) == ("a.b", ".docx", "Work/Sent")


def test_the_matter_is_read_as_it_stands(seat: FakeSeat, tmp_path: Path) -> None:
    fid = seat.add_file("record.pdf", b"record")
    assert seat.call("matter_listing", matter_id=MATTER)["files"][0]["id"] == fid
    got = seat.call(
        "pull_files", matter_id=MATTER, files={fid: "r.pdf", "gone": "g.pdf"}, dest=str(tmp_path), partial=True
    )
    assert got["sha256"] == {fid: sha(b"record")} and got["failed"] == {"gone": "not_held"}
    seat.readings[sha(b"record")] = {1: "words"}
    assert seat.call("page_readings", sha256=sha(b"record"), pages=[1, 2])["pages"] == {"1": "words", "2": None}


def test_the_library_and_the_firms_files_come_raw(seat: FakeSeat, tmp_path: Path) -> None:
    kept = {"kind": "some_kind", "name": "a.docx", "attorney": None}
    seat.library = [
        {**kept, "role": "base", "data": b"base"},
        {**kept, "role": "examples", "data": b"one", "attorney": "Avery  Quill", "set_type": "short"},
        {**kept, "kind": "other_kind", "role": "examples", "data": b"two", "attorney": "Lee Poe"},
    ]
    got = seat.call("library", kind="some_kind", dest=str(tmp_path))
    told = [(f["role"], f["attorney"], f["set_type"]) for f in got["files"]]
    assert told == [("base", None, None), ("examples", "avery quill", "short")]
    assert [(tmp_path / f"{f['sha256']}.docx").read_bytes() for f in got["files"]] == [b"base", b"one"]
    assert (got["kinds"], got["attorneys"]) == (["other_kind", "some_kind"], ["avery quill", "lee poe"])
    assert seat.call("library", kind="", dest=str(tmp_path)) == {**got, "files": []}
    seat.library = None
    assert seat.call("library", kind="some_kind", dest=str(tmp_path))["error"] == "library_unreadable"
    assert seat.call("responsible_attorney", matter_id=MATTER)["name"] == SIGNER
    seat.notes = {"all": "Plain words.", "long": "x" * 4001, "odd": None}
    notes = seat.call("working_notes", names=["all", "long", "odd", "gone"])["notes"]
    assert notes["all"] == [sha(b"Plain words."), "Plain words."]
    assert [notes[n] for n in ("long", "odd", "gone")] == [
        ["over 4000 bytes", ""],
        ["not root's own", ""],
        ["none", ""],
    ]


def test_a_firms_file_not_there_is_said_so(seat: FakeSeat) -> None:
    files = seat.call("firm_files", names=[ROSTER, "specs/none.json"])["files"]
    assert SIGNER in files[ROSTER] and files["specs/none.json"] is None


# -- the kill at every call --------------------------------------------------------------------------------------------


def _answers(seat: FakeSeat) -> None:
    seat.call("handover_row", owed_id=ROW)
    deliver(seat, {"owed_id": ROW, "form": "answer", "message": "Yes."})


def _careless(seat: FakeSeat) -> None:
    _answers(seat)
    if seat.calls[-1].answer is None and seat.replies:  # its answer was lost: it says it again by another way
        seat.replies.append(dict(seat.replies[0]))


def test_a_kill_at_every_call_catches_a_second_reply_and_passes_one() -> None:
    def check(seat: FakeSeat) -> None:
        assert len(seat.replies) == 1

    with pytest.raises(AssertionError, match=ROW):
        killed_everywhere(FakeSeat, _careless)
    # Four ways to be cut short, at each of the two calls of a first run and of two more.
    assert killed_everywhere(FakeSeat, _answers, check=check) == 4 * (2 + 2 + 2)
