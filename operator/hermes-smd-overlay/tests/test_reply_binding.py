"""The verified reply binding (hermes-smd-reply/binding.py), overlay side.

A task's completion wake or a scheduled turn binds to ONE earlier email through
the broker; its create_draft is then relayed like any reply, but transmitted
through ``msgraph_reply_bound``. Each test pins a guard and fails without it.
"""

from __future__ import annotations

import json

import pytest
from core.gatekeeper import inbound
from core.gatekeeper.inbound import SESSION_TAINT, TRUST_CLASS_UNKNOWN_EXTERNAL

from shared import provenance
from shared.action_classes import TOOL_ACTION_CLASS_MAP, ActionClass
from tests.conftest import load_plugin

ADMIN = "admin@firm.example"
OTHER = "someone@firm.example"
GRAPH_ID = "AAMkSOURCEMESSAGE0001="
TASK = "01J0000000000000000000000Z"
OTHER_TASK = "01J0000000000000000000000Y"
WAKE = "wake-1"
CRON = "cron_abc123def456_20261006_120000"
DRAFTING_WORDS = "The memo for matter 900201 is filed in the matter."

_SEAT_YAML = (
    "customer_id: acme\n"
    "vertical: law-firm\n"
    "connectors:\n"
    "  Email:\n"
    "    adapter: {adapter}\n"
    "    enabled: true\n"
    "scope:\n"
    "  inbound_allow_from:\n"
    "    - '@firm.example'\n"
    "  admins:\n"
    f"    - {ADMIN}\n"
    # Release ENABLED, so the test that a bound rate-hold is never queued can
    # fail: with release off nothing is ever queued and that test proves nothing.
    "send_policy:\n"
    "  held_release:\n"
    "    enabled: true\n"
)


class _FakeD1:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def execute(self, sql, *params):
        self.calls.append((sql, params))
        return 1

    def events(self) -> list[tuple[str, dict]]:
        return [(p[2], json.loads(p[-1]) if p[-1] else {}) for _s, p in self.calls]


class _FakeBroker:
    def __init__(self) -> None:
        self.bound = True
        self.binds: list[dict] = []
        self.bound_sends: list[dict] = []
        self.comments: list[str] = []
        self.plain_sends: list[dict] = []

    def bind_reply(self, req):
        self.binds.append(req)
        if not self.bound:
            return {
                "ok": True,
                "bound": False,
                "reason": "that email has already been answered from this mailbox",
            }
        # A drafting task's bind carries its words on every seat (task_reply).
        words = {"fixed_wording": [DRAFTING_WORDS]} if req.get("kind") == "drafting_task" else {}
        return {"ok": True, "bound": True, "sender": ADMIN, "graph_message_id": GRAPH_ID, **words}

    def send_bound_reply(self, req, comment, *, html="", session_id="", matter_ref=None):
        self.bound_sends.append({"binding": req, "session_id": session_id})
        self.comments.append(comment)
        return "<sent@firm.example>"

    def send_reply(self, message_id, comment, **kw):
        self.plain_sends.append({"message_id": message_id})
        return "<plain@firm.example>"


@pytest.fixture(autouse=True)
def _clean():
    mod = load_plugin("hermes-smd-reply")
    for reg in (
        inbound.SESSION_INBOUND_ORIGIN._origins,
        inbound.SESSION_INBOUND_ORIGIN._by_delivery,
        SESSION_TAINT._tainted,
    ):
        reg.clear()
    mod.binding.SESSION_BINDINGS._reset_for_tests()
    mod.binding.TURN_SOURCES._reset_for_tests()
    mod._JOB_REPLIES._reset_for_tests()
    provenance._reset_for_tests()
    yield
    mod.binding.SESSION_BINDINGS._reset_for_tests()
    provenance._reset_for_tests()
    mod.binding.TURN_SOURCES._reset_for_tests()


@pytest.fixture
def lane(monkeypatch, tmp_path):
    mod = load_plugin("hermes-smd-reply")
    d1, broker = _FakeD1(), _FakeBroker()
    yaml_path = tmp_path / "customer.yaml"
    yaml_path.write_text(_SEAT_YAML.format(adapter="msgraph"))
    monkeypatch.setattr(mod, "_INFRA_READY", True, raising=False)
    monkeypatch.setattr(mod, "_CUSTOMER_SLUG", "acme", raising=False)
    monkeypatch.setattr(mod, "_D1_CLIENT", d1, raising=False)
    monkeypatch.setattr(mod, "_LIMITER", mod.relay.RateLimiter(), raising=False)
    monkeypatch.setattr(mod, "_REPLIED", mod.relay.RepliedOnce(), raising=False)
    monkeypatch.setattr(mod, "_YAML_PATH", yaml_path, raising=False)
    monkeypatch.setattr(
        mod, "_HELD_STORE", mod.held_store.HeldReplyStore(str(tmp_path / "held.db")), raising=False
    )
    monkeypatch.setattr(mod.msgraph_broker, "bind_reply", broker.bind_reply)
    monkeypatch.setattr(mod.msgraph_broker, "send_bound_reply", broker.send_bound_reply)
    monkeypatch.setattr(mod.msgraph_broker, "send_reply", broker.send_reply)
    return mod, d1, broker, yaml_path


def _wake(mod, session: str = WAKE, task: str = TASK, sender: str = "webhook:handoff") -> None:
    mod.on_pre_llm_call(
        session_id=session,
        sender_id=sender,
        user_message=(
            f"Run the demand-letter-drafter skill's DELIVER mode for demand task {task}.\n"
            "Kind: demand."
        ),
    )


def _bind(mod, args: dict, session: str = WAKE) -> dict:
    """The tool call and both hooks, in the pinned Hermes order."""
    result = mod.binding.handle_tool(args)
    replaced = mod.on_transform_tool_result(
        tool_name="reply_bind", result=result, session_id=session, tool_call_id="b1"
    )
    mod.on_post_tool_call(
        tool_name="reply_bind", result=result, session_id=session, tool_call_id="b1"
    )
    return json.loads(replaced if isinstance(replaced, str) else result)


def _draft(
    mod, to, session: str = WAKE, call: str = "c1", body: str = "Filed both to the matter."
) -> None:
    mod.on_post_tool_call(
        tool_name="mcp_msgraph_mail_create_draft",
        args={"to": to, "subject": "Re: demand prep", "body_text": body},
        session_id=session,
        tool_call_id=call,
    )


def _held(d1) -> list[dict]:
    return [m for a, m in d1.events() if a == "REPLY_HELD"]


# -- the happy paths


def test_a_demand_wake_replies_through_the_bound_verb(lane) -> None:
    mod, d1, broker, _ = lane
    _wake(mod)
    assert _bind(mod, {"task_id": TASK})["bound"] is True
    _draft(mod, [ADMIN])
    assert broker.bound_sends == [
        {"binding": {"kind": "demand_task", "task_id": TASK}, "session_id": WAKE}
    ]
    assert broker.plain_sends == []
    sent = [m for a, m in d1.events() if a == "REPLY_SENT"]
    assert len(sent) == 1 and sent[0]["in_reply_to"] == GRAPH_ID


def test_a_scheduled_turn_binds_a_message(lane) -> None:
    mod, _d1, broker, _ = lane
    assert _bind(mod, {"graph_message_id": GRAPH_ID}, session=CRON)["bound"] is True
    _draft(mod, [ADMIN], session=CRON)
    assert broker.bound_sends[0]["binding"] == {"kind": "message", "graph_message_id": GRAPH_ID}


# -- which turns may bind


def test_a_turn_that_is_neither_wake_nor_schedule_cannot_bind(lane) -> None:
    mod, _d1, broker, _ = lane
    out = _bind(mod, {"graph_message_id": GRAPH_ID}, session="some-other-turn")
    assert out["bound"] is False and "neither" in out["reason"]
    _draft(mod, [ADMIN], session="some-other-turn")
    assert broker.bound_sends == [] and broker.plain_sends == []


def test_a_wake_from_another_route_is_not_a_handoff(lane) -> None:
    mod, _d1, _broker, _ = lane
    _wake(mod, sender="webhook:agentmail")
    assert _bind(mod, {"task_id": TASK})["bound"] is False


def test_a_demand_wake_cannot_answer_another_task(lane) -> None:
    mod, _d1, _broker, _ = lane
    _wake(mod, task=TASK)
    out = _bind(mod, {"task_id": OTHER_TASK})
    assert out["bound"] is False and "cannot answer another task" in out["reason"]


def test_a_scheduled_turn_cannot_bind_a_demand_task(lane) -> None:
    mod, _d1, _broker, _ = lane
    assert _bind(mod, {"task_id": TASK}, session=CRON)["bound"] is False


def test_an_email_opened_turn_cannot_bind(lane) -> None:
    mod, _d1, _broker, _ = lane
    _wake(mod)
    inbound.SESSION_INBOUND_ORIGIN.record(
        WAKE, inbound.InboundOrigin(sender_address=OTHER, message_id="graph-in-1", inbox_id="op@x")
    )
    inbound.SESSION_INBOUND_ORIGIN.note_turn_prompt(WAKE, "graph-in-1")
    out = _bind(mod, {"task_id": TASK})
    assert out["bound"] is False and "an email opened this turn" in out["reason"]
    assert mod.binding.SESSION_BINDINGS.get(WAKE) is None


