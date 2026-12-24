"""What a save cut short does next: looked for, adopted or given to SMD, and never sent twice."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from eight.plumbing import SAVES, folders, save, upload
from eight.tests.plumbing import fake_seat as fake
from eight.tests.plumbing.fake_seat import AFTER, BEFORE, ROW
from eight.tests.plumbing.test_reply import Case, case, quick, shortened, sound  # noqa: F401 - the two fixtures are used by name


def unseen(case: Case) -> None:
    """A save that went out, its answer lost, and the matter's list not showing it."""
    case.new().seat.fail(AFTER, "connection_reset_error", "send_file")
    listing = case.seat._op_matter_listing
    case.seat._op_matter_listing = lambda matter_id: {"ok": True, "files": []}  # type: ignore[method-assign]
    assert case.finish() == "not_yet:not_read_back" == case.finish()
    case.seat._op_matter_listing = listing  # type: ignore[method-assign]


def test_a_save_that_shows_late_is_adopted_and_not_sent_again(case: Case) -> None:
    unseen(case)
    assert case.finish() == "delivered" and case.saves() == 2  # the folder and the file
    sound(case)


def test_a_save_never_seen_goes_to_smd_and_is_never_sent_again(case: Case) -> None:
    unseen(case)
    case.seat.matters[fake.MATTER]["files"].clear()
    path = case.home / SAVES / "file-1.json"
    old = datetime.now(timezone.utc) - timedelta(seconds=save.UNSEEN_S + 1)
    path.write_text(json.dumps(json.loads(path.read_text()) | {"at": old.isoformat()}))
    before = case.saves()
    assert case.finish() == "for_smd:save_not_proven:ended" == case.finish()
    assert case.saves() == before and not case.seat.replies


def test_a_version_that_shows_late_is_waited_for_and_not_sent_again(case: Case) -> None:
    case.revises().seat.late_versions = 12
    assert case.finish() == "not_yet:not_read_back"
    assert case.until_done(20) == "delivered" and case.seat.files()[0]["version"] == 2


def test_a_save_known_not_to_have_gone_is_sent_on_the_next_try(case: Case) -> None:
    case.new().seat.fail(BEFORE, "seat_unreachable:nothing_placed", "send_file")
    assert case.finish() == "not_yet:seat_unreachable:nothing_placed" and not save.began(case.home)
    assert case.finish() == "delivered" and len(case.seat.files()) == 1


def test_the_files_are_the_ones_first_sent_whatever_is_handed_back_later(case: Case) -> None:
    case.new(("One.txt", b"one"), ("Two.txt", b"two")).seat.fail(BEFORE, "connection_reset_error", "send_file", times=9)
    assert case.finish() == "not_yet:not_read_back"
    case.new(("Other.txt", b"other"))
    assert case.finish() == "refused:reply_misses_file:1,reply_misses_file:2"


def test_a_file_the_client_changes_between_two_saves_is_not_written_over(case: Case) -> None:
    files = case.revises("A.txt", "B.txt").seat.files()
    real = case.seat._op_send_version

    def then(**args: Any) -> dict[str, Any]:
        case.seat.matters[fake.MATTER]["files"][files[1]["id"]]["data"] = b"the client's own"
        return real(**args)

    case.seat._op_send_version = then  # type: ignore[method-assign]
    assert case.finish() == "for_smd:delivered_file_changed:ended" and not case.seat.replies
    assert case.seat.files()[1]["sha256"] == fake.sha(b"the client's own")


def test_a_file_already_saved_is_not_looked_for_again(case: Case) -> None:
    """The client may move or rename it at once: it is told by its id from then on."""
    case.new(("One.txt", b"one"), ("Two.txt", b"two"))
    real, sent = case.seat._op_send_file, []

    def once(**args: Any) -> dict[str, Any]:
        sent.append(args["name"])
        return fake.no("record_not_placed") if len(sent) == 2 else real(**args)

    case.seat._op_send_file = once  # type: ignore[method-assign]
    assert case.finish() == "not_yet:record_not_placed"
    next(iter(case.seat.matters[fake.MATTER]["files"].values()))["name"] = "Renamed.txt"
    assert case.finish() == "delivered" and sent == ["One.txt", "Two.txt", "Two.txt"]


