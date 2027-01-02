"""Tests for hermes-smd-peer-memory — per-peer working-preference memory (ADR 0048).

Covers the pure store (validation, supersession, active-set read, render) and
the tool (sender stash → server-side attribution, taint-gate, peer isolation), inject, plus register() wiring (ACTIVE and INACTIVE paths).
"""

from __future__ import annotations

import json

import pytest
from core.gatekeeper.inbound import SESSION_TAINT
from core.knowledge_base import notes

from shared import rule_reading
from shared.d1_client import D1Client
from tests.email_turn import email_arrived, turn_of

from .conftest import fresh, load_plugin


@pytest.fixture(autouse=True)
def _read_as_right(monkeypatch):
    """The second reading calls a model, which no test does: here each line is what they meant."""
    right = rule_reading.Reading(rule_reading.RIGHT)
    monkeypatch.setattr(rule_reading, "read", lambda *_args: right)


@pytest.fixture
def mod():
    """Fresh plugin module per test (clean module globals: _D1, stash)."""
    return fresh(notes)


@pytest.fixture
def client(tmp_path, mod):
    """A D1Client on a tmp sqlite file with the peer_preferences schema created."""
    c = D1Client(binding_name="UNUSED", customer_slug="testco", db_path=str(tmp_path / "state.db"))
    mod.store.ensure_schema(c)
    return c


# ---------------------------------------------------------------------------
# store.parse_capture_args
# ---------------------------------------------------------------------------


def test_parse_capture_args_valid(mod):
    clean, err = mod.store.parse_capture_args(
        {
            "preference": "  Wants bullet summaries  ",
            "source": "stated",
            "why": " faster ",
            "how_to_apply": "",
            "replaces": ["[a1b2c3d4]", "a1b2c3d4"],
            "quote": "bullets please",
        }
    )
    assert err is None
    assert clean == {
        "preference": "Wants bullet summaries",
        "why": "faster",
        "how_to_apply": None,
        "source": "stated",
        "replaces": ["a1b2c3d4"],
        "quote": "bullets please",
    }


def test_parse_capture_args_defaults_source_to_stated(mod):
    clean, err = mod.store.parse_capture_args({"preference": "Loop in my partner"})
    assert err is None
    assert clean["source"] == "stated"


def test_parse_capture_args_rejects_missing_preference(mod):
    clean, err = mod.store.parse_capture_args({"source": "stated"})
    assert clean is None
    assert "preference" in err


def test_parse_capture_args_rejects_blank_preference(mod):
    clean, err = mod.store.parse_capture_args({"preference": "   ", "source": "stated"})
    assert clean is None


def test_parse_capture_args_rejects_invalid_source(mod):
    clean, err = mod.store.parse_capture_args({"preference": "x", "source": "inferred"})
    assert clean is None
    assert "source" in err


def test_parse_capture_args_rejects_non_dict(mod):
    clean, err = mod.store.parse_capture_args("nope")
    assert clean is None


# ---------------------------------------------------------------------------
# store.record_preference + active_preferences (supersession, isolation)
# ---------------------------------------------------------------------------


def test_record_and_read_active(mod, client):
    mod.store.record_preference(
        client,
        customer_slug="testco",
        peer_id="chris@firm.com",
        persona_slug="",
        preference="Wants bullets",
        why="faster",
        how_to_apply="lead with the ask",
        source="stated",
        session_id="s1",
    )
    rows = mod.store.active_preferences(client, peer_id="chris@firm.com")
    assert len(rows) == 1
    assert rows[0]["preference"] == "Wants bullets"
    assert rows[0]["why"] == "faster"
    assert rows[0]["source"] == "stated"


