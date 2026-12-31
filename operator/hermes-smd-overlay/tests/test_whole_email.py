"""One email, one reply (``shared/whole_email.py``): the seat holds an email the firm's workspace has. Invented values.

Driven through the reply plugin's real hooks (``on_pre_tool_call``, ``on_post_tool_call``, its end-of-turn text
delivery), the lanes' real ``handed`` answer, and one real broker (its tables, ``task_intake``, ``smd_owed``),
read back the way the workspace lead reads a row.
"""

from __future__ import annotations

import json
import sqlite3
import sys
import time
from pathlib import Path

import pytest

from shared import (
    answered_messages,
    fenced_reads,
    hook_worker,
    inbound,
    matter_binding,
    pending_acts,
    request_index,
    whole_email,
)
from shared import smd_owed as owed_client
from tests.conftest import load_plugin
from tests.test_reply import relay_mod  # noqa: F401 - pytest finds the imported fixture by name

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import (  # noqa: E402 - after the operator tree is on the path
    handed,
    handed_return,
    seat_note,
    task_intake,
)
from workspace_broker.tests import (
    broker_kit,  # noqa: E402 - the operator tree too
)

ASKER = "greg@whitfield.example"
IMID = "<CAwhole-one@mail.firm.example>"
GRAPH = "AAMkWHOLE-one="
IMID_2 = "<CAwhole-two@mail.firm.example>"
GRAPH_2 = "AAMkWHOLE-two="
NUMBER = "2031-INV-88"
READ = "mcp_smokeball_read_document"
ATTACHMENT = "mcp_smokeball_read_attachment_text"
MEMOS = "mcp_smokeball_get_memos_on_matter"
MOVE = "mcp_smokeball_move_files_to_folder"
FILE_EMAIL = "mcp_smokeball_file_attachment_to_matter"
TASK = "mcp_smokeball_create_task"
DELETE = "mcp_smokeball_delete_file"
SUBMIT = "drafting_task_submit"
LISTING = "mcp_smokeball_get_files_on_matter"
SEND = "mcp_msgraph_mail_reply_message"
NEW_MAIL = "mcp_msgraph_mail_send_message"
ADJUSTER = "pat.adjuster@carrier.example"
#: Facts the turn found, as a colleague would leave them: no wording about who is working on what.
CLOSING = "Moved the two adjuster letters into Correspondence. The carrier's March letter is already on the file."
N = whole_email.READS_BEFORE_HANDED


def _turn(session: str, graph: str = GRAPH, imid: str = IMID) -> inbound.InboundOrigin:
    origin = inbound.InboundOrigin(
        sender_address=ASKER, message_id=graph, internet_message_id=imid, reply_text="Invented ask."
    )
    inbound.SESSION_INBOUND_ORIGIN.record(session, origin)
    inbound.SESSION_INBOUND_ORIGIN.note_turn_prompt(session, graph)
    return origin


ORDER_READBACK = (
    "[act 0a1b2c3d] Place an invented records order on matter 2031-INV-88. Should I go ahead?"
)


def _withheld(readback: str) -> pending_acts.PendingAct:
    """An act the trust gate held for the firm's go-ahead, as ``PENDING_ACTS`` records it."""
    return pending_acts.PendingAct(
        proposal_id="0a1b2c3d", tool="mcp_smokeball_place_records_order", readback=readback,
        created_at=time.time(),
    )  # fmt: skip


def _proofs(tmp_path: Path, *, whole: bool) -> None:
    body = "schema: 1\nlanes: {}\nrevoked: []\nhandover_reasons:\n  - request\n  - no_reply\n"
    if whole:
        body += "handed_options:\n  - whole_email\n"
    proofs = tmp_path / "proofs"
    proofs.mkdir(exist_ok=True)
    (proofs / "kind-proofs.yaml").write_text(body, encoding="utf-8")


@pytest.fixture
def broker(monkeypatch, tmp_path):
    """One real broker the seat reaches, the hand-over reasons on; ``whole_email`` set per test."""
    monkeypatch.setenv("SMD_KIND_PROOFS_DIR", str(tmp_path / "proofs"))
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

    def work_kind(*_a):
        task_intake.at_create()  # every check passed: where the lane's ledger would write its job
        return {"ok": True, "accepted": True, "task_id": "JOB-NEVER"}

    host = type("B", (), {"audit_db_path": db, "gateway_pid": 7})()
    got = task_intake.straight_to_workspace(work_kind)(
        host, "demand_task_submit", {"envelope": envelope}, 7, 1000
    )
    assert got.get("handed_to_workspace") is True, got