def test_one_binding_per_turn(lane) -> None:
    mod, _d1, _broker, _ = lane
    _bind(mod, {"graph_message_id": GRAPH_ID}, session=CRON)
    out = _bind(mod, {"internet_message_id": "<x@y.example>"}, session=CRON)
    assert out["bound"] is False and "already bound" in out["reason"]


def test_a_held_reply_waiting_for_that_email_blocks_the_binding(lane) -> None:
    """The release would answer it a second time. FALSIFIER: drop held_pending."""
    mod, _d1, broker, _ = lane
    mod._HELD_STORE.enqueue(
        sender=ADMIN,
        sender_class="internal",
        adapter="msgraph",
        inbox_id="op@x",
        message_id=GRAPH_ID,
        send_text="held",
        send_html="",
        body_digest="d",
        hold_reason="rate_limited",
    )
    out = _bind(mod, {"graph_message_id": GRAPH_ID}, session=CRON)
    assert out["bound"] is False and "held reply" in out["reason"]
    _draft(mod, [ADMIN], session=CRON)
    assert broker.bound_sends == []


def test_a_refused_binding_binds_nothing(lane) -> None:
    mod, _d1, broker, _ = lane
    broker.bound = False
    _wake(mod)
    out = _bind(mod, {"task_id": TASK})
    assert out["bound"] is False and "already been answered" in out["reason"]
    _draft(mod, [ADMIN])
    assert broker.bound_sends == []


def test_without_a_binding_a_wake_turn_sends_nothing(lane) -> None:
    mod, _d1, broker, _ = lane
    _wake(mod)
    _draft(mod, [ADMIN])
    assert broker.bound_sends == [] and broker.plain_sends == []


# -- the relay's guards still hold


def test_a_draft_to_anyone_else_is_held(lane) -> None:
    mod, d1, broker, _ = lane
    _wake(mod)
    _bind(mod, {"task_id": TASK})
    _draft(mod, [OTHER])
    assert broker.bound_sends == []
    assert any(m["reason"] == "recipient_mismatch" for m in _held(d1))


def test_a_hold_in_a_tasks_wake_names_the_task(lane) -> None:
    """The daemon's reply watch pages on this row instead of twenty minutes
    later (A&P, 2026-10-20). FALSIFIER: drop the wake_task stamp in _held."""
    mod, d1, _broker, _ = lane
    _wake(mod)
    _bind(mod, {"task_id": TASK})
    _draft(mod, [OTHER])
    rows = _held(d1)
    assert rows
    assert [(m.get("wake_kind"), m.get("wake_task_id")) for m in rows] == [
        ("demand_task", TASK)
    ] * len(rows)


def test_a_hold_outside_a_tasks_wake_names_no_task(lane) -> None:
    mod, d1, _broker, _ = lane
    _bind(mod, {"graph_message_id": GRAPH_ID}, session=CRON)
    _draft(mod, [OTHER], session=CRON)
    rows = _held(d1)
    assert rows and not any("wake_task_id" in m for m in rows)


def test_the_fabrication_floor_still_holds_a_bound_reply(lane) -> None:
    mod, d1, broker, _ = lane
    _wake(mod)
    _bind(mod, {"task_id": TASK})
    _draft(
        mod,
        [ADMIN],
        body="Per Smith v. Jones, 123 F.3d 456 (9th Cir. 1999), the lien is waived.",
    )
    assert broker.bound_sends == [] and _held(d1)


def _spy_floor(mod, monkeypatch) -> list[bool]:
    seen: list[bool] = []
    real = mod.relay.gate_body

    def spy(*a, **k):
        seen.append(k["internal_recipient"])
        return real(*a, **k)

    monkeypatch.setattr(mod.relay, "gate_body", spy)
    return seen


@pytest.mark.parametrize(
    "body",
    [
        "The carrier's settlement offer came in and the retainer agreement is signed.",
        "She will pay the deposit once the contract is countersigned.",
    ],
)
def test_a_colleague_gets_a_reply_naming_money_or_a_contract(lane, body) -> None:
    """The turn read outside content, and the words are ordinary shop talk.
    FALSIFIER: floor a tainted bound turn's colleague again and nothing is sent."""
    mod, d1, broker, _ = lane
    _wake(mod)
    _bind(mod, {"task_id": TASK})
    SESSION_TAINT.mark(WAKE, TRUST_CLASS_UNKNOWN_EXTERNAL)
    _draft(mod, [ADMIN], body=body)
    assert not _held(d1) and len(broker.bound_sends) == 1


def test_a_colleague_gets_the_settlement_figure_the_turn_read(lane) -> None:
    mod, d1, broker, _ = lane
    _wake(mod)
    _bind(mod, {"task_id": TASK})
    SESSION_TAINT.mark(WAKE, TRUST_CLASS_UNKNOWN_EXTERNAL)
    provenance.record_read(WAKE, "The carrier will settle for $61,300.00.")
    _draft(mod, [ADMIN], body="Their settlement figure is $61,300.00, for the full release.")
    assert not _held(d1) and len(broker.bound_sends) == 1


def test_the_same_words_to_someone_outside_the_firm_are_held(lane, monkeypatch) -> None:
    """Nobody reviews this reply before it goes, so the word list still holds it."""
    mod, d1, broker, _ = lane
    monkeypatch.setattr(mod, "classify_recipients_typed", lambda *a: mod.RecipientClass.CLIENT)
    _wake(mod)
    _bind(mod, {"task_id": TASK})
    _draft(mod, [ADMIN], body="She will pay the deposit once the contract is countersigned.")
    assert broker.bound_sends == []
    assert _held(d1)[0]["reason"] == "content_sensitive"


def test_a_colleague_gets_the_reply_with_its_dash_fixed_and_its_capitals_kept(lane) -> None:
    """The gate and the relay in turn, on one args dict, as a live draft meets them."""
    mod, d1, broker, _ = lane
    _wake(mod)
    _bind(mod, {"task_id": TASK})
    args = {
        "to": [ADMIN],
        "subject": "Re: demand prep",
        "body_text": "Great news! Both are filed — the clerk confirmed it. Please do NOT refile.",
    }
    call = {"tool_name": "mcp_msgraph_mail_create_draft", "args": args, "session_id": WAKE}
    gate = load_plugin("hermes-smd-trust").outbound.check_outbound_draft
    assert gate(**call, tool_call_id="c1") is None
    mod.on_post_tool_call(**call, tool_call_id="c1")
    assert not _held(d1)
    assert broker.comments == [
        "Great news! Both are filed, the clerk confirmed it. Please do NOT refile."
    ]


def test_an_unfilled_facts_marker_never_reaches_a_colleague(lane) -> None:
    mod, d1, broker, _ = lane
    _wake(mod)
    _bind(mod, {"task_id": TASK})
    _draft(mod, [ADMIN], body="Here is what I found.\n\n[[FILE FACTS]]\n")
    assert broker.bound_sends == []
    assert _held(d1)[0]["rules"] == "facts_marker"


def test_a_made_up_figure_to_a_colleague_is_still_held(lane) -> None:
    mod, d1, broker, _ = lane
    _wake(mod)
    _bind(mod, {"task_id": TASK})
    SESSION_TAINT.mark(WAKE, TRUST_CLASS_UNKNOWN_EXTERNAL)
    _draft(mod, [ADMIN], body="The carrier offered $48,250.00 this morning.")
    assert broker.bound_sends == [] and _held(d1)


def test_an_untainted_bound_turn_keeps_the_colleague_carve_out(lane, monkeypatch) -> None:
    mod, _d1, _broker, _ = lane
    seen = _spy_floor(mod, monkeypatch)
    _wake(mod)
    _bind(mod, {"task_id": TASK})
    _draft(mod, [ADMIN])
    assert seen == [True]


def _rate_hold_everything(mod, monkeypatch) -> None:
    monkeypatch.setattr(
        mod._LIMITER, "check", lambda *a, **k: mod.relay.RateDecision(False, "rate_limited")
    )


def test_a_rate_held_bound_reply_is_never_queued_for_release(lane, monkeypatch) -> None:
    """Release is enabled in the fixture, so an ordinary rate-hold WOULD queue
    (the control below); a bound one must not. FALSIFIER: drop the BOUND_INBOX
    branch in _enqueue_hold."""
    mod, d1, broker, _ = lane
    _rate_hold_everything(mod, monkeypatch)
    _wake(mod)
    _bind(mod, {"task_id": TASK})
    _draft(mod, [ADMIN])
    assert broker.bound_sends == []
    assert mod._HELD_STORE.pending_count() == 0
    assert _held(d1)[0]["held_for_release"] is False


def test_an_ordinary_rate_hold_does_queue_under_this_fixture(lane, monkeypatch) -> None:
    mod, _d1, _broker, _ = lane
    _rate_hold_everything(mod, monkeypatch)
    inbound.SESSION_INBOUND_ORIGIN.record(
        "mail-1",
        inbound.InboundOrigin(sender_address=ADMIN, message_id="graph-in-9", inbox_id="op@x"),
    )
    inbound.SESSION_INBOUND_ORIGIN.note_turn_prompt("mail-1", "graph-in-9")
    _draft(mod, [ADMIN], session="mail-1")
    assert mod._HELD_STORE.pending_count() == 1


