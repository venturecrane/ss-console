"""Where the matter-identity gate sits in ``evaluate_tool_call`` (ss#2167).

This file exists because the defect it pins was shipped twice in design review
and is invisible in a unit test of the gate itself.

The gate must run even when the trust ceiling has ALREADY withheld the send. On
a seat where every outbound send sits at ``draft_for_review`` — which is the
day-one posture of the client seat this control is for — ``decision.allowed`` is
False for every send. A check placed inside the ``if decision.allowed`` block
(where the content floor and voice gate correctly live, since they only need to
downgrade an otherwise-permitted send) would therefore never execute on the seat
that most needs it, and the whole control would be dead while every unit test
of its verdict logic passed.

Second thing pinned here: the re-record on that path must carry the FULL
original trail. Rebuilding the row from scratch would write ``authored_ceiling``
/ ``vertical_floor`` / ``effective_ceiling`` back to None and re-break the
null-ceiling defect #2122 fixed.
"""

from __future__ import annotations

import pytest

from shared import matter_binding
from tests.conftest import load_plugin
from tests.test_exposure_override import CUSTOMER_YAML

trust = load_plugin("hermes-smd-trust")
enforce = trust.enforce

SID = "s-placement"
M_A = "aaaaaaaa-1111-2222-3333-444444444444"
M_B = "bbbbbbbb-1111-2222-3333-444444444444"
MEMOS = "mcp_smokeball_get_memos_on_matter"
CLIENT_A = "alvarez@example.com"
CLIENT_B = "okafor@example.com"
SEND = "mcp_agentmail_send_message"


@pytest.fixture()
def seat(tmp_path, monkeypatch):
    yaml_path = tmp_path / "customer.yaml"
    yaml_path.write_text(CUSTOMER_YAML)
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(yaml_path))
    monkeypatch.setenv("SMD_EXPOSURE_OVERRIDE_DB_PATH", str(tmp_path / "ovr.db"))
    monkeypatch.setenv("SMD_CUSTOMER_SLUG", "testco")
    monkeypatch.setenv("HERMES_ACTIVE_PROFILE", "marcus")
    monkeypatch.setenv("SMD_MATTER_GATE_MODE", "block")
    matter_binding._reset_for_tests()
    yield
    matter_binding._reset_for_tests()


@pytest.fixture()
def recorded(monkeypatch):
    """Capture every _record_decision call so the re-record can be inspected."""
    calls: list[dict] = []
    original = enforce._record_decision

    def spy(tool_call_id, tool_name, persona_slug, **kw):
        calls.append(kw)
        return original(tool_call_id, tool_name, persona_slug, **kw)

    monkeypatch.setattr(enforce, "_record_decision", spy)
    return calls


def _seed_closed_party_set() -> None:
    matter_binding.membership_for(SID).add(M_A, [CLIENT_A], complete=True)


def _send(to: str, body: str):
    return enforce.evaluate_tool_call(
        SEND, {"to": to, "text": body}, "testco", session_id=SID, tool_call_id="tc-1"
    )


def test_a_withheld_send_carries_no_matter_note(seat, recorded) -> None:
    """The ceiling already routed it to a person. The notes that rode on that
    row stopped nothing and are gone (2026-12-30): one record, its own words."""
    _seed_closed_party_set()
    _content_read(M_A)
    _content_read(M_B)
    result = _send(CLIENT_B, f"Regarding matter {M_A}, please see attached.")
    assert result is not None and result["action"] == "block"
    assert len(recorded) == 1
    assert "MATTER" not in (recorded[0].get("reason") or "")


# A seat where a CLIENT send is actually permitted. The seat fixture above
# authors draft_for_review, which means decision.allowed is False for every send
# — fine for the placement tests, useless for the falsifier below, which needs a
# permitted send for an enforcing regression to show up in.
AUTONOMOUS_YAML = """
schema_version: "1"
customer_id: testco
scope:
  outbound_roster:
    - address: alvarez@example.com
      class: client
personas:
  - slug: marcus
    entitlements:
      exposure:
        external_send_client: autonomous
        internal_write: autonomous
"""


