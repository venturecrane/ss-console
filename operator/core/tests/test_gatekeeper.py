"""The Gatekeeper's door: what it admits, what it refuses, and who it says sent it.

Each refusal below is one change made to a delivery that is admitted without it, so a check that stopped looking at
that one thing fails here by name."""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import time
from types import SimpleNamespace
from typing import Any

import pytest
from core.gatekeeper import (
    admission,
    forward_signature,
    gate_trigger_exclusions,
    gate_trigger_throttle,
    listener,
    replay,
)
from core.gatekeeper.delivery import Delivery

KEY = b"a test key of no account"
SVIX_SECRET = "whsec_" + base64.b64encode(KEY).decode()
SECRET = "a test secret of no account"
CLIENT_ID = "client-1"
EMAIL = {
    "event_type": "message.received",
    "message": {"message_id": "m-1", "from": "Dana <dana@office.example>", "to": ["ops@office.example"], "text": "hi"},
}
BODY = json.dumps(EMAIL).encode()
TICKS_TO_1970 = 62_135_596_800


@pytest.fixture(autouse=True)
def _own_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(admission, "HANDLED", replay.HandledIds())
    monkeypatch.setenv("WEBHOOK_SMOKEBALL_CLIENT_ID", CLIENT_ID)


def agentmail(*, age: float = 0, sent: bytes | None = None, **changed: str) -> admission.VendorMessage:
    stamp = str(int(time.time() - age))
    mac = hmac.new(KEY, b"id-1." + stamp.encode() + b"." + BODY, hashlib.sha256).digest()
    headers = {"svix-id": "id-1", "svix-timestamp": stamp, "svix-signature": "v1," + base64.b64encode(mac).decode()}
    headers.update({name.replace("_", "-"): value for name, value in changed.items()})
    return admission.VendorMessage("agentmail", headers, BODY if sent is None else sent, SVIX_SECRET)


def smokeball(*, age: float = 0, request_id: str = "req-1", **changed: str) -> admission.VendorMessage:
    stamp = str(int((time.time() - age + TICKS_TO_1970) * 10_000_000))
    mac = hmac.new(SECRET.encode(), f"{stamp}|{request_id}|{CLIENT_ID}".encode(), hashlib.sha256).hexdigest()
    headers = {"Timestamp": stamp, "RequestId": request_id, "Signature": mac, **changed}
    return admission.VendorMessage("smokeball", headers, b"{}", SECRET)


VENDORS: list[tuple[str, Any, bool]] = [
    ("agentmail, as sent", lambda: agentmail(), True),
    ("agentmail, just inside the tolerance", lambda: agentmail(age=295), True),
    (
        "agentmail, one of several signatures",
        lambda: agentmail(svix_signature=f"v1,no {_signature(agentmail())}"),
        True,
    ),
    ("agentmail, too old", lambda: agentmail(age=310), False),
    ("agentmail, from the future", lambda: agentmail(age=-310), False),
    ("agentmail, no id", lambda: agentmail(svix_id=""), False),
    ("agentmail, another id", lambda: agentmail(svix_id="id-2"), False),
    ("agentmail, no time", lambda: agentmail(svix_timestamp=""), False),
    ("agentmail, no signature", lambda: agentmail(svix_signature=""), False),
    ("agentmail, another signature", lambda: agentmail(svix_signature="v1,bm8="), False),
    ("agentmail, an unknown version", lambda: agentmail(svix_signature="v2" + _signature(agentmail())[2:]), False),
    ("agentmail, a changed body", lambda: agentmail(sent=BODY + b" "), False),
    ("smokeball, as sent", lambda: smokeball(), True),
    ("smokeball, too old", lambda: smokeball(age=310), False),
    ("smokeball, from the future", lambda: smokeball(age=-310), False),
    ("smokeball, no id", lambda: smokeball(RequestId=""), False),
    ("smokeball, another id", lambda: smokeball(RequestId="req-2"), False),
    ("smokeball, no time", lambda: smokeball(Timestamp=""), False),
    ("smokeball, no signature", lambda: smokeball(Signature=""), False),
    ("smokeball, another signature", lambda: smokeball(Signature="0" * 64), False),
]


def _signature(message: admission.VendorMessage) -> str:
    return message.headers["svix-signature"]


@pytest.mark.parametrize(("make", "admitted"), [v[1:] for v in VENDORS], ids=[v[0] for v in VENDORS])
def test_what_a_vendor_sends(make: Any, admitted: bool) -> None:
    genuine, _sender = admission.admit(make())
    assert bool(genuine) is admitted
    assert genuine.refusal == ("" if admitted else "invalid signature")


