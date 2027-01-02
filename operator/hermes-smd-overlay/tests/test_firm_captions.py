"""A case caption the firm wrote in the email a reply answers is not a fabrication.

Measured (vfy_01M9XZFZPPF58C095YMFQJR8HS): 13 of 14 reply holds on the law
seat were ``fabrication:tier2_citation``, on four emails whose subjects carried
the firm's own case caption. The citation filter's case-name pattern matched the
attorney's own case named back to him, because only captions READ off a system
of record were exempt. ``shared.firm_captions`` adds the captions the firm wrote
in that email (subject, body, quoted thread, the firm's other messages in the
thread), and nothing else: a case name the firm did not write, a reporter cite,
or an outside sender's caption stays held.

Every name, number and address here is invented.
"""

from __future__ import annotations

import json

import pytest
from core.gatekeeper import inbound, inbound_bodies

from shared import firm_captions, provenance, request_index
from tests.test_reply import _draft, relay_mod  # noqa: F401 - fixture reuse
from tests.test_reply_binding import (  # noqa: F401 - fixture reuse
    ADMIN,
    GRAPH_ID,
    TASK,
    WAKE,
    _bind,
    _wake,
    lane,
)

SENDER = "greg@whitfield.example"
CAPTION = "Alder v. Brookline Freight"


@pytest.fixture(autouse=True)
def _clean():
    provenance._reset_for_tests()
    inbound_bodies._reset_for_tests()
    firm_captions._reset_for_tests()
    yield
    provenance._reset_for_tests()
    inbound_bodies._reset_for_tests()
    firm_captions._reset_for_tests()


def _email(
    session: str,
    message_id: str,
    *,
    subject: str,
    own_words: str,
    whole_body: str | None = None,
    thread: str = "",
    firm: bool = True,
) -> None:
    """One verified inbound, as the webhook router records it: the origin, the
    whole body (quoted thread included), and, for a firm sender only, the
    request index row."""
    inbound.SESSION_INBOUND_ORIGIN.record(
        session, inbound.InboundOrigin(SENDER, message_id, inbox_id="inbox_x", subject=subject)
    )
    inbound.SESSION_INBOUND_ORIGIN.note_turn_prompt(session, message_id)
    inbound_bodies.note(message_id, whole_body if whole_body is not None else own_words)
    if firm:
        request_index.record_inbound(
            vendor_message_id=message_id,
            sender=SENDER,
            subject=subject,
            thread_ref=thread,
            body=own_words,
        )


def _reply(mod, session: str, text: str) -> None:
    mod.on_post_tool_call(
        tool_name="agentmail:create_draft",
        args=_draft([SENDER], text=text, subject="Re: update"),
        session_id=session,
    )


def _holds(d1) -> list[str]:
    return [m["reason"] for a, m in d1.events() if a == "REPLY_HELD"]


# -- the reply relay


def test_a_the_firms_own_caption_in_its_email_is_not_held(relay_mod) -> None:  # noqa: F811 - pytest fixture injection
    mod, d1, sent = relay_mod
    _email(
        "s_a",
        "msg_a",
        subject=f"Re: {CAPTION}",
        own_words=f"Can you tell me where things stand on {CAPTION}?",
    )
    _reply(mod, "s_a", f"The memo on {CAPTION} is filed in the matter.")
    assert len(sent) == 1, _holds(d1)


def test_b_an_unrelated_case_name_is_still_held(relay_mod) -> None:  # noqa: F811 - pytest fixture injection
    mod, d1, sent = relay_mod
    _email("s_b", "msg_b", subject=f"Re: {CAPTION}", own_words=f"Status on {CAPTION}?")
    _reply(mod, "s_b", "As held in Cobb v. Dunmore, the claim survives.")
    assert sent == []
    assert _holds(d1) == ["fabrication:tier2_citation"]


def test_c_a_reporter_cite_is_still_held_beside_the_firms_caption(relay_mod) -> None:  # noqa: F811 - pytest fixture injection
    mod, d1, sent = relay_mod
    _email("s_c", "msg_c", subject=f"Re: {CAPTION}", own_words=f"Status on {CAPTION}?")
    _reply(mod, "s_c", f"{CAPTION}, 22 Cal.App.5th 1266, is on point.")
    assert sent == []
    assert _holds(d1) == ["fabrication:tier2_citation"]


def test_d_a_caption_only_in_the_quoted_thread_is_allowed(relay_mod) -> None:  # noqa: F811 - pytest fixture injection
    mod, d1, sent = relay_mod
    caption = "Halvorsen v. Pike Logistics"
    _email(
        "s_d",
        "msg_d",
        subject="Re: memo",
        own_words="Thanks, any update?",
        whole_body=f"Thanks, any update?\n\n> On Monday you wrote:\n> The {caption} memo is drafted.",
    )
    _reply(mod, "s_d", f"The {caption} memo is filed in the matter.")
    assert len(sent) == 1, _holds(d1)


