"""An operations request stays SMD's decision until decided (ops_owed.py, 2026-12-12).

The shapes come from two real asks on one seat, rebuilt with invented values:
an ask answered nine minutes later by a note SMD sent in reply to the very email
that asked, and an ask that was a follow-up email in the thread of a chronology
job delivered two days later (the job recorded the earlier email by its RFC
Message-ID, the ask the later email by its Graph id). One got a false "nobody at
SMD answered" letter; the other had to be closed by hand to stop it. The tests
are on variations of those shapes, not on their values. All values are synthetic.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import note_ledger, ops_owed, smd_owed
from workspace_broker.audit_ledger import LedgerWriter
from workspace_broker.establishment import RULE_TTL_SECONDS, EstablishmentStore
from workspace_broker.medchron_ledger import CREATE_SQL as MEDCHRON_SQL
from workspace_broker.note_ledger import CREATE_SQL as NOTE_SQL
from workspace_broker.server import Broker

AGENT_UID = 1000
REQUESTER = "associate@firm.example"
SMD = "desk@smd.example"
ASK_GRAPH_ID = "AAMkADQ0ZmI1ZTRhLTEyMzQtTEST-follow-up-ask=="
OTHER_GRAPH_ID = "AAMkADQ0ZmI1ZTRhLTEyMzQtTEST-unrelated-mail=="
EARLIER_RFC = "CA+earlier.request.7781@mail.firm.example"
THREAD = "AAQkADQ0-thread-of-the-job"
OTHER_THREAD = "AAQkADQ0-some-other-thread"
BOTH = {ASK_GRAPH_ID: frozenset({THREAD}), f"<{EARLIER_RFC}>": frozenset({THREAD})}


@pytest.fixture(autouse=True)
def _fresh_thread_cache():
    """Conversation ids are kept for the broker's life; each test is its own mailbox."""
    ops_owed._CACHE.clear()
    ops_owed._MISSES.clear()
    yield
    ops_owed._CACHE.clear()
    ops_owed._MISSES.clear()


def _broker(tmp_path: Path) -> Broker:
    spool = tmp_path / "establish-spool"
    for child in ("staging", "runs", "results"):
        (spool / child).mkdir(parents=True)
    broker = Broker.__new__(Broker)
    broker.customer_slug = "smd"
    broker.gateway_pid = 42
    broker.agent_uid = AGENT_UID
    db_path = str(tmp_path / "audit.db")
    broker.ledger = LedgerWriter(db_path)
    broker.establishment = EstablishmentStore(spool, broker.ledger, pending_db_path=db_path)
    broker.db_path = db_path  # type: ignore[attr-defined]
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(NOTE_SQL)
        conn.execute(MEDCHRON_SQL)
        conn.commit()
    finally:
        conn.close()
    return broker


def _ask(broker: Broker, graph_id: str = ASK_GRAPH_ID, text: str = "Approve going past the page allowance.") -> str:
    got = broker.handle(
        {
            "action": "ops_propose",
            "text": text,
            "instructed_by": REQUESTER,
            "source_ref": graph_id,
            "origin": {"kind": "graph_message", "graph_message_id": graph_id},
        },
        peer_pid=9999,
        peer_uid=AGENT_UID,
    )
    assert got["ok"] is True, got
    return got["proposal_id"]


def _iso(epoch: float) -> str:
    return ops_owed._iso(epoch)


def _note(
    broker: Broker, request_ref: str, at: float, note_id: str = "01NOTEJOB0000000000000001", by: str = SMD
) -> None:
    conn = sqlite3.connect(broker.db_path)  # type: ignore[attr-defined]
    try:
        conn.execute(
            "INSERT INTO note_tasks (id, created_at, requester, request_ref, text, text_digest, approved_by, "
            "recorded_by, state, reply_sent_at) VALUES (?,?,?,?,?,?,?,?, 'delivered', ?)",
            (note_id, _iso(at), REQUESTER, request_ref, "t", note_id, SMD, by, _iso(at)),
        )
        conn.commit()
    finally:
        conn.close()


def _job(broker: Broker, request_ref: str, at: float) -> None:
    conn = sqlite3.connect(broker.db_path)  # type: ignore[attr-defined]
    try:
        conn.execute(
            "INSERT INTO medchron_tasks (id, created_at, updated_at, state, matter_id, matter_number, request_ref, "
            "envelope_digest) VALUES ('01JOB00000000000000000001', ?, ?, 'delivered', 'm-1', '0000-TEST', ?, 'e')",
            (_iso(at - 86400), _iso(at), request_ref),
        )
        conn.commit()
    finally:
        conn.close()