def test_nothing_verifies_without_our_own_client_id(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WEBHOOK_SMOKEBALL_CLIENT_ID")
    assert not admission.admit(smokeball()).genuine


def test_a_handled_id_is_refused_and_one_not_yet_handled_is_not() -> None:
    """The vendor's retry of a delivery we could not forward is the only copy of it, so verifying does not use it up."""
    message = smokeball()
    assert admission.admit(message).genuine
    assert admission.admit(message).genuine
    message.handled("req-1")
    assert not admission.admit(message).genuine
    assert admission.admit(smokeball(request_id="req-2")).genuine


def test_a_handled_id_outlives_its_signature_and_is_then_forgotten() -> None:
    memory = replay.HandledIds()
    memory.record("old", now=1000)
    assert memory.seen("old", now=1000 + 301)
    memory.record("new", now=1000 + 361)
    assert list(memory.expiry) == ["new"]


def test_genuine_never_says_the_person_named_wrote_it() -> None:
    """The vendor signed it, and nothing in it shows that the address is its sender's."""
    genuine, sender = admission.admit(agentmail())
    assert genuine and sender.address == "dana@office.example"
    assert sender.authenticated()[0] is False


@pytest.mark.parametrize("body", [b"", b"not json", b"[]", b"\xff", b'{"message": 1}', b"[" * 100_000])
def test_a_body_that_cannot_be_read_names_no_sender(body: bytes) -> None:
    assert admission.Sender("agentmail", body).address == ""


# The hop from our forwarder to the gateway


def hop(
    *, event_id: str = "e-1", delivery: str = "d-1", arrivals: replay.ReplayCache | None = None, **hook: Any
) -> admission.HopMessage:
    payload = {"source": "msgraph", "event_id": event_id, **hook.pop("payload", {})}
    event = SimpleNamespace(raw_message=payload, message_id=delivery, source=None)
    return admission.HopMessage(
        "msgraph", Delivery({"event": event, **hook}), SECRET, replay.ReplayCache() if arrivals is None else arrivals
    )


def test_one_event_passes_once_and_its_own_retry_passes_again() -> None:
    arrivals = replay.ReplayCache()
    assert admission.admit(hop(arrivals=arrivals)).genuine
    assert admission.admit(hop(arrivals=arrivals)).genuine, "Hermes committed nothing for it, or we would not be asked"
    assert not admission.admit(hop(arrivals=arrivals, delivery="d-2")).genuine
    arrivals.forget_delivery("d-1")
    assert not admission.admit(hop(arrivals=arrivals)).genuine, "the router answered this one itself"
    assert admission.admit(hop(arrivals=arrivals, event_id="e-2", delivery="d-3")).genuine


def test_an_event_with_no_id_is_refused() -> None:
    assert admission.admit(hop(event_id="")).genuine.refusal == "missing event id required for replay protection"


def test_headers_passed_on_are_checked() -> None:
    raw = b'{"event_id":"e-1","source":"msgraph"}'
    good = {k.lower(): v for k, v in forward_signature.forward_headers(raw, SECRET, request_id="r-1").items()}
    assert admission.admit(hop(headers=good, raw_body=raw)).genuine
    assert not admission.admit(hop(headers=good, raw_body=raw + b" ")).genuine
    assert not admission.admit(hop(headers={}, raw_body=raw)).genuine


# The listener, with the gateway's answer given by hand


class Request:
    """What a handler of the listener reads and answers."""

    def __init__(self, path: str, headers: dict[str, str], body: bytes) -> None:
        self.path, self.headers, self.rfile = path, headers, io.BytesIO(body)
        self.said: list[tuple[int, dict]] = []

    def _json(self, status: int, answer: dict) -> None:
        self.said.append((status, answer))


def test_a_delivery_the_gateway_failed_on_is_let_in_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only an answer of yes uses up the vendor's id: its retry is the one copy left of what nobody handled."""
    answers = [500, 202, 202]
    monkeypatch.setattr(listener, "_forward", lambda *_a, **_k: (answers.pop(0), b"{}"))
    monkeypatch.setattr(listener, "_held_back", lambda *_a: None)
    monkeypatch.setattr(listener, "_route_served", lambda _route: True)
    monkeypatch.setenv("WEBHOOK_SECRET_SMOKEBALL", SECRET)
    sent: list[int] = []
    monkeypatch.setattr(listener, "_send", lambda _h, status, *_a, **_k: sent.append(status))
    headers = {**smokeball().headers, "Content-Length": "2"}
    for _ in range(3):
        request = Request("/webhooks/smokeball", headers, b"{}")
        listener._vendor_delivery(request)
        sent += [status for status, _answer in request.said]
    assert sent == [500, 202, 401]


@pytest.mark.parametrize(("length", "read"), [(1_048_576, True), (1_048_577, False)])
def test_the_largest_body_it_reads(length: int, read: bool) -> None:
    request = Request("/webhooks/agentmail", {"Content-Length": str(length)}, b"x")
    assert (listener._read_body(request) is not None) is read
    assert request.said == ([] if read else [(413, {"error": "payload too large"})])


def test_two_excluded_ids_name_the_top_one_and_the_cooldown_follows_the_matter() -> None:
    """Top level first for an exclusion, the changed matter first for a cooldown: the two orders are not one."""
    both = {"type": "matter.updated", "id": "Top", "userId": "Who", "payload": {"id": "Under", "userId": "Else"}}
    body, key = json.dumps(both).encode(), ("smokeball", "matter.updated")

    def held(**ids: set[str]) -> str | None:
        rule = {"matters": frozenset(), "actors": frozenset(), **{kind: frozenset(ids[kind]) for kind in ids}}
        return gate_trigger_exclusions.check_excluded(route="smokeball", body=body, exclusions={key: rule})

    assert held(matters={"top", "under"}) == "excluded-matter:top"
    assert held(matters={"under"}) == "excluded-matter:under"
    assert held(actors={"who", "else"}) == "excluded-actor:who"
    throttle = gate_trigger_throttle.TriggerThrottle()
    asked = [throttle.check(route="smokeball", body=body, throttles={key: 60}, now=now) for now in (0.0, 1.0)]
    assert asked == [None, "trigger-cooldown:under"]
