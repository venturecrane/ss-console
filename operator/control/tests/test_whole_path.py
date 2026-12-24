"""From a client's email to the filed document and the one reply, through every part that is there (whole_world.py)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from control import live
from control.coordinator import read
from control.live import switch, waiting
from control.tests.live_world import ADMIN, GRAPH_ID, IMID, author
from control.tests.whole_world import NAME, Whole, paper, ready
from control.tests.workspace_world import lay
from control.tests.world import MATTER, Killed, said


def arrivals(w: Whole) -> list[dict[str, Any]]:
    """The audit log's rows of an email's arrival that the control wrote."""
    with sqlite3.connect(w.seat.broker.audit_db_path) as conn:
        rows = conn.execute("SELECT metadata FROM audit_log WHERE action_type = 'INBOUND_RECEIVED'").fetchall()
    return [said for (m,) in rows if (said := json.loads(m)).get("surface") == "control"]


def ends(w: Whole) -> list[str | None]:
    """How each record ended, in order; None for one still open."""
    store = live.store(w.seat.home)
    ended = [read.closed(store, r.id) for r in read.requests(store)]
    return [e.why if e else None for e in ended]


def test_a_request_for_a_document_is_filed_once_and_answered_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = Whole(tmp_path, monkeypatch, lay(), ready("blue", GRAPH_ID))
    w.seat.turn_on()
    w.run()
    assert w.seat.practice.where() == [(MATTER, "Outgoing", NAME)]
    assert w.filed() == [paper("blue")] and w.seat.practice.uploads == 1
    (reply,) = w.replies()
    assert f"{NAME} is in Outgoing." in reply
    assert ends(w) == ["delivered"] and w.seat.request().state == "closed"
    assert len(arrivals(w)) == 1 and w.seat.woken.emails == []
    told = waiting.told()
    assert told is not None and told["requests"] == []  # nothing for SMD to look at


def test_a_change_to_it_is_a_new_version_of_the_same_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Whole(tmp_path, monkeypatch, lay(), ready("blue", GRAPH_ID), lay(), ready("red", "m-2", again=True))
    w.seat.turn_on()
    w.run()
    w.email("m-2", "Make them red, please.")
    w.run()
    assert ends(w) == ["delivered", "delivered"], (w.said, [t[-700:] for t in w.lead.told[2:]])
    assert w.seat.practice.where() == [(MATTER, "Outgoing", NAME)] and w.filed() == [paper("red")]
    assert w.seat.practice.uploads == 2 and len(w.replies()) == 2


def test_a_plain_question_is_the_operators_and_nothing_reaches_the_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = Whole(tmp_path, monkeypatch)
    w.seat.turn_on()
    w.seat.reader.says = [said("question")]
    w.run(3)
    assert w.seat.poll() == "forward" and w.seat.request().state == "with_operator"
    meta = json.dumps({"in_reply_to": GRAPH_ID, "sent_message_id": "OWN"})
    w.seat.broker.ledger.append({"action_type": "REPLY_SENT", "actor": "operator", "metadata": meta})
    w.run(4)
    assert ends(w) == ["answered"] and not w.lead.told and set(w.verbs) == {"offers"}
    assert w.replies() == [] and w.filed() == []


def test_an_out_of_office_answer_makes_no_request(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Whole(tmp_path, monkeypatch)
    w.seat.box.message["internetMessageHeaders"] = [{"name": "Auto-Submitted", "value": "auto-replied"}]
    w.seat.turn_on()
    w.run(4)
    assert ends(w) == ["not_a_request"] and w.seat.reader.asked == []  # known by its head: no paid read
    assert not w.lead.told and set(w.verbs) == {"offers"}
    assert w.replies() == [] and w.filed() == [] and arrivals(w) == []


def test_what_the_checklist_sends_back_is_done_again_and_filed_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = Whole(tmp_path, monkeypatch, lay(), ready("grey", GRAPH_ID), ready("blue", GRAPH_ID))
    w.seat.turn_on()
    w.run()
    assert len(w.lead.told) == 3 and "it is grey" in w.lead.told[2]
    assert len(w.reader.asked) == 1  # the Supervisor read the work once, when the Checklist had no more to say
    assert w.filed() == [paper("blue")] and w.seat.practice.uploads == 1
    assert len(w.replies()) == 1 and ends(w) == ["delivered"]


# -- killed at every step ------------------------------------------------------------------------------------------

SHARDS = 8


def _whole(tmp: Path, monkeypatch: pytest.MonkeyPatch) -> Whole:
    def again(home: Path, words: str) -> dict[str, Any]:
        """The Lead does what the folder calls for, whichever run this is."""
        done = (home / "library").is_dir()
        got = (ready("blue", GRAPH_ID) if done else lay())(home, words)
        assert got is not None
        return got

    w = Whole(tmp, monkeypatch, *[again] * 12)
    w.seat.turn_on()
    return w


@pytest.mark.parametrize("shard", range(SHARDS))
def test_killed_at_any_step_it_is_filed_once_and_answered_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shard: int
) -> None:
    """Every call that crosses to the mailbox, the practice system, the workspace, the Lead and the check, each both
    before it is made and after it was: the seat and the workspace go down there together and come back."""
    probe = _whole(tmp_path / "probe", monkeypatch)
    probe.run()
    places = probe.fuse.passed
    assert ends(probe) == ["delivered"] and places > 60
    for n in range(shard, places, SHARDS):
        with monkeypatch.context() as m:
            w = _whole(tmp_path / str(n), m)
            w.fuse.left = n
            try:
                w.run()
            except Killed:
                w.restart()
            w.run(20)
            assert ends(w) == ["delivered"], (n, w.said, w.seat.request())
            assert w.filed() == [paper("blue")] and w.seat.practice.uploads == 1, n
            assert len(w.replies()) == 1, n
            assert len(arrivals(w)) == 1, n


# -- off, and shadow -----------------------------------------------------------------------------------------------


def _polled(folder: Path, monkeypatch: pytest.MonkeyPatch, taken: Any = None) -> list[bytes]:
    """What the seat's own poller posts to the Operator's gateway for the email."""
    from shared import msgraph_poller, request_control

    folder.mkdir()
    raw = {
        "id": GRAPH_ID, "conversationId": "CONV-1", "from": {"emailAddress": {"address": ADMIN}},
        "toRecipients": [{"emailAddress": {"address": "desk@seat.example"}}], "subject": "A request",
        "body": {"contentType": "text", "content": "Please draft it."}, "receivedDateTime": "2026-07-24T10:00:00Z",
        "internetMessageId": IMID,
    }  # fmt: skip
    client = type("C", (), {"mailbox": "desk@seat.example", "poll_delta": lambda _s, _at: ([raw], "cursor", False)})()
    connector = {"adapter": "msgraph", "backend": "mcp:mail", "enabled": True}
    (folder / "customer.yaml").write_text(json.dumps({"customer_id": "acme", "connectors": {"Email": connector}}))
    posts: list[bytes] = []

    def forward(*, body: bytes, **_signed: str) -> int:
        posts.append(body)
        return 202

    with monkeypatch.context() as m:
        m.setattr(msgraph_poller, "_baseline_now", lambda: "2026-01-01T00:00:00Z")
        m.setenv(request_control.ROOT_ENV, str(Path(live.__file__).parents[2]))
        if taken is not None:
            m.setattr(request_control, "taken", taken)
        poller = msgraph_poller.MsGraphPoller(
            signing_secret="invented", yaml_path=str(folder / "customer.yaml"), state_path=str(folder / "state.json"),
            client_factory=lambda: client, forward_fn=forward,
        )  # fmt: skip
        assert poller._ready()
        poller.poll_once()
        poller.poll_once()
    return posts


@pytest.mark.parametrize("ceiling", [None, "off"])
def test_switched_off_the_email_goes_the_older_way_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ceiling: str | None
) -> None:
    from control.live import listed

    def never(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("the control was asked")

    w = Whole(tmp_path / "w", monkeypatch)
    author(w.seat.jobs, ceiling)
    monkeypatch.setattr(listed, "broker", never)
    monkeypatch.setattr(w.seat, "_open", never)
    without = _polled(tmp_path / "without", monkeypatch, taken=lambda _dto: False)  # as before there was a control
    assert len(without) == 1 and _polled(tmp_path / "with", monkeypatch) == without
    w.run(4)
    assert w.seat.calls == {} and w.seat.reader.asked == [] and not w.seat.home.exists()
    assert not (switch.folder() / waiting.NAME).exists() and waiting.told() is None
    assert not w.lead.told and w.replies() == [] and w.filed() == []


def test_in_shadow_the_record_is_kept_and_nothing_goes_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    w = Whole(tmp_path, monkeypatch, lay(), ready("blue", GRAPH_ID))
    author(w.seat.jobs, "shadow")
    w.run()
    assert w.seat.request().control == "shadow" and w.seat.request().intake_class == "work"
    assert w.seat.poll() == "forward" and not w.lead.told and set(w.verbs) == {"offers"}
    assert w.replies() == [] and w.filed() == [] and arrivals(w) == []
    told = waiting.told()
    assert told is not None and told["requests"] == []
