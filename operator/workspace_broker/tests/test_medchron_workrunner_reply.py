"""A chronology the work runner delivered from the firm's workspace is answered
in the broker's words, in code, whatever the seat's ``fixed_wording`` mode
(2026-12-07, ``medchron_take.reply_in_code``). An old-route or hand delivery's
reply is unchanged: the model's words on an observe seat, recorded as today.

The record is the one ``tasks.medchron.deliver_by_smd --by workrunner`` writes:
its delivery carries ``by: workrunner``, the files filed and the review notes'
counts. One reply, bound to the delivery; a second send is refused.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_reply_binding import ADMIN, FakeMailbox, _ack_in_thread, _broker, _call, _chronology_task

from workspace_broker import fixed_wording, reply_text
from workspace_broker.medchron_ledger import MedchronLedger
from workspace_broker.reply_binding import BindingRefused

FILES = [
    {"file_id": "f-1", "name": "Doe Medical Chronology.docx", "bytes": 10, "sha256": "a" * 64},
    {"file_id": "f-2", "name": "Doe Review Notes.docx", "bytes": 10, "sha256": "b" * 64},
]
EXPECTED_NEW = (
    "The medical chronology for matter 900201 is filed on the matter, in its own folder. Documents read: 2. "
    "Pages: 340.\n\n"
    'Files filed in that folder: 2. The chronology is "Doe Medical Chronology.docx". '
    "Rows marked as not confirmed against their cited page: 3. Each is listed in the review notes. "
    "Rows read from a page image: 11. Each is listed in the review notes. "
    "Files on the matter not read: 1. The review notes say why for each."
)


def _ledger(tmp_path: Path) -> MedchronLedger:
    return MedchronLedger(str(tmp_path / "audit.db"), tmp_path / "mq")


def _delivered(tmp_path: Path, *, by: str | None = "workrunner", update: bool = False) -> str:
    task = _chronology_task(tmp_path, ["running"])
    delivery: dict = {"files": FILES, "counts": {"rows_unconfirmed": 3, "rows_from_images": 11, "files_not_read": 1}}
    if by:
        delivery["by"] = by
    if update:
        delivery["replaced"] = {"file_id": "f-old"}
    _ledger(tmp_path).record(
        task,
        "delivered",
        {
            "documents": 2,
            "pages": 340,
            "cents": 900,
            "folder_id": "fold-1",
            "covered": {"covered": ["d1", "d2"], "uncovered": []},
            "delivery": delivery,
        },
    )
    return task


def _box() -> FakeMailbox:
    box = FakeMailbox()
    _ack_in_thread(box)
    return box


def _send(broker, task: str, words: str) -> dict:
    binding = {"kind": "medchron_task", "task_id": task}
    return _call(broker, "msgraph_reply_bound", binding, payload={"comment": words}, session_id="sess-1")


def test_the_work_runners_delivery_is_bound_with_codes_words_on_an_observe_seat(tmp_path: Path) -> None:
    task = _delivered(tmp_path)
    row = _ledger(tmp_path).read(task)
    assert reply_text.code_sent("medchron_task", row)
    assert fixed_wording.render("medchron_task", row, {}) == [EXPECTED_NEW]
    bound = _call(_broker(tmp_path, _box()), "msgraph_reply_bind", {"kind": "medchron_task", "task_id": task})
    assert bound["fixed_wording"] == [EXPECTED_NEW]


def test_its_one_reply_is_codes_words_and_a_second_send_is_refused(tmp_path: Path) -> None:
    task = _delivered(tmp_path)
    box = _box()
    with pytest.raises(Exception, match="fixed_wording"):
        _send(_broker(tmp_path, box), task, "Here is your chronology, all done.")
    assert _send(_broker(tmp_path, box), task, EXPECTED_NEW)["recipients"] == [ADMIN]
    with pytest.raises(BindingRefused):
        _send(_broker(tmp_path, box), task, EXPECTED_NEW)
    assert len([m for m in box.sent if m["id"] == "S"]) == 1


def test_an_update_from_the_workspace_says_the_chronology_was_updated(tmp_path: Path) -> None:
    task = _delivered(tmp_path, update=True)
    text = fixed_wording.render("medchron_task", _ledger(tmp_path).read(task), {})[0]
    assert text.startswith("The chronology for matter 900201 was updated in its own folder")
    assert '"Doe Medical Chronology.docx"' in text and "$" not in text


def test_an_old_route_delivery_is_unchanged(tmp_path: Path) -> None:
    """FALSIFIER: marking every chronology code-sent would turn an observe seat's
    model reply into a refusal, and add the workspace's lines to its words."""
    task = _delivered(tmp_path, by=None)
    row = _ledger(tmp_path).read(task)
    assert not reply_text.code_sent("medchron_task", row)
    text = fixed_wording.render("medchron_task", row, {})[0]
    assert "Files filed in that folder" not in text and "Rows" not in text
    bound = _call(_broker(tmp_path, _box()), "msgraph_reply_bind", {"kind": "medchron_task", "task_id": task})
    assert "fixed_wording" not in bound
    assert _send(_broker(tmp_path, _box()), task, "Received.")["recipients"] == [ADMIN]


def test_a_hand_delivery_by_smd_is_not_code_sent(tmp_path: Path) -> None:
    task = _delivered(tmp_path, by="smd")
    assert not reply_text.code_sent("medchron_task", _ledger(tmp_path).read(task))


def test_the_status_read_marks_only_the_work_runners_delivery(tmp_path: Path) -> None:
    from workspace_broker import medchron_take

    ours, old = _delivered(tmp_path), _delivered(tmp_path, by=None)
    led = _ledger(tmp_path)
    assert medchron_take.reply_in_code(led.read(ours)) and not medchron_take.reply_in_code(led.read(old))
    # A running row is never code-sent, whatever its delivery block says.
    assert not medchron_take.reply_in_code({**led.read(ours), "state": "running"})
    assert not medchron_take.reply_in_code({"state": "delivered", "delivery_json": "{not json"})
    assert json.loads(led.read(ours)["delivery_json"])["by"] == "workrunner"


def test_a_record_without_the_counts_omits_their_sentences(tmp_path: Path) -> None:
    task = _chronology_task(tmp_path, ["running"])
    _ledger(tmp_path).record(
        task,
        "delivered",
        {"documents": 1, "pages": 9, "cents": 5, "folder_id": "f", "covered": {"covered": [], "uncovered": []},
         "delivery": {"files": FILES[:1], "by": "workrunner"}},
    )  # fmt: skip
    text = fixed_wording.render("medchron_task", _ledger(tmp_path).read(task), {})[0]
    assert text.endswith('Files filed in that folder: 1. The chronology is "Doe Medical Chronology.docx".')
    assert "review notes" not in text