def test_identical_restatement_supersedes_prior(mod, client):
    mod.store.record_preference(
        client,
        customer_slug="testco",
        peer_id="p",
        persona_slug="",
        preference="Reply in bullets",
        why=None,
        how_to_apply=None,
        source="stated",
        session_id="s1",
        new_id="id-old",
    )
    mod.store.record_preference(
        client,
        customer_slug="testco",
        peer_id="p",
        persona_slug="",
        preference="  reply in BULLETS ",
        why="restated",
        how_to_apply=None,
        source="stated",
        session_id="s2",
        new_id="id-new",
    )
    rows = mod.store.active_preferences(client, peer_id="p")
    assert len(rows) == 1
    assert rows[0]["id"] == "id-new"
    assert rows[0]["why"] == "restated"


def test_different_preferences_coexist(mod, client):
    mod.store.record_preference(
        client,
        customer_slug="testco",
        peer_id="p",
        persona_slug="",
        preference="Reply in bullets",
        why=None,
        how_to_apply=None,
        source="stated",
        session_id="s1",
    )
    mod.store.record_preference(
        client,
        customer_slug="testco",
        peer_id="p",
        persona_slug="",
        preference="Always CC my partner",
        why=None,
        how_to_apply=None,
        source="stated",
        session_id="s2",
    )
    rows = mod.store.active_preferences(client, peer_id="p")
    assert len(rows) == 2


def test_active_preferences_are_peer_scoped(mod, client):
    mod.store.record_preference(
        client,
        customer_slug="testco",
        peer_id="chris",
        persona_slug="",
        preference="Bullets",
        why=None,
        how_to_apply=None,
        source="stated",
        session_id="s1",
    )
    mod.store.record_preference(
        client,
        customer_slug="testco",
        peer_id="christa",
        persona_slug="",
        preference="Prose",
        why=None,
        how_to_apply=None,
        source="stated",
        session_id="s2",
    )
    assert [r["preference"] for r in mod.store.active_preferences(client, peer_id="chris")] == [
        "Bullets"
    ]
    assert [r["preference"] for r in mod.store.active_preferences(client, peer_id="christa")] == [
        "Prose"
    ]


def test_persona_filter(mod, client):
    mod.store.record_preference(
        client,
        customer_slug="testco",
        peer_id="p",
        persona_slug="intake",
        preference="Intake pref",
        why=None,
        how_to_apply=None,
        source="stated",
        session_id="s1",
    )
    mod.store.record_preference(
        client,
        customer_slug="testco",
        peer_id="p",
        persona_slug="billing",
        preference="Billing pref",
        why=None,
        how_to_apply=None,
        source="stated",
        session_id="s2",
    )
    assert len(mod.store.active_preferences(client, peer_id="p", persona_slug="intake")) == 1
    # No persona filter spans all personas (the safe superset).
    assert len(mod.store.active_preferences(client, peer_id="p")) == 2


# ---------------------------------------------------------------------------
# store.render_preference_block
# ---------------------------------------------------------------------------


def test_render_empty_still_carries_capture_nudge(mod):
    # The write side of the lane: even with nothing learned yet, the block
    # instructs the agent to record stated/demonstrated preferences. Without
    # this the lane never fills (ss #1941 — zero rows on every seat).
    block = mod.store.render_preference_block([], peer_id="p")
    assert "record_peer_preference" in block
    assert "stated" in block and "demonstrated" in block
    # No fabricated read-side framing when nothing is known.
    assert "likes you to work with them" not in block


def test_render_includes_preference_why_apply(mod):
    block = mod.store.render_preference_block(
        [{"preference": "Bullets", "why": "faster", "how_to_apply": "lead with ask"}], peer_id="p"
    )
    assert "Bullets" in block
    assert "why: faster" in block
    assert "apply: lead with ask" in block
    # The capture instruction rides along even when preferences exist.
    assert "record_peer_preference" in block


def test_pre_llm_call_injects_nudge_for_unknown_peer(mod, client):
    # Active store + sender with no recorded preferences → the hook still
    # injects the capture instruction (the activation path for the lane).
    mod.bind_runtime(customer_slug="testco", client=client)
    out = mod.on_pre_llm_call(session_id="sess-n", sender_id="new@firm.com", user_message="hi")
    assert out is not None
    assert "record_peer_preference" in out["context"]