def test_d2_a_caption_in_the_firms_earlier_message_in_the_thread_is_allowed(relay_mod) -> None:  # noqa: F811 - pytest fixture injection
    """The quoted history the provider stripped, read back from the firm's own
    earlier request in the same thread (survives a restart; the body store does not)."""
    mod, d1, sent = relay_mod
    caption = "Marchetti v. Solano Rail Corp."
    request_index.record_inbound(
        vendor_message_id="msg_d2_first",
        sender="paralegal@whitfield.example",
        subject=f"{caption} discovery",
        thread_ref="conv-77",
        body="Please draft the responses.",
    )
    _email("s_d2", "msg_d2", subject="Re: discovery", own_words="Done yet?", thread="conv-77")
    _reply(mod, "s_d2", f"The responses in {caption} are filed in the matter.")
    assert len(sent) == 1, _holds(d1)


def test_e_a_case_name_the_firm_never_wrote_is_held_beside_its_caption(relay_mod) -> None:  # noqa: F811 - pytest fixture injection
    mod, d1, sent = relay_mod
    _email("s_e", "msg_e", subject=f"Re: {CAPTION}", own_words=f"Status on {CAPTION}?")
    _reply(mod, "s_e", f"The memo on {CAPTION} follows Cobb v. Dunmore.")
    assert sent == []
    assert _holds(d1) == ["fabrication:tier2_citation"]


@pytest.mark.parametrize(
    "caption",
    ["In re Marriage of Fenwick", "Quill et al. v. Ostrander Holdings, Inc."],
)
def test_f_captions_of_other_shapes_in_the_email_are_allowed(relay_mod, caption) -> None:  # noqa: F811 - pytest fixture injection
    mod, d1, sent = relay_mod
    _email("s_f", "msg_f", subject="Question", own_words=f"Where are we on {caption}?")
    _reply(mod, "s_f", f"The filing in {caption} is done.")
    assert len(sent) == 1, _holds(d1)


def test_an_outside_senders_caption_exempts_nothing(relay_mod) -> None:  # noqa: F811 - pytest fixture injection
    """Not a firm request (no index row): the email's caption is not the firm's."""
    mod, d1, sent = relay_mod
    _email("s_o", "msg_o", subject=f"Re: {CAPTION}", own_words=f"About {CAPTION}", firm=False)
    _reply(mod, "s_o", f"The memo on {CAPTION} is filed in the matter.")
    assert sent == []
    assert _holds(d1) == ["fabrication:tier2_citation"]


# -- the trust plugin's draft gate (it scans the same draft first)


def test_the_draft_gate_takes_the_firms_caption_too() -> None:
    from tests.conftest import load_plugin

    trust = load_plugin("hermes-smd-trust")
    trust.outbound._AUDIT_CLIENT = None
    trust.outbound._AUDIT_CUSTOMER_SLUG = None
    trust.outbound._AUDIT_WIRED = False

    def gate(session: str, body: str):
        return trust.outbound.check_outbound_draft(
            tool_name="mcp_msgraph_mail_create_draft",
            args={"subject": "Update", "body": body},
            session_id=session,
            tool_call_id="c",
        )

    _email("t1", "msg_t1", subject=f"Re: {CAPTION}", own_words="Status?")
    assert gate("t1", f"The memo on {CAPTION} is filed in the matter.") is None
    held = gate("t1", "The memo follows Cobb v. Dunmore.")
    assert held is not None and held["action"] == "block"


# -- a reply bound to an earlier email (a task's completion wake)


def test_a_bound_reply_takes_the_bound_emails_caption(lane) -> None:  # noqa: F811 - pytest fixture injection
    mod, d1, broker, _ = lane
    request_index.record_inbound(
        vendor_message_id=GRAPH_ID, sender=ADMIN, subject=f"Re: {CAPTION}", body="Draft it."
    )
    _wake(mod)
    assert _bind(mod, {"task_id": TASK})["bound"] is True
    assert "alder v. brookline freight" in firm_captions.captions_for(WAKE)
    mod.on_post_tool_call(
        tool_name="mcp_msgraph_mail_create_draft",
        args={"to": [ADMIN], "subject": "Re: memo", "body_text": f"The {CAPTION} memo is filed."},
        session_id=WAKE,
        tool_call_id="c1",
    )
    assert len(broker.bound_sends) == 1, json.dumps(_holds(d1))
