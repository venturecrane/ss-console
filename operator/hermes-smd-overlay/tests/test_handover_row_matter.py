"""A handed request row carries the matter the Operator's own turn settled. Every value is invented.

The defect: a reply that could not give the person what they asked opened a handed request row for the
workspace with no matter, even when the turn had settled one (``matter_gate.matter_ref_for``), because the
matter was resolved only after the owed row was written, and only for the audit row. The workspace's
``handover_return.read_row`` reads the matter from the row's envelope, so the runner's agent got no
matter files. The no-reply route had the same gap. Driven here through the reply plugin's real send path,
the request cards' real tick and one real broker (``Broker.handle``, its tables), and read back the way the
workspace reads a row. The seat's matter is its inference, so the workspace reads it apart
(``inferred_matter_id``) and confirms it before anything is prepared from or filed on it.
"""

from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

from shared import matter_binding
from shared import request_cards as rc
from shared import request_index as ri
from shared import smd_owed as owed_client
from tests.test_reply import (  # noqa: F401 - relay_mod is a fixture
    _draft,
    _record_origin,
    relay_mod,
)
from tests.test_request_cards import NOW, _epoch, _Ledger, _Poster

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import handover_return  # noqa: E402 - after the operator tree is on the path
from workspace_broker.tests import broker_kit  # noqa: E402 - the same

LOOK_INTO = "Thanks Greg.\n\nLet me look into that. I'll reply in this thread."
GREG = "greg@whitfield.example"
M_A = "7f3c1e2a-0b4d-4e5f-9a8b-1c2d3e4f5a6b"
M_B = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
NUM_A = "2031-PI-417"