def _row(broker: Broker, proposal_id: str) -> dict:
    row = broker.establishment.pending.get(proposal_id)
    assert row is not None
    return row


def _owed(broker: Broker, open_only: bool = True) -> list[dict]:
    conn = sqlite3.connect(broker.db_path)  # type: ignore[attr-defined]
    conn.row_factory = sqlite3.Row
    try:
        rows = [dict(r) for r in conn.execute("SELECT * FROM smd_owed WHERE kind=?", (ops_owed.KIND,))]
        return [r for r in rows if r["closed_at"] is None or not open_only]
    finally:
        conn.close()


def _threads(table: dict[str, frozenset[str]]):
    calls: list[str] = []

    def look(ref: str) -> frozenset[str]:
        calls.append(ref)
        return table.get(ref, frozenset())

    look.calls = calls  # type: ignore[attr-defined]
    return look


def _thread_pass(broker: Broker, threads) -> dict[str, int]:
    pending = broker.establishment.pending
    return ops_owed.reconcile(pending._db_path, broker.ledger.append, pending.close_ops_by_smd, threads)


def _resolve(broker: Broker, pid: str, outcome: str) -> dict:
    return broker.handle(
        {"action": "ops_resolve", "proposal_id": pid, "outcome": outcome, "resolved_by": SMD, "source_ref": "r-1"},
        peer_pid=9999,
        peer_uid=AGENT_UID,
    )


# --- 1. SMD's note closes it; nothing else does ---------------------------------------------------


def test_a_note_in_reply_to_the_asking_email_closes_it_with_no_letter(tmp_path):
    broker = _broker(tmp_path)
    pid = _ask(broker)
    _note(broker, ASK_GRAPH_ID, time.time() + 5)

    broker.establishment.sweep()

    row = _row(broker, pid)
    assert row["smd_closed_at"] is not None and row["lapse_notified_at"] is not None
    assert "note" in (row["outcome_reason"] or "")
    assert broker.establishment.pending.unreported_outcomes_for(None) == []
    assert _owed(broker) == []


def test_the_stuck_word_answers_nothing(tmp_path):
    """A late request's "it is with SMD" goes out as a note to the same email; the decision
    is still SMD's to make. FALSIFIER: count every note and the ask closes unanswered."""
    broker = _broker(tmp_path)
    pid = _ask(broker)
    _note(broker, ASK_GRAPH_ID, time.time() + 5, by=note_ledger.RECORDED_BY_STUCK_WORD)
    broker.establishment.sweep()
    assert _row(broker, pid)["smd_closed_at"] is None and len(_owed(broker)) == 1

    _note(broker, ASK_GRAPH_ID, time.time() + 6, note_id="01NOTEJOB0000000000000002")
    broker.establishment.sweep()
    assert _row(broker, pid)["smd_closed_at"] is not None


def test_an_already_open_request_is_closed_at_its_next_check(tmp_path):
    """The request was open before the answer existed; the next sweep, with no
    new ask, closes it (a request open when this ships is covered)."""
    broker = _broker(tmp_path)
    pid = _ask(broker)
    broker.establishment.sweep()
    assert _row(broker, pid)["smd_closed_at"] is None
    assert len(_owed(broker)) == 1

    _note(broker, ASK_GRAPH_ID, time.time() + 5)
    broker.establishment.sweep()

    assert _row(broker, pid)["smd_closed_at"] is not None
    assert _owed(broker) == []
    assert len(_owed(broker, open_only=False)) == 1


def test_a_note_in_the_asks_thread_closes_it_across_id_kinds(tmp_path):
    """SMD's note answered the earlier email of the thread (an RFC Message-ID);
    the ask is the later email (a Graph id). One conversation holds both."""
    broker = _broker(tmp_path)
    pid = _ask(broker)
    _note(broker, EARLIER_RFC, time.time() + 60)
    look = _threads(BOTH)

    counts = _thread_pass(broker, look)

    assert counts["answered"] == 1
    assert _row(broker, pid)["smd_closed_at"] is not None
    assert f"<{EARLIER_RFC}>" in look.calls  # the RFC id was bracketed for the lookup


