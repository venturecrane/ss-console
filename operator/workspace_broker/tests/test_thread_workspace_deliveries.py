"""``thread_recent`` shows what the firm's workspace saved for the requests of the turn's thread (2026-12-31).

An attorney asked, in the thread of a set of documents the workspace had delivered, for the memo that goes with them.
The turn was shown no delivery at all, so it could not tell what had been made. Every value here is invented.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from workspace_broker import delivered_record, handed, handed_return, smd_owed
from workspace_broker.tests import test_reply_binding as rb
from workspace_broker.tests.test_thread_recent import _ask, _drafting_rows, _seat, _to

COLLEAGUE = "paralegal@firm.example"
CHRON = {"covered": {"covered": ["D-1"], "uncovered": [], "pulled": 1}, "read": [{"file_id": "D-1", "pages": [1, 2]}]}
WORDS = "The two responses are saved in the Discovery folder on the matter."


@pytest.fixture(autouse=True)
def handing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(handed, "switched_on", lambda: frozenset({"request"}))


def _email(box, ref: str, sender: str = rb.ADMIN, to: tuple[str, ...] = (), cc: tuple[str, ...] = ()) -> None:
    """One more email in the turn's conversation, beside the one the turn answers (from ``rb.ADMIN``)."""
    box.received = [*(box.received or [box.message]), {
        "conversationId": "CONV-1", "internetMessageId": ref, "receivedDateTime": "2026-12-30T10:00:00Z",
        "from": _to(sender)[0], "toRecipients": _to(*to), "ccRecipients": _to(*cc)}]  # fmt: skip


def _file(name: str, **more: str) -> dict:
    return {"file_id": f"id-{name}", "name": name, "bytes": 10, "sha256": "a" * 64, **more}


def _delivered(
    broker, ref: str, files: list[dict], *, klass: str = "discovery_response", chron: object = None, **env: object
) -> str:
    """One request handed to the workspace and delivered through the seat's own record of both."""
    db = broker.audit_db_path
    envelope = {"work_kind": "drafting", "matter": {"id": rb.MATTER, "number": "900417"}, **env}
    assert smd_owed.record(db, None, handed.KIND_JOB_REQUEST, ref, "asked", page=False, document_class=klass,
                           matter_number="900417", envelope=envelope)  # fmt: skip
    conn = sqlite3.connect(db)
    try:
        with conn:  # the row knows its conversation: another person's request in it must not show by it
            conn.execute("UPDATE smd_owed SET conversation_id = 'CONV-1' WHERE request_ref = ?", (ref,))
        (owed,) = conn.execute("SELECT id FROM smd_owed WHERE request_ref = ?", (ref,)).fetchone()
    finally:
        conn.close()
    form = "new_document" if files else "answer"
    assert handed_return.deliver(db, None, owed, form, files, [], chron, message=WORDS)["delivered"] is True
    return owed


def _shown(broker) -> list[tuple[str, str, list[str]]]:
    return [(f["document"], f["matter"], f["files"]) for f in _ask(broker)["filed"]]


def test_a_delivery_in_the_thread_reaches_the_turn_by_kind_matter_and_names_only(tmp_path: Path) -> None:
    """FALSIFIER: ``filed`` read the seat's own tables alone, and this was []."""
    broker, _box = _seat(tmp_path)
    _delivered(broker, rb.IMID, [_file("Responses to RFAs.docx"), _file("Responses to RFPs.docx")])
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
    broker, box = _seat(tmp_path, drafting=True)
    _drafting_rows(broker, [(rb.IMID, "delivered", "special_interrogatories")])
    _email(box, "<first@x>")
    _email(box, "<second@x>")
    _delivered(broker, "<first@x>", [_file("Responses.docx")])
    _delivered(broker, "<second@x>", [_file("Memo.docx")], klass="memo")
    assert sorted(_shown(broker)) == [
        ("discovery_response", "900417", ["Responses.docx"]),
        ("memo", "900417", ["Memo.docx"]),
        ("special_interrogatories", "900417", [f"Rogs delivered {rb.IMID}.docx"]),
    ]


def test_another_threads_delivery_and_one_that_saved_nothing_are_not_shown(tmp_path: Path) -> None:
    broker, box = _seat(tmp_path)
    assert _shown(broker) == []
    _delivered(broker, "<elsewhere@x>", [_file("Other.docx")])
    _email(box, "<question@x>")
    _delivered(broker, "<question@x>", [])
    assert _shown(broker) == []


@pytest.mark.parametrize("seats_own", [False, True])
@pytest.mark.parametrize(("turns", "sees"), [(rb.ADMIN, "His.docx"), (COLLEAGUE, "Hers.docx")])
def test_another_persons_request_in_the_conversation_is_not_shown(
    tmp_path: Path, turns: str, sees: str, seats_own: bool
) -> None:
    """FALSIFIER (review, 2026-12-31): a colleague asked the Operator alone in this conversation, and this sender's
    turn was given the colleague's paper, matter and file name. Each of the two sees their own, held to the rule
    ``sent`` keeps, for the seat's own deliveries as for the workspace's."""
    broker, box = _seat(tmp_path, drafting=True)
    box.message["from"] = _to(turns)[0]
    for ref, sender, name in (("<his@x>", rb.ADMIN, "His.docx"), ("<hers@x>", COLLEAGUE, "Hers.docx")):
        _email(box, ref, sender=sender, to=("operator@firm.example",))
        if seats_own:
            _drafting_rows(broker, [(ref, "delivered", name)])
        else:
            _delivered(broker, ref, [_file(name)], klass=name)
    assert [s[0] for s in _shown(broker)] == [sees]