def test_another_transport_holds_a_bound_reply(lane) -> None:
    mod, d1, broker, yaml_path = lane
    yaml_path.write_text(_SEAT_YAML.format(adapter="agentmail"))
    _wake(mod)
    _bind(mod, {"task_id": TASK})
    _draft(mod, [ADMIN])
    assert broker.bound_sends == []
    assert any(m["reason"] == "bound_reply_unsupported" for m in _held(d1))


# -- the surface


def test_the_tool_takes_exactly_one_email(lane) -> None:
    mod, _d1, broker, _ = lane
    assert json.loads(mod.binding.handle_tool({}))["bound"] is False
    both = {"task_id": TASK, "graph_message_id": GRAPH_ID}
    assert json.loads(mod.binding.handle_tool(both))["bound"] is False
    assert broker.binds == []


def test_the_schema_offers_no_recipient(lane) -> None:
    props = load_plugin("hermes-smd-reply").binding.TOOL_SCHEMA["properties"]
    assert set(props) == {"task_id", "graph_message_id", "internet_message_id"}


def test_reply_bind_is_classified(lane) -> None:
    assert TOOL_ACTION_CLASS_MAP["reply_bind"] is ActionClass.INTERNAL_WRITE


def test_the_plugin_registers_the_tool_and_the_wake_hook(tmp_path, monkeypatch) -> None:
    class Ctx:
        def __init__(self) -> None:
            self.tools: dict = {}
            self.hooks: list = []

        def register_tool(self, name, **kw):
            self.tools[name] = kw

        def register_hook(self, name, fn):
            self.hooks.append(name)

    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(tmp_path / "c.yaml"))
    mod = load_plugin("hermes-smd-reply")
    monkeypatch.setattr(mod, "_start_held_release", lambda: None)
    ctx = Ctx()
    mod.register(ctx)
    assert "reply_bind" in ctx.tools and "pre_llm_call" in ctx.hooks
    assert ctx.tools["reply_bind"]["schema"]["parameters"]["additionalProperties"] is False


# -- a demand task's wake has one channel (2026-10-06 practice task)


def test_a_demand_wake_refuses_a_binding_by_email_id(lane) -> None:
    """FALSIFIER: drop the handoff+task branch and the email-id bind is taken."""
    mod, _d1, _broker, _ = lane
    _wake(mod)
    out = _bind(mod, {"internet_message_id": "<req@firm.example>"})
    assert out["bound"] is False and f"bind with task_id={TASK}" in out["reason"]
    out = _bind(mod, {"graph_message_id": GRAPH_ID})
    assert out["bound"] is False


@pytest.mark.parametrize(
    "tool",
    [
        "smd_send_message",
        "mcp_msgraph_mail_send_message",
        "mcp_agentmail_send_message",
    ],
)
def test_a_demand_wake_may_call_no_send_tool(lane, tool) -> None:
    mod, _d1, _broker, _ = lane
    _wake(mod)
    verdict = mod.on_pre_tool_call(tool_name=tool, args={}, session_id=WAKE)
    assert verdict is not None and verdict["action"] == "block"


def test_the_bound_reply_path_stays_open_in_a_wake(lane) -> None:
    mod, _d1, _broker, _ = lane
    _wake(mod)
    for tool in ("reply_bind", "mcp_msgraph_mail_create_draft", "demand_task_status"):
        assert mod.on_pre_tool_call(tool_name=tool, args={}, session_id=WAKE) is None, tool


def test_other_turns_are_untouched_by_the_wake_guard(lane) -> None:
    mod, _d1, _broker, _ = lane
    assert mod.on_pre_tool_call(tool_name="smd_send_message", args={}, session_id="mail-1") is None
    assert mod.on_pre_tool_call(tool_name="smd_send_message", args={}, session_id=CRON) is None


@pytest.mark.parametrize(
    "args",
    [
        {"internet_message_id": "<req@firm.example>"},
        {"graph_message_id": GRAPH_ID},
        {"task_id": OTHER_TASK},
    ],
)
def test_a_wake_bind_by_email_id_is_refused_before_the_broker(lane, args) -> None:
    """A live demand task: the broker's 'already had its bound reply' reached the model
    first, so it never learned to bind by task id. FALSIFIER: drop the
    reply_bind branch and the guard lets the broker be asked."""
    mod, _d1, _broker, _ = lane
    _wake(mod)
    verdict = mod.on_pre_tool_call(tool_name="reply_bind", args=args, session_id=WAKE)
    assert verdict is not None and verdict["action"] == "block"
    assert (
        verdict["message"]
        == f"this is demand task {TASK}'s wake; call reply_bind with task_id={TASK}"
    )


def test_a_wake_bind_by_its_own_task_id_passes_the_guard(lane) -> None:
    mod, _d1, _broker, _ = lane
    _wake(mod)
    assert (
        mod.on_pre_tool_call(tool_name="reply_bind", args={"task_id": TASK}, session_id=WAKE)
        is None
    )


# -- a drafting task's wake: the demand wake's rules, its own kind


def _drafting_wake(mod, session: str = WAKE, task: str = TASK) -> None:
    mod.on_pre_llm_call(
        session_id=session,
        sender_id="webhook:handoff",
        user_message=(
            f"Run the document-drafter skill's DELIVER mode for drafting task {task}.\n"
            "Kind: drafting.\nDocument class: memo."
        ),
    )


def _verdict(kind: str, task: str = TASK) -> str:
    """A broker 'bound' answer for ``kind``, as handle_tool would return it."""
    return json.dumps(
        {
            "bound": True,
            "binding": {"kind": kind, "task_id": task},
            "sender": ADMIN,
            "graph_message_id": GRAPH_ID,
        }
    )


def test_a_drafting_wake_replies_through_a_drafting_binding(lane) -> None:
    """FALSIFIER: hard-code kind=demand_job in _request_from_args and the broker
    looks the drafting task up on the demand ledger."""
    mod, d1, broker, _ = lane
    _drafting_wake(mod)
    assert _bind(mod, {"task_id": TASK})["bound"] is True
    assert broker.binds == [{"kind": "drafting_task", "task_id": TASK}]
    _draft(mod, [ADMIN])
    assert broker.bound_sends == [
        {"binding": {"kind": "drafting_task", "task_id": TASK}, "session_id": WAKE}
    ]
    # The broker's words, not the draft's (task_reply).
    assert broker.comments == [DRAFTING_WORDS]
    sent = [m for a, m in d1.events() if a == "REPLY_SENT"]
    assert len(sent) == 1 and sent[0]["in_reply_to"] == GRAPH_ID


def test_a_demand_wake_still_binds_a_demand_task(lane) -> None:
    mod, _d1, broker, _ = lane
    _drafting_wake(mod, session="other-wake", task=OTHER_TASK)
    _wake(mod)
    assert _bind(mod, {"task_id": TASK})["bound"] is True
    assert broker.binds == [{"kind": "demand_task", "task_id": TASK}]


def test_a_drafting_wake_cannot_answer_another_task(lane) -> None:
    mod, _d1, _broker, _ = lane
    _drafting_wake(mod)
    out = _bind(mod, {"task_id": OTHER_TASK})
    assert out["bound"] is False
    assert out["reason"] == f"this wake is for drafting task {TASK}; it cannot answer another task"


def test_a_demand_binding_is_refused_in_a_drafting_wake(lane) -> None:
    """Cross-kind: the right id, the wrong ledger. FALSIFIER: drop the kind
    comparison in record_from_result and the demand binding is taken."""
    mod, _d1, _broker, _ = lane
    _drafting_wake(mod)
    out = json.loads(mod.binding.record_from_result(WAKE, _verdict("demand_task")))
    assert out["bound"] is False
    assert out["reason"] == f"this wake is for drafting task {TASK}; it cannot answer another task"
    assert mod.binding.SESSION_BINDINGS.get(WAKE) is None


def test_a_drafting_binding_is_refused_in_a_demand_wake(lane) -> None:
    mod, _d1, _broker, _ = lane
    _wake(mod)
    out = json.loads(mod.binding.record_from_result(WAKE, _verdict("drafting_task")))
    assert out["bound"] is False
    assert out["reason"] == f"this wake is for demand task {TASK}; it cannot answer another task"
    assert mod.binding.SESSION_BINDINGS.get(WAKE) is None


def test_a_scheduled_turn_cannot_bind_a_drafting_task(lane) -> None:
    mod, _d1, _broker, _ = lane
    out = json.loads(mod.binding.record_from_result(CRON, _verdict("drafting_task")))
    assert out["bound"] is False
    assert (
        out["reason"] == "a drafting task's reply binds only from that task's own completion wake"
    )


def test_a_drafting_wake_refuses_a_binding_by_email_id(lane) -> None:
    mod, _d1, _broker, _ = lane
    _drafting_wake(mod)
    out = _bind(mod, {"internet_message_id": "<req@firm.example>"})
    assert out["bound"] is False
    assert out["reason"] == (
        f"this is drafting task {TASK}'s wake; bind with task_id={TASK}, never the email's id"
    )


