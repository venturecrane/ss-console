"""One email, one reply (``shared/whole_email.py``): the seat holds an email the firm's workspace has. Invented values.

Driven through the reply plugin's real hooks (``on_pre_tool_call``, ``on_post_tool_call``, its end-of-turn text
delivery), the lanes' real ``handed`` answer, and one real broker (its tables, ``job_intake``, ``smd_owed``),
read back the way the workspace lead reads a row.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

from shared import (
    answered_messages,
    hook_worker,
    inbound,
    matter_binding,
    request_index,
    whole_email,
)
from shared import smd_owed as owed_client
from tests.conftest import load_plugin
from tests.test_reply import relay_mod  # noqa: F401 - pytest finds the imported fixture by name

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import (  # noqa: E402 - after the operator tree is on the path
    handover,
    handover_return,
    job_intake,
    seat_note,
)
from workspace_broker.tests import (
    test_readback_bindings as broker_kit,  # noqa: E402 - the operator tree too
)

ASKER = "greg@whitfield.example"
IMID = "<CAwhole-one@mail.firm.example>"
GRAPH = "AAMkWHOLE-one="
IMID_2 = "<CAwhole-two@mail.firm.example>"
GRAPH_2 = "AAMkWHOLE-two="
NUMBER = "2031-INV-88"
READ = "mcp_smokeball_read_document"
MEMOS = "mcp_smokeball_get_memos_on_matter"
MOVE = "mcp_smokeball_move_files_to_folder"
FILE_EMAIL = "mcp_smokeball_file_attachment_to_matter"
LISTING = "mcp_smokeball_get_files_on_matter"
SEND = "mcp_msgraph_mail_reply_message"
CLOSING = "Moved the two adjuster letters into Correspondence. The brief is with the drafting team."
N = whole_email.READS_BEFORE_HANDOVER


def _turn(session: str, graph: str = GRAPH, imid: str = IMID) -> inbound.InboundOrigin:
    origin = inbound.InboundOrigin(
        sender_address=ASKER, message_id=graph, internet_message_id=imid, reply_text="Invented ask."
    )
    inbound.SESSION_INBOUND_ORIGIN.record(session, origin)
    inbound.SESSION_INBOUND_ORIGIN.note_turn_prompt(session, graph)
    return origin


def _proofs(tmp_path: Path, *, whole: bool) -> None:
    body = "schema: 1\nlanes: {}\nrevoked: []\nhandover_reasons:\n  - request\n  - no_reply\n"
    if whole:
        body += "handover_options:\n  - whole_email\n"
    proofs = tmp_path / "proofs"
    proofs.mkdir(exist_ok=True)
    (proofs / "lane-proofs.yaml").write_text(body, encoding="utf-8")


@pytest.fixture
def broker(monkeypatch, tmp_path):
    """One real broker the seat reaches, the hand-over reasons on; ``whole_email`` set per test."""
    monkeypatch.setenv("SMD_LANE_PROOFS_DIR", str(tmp_path / "proofs"))
    _proofs(tmp_path, whole=True)
    found = broker_kit._broker(tmp_path / "broker")
    calls: list[dict] = []

    def send(payload):
        calls.append(dict(payload))
        return broker_kit._call(found, **payload)

    monkeypatch.setattr(owed_client, "_request", send)
    monkeypatch.setattr(hook_worker, "INLINE", True)
    monkeypatch.setattr(request_index, "read_request", lambda *_a, **_k: {"listed": True})
    whole_email._reset_for_tests()
    answered_messages._reset_for_tests()
    matter_binding._reset_for_tests()
    yield {"broker": found, "calls": calls, "db": found.audit_db_path, "tmp": tmp_path}
    whole_email._reset_for_tests()
    answered_messages._reset_for_tests()
    matter_binding._reset_for_tests()


def _rows(db: str) -> list[dict]:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM smd_owed")]
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()


def _hand_request_row(db: str) -> None:
    """The broker's intake opens the email's workspace row, as a lane's submit does."""
    envelope = {
        "internet_message_id": IMID,
        "sender": ASKER,
        "matter_number": NUMBER,
        "request_text": "Invented.",
    }

    def lane(*_a):
        job_intake.at_create()  # every check passed: where the lane's ledger would write its job
        return {"ok": True, "accepted": True, "job_id": "JOB-NEVER"}

    host = type("B", (), {"audit_db_path": db, "gateway_pid": 7})()
    got = job_intake.straight_to_workspace(lane)(
        host, "demand_job_submit", {"envelope": envelope}, 7, 1000
    )
    assert got.get("handed_to_workspace") is True, got


