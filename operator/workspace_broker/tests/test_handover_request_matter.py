"""A firm task request handed to the workspace knows its matter's delivered documents, keeps the revision its kind
found, and takes a second email on the same work onto its open row (handover_return ``_delivered_files``,
task_intake ``Handed.found`` and ``attach``). Every value is invented.
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from workspace_broker import handover, handover_return, handover_settle, task_intake, work_kinds
from workspace_broker.tests.test_reply_binding import ledger_at

MATTER = "0d0d0d0d-2222-4333-8444-555555555555"
OTHER = "0e0e0e0e-2222-4333-8444-555555555555"
GATEWAY = 4242
PRIOR = "01JABCDEFGHJKMNPQRSTVWXYZ0"


#: Each email's thread as the mailbox would say it (every other email: the one thread "conv-1").
THREADS: dict[str, str] = {}


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({handover.REQUEST}))
    THREADS.clear()
    monkeypatch.setattr(task_intake, "_threads", lambda _b: lambda ref: frozenset({THREADS.get(ref, "conv-1")}))
    return ledger_at(tmp_path)


def _ask(db: str, ref: str, *, matter: str = MATTER, klass: str = "memo", found: dict | None = None) -> dict:
    """A gateway's drafting submit whose kind of work passed every check (it reached its write)."""
    envelope = {
        "request_ref": ref,
        "requested_by": "paralegal@firm.example",
        "request_text": f"Invented words of {ref}.",
        "matter": {"id": matter, "number": "2026-0099"},
        "document_class": klass,
    }

    def lane(_b, _act, _req, _pid, _uid):
        task_intake.at_create(None, found)
        return {"ok": True, "accepted": True, "job_id": "JOB-INVENTED"}

    broker = type("B", (), {"audit_db_path": db, "gateway_pid": GATEWAY})()
    return task_intake.straight_to_workspace(lane)(
        broker, "drafting_task_submit", {"envelope": envelope}, GATEWAY, 1000
    )


def _rows(db: str) -> list[dict]:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM smd_owed ORDER BY created_at")]
    finally:
        conn.close()


def _owed(db: str, ref: str) -> str:
    return next(r["id"] for r in _rows(db) if r["request_ref"] == ref)


def _file(fid: str, sha: str) -> list[dict]:
    return [{"file_id": fid, "name": "Invented Memo.docx", "bytes": 700, "sha256": sha}]


def test_a_second_revision_of_a_document_a_hand_over_delivered_finds_its_handed_file(db) -> None:
    """FALSIFIER: read only the stopped task's files (revise_of/job_id) and every request row's ``delivered`` is
    empty, so a revision's new version fails the filing check (file_not_handed_over)."""
    assert _ask(db, "<req-A1@firm.example>")["handed_to_workspace"] is True
    first = _owed(db, "<req-A1@firm.example>")
    assert handover_return.read_row(db, first)["delivered"] == []
    handover_return.deliver(db, None, first, "new_document", _file("F-1", "a" * 64), [])

    _ask(db, "<req-A2@firm.example>")
    second = _owed(db, "<req-A2@firm.example>")
    (handed,) = handover_return.read_row(db, second)["delivered"]
    assert handed["file_id"] == "F-1" and handed["sha256"] == "a" * 64
    handover_return.deliver(db, None, second, "revision", _file("F-1", "b" * 64), [])

    _ask(db, "<req-A3@firm.example>")
    third = _owed(db, "<req-A3@firm.example>")
    (handed,) = handover_return.read_row(db, third)["delivered"]
    assert handed["file_id"] == "F-1" and handed["sha256"] == "b" * 64  # the newest version stands for it


def test_another_matters_or_classs_delivery_is_never_handed(db) -> None:
    _ask(db, "<req-B1@firm.example>", matter=OTHER)
    handover_return.deliver(db, None, _owed(db, "<req-B1@firm.example>"), "new_document", _file("F-7", "c" * 64), [])
    _ask(db, "<req-B2@firm.example>", klass="mediation_brief")
    handover_return.deliver(db, None, _owed(db, "<req-B2@firm.example>"), "new_document", _file("F-8", "d" * 64), [])
    _ask(db, "<req-B3@firm.example>")
    assert handover_return.read_row(db, _owed(db, "<req-B3@firm.example>"))["delivered"] == []


def test_the_revision_its_work_kind_found_is_kept_on_the_row(db) -> None:
    _ask(db, "<req-C1@firm.example>", found={"revise_of": PRIOR, "folder_id": "never-kept"})
    (row,) = _rows(db)
    kept = json.loads(row["envelope_json"])
    assert kept["revise_of"] == PRIOR and "folder_id" not in kept