@pytest.mark.parametrize("on", ["to", "cc"])
def test_a_request_the_sender_was_on_is_shown(tmp_path: Path, on: str) -> None:
    broker, box = _seat(tmp_path)
    _email(box, "<hers@x>", sender=COLLEAGUE, **{on: (rb.ADMIN.upper(),)})
    _delivered(broker, "<hers@x>", [_file("Shared.docx")])
    assert [s[2] for s in _shown(broker)] == [["Shared.docx"]]


def test_a_person_the_thread_was_only_forwarded_to_sees_nothing_earlier(tmp_path: Path) -> None:
    broker, box = _seat(tmp_path)
    box.message["from"] = _to("partner@firm.example")[0]
    for ref, sender in (("<one@x>", rb.ADMIN), ("<two@x>", COLLEAGUE)):
        _email(box, ref, sender=sender, to=("operator@firm.example",))
        _delivered(broker, ref, [_file(f"{sender}.docx")])
    assert _shown(broker) == []


def test_a_delivery_of_many_files_names_ten_and_counts_the_rest(tmp_path: Path) -> None:
    broker, box = _seat(tmp_path)
    _delivered(broker, rb.IMID, [_file(f"Exhibit {n}.pdf") for n in range(500)])
    [(_what, _matter, files)] = _shown(broker)
    assert files == [*(f"Exhibit {n}.pdf" for n in range(10)), "and 490 more"]
    assert delivered_record.names_of([_file(str(n)) for n in range(10)]) == [str(n) for n in range(10)]


def test_a_workspace_chronology_is_listed_once(tmp_path: Path) -> None:
    """FALSIFIER: its page debit, a delivered chronology row with no files, was listed as a second delivery."""
    broker, _box = _seat(tmp_path)
    _delivered(broker, rb.IMID, [_file("Chronology.docx")], klass="", chron=CHRON, work_kind="medchron")
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        [(count,)] = conn.execute("SELECT count(*) FROM medchron_tasks WHERE state = 'delivered'")
    finally:
        conn.close()
    assert count == 1  # the debit is there; the list does not repeat it
    assert _shown(broker) == [("medical chronology", "900417", ["Chronology.docx"])]


@pytest.mark.parametrize(
    ("report", "said"),
    [({}, "litigation status list"), ({"report": "deadlines"}, "deadlines report"),
     ({"report": "discovery12"}, "discovery breakdown")],
)  # fmt: skip
def test_a_litigation_report_is_called_what_its_record_says(tmp_path: Path, report: dict, said: str) -> None:
    broker, _box = _seat(tmp_path)
    task = {"id": "T1", "work_kind": "litigation", "matter_id": "m-1", "envelope": report}
    _delivered(broker, rb.IMID, [_file("Report.xlsx", task="T1")], klass="", tasks=[task])
    assert [s[0] for s in _shown(broker)] == [said]


def test_a_row_with_no_tasks_or_an_unreadable_one_costs_nothing_else(tmp_path: Path) -> None:
    """FALSIFIER: an empty task list raised past the reader and the whole section, the seat's own rows too, was lost."""
    broker, box = _seat(tmp_path, drafting=True)
    _drafting_rows(broker, [(rb.IMID, "delivered", "special_interrogatories")])
    for ref in ("<empty@x>", "<broken@x>", "<good@x>"):
        _email(box, ref)
    _delivered(broker, "<empty@x>", [_file("No tasks.docx")], klass="memo")
    _delivered(broker, "<broken@x>", [_file("Broken.docx")])
    _delivered(broker, "<good@x>", [_file("Good.docx")])
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        with conn:
            conn.execute(
                "UPDATE smd_owed SET envelope_json = json_set(envelope_json, '$.tasks', json('[]')) "
                "WHERE request_ref = '<empty@x>'"
            )
            conn.execute(
                "UPDATE handed_deliveries SET files_json = 'not json' WHERE owed_id = "
                "(SELECT id FROM smd_owed WHERE request_ref = '<broken@x>')"
            )
    finally:
        conn.close()
    assert sorted(s[0] for s in _shown(broker)) == ["discovery_response", "memo", "special_interrogatories"]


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
    _delivered(broker, rb.IMID, files, klass="", tasks=tasks)
    assert sorted(_shown(broker)) == [
        ("demand", "900555", ["Demand.docx"]),
        ("document", "900417", ["Letter to the court.docx", "Exhibit list.xlsx"]),
    ]


def test_a_delivery_before_the_window_is_not_shown(tmp_path: Path) -> None:
    broker, _box = _seat(tmp_path)
    _delivered(broker, rb.IMID, [_file("Responses.docx")])
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        with conn:
            conn.execute("UPDATE handed_deliveries SET delivered_at = '2020-01-01T00:00:00.000Z'")
    finally:
        conn.close()
    assert _shown(broker) == []
