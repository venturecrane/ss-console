"""The contract is what today's door takes, and the fake seat can fail: it doubles what a real seat would double."""

from __future__ import annotations

import importlib
import inspect
import json
import re
from pathlib import Path
from typing import Any

import pytest

from eight import plumbing
from eight.plumbing import OPS, RAW_READS, SENDS
from eight.tests.plumbing import fake_seat
from eight.tests.plumbing.fake_seat import AFTER, BEFORE, CLAIMED, FOLDER, HALF, MATTER, REQUESTER, ROSTER, ROW, SIGNER
from eight.tests.plumbing.fake_seat import (
    FakeSeat,
    Killed,
    NotInTheContract,
    cut_at_first_period,
    killed_everywhere,
    sha,
)


@pytest.fixture
def seat() -> FakeSeat:
    return FakeSeat()


@pytest.fixture
def draft(tmp_path: Path) -> Path:
    path = tmp_path / "draft.docx"
    path.write_bytes(b"invented words")
    return path


def save(seat: FakeSeat, path: Path) -> dict[str, Any]:
    """One send, and what a read-back would then tell of it."""
    where = {"matter_id": MATTER, "folder_id": FOLDER, "folder_name": ""}
    got = seat.call("send_file", **where, name=path.name, path=str(path))
    if not got["ok"]:
        return got
    data = path.read_bytes()
    return {**got, "file_id": seat.files()[-1]["id"], "name": path.name, "bytes": len(data), "sha256": sha(data)}


def record(saved: dict[str, Any], message: str = "It is on the matter.") -> dict[str, Any]:
    named = {k: saved[k] for k in ("file_id", "name", "bytes", "sha256")}
    return {"owed_id": ROW, "form": "new_document", "files": [named], "message": message}


def deliver(seat: FakeSeat, what: dict[str, Any]) -> dict[str, Any]:
    return seat.call("handover_deliver", record=what)


def _args(fn: Any) -> str:
    params = [p for p in inspect.signature(fn).parameters.values() if p.name != "self"]
    return " ".join(p.name + ("" if p.default is p.empty else "?") for p in params)


def _today(module: str) -> Any:
    """Today's own module; skipped only once its file is deleted, never because it did not import."""
    operator, file = Path(__file__).resolve().parents[3], module.replace(".", "/") + ".py"
    if not any((root / file).exists() for root in (operator, operator / "runners" / "jobs")):
        pytest.skip(f"{module} is gone")
    return importlib.import_module(module)


# -- the contract ------------------------------------------------------------------------------------------------------


def test_every_entry_point_is_in_the_table_as_it_is_in_the_code() -> None:
    rows = re.findall(r"^  (\w+) \[(READ|ONCE)\] +(.+?) -> ", plumbing.__doc__ or "", re.M)
    assert [r[0] for r in rows] and {r[0] for r in rows} == set(OPS)
    for op, asked, args in rows:
        assert (asked == "READ") is OPS[op].read, op
        named = set(re.findall(r"\w+", re.sub(r"\(.*?\)|\{.*?\}", "", args)))
        assert named == set(OPS[op].args.replace("?", "").split()), op


def test_the_fake_takes_what_the_contract_says() -> None:
    assert {n.removeprefix("_op_") for n in dir(FakeSeat) if n.startswith("_op_")} == set(OPS)
    assert {op: _args(getattr(FakeSeat, f"_op_{op}")) for op in OPS} == {op: o.args for op, o in OPS.items()}


def test_todays_door_takes_what_the_contract_says() -> None:
    """Until today's code is gone: its names, its arguments, and nothing it writes with called a read."""
    today = _today("workrunner_adapters.seat_calls")
    ops = {op: o for op, o in OPS.items() if op not in SENDS | RAW_READS}
    assert {op: _args(getattr(today.RealSeat, f"op_{op}")) for op in ops} == {op: o.args for op, o in ops.items()}
    # Two pure reads that today's door asks only once.
    assert {op for op, o in ops.items() if o.read} - today.READS == {"matter_folders", "attorney_of"}
    assert not {op for op, o in ops.items() if not o.read} & today.READS


def test_the_error_codes_are_todays() -> None:
    errors = _today("workrunner_adapters.seat_errors")
    assert plumbing.UNREACHABLE == errors.UNREACHABLE and errors.NOTHING_PLACED in plumbing.NOTHING_SENT
    assert not any(errors.unreachable(code) for code in plumbing.CUT_OFF | plumbing.LATER)
    handover = _today("workspace_broker.handover")
    assert plumbing.END_CODES == handover.COULD_NOT - {"deadline"}


