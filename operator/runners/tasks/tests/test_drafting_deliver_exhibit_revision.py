"""A revision that changed only an exhibit is recorded as delivered, with its one reply (review of #4446,
2026-12-08).

"Add pages 1 to 2 of 101 Scene Photos to Exhibit 1" changes no Word file: the revision files only a new
version of the firm's Exhibit 1. The seat refused any delivery record without a draft, so the exhibit was changed
on the matter, the task was never delivered, no reply went out, and it ended held. A revision's record may now
name only new versions of delivered files (each with ``revises``); a first draft's still needs a draft.

Driven against the real broker and ledger (test_drafting_deliver_by_smd.py's seat). Every name is invented.
"""

from __future__ import annotations

import json

import pytest
from test_drafting_deliver_by_smd import (  # noqa: F401 - seat is the pytest fixture these tests take by name
    GATEWAY_PID,
    REPLY,
    _ended,
    _envelope,
    _filed,
    _notify,
    _rec,
    _row,
    _wakes,
    seat,
)
from workspace_broker import work_kind_takers
from workspace_broker.drafting_ledger import validate_envelope

from tasks.drafting import deliver_by_smd as dbs

ASK = "Add pages 1 to 2 of 101 Scene Photos to Exhibit 1."
EXHIBIT = {
    "file_id": "file-exhibit-one",
    "name": "Exhibit 1 - Records.pdf",
    "bytes": 52000,
    "sha256": "e" * 64,
    "role": "exhibit",
    "revises": "Exhibit 1 - Records.pdf",
}


@pytest.fixture(autouse=True)
def _seat_zone(monkeypatch, tmp_path):
    """The seat's zone and an empty request index, as test_drafting_deliver_by_smd.py sets them."""
    monkeypatch.setenv("HERMES_TIMEZONE", "America/Phoenix")
    monkeypatch.setenv("SMD_REQUEST_INDEX_DB_PATH", str(tmp_path / "no-requests.db"))


def _revision(seat) -> str:
    """A reply in the first task's thread, queued as its revision, claimed and stopped as the workspace's
    delivery stops it before recording."""
    broker, _client, work_kind, _db, queue = seat
    first = _ended(seat, "stopped")
    dbs.apply(work_kind, dbs.plan(work_kind, first, _rec(), quiet=True))
    out = broker.handle(
        {"action": "drafting_task_submit", "envelope": _envelope(REPLY, ASK)}, peer_pid=GATEWAY_PID, peer_uid=4242
    )
    assert out["accepted"] and out["mode"] == "revise", out
    jid = out["task_id"]
    jd = work_kind.task_dir(jid)
    jd.mkdir(parents=True)
    (queue / f"{jid}.json").replace(jd / "envelope.json")
    assert json.loads((jd / "envelope.json").read_text())["revise"]["prior_task_id"] == first
    for state, fields in (("running", {}), ("failed", {"cents": 80, "reason": "stopped_by_smd: by workrunner"})):
        broker.handle(
            {"action": "drafting_task_record", "task_id": jid, "state": state, "fields": fields}, peer_pid=1, peer_uid=0
        )
    (jd / "daemon.json").write_text(json.dumps({"claimed": True, "state": "stopped_by_smd", "attempts": 1}))
    return jid


def test_an_exhibit_only_revision_is_delivered_once_with_one_reply(seat, tmp_path, monkeypatch) -> None:
    broker, _client, work_kind, _db, _queue = seat
    jid = _revision(seat)
    before = list(_wakes(work_kind))
    record = {"folder_id": "folder-0101", "files": [EXHIBIT]}
    # As the workspace records it: --notify, so the Operator answers the request (seat_calls ``deliver``).
    dbs.apply(work_kind, dbs.plan(work_kind, jid, record, **_notify(_filed(record=record))))
    row = _row(broker, jid)
    assert row["state"] == "delivered"
    assert [(f["name"], f["role"]) for f in json.loads(row["delivery_json"])["files"]] == [
        ("Exhibit 1 - Records.pdf", "exhibit")
    ]
    assert [p["file_id"] for p in broker.drafting.ledger.proven_files(jid)] == ["file-exhibit-one"]
    assert [w for w in _wakes(work_kind) if w not in before] == [jid]  # the reply, queued once
    # Asked to record it again: refused, nothing more written, no second reply.
    with pytest.raises(dbs.Refused, match="is delivered"):
        dbs.plan(work_kind, jid, record, **_notify(_filed(record=record)))
    assert [w for w in _wakes(work_kind) if w not in before] == [jid]
    # The thread's next change still finds the drafts: an exhibit-only delivery adds none and hides none.
    # A thread with exhibits is the workspace's (it revises exhibits; the old route held them for SMD).
    base = tmp_path / "kind-proofs"
    base.mkdir()
    (base / work_kind_takers.AUTHORED_NAME).write_text(
        "schema: 1\nlanes: {}\nrevoked:\n  - key: document-drafter.revise_discovery_response\n"
        "    why: closed\n    taken_by: workrunner\n"
    )
    monkeypatch.setenv(work_kind_takers.DIR_ENV, str(base))
    change = validate_envelope(_envelope(REPLY, "Please shorten the objections."))
    rev = broker.drafting._route(change, "", GATEWAY_PID)
    assert [u["file_id"] for u in rev["units"]] == ["file-set-one", "file-set-two"]


def test_a_first_draft_or_a_file_that_is_no_new_version_still_needs_a_draft(seat) -> None:
    first = _ended(seat, "stopped")
    _broker, _client, work_kind, _db, _queue = seat
    with pytest.raises(dbs.Refused, match="at least one filed draft"):
        dbs.plan(work_kind, first, {"folder_id": "folder-0101", "files": [EXHIBIT]}, quiet=True)
    jid = _revision(seat)
    new_file = {k: v for k, v in EXHIBIT.items() if k != "revises"}
    with pytest.raises(dbs.Refused, match="each with revises"):
        dbs.plan(work_kind, jid, {"folder_id": "folder-0101", "files": [new_file]}, quiet=True)