def test_a_second_email_on_the_same_work_joins_the_open_row(db) -> None:
    """FALSIFIER: drop ``attach`` from ``hand`` and the second email opens a second row: two tasks on one
    request, two replies."""
    _ask(db, "<req-D1@firm.example>")
    assert _ask(db, "<req-D2@firm.example>")["handed_to_workspace"] is True
    (row,) = _rows(db)
    also = json.loads(row["envelope_json"])[task_intake.ALSO]
    assert [a["request_ref"] for a in also] == ["<req-D2@firm.example>"]
    assert also[0]["request_text"] == "Invented words of <req-D2@firm.example>."
    _ask(db, "<req-D2@firm.example>")  # the same email again changes nothing
    (row,) = _rows(db)
    assert len(json.loads(row["envelope_json"])[task_intake.ALSO]) == 1


def _supports(db: str, owed_id: str) -> list[str]:
    return handover_settle.row_answer(None, handover_return.read_row(db, owed_id))["supports"]


def test_a_row_with_a_second_email_offers_no_papers_and_one_without_does(db) -> None:
    """The reply goes to the first asker alone, and the second email may be another person's. FALSIFIER: ignore the
    row's added emails and the paper the second person asked for goes to the first."""
    _ask(db, "<req-R1@firm.example>")
    _ask(db, "<req-R2@firm.example>")
    _ask(db, "<req-R3@firm.example>", klass="mediation_brief")
    merged, alone = (_supports(db, _owed(db, ref)) for ref in ("<req-R1@firm.example>", "<req-R3@firm.example>"))
    assert "attach" in alone and merged == [s for s in alone if s != "attach"]


def _ask_papers(db: str, ref: str, who: str, words: str) -> dict:
    """A gateway's records submit, in the records tool's own spelling, whose kind of work passed every check."""
    envelope = {"internet_message_id": ref, "requester": who, "request_text": words, "matter_id": MATTER}

    def lane(_b, _act, _req, _pid, _uid):
        task_intake.at_create(None, None)
        return {"ok": True, "accepted": True, "job_id": "JOB-INVENTED"}

    broker = type("B", (), {"audit_db_path": db, "gateway_pid": GATEWAY})()
    return task_intake.straight_to_workspace(lane)(broker, "records_task_submit", {"envelope": envelope}, GATEWAY, 1000)


def test_two_people_asking_for_papers_in_one_thread_each_get_their_own_row(db) -> None:
    """The reply goes to the person who asked alone. FALSIFIER: merge as drafting does and the first asker is sent
    the second's paper, and the second nothing."""
    a, b = "<req-P1@firm.example>", "<req-P2@firm.example>"
    assert _ask_papers(db, a, "first@firm.example", "The police report, please.")["handed_to_workspace"] is True
    assert _ask_papers(db, b, "second@firm.example", "And the intake sheet for me.")["handed_to_workspace"] is True
    assert _ask_papers(db, b, "second@firm.example", "And the intake sheet for me.")["handed_to_workspace"] is True
    rows = _rows(db)
    assert [r["request_ref"] for r in rows] == [a, b]  # and the same email a second time opened no third
    kept = [json.loads(r["envelope_json"]) for r in rows]
    assert [k["request_text"] for k in kept] == ["The police report, please.", "And the intake sheet for me."]
    assert not any(task_intake.ALSO in k for k in kept)
    assert all("attach" in _supports(db, r["id"]) for r in rows)


def test_each_email_is_its_own_request_by_the_work_kinds_declared_property_not_its_name(db, monkeypatch) -> None:
    assert "drafting" not in work_kinds.REPLY_TO_ASKER_ONLY_KINDS and "records" in work_kinds.REPLY_TO_ASKER_ONLY_KINDS
    monkeypatch.setattr(work_kinds, "REPLY_TO_ASKER_ONLY_KINDS", ("drafting",))
    _ask(db, "<req-Q1@firm.example>")
    _ask(db, "<req-Q2@firm.example>")
    assert len(_rows(db)) == 2


def test_a_different_class_or_matter_or_a_closed_row_opens_its_own(db) -> None:
    _ask(db, "<req-E1@firm.example>")
    _ask(db, "<req-E2@firm.example>", klass="mediation_brief")
    _ask(db, "<req-E3@firm.example>", matter=OTHER)
    assert len(_rows(db)) == 3
    handover_return.deliver(db, None, _owed(db, "<req-E1@firm.example>"), "new_document", _file("F-2", "e" * 64), [])
    _ask(db, "<req-E4@firm.example>")
    assert len(_rows(db)) == 4  # the first row is closed: a later email is a new request


