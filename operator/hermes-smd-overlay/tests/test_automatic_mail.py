"""Automatic mail (an out-of-office, a list mailing) never becomes a request.

* ``shared.automatic_mail.is_automatic``: the standard headers only;
* the webhook router drops such a delivery before any turn, request card or
  hand-over row, and writes one ``WEBHOOK_SUPPRESSED`` row; a person's email
  still routes and is indexed;
* the Graph poller reads each new message's own headers and marks it, and a
  poller whose header read fails or is absent forwards exactly as before.

Every address, id and subject here is invented.
"""

from __future__ import annotations

import json

import pytest

from shared import automatic_mail
from shared import msgraph_poller as mp
from shared import request_index as ri
from tests.test_inbound import _signed_kwargs
from tests.test_msgraph_poller import _FakeClient, _Forwarder, _poller, _raw
from tests.test_request_cards import _mail, _rostered_router


@pytest.fixture(autouse=True)
def _baseline_before_fixture_mail(monkeypatch):
    """The fixture mail is dated before "now": pin the poller's cursorless
    baseline before it, as tests/test_msgraph_poller.py does."""
    monkeypatch.setattr(mp, "_baseline_now", lambda: "2026-01-01T00:00:00Z")


# ---------------------------------------------------------------------------
# the function
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({"Auto-Submitted": "auto-replied"}, True),
        ({"auto-submitted": "Auto-Generated"}, True),
        ({"AUTO-SUBMITTED": "  auto-notified  "}, True),
        ({"Auto-Submitted": "no"}, False),
        ({"Auto-Submitted": " NO "}, False),
        ({"Auto-Submitted": ""}, False),
        ({"Precedence": "bulk"}, True),
        ({"precedence": " Junk "}, True),
        ({"PRECEDENCE": "auto_reply"}, True),
        ({"Precedence": "list"}, False),
        ({"Precedence": "first-class"}, False),
        # Asks recipients not to auto-reply; Outlook puts it on mail people write.
        ({"X-Auto-Response-Suppress": "All"}, False),
        ([{"name": "Auto-Submitted", "value": "auto-replied"}], True),
        ([{"name": "precedence", "value": "BULK"}], True),
        ({"Auto-Submitted": ["auto-replied"]}, True),
        # a normal human reply's headers
        (
            [
                {"name": "From", "value": "Colleague <colleague@firm.example>"},
                {"name": "Subject", "value": "RE: the file"},
                {"name": "In-Reply-To", "value": "<a1@firm.example>"},
                {"name": "Thread-Index", "value": "AQHabc"},
            ],
            False,
        ),
        # absent or unreadable header sets: no verdict, today's behavior
        (None, False),
        ({}, False),
        ([], False),
        ("Auto-Submitted: auto-replied", False),
        ([{"name": None, "value": "auto-replied"}, "junk"], False),
    ],
)
def test_is_automatic(headers, expected) -> None:
    assert automatic_mail.is_automatic(headers) is expected


# ---------------------------------------------------------------------------
# the router: the one drop, both connectors
# ---------------------------------------------------------------------------


def _suppressed(fake) -> list[dict]:
    rows = []
    for _sql, params in fake.calls:
        if "WEBHOOK_SUPPRESSED" in params:
            rows.extend(json.loads(p) for p in params if isinstance(p, str) and p.startswith("{"))
    return rows


def test_router_drops_an_agentmail_out_of_office_and_routes_a_person(tmp_path, monkeypatch) -> None:
    mod = _rostered_router(tmp_path, monkeypatch)
    fake = mod._D1_CLIENT
    ooo = mod.on_pre_gateway_dispatch(
        **_signed_kwargs(
            _mail(
                "Colleague <colleague@firm.example>",
                "m-ooo",
                headers={"Auto-Submitted": "auto-replied"},
            ),
            event_id="e1",
        )
    )
    assert ooo == {"action": "skip"}
    assert ri.read_requests(0) == []
    assert _suppressed(fake) == [
        {"reason": "automatic_mail", "source": "agentmail", "message_id": "m-ooo"}
    ]

    person = mod.on_pre_gateway_dispatch(
        **_signed_kwargs(_mail("Colleague <colleague@firm.example>", "m-person"), event_id="e2")
    )
    assert person is not None and person.get("action") != "skip"
    assert [r["vendor_message_id"] for r in ri.read_requests(0)] == ["m-person"]
    assert len(_suppressed(fake)) == 1