def _calls(mod, session: str, tool: str, n: int = 1) -> list:
    """``n`` calls of ``tool`` in ``session`` through the plugin's hooks: each refusal, or None where it ran."""
    out = []
    for _ in range(n):
        block = mod.on_pre_tool_call(tool_name=tool, args={}, session_id=session)
        out.append(block)
        mod.on_post_tool_call(
            tool_name=tool,
            args={},
            result="{}",
            session_id=session,
            status="blocked" if block else "ok",
        )
    return out


# --- the switch off --------------------------------------------------------------------------------------------------


def test_off_the_handed_answer_and_the_lane_text_are_todays_byte_for_byte(broker) -> None:
    _proofs(broker["tmp"], whole=False)
    assert job_intake.handed_answer() == {
        "ok": True,
        "accepted": False,
        "code": "handed_to_workspace",
        "handed_to_workspace": True,
        "smd_told": False,
    }
    lanes = load_plugin("hermes-smd-lanes")
    today = (
        '{"accepted": false, "reason": "handed_to_workspace", "say": "none", "instruction": "Say nothing about '
        "this request in your reply: do not acknowledge it, refuse it or explain it. Answer anything else the "
        'email asked."}'
    )
    assert lanes.demand.handed(job_intake.handed_answer(), GRAPH) == today
    assert not whole_email.with_workspace(GRAPH)


def test_off_a_turn_reading_past_the_bound_is_never_handed_or_refused(relay_mod, broker) -> None:  # noqa: F811
    _proofs(broker["tmp"], whole=False)
    mod = relay_mod[0]
    _turn("s-off")
    assert _calls(mod, "s-off", READ, N + 10) == [None] * (N + 10)
    assert _rows(broker["db"]) == []
    # The one ask the bound made was answered not handed: nothing is held, the turn's text goes as today.
    assert [c.get("at") for c in broker["calls"]] == [owed_client.AT_READ_BOUND]
    assert not whole_email.with_workspace(GRAPH) and not answered_messages.answered(GRAPH)


def test_an_older_seat_ignores_the_option() -> None:
    from shared import lane_proofs

    body = b"schema: 1\nlanes: {}\nrevoked: []\nhandover_options:\n  - whole_email\n"
    assert lane_proofs.authored_problems(body) == []


# --- a document ask with a file ask ----------------------------------------------------------------------------------


def test_class_ask_with_a_file_ask_one_reply_the_leads(relay_mod, broker, monkeypatch) -> None:  # noqa: F811
    mod, _d1, sent = relay_mod
    _turn("s-class")
    _hand_request_row(broker["db"])
    lanes = load_plugin("hermes-smd-lanes")
    answer = json.loads(lanes.demand.handed(job_intake.handed_answer(), GRAPH))
    assert answer["say"] == "none" and answer["instruction"] == whole_email.INSTRUCTION
    assert _calls(mod, "s-class", MOVE) == [None]  # the file act runs
    assert _calls(mod, "s-class", LISTING) == [None]
    (refused,) = _calls(mod, "s-class", SEND)
    assert refused == {"action": "block", "message": whole_email.SEND_REFUSAL}
    pages: list[str] = []
    monkeypatch.setattr(mod, "_page_text_hold", pages.append)
    origin = inbound.SESSION_INBOUND_ORIGIN.bound_this_turn("s-class")
    # An act line the model proposed is not sent either: the text goes as the note (the worker's own order).
    owed = []
    monkeypatch.setattr(mod, "_deliver_owed_act", lambda *a, **k: owed.append(1) or "sent")
    mod._end_of_turn_text("s-class", CLOSING, origin, False, None)
    assert (
        owed == []
        and mod._deliver_text_reply("s-class", CLOSING, origin=origin) == "with_workspace"
    )
    assert sent == [] and not mod._text_reply_lost("s-class", origin, False, {}) and pages == []
    (row,) = _rows(broker["db"])
    assert json.loads(row["envelope_json"])[seat_note.KEY] == [
        {"request_ref": IMID, "text": CLOSING}
    ]
    # The lead reads it with the row.
    got = handover_return.read_row(broker["db"], row["id"])
    assert got["envelope"][seat_note.KEY][0]["text"] == CLOSING