def test_the_same_email_matches_across_bracket_forms_without_the_mailbox(tmp_path):
    broker = _broker(tmp_path)
    rfc = "CAasking.email.4410@mail.firm.example"
    got = broker.handle(
        {
            "action": "ops_propose",
            "text": "Go past the allowance.",
            "instructed_by": REQUESTER,
            "source_ref": rfc,
            "origin": {"kind": "agentmail_message", "message_id": f"<{rfc}>"},
        },
        peer_pid=9999,
        peer_uid=AGENT_UID,
    )
    assert got["ok"] is True, got
    _note(broker, rfc, time.time() + 5)

    broker.establishment.sweep()

    assert _row(broker, got["proposal_id"])["smd_closed_at"] is not None


@pytest.mark.parametrize("same_email", [True, False])
def test_a_delivered_task_never_closes_it(tmp_path, same_email):
    """Both reviews of the first build: an email asking for a draft AND for
    something only SMD decides, or a revision delivered later in the thread, is
    not SMD's decision. The ask stays open and owed, and SMD's later answer
    still lands."""
    broker = _broker(tmp_path)
    pid = _ask(broker)
    _job(broker, ASK_GRAPH_ID if same_email else EARLIER_RFC, time.time() + 60)

    _thread_pass(broker, _threads(BOTH))
    broker.establishment.sweep()

    assert _row(broker, pid)["smd_closed_at"] is None
    assert len(_owed(broker)) == 1
    _resolve(broker, pid, "done")
    assert _row(broker, pid)["consumed_at"] is not None


def test_without_the_mailbox_a_thread_link_is_not_guessed(tmp_path):
    broker = _broker(tmp_path)
    pid = _ask(broker)
    _note(broker, EARLIER_RFC, time.time() + 60)

    broker.establishment.sweep()  # the frequent sweep: no mailbox in hand

    assert _row(broker, pid)["smd_closed_at"] is None
    assert len(_owed(broker)) == 1


def test_a_note_in_another_thread_does_not_close_it(tmp_path):
    broker = _broker(tmp_path)
    pid = _ask(broker)
    _note(broker, EARLIER_RFC, time.time() + 60)
    look = _threads({ASK_GRAPH_ID: frozenset({THREAD}), f"<{EARLIER_RFC}>": frozenset({OTHER_THREAD})})

    assert _thread_pass(broker, look)["answered"] == 0
    assert _row(broker, pid)["smd_closed_at"] is None


def test_a_note_sent_before_the_ask_does_not_close_it(tmp_path):
    """The ask came after that note, so the note cannot be its answer."""
    broker = _broker(tmp_path)
    pid = _ask(broker)
    _note(broker, ASK_GRAPH_ID, time.time() - 3600)

    broker.establishment.sweep()
    assert _thread_pass(broker, _threads(BOTH))["answered"] == 0
    assert _row(broker, pid)["smd_closed_at"] is None


def test_a_note_to_a_different_email_does_not_close_it(tmp_path):
    broker = _broker(tmp_path)
    pid = _ask(broker)
    _note(broker, OTHER_GRAPH_ID, time.time() + 5)

    broker.establishment.sweep()

    assert _row(broker, pid)["smd_closed_at"] is None


def test_a_new_message_note_does_not_stop_the_thread_match(tmp_path):
    """A scheduled note's ref names no email (``new:<key>``): it is never sent
    to the mailbox, and the real note after it still closes the ask."""
    broker = _broker(tmp_path)
    pid = _ask(broker)
    _note(broker, "new:0f3a9c", time.time() + 30, note_id="01NOTEJOB00000000000000NEW")
    _note(broker, EARLIER_RFC, time.time() + 60)

    def look(ref: str) -> frozenset[str]:
        if ":" in ref:
            raise ValueError("a mailbox path segment cannot carry ':'")
        return BOTH.get(ref, frozenset())

    assert _thread_pass(broker, look)["answered"] == 1
    assert _row(broker, pid)["smd_closed_at"] is not None


def test_a_mailbox_that_cannot_be_read_leaves_it_open_and_retries(tmp_path):
    broker = _broker(tmp_path)
    pid = _ask(broker)
    _note(broker, EARLIER_RFC, time.time() + 60)

    def broken(_ref: str) -> frozenset[str]:
        raise OSError("mailbox unreachable")

    assert _thread_pass(broker, broken)["answered"] == 0
    assert _row(broker, pid)["smd_closed_at"] is None
    assert _thread_pass(broker, _threads(BOTH))["answered"] == 1