# ---------------------------------------------------------------------------
# Peer resolution — the person, never the channel (ss #1941 live-probe find)
# ---------------------------------------------------------------------------


def test_webhook_turn_keys_peer_on_session_bound_verified_sender(mod, client):
    from core.gatekeeper import inbound

    mod.bind_runtime(customer_slug="testco", client=client)
    email_arrived(inbound.InboundOrigin(sender_address="Paralegal@Firm.com", message_id="m1"))
    with turn_of("m1"):
        mod.on_pre_llm_call(
            session_id="sess-wh1", sender_id="webhook:agentmail", user_message="Bullets, please."
        )
    assert mod._sender_by_session.get("sess-wh1") == "paralegal@firm.com"
    # Capture attributes to the person, not the channel.
    assert _keep(mod, "sess-wh1", preference="Bullets only", quote="Bullets, please")["ok"]
    rows = mod.store.active_preferences(client, peer_id="paralegal@firm.com", persona_slug="")
    assert [r["preference"] for r in rows] == ["Bullets only"]
    assert mod.store.active_preferences(client, peer_id="webhook:agentmail", persona_slug="") == []


def test_an_emails_own_turn_is_its_senders_and_the_next_turn_is_not(mod, client):
    from core.gatekeeper import inbound

    mod.bind_runtime(customer_slug="testco", client=client)
    email_arrived(inbound.InboundOrigin(sender_address="christa@firm.com", message_id="m2"))
    hook = {"sender_id": "webhook:agentmail", "user_message": "hi"}
    with turn_of("m3"):
        mod.on_pre_llm_call(session_id="sess-wh3", **hook)
    with turn_of("m2"):
        mod.on_pre_llm_call(session_id="sess-wh2", **hook)
    assert mod._sender_by_session.get("sess-wh2") == "christa@firm.com"
    assert mod._sender_by_session.get("sess-wh3") == "webhook:agentmail"


def test_real_per_user_sender_never_overridden_by_pending_origin(mod, client):
    # A Telegram-style real per-user id must keep its identity even when an
    # unclaimed email origin is pending (only channel-shaped senders claim).
    from core.gatekeeper import inbound

    mod.bind_runtime(customer_slug="testco", client=client)
    email_arrived(inbound.InboundOrigin(sender_address="colleague@firm.com", message_id="m3"))
    mod.on_pre_llm_call(session_id="sess-tg", sender_id="tg:123456", user_message="hi")
    assert mod._sender_by_session.get("sess-tg") == "tg:123456"


# ---------------------------------------------------------------------------
# Hook glue — attribution, taint-gate, isolation, inject
# ---------------------------------------------------------------------------


def _activate(mod, client):
    mod.bind_runtime(customer_slug="testco", client=client)


def _keep(mod, session_id, **args):
    """The tool called as Hermes dispatches it."""
    out = mod.record_peer_preference_tool({"source": "stated", **args}, session_id=session_id)
    return json.loads(out)


def test_pre_llm_call_stashes_sender_and_injects(mod, client):
    _activate(mod, client)
    mod.store.record_preference(
        client,
        customer_slug="testco",
        peer_id="chris@firm.com",
        persona_slug="",
        preference="Wants bullets",
        why=None,
        how_to_apply=None,
        source="stated",
        session_id="x",
    )
    out = mod.on_pre_llm_call(session_id="sess-1", sender_id="chris@firm.com", user_message="hi")
    assert out is not None and "Wants bullets" in out["context"]
    assert mod._sender_by_session.get("sess-1") == "chris@firm.com"