def test_an_email_after_the_row_is_claimed_opens_its_own(db) -> None:
    """FALSIFIER: attach to a claimed row and the email is added after the work read the row: never read, never
    answered."""
    _ask(db, "<req-G1@firm.example>")
    handover_return.read_row(db, _owed(db, "<req-G1@firm.example>"))  # the workspace's claim: the work has begun
    _ask(db, "<req-G2@firm.example>")
    rows = _rows(db)
    assert len(rows) == 2 and task_intake.ALSO not in json.loads(rows[0]["envelope_json"])


def test_an_email_in_another_thread_opens_its_own(db) -> None:
    THREADS["<req-H2@firm.example>"] = "conv-2"
    _ask(db, "<req-H1@firm.example>")
    _ask(db, "<req-H2@firm.example>")
    assert len(_rows(db)) == 2


def test_without_the_mailbox_to_compare_threads_each_email_opens_its_own(db, monkeypatch) -> None:
    monkeypatch.setattr(task_intake, "_threads", lambda _b: None)
    _ask(db, "<req-J1@firm.example>")
    _ask(db, "<req-J2@firm.example>")
    assert len(_rows(db)) == 2


def test_the_matter_id_the_work_kinds_check_took_is_kept_when_the_turn_gave_only_a_number(db) -> None:
    """FALSIFIER: keep only the turn's envelope and a request whose kind of work resolved the matter reaches the
    workspace as having no matter id: nothing pulled, nothing prepared."""
    envelope = {"request_ref": "<req-K1@firm.example>", "matter_id": "2026-0099", "request_text": "Invented."}

    def lane(_b, _act, _req, _pid, _uid):
        task_intake.at_create(None, {"matter_id": MATTER})
        return {"ok": True}

    broker = type("B", (), {"audit_db_path": db, "gateway_pid": GATEWAY})()
    task_intake.straight_to_workspace(lane)(broker, "medchron_task_submit", {"envelope": envelope}, GATEWAY, 1000)
    (row,) = _rows(db)
    assert json.loads(row["envelope_json"])["matter"] == {"id": MATTER, "number": "2026-0099"}
    assert handover_return.read_row(db, row["id"])["matter_id"] == MATTER


def test_a_matter_id_of_no_known_shape_is_never_kept(db) -> None:
    _ask(db, "<req-L1@firm.example>", found={"matter_id": "../../etc"})
    (row,) = _rows(db)
    assert json.loads(row["envelope_json"])["matter"]["id"] == MATTER  # the turn's own id stands


def test_one_email_asking_for_two_documents_lives_in_one_row(db) -> None:
    """FALSIFIER: check for the same email only among rows of the submit's own class and the second email's letter
    (another class) opens row B beside row A, which already holds that email: both agents read it, and the work is
    drafted twice (2026-12-15)."""
    _ask(db, "<req-K1@firm.example>")  # row A: a memo
    assert _ask(db, "<req-K2@firm.example>")["handed_to_workspace"] is True  # K2's memo joins row A
    assert _ask(db, "<req-K2@firm.example>", klass="mediation_brief")["handed_to_workspace"] is True
    (row,) = _rows(db)
    assert [a["request_ref"] for a in json.loads(row["envelope_json"])[task_intake.ALSO]] == ["<req-K2@firm.example>"]


def test_an_emails_second_submit_on_its_own_row_opens_no_other(db, monkeypatch) -> None:
    """The variation: the email opened its own row (its first submit), the row is since claimed, and its second
    submit is of another class, in another kind's words, with no mailbox to compare threads."""
    _ask(db, "<req-L1@firm.example>")
    handover_return.read_row(db, _owed(db, "<req-L1@firm.example>"))
    monkeypatch.setattr(task_intake, "_threads", lambda _b: None)
    assert _ask(db, "<req-L1@firm.example>", klass="mediation_brief", matter=OTHER)["handed_to_workspace"] is True
    assert len(_rows(db)) == 1
    _ask(db, "<req-L2@firm.example>", klass="mediation_brief")  # another email still opens its own
    assert len(_rows(db)) == 2


# -- a drafting request naming none of the listed documents (2026-12-23) ------------------------------------------


@pytest.fixture
def filed_brief(monkeypatch):
    """A mediation brief a seat task filed on MATTER (the drafting ledger's delivered rows and their read-back)."""
    from workspace_broker.drafting_ledger import DraftingLedger

    brief = {"role": "draft", "file_id": "F-SEAT", "name": "Invented Brief.docx", "size": 900, "sha256": "f" * 64}
    tasks = {("mediation_brief", MATTER): [{"id": PRIOR, "created_at": "2026-12-01T00:00:00.000Z"}]}
    monkeypatch.setattr(
        DraftingLedger,
        "delivered_on_matter",
        lambda _s, m, c, limit=10: [r for (k, mm), rs in tasks.items() if mm == m and c in (None, k) for r in rs],
    )
    monkeypatch.setattr(DraftingLedger, "proven_files", lambda _s, j: [brief] if j == PRIOR else None)
    return brief