def _graph_router(tmp_path, monkeypatch):
    mod = _rostered_router(tmp_path, monkeypatch)
    (tmp_path / "customer.yaml").write_text(
        "customer_id: acme\n"
        "scope:\n  inbound_allow_from:\n    - colleague@firm.example\n"
        "webhook_triggers:\n"
        "  - source: msgraph\n    event_type: message.received\n"
        "    skill: triage_inbox\n    persona: assistant\n"
    )
    return mod


def _through_poller(tmp_path, headers, *, mid: str):
    """What the Graph poller forwards for one new message whose own headers are
    ``headers`` (an exception instance is raised by the header read)."""

    class _Client(_FakeClient):
        def get_message_headers(self, message_id):
            assert message_id == mid
            if isinstance(headers, Exception):
                raise headers
            return headers

    client = _Client(
        "op@client.example", [([_raw(mid, "colleague@firm.example")], "delta-1", False)]
    )
    fwd = _Forwarder()
    poller = _poller(tmp_path, client, fwd)
    assert poller._ready() is True
    assert poller.poll_once() == 1
    return json.loads(fwd.posts[0]["body"])


def test_graph_list_mailing_marked_by_the_poller_is_dropped_by_the_router(
    tmp_path, monkeypatch
) -> None:
    """A variation the fix was not built from: a list mailing with only
    ``Precedence: bulk``, in Graph's name/value form, end to end."""
    payload = _through_poller(tmp_path, [{"name": "PRECEDENCE", "value": " Bulk "}], mid="g-list")
    assert payload["inbound_message"]["auto_submitted"] is True
    mod = _graph_router(tmp_path, monkeypatch)
    assert mod.on_pre_gateway_dispatch(**_signed_kwargs(payload, event_id="g1")) == {
        "action": "skip"
    }
    assert ri.read_requests(0) == []
    assert _suppressed(mod._D1_CLIENT)[0]["reason"] == "automatic_mail"


def test_graph_person_is_unchanged_end_to_end(tmp_path, monkeypatch) -> None:
    human = [{"name": "Subject", "value": "RE: the file"}]
    payload = _through_poller(tmp_path, human, mid="g-person")
    assert "auto_submitted" not in payload["inbound_message"]
    mod = _graph_router(tmp_path, monkeypatch)
    result = mod.on_pre_gateway_dispatch(**_signed_kwargs(payload, event_id="g2"))
    assert result is not None and result.get("action") != "skip"
    assert [r["vendor_message_id"] for r in ri.read_requests(0)] == ["g-person"]
    assert _suppressed(mod._D1_CLIENT) == []


@pytest.mark.parametrize("headers", [None, OSError("graph down"), "not a list"])
def test_unreadable_graph_headers_forward_exactly_as_before(tmp_path, headers) -> None:
    payload = _through_poller(tmp_path, headers, mid="g-x")
    assert "auto_submitted" not in payload["inbound_message"]


def test_a_client_without_the_header_read_forwards_exactly_as_before(tmp_path) -> None:
    client = _FakeClient(
        "op@client.example", [([_raw("g-old", "colleague@firm.example")], "d", False)]
    )
    fwd = _Forwarder()
    poller = _poller(tmp_path, client, fwd)
    assert poller._ready() is True
    assert poller.poll_once() == 1
    assert "auto_submitted" not in json.loads(fwd.posts[0]["body"])["inbound_message"]


def test_the_delta_select_is_unchanged() -> None:
    """Headers are read per message, never by widening the delta select (a
    rejected field would stop the inbound; a changed one restarts every cursor)."""
    assert "internetMessageHeaders" not in mp.msgraph_client.DELTA_SELECT