@pytest.mark.parametrize(
    "tool",
    [
        "smd_send_message",
        "mcp_msgraph_mail_send_message",
        "mcp_agentmail_send_message",
    ],
)
def test_a_drafting_wake_may_call_no_send_tool(lane, tool) -> None:
    """FALSIFIER: match only "demand job" in the wake regex and a drafting wake
    is no wake at all, so every send passes (2026-10-06's failure)."""
    mod, _d1, _broker, _ = lane
    _drafting_wake(mod)
    verdict = mod.on_pre_tool_call(tool_name=tool, args={}, session_id=WAKE)
    assert verdict is not None and verdict["action"] == "block"
    assert f"drafting task {TASK}'s completion wake" in verdict["message"]


@pytest.mark.parametrize(
    "args",
    [
        {"internet_message_id": "<req@firm.example>"},
        {"graph_message_id": GRAPH_ID},
        {"task_id": OTHER_TASK},
    ],
)
def test_a_drafting_wake_bind_by_email_id_is_refused_before_the_broker(lane, args) -> None:
    mod, _d1, _broker, _ = lane
    _drafting_wake(mod)
    verdict = mod.on_pre_tool_call(tool_name="reply_bind", args=args, session_id=WAKE)
    assert verdict is not None and verdict["action"] == "block"
    assert verdict["message"] == (
        f"this is drafting task {TASK}'s wake; call reply_bind with task_id={TASK}"
    )


def test_the_bound_reply_path_stays_open_in_a_drafting_wake(lane) -> None:
    mod, _d1, _broker, _ = lane
    _drafting_wake(mod)
    for tool in ("reply_bind", "mcp_msgraph_mail_create_draft", "drafting_task_status"):
        assert mod.on_pre_tool_call(tool_name=tool, args={}, session_id=WAKE) is None, tool
    assert (
        mod.on_pre_tool_call(tool_name="reply_bind", args={"task_id": TASK}, session_id=WAKE)
        is None
    )


# -- a chronology task's wake (2026-10-07): a held chronology's wake was not
# recognised, and the Operator emailed the requester AND the matter's attorney


def _chronology_wake(mod, session: str = WAKE, task: str = TASK) -> None:
    # The runner's own first line (ss-console operator/runners/tasks/tasks/daemon.py).
    mod.on_pre_llm_call(
        session_id=session,
        sender_id="webhook:handoff",
        user_message=(
            "Run the medical-chronology-maintainer skill's DELIVER mode for chronology task "
            f"{task}.\nRequester: admin@firm.example."
        ),
    )


@pytest.mark.parametrize(
    "tool",
    [
        "smd_send_message",
        "mcp_msgraph_mail_send_message",
        "mcp_agentmail_send_message",
    ],
)
def test_a_chronology_wake_may_call_no_send_tool(lane, tool) -> None:
    """FALSIFIER: drop "chronology" from the wake regex and this is 2026-10-07:
    the wake is no wake, and a new email to the attorney passes."""
    mod, _d1, _broker, _ = lane
    _chronology_wake(mod)
    verdict = mod.on_pre_tool_call(tool_name=tool, args={}, session_id=WAKE)
    assert verdict is not None and verdict["action"] == "block"
    assert f"chronology task {TASK}'s completion wake" in verdict["message"]


def test_a_chronology_wake_replies_through_a_chronology_binding(lane) -> None:
    mod, d1, broker, _ = lane
    _chronology_wake(mod)
    assert _bind(mod, {"task_id": TASK})["bound"] is True
    assert broker.binds == [{"kind": "medchron_task", "task_id": TASK}]
    _draft(mod, [ADMIN])
    assert broker.bound_sends == [
        {"binding": {"kind": "medchron_task", "task_id": TASK}, "session_id": WAKE}
    ]
    sent = [m for a, m in d1.events() if a == "REPLY_SENT"]
    assert len(sent) == 1 and sent[0]["in_reply_to"] == GRAPH_ID


def test_a_chronology_wake_refuses_a_binding_by_email_id(lane) -> None:
    mod, _d1, _broker, _ = lane
    _chronology_wake(mod)
    verdict = mod.on_pre_tool_call(
        tool_name="reply_bind", args={"internet_message_id": "<req@firm.example>"}, session_id=WAKE
    )
    assert verdict is not None and verdict["action"] == "block"
    assert verdict["message"] == (
        f"this is chronology task {TASK}'s wake; call reply_bind with task_id={TASK}"
    )


def test_a_demand_binding_is_refused_in_a_chronology_wake(lane) -> None:
    mod, _d1, _broker, _ = lane
    _chronology_wake(mod)
    out = json.loads(mod.binding.record_from_result(WAKE, _verdict("demand_task")))
    assert out["bound"] is False
    assert (
        out["reason"] == f"this wake is for chronology task {TASK}; it cannot answer another task"
    )


# -- a litigation status task's wake. A REQUEST-trigger wake is fenced exactly
# like a drafting wake. A SCHEDULED-trigger wake has no request email: its one
# channel is the task's binding in the broker's new_message mode (the broker
# sets the recipient and the subject); every send tool stays refused.

SUBJECT = "Litigation status list, October 7, 2026"


def _litigation_wake(
    mod,
    trigger: str = "request",
    session: str = WAKE,
    task: str = TASK,
    sender: str = "webhook:handoff",
) -> None:
    # The kind's own wake (ss-console litigation_work_kind.py, the frozen interface).
    mod.on_pre_llm_call(
        session_id=session,
        sender_id=sender,
        user_message=(
            f"Run the litigation-status skill's DELIVER mode for litigation task {task}.\n"
            "Kind: litigation.\n"
            f"Trigger: {trigger}.\n"
            "Outcome: delivered.\n"
            "Matters: 40; re-read this run: 6; new flags: 2.\n"
            "Folder id: f-1.\n"
            "Files: workbook (9000 bytes).\n"
            f"Requested by: {ADMIN}."
        ),
    )


def _new_message_broker(mod, monkeypatch, broker) -> None:
    """The broker's answer for a scheduled litigation task (ss-console
    reply_binding.py): a new message, no email id."""

    def bind_reply(req):
        broker.binds.append(req)
        return {
            "ok": True,
            "bound": True,
            "mode": "new_message",
            "subject": SUBJECT,
            "sender": ADMIN,
            "graph_message_id": "",
        }

    monkeypatch.setattr(mod.msgraph_broker, "bind_reply", bind_reply)


def _new_message_verdict(kind: str = "litigation_task", task: str = TASK) -> str:
    return json.dumps(
        {
            "bound": True,
            "mode": "new_message",
            "binding": {"kind": kind, "task_id": task},
            "sender": ADMIN,
            "graph_message_id": "",
        }
    )


SEND_TOOLS = [
    "smd_send_message",
    "mcp_msgraph_mail_send_message",
    "mcp_agentmail_send_message",
]


def test_a_litigation_request_wake_replies_through_a_litigation_binding(lane) -> None:
    """FALSIFIER: drop "litigation" from _TASK_KIND and the bind goes to the
    demand ledger, which has no such task."""
    mod, d1, broker, _ = lane
    _litigation_wake(mod)
    assert _bind(mod, {"task_id": TASK})["bound"] is True
    assert broker.binds == [{"kind": "litigation_task", "task_id": TASK}]
    _draft(mod, [ADMIN])
    assert broker.bound_sends == [
        {"binding": {"kind": "litigation_task", "task_id": TASK}, "session_id": WAKE}
    ]
    sent = [m for a, m in d1.events() if a == "REPLY_SENT"]
    assert len(sent) == 1 and sent[0]["in_reply_to"] == GRAPH_ID


@pytest.mark.parametrize("trigger", ["request", "scheduled"])
@pytest.mark.parametrize("tool", SEND_TOOLS)
def test_a_litigation_wake_may_call_no_send_tool(lane, trigger, tool) -> None:
    """FALSIFIER: drop "litigation" from the wake regex and the wake is no wake:
    every send passes. A scheduled wake is no exception."""
    mod, _d1, _broker, _ = lane
    _litigation_wake(mod, trigger=trigger)
    verdict = mod.on_pre_tool_call(
        tool_name=tool, args={"to": [ADMIN], "subject": SUBJECT}, session_id=WAKE
    )
    assert verdict is not None and verdict["action"] == "block"
    assert f"litigation task {TASK}'s completion wake" in verdict["message"]


def test_a_demand_binding_is_refused_in_a_litigation_wake(lane) -> None:
    mod, _d1, _broker, _ = lane
    _litigation_wake(mod)
    out = json.loads(mod.binding.record_from_result(WAKE, _verdict("demand_task")))
    assert out["bound"] is False
    assert (
        out["reason"] == f"this wake is for litigation task {TASK}; it cannot answer another task"
    )


def test_a_scheduled_wake_sends_one_new_message_through_the_binding(lane, monkeypatch) -> None:
    """The scheduled run's status email: bound by task id, the broker answers
    new_message with no email id, and the draft goes out through
    msgraph_reply_bound. FALSIFIER: require a graph id for every binding and
    the scheduled run can never deliver."""
    mod, d1, broker, _ = lane
    _new_message_broker(mod, monkeypatch, broker)
    _litigation_wake(mod, trigger="scheduled")
    out = _bind(mod, {"task_id": TASK})
    assert out["bound"] is True and out["mode"] == "new_message" and out["subject"] == SUBJECT
    assert broker.binds == [{"kind": "litigation_task", "task_id": TASK}]
    _draft(mod, [ADMIN], body="40 matters; 6 re-read this run; 2 new flags.")
    assert broker.bound_sends == [
        {"binding": {"kind": "litigation_task", "task_id": TASK}, "session_id": WAKE}
    ]
    assert len([m for a, m in d1.events() if a == "REPLY_SENT"]) == 1