def test_a_class_less_revise_lays_out_the_matters_earlier_filed_drafts(db, filed_brief) -> None:
    """A reply asking for changes to "what you sent" that names no listed document: the row carries no class, and is
    shown every draft filed on the matter, a seat task's and an earlier handed request's of another class, as a classed
    revision is shown its class's. FALSIFIER: keep the class filter and it is shown only earlier class-less
    handed requests (none), so the lead starts with nothing to revise."""
    _ask(db, "<req-G1@firm.example>", klass="memo")
    handover_return.deliver(db, None, _owed(db, "<req-G1@firm.example>"), "new_document", _file("F-MEMO", "1" * 64), [])
    _ask(db, "<req-G2@firm.example>", klass="")
    row = handover_return.read_row(db, _owed(db, "<req-G2@firm.example>"))
    assert row["document_class"] == ""
    assert sorted(f["file_id"] for f in row["delivered"]) == ["F-MEMO", "F-SEAT"]
    (seat,) = [f for f in row["delivered"] if f["file_id"] == "F-SEAT"]
    assert seat["prior_job_id"] == PRIOR


def test_a_classed_request_is_still_shown_only_its_class(db, filed_brief) -> None:
    """The control: a memo request is never shown the matter's filed brief."""
    _ask(db, "<req-H1@firm.example>", klass="memo")
    assert handover_return.read_row(db, _owed(db, "<req-H1@firm.example>"))["delivered"] == []


def test_a_class_in_other_words_is_kept_as_no_class(db) -> None:
    """The row never carries a stand-in: a class outside the listed documents is "" (a library kind otherwise)."""
    _ask(db, "<req-I1@firm.example>", klass="motion_in_limine")
    (row,) = _rows(db)
    assert row["document_class"] == ""


def test_the_ledger_reads_every_class_delivered_on_a_matter_only_when_asked_for_none(tmp_path) -> None:
    """``delivered_on_matter`` with no class (a class-less request): every class's delivered rows on the matter, newest
    first; a class: that class's only, as before. FALSIFIER: keep ``document_class=?`` and None matches nothing."""
    import sqlite3

    from workspace_broker.drafting_ledger import DraftingLedger

    ledger = DraftingLedger(str(tmp_path / "b.db"), "")
    conn = ledger._connect()
    for jid, klass, matter, state, at in [
        ("J1", "memo", "M-1", "delivered", "2026-12-01"),
        ("J2", "mediation_brief", "M-1", "delivered", "2026-12-02"),
        ("J3", "memo", "M-2", "delivered", "2026-12-03"),
        ("J4", "memo", "M-1", "failed", "2026-12-04"),
    ]:
        conn.execute(
            "INSERT INTO drafting_tasks (id, created_at, updated_at, state, matter_id, matter_number, file_to_matter_id,"
            " document_class, requester, request_ref, envelope_digest) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (jid, at, at, state, matter, "900301", matter, klass, "a@firm.example", f"<{jid}@firm.example>", jid),
        )
    conn.commit()
    conn.close()
    assert isinstance(conn, sqlite3.Connection)
    assert [r["id"] for r in ledger.delivered_on_matter("M-1", None)] == ["J2", "J1"]
    assert [r["id"] for r in ledger.delivered_on_matter("M-1", "memo")] == ["J1"]
    assert ledger.delivered_on_matter("M-1", "") == []


def test_a_class_less_request_is_shown_at_most_the_ten_newest_earlier_drafts(db, filed_brief) -> None:
    """Review 1 of #4846: every class's drafts on a busy matter has no end; a class-less row is shown ten, the
    newest files of handed requests first. FALSIFIER: drop the cap and this row lists all twelve."""
    for n in range(11):
        ref = f"<req-K{n}@firm.example>"
        _ask(db, ref, klass="memo")
        handover_return.deliver(db, None, _owed(db, ref), "new_document", _file(f"F-K{n:02d}", f"{n:x}" * 64), [])
    _ask(db, "<req-K-last@firm.example>", klass="")
    shown = [f["file_id"] for f in handover_return.read_row(db, _owed(db, "<req-K-last@firm.example>"))["delivered"]]
    assert len(shown) == 10 and "F-K00" not in shown and "F-SEAT" not in shown and "F-K10" in shown