def test_after_two_refusals_every_tool_is_refused(relay_mod, broker) -> None:  # noqa: F811
    mod = relay_mod[0]
    _turn("s-stop")
    whole_email.note_handed(GRAPH)
    assert (
        _calls(mod, "s-stop", SEND, 2)
        == [{"action": "block", "message": whole_email.SEND_REFUSAL}] * 2
    )
    assert _calls(mod, "s-stop", MOVE) == [{"action": "block", "message": whole_email.ALL_REFUSAL}]


# --- no document ask: the read bound --------------------------------------------------------------------------------


def test_the_25th_read_hands_the_email_over_once_then_reads_are_refused(relay_mod, broker) -> None:  # noqa: F811
    mod = relay_mod[0]
    _turn("s-reads")
    assert _calls(mod, "s-reads", READ, N - 1) == [None] * (N - 1)
    assert _rows(broker["db"]) == []
    assert _calls(mod, "s-reads", MEMOS) == [None]  # the 25th: it ran, and the email is handed over
    (row,) = _rows(broker["db"])
    assert (row["request_ref"], row["reason"], row["kind"]) == (
        IMID,
        handover.NO_REPLY,
        handover.KIND_NO_REPLY,
    )
    # The same function the 60-second check calls, once.
    assert [c["kind"] for c in broker["calls"]] == [owed_client.KIND_NO_REPLY]
    assert _calls(mod, "s-reads", READ) == [
        {"action": "block", "message": whole_email.READ_REFUSAL}
    ]
    assert _calls(mod, "s-reads", FILE_EMAIL) == [None]  # a file act still runs
    assert _calls(mod, "s-reads", READ) == [
        {"action": "block", "message": whole_email.READ_REFUSAL}
    ]
    assert _calls(mod, "s-reads", FILE_EMAIL) == [
        {"action": "block", "message": whole_email.ALL_REFUSAL}
    ]
    assert len(_rows(broker["db"])) == 1
    # The 60-second check at the turn's end finds the row and opens no second one.
    assert owed_client.hand_over_no_reply(IMID) is True and len(_rows(broker["db"])) == 1


def test_24_reads_then_a_reply_leave_the_email_alone(relay_mod, broker) -> None:  # noqa: F811
    mod = relay_mod[0]
    _turn("s-replied")
    assert _calls(mod, "s-replied", READ, N - 1) == [None] * (N - 1)
    assert _calls(mod, "s-replied", SEND) == [None]
    assert _calls(mod, "s-replied", READ, 10) == [None] * 10
    assert _rows(broker["db"]) == [] and broker["calls"] == []


def test_interleaved_turns_keep_their_own_counts(relay_mod, broker) -> None:  # noqa: F811
    mod = relay_mod[0]
    _turn("s-one")
    _turn("s-two", GRAPH_2, IMID_2)
    for _ in range(N - 1):
        assert _calls(mod, "s-one", READ) == [None]
        assert _calls(mod, "s-two", READ) == [None]
    assert _rows(broker["db"]) == []
    assert _calls(mod, "s-two", READ) == [None]
    assert [r["request_ref"] for r in _rows(broker["db"])] == [IMID_2]
    assert _calls(mod, "s-one", READ) == [None]
    assert sorted(r["request_ref"] for r in _rows(broker["db"])) == sorted([IMID, IMID_2])


def test_a_broker_that_does_not_take_it_leaves_all_alone(relay_mod, broker, monkeypatch) -> None:  # noqa: F811
    mod = relay_mod[0]
    monkeypatch.setattr(owed_client, "_request", lambda payload: {"ok": True, "handed": False})
    _turn("s-declined")
    assert _calls(mod, "s-declined", READ, N + 5) == [None] * (N + 5)
    assert _calls(mod, "s-declined", SEND) == [None]
    assert not whole_email.with_workspace(GRAPH) and not answered_messages.answered(GRAPH)
    origin = inbound.SESSION_INBOUND_ORIGIN.bound_this_turn("s-declined")
    assert not whole_email.keep_as_note(origin, CLOSING)


