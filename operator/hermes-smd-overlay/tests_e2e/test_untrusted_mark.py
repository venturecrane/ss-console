"""A stranger's email is marked untrusted, and nobody else's is, however many run at
once and however long each waits (2026-12-16: 3 of 9 mixed batches swapped the mark).

The pinned Hermes gateway and the real poller, on ``test_email_exactly_once.py``'s rig.
"""

from __future__ import annotations

import http.client
import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from core.gatekeeper import forward_signature

from shared import msgraph_poller
from tests_e2e.test_email_exactly_once import ADMIN, SECRET, STAFF, _Rig
from webhook_gate import _stamp_source

STRANGER = "someone@elsewhere.example"


class Watched(_Rig):
    """The rig, and what each turn knew (``_watched_peer.py``)."""

    PEER = "_watched_peer.py"

    def known(self) -> dict[str, dict]:
        lines = (self.home / "turns.jsonl").read_text().splitlines()
        return {turn["email"][0]: turn for turn in map(json.loads, lines)}


@pytest.fixture
def rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Watched]:
    made = Watched(tmp_path, monkeypatch)
    yield made
    made.stop()


def _marked(rig: Watched) -> dict[str, tuple[bool, bool]]:
    return {name: (turn["tainted"], turn["fenced"]) for name, turn in rig.known().items()}


def test_twenty_mixed_batches_never_swap_the_mark(
    rig: Watched, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(msgraph_poller, "_FORWARD_TIMEOUT_S", 30.0)  # as on a seat
    rig.start()
    want = {}
    for n in range(20):
        # Either may come first, and nothing waits for the batch before.
        pair = [(f"colleague{n}", STAFF if n % 4 else ADMIN), (f"stranger{n}", STRANGER)]
        for name, sender in pair if n % 2 else reversed(pair):
            rig.mail.add(name, sender)
            want[name] = (sender == STRANGER, sender == STRANGER)
        assert rig.poller.poll_once() == 2
    rig.settled(40)
    assert _marked(rig) == want


def test_a_stranger_that_waited_hours_for_its_turn_is_still_marked(rig: Watched) -> None:
    rig.extra = {"late": True}
    rig.mail.add("stranger", STRANGER)
    rig.mail.add("colleague", STAFF)
    rig.start()
    assert rig.poller.poll_once() == 2
    rig.settled(2)
    assert _marked(rig) == {"stranger": (True, True), "colleague": (False, False)}


def _agentmail(rig: Watched, name: str, sender: str, dmarc: str = "pass") -> None:
    """The gate's forward of one AgentMail webhook, signed as it signs it."""
    domain = sender.rpartition("@")[2]
    message = {
        "message_id": f"<{name}@mail.example>",
        "inbox_id": "seat@agentmail.example",
        "thread_id": f"conv-{name}",
        "from": sender,
        "subject": f"Request {name}",
        "text": f"Please handle {name}.",
        "authentication_results": {"dmarc": dmarc, "dmarc_domain": domain},
    }
    payload = {"event_type": "message.received", "message": message}
    delivery = f"msg_{name}"
    body = _stamp_source(json.dumps(payload).encode(), "agentmail", event_id=delivery)
    conn = http.client.HTTPConnection("127.0.0.1", rig.port, timeout=30)
    headers = forward_signature.forward_headers(body, SECRET, request_id=delivery)
    conn.request("POST", "/webhooks/agentmail", body=body, headers=headers)
    assert conn.getresponse().status == 202
    conn.close()


def test_agentmail_turns_keep_their_own_standing(rig: Watched) -> None:
    """The other mail route, whose delivery id is the vendor's own: a colleague still
    has a name to reply to, and one who only claims a colleague's address has none."""
    rig.start()
    for name, sender, dmarc in (
        ("colleague", STAFF, "pass"),
        ("stranger", STRANGER, "pass"),
        ("forged", ADMIN, "fail"),
    ):
        _agentmail(rig, name, sender, dmarc)
    rig.settled(3)
    stands = {n: (t["sender"], t["tainted"], t["fenced"]) for n, t in rig.known().items()}
    assert stands == {
        "colleague": (STAFF, False, False),
        "stranger": (STRANGER, True, True),
        "forged": (None, True, True),
    }