def test_a_scheduled_wake_sends_only_once(lane, monkeypatch) -> None:
    mod, d1, broker, _ = lane
    _new_message_broker(mod, monkeypatch, broker)
    _litigation_wake(mod, trigger="scheduled")
    assert _bind(mod, {"task_id": TASK})["bound"] is True
    _draft(mod, [ADMIN], call="c1")
    _draft(mod, [ADMIN], call="c2")
    assert len(broker.bound_sends) == 1
    assert len([m for a, m in d1.events() if a == "REPLY_SENT"]) == 1


def test_two_scheduled_runs_each_send(lane, monkeypatch) -> None:
    """The once-only key is per task: FALSIFIER: key the new message on its
    empty email id and the second day's run is held as a duplicate."""
    mod, _d1, broker, _ = lane
    _new_message_broker(mod, monkeypatch, broker)
    _litigation_wake(mod, trigger="scheduled", session="day-1", task=TASK)
    _litigation_wake(mod, trigger="scheduled", session="day-2", task=OTHER_TASK)
    assert _bind(mod, {"task_id": TASK}, session="day-1")["bound"] is True
    _draft(mod, [ADMIN], session="day-1", call="c1")
    assert _bind(mod, {"task_id": OTHER_TASK}, session="day-2")["bound"] is True
    _draft(mod, [ADMIN], session="day-2", call="c2")
    assert len(broker.bound_sends) == 2


def test_a_scheduled_wake_draft_to_anyone_else_is_held(lane, monkeypatch) -> None:
    mod, d1, broker, _ = lane
    _new_message_broker(mod, monkeypatch, broker)
    _litigation_wake(mod, trigger="scheduled")
    assert _bind(mod, {"task_id": TASK})["bound"] is True
    _draft(mod, [OTHER])
    assert broker.bound_sends == []
    assert [m for a, m in d1.events() if a == "REPLY_SENT"] == []


def test_a_new_message_binding_is_refused_in_a_request_wake(lane) -> None:
    """The broker's mode must agree with the wake's trigger. FALSIFIER: drop
    the scheduled check and a request wake could mail out instead of replying."""
    mod, _d1, _broker, _ = lane
    _litigation_wake(mod, trigger="request")
    out = json.loads(mod.binding.record_from_result(WAKE, _new_message_verdict()))
    assert out["bound"] is False and "scheduled run's own wake" in out["reason"]
    assert mod.binding.SESSION_BINDINGS.get(WAKE) is None


@pytest.mark.parametrize("kind", ["demand_task", "drafting_task", "medchron_task"])
def test_a_new_message_binding_is_refused_for_any_other_task(lane, kind) -> None:
    mod, _d1, _broker, _ = lane
    mod.on_pre_llm_call(
        session_id=WAKE,
        sender_id="webhook:handoff",
        user_message=(
            f"Run the document-drafter skill's DELIVER mode for drafting task {TASK}.\n"
            "Trigger: scheduled."
        ),
    )
    out = json.loads(mod.binding.record_from_result(WAKE, _new_message_verdict(kind)))
    assert out["bound"] is False
    assert mod.binding.SESSION_BINDINGS.get(WAKE) is None


def test_a_new_message_binding_is_refused_on_a_cron_turn(lane) -> None:
    mod, _d1, _broker, _ = lane
    out = json.loads(mod.binding.record_from_result(CRON, _new_message_verdict()))
    assert out["bound"] is False
    assert mod.binding.SESSION_BINDINGS.get(CRON) is None


def test_a_reply_binding_is_refused_in_a_scheduled_wake(lane) -> None:
    """No email asked for a scheduled run, so it answers none. FALSIFIER: drop
    the elif and a scheduled wake could answer whatever email the broker named."""
    mod, _d1, _broker, _ = lane
    _litigation_wake(mod, trigger="scheduled")
    out = json.loads(mod.binding.record_from_result(WAKE, _verdict("litigation_task")))
    assert out["bound"] is False and "scheduled wake" in out["reason"]
    assert mod.binding.SESSION_BINDINGS.get(WAKE) is None


def test_a_scheduled_wake_refuses_a_bind_by_email_id(lane) -> None:
    mod, _d1, _broker, _ = lane
    _litigation_wake(mod, trigger="scheduled")
    verdict = mod.on_pre_tool_call(
        tool_name="reply_bind", args={"internet_message_id": "<r@firm.example>"}, session_id=WAKE
    )
    assert verdict is not None and verdict["action"] == "block"


@pytest.mark.parametrize("trigger", ["request", "scheduled"])
def test_an_unknown_mode_binds_nothing(lane, trigger) -> None:
    """FALSIFIER: drop the mode check and a request wake takes a binding whose
    mode it does not understand as an ordinary reply."""
    mod, _d1, _broker, _ = lane
    _litigation_wake(mod, trigger=trigger)
    verdict = json.loads(_verdict("litigation_task"))
    verdict["mode"] = "forward"
    out = mod.binding.record_from_result(WAKE, json.dumps(verdict))
    assert out is not None and json.loads(out)["bound"] is False
    assert mod.binding.SESSION_BINDINGS.get(WAKE) is None


def test_the_scheduled_trigger_is_read_only_from_the_handoff_route(lane) -> None:
    mod, _d1, _broker, _ = lane
    _litigation_wake(mod, trigger="scheduled", sender="webhook:agentmail")
    assert mod.binding.TURN_SOURCES.scheduled(WAKE) is False


def test_the_scheduled_trigger_is_litigation_only(lane) -> None:
    mod, _d1, _broker, _ = lane
    mod.on_pre_llm_call(
        session_id=WAKE,
        sender_id="webhook:handoff",
        user_message=f"Run the DELIVER mode for drafting job {TASK}.\nTrigger: scheduled.",
    )
    assert mod.binding.TURN_SOURCES.scheduled(WAKE) is False


# -- the negotiation watch (ss-console negotiation_work_kind.py). Every wake is a
# scheduled run's: one per new offer (the id is the broker's notice), and its
# ONE channel is the broker's new_message binding.


def _negotiation_wake(mod, session: str = WAKE, task: str = TASK) -> None:
    mod.on_pre_llm_call(
        session_id=session,
        sender_id="webhook:handoff",
        user_message=(
            f"Run the negotiation-watch skill's DELIVER mode for negotiation task {task}.\n"
            "Kind: negotiation.\n"
            "Trigger: scheduled.\n"
            "Outcome: notice."
        ),
    )


def test_a_negotiation_notice_wake_sends_one_new_message(lane, monkeypatch) -> None:
    """FALSIFIER: drop "negotiation" from the wake regex or from the scheduled
    kinds and the notice can never bind its one email."""
    mod, d1, broker, _ = lane
    _new_message_broker(mod, monkeypatch, broker)
    _negotiation_wake(mod)
    out = _bind(mod, {"task_id": TASK})
    assert out["bound"] is True and out["mode"] == "new_message"
    assert broker.binds == [{"kind": "negotiation_task", "task_id": TASK}]
    _draft(mod, [ADMIN], body="New offer on matter 915260.")
    assert broker.bound_sends == [
        {"binding": {"kind": "negotiation_task", "task_id": TASK}, "session_id": WAKE}
    ]
    assert len([m for a, m in d1.events() if a == "REPLY_SENT"]) == 1


def test_a_negotiation_send_is_audited_under_its_own_work_kind(lane, monkeypatch) -> None:
    """FALSIFIER: the new-message key was the constant "litigation-scheduled:",
    so the first live negotiation notice's REPLY_SENT read in_reply_to
    "litigation-scheduled:<notice>" (2026-10-10)."""
    mod, d1, broker, _ = lane
    _new_message_broker(mod, monkeypatch, broker)
    _negotiation_wake(mod)
    assert _bind(mod, {"task_id": TASK})["bound"] is True
    _draft(mod, [ADMIN], body="New offer on matter 915260.")
    sent = [m for a, m in d1.events() if a == "REPLY_SENT"]
    assert len(sent) == 1 and sent[0]["in_reply_to"] == f"negotiation-scheduled:{TASK}"


def test_a_scheduled_litigation_send_keeps_its_key(lane, monkeypatch) -> None:
    mod, d1, broker, _ = lane
    _new_message_broker(mod, monkeypatch, broker)
    _litigation_wake(mod, trigger="scheduled")
    assert _bind(mod, {"task_id": TASK})["bound"] is True
    _draft(mod, [ADMIN])
    sent = [m for a, m in d1.events() if a == "REPLY_SENT"]
    assert len(sent) == 1 and sent[0]["in_reply_to"] == f"litigation-scheduled:{TASK}"


def test_two_notices_each_send_once(lane, monkeypatch) -> None:
    mod, _d1, broker, _ = lane
    _new_message_broker(mod, monkeypatch, broker)
    _negotiation_wake(mod, session="offer-1", task=TASK)
    _negotiation_wake(mod, session="offer-2", task=OTHER_TASK)
    assert _bind(mod, {"task_id": TASK}, session="offer-1")["bound"] is True
    _draft(mod, [ADMIN], session="offer-1", call="c1")
    _draft(mod, [ADMIN], session="offer-1", call="c1b")
    assert _bind(mod, {"task_id": OTHER_TASK}, session="offer-2")["bound"] is True
    _draft(mod, [ADMIN], session="offer-2", call="c2")
    assert len(broker.bound_sends) == 2