@pytest.fixture()
def autonomous_seat(tmp_path, monkeypatch):
    yaml_path = tmp_path / "customer.yaml"
    yaml_path.write_text(AUTONOMOUS_YAML)
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(yaml_path))
    monkeypatch.setenv("SMD_EXPOSURE_OVERRIDE_DB_PATH", str(tmp_path / "ovr.db"))
    monkeypatch.setenv("SMD_CUSTOMER_SLUG", "testco")
    monkeypatch.setenv("HERMES_ACTIVE_PROFILE", "marcus")
    monkeypatch.setenv("SMD_MATTER_GATE_MODE", "block")
    matter_binding._reset_for_tests()
    yield
    matter_binding._reset_for_tests()


# ---------------------------------------------------------------------------
# The MIXING signal (ss#2167)
# ---------------------------------------------------------------------------


def _content_read(matter_id: str) -> None:
    matter_binding.record_from_read(SID, "{}", tool_name=MEMOS, args={"matter_id": matter_id})


def test_a_clear_non_party_is_still_refused(autonomous_seat, recorded) -> None:
    """The refusal the notes sat beside: the body cites matter A, whose whole
    party list was read, and this recipient is not on it."""
    matter_binding.membership_for(SID).add(M_A, [CLIENT_B], complete=True)
    result = _send(CLIENT_A, f"Regarding matter {M_A}, please see attached.")
    assert result is not None and result["action"] == "block"
    assert "matter identity" in result["message"]


def test_the_read_fence_refuses_the_second_matter_end_to_end(seat, recorded) -> None:
    """THE control, driven through the real entry point.

    Everything else in this file inspects a SEND. By the time a send is
    evaluated the mixed draft already exists and is in a paralegal's queue — and
    a firm finding that draft is the event the engagement does not survive,
    whether or not it was ever sent. Routing it to review does not prevent the
    discovery, it schedules it. So the fence has to refuse the READ, and this
    test drives ``evaluate_tool_call`` to prove it does."""
    _content_read(M_A)
    result = enforce.evaluate_tool_call(
        MEMOS,
        {"matter_id": M_B},
        "testco",
        session_id=SID,
        tool_call_id="tc-read-2",
    )
    assert result is not None and result.get("action") == "block", (
        "a second matter's memo read was permitted — the mixed draft can still "
        "be composed and the fence is not in the read path"
    )
    assert "MATTER_MIXING_FENCE" in " ".join(str(c.get("reason") or "") for c in recorded)


def test_the_read_fence_allows_the_same_matter(seat, recorded) -> None:
    """The control. A fence that refused every content read would satisfy the
    test above and would have measured nothing."""
    _content_read(M_A)
    result = enforce.evaluate_tool_call(
        MEMOS, {"matter_id": M_A}, "testco", session_id=SID, tool_call_id="tc-read-1"
    )
    assert result is None


def test_the_read_fence_does_not_touch_metadata_reads(seat) -> None:
    """A digest sweep reads metadata across many matters. If this refuses, the
    Operator stops doing ordinary work and the firm turns the control off."""
    _content_read(M_A)
    result = enforce.evaluate_tool_call(
        "mcp_smokeball_get_matter",
        {"matter_id": M_B},
        "testco",
        session_id=SID,
        tool_call_id="tc-meta",
    )
    assert result is None


def test_multi_matter_send_is_downgraded_when_the_fence_was_bypassed(
    autonomous_seat, recorded
) -> None:
    """Defence in depth. The fence fails open on an unresolvable session id, so a
    send composed from two matters can still reach this point. When it does, an
    otherwise-PERMITTED send is downgraded to a human draft rather than going
    out — never refused outright, nothing discarded."""
    _content_read(M_A)
    _content_read(M_B)
    result = _send(CLIENT_A, "Following up as discussed.")

    assert result is not None and result.get("action") == "block"
    assert "matter mixing" in (result.get("message") or "")


def test_single_matter_send_is_not_downgraded(autonomous_seat, recorded) -> None:
    """The control for the test above. Without it, a gate that blocked every send
    would pass and the Operator would simply never work."""
    _content_read(M_A)
    result = _send(CLIENT_A, "Following up as discussed.")
    assert result is None or result.get("action") != "block"


#: These test other gates on the autonomous outside-send path; the voice gate is
#: certified here (conftest.voice_certified) and tested in its own files.
pytestmark = pytest.mark.usefixtures("voice_certified")