# --- 2. undecided is owed once, and never lapses into a letter --------------------------------------


def test_an_undecided_request_is_owed_once_and_pages_smd(tmp_path):
    broker = _broker(tmp_path)
    pid = _ask(broker)
    broker.establishment.sweep()
    broker.establishment.sweep()

    owed = _owed(broker)
    assert len(owed) == 1
    assert owed[0]["request_ref"] == ASK_GRAPH_ID
    assert json.loads(owed[0]["envelope_json"]) == {"proposal_id": pid}
    assert pid in owed[0]["detail"]
    conn = sqlite3.connect(broker.db_path)  # type: ignore[attr-defined]
    try:
        pages = [
            json.loads(r[0])
            for r in conn.execute("SELECT metadata FROM audit_log WHERE action_type=?", (smd_owed.AUDIT_TYPE,))
        ]
    finally:
        conn.close()
    assert [p["kind"] for p in pages if p.get("code") == smd_owed.CODE] == [ops_owed.KIND]


def test_the_line_smd_reads_names_who_asked_and_what_to_decide_and_the_audit_row_does_not(tmp_path):
    """The Captain judges it on a phone: the hourly triage line, built from the
    broker's open read, says who asked and what they asked SMD to decide, in
    the words recorded from the ask (which carry the matter when the person
    named it). The kept audit row carries the tag only."""
    from datetime import datetime, timezone

    from bin.lib import work_health as wh
    from bin.lib import work_health_owed as owed_wh

    broker = _broker(tmp_path)
    ask = "Approve going past the page allowance on the chronology for matter 0000-TEST."
    pid = _ask(broker, text=ask)
    broker.establishment.sweep()

    page = smd_owed.open_items(broker.db_path)  # type: ignore[attr-defined]
    (line,) = owed_wh.smd_owed_items("seat-x", [], wh.load_config(), datetime.now(timezone.utc), None, page)
    assert line.what.startswith("Yours to decide")
    assert REQUESTER in line.what and "0000-TEST" in line.what and "page allowance" in line.what
    assert f"[ops {pid}]" in line.what and "done or no" in line.todo
    conn = sqlite3.connect(broker.db_path)  # type: ignore[attr-defined]
    try:
        (meta,) = [
            json.loads(r[0])
            for r in conn.execute("SELECT metadata FROM audit_log WHERE action_type=?", (smd_owed.AUDIT_TYPE,))
        ]
    finally:
        conn.close()
    assert "page allowance" not in meta["detail"] and REQUESTER not in meta["detail"]


def test_a_long_ask_is_cut_to_fit_the_line():
    line = ops_owed.detail("0a1b2c3d", REQUESTER, "word " * 200)
    assert len(line) <= smd_owed.DETAIL_MAX and line.endswith('..."')


def test_two_passes_at_once_page_once(tmp_path):
    """The broker is threaded and several daemons tick together: a pass that
    finds one running does nothing, and the running one pages once."""
    broker = _broker(tmp_path)
    _ask(broker)
    pending = broker.establishment.pending
    inner: list[dict[str, int]] = []

    def slow_lookup(ref: str) -> frozenset[str]:
        inner.append(ops_owed.reconcile(pending._db_path, broker.ledger.append, pending.close_ops_by_smd))
        return frozenset()

    _note(broker, EARLIER_RFC, time.time() + 60)
    _thread_pass(broker, slow_lookup)

    assert inner and all(c == {"answered": 0, "delivered": 0, "owed": 0, "owed_closed": 0} for c in inner)
    assert len(_owed(broker, open_only=False)) == 1


def test_an_owed_row_smd_closed_by_hand_is_not_reopened(tmp_path):
    broker = _broker(tmp_path)
    _ask(broker)
    broker.establishment.sweep()
    conn = sqlite3.connect(broker.db_path)  # type: ignore[attr-defined]
    try:
        conn.execute("UPDATE smd_owed SET closed_at='2026-01-01T00:00:00.000Z', closed_why='by hand'")
        conn.commit()
    finally:
        conn.close()

    broker.establishment.sweep()

    assert _owed(broker) == [] and len(_owed(broker, open_only=False)) == 1