@pytest.fixture
def broker(monkeypatch, tmp_path):
    """One real broker the seat client reaches, with the workspace handed request reasons on."""
    proofs = tmp_path / "proofs"
    proofs.mkdir()
    (proofs / "lane-proofs.yaml").write_text(
        "schema: 1\nlanes: {}\nrevoked: []\nhandover_reasons:\n  - could_not_reply\n  - no_reply\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("SMD_KIND_PROOFS_DIR", str(proofs))
    found = broker_kit._broker(tmp_path / "broker")
    monkeypatch.setattr(owed_client, "_request", lambda payload: broker_kit._call(found, **payload))
    matter_binding._reset_for_tests()
    yield found
    matter_binding._reset_for_tests()


def _row(broker) -> dict:
    """The one handed request row, read the way the workspace reads it."""
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        (owed_id,) = [r[0] for r in conn.execute("SELECT id FROM smd_owed WHERE reason != ''")]
    finally:
        conn.close()
    return handover_return.read_row(broker.audit_db_path, owed_id)


def _could_not(mod, text: str = LOOK_INTO) -> None:
    _record_origin(sender=GREG, message_id="msg_in", inbox_id="inbox_x")
    mod.on_post_tool_call(
        tool_name="agentmail:create_draft", args=_draft([GREG], text=text), session_id="s1"
    )


def test_a_could_not_reply_citing_one_matter_carries_that_matter(
    relay_mod,  # noqa: F811 - the imported fixture
    broker,
) -> None:
    """The session read two matters and the body names one: the row carries the one it names.

    FALSIFIER: pass no matter to ``owe_reply`` in ``_emit_reply_event`` and ``matter_id`` is ""."""
    mod, _d1, sent = relay_mod
    membership = matter_binding.membership_for("s1")
    membership.add(M_A, [GREG], complete=True)
    membership.add_alias(NUM_A, M_A)
    membership.note_content_read(M_A)
    membership.note_content_read(M_B)
    _could_not(
        mod, f"Thanks Greg.\n\nOn {NUM_A}, let me look into that. I'll reply in this thread."
    )
    assert len(sent) == 1
    row = _row(broker)
    assert (row["matter_id"], "matter" in row["envelope"]) == (
        "",
        False,
    )  # a guess until the workspace confirms
    assert row["inferred_matter_id"] == M_A


def test_a_bare_digit_matter_number_cited_to_firm_staff_carries_its_matter(
    relay_mod,  # noqa: F811 - the imported fixture
    broker,
) -> None:
    """The variation the fix was not built from: a firm whose matter numbers are bare digits (found
    only through the session's own number aliases), the reply going to firm staff, who the matter gate
    does not check, and the citation sitting in the reply's last line."""
    mod, _d1, sent = relay_mod
    membership = matter_binding.membership_for("s1")
    membership.add_alias("418209", M_B)
    membership.note_content_read(M_A)
    membership.note_content_read(M_B)
    _could_not(mod, "Thanks Greg.\n\nLet me look into that. I'll reply in this thread on 418209.")
    assert len(sent) == 1
    assert _row(broker)["inferred_matter_id"] == M_B


def test_a_could_not_reply_that_read_one_matter_carries_it(
    relay_mod,  # noqa: F811 - the imported fixture
    broker,
) -> None:
    mod, _d1, sent = relay_mod
    matter_binding.membership_for("s1").note_content_read(M_B)
    _could_not(mod)
    assert len(sent) == 1
    assert _row(broker)["inferred_matter_id"] == M_B


def test_a_could_not_reply_that_read_two_matters_carries_none(
    relay_mod,  # noqa: F811 - the imported fixture
    broker,
) -> None:
    """Two matters read and none named: no matter, never a guess; the row still opens as before."""
    mod, _d1, sent = relay_mod
    matter_binding.membership_for("s1").note_content_read(M_A)
    matter_binding.membership_for("s1").note_content_read(M_B)
    _could_not(mod)
    assert len(sent) == 1
    row = _row(broker)
    assert (row["matter_id"], row["envelope"], row["matter_number"]) == ("", {}, "")
    assert row["reason"] == "could_not_reply"


def test_a_could_not_reply_with_no_matter_anywhere_opens_as_before(
    relay_mod,  # noqa: F811 - the imported fixture
    broker,
) -> None:
    mod, _d1, sent = relay_mod
    _could_not(mod)
    row = _row(broker)
    assert (row["kind"], row["refusal_code"], row["matter_id"]) == (
        "reply_not_fulfilled",
        "looking_into",
        "",
    )


# -- the no-reply route: no session, so the thread's own earlier replies say which matter


THREAD = "conv-invented-1"


def _plant(vid: str, imid: str, minutes_ago: float) -> None:
    ri.record_inbound(
        vendor_message_id=vid,
        internet_message_id=imid,
        sender="paralegal@firm.example",
        subject="Invented request",
        received_at=_epoch(minutes_ago),
        thread_ref=THREAD,
    )


def _tick(ledger: _Ledger) -> _Poster:
    poster = _Poster()
    rc.send_due_cards(
        slug="pilot",
        key="k3y",
        url=rc.card_url("https://smd.services/api/internal/heartbeat"),
        audit_db_path=str(ledger.path),
        post_fn=poster,
        store=rc.CardStore(),
        now_fn=lambda: NOW.timestamp(),
        monotonic_fn=lambda: 0.0,
    )
    return poster


def test_a_no_reply_request_in_a_thread_whose_reply_named_one_matter_carries_it(
    broker, tmp_path
) -> None:
    """FALSIFIER: drop ``matters`` from ``no_reply_handover.offer`` and ``matter_id`` is ""."""
    ledger = _Ledger(tmp_path / "audit.db")
    _plant("graph-earlier-1", "<CAearlier1@mail.firm.example>", 300)
    ledger.reply(290, vid="graph-earlier-1", matter_ref=M_A)
    _plant("graph-later-1", "<CAlater1@mail.firm.example>", 45)
    poster = _tick(ledger)
    assert [c for c in poster.calls if c[2]["kind"] == "no_reply"] == []
    row = _row(broker)
    assert (row["reason"], row["inferred_matter_id"]) == ("no_reply", M_A)


def test_a_no_reply_request_in_a_thread_naming_two_matters_carries_none(broker, tmp_path) -> None:
    ledger = _Ledger(tmp_path / "audit.db")
    _plant("graph-earlier-1", "<CAearlier1@mail.firm.example>", 300)
    _plant("graph-earlier-2", "<CAearlier2@mail.firm.example>", 200)
    ledger.reply(290, vid="graph-earlier-1", matter_ref=M_A)
    ledger.reply(190, vid="graph-earlier-2", matter_ref=M_B)
    _plant("graph-later-1", "<CAlater1@mail.firm.example>", 45)
    _tick(ledger)
    row = _row(broker)
    assert (row["reason"], row["matter_id"], row["envelope"]) == ("no_reply", "", {})


def test_a_malformed_matter_still_opens_the_row_with_no_matter(broker) -> None:
    """The person was told the Operator will reply: a matter the broker cannot take as {id, number} leaves the
    row without a matter, never unrecorded."""
    for n, bad in enumerate(
        ({"id": "has space"}, {"number": "2031-PI-417"}, {"id": M_A, "extra": "x"}, "m-1")
    ):
        ref = f"<CAbad{n}@mail.firm.example>"
        got = broker_kit._call(
            broker, action="smd_owed_record", kind="request_no_reply", request_ref=ref, matter=bad
        )
        assert got["handed"] is True
    conn = sqlite3.connect(broker.audit_db_path)
    try:
        ids = [r[0] for r in conn.execute("SELECT id FROM smd_owed WHERE reason != ''")]
    finally:
        conn.close()
    assert len(ids) == 4
    assert all(handover_return.read_row(broker.audit_db_path, i)["matter_id"] == "" for i in ids)


@pytest.mark.parametrize("ending", ["reply", "none"])
def test_a_turn_still_copying_after_its_look_into_reply_holds_the_workspace_until_it_ends(
    relay_mod,  # noqa: F811 - the imported fixture
    broker,
    tmp_path,
    ending: str,
) -> None:
    """The reply is the turn's first call, so nothing finished before it; the turn may end with text or without.

    FALSIFIER: drop the mark in ``turn_over.owe_reply`` or the clearing in ``turn_over.note`` and a mark below is wrong."""
    mod, _d1, _sent = relay_mod
    with (tmp_path / "proofs" / "lane-proofs.yaml").open("a", encoding="utf-8") as proofs:
        proofs.write("  - request\nhandover_options:\n  - whole_email\n")
    mod.turn_over._ACTED.clear()
    _record_origin(sender=GREG, message_id="msg_in", inbox_id="inbox_x")
    reply = {"tool_name": "agentmail:create_draft", "args": _draft([GREG], text=LOOK_INTO)}
    mod.on_pre_tool_call(session_id="s1", **reply)
    mod.on_post_tool_call(session_id="s1", **reply)
    assert _row(broker)["seat_turn_open"] is True
    copy = {"tool_name": "mcp_smokeball_copy_files_to_folder", "args": {"matter_id": M_A}}
    assert mod.on_pre_tool_call(session_id="s1", **copy) is None  # the turn's own acts go on
    mod.on_post_tool_call(session_id="s1", **copy)
    assert _row(broker)["seat_turn_open"] is True
    if ending == "reply":
        mod.on_post_llm_call(session_id="s1", assistant_response="Done.", user_message="")
    mod.on_turn_end(session_id="s1", completed=ending == "reply", failed=ending == "none")
    assert _row(broker)["seat_turn_open"] is False and not mod.turn_over._OWED


def test_a_reply_sent_after_its_turn_ended_marks_nothing(relay_mod, broker) -> None:  # noqa: F811
    """A held reply released by the sweep: no turn's end is left to clear a mark."""
    mod, _d1, _sent = relay_mod
    mod.turn_over._ACTED.clear()
    sent = {
        "in_reply_to": "msg_in",
        "could_not": "looking_into",
        "recipient": GREG,
    }
    mod.turn_over.owe_reply("REPLY_SENT", sent, matter=None)
    assert _row(broker)["seat_turn_open"] is False and not mod.turn_over._OWED