def _calls(mod, session: str, tool: str, n: int = 1, args: dict | None = None) -> list:
    """``n`` calls of ``tool`` in ``session`` through the plugin's hooks: each refusal, or None where it ran."""
    out = []
    for _ in range(n):
        block = mod.on_pre_tool_call(tool_name=tool, args=dict(args or {}), session_id=session)
        out.append(block)
        mod.on_post_tool_call(
            tool_name=tool,
            args=dict(args or {}),
            result="{}",
            session_id=session,
            status="blocked" if block else "ok",
        )
    return out


# --- the switch off --------------------------------------------------------------------------------------------------


def test_off_the_handed_answer_and_the_work_kind_text_are_todays_byte_for_byte(broker) -> None:
    _proofs(broker["tmp"], whole=False)
    assert task_intake.handed_answer() == {
        "ok": True,
        "accepted": False,
        "code": "handed_to_workspace",
        "handed_to_workspace": True,
        "smd_told": False,
    }
    work_kinds = load_plugin("hermes-smd-tasks")
    today = (
        '{"accepted": false, "reason": "handed_to_workspace", "say": "none", "instruction": "Say nothing about '
        "this request in your reply: do not acknowledge it, refuse it or explain it. Answer anything else the "
        'email asked."}'
    )
    assert work_kinds.demand.handed(task_intake.handed_answer(), _turn("s-today")) == today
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
    from shared import work_kind_proofs

    body = b"schema: 1\nlanes: {}\nrevoked: []\nhandover_options:\n  - whole_email\n"
    assert work_kind_proofs.authored_problems(body) == []


# --- a document ask with a file ask ----------------------------------------------------------------------------------


def test_class_ask_with_a_file_ask_one_reply_the_leads(relay_mod, broker, monkeypatch) -> None:  # noqa: F811
    mod, _d1, sent = relay_mod
    _turn("s-class")
    _hand_request_row(broker["db"])
    work_kinds = load_plugin("hermes-smd-tasks")
    answer = json.loads(work_kinds.demand.handed(task_intake.handed_answer(), _turn("s-class")))
    assert answer["say"] == "none" and answer["instruction"] == whole_email.INSTRUCTION
    assert _calls(mod, "s-class", MOVE) == [None]  # the file act runs
    assert _calls(mod, "s-class", LISTING) == [None]
    (refused,) = _calls(mod, "s-class", SEND)
    assert refused == {"action": "block", "message": whole_email.SEND_REFUSAL}
    pages: list[str] = []
    monkeypatch.setattr(mod, "_page_text_hold", pages.append)
    origin = inbound.SESSION_INBOUND_ORIGIN.bound_this_turn("s-class")
    (opened,) = _rows(
        broker["db"]
    )  # handed under the option: the seat's turn is open until it ends
    assert IMID in json.loads(opened["envelope_json"])[seat_note.OPEN_KEY]
    # An act the trust gate withheld for a go-ahead is not asked either: it goes in the note as not done.
    mod._end_of_turn_text("s-class", CLOSING, origin, False, _withheld(ORDER_READBACK))
    assert mod._deliver_text_reply("s-class", CLOSING, origin=origin) == "with_workspace"
    assert sent == [] and not mod._text_reply_lost("s-class", origin, False, {}) and pages == []
    (row,) = _rows(broker["db"])
    env = json.loads(row["envelope_json"])
    owed = whole_email.OWED_ACT_NOTE.format(act=ORDER_READBACK)
    assert env[seat_note.KEY] == [{"request_ref": IMID, "text": f"{CLOSING}\n\n{owed}"}]
    assert env[seat_note.OPEN_KEY] == {}  # the turn ended: the lead's reply no longer waits on it
    # The lead reads it with the row.
    got = handed_return.read_row(broker["db"], row["id"])
    assert got["envelope"][seat_note.KEY][0]["text"] == f"{CLOSING}\n\n{owed}"


def test_two_refusals_stop_reads_and_replies_never_acts(relay_mod, broker) -> None:  # noqa: F811
    mod = relay_mod[0]
    whole_email.note_handed(_turn("s-stop"))
    assert (
        _calls(mod, "s-stop", SEND, 2)
        == [{"action": "block", "message": whole_email.SEND_REFUSAL}] * 2
    )
    stop = {"action": "block", "message": whole_email.ALL_REFUSAL}
    assert _calls(mod, "s-stop", READ) == [stop] and _calls(mod, "s-stop", SEND) == [stop]
    # A move, a filing, a task, a lane submit, a delete: never refused here, at any count.
    for act in (MOVE, FILE_EMAIL, TASK, SUBMIT, DELETE):
        assert _calls(mod, "s-stop", act, 3) == [None] * 3, act
    assert _calls(mod, "s-stop", LISTING) == [None]


# --- no document ask: the read bound --------------------------------------------------------------------------------