def test_the_operators_look_into_reply_finds_the_ask_already_owed(tmp_path):
    """The owed row is written in the ask's own step, with no sweep after it, so
    the Operator's one reply ("Let me look into that. I'll reply in this
    thread.", stamped looking_into) is not owed a second time or handed to the
    firm's workspace, which cannot decide what only SMD decides."""
    broker = _broker(tmp_path)
    _ask(broker)
    db = broker.db_path  # type: ignore[attr-defined]

    assert len(_owed(broker)) == 1
    assert smd_owed.owe_not_fulfilled(db, broker.ledger.append, ASK_GRAPH_ID, "looking_into") is True
    conn = sqlite3.connect(db)
    try:
        kinds = [r[0] for r in conn.execute("SELECT kind FROM smd_owed")]
    finally:
        conn.close()
    assert kinds == [ops_owed.KIND]


def test_past_a_week_it_is_still_open_still_owed_and_no_letter_is_offered(tmp_path):
    broker = _broker(tmp_path)
    pid = _ask(broker)
    now = time.time()
    conn = sqlite3.connect(broker.db_path)  # type: ignore[attr-defined]
    try:
        conn.execute(
            "UPDATE pending_rules SET created_at=?, expires_at=? WHERE proposal_id=?",
            (now - RULE_TTL_SECONDS - 3600, now - 3600, pid),
        )
        conn.commit()
    finally:
        conn.close()

    broker.establishment.sweep()

    row = _row(broker, pid)
    assert row["lapsed_at"] is None
    assert broker.establishment.pending.unreported_outcomes_for(None) == []
    assert len(_owed(broker)) == 1


def test_smds_answer_closes_the_owed_row(tmp_path):
    broker = _broker(tmp_path)
    pid = _ask(broker)
    broker.establishment.sweep()
    assert len(_owed(broker)) == 1

    _resolve(broker, pid, "declined")
    broker.establishment.sweep()

    assert _owed(broker) == []


def test_two_asks_are_owed_separately_and_close_separately(tmp_path):
    broker = _broker(tmp_path)
    first = _ask(broker)
    second = _ask(broker, graph_id=OTHER_GRAPH_ID, text="Add a weekly summary on Fridays.")
    broker.establishment.sweep()
    assert len(_owed(broker)) == 2

    _note(broker, OTHER_GRAPH_ID, time.time() + 5)
    broker.establishment.sweep()

    assert _row(broker, first)["smd_closed_at"] is None
    assert _row(broker, second)["smd_closed_at"] is not None
    assert [json.loads(r["envelope_json"])["proposal_id"] for r in _owed(broker)] == [first]


def test_the_work_kind_tick_reads_the_thread_through_the_mailbox(tmp_path, monkeypatch):
    """``handover_sweep`` (each lane daemon's minute tick) runs the thread half
    with the seat's mailbox: the lookup it is given is the mailbox's own."""
    from workspace_broker import handover, msgraph_lookup

    broker = _broker(tmp_path)
    pid = _ask(broker)
    _note(broker, EARLIER_RFC, time.time() + 60)
    seen: list[tuple[object, str]] = []

    def conversation_ids(ops, ref):
        seen.append((ops, ref))
        return BOTH.get(ref, frozenset())

    monkeypatch.setattr(msgraph_lookup, "conversation_ids", conversation_ids)
    mailbox = object()
    broker.msgraph = mailbox  # type: ignore[attr-defined]

    handover._ops_reconcile(broker)  # type: ignore[arg-type]

    assert _row(broker, pid)["smd_closed_at"] is not None
    assert seen and all(ops is mailbox for ops, _ref in seen)


def test_a_request_whose_card_never_left_the_seat_stays_owed(tmp_path):
    """Withdrawn (the card's send was refused): SMD never saw it and the person
    was told the Operator would look into it, so the owed row stays open."""
    broker = _broker(tmp_path)
    pid = _ask(broker)
    assert len(_owed(broker)) == 1
    _resolve(broker, pid, "withdrawn")

    broker.establishment.sweep()

    assert len(_owed(broker)) == 1


def test_the_asks_own_step_waits_for_a_running_pass(tmp_path):
    """A lane tick holding the pass (reading the mailbox) does not cost the ask
    its owed row: the ask's step waits for it, then writes the row."""
    import threading

    broker = _broker(tmp_path)
    ops_owed._LOCK.acquire()
    release = threading.Timer(0.3, ops_owed._LOCK.release)
    release.start()
    try:
        _ask(broker)
    finally:
        release.join()

    assert len(_owed(broker)) == 1