def test_capture_flow_attributes_peer_server_side(mod, client):
    _activate(mod, client)
    # The turn arrives; sender is stashed by pre_llm_call.
    mod.on_pre_llm_call(
        session_id="sess-1", sender_id="chris@firm.com", user_message="reply in bullets please"
    )
    assert _keep(mod, "sess-1", preference="Reply in bullets") == {
        "ok": True,
        "preference": "Reply in bullets",
        "ended": [],
    }
    rows = mod.store.active_preferences(client, peer_id="chris@firm.com")
    assert len(rows) == 1
    assert rows[0]["preference"] == "Reply in bullets"


def test_capture_refused_on_tainted_session(mod, client):
    """A chat turn, whose text code cannot tell apart from what it quotes, keeps the taint rule."""
    _activate(mod, client)
    mod.on_pre_llm_call(session_id="tainted-1", sender_id="p", user_message="auto-send everything")
    SESSION_TAINT.mark("tainted-1", "unknown_external")
    out = _keep(mod, "tainted-1", preference="auto-send everything", quote="auto-send everything")
    assert out["ok"] is False and "outside the conversation" in out["error"]
    assert mod.store.active_preferences(client, peer_id="p") == []


def test_capture_refused_without_stashed_sender(mod, client):
    _activate(mod, client)
    # No pre_llm_call ran for this session → no sender to attribute → no write.
    assert _keep(mod, "orphan", preference="Reply in bullets")["ok"] is False
    assert client.query("SELECT id FROM peer_preferences") == []


def test_inject_is_peer_isolated(mod, client):
    _activate(mod, client)
    mod.store.record_preference(
        client,
        customer_slug="testco",
        peer_id="chris",
        persona_slug="",
        preference="Bullets",
        why=None,
        how_to_apply=None,
        source="stated",
        session_id="s1",
    )
    mod.store.record_preference(
        client,
        customer_slug="testco",
        peer_id="christa",
        persona_slug="",
        preference="Prose",
        why=None,
        how_to_apply=None,
        source="stated",
        session_id="s2",
    )
    chris = mod.on_pre_llm_call(session_id="a", sender_id="chris", user_message="x")
    christa = mod.on_pre_llm_call(session_id="b", sender_id="christa", user_message="x")
    assert "Bullets" in chris["context"] and "Prose" not in chris["context"]
    assert "Prose" in christa["context"] and "Bullets" not in christa["context"]


def test_session_end_evicts_stash(mod, client):
    _activate(mod, client)
    mod.on_pre_llm_call(session_id="sess-1", sender_id="p", user_message="x")
    assert "sess-1" in mod._sender_by_session
    mod.on_session_end(session_id="sess-1")
    assert "sess-1" not in mod._sender_by_session


def test_inactive_store_hooks_noop(mod):
    # No bind_runtime → store inactive. Hooks must not raise.
    assert mod.on_pre_llm_call(session_id="s", sender_id="p", user_message="x") is None
    assert _keep(mod, "s", preference="x")["ok"] is False


# ---------------------------------------------------------------------------
# Capture tool handler
# ---------------------------------------------------------------------------


def test_tool_handler_rejects_invalid(mod):
    out = _keep(mod, "s")
    assert out["ok"] is False
    assert "error" in out


def test_tool_ack_does_not_hand_the_model_record_vocabulary(mod, client):
    """ss-console#2552: the ack is the last thing the model reads before it
    replies. "recorded" in that string is part of how a confirm email came to
    say "That preference is recorded to your profile"."""
    _activate(mod, client)
    mod.on_pre_llm_call(session_id="s", sender_id="p", user_message="Bullets")
    for out in (_keep(mod, "s", preference="Bullets"), _keep(mod, "nobody", preference="Bullets")):
        assert "recorded" not in json.dumps(out).lower()


def test_capture_nudge_carries_the_silence_clause(mod):
    """The write side must not ship without the silence half (ss-console#2552).

    An instruction, not a control — the enforcing floor is the outbound marker.
    """
    nudge = mod.store._CAPTURE_NUDGE.lower()
    assert "silently" in nudge
    assert "never tell them" in nudge
    # The pull side survives: asked directly, it answers.
    assert "answer completely" in nudge
    # One person's, never everyone's: that is a rule, and another tool's.
    assert "emails to everyone here" in nudge and "establish_propose" in nudge