# -- the fake can fail -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("op", "args", "said"),
    [
        ("handover_rows", {"owed_id": ROW}, "no seat call is named 'handover_rows'"),
        ("read_sha", {"matter_id": MATTER, "file": "f"}, r"does not take \['file'\], was not given \['file_id'\]"),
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


def test_a_file_asked_for_twice_is_two_files(seat: FakeSeat, draft: Path) -> None:
    first, second = save(seat, draft), save(seat, draft)
    assert first["file_id"] != second["file_id"] and len(seat.files()) == 2
    assert seat.repeated() == [f"file {MATTER} /Work draft.docx {sha(b'invented words')}"]
    told = [(w["op"], w["matter_id"], w["folder_id"], w["name"], w["sha256"]) for w in seat.writes()]
    assert told == [("send_file", MATTER, FOLDER, "draft.docx", sha(b"invented words"))] * 2


def test_a_save_that_names_no_folder_is_refused_and_a_folder_made_twice_is_two(seat: FakeSeat, draft: Path) -> None:
    where = {"matter_id": MATTER, "folder_id": "", "folder_name": "New", "name": "a.docx"}
    assert seat.call("send_file", **where, path=str(draft))["error"] == "no_folder"
    assert seat.call("begin_file", **where, sha256="s")["error"] == "no_folder"
    assert not seat.files() and not seat.writes(landed=True)
    for _ in range(2):
        seat.call("make_folder", matter_id=MATTER, name="New")
    assert [f["name"] for f in seat.call("matter_folders", matter_id=MATTER)["folders"]] == ["Work", "New", "New"]
    assert seat.repeated()


def test_a_lost_answer_happened_and_a_call_that_never_arrived_did_not(seat: FakeSeat, draft: Path) -> None:
    seat.fail(AFTER, "connection_reset_error", "send_file")
    assert save(seat, draft) == {"ok": False, "error": "connection_reset_error"}
    assert len(seat.files()) == 1 and seat.calls[-1].landed and seat.calls[-1].answer is None
    seat.fail(BEFORE, "connection_reset_error", "send_file")
    assert not save(seat, draft)["ok"] and len(seat.files()) == 1 and not seat.calls[-1].landed
    assert [w["landed"] for w in seat.writes()] == [True, False] and len(seat.writes(landed=True)) == 1


def test_a_death_is_raised_past_every_handler(seat: FakeSeat, draft: Path) -> None:
    seat.fail(AFTER)
    with pytest.raises(Killed):
        try:
            save(seat, draft)
        except Exception:  # noqa: BLE001 - the point: a broad handler in the code under test must not catch a death
            pytest.fail("a death was swallowed")
    assert len(seat.files()) == 1


def test_out_of_reach_and_restarting_last_as_many_calls_as_told(seat: FakeSeat) -> None:
    seat.unreachable(2)
    seat.restarting(1)
    said = [seat.call("handover_row", owed_id=ROW).get("error") for _ in range(4)]
    assert said == ["seat_unreachable", "seat_unreachable", "seat_draining", None]
    assert set(said[:3]) <= plumbing.UNREACHABLE


def _version(seat: FakeSeat, file_id: str, path: Path) -> dict[str, Any]:
    """A version on the file as it stands now: what a caller that never looks at the bytes would send."""
    at = {"matter_id": MATTER, "file_id": file_id}
    meta = seat.call("file_meta", **at)
    return seat.call("send_version", **at, **{k: meta[k] for k in ("version", "folder_id", "name")}, path=str(path))


def test_a_version_late_to_appear_is_sent_twice_by_a_caller_that_does_not_only_look(
    seat: FakeSeat, draft: Path
) -> None:
    fid, seat.late_versions = seat.add_file("old.docx", b"old"), 1
    at = {"matter_id": MATTER, "file_id": fid}
    assert _version(seat, fid, draft)["ok"] and not seat.repeated()
    assert [seat.call("read_sha", **at)["sha256"] for _ in range(2)] == [sha(b"old"), sha(b"invented words")]
    assert _version(seat, fid, draft)["ok"]
    assert seat.repeated() == [f"version {fid} {sha(b'invented words')}"]


def test_a_file_the_matter_does_not_hold_is_told_as_gone_and_takes_no_version(seat: FakeSeat, draft: Path) -> None:
    gone = {"ok": True, "version": "", "folder_id": "", "name": "", "deleted": True}
    assert seat.call("file_meta", matter_id=MATTER, file_id="gone") == gone
    assert _version(seat, "gone", draft)["error"] == "version_refused" and not seat.writes(landed=True)
    seat.fail(BEFORE, "no_payload", "file_meta")  # a read that failed is another thing
    assert seat.call("file_meta", matter_id=MATTER, file_id="gone") == {"ok": False, "error": "no_payload"}


def test_the_single_sends_stop_on_a_file_that_moved_and_leave_a_begun_file_empty(seat: FakeSeat, draft: Path) -> None:
    where = {"matter_id": MATTER, "folder_id": FOLDER, "name": "new.docx"}
    begun = seat.call("begin_file", **where, folder_name="Work", sha256=sha(b"invented words"))
    at = {"matter_id": MATTER, "file_id": begun["file_id"]}
    assert seat.call("read_sha", **at)["error"] == "not_readable"
    assert seat.call("put_bytes", url=begun["url"], path=str(draft))["ok"]
    assert seat.call("end_upload", write=begun["write"], error=None)["ok"]
    meta = seat.call("file_meta", **at)
    read = {**at, "version": meta["version"], "folder_id": FOLDER, "name": "new.docx"}
    draft.write_bytes(b"newer")
    assert seat.call("send_version", **read, path=str(draft))["ok"]
    assert seat.call("send_version", **read, path=str(draft))["error"] == "version_refused"
    assert seat.call("begin_version", **read, sha256=sha(b"newer"))["error"] == "version_refused"
    assert [f["sha256"] for f in seat.files()] == [sha(b"newer")] and not seat.repeated()
    assert "store.example.test" not in json.dumps(seat.writes())  # the address of a send is never in a record


# -- the fake is as slow and as odd as the client's system -------------------------------------------------------------


def _listed(seat: FakeSeat) -> list[str]:
    return [r["name"] + r["ext"] for r in seat.call("matter_listing", matter_id=MATTER)["files"]]


def test_a_new_file_and_a_new_folder_are_missing_from_as_many_listings_as_told(seat: FakeSeat, draft: Path) -> None:
    old, seat.late_files, seat.late_folders = seat.add_file("old.docx", b"old"), 2, 1
    saved = save(seat, draft)
    assert seat.call("read_sha", matter_id=MATTER, file_id=saved["file_id"])["ok"] and old  # by its id, at once
    assert [_listed(seat) for _ in range(3)] == [["old.docx"], ["old.docx"], ["old.docx", "draft.docx"]]
    top = seat.call("make_folder", matter_id=MATTER, name="Top")["folder_id"]
    seat.late_folders = 0
    under = seat.call("make_folder", matter_id=MATTER, name="Under", parent_id=top)["folder_id"]
    seat.add_file("in.docx", b"in", folder=under)
    rows = seat.call("matter_listing", matter_id=MATTER)["files"]
    assert (rows[-1]["folderId"], rows[-1]["folder"]) == (under, "")  # the file shows before its folder does
    seat.unlisted[top] = 1
    shown = [[f["name"] for f in seat.call("matter_folders", matter_id=MATTER)["folders"]] for _ in range(2)]
    assert shown == [["Work"], ["Work", "Top", "Under"]]


def test_a_save_cut_between_its_two_halves_leaves_a_file_nobody_lists(seat: FakeSeat, draft: Path) -> None:
    seat.fail(HALF, "no_payload", "send_file")
    assert save(seat, draft)["error"] == "no_payload" and [f["sha256"] for f in seat.files()] == [None]
    assert _listed(seat) == [] and seat.calls[0].landed
    seat.list_begun = True
    assert _listed(seat) == ["draft.docx"]


def test_a_name_can_come_back_other_than_it_was_sent(seat: FakeSeat, tmp_path: Path) -> None:
    path = tmp_path / "09.22 notes.docx"
    path.write_bytes(b"words")
    seat.kept_name = cut_at_first_period
    fid = save(seat, path)["file_id"]
    assert _listed(seat) == ["09.docx"]
    assert seat.call("file_meta", matter_id=MATTER, file_id=fid)["name"] == "09.docx"
    seat.ext_in_name = True
    row = seat.call("matter_listing", matter_id=MATTER)["files"][0]
    assert (row["name"], row["ext"]) == ("09.docx", ".docx")
    assert seat.call("file_meta", matter_id=MATTER, file_id=fid)["name"] == "09.docx.docx"  # as its record joins it
    assert _version(seat, fid, path)["ok"]


# -- the row -----------------------------------------------------------------------------------------------------------


def test_a_delivery_closes_once_and_replies_once(seat: FakeSeat, draft: Path) -> None:
    what = record(save(seat, draft))
    first, second = deliver(seat, what), deliver(seat, {**what, "message": "Other words."})
    assert first == {"ok": True, "delivered": True, "already": False, "reply": "sent"}
    assert second == {"ok": True, "delivered": False, "already": True, "reply": "already_sent"}
    assert [r["message"] for r in seat.replies] == ["It is on the matter."] and not seat.repeated()
    assert seat.call("handover_row", owed_id=ROW)["error"] == "already_delivered"


def test_a_row_closed_with_no_reply_is_replied_to_on_the_next_try(seat: FakeSeat, draft: Path) -> None:
    what = record(save(seat, draft))
    seat.fail(HALF, op="handover_deliver")
    with pytest.raises(Killed):
        deliver(seat, what)
    assert seat.deliveries and not seat.replies
    seat.reply_outcomes = ["failed"]
    assert [deliver(seat, what)["reply"] for _ in range(3)] == ["failed", "sent", "already_sent"]


def test_a_file_not_there_as_named_ends_the_row_and_nothing_is_said(seat: FakeSeat, draft: Path) -> None:
    what = record({**save(seat, draft), "sha256": sha(b"not these")})
    assert deliver(seat, what)["error"] == "unproven_on_matter" and not seat.replies
    assert seat.call("handover_row", owed_id=ROW)["error"] == "not_the_workspaces"


def test_a_file_whose_bytes_cannot_be_fetched_ends_the_row_too(seat: FakeSeat, draft: Path) -> None:
    what, seat.unread_deliveries = record(save(seat, draft)), 1
    assert deliver(seat, what)["error"] == "unproven_on_matter"
    assert deliver(seat, what)["error"] == "row_not_the_workspaces" and not seat.replies


def test_a_file_named_without_its_size_is_refused_and_ends_nothing(seat: FakeSeat, draft: Path) -> None:
    saved = save(seat, draft)
    for size in (None, 0, True, "14"):
        assert deliver(seat, record({**saved, "bytes": size}))["error"] == "unproven_filing"
    assert deliver(seat, record(saved))["reply"] == "sent"


def test_one_lanes_documents_need_their_own_block_and_the_seat_says_so_after_the_save(
    seat: FakeSeat, draft: Path
) -> None:
    own, name = _today("workspace_broker.handover_chron"), fake_seat._block_name()
    seat.rows[ROW]["envelope"] = {"lane": own.LANE}
    what = record(save(seat, draft))
    refused = [
        deliver(seat, what | more)["error"] for more in ({}, {name: {}}, {name: {"covered": {"covered": ["f"]}}})
    ]
    assert len(set(refused)) == 2 and len(seat.files()) == 1 and not seat.replies and not seat.deliveries
    good = {"covered": {"covered": ["f"], "uncovered": []}, "read": [{"file_id": "f", "pages": [1]}]}
    assert deliver(seat, what | {name: good, "unheard_of": 1})["reply"] == "sent"
    assert seat.deliveries[ROW][name] == good and "unheard_of" not in seat.deliveries[ROW]


def test_the_record_holds_what_the_seat_passes_on() -> None:
    code = inspect.getsource(_today("jobs.handover_seat")._deliver)
    passed = set(re.findall(r'"(\w+)"', "".join(re.findall(r"(?:keys = |for k in )\((.+?)\)", code))))
    assert passed == {*fake_seat.RECORD, fake_seat._block_name()}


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


def test_an_ending_whose_page_did_not_land_leaves_the_row_ours(seat: FakeSeat) -> None:
    ask, seat.lost_pages = {"owed_id": ROW, "code": "cost_limit"}, 1
    assert seat.call("handover_end", **ask) == {"ok": True, "ended": False}
    assert seat.call("handover_row", owed_id=ROW)["ok"] and not seat.writes(landed=True)
    assert seat.call("handover_end", **ask)["ended"] and not seat.call("handover_row", owed_id=ROW)["ok"]
    seat.lost_pages = 1
    assert seat.call("handover_end", **ask)["ended"] is False and seat.lost_pages == 1  # not ours: no page is tried
    assert seat.call("handover_end", owed_id="no-such-row", code="cost_limit") == {"ok": True, "ended": False}


def test_a_matter_changed_after_the_save_ends_the_row_at_the_delivery(seat: FakeSeat, draft: Path) -> None:
    what = record(save(seat, draft))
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


def test_an_ended_row_is_smds_not_closed(seat: FakeSeat) -> None:
    ask = {"owed_id": ROW, "code": "needs_firm_input"}
    assert [seat.call("handover_end", **ask)["ended"] for _ in range(2)] == [True, False]
    assert seat.call("handover_row", owed_id=ROW)["error"] == "not_the_workspaces"
    assert seat.call("handover_end", owed_id=ROW, code="deadline")["error"] == "not_a_could_not_code"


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


def test_a_folder_in_a_folder_shows_its_whole_path_and_a_listed_name_its_extension_apart(seat: FakeSeat) -> None:
    under = [seat.call("make_folder", matter_id=MATTER, name="Sent", parent_id=p)["folder_id"] for p in (FOLDER, "")]
    folders = {f["id"]: f for f in seat.call("matter_folders", matter_id=MATTER)["folders"]}
    assert [folders[i]["path"] for i in (FOLDER, *under)] == ["/Work", "/Work/Sent", "/Sent"]
    assert [folders[i]["parentId"] for i in (FOLDER, *under)] == [None, FOLDER, None]
    fid = seat.add_file("a.b.docx", b"d", folder=under[0])
    row = seat.call("matter_listing", matter_id=MATTER)["files"][0]
    assert (row["name"], row["ext"], row["folder"]) == ("a.b", ".docx", "Work/Sent")
    assert seat.call("read_sha", matter_id=MATTER, file_id=fid)["name"] == "a.b.docx"
    assert not seat.repeated()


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


def test_an_attorney_is_who_the_installed_roster_says(seat: FakeSeat) -> None:
    files = seat.call("firm_files", names=[ROSTER, "specs/none.json"])["files"]
    assert SIGNER in files[ROSTER] and files["specs/none.json"] is None
    who = [seat.call("attorney_of", email=e)["attorney"] for e in (REQUESTER, "pat@example.test")]
    assert who == [SIGNER, ""]
    seat.firm_files[ROSTER] = "{}"
    assert seat.call("attorney_of", email=REQUESTER)["error"] == "roster_unusable"
    del seat.firm_files[ROSTER]
    assert seat.call("attorney_of", email=REQUESTER)["error"] == "roster_missing"


# -- the kill at every call --------------------------------------------------------------------------------------------


def _careless(made: tuple[FakeSeat, Path]) -> None:
    seat, path = made
    deliver(seat, record(save(seat, path)))


def _careful(made: tuple[FakeSeat, Path]) -> None:
    """The shape the real one takes: say it on disk first, and on a later try look, never send again."""
    seat, path = made
    mark = path.with_suffix(".sending")
    if not mark.exists():
        mark.write_text("sending")
        save(seat, path)
    rows = seat.call("matter_listing", matter_id=MATTER)
    if not rows["ok"]:
        return
    for row in (r for r in rows["files"] if (r["folderId"], r["name"] + r["ext"]) == (FOLDER, path.name)):
        got = seat.call("read_sha", matter_id=MATTER, file_id=row["id"])
        if got.get("sha256") == sha(path.read_bytes()):
            named = {"file_id": row["id"], "name": path.name, "bytes": row["size"], "sha256": got["sha256"]}
            deliver(seat, record(named))


def _fresh(tmp_path: Path) -> Any:
    count = iter(range(1000))

    def make() -> tuple[FakeSeat, Path]:
        path = tmp_path / str(next(count)) / "draft.docx"
        path.parent.mkdir()
        path.write_bytes(b"invented words")
        return FakeSeat(), path

    return make


def test_a_kill_at_every_call_catches_a_careless_save(tmp_path: Path) -> None:
    with pytest.raises(AssertionError, match="file matter-1 /Work draft.docx"):
        killed_everywhere(_fresh(tmp_path), _careless, lambda made: made[0])


def test_a_kill_at_every_call_passes_a_careful_one(tmp_path: Path) -> None:
    def check(made: tuple[FakeSeat, Path]) -> None:
        assert len([f for f in made[0].files() if f["sha256"]]) == len(made[0].replies)

    # Four ways to be cut short, at each call of a first run (4) and of two more (3 each: nothing is sent again).
    assert killed_everywhere(_fresh(tmp_path), _careful, lambda made: made[0], check) == 4 * (4 + 3 + 3)