@pytest.mark.parametrize("tool", SEND_TOOLS)
def test_a_negotiation_wake_may_call_no_send_tool(lane, tool) -> None:
    mod, _d1, _broker, _ = lane
    _negotiation_wake(mod)
    verdict = mod.on_pre_tool_call(
        tool_name=tool, args={"to": [ADMIN], "subject": SUBJECT}, session_id=WAKE
    )
    assert verdict is not None and verdict["action"] == "block"
    assert f"negotiation task {TASK}'s completion wake" in verdict["message"]


def test_a_negotiation_wake_answers_no_email(lane) -> None:
    mod, _d1, _broker, _ = lane
    _negotiation_wake(mod)
    out = json.loads(mod.binding.record_from_result(WAKE, _verdict("negotiation_task")))
    assert out["bound"] is False and "scheduled wake" in out["reason"]


# -- an SMD note (ss-console note_by_smd.py): root records a note on SMD's
# command and wakes the gateway. A reply-mode note (v1, no trigger line)
# answers the colleague's own email through the note task's binding, in their
# thread; a new-message note (v2, "Trigger: scheduled.") has no request email
# and binds the broker's ONE new message. Nothing else either way.


def _note_wake(mod, session: str = WAKE, task: str = TASK, scheduled: bool = False) -> None:
    # The runner's own wake (ss-console operator/runners/tasks/tasks/note_by_smd.py).
    trigger = "\nTrigger: scheduled." if scheduled else ""
    mod.on_pre_llm_call(
        session_id=session,
        sender_id="webhook:handoff",
        user_message=(
            f"Run the smd-note skill's DELIVER mode for note job {task}.\nKind: note.{trigger}"
        ),
    )


def test_a_note_wake_replies_through_a_note_binding(lane) -> None:
    """FALSIFIER: drop "note" from the wake regex and the wake is no wake: the
    task id binds as a demand task, which the broker looks up on the wrong ledger."""
    mod, d1, broker, _ = lane
    _note_wake(mod)
    assert _bind(mod, {"task_id": TASK})["bound"] is True
    assert broker.binds == [{"kind": "note_task", "task_id": TASK}]
    _draft(mod, [ADMIN])
    assert broker.bound_sends == [
        {"binding": {"kind": "note_task", "task_id": TASK}, "session_id": WAKE}
    ]
    sent = [m for a, m in d1.events() if a == "REPLY_SENT"]
    assert len(sent) == 1 and sent[0]["in_reply_to"] == GRAPH_ID


@pytest.mark.parametrize("tool", SEND_TOOLS)
def test_a_note_wake_may_call_no_send_tool(lane, tool) -> None:
    """FALSIFIER: drop "note" from the wake regex and a new email to anyone passes."""
    mod, _d1, _broker, _ = lane
    _note_wake(mod)
    verdict = mod.on_pre_tool_call(tool_name=tool, args={"to": [ADMIN]}, session_id=WAKE)
    assert verdict is not None and verdict["action"] == "block"
    assert f"note task {TASK}'s completion wake" in verdict["message"]


@pytest.mark.parametrize(
    "args",
    [
        {"internet_message_id": "<req@firm.example>"},
        {"graph_message_id": GRAPH_ID},
        {"task_id": OTHER_TASK},
    ],
)
def test_a_note_wake_bind_by_email_id_is_refused_before_the_broker(lane, args) -> None:
    mod, _d1, _broker, _ = lane
    _note_wake(mod)
    verdict = mod.on_pre_tool_call(tool_name="reply_bind", args=args, session_id=WAKE)
    assert verdict is not None and verdict["action"] == "block"
    assert (
        verdict["message"]
        == f"this is note task {TASK}'s wake; call reply_bind with task_id={TASK}"
    )


def test_a_note_wake_bind_by_its_own_task_id_passes_the_guard(lane) -> None:
    mod, _d1, _broker, _ = lane
    _note_wake(mod)
    for tool, args in (
        ("reply_bind", {"task_id": TASK}),
        ("mcp_msgraph_mail_create_draft", {}),
    ):
        assert mod.on_pre_tool_call(tool_name=tool, args=args, session_id=WAKE) is None, tool


def test_a_demand_binding_is_refused_in_a_note_wake(lane) -> None:
    mod, _d1, _broker, _ = lane
    _note_wake(mod)
    out = json.loads(mod.binding.record_from_result(WAKE, _verdict("demand_task")))
    assert out["bound"] is False
    assert out["reason"] == f"this wake is for note task {TASK}; it cannot answer another task"


def test_a_scheduled_note_wake_sends_one_new_message(lane, monkeypatch) -> None:
    """A new-message note: no request email, the broker binds new_message and
    sets recipient and subject. FALSIFIER: drop "note_job" from SCHEDULED_KINDS
    and the wake is never marked scheduled, so the binding is refused."""
    mod, d1, broker, _ = lane
    _new_message_broker(mod, monkeypatch, broker)
    _note_wake(mod, scheduled=True)
    assert mod.binding.TURN_SOURCES.scheduled(WAKE) is True
    out = _bind(mod, {"task_id": TASK})
    assert out["bound"] is True and out["mode"] == "new_message" and out["subject"] == SUBJECT
    assert broker.binds == [{"kind": "note_task", "task_id": TASK}]
    _draft(mod, [ADMIN], body="The hearing on matter 915260 moved to Friday.")
    assert broker.bound_sends == [
        {"binding": {"kind": "note_task", "task_id": TASK}, "session_id": WAKE}
    ]
    sent = [m for a, m in d1.events() if a == "REPLY_SENT"]
    assert len(sent) == 1 and sent[0]["in_reply_to"] == f"note-scheduled:{TASK}"


def test_a_reply_mode_note_wake_refuses_a_new_message(lane) -> None:
    """A v1 note wake (no trigger line) answers its colleague's email; the
    broker's new_message mode must not ride it. FALSIFIER: drop the scheduled
    check and a reply-mode note could mail out a new message."""
    mod, _d1, _broker, _ = lane
    _note_wake(mod)
    assert mod.binding.TURN_SOURCES.scheduled(WAKE) is False
    out = json.loads(mod.binding.record_from_result(WAKE, _new_message_verdict("note_task")))
    assert out["bound"] is False and "scheduled run's own wake" in out["reason"]
    assert mod.binding.SESSION_BINDINGS.get(WAKE) is None


def test_a_scheduled_note_wake_answers_no_email(lane) -> None:
    """No email asked for a new-message note, so it answers none."""
    mod, _d1, _broker, _ = lane
    _note_wake(mod, scheduled=True)
    out = json.loads(mod.binding.record_from_result(WAKE, _verdict("note_task")))
    assert out["bound"] is False and "scheduled wake" in out["reason"]
    assert mod.binding.SESSION_BINDINGS.get(WAKE) is None


def test_a_scheduled_note_wake_refuses_a_bind_by_email_id(lane) -> None:
    mod, _d1, _broker, _ = lane
    _note_wake(mod, scheduled=True)
    verdict = mod.on_pre_tool_call(
        tool_name="reply_bind", args={"internet_message_id": "<r@firm.example>"}, session_id=WAKE
    )
    assert verdict is not None and verdict["action"] == "block"


@pytest.mark.parametrize("tool", SEND_TOOLS)
def test_a_scheduled_note_wake_may_call_no_send_tool(lane, tool) -> None:
    mod, _d1, _broker, _ = lane
    _note_wake(mod, scheduled=True)
    verdict = mod.on_pre_tool_call(tool_name=tool, args={"to": [ADMIN]}, session_id=WAKE)
    assert verdict is not None and verdict["action"] == "block"
    assert f"note task {TASK}'s completion wake" in verdict["message"]


# -- the duplicate guard: a bound reply is keyed on its binding, not the email
# (2026-10-12, A&P drafting task: the request email's failure reply committed the
# email's id, and the task's delivery hours later was held as duplicate_reply and
# dropped until a gateway restart cleared the in-process guard)


def _email_turn(mod, session: str, message_id: str = GRAPH_ID) -> None:
    inbound.SESSION_INBOUND_ORIGIN.record(
        session,
        inbound.InboundOrigin(sender_address=ADMIN, message_id=message_id, inbox_id="op@x"),
    )
    inbound.SESSION_INBOUND_ORIGIN.note_turn_prompt(session, message_id)


def test_an_ack_to_the_request_does_not_suppress_the_tasks_delivery(lane) -> None:
    """FALSIFIER: key the guard on origin.message_id for a bound reply (the old
    code) and the delivery is held as duplicate_reply."""
    mod, d1, broker, _ = lane
    _email_turn(mod, "mail-1")
    _draft(mod, [ADMIN], session="mail-1", call="ack", body="Drafting could not start yet.")
    assert broker.plain_sends == [{"message_id": GRAPH_ID}]
    _drafting_wake(mod)
    assert _bind(mod, {"task_id": TASK})["bound"] is True
    _draft(mod, [ADMIN], call="deliver")
    assert broker.bound_sends == [
        {"binding": {"kind": "drafting_task", "task_id": TASK}, "session_id": WAKE}
    ]
    assert not any(m["reason"] == "duplicate_reply" for m in _held(d1))


