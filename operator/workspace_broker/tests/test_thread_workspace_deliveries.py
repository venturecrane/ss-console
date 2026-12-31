"""``thread_recent`` shows what the firm's workspace saved for the requests of the turn's thread (2026-12-31).

An attorney asked, in the thread of a set of documents the workspace had delivered, for the memo that goes with them.
The turn was shown no delivery at all, so it could not tell what had been made. Every value here is invented.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from workspace_broker import handed, handed_return, smd_owed
from workspace_broker.tests import test_reply_binding as rb
from workspace_broker.tests.test_thread_recent import _ask, _drafting_rows, _seat

THREAD = "CONV-1"
WORDS = "The two responses are saved in the Discovery folder on the matter."


@pytest.fixture(autouse=True)
def handing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(handed, "switched_on", lambda: frozenset({"request"}))


def _file(name: str, **more: str) -> dict:
    return {"file_id": f"id-{name}", "name": name, "bytes": 10, "sha256": "a" * 64, **more}


def _delivered(
    broker, ref: str, files: list[dict], *, thread: str = THREAD, klass: str = "discovery_response", **env: object
) -> str:
    """One request handed to the workspace and delivered through the seat's own record of both."""
    db = broker.audit_db_path
    envelope = {"work_kind": "drafting", "matter": {"id": rb.MATTER, "number": "900417"}, **env}
    assert smd_owed.record(db, None, handed.KIND_JOB_REQUEST, ref, "asked", page=False, document_class=klass,
                           matter_number="900417", envelope=envelope)  # fmt: skip
    conn = sqlite3.connect(db)
    try:
        with conn:
            conn.execute("UPDATE smd_owed SET conversation_id = ? WHERE request_ref = ?", (thread, ref))
        (owed,) = conn.execute("SELECT id FROM smd_owed WHERE request_ref = ?", (ref,)).fetchone()
    finally:
        conn.close()
    form = "new_document" if files else "answer"
    assert handed_return.deliver(db, None, owed, form, files, [], message=WORDS)["delivered"] is True
    return owed


def _shown(broker) -> list[tuple[str, str, list[str]]]:
    return [(f["document"], f["matter"], f["files"]) for f in _ask(broker)["filed"]]


def test_a_delivery_in_the_thread_reaches_the_turn_by_kind_matter_and_names_only(tmp_path: Path) -> None:
    """FALSIFIER: ``filed`` read the seat's own tables alone, and this was []."""
    broker, _box = _seat(tmp_path)
    _delivered(broker, "<first@x>", [_file("Responses to RFAs.docx"), _file("Responses to RFPs.docx")])
    out = _ask(broker)
    [entry] = out["filed"]
    assert entry.pop("at")
    assert entry == {
        "document": "discovery_response",
        "matter": "900417",
        "files": ["Responses to RFAs.docx", "Responses to RFPs.docx"],
    }
    assert WORDS not in json.dumps(out) and "a" * 64 not in json.dumps(out)


def test_a_second_request_in_the_thread_is_its_own_line_beside_the_seats_own(tmp_path: Path) -> None:
    broker, _box = _seat(tmp_path, drafting=True)
    _drafting_rows(broker, [(rb.IMID, "delivered", "special_interrogatories")])
    _delivered(broker, "<first@x>", [_file("Responses.docx")])
    _delivered(broker, "<second@x>", [_file("Memo.docx")], klass="memo")
    assert sorted(_shown(broker)) == [
        ("discovery_response", "900417", ["Responses.docx"]),
        ("memo", "900417", ["Memo.docx"]),
        ("special_interrogatories", "900417", [f"Rogs delivered {rb.IMID}.docx"]),
    ]


def test_another_threads_delivery_and_one_that_saved_nothing_are_not_shown(tmp_path: Path) -> None:
    broker, _box = _seat(tmp_path)
    assert _shown(broker) == []
    _delivered(broker, "<elsewhere@x>", [_file("Other.docx")], thread="CONV-2")
    _delivered(broker, "<question@x>", [])
    assert _shown(broker) == []


def test_a_request_whose_row_names_no_thread_is_found_by_its_email(tmp_path: Path) -> None:
    broker, _box = _seat(tmp_path)
    _delivered(broker, rb.IMID, [_file("Mine.docx")], thread="")
    _delivered(broker, "<unknown@x>", [_file("Not known.docx")], thread="")
    assert _shown(broker) == [("discovery_response", "900417", ["Mine.docx"])]


def test_one_delivery_of_several_files_for_work_on_two_matters_names_each_where_it_is(tmp_path: Path) -> None:
    """The variation the fix was not built from: one email that asked for two pieces of work, one of no listed kind,
    whose files went to different folders of different matters. Each file is told under its own work and matter."""
    broker, _box = _seat(tmp_path)
    tasks = [
        {"id": "T1", "work_kind": "drafting", "matter_id": "m-1", "matter_number": "900417", "envelope": {}},
        {"id": "T2", "work_kind": "demand", "matter_id": "m-2", "matter_number": "900555", "envelope": {}},
    ]
    files = [
        _file("Letter to the court.docx", task="T1", folder_name="Correspondence"),
        _file("Demand.docx", task="T2", folder_name="Demand"),
        _file("Exhibit list.xlsx", task="T1", folder_name="Trial/Exhibits"),
    ]
    _delivered(broker, "<two@x>", files, klass="", tasks=tasks)
    assert sorted(_shown(broker)) == [
        ("demand", "900555", ["Demand.docx"]),
        ("document", "900417", ["Letter to the court.docx", "Exhibit list.xlsx"]),
    ]


def test_an_unreadable_record_costs_only_its_own_lines(tmp_path: Path) -> None:
    broker, _box = _seat(tmp_path, drafting=True)
    _drafting_rows(broker, [(rb.IMID, "delivered", "special_interrogatories")])
    _delivered(broker, "<first@x>", [_file("Responses.docx")])
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        with conn:
            conn.execute("UPDATE handed_deliveries SET files_json = 'not json'")
    finally:
        conn.close()
    out = _ask(broker)
    assert "filed_error" not in out and [f["document"] for f in out["filed"]] == ["special_interrogatories"]


def test_a_delivery_before_the_window_is_not_shown(tmp_path: Path) -> None:
    broker, _box = _seat(tmp_path)
    _delivered(broker, "<first@x>", [_file("Responses.docx")])
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        with conn:
            conn.execute("UPDATE handed_deliveries SET delivered_at = '2020-01-01T00:00:00.000Z'")
    finally:
        conn.close()
    assert _shown(broker) == []
