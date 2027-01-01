"""The broker's half of the redo review's fixes (2026-12-03). Synthetic values.

* A redo the firm could not be answered for is refused before anything is
  staged: ``redo_form`` sends a check-only submit, every submit check runs and
  nothing is queued, and the verb table's wrapper resolves the delivered task's
  request email with the lookup a reply binds through (``reply_binding``).
* A failed redo blocks another redo of the same chronology until SMD names it
  handled (``medchron_redo_handled``): only a failed redo of the same task may be
  named, and the mark is kept with the redo that named it.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from workspace_broker import medchron_redo, medchron_redo_reply, msgraph_lookup, verbs as verbs_mod

from test_medchron_identity import ROOT, call, verbs  # noqa: F401 - verbs is a pytest fixture, used by name
from test_medchron_redo import _delivered, _submit_redo


def _fail(v, task_id):
    conn = v._db._connect()
    conn.execute("UPDATE medchron_tasks SET state='failed' WHERE id=?", (task_id,))
    conn.commit()
    conn.close()


def _rows(v):
    conn = v._db._connect()
    try:
        return conn.execute("SELECT id FROM medchron_tasks").fetchall()
    finally:
        conn.close()


# -- the request email, checked before staging ----------------------------------------


def test_a_check_only_redo_runs_every_check_and_queues_nothing(verbs):
    v, _db, queue = verbs
    old = _delivered(v)
    rows, files = len(_rows(v)), sorted(queue.glob("*.json"))
    got = _submit_redo(v, old, check_only=True)
    assert got == {
        "ok": True,
        "accepted": False,
        "checked": True,
        "request_ref": "msg-original",
        "requested_by": "admin@example.test",
    }
    assert len(_rows(v)) == rows and sorted(queue.glob("*.json")) == files
    # The checks still run: a second redo in flight is refused, never "checked".
    first = _submit_redo(v, old)["task_id"]
    got = _submit_redo(v, old, staging=f"{old}-0002", check_only=True)
    assert got["accepted"] is False and "checked" not in got and first in got["reason"]
    assert _submit_redo(v, old, check_only="yes")["reason"].startswith("redo_refused:bad_request: ")


_SEAT_YAML = """
scope:
  inbound_allow_from:
    - admin@example.test
    - other@example.test
  admins:
    - admin@example.test
"""


def _broker(v, found, customer_path=None):
    asked: list[str] = []

    def lookup(_ops, ref):
        asked.append(ref)
        return found

    broker = SimpleNamespace(
        medchron=v, msgraph=object(), ledger=object(), audit_db_path="audit.db", customer_path=customer_path
    )
    return broker, asked, lookup


def _seat(tmp_path):
    (tmp_path / "seat").mkdir(exist_ok=True)
    path = tmp_path / "seat" / "customer.yaml"  # the verbs fixture keeps its own in tmp_path
    path.write_text(_SEAT_YAML, encoding="utf-8")
    return path


def _checked(v, old, broker):
    req = {"action": "medchron_task_submit", "envelope": {"cap_usd": 150}}
    return verbs_mod._medchron(
        broker, "medchron_task_submit", {**req, "redo": {**_redo_block(old), "check_only": True}}, 0, ROOT
    )


def test_the_check_refuses_a_redo_whose_reply_the_binding_would_refuse(verbs, monkeypatch, tmp_path):
    """The check-only submit passes only when ``reply_binding.verify`` would bind
    the reply: the request email's sender is one the seat may reply to AND the
    delivered task's requester (one rule, ``recipient_policy.reply_refusal``)."""
    v, _db, _queue = verbs
    old = _delivered(v)  # requested by admin@example.test
    seat = _seat(tmp_path)
    for sender, checked, why in (
        ("stranger@example.test", False, "scope.inbound_allow_from"),
        ("other@example.test", False, "not the person who requested the task"),
        ("admin@example.test", True, ""),
    ):
        found = {"graph_message_id": "g-1", "sender": sender, "conversation_id": "c-1"}
        broker, _asked, lookup = _broker(v, found, seat)
        monkeypatch.setattr(msgraph_lookup, "find_received", lookup)
        out = _checked(v, old, broker)
        assert bool(out.get("checked")) is checked, (sender, out)
        if not checked:
            assert out["reason"].startswith("redo_refused:no_reply: ") and why in out["reason"], out


def test_the_check_refuses_a_redo_whose_requester_is_not_on_record(tmp_path, monkeypatch):
    """The check-only answer with no ``requested_by`` (a delivered row with no
    requester) is refused: a reply would bind to no one."""
    found = {"graph_message_id": "g-1", "sender": "admin@example.test", "conversation_id": "c-1"}
    monkeypatch.setattr(msgraph_lookup, "find_received", lambda _o, _r: found)
    broker = SimpleNamespace(msgraph=object(), ledger=object(), audit_db_path="audit.db", customer_path=_seat(tmp_path))
    for missing in (None, ""):
        got = medchron_redo_reply.refusal(broker, "msg-1@example.test", missing)
        assert got is not None and "not the person who requested the task" in got
    assert medchron_redo_reply.refusal(broker, "msg-1@example.test", "admin@example.test") is None