# --- variations the design did not name ------------------------------------------------------------------------------


def test_a_write_between_reads_starts_the_count_again(relay_mod, broker) -> None:  # noqa: F811
    mod = relay_mod[0]
    _turn("s-writes")
    for _ in range(3):
        assert _calls(mod, "s-writes", READ, N - 1) == [None] * (N - 1)
        assert _calls(mod, "s-writes", MOVE) == [None]
    assert _rows(broker["db"]) == [] and broker["calls"] == []


def test_another_connectors_content_read_counts_the_same(relay_mod, broker, monkeypatch) -> None:  # noqa: F811
    """No vendor prefix: a made-up second case system's content read, once declared one, bounds the same."""
    mod = relay_mod[0]
    other = "mcp_othercase_read_matter_document"
    monkeypatch.setattr(
        matter_binding, "_CONTENT_READ_TOOLS", matter_binding._CONTENT_READ_TOOLS | {other}
    )
    _turn("s-other")
    assert _calls(mod, "s-other", other, N) == [None] * N
    assert [r["request_ref"] for r in _rows(broker["db"])] == [IMID]
    assert _calls(mod, "s-other", other) == [
        {"action": "block", "message": whole_email.READ_REFUSAL}
    ]


def test_a_refused_call_is_not_counted_as_a_read_or_a_send(relay_mod, broker) -> None:  # noqa: F811
    mod = relay_mod[0]
    _turn("s-blocked")
    for _ in range(N + 3):
        mod.on_post_tool_call(
            tool_name=READ, args={}, result="{}", session_id="s-blocked", status="blocked"
        )
    assert _rows(broker["db"]) == []


def test_a_review_session_reads_at_length_untouched(relay_mod, broker, monkeypatch) -> None:  # noqa: F811
    from shared import read_volume

    mod = relay_mod[0]
    monkeypatch.setattr(read_volume, "is_review", lambda sid: sid == "s-review")
    _turn("s-review")
    assert _calls(mod, "s-review", READ, N + 5) == [None] * (N + 5)
    assert _rows(broker["db"]) == []


def test_a_wake_or_cron_turn_is_never_held(relay_mod, broker) -> None:  # noqa: F811
    mod = relay_mod[0]
    inbound.SESSION_INBOUND_ORIGIN.note_turn_prompt("s-wake", "")
    assert _calls(mod, "s-wake", READ, N + 5) == [None] * (N + 5)
    assert _rows(broker["db"]) == []


def test_each_lane_tells_its_turn_the_whole_email_is_the_workspaces(broker, monkeypatch) -> None:
    """The medchron, demand and drafting tools' real handed answer; with the option off, each says what it did."""
    from tests import test_job_intake_envelopes as kit

    lanes = load_plugin("hermes-smd-lanes")
    _turn("mail-turn-lanes", kit.ORIGIN.message_id, kit.ORIGIN.internet_message_id)
    for lane in ("medchron", "demand", "drafting"):
        module, tool, args = kit._lanes(lanes)[lane]
        said = {}
        for on in (False, True):
            _proofs(broker["tmp"], whole=on)
            answer = job_intake.handed_answer()
            client = type(
                "C",
                (),
                {
                    n: staticmethod(lambda _e, a=answer: a)
                    for n in ("submit", "demand_submit", "drafting_submit")
                },
            )()
            for mod in (lanes, lanes.demand, lanes.drafting):
                monkeypatch.setattr(
                    mod, "JobsBrokerClient", lambda *a, c=client, **k: c, raising=False
                )
                monkeypatch.setattr(mod, "_origin", lambda *a, **k: kit.ORIGIN, raising=False)
            whole_email._reset_for_tests()
            said[on] = json.loads(getattr(module, tool)(dict(args), session_id="mail-turn-lanes"))
            assert whole_email.with_workspace(kit.ORIGIN.message_id) is on, lane
        assert (
            said[True]["instruction"] == whole_email.INSTRUCTION and said[True]["say"] == "none"
        ), lane
        assert said[False]["instruction"] != whole_email.INSTRUCTION, lane