def test_the_25th_read_hands_the_email_over_once_then_reads_are_refused(relay_mod, broker) -> None:  # noqa: F811
    mod = relay_mod[0]
    _turn("s-reads")
    # The Captain's count: documents and attachments both (the inbound fence's set, one home).
    assert _calls(mod, "s-reads", READ, N - 2) == [None] * (N - 2)
    assert _calls(mod, "s-reads", ATTACHMENT) == [None]
    assert (
        _calls(mod, "s-reads", MEMOS, 5) == [None] * 5
    )  # a memo list is the firm's own: not counted
    assert _rows(broker["db"]) == []
    assert _calls(mod, "s-reads", ATTACHMENT) == [
        None
    ]  # the 25th: it ran, and the email is handed over
    (row,) = _rows(broker["db"])
    assert (row["request_ref"], row["reason"], row["kind"]) == (
        IMID,
        handed.NO_REPLY,
        handed.KIND_NO_REPLY,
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
    assert _calls(mod, "s-reads", READ) == [{"action": "block", "message": whole_email.ALL_REFUSAL}]
    assert _calls(mod, "s-reads", FILE_EMAIL) == [None]  # still, after the stop
    assert len(_rows(broker["db"])) == 1
    assert IMID in json.loads(_rows(broker["db"])[0]["envelope_json"])[seat_note.OPEN_KEY]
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


def test_another_connectors_outside_text_counts_the_same(relay_mod, broker, monkeypatch) -> None:  # noqa: F811
    """No vendor prefix: a made-up second case system's document read, once the fence holds it, bounds the same."""
    mod = relay_mod[0]
    other = "mcp_othercase_read_matter_document"
    assert not fenced_reads.returns_outside_text(other)
    monkeypatch.setattr(fenced_reads, "FENCED_READ_TOOLS", fenced_reads.FENCED_READ_TOOLS | {other})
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


def test_each_work_kind_tells_its_turn_the_whole_email_is_the_workspaces(
    broker, monkeypatch
) -> None:
    """The medchron, demand and drafting tools' real handed answer; with the option off, each says what it did."""
    from tests import test_task_intake_envelopes as kit

    work_kinds = load_plugin("hermes-smd-tasks")
    _turn("mail-turn-lanes", kit.ORIGIN.message_id, kit.ORIGIN.internet_message_id)
    for work_kind in ("medchron", "demand", "drafting"):
        module, tool, args = kit._work_kinds(work_kinds)[work_kind]
        said = {}
        for on in (False, True):
            _proofs(broker["tmp"], whole=on)
            answer = task_intake.handed_answer()
            client = type(
                "C",
                (),
                {
                    n: staticmethod(lambda _e, a=answer: a)
                    for n in ("submit", "demand_submit", "drafting_submit")
                },
            )()
            for mod in (work_kinds, work_kinds.demand, work_kinds.drafting):
                monkeypatch.setattr(
                    mod, "TasksBrokerClient", lambda *a, c=client, **k: c, raising=False
                )
                monkeypatch.setattr(mod, "_origin", lambda *a, **k: kit.ORIGIN, raising=False)
            whole_email._reset_for_tests()
            said[on] = json.loads(getattr(module, tool)(dict(args), session_id="mail-turn-lanes"))
            assert whole_email.with_workspace(kit.ORIGIN.message_id) is on, work_kind
        assert (
            said[True]["instruction"] == whole_email.INSTRUCTION and said[True]["say"] == "none"
        ), work_kind
        assert said[False]["instruction"] != whole_email.INSTRUCTION, work_kind


def test_every_write_class_starts_the_count_again(relay_mod, broker) -> None:  # noqa: F811
    mod = relay_mod[0]
    _turn("s-classes")
    for act in (MOVE, TASK, DELETE, "mcp_smokeball_create_matter"):
        assert _calls(mod, "s-classes", READ, N - 1) == [None] * (N - 1)
        assert _calls(mod, "s-classes", act) == [None], act
    assert _rows(broker["db"]) == [] and broker["calls"] == []


# --- a send after the hand-over: only the sender's ------------------------------------------------------------------


def test_a_send_to_someone_else_runs_one_to_the_sender_does_not(relay_mod, broker) -> None:  # noqa: F811
    mod = relay_mod[0]
    whole_email.note_handed(_turn("s-third"))
    refused = {"action": "block", "message": whole_email.SEND_REFUSAL}
    # "Forward the defense letter to the adjuster": the lead can only answer the sender, so this stays the seat's.
    assert _calls(mod, "s-third", NEW_MAIL, args={"to": [f"Pat <{ADJUSTER}>"]}) == [None]
    assert _calls(mod, "s-third", "mcp_agentmail_forward_message", args={"to": ADJUSTER}) == [None]
    # A message naming the sender (to, or riding on cc) is the email's answer, the lead's.
    assert _calls(mod, "s-third", NEW_MAIL, args={"to": [ASKER.upper()]}) == [refused]
    assert _calls(mod, "s-third", NEW_MAIL, args={"to": [ADJUSTER], "cc": [ASKER]}) == [refused]


def test_unknown_recipients_run_unless_a_reply(relay_mod, broker) -> None:  # noqa: F811
    mod = relay_mod[0]
    whole_email.note_handed(_turn("s-unknown"))
    refused = {"action": "block", "message": whole_email.SEND_REFUSAL}
    # A draft this session never saw: today's behaviour, logged.
    assert _calls(mod, "s-unknown", "mcp_agentmail_send_draft", args={"draft_id": "d-never"}) == [
        None
    ]
    # A reply naming this email, or another message of the thread, answers someone in it: the lead's.
    assert _calls(mod, "s-unknown", SEND, args={"message_id": GRAPH}) == [refused]
    assert _calls(mod, "s-unknown", SEND, args={"message_id": "AAMk-some-other-email="}) == [
        refused
    ]


def test_a_reply_to_an_earlier_message_is_a_reply(relay_mod, broker) -> None:  # noqa: F811
    """On an AgentMail seat: the family's reply to another message id is the email's answer, so no bound offer."""
    mod = relay_mod[0]
    _turn("s-agentmail")
    assert _calls(mod, "s-agentmail", READ, N - 1) == [None] * (N - 1)
    reply = "mcp_agentmail_reply_to_message"
    assert _calls(mod, "s-agentmail", reply, args={"message_id": "earlier-in-thread"}) == [None]
    assert _calls(mod, "s-agentmail", READ, 3) == [None] * 3
    assert _rows(broker["db"]) == [] and broker["calls"] == []


def test_a_send_to_someone_else_is_an_act_and_starts_the_count_again(relay_mod, broker) -> None:  # noqa: F811
    mod = relay_mod[0]
    _turn("s-told")
    for _ in range(3):
        assert _calls(mod, "s-told", READ, N - 1) == [None] * (N - 1)
        assert _calls(mod, "s-told", NEW_MAIL, args={"to": [ADJUSTER]}) == [None]
    assert _rows(broker["db"]) == [] and broker["calls"] == []


def test_a_class_less_drafting_ask_handed_on_a_whole_email_seat_sends_nothing(
    relay_mod,  # noqa: F811
    broker,
    monkeypatch,
) -> None:
    """Review 2 of #4846: a drafting ask naming none of the listed documents, handed over on a seat whose option
    gives the workspace the whole email, is the workspace's to answer: the drafting tool's real answer (no class,
    through the real broker's intake) holds the seat's reply, and nothing is sent from the seat."""
    mod, _d1, sent = relay_mod
    work_kinds = load_plugin("hermes-smd-tasks")
    origin = _turn("s-classless")

    def submit(envelope):
        assert (
            envelope["document_class"] == "motion_in_limine"
        )  # sent as asked; the broker reads it
        _hand_request_row(broker["db"])
        return task_intake.handed_answer()

    client = type("C", (), {"drafting_submit": staticmethod(submit)})()
    monkeypatch.setattr(work_kinds.drafting, "TasksBrokerClient", lambda *a, **k: client)
    monkeypatch.setattr(work_kinds.drafting, "_origin", lambda *a, **k: origin)
    args = {
        "matter_id": "m-invented",
        "matter_number": NUMBER,
        "document_class": "motion_in_limine",
    }
    answer = json.loads(work_kinds.drafting.drafting_task_submit(args, session_id="s-classless"))
    assert answer["say"] == "none" and answer["instruction"] == whole_email.INSTRUCTION, answer
    assert whole_email.with_workspace(GRAPH)
    (refused,) = _calls(mod, "s-classless", SEND)
    assert refused == {"action": "block", "message": whole_email.SEND_REFUSAL}
    assert mod._deliver_text_reply("s-classless", CLOSING, origin=origin) == "with_workspace"
    assert sent == []


def test_a_plain_copy_request_is_done_and_answered_in_its_own_turn(relay_mod, broker) -> None:  # noqa: F811
    """Nothing is handed over: the copy and the reply both run, and no row opens."""
    mod = relay_mod[0]
    _turn("s-plain")
    copied = {"matter_id": "m-31", "file_ids": ["f-7"], "folder_id": "d-2"}
    assert _calls(mod, "s-plain", "mcp_smokeball_copy_files_to_folder", args=copied) == [None]
    assert _calls(mod, "s-plain", SEND) == [None]
    whole_email.end_of_turn(
        inbound.SESSION_INBOUND_ORIGIN.bound_this_turn("s-plain"), lambda _e: True
    )
    assert _rows(broker["db"]) == [] and broker["calls"] == []