@pytest.mark.parametrize("name", ["file-1.json", "folders.json", "plan.json"])
def test_a_record_that_cannot_be_read_stops_everything(case: Case, name: str) -> None:
    unseen(case)
    (case.home / SAVES / name).write_text("{")
    before = case.saves()
    if name != "folders.json":  # the folder is settled in the plan: its own record is not needed any more
        assert case.finish() == "for_smd:record_unreadable:ended"
    with pytest.raises((save.Stop, upload.NotSaved)):
        save.touched(case.home) and folders.load(case.home / SAVES / name)
    assert case.saves() == before


def test_a_full_disk_sends_nothing(case: Case, monkeypatch: pytest.MonkeyPatch) -> None:
    def full(path: Path, held: Any) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(save, "keep", full)
    assert case.new().finish() == "not_yet:disk"
    assert not case.seat.files()


@pytest.mark.parametrize("code", ["os_error", "invented_refusal"])
def test_a_send_that_failed_for_a_reason_nobody_listed_is_never_sent_again(case: Case, code: str) -> None:
    """The program that carries it can fail here after it has sent the file, and the matter's list be late."""
    case.new().seat.late_files = 99
    case.seat.fail(AFTER, code, "send_file")
    assert {case.finish() for _ in range(4)} == {"not_yet:not_read_back"} and len(case.seat.files()) == 1


def test_only_a_listed_code_lets_a_receipt_go(case: Case, monkeypatch: pytest.MonkeyPatch) -> None:
    """Whatever upload.py says of a send that began: a code nobody thought of keeps the receipt, so it is looked for."""

    def fails(seat: Any, *, begun: Path, **to: Any) -> Any:
        real(seat, begun=begun, **to)
        raise upload.NotSaved("invented_code")

    real = upload.save_new
    monkeypatch.setattr(upload, "save_new", fails)
    assert case.new().finish() == "for_smd:invented_code:ended"
    assert save.load(case.home / SAVES / "file-1.json")["state"] == "sending"
    save.save_all(case.seat, case.home)  # a caller that went on would only look, and find it
    assert len(case.seat.files()) == 1


def test_a_file_the_clients_system_keeps_under_another_name_is_found_by_its_bytes(case: Case) -> None:
    shortened(case, ("09.22 Report.txt", b"the work")).seat.late_files = 12
    assert case.finish() == "not_yet:not_read_back"
    assert case.until_done(9) == "delivered" and len(case.seat.files()) == 1


def test_files_whose_names_are_shortened_to_one_are_each_saved_and_named_in_the_reply(case: Case) -> None:
    shortened(case, ("09.22 One.txt", b"one"), ("09.22 Two.txt", b"two"), ("09.22 Six.txt", b"six"))
    assert case.finish() == "delivered" and {f["name"] for f in case.seat.files()} == {"09.txt"}
    held = {f["id"]: f["sha256"] for f in case.seat.files()}
    said = {f["file_id"]: f["sha256"] for f in case.seat.deliveries[ROW]["files"]}
    assert said == held and len(held) == 3 and len(case.seat.replies) == 1


def test_kept_bytes_that_changed_on_this_disk_are_never_sent(case: Case) -> None:
    case.new().seat.fail(BEFORE, "seat_unreachable:nothing_placed", "send_file")
    case.finish()
    next((case.home / save.BYTES).iterdir()).write_bytes(b"other bytes")
    with pytest.raises(save.Stop, match="kept_bytes_changed"):
        save.save_all(case.seat, case.home)
    assert not case.seat.files()


def test_a_matter_changed_after_a_save_began_goes_to_smd(case: Case) -> None:
    unseen(case)
    case.seat.add_matter("matter-2", "1002", "Invented Two")
    case.seat.rows[ROW] |= {"matter_id": "matter-2", "matter_number": "1002"}
    assert case.finish() == "for_smd:another_matter_since:ended" and not case.seat.replies


@pytest.mark.parametrize("when", [BEFORE, AFTER])
def test_a_large_version_whose_address_was_lost_is_simply_asked_for_again(case: Case, when: str) -> None:
    case.revises(data=b"n" * 1500).seat.fail(when, "connection_reset_error", "begin_version")
    assert case.finish() == "not_yet:connection_reset_error" and not save.began(case.home)
    assert case.finish() == "delivered" and case.seat.files()[0]["version"] == 2