def test_two_drafts_in_one_task_wake_send_once(lane) -> None:
    mod, d1, broker, _ = lane
    _drafting_wake(mod)
    assert _bind(mod, {"task_id": TASK})["bound"] is True
    _draft(mod, [ADMIN], call="c1")
    _draft(mod, [ADMIN], call="c2")
    assert len(broker.bound_sends) == 1
    assert [m["reason"] for m in _held(d1)] == ["duplicate_reply"]


def test_two_replies_to_one_email_in_ordinary_turns_hold_the_second(lane) -> None:
    mod, d1, broker, _ = lane
    _email_turn(mod, "mail-1")
    _draft(mod, [ADMIN], session="mail-1", call="c1")
    _email_turn(mod, "mail-2")
    _draft(mod, [ADMIN], session="mail-2", call="c2")
    assert broker.plain_sends == [{"message_id": GRAPH_ID}]
    assert [m["reason"] for m in _held(d1)] == ["duplicate_reply"]


def test_a_held_ack_does_not_block_the_tasks_delivery_after_a_restart(lane) -> None:
    """The guard behaves the same with or without a fresh process: a new
    RepliedOnce (a restart) and a carried-over one both let the delivery out."""
    mod, _d1, broker, _ = lane
    _email_turn(mod, "mail-1")
    _draft(mod, [ADMIN], session="mail-1", call="ack")
    mod._REPLIED = mod.relay.RepliedOnce()
    _drafting_wake(mod)
    assert _bind(mod, {"task_id": TASK})["bound"] is True
    _draft(mod, [ADMIN], call="deliver")
    assert len(broker.bound_sends) == 1


def test_an_ordinary_turn_after_a_bound_delivery_still_holds(lane) -> None:
    """The bound send also commits the email's id, so the once-per-email rule
    for ordinary turns is no weaker than before."""
    mod, d1, broker, _ = lane
    _drafting_wake(mod)
    assert _bind(mod, {"task_id": TASK})["bound"] is True
    _draft(mod, [ADMIN], call="deliver")
    _email_turn(mod, "mail-1")
    _draft(mod, [ADMIN], session="mail-1", call="c1")
    assert broker.plain_sends == []
    assert [m["reason"] for m in _held(d1)] == ["duplicate_reply"]


# -- working drafts (ashton-price 2026-10-12: 50+ drafts left in the operator
# mailbox's Drafts folder, each a reply that had gone out as a new message)


@pytest.fixture
def drafts(lane, monkeypatch):
    mod, d1, broker, yaml_path = lane
    discarded: list[str] = []

    def discard_draft(draft_id):
        discarded.append(draft_id)
        return "discarded"

    monkeypatch.setattr(mod.msgraph_broker, "discard_draft", discard_draft)
    monkeypatch.setattr(mod, "_WORKING_DRAFTS", mod.working_drafts.WorkingDrafts(), raising=False)
    return mod, d1, broker, yaml_path, discarded


def _graph_draft(mod, to, draft_id, session="mail-1", call=None, body="Filed both to the matter."):
    """create_draft as Hermes reports it: the connector's draft in the dispatcher envelope."""
    mod.on_post_tool_call(
        tool_name="mcp_msgraph_mail_create_draft",
        args={"to": to, "subject": "Re: demand prep", "body_text": body},
        result=json.dumps({"result": json.dumps({"id": draft_id, "isDraft": True})}),
        session_id=session,
        tool_call_id=call or draft_id,
    )


def test_a_sent_reply_discards_its_working_draft(drafts) -> None:
    """FALSIFIER: drop step (h) and the draft stays in Drafts after the send."""
    mod, _d1, broker, _, discarded = drafts
    _email_turn(mod, "mail-1")
    _graph_draft(mod, [ADMIN], "draft-1")
    assert broker.plain_sends == [{"message_id": GRAPH_ID}]
    assert discarded == ["draft-1"]


def test_held_drafts_a_sent_redraft_superseded_are_discarded_with_it(drafts) -> None:
    """The 21:45:56 / 21:46:02 / 21:46:07 shape: two held drafts, one sent."""
    mod, _d1, broker, _, discarded = drafts
    _email_turn(mod, "mail-1")
    _graph_draft(mod, [OTHER], "draft-1")
    _graph_draft(mod, [OTHER], "draft-2")
    assert discarded == [] and broker.plain_sends == []
    _graph_draft(mod, [ADMIN], "draft-3")
    assert len(broker.plain_sends) == 1
    assert discarded == ["draft-1", "draft-2", "draft-3"]


def test_a_draft_the_checklist_held_is_discarded_when_its_redraft_is_sent(drafts) -> None:
    """A&P, November 2026: a reply held by the output checklist, redrafted
    seconds later and sent. Both versions are copies of a reply that went out."""
    mod, d1, broker, _, discarded = drafts
    _email_turn(mod, "mail-1")
    _graph_draft(mod, [ADMIN], "draft-held", body="**Note:** both are filed to the matter.")
    assert [m["reason"] for m in _held(d1)] == ["output_checklist"]
    assert broker.plain_sends == [] and discarded == []
    _graph_draft(mod, [ADMIN], "draft-sent", body="Both are filed to the matter.")
    assert len(broker.plain_sends) == 1
    assert discarded == ["draft-held", "draft-sent"]


def test_a_draft_after_its_reply_went_out_is_discarded(drafts) -> None:
    mod, d1, _broker, _, discarded = drafts
    _email_turn(mod, "mail-1")
    _graph_draft(mod, [ADMIN], "draft-1")
    _graph_draft(mod, [ADMIN], "draft-2")
    assert [m["reason"] for m in _held(d1)] == ["duplicate_reply"]
    assert discarded == ["draft-1", "draft-2"]


def test_a_draft_left_for_staff_is_kept(drafts) -> None:
    """sender_not_on_roster leaves the drafted reply for a person: never discarded,
    not even when a later reply to someone else goes out."""
    mod, d1, broker, _, discarded = drafts
    inbound.SESSION_INBOUND_ORIGIN.record(
        "mail-x",
        inbound.InboundOrigin(
            sender_address="stranger@elsewhere.example", message_id="graph-x", inbox_id="op@x"
        ),
    )
    inbound.SESSION_INBOUND_ORIGIN.note_turn_prompt("mail-x", "graph-x")
    _graph_draft(mod, ["stranger@elsewhere.example"], "draft-staff", session="mail-x")
    assert [m["reason"] for m in _held(d1)] == ["sender_not_on_roster"]
    _email_turn(mod, "mail-1")
    _graph_draft(mod, [ADMIN], "draft-1")
    assert len(broker.plain_sends) == 1
    assert discarded == ["draft-1"]


def test_a_reply_held_and_never_sent_keeps_its_draft(drafts) -> None:
    mod, d1, broker, _, discarded = drafts
    _email_turn(mod, "mail-1")
    _graph_draft(
        mod,
        [ADMIN],
        "draft-1",
        body="Per Smith v. Jones, 123 F.3d 456 (9th Cir. 1999), the lien is waived.",
    )
    assert broker.plain_sends == [] and _held(d1)
    assert discarded == []


def test_a_reply_queued_for_release_keeps_its_draft(drafts, monkeypatch) -> None:
    mod, _d1, _broker, _, discarded = drafts
    _rate_hold_everything(mod, monkeypatch)
    _email_turn(mod, "mail-1")
    _graph_draft(mod, [ADMIN], "draft-1")
    assert mod._HELD_STORE.pending_count() == 1
    assert discarded == []


def test_a_bound_delivery_discards_its_working_draft(drafts) -> None:
    mod, _d1, broker, _, discarded = drafts
    _drafting_wake(mod)
    assert _bind(mod, {"task_id": TASK})["bound"] is True
    _graph_draft(mod, [ADMIN], "draft-w", session=WAKE)
    assert len(broker.bound_sends) == 1
    assert discarded == ["draft-w"]


def test_an_agentmail_seat_discards_nothing(drafts) -> None:
    mod, _d1, _broker, yaml_path, discarded = drafts
    yaml_path.write_text(_SEAT_YAML.format(adapter="agentmail"))
    _email_turn(mod, "mail-1")
    _graph_draft(mod, [ADMIN], "draft-1")
    assert discarded == []


def test_a_failed_discard_never_fails_the_reply(drafts, monkeypatch) -> None:
    mod, d1, broker, _, _discarded = drafts

    def boom(_draft_id):
        raise mod.msgraph_broker.MsGraphBrokerUnavailable("down")

    monkeypatch.setattr(mod.msgraph_broker, "discard_draft", boom)
    _email_turn(mod, "mail-1")
    _graph_draft(mod, [ADMIN], "draft-1")
    assert len(broker.plain_sends) == 1
    assert len([m for a, m in d1.events() if a == "REPLY_SENT"]) == 1


@pytest.mark.parametrize(
    "result",
    [
        json.dumps({"id": "d-1", "isDraft": True}),
        json.dumps({"result": json.dumps({"id": "d-1", "isDraft": True})}),
        {"result": {"id": "d-1"}},
    ],
)
def test_the_draft_id_is_read_through_the_envelopes(result) -> None:
    wd = load_plugin("hermes-smd-reply").working_drafts
    assert wd.draft_id_of(result) == "d-1"