def test_the_verb_table_refuses_a_checked_redo_whose_request_email_is_not_in_the_inbox(verbs, monkeypatch, tmp_path):
    """The check-only answer is ``checked`` only when the delivered task's
    request email resolves as a reply would bind (``reply_binding.request_email``)."""
    v, _db, _queue = verbs
    old = _delivered(v)
    req = {"action": "medchron_task_submit", "envelope": {"cap_usd": 150}}
    ok = {"graph_message_id": "g-1", "sender": "admin@example.test"}
    for found, checked in ((None, False), ({"graph_message_id": ""}, False), (ok, True)):
        broker, asked, lookup = _broker(v, found, _seat(tmp_path))
        monkeypatch.setattr(msgraph_lookup, "find_received", lookup)
        out = verbs_mod._medchron(
            broker,
            "medchron_task_submit",
            {**req, "redo": {**_redo_block(old), "check_only": True}},
            0,
            ROOT,
        )
        assert asked == ["<msg-original>"]  # the RFC id, as ``verify`` asks for it
        assert bool(out.get("checked")) is checked, out
        if not checked:
            assert out["accepted"] is False and out["reason"].startswith("redo_refused:no_reply: "), out


def _redo_block(old):
    return {
        "of": old,
        "by": "Sam SMD",
        "why": "the new form",
        "pages_before": 41,
        "old_sha256": "a" * 64,
        "staging": f"{old}-0001",
    }


def test_a_graph_id_request_ref_is_looked_up_by_its_graph_id(monkeypatch):
    seen: list[tuple[str, str]] = []
    monkeypatch.setattr(msgraph_lookup, "received_by_graph_id", lambda _o, r: seen.append(("graph", r)) or None)
    monkeypatch.setattr(msgraph_lookup, "find_received", lambda _o, r: seen.append(("rfc", r)) or None)
    broker = SimpleNamespace(msgraph=object(), ledger=object(), audit_db_path="audit.db")
    assert medchron_redo_reply.refusal(broker, "AAMkAGI2THVSAAA=", "a@example.test") is not None
    assert medchron_redo_reply.refusal(broker, "msg-1@example.test", "a@example.test") is not None
    assert seen == [("graph", "AAMkAGI2THVSAAA="), ("rfc", "<msg-1@example.test>")]
    assert medchron_redo_reply.refusal(broker, "", "a@example.test").startswith("redo_refused:no_reply: ")
    no_mail = SimpleNamespace(msgraph=None, ledger=None, audit_db_path="")
    assert "could not be looked up" in medchron_redo_reply.refusal(no_mail, "msg-1@example.test", "a@example.test")


# -- a failed redo blocks until SMD marks it handled ----------------------------------


def test_a_failed_redo_blocks_the_next_until_smd_marks_it_handled(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    first = _submit_redo(v, old)["task_id"]
    _fail(v, first)
    got = _submit_redo(v, old, staging=f"{old}-0002")
    assert got["accepted"] is False and got["reason"].startswith("redo_refused:in_flight: ") and first in got["reason"]
    # Naming it handled on a check-only submit excuses it and records nothing.
    assert _submit_redo(v, old, staging=f"{old}-0002", handled=[first], check_only=True)["checked"]
    assert medchron_redo.in_flight(v._db, old) == first
    # The queued redo that names it records the mark.
    second = _submit_redo(v, old, staging=f"{old}-0003", handled=[first])
    assert second["accepted"], second
    conn = v._db._connect()
    row = conn.execute("SELECT redo_of, handled_by, why, for_task FROM medchron_redo_handled WHERE task_id=?", (first,))
    assert tuple(row.fetchone()) == (old, "Sam SMD", "the new form", second["task_id"])
    conn.close()
    _fail(v, second["task_id"])
    assert medchron_redo.in_flight(v._db, old) == second["task_id"]  # the newer failure still blocks


def test_two_earlier_redos_one_stopped_by_smd_and_one_failed_are_both_named_handled_in_one_submit(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    stopped = _submit_redo(v, old)["task_id"]
    _fail(v, stopped)
    conn = v._db._connect()  # SMD's stop is recorded as failed with its reason (``smd_stop.reason_of``)
    conn.execute("UPDATE medchron_tasks SET reason='stopped_by_smd: by Sam SMD: held old form' WHERE id=?", (stopped,))
    conn.commit()
    conn.close()
    failed = _submit_redo(v, old, staging=f"{old}-0002", handled=[stopped])["task_id"]
    _fail(v, failed)
    got = _submit_redo(v, old, staging=f"{old}-0003", handled=[failed])
    assert got["accepted"], got  # the stopped one was marked handled by the submit that named it
    _fail(v, got["task_id"])
    named = [stopped, failed, got["task_id"]]  # one submit naming several, some already marked
    assert _submit_redo(v, old, staging=f"{old}-0004", handled=named, check_only=True)["checked"]
    last = _submit_redo(v, old, staging=f"{old}-0004", handled=named)
    assert last["accepted"], last


def test_only_a_failed_redo_of_the_same_task_may_be_named_handled(verbs):
    v, _db, _queue = verbs
    old = _delivered(v)
    got = _submit_redo(v, old, handled=["01M8TBR8000000000000000009"])  # no such task
    assert got["accepted"] is False and got["reason"].startswith("redo_refused:bad_handled: "), got
    got = _submit_redo(v, old, staging=f"{old}-0002", handled=[old])  # the delivered task itself, not a redo
    assert got["reason"].startswith("redo_refused:bad_handled: "), got
    for bad in ("x", ["../x"], [1]):
        got = _submit_redo(v, old, staging=f"{old}-0002", handled=bad)
        assert got["reason"].startswith("redo_refused:bad_request: "), got
