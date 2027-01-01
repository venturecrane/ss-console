"""An SMD review release that is a task's reply is recorded as that task's reply
(2026-11-06, ``shared.review_task``).

THE DEFECT (A&P). A drafting task's completion went out as an SMD hand release
(``hold(author="smd")``, then root's ``approve``): a plain reply outside the
broker's bound-reply claim, so the task looked unanswered and a ``jobs rewake``
would have sent the completion a second time. Each rule below has a test that
fails on origin/main.
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from shared import matter_file_review as rev
from shared import review_task
from tests.test_matter_file_reply import (  # noqa: F401 - the fixtures and helpers the lane uses
    MATTER,
    STAFF,
    lane,
)

TASK = "01JZ0000000000000000000ABC"
OTHER = "01JZ0000000000000000000XYZ"
GRAPH = "AAMkREQUESTEMAIL0001="
RFC = "<req-1@firm.example>"


@pytest.fixture(autouse=True)
def _seat(tmp_path, monkeypatch):
    monkeypatch.setenv(rev.REVIEW_DIR_ENV, str(tmp_path / "review"))
    monkeypatch.setenv(rev.DECISIONS_DIR_ENV, str(tmp_path / "decisions"))
    monkeypatch.setenv(review_task.AUDIT_DB_ENV, str(tmp_path / "audit.db"))
    monkeypatch.setenv("SMD_REQUEST_INDEX_DB_PATH", str(tmp_path / "requests.db"))
    conn = sqlite3.connect(tmp_path / "audit.db")
    conn.execute(
        "CREATE TABLE drafting_tasks (id TEXT PRIMARY KEY, state TEXT, request_ref TEXT, "
        "reply_sent_at TEXT, attempt INTEGER NOT NULL DEFAULT 1, reply_key TEXT)"
    )
    conn.execute(
        "CREATE TABLE audit_log (id INTEGER PRIMARY KEY, ts TEXT, action_type TEXT, metadata TEXT)"
    )
    conn.commit()
    conn.close()


def _task(tmp_path, task_id=TASK, state="delivered", ref=GRAPH, reply_key=None) -> None:
    conn = sqlite3.connect(tmp_path / "audit.db")
    conn.execute(
        "INSERT INTO drafting_tasks (id, state, request_ref, reply_key, reply_sent_at) VALUES (?,?,?,?,?)",
        (task_id, state, ref, reply_key, "2026-11-06T00:00:00Z" if reply_key else None),
    )
    conn.commit()
    conn.close()


def _row(**over):
    kw = dict(
        message_id=GRAPH,
        to=STAFF,
        text="The brief is filed in the matter.",
        html="",
        batches=[],
        matter_id=MATTER,
        session_id="smd-hand",
    )
    kw.update(over)
    return rev.hold(**kw)


# -- rule 1: an approve says which task the reply answers ----------------------


def test_an_smd_reply_approved_without_saying_which_task_is_refused(tmp_path) -> None:
    """FALSIFIER: on origin/main this approve succeeds, and the hand reply goes
    out unrecorded (the 2026-11-06 route)."""
    row = _row(author=rev.AUTHOR_SMD)
    with pytest.raises(rev.ReviewError, match="--job"):
        rev.decide(row["id"], "approve", row["digest"])
    assert not (tmp_path / "decisions").exists() or not list((tmp_path / "decisions").iterdir())


def test_an_unmarked_approve_in_a_thread_with_an_unreplied_task_is_refused(tmp_path) -> None:
    """FALSIFIER: on origin/main the Operator's row is approved here too."""
    _task(tmp_path)
    row = _row()
    with pytest.raises(rev.ReviewError, match=f"drafting_task:{TASK} \\(delivered\\)"):
        rev.decide(row["id"], "approve", row["digest"])


def test_a_task_in_the_thread_is_found_through_the_request_index(tmp_path) -> None:
    """The task's request_ref is the request's RFC id; the held reply answers a
    later email in the same thread (the index joins them)."""
    _task(tmp_path, ref=RFC)
    later = "AAMkLATEREMAIL0002="
    _index(tmp_path, [(GRAPH, RFC, "CONV-1"), (later, "<later@firm.example>", "CONV-1")])
    assert review_task.unreplied_tasks(later) == [
        {"kind": "drafting_task", "task_id": TASK, "state": "delivered"}
    ]
    assert review_task.unreplied_tasks("AAMkELSEWHERE0003=") == []


def _index(tmp_path, rows) -> None:
    conn = sqlite3.connect(tmp_path / "requests.db")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS requests (vendor_message_id TEXT PRIMARY KEY, internet_message_id TEXT, "
        "received_at REAL NOT NULL, sender TEXT, subject TEXT, reply_opening TEXT, opening_at REAL, "
        "thread_ref TEXT, request_opening TEXT, request_text TEXT, reply_text TEXT)"
    )
    for vid, imid, thread in rows:
        conn.execute(
            "INSERT OR REPLACE INTO requests (vendor_message_id, internet_message_id, received_at, thread_ref) "
            "VALUES (?,?,?,?)",
            (vid, imid, 1.0, thread),
        )
    conn.commit()
    conn.close()


def test_a_task_bound_to_the_email_is_found_through_its_binding_row(tmp_path) -> None:
    """The task's completion turn bound a reply to this email and never sent it."""
    _task(tmp_path, ref=RFC)
    conn = sqlite3.connect(tmp_path / "audit.db")
    conn.execute(
        "INSERT INTO audit_log (ts, action_type, metadata) VALUES ('t', 'REPLY_BINDING', ?)",
        (json.dumps({"outcome": "bound", "task_id": TASK, "graph_message_id": GRAPH}),),
    )
    conn.commit()
    conn.close()
    assert [j["task_id"] for j in review_task.unreplied_tasks(GRAPH)] == [TASK]