@pytest.mark.parametrize(
    "result",
    [None, "", "not json", json.dumps({"id": "d-1", "isDraft": False}), json.dumps({"error": "x"})],
)
def test_no_draft_id_is_invented(result) -> None:
    wd = load_plugin("hermes-smd-reply").working_drafts
    assert wd.draft_id_of(result) == ""


# -- a held task's fixed wording (ss-console 2026-10-24, task 01M5MWGB). The broker
# refuses a held litigation or chronology reply whose words are not its hold
# class's fixed wording, quoting the exact text. The overlay must hand that text
# to the model as a hold to redraft from, not bury it as a send failure.

HELD_TEXT = (
    "The litigation status list is not filed yet, and nothing new has been put in the "
    "firm's Operator Library. Nothing is needed from you; I'm finishing it, and the "
    "next message you get about this list will be the filed list."
)
IMPROVISED = "The litigation status list was not produced. Tell me if you want it run again."


def _held_wording_broker(mod, monkeypatch, broker) -> None:
    from shared.workspace_broker import BrokerError

    def bind_reply(req):
        broker.binds.append(req)
        return {
            "ok": True,
            "bound": True,
            "sender": ADMIN,
            "graph_message_id": GRAPH_ID,
            "fixed_wording": [HELD_TEXT],
            "held_wording": [HELD_TEXT],
        }

    def send_bound_reply(req, comment, *, html="", session_id="", matter_ref=None):
        if comment.strip() != HELD_TEXT:
            raise BrokerError(
                f'fixed_wording: nothing was sent. Send exactly this: "{HELD_TEXT}".',
                code="FixedWordingRefused",
            )
        broker.bound_sends.append({"binding": req, "session_id": session_id})
        return "<sent@firm.example>"

    monkeypatch.setattr(mod.msgraph_broker, "bind_reply", bind_reply)
    monkeypatch.setattr(mod.msgraph_broker, "send_bound_reply", send_bound_reply)


def _draft_told(mod, body: str, call: str) -> str:
    """The draft and both hooks; what the model reads back from create_draft."""
    _draft(mod, [ADMIN], call=call, body=body)
    out = mod.on_transform_tool_result(
        tool_name="mcp_msgraph_mail_create_draft",
        args={"to": [ADMIN], "subject": "Re: list", "body_text": body},
        result='{"draft_id": "d1"}',
        session_id=WAKE,
        tool_call_id=call,
    )
    return out if isinstance(out, str) else ""


def test_the_bind_hands_the_model_the_fixed_wording(lane, monkeypatch) -> None:
    mod, _d1, broker, _ = lane
    _held_wording_broker(mod, monkeypatch, broker)
    _litigation_wake(mod)
    out = _bind(mod, {"task_id": TASK})
    assert out["bound"] is True and out["fixed_wording"] == [HELD_TEXT]
    assert out["held_wording"] == [HELD_TEXT]
    assert "exactly the fixed_wording text" in out["message"]


def _bind_returning(mod, monkeypatch, **keys) -> dict:
    verdict = {"ok": True, "bound": True, "sender": ADMIN, "graph_message_id": GRAPH_ID, **keys}
    monkeypatch.setattr(mod.msgraph_broker, "bind_reply", lambda _req: verdict)
    _litigation_wake(mod)
    return _bind(mod, {"task_id": TASK})


def test_a_delivered_row_in_observe_tells_the_model_nothing_about_wording(
    lane, monkeypatch
) -> None:
    """The broker sends no key on a reply it will not refuse, and the bind's
    message then says nothing of wording: the model drafts as it does today."""
    mod, _d1, _broker, _ = lane
    out = _bind_returning(mod, monkeypatch)
    assert out["bound"] is True and "fixed_wording" not in out and "held_wording" not in out
    assert "wording" not in out["message"] and "Any other words are refused" not in out["message"]


def test_a_held_row_in_observe_reads_as_it_always_has(lane, monkeypatch) -> None:
    """The old key and the old sentence, for the skills deployed today."""
    mod, _d1, _broker, _ = lane
    out = _bind_returning(mod, monkeypatch, held_wording=[HELD_TEXT])
    assert out["held_wording"] == [HELD_TEXT] and "fixed_wording" not in out
    assert (
        "This task is held: the reply's whole body must be exactly the held_wording text"
        in out["message"]
    )
    assert "fixed_wording" not in out["message"]


def test_a_refused_held_wording_is_told_with_the_exact_text_and_the_retry_goes(
    lane, monkeypatch
) -> None:
    """FALSIFIER: without the FixedWordingRefused branch the refusal becomes
    send_failed ("Do not resend ... Escalate") and the quoted text is dropped."""
    mod, d1, broker, _ = lane
    _held_wording_broker(mod, monkeypatch, broker)
    _litigation_wake(mod)
    _bind(mod, {"task_id": TASK})
    told = _draft_told(mod, IMPROVISED, "c1")
    assert broker.bound_sends == []
    assert HELD_TEXT in told and "exactly the text below" in told
    assert "Escalate" not in told and "Do not resend" not in told
    assert [m["reason"] for m in _held(d1)] == ["fixed_wording"]
    assert [m["wake_task_id"] for m in _held(d1)] == [TASK]
    assert not [a for a, _m in d1.events() if a == "REPLY_FAILED"]
    # The retry with the exact text goes out in the same turn.
    retold = _draft_told(mod, HELD_TEXT, "c2")
    assert len(broker.bound_sends) == 1 and "NOT SENT" not in retold


@pytest.mark.parametrize("code", ["FixedWordingRefused", "HeldWordingRefused"])
def test_both_names_of_the_wording_refusal_are_a_redraft_never_a_failure(code: str) -> None:
    """The broker's code is ``FixedWordingRefused`` since 2026-11-04; the old
    name maps the same way, so neither becomes send_failed ("Escalate")."""
    from shared.workspace_broker import BrokerError

    mod = load_plugin("hermes-smd-reply")
    got = mod.relay.reply_failure(
        BrokerError("fixed_wording: Send exactly this.", code=code), "reply"
    )
    assert isinstance(got, mod.relay.FixedWordingRefused)


def test_a_second_wording_refusal_still_names_the_text() -> None:
    mod = load_plugin("hermes-smd-reply")
    text = mod.notice.render(
        mod.notice.HoldNotice(
            reason="fixed_wording",
            recipient=ADMIN,
            message_id="m",
            attempt=3,
            detail=f'Send exactly this: "{HELD_TEXT}".',
        )
    )
    assert HELD_TEXT in text and "Do NOT redraft" not in text


# -- a task's delivery reply never speaks the system's vocabulary (2026-11-03)
#
# A delivered mediation brief's reply told the requesting attorney "The job
# searched his reports" and "The job's source for this is the complaint". The
# skill said to report the files and the marked items; nothing checked the words.


_TASK_WORDS = (
    "The mediation brief is filed to matter 900201. The job searched his reports and the "
    "job's source for this is the complaint."
)
_FIRM_WORDS = (
    "The mediation brief is filed to matter 900201. His reports were searched, and the "
    "source for this is the complaint. He could not return to the job until March."
)


def test_a_drafting_delivery_reply_naming_the_task_never_goes_out(lane) -> None:
    """Since 2026-11-05 a drafting task's reply is the broker's words whatever
    the model drafts (task_reply): the attorney never reads "The job searched
    his reports", and nothing is held for a redraft that cannot change it."""
    mod, d1, broker, _ = lane
    _drafting_wake(mod)
    _bind(mod, {"task_id": TASK})
    _draft(mod, [ADMIN], body=_TASK_WORDS)
    assert broker.comments == [DRAFTING_WORDS] and not _held(d1)


def test_the_same_reply_in_the_firms_terms_goes(lane) -> None:
    """The happy path the refusal above means nothing without, carrying the
    employment sense of "the job" a personal injury file holds."""
    mod, d1, broker, _ = lane
    _drafting_wake(mod)
    _bind(mod, {"task_id": TASK})
    _draft(mod, [ADMIN], body=_FIRM_WORDS)
    assert not _held(d1) and len(broker.bound_sends) == 1


def test_a_demand_delivery_reply_meets_the_same_rule(lane) -> None:
    mod, d1, broker, _ = lane
    _wake(mod)
    _bind(mod, {"task_id": TASK})
    _draft(mod, [ADMIN], body="The demand job filed the letter to matter 900201.")
    assert broker.bound_sends == [] and "system_vocabulary" in json.dumps(_held(d1))


def test_only_a_tasks_bound_reply_is_a_task_reply() -> None:
    mod = load_plugin("hermes-smd-reply")
    assert mod._is_job_reply(None) is False
    note = mod.binding.Binding(
        sender=ADMIN, request=(("kind", "note_task"), ("task_id", TASK)), graph_message_id=GRAPH_ID
    )
    drafting = mod.binding.Binding(
        sender=ADMIN,
        request=(("kind", "drafting_task"), ("task_id", TASK)),
        graph_message_id=GRAPH_ID,
    )
    # An SMD note's words are SMD's, recorded verbatim: never this rule's.
    assert mod._is_job_reply(note) is False and mod._is_job_reply(drafting) is True