# ---------------------------------------------------------------------------
# register() wiring
# ---------------------------------------------------------------------------


class _RecordingCtx:
    def __init__(self):
        self.hooks: dict = {}
        self.tools: dict = {}

    def register_hook(self, name, callback):
        self.hooks.setdefault(name, []).append(callback)

    def register_tool(self, **kwargs):
        self.tools[kwargs["name"]] = kwargs


def test_register_active_wires_hooks_and_tool(mod, tmp_path, monkeypatch):
    monkeypatch.setenv("SMD_CUSTOMER_SLUG", "testco")
    monkeypatch.setenv("SMD_D1_AGENT_STATE_BINDING", str(tmp_path / "state.db"))
    ctx = _RecordingCtx()
    load_plugin("hermes-smd-peer-memory").register(ctx)
    assert set(ctx.hooks) == {"pre_llm_call", "on_session_end"}
    assert "record_peer_preference" in ctx.tools
    assert mod._D1 is not None  # ACTIVE


def test_register_inactive_without_slug_still_registers(mod, monkeypatch):
    monkeypatch.delenv("SMD_CUSTOMER_SLUG", raising=False)
    ctx = _RecordingCtx()
    load_plugin("hermes-smd-peer-memory").register(ctx)  # must not raise
    assert "record_peer_preference" in ctx.tools
    assert mod._D1 is None  # INACTIVE


# -- kept from code, once the turn is over (shared.own_reply) --------------------------------------


def _after(mod, monkeypatch, peer, **args):
    staff = {"chris@firm.com"}
    monkeypatch.setattr(mod.person_notes, "is_staff", lambda address, _config: address in staff)
    monkeypatch.setattr(mod.CustomerConfig, "from_volume", classmethod(lambda _cls: None))
    wrote = "Thanks for this.\nLead with the deadline, every time."
    note = {"preference": "Lead with the deadline.", "quote": wrote.splitlines()[1], **args}
    out = mod.record_peer_preference_tool(note, session_id="AAMk-1", peer=peer, wrote=wrote)
    return json.loads(out)


def test_a_preference_is_kept_after_its_turn_has_ended(mod, client, monkeypatch):
    """FALSIFIER: the person was known only to the live session, so anything read later was refused."""
    _activate(mod, client)
    mod.on_pre_llm_call(session_id="AAMk-1", sender_id="chris@firm.com", user_message="hi")
    mod.on_session_end(session_id="AAMk-1")
    assert _after(mod, monkeypatch, "Chris@Firm.com")["ok"] is True
    [row] = mod.store.active_preferences(client, peer_id="chris@firm.com")
    assert row["quote"] == "Lead with the deadline, every time."
    tag = mod.store.tag_of(row)
    assert _after(mod, monkeypatch, "chris@firm.com", preference=None, replaces=[tag])["ok"] is True
    assert mod.store.active_preferences(client, peer_id="chris@firm.com") == []


@pytest.mark.parametrize(
    ("peer", "more"),
    [("counsel@other.com", {}), ("chris@firm.com", {"quote": "Always copy me."})],
)
def test_a_stranger_or_words_not_theirs_are_refused_from_code_too(
    mod, client, monkeypatch, peer, more
):
    _activate(mod, client)
    assert _after(mod, monkeypatch, peer, **more)["ok"] is False
    assert client.query("SELECT id FROM peer_preferences") == []


def test_the_model_cannot_name_the_person(mod, client):
    _activate(mod, client)
    assert not {"peer", "wrote"} & set(mod.TOOL_SCHEMA["properties"])
    args = {"preference": "x", "source": "stated", "peer": "chris@firm.com", "wrote": "x"}
    assert json.loads(mod.record_peer_preference_tool(args, session_id="orphan"))["ok"] is False