def test_a_task_whose_reply_is_recorded_owes_nothing(tmp_path) -> None:
    _task(tmp_path, reply_key="1:delivered")
    assert review_task.unreplied_tasks(GRAPH) == []
    # A resumed task's older held reply does not answer its new ending.
    _task(tmp_path, task_id=OTHER, reply_key="0:held")
    assert [j["task_id"] for j in review_task.unreplied_tasks(GRAPH)] == [OTHER]


def test_an_unreadable_ledger_is_never_no_task(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv(review_task.AUDIT_DB_ENV, str(tmp_path / "missing.db"))
    row = _row()
    with pytest.raises(rev.ReviewError, match="audit db"):
        rev.decide(row["id"], "approve", row["digest"])


def test_approve_with_task_records_it_on_the_row_and_its_digest(tmp_path) -> None:
    _task(tmp_path)
    row = _row(author=rev.AUTHOR_SMD)
    task = review_task.resolve_task(TASK)
    assert task == {"kind": "drafting_task", "task_id": TASK}
    path = rev.decide(row["id"], "approve", row["digest"], task=task)
    (held,) = rev.rows()
    # Held as the seat stores its names, and read as the program knows them.
    assert held["job"] == {"kind": "drafting_task", "task_id": TASK} and rev.row_task(held) == task
    assert held["digest"] == rev.digest(held) != row["digest"]
    assert path.name == f"{row['id']}.{held['digest']}.approve"
    # The task is digested: a row edited to name another task matches no decision.
    assert (
        rev.digest({**held, "job": {"kind": "drafting_task", "task_id": OTHER}}) != held["digest"]
    )


def test_approve_with_no_task_is_the_explicit_answer(tmp_path) -> None:
    _task(tmp_path)
    row = _row(author=rev.AUTHOR_SMD)
    rev.decide(row["id"], "approve", row["digest"], no_task=True)
    (held,) = rev.rows()
    assert held["job"] == rev.TASK_NONE and held["digest"] == row["digest"]
    assert rev.row_task(held) is None


def test_task_and_no_task_together_and_a_split_reply_are_refused(tmp_path) -> None:
    _task(tmp_path)
    row = _row(author=rev.AUTHOR_SMD)
    task = {"kind": "drafting_task", "task_id": TASK}
    with pytest.raises(rev.ReviewError, match="two different"):
        rev.decide(row["id"], "approve", row["digest"], task=task, no_task=True)
    split = _row(
        author=rev.AUTHOR_SMD,
        batches=[[{"name": "a", "sha256": "a" * 64, "handle": "b" * 32}]] * 2,
    )
    with pytest.raises(rev.ReviewError, match="several parts"):
        rev.decide(split["id"], "approve", split["digest"], task=task)


def test_a_row_held_with_its_task_needs_no_flag(tmp_path) -> None:
    _task(tmp_path)
    task = {"kind": "drafting_task", "task_id": TASK}
    row = _row(author=rev.AUTHOR_SMD, task=task)
    assert rev.decide(row["id"], "approve", row["digest"]).exists()
    with pytest.raises(rev.ReviewError, match="already held"):
        other = _row(author=rev.AUTHOR_SMD, task=task)
        rev.decide(other["id"], "approve", other["digest"], no_task=True)


def test_resolve_task_refuses_an_unknown_or_malformed_id(tmp_path) -> None:
    with pytest.raises(rev.ReviewError, match="no ledger"):
        review_task.resolve_task(OTHER)
    with pytest.raises(rev.ReviewError, match="task id"):
        review_task.resolve_task("drafting_task:nope")
    _task(tmp_path)
    assert review_task.resolve_task(f"drafting_task:{TASK}")["task_id"] == TASK


def test_the_cli_approve_takes_task_and_no_task(tmp_path, monkeypatch, capsys) -> None:
    _task(tmp_path)
    monkeypatch.setattr(rev.os, "geteuid", lambda: 0)
    monkeypatch.setattr(rev.os, "chown", lambda *a: None)
    row = _row(author=rev.AUTHOR_SMD)
    assert rev.main(["approve", row["id"], row["digest"]]) == 2
    assert "--job" in capsys.readouterr().err
    assert rev.main(["approve", row["id"], row["digest"], "--job", TASK]) == 0
    assert rev.row_task(rev.rows()[0]) == {"kind": "drafting_task", "task_id": TASK}


# -- the release carries the task to the broker --------------------------------


def test_the_release_of_a_task_reply_names_the_task_to_the_broker(lane, monkeypatch) -> None:  # noqa: F811 - the lane fixture, imported
    """FALSIFIER: on origin/main the release is a plain reply and the broker is
    never told which task it answers, so it records nothing."""
    mod, _d1, sent, _spool, _b = lane
    task = {"kind": "drafting_task", "task_id": TASK}
    held = _row(author=rev.AUTHOR_SMD, task=task)
    assert held["job"] == {"kind": "drafting_task", "task_id": TASK}  # as the seat stores its names
    plain = _row(message_id="AAMkPLAIN0000000004=")
    monkeypatch.setattr(rev, "decision", lambda r, **k: "approve")
    mod._review_once()
    by_id = {s["message_id"]: s for s in sent}
    assert by_id[GRAPH]["for_task"] == task
    assert "for_task" not in by_id[plain["message_id"]]
