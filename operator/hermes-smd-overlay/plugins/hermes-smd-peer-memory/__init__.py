"""hermes-smd-peer-memory — per-peer working-preference memory (ADR 0048 learned lane).

The Operator's personality is its relationships, applied: for each colleague it
works with, a separate memory of how THAT person likes to work with it, captured
from the content of their requests on any channel and surfaced before each turn.
Hermes' native memory is per-profile and identity-blind (one MEMORY.md/USER.md,
no per-peer keying, no capture nudge), so this plugin builds the per-peer layer
on top of it without touching Hermes core.

Two hooks and one tool:

- ``pre_llm_call`` carries the ONLY per-peer id Hermes threads (``sender_id``) and
  the turn's own message. It stashes who is speaking and what they wrote, keyed by
  ``session_id``, and injects that peer's active preferences into the turn.
- :data:`TOOL_NAME`'s handler checks and writes in one place, so its answer is what
  happened. The peer comes from the stash (the agent never supplies it, so it
  cannot touch another person's preference) by the session id Hermes hands the
  handler (``shared.provenance.resolve_session``); an ambiguous one is refused.
- ``on_session_end`` drops the session's stash.

The latest thing a person said is what is followed: the agent reads that a message
changes or ends a listed preference and names it by its tag (``replaces``); code
checks that the tag is one of that person's own active rows. What a person states in
an email is kept only beside their own words for it, and only after a second reading
(:func:`store.keep_stated`); on a turn that read outside content those words are all
that is kept (:func:`_theirs`).

Capture is explicit, not black-box: the agent (which can read the request) calls
the tool to record a concrete stated/demonstrated preference. Inference
of traits is rejected by construction (the schema has no trait field and the
tool's source enum is the only provenance).

Per AGENTS.md hard rule #3 every hook is exception-safe: a failure logs a
warning and degrades to no-op (``None`` for pre_llm_call) — peer memory never
breaks the agent loop.

SPACE MODE (ADR 0091, ss-console #3264). On a seat that authors ``people:``
(several people share it) every row is kept in the space it was said in, the
turn sees only the spaces it may read, a person's channels resolve to one
``person:<id>``, and a ``remember`` tool keeps facts in the current space. The
whole lane lives in ``space_memory``; on every other seat this plugin behaves
exactly as before (the space branch is never entered).
"""

from __future__ import annotations

import json
import logging
import os
from collections import OrderedDict
from typing import Any

from core.gatekeeper import inbound
from core.gatekeeper.inbound import (
    SESSION_INBOUND_ORIGIN,
    SESSION_TAINT,
    bind_turn,
    origin_of_turn,
)

from shared import person_notes, provenance, rule_confirm, rule_reading, rules_by_hand, seat_config
from shared import space as space_mod
from shared.customer_config import CustomerConfig, peer_memory_enabled
from shared.d1_client import D1Client
from shared.tool_registration import register_wrapped_tool

from . import schemas, space_memory, store  # noqa: F401 — surface module imports for tests

logger = logging.getLogger(__name__)


TOOL_NAME = "record_peer_preference"

TOOL_DESCRIPTION = (
    "Record how the person you are currently working with likes you to work with "
    "them, so you apply it next time. Use this when they STATE a preference "
    "('reply in bullet points', 'keep it to three lines', 'leave the billing "
    "history out of my updates') or when you DEMONSTRABLY observe one in how they "
    "work. Record a concrete, actionable preference, never a personality judgement "
    "or trait label. A preference is about how what you write for them reads and "
    "what it leaves out: a limit on what you may do or send, who else gets something, "
    "or when to do it is not one, and recording it here would not make it happen. When what they say changes or ends a preference listed for them, name "
    "that one in `replaces`. The answer says whether it was kept. The person is "
    "attributed automatically from the current conversation; you do not name them."
)

TOOL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "preference": {
            "type": "string",
            "description": (
                "The concrete, actionable preference, phrased as how to work with "
                "them. e.g. 'Wants short bullet summaries, not prose.' Never a trait "
                "label like 'is impatient'. Leave it out only when they want a listed "
                "one ended and nothing in its place."
            ),
        },
        "replaces": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "The tags (in brackets, at the start of its line in this turn's list) of "
                "every listed preference that what they say now changes or ends."
            ),
        },
        "quote": {
            "type": "string",
            "description": (
                "The whole of what they said about it, copied exactly from this message. "
                "Always give it for what they stated: it is kept as their own words."
            ),
        },
        "why": {
            "type": "string",
            "description": "Optional, for 'demonstrated' only. Why, if they gave a reason.",
        },
        "how_to_apply": {
            "type": "string",
            "description": "Optional, for 'demonstrated' only. How to apply this next time.",
        },
        "source": {
            "type": "string",
            "enum": ["stated", "demonstrated"],
            "description": (
                "'stated' = they explicitly said it. 'demonstrated' = you observed "
                "it concretely in how they worked. Never infer a trait."
            ),
        },
    },
    "required": ["source"],
}


# Module-level runtime bindings, wired by register() (or bind_runtime() in tests).
# ``None`` means "store not active" — the hooks degrade to no-op rather than raise.
_D1: D1Client | None = None
_CUSTOMER_SLUG: str | None = None
# Whether this seat authors ``people:``, decided once at register (``people``
# is rebuild-class: it cannot change under a running process).
_SPACE_MODE: bool = False

# Who is speaking on each session's turn, and what they wrote, keyed by session_id.
# Hermes carries both only on pre_llm_call; the tools read them back from here so the
# peer is attributed server-side. Bounded LRU so a long-lived Machine cannot
# grow it without limit; on_session_end evicts eagerly.
_MAX_SESSIONS = 4096
_sender_by_session: OrderedDict[str, str] = OrderedDict()
#: Beside it: what they provably wrote (:func:`_wrote`).
_wrote_by_session: dict[str, str | None] = {}


def bind_runtime(
    *, customer_slug: str, client: D1Client | None, space_mode: bool | None = None
) -> None:
    """Bind the runtime collaborators that make the hooks active.

    Called by :func:`register` after it constructs the D1 client, and directly
    by tests that inject a client against a tmp sqlite file. Until this runs (or
    if ``client`` is ``None``), capture/inject no-op. ``space_mode`` is left as
    it was when ``None``.
    """
    global _D1, _CUSTOMER_SLUG, _SPACE_MODE
    _D1 = client
    _CUSTOMER_SLUG = customer_slug
    if space_mode is not None:
        _SPACE_MODE = space_mode
    logger.info(
        "hermes-smd-peer-memory: runtime bound customer=%s store=%s",
        customer_slug,
        "active" if client is not None else "inactive",
    )


def _resolve_peer(session_id: str, sender_id: str, user_message: Any = None) -> str:
    """The person this turn belongs to — never a channel identity.

    Webhook-dispatched turns thread the ROUTE as ``sender_id`` (e.g.
    ``webhook:agentmail``), which is a channel, not a person: keying on it
    collapses every email correspondent into one shared peer (found by the ss
    #1941 live probe — the first captured preference keyed ``webhook:agentmail``
    instead of the sender's address). The webhook router records the
    Svix-verified sender of the inbound (``SESSION_INBOUND_ORIGIN``, the reply
    channel's recipient-lock anchor) — prefer that address; it is verified
    attribution, never content-derived. The turn finds it by the delivery Hermes
    ran it for (``core.gatekeeper.inbound.origin_of_turn``), and a turn with none keeps the
    channel identity rather than ever guessing a person. Channels that thread a real per-user id (Telegram) have
    no recorded origin and keep their ``sender_id`` unchanged.
    """
    try:
        origin = origin_of_turn(session_id, user_message)
    except Exception:  # noqa: BLE001 — resolution must never break the hook
        origin = None
    if origin is not None and origin.sender_address:
        addr = origin.sender_address.strip().lower()
        if addr:
            return addr
    return sender_id


def _wrote(session_id: str, user_message: Any) -> str | None:
    """What this turn's person provably wrote, or ``None`` when an email's session is
    on a turn that is not their own message (a wake, another email).

    "" when nothing proves it: a sender who is not one of the firm's own, and a chat,
    where Hermes puts the message being answered and attached text into the same
    string (``[Replying to: "..."]``)."""
    bind_turn(session_id, user_message)
    if SESSION_INBOUND_ORIGIN.get(session_id) is None:
        return ""
    if SESSION_INBOUND_ORIGIN.bound_this_turn(session_id) is None:
        return None
    sender, trusted = SESSION_INBOUND_ORIGIN.of_delivery(inbound.delivery_of_turn(), session_id)
    if sender is None or not trusted:
        return ""
    return rule_confirm.requester_text(user_message, sender.sender_address)


def _forget(session_id: str) -> None:
    _sender_by_session.pop(session_id, None)
    _wrote_by_session.pop(session_id, None)


def _stash_turn(session_id: str, peer: str | None, user_message: Any) -> None:
    """Keep this turn's speaker and words; a turn with neither leaves none behind."""
    _forget(session_id)
    if not session_id or not peer:
        return
    _wrote_by_session[session_id] = _wrote(session_id, user_message)
    _sender_by_session[session_id] = peer
    while len(_sender_by_session) > _MAX_SESSIONS:
        _forget(next(iter(_sender_by_session)))


def _persona_slug() -> str:
    """The active persona slug.

    Single-persona Machines (ADR 0011 v1) commonly leave it unset; an empty
    slug is stored as-is and read back as the all-persona superset, so capture
    and inject stay consistent within a Machine.
    """
    return seat_config.persona()


def on_pre_llm_call(**kwargs: Any) -> dict | None:
    """Stash the turn's sender, then inject the per-peer context block.

    Expected kwargs (pre_llm_call): session_id, user_message,
    conversation_history, is_first_turn, model, platform, sender_id.

    Returns ``{"context": block}`` on every sender-attributed turn while the
    store is active: the peer's active preferences (read side) when any exist,
    always followed by the capture instruction (write side — the lane never
    fills if nothing tells the agent to record; ss #1941). ``None`` only when
    there is no sender to attribute or the store is inactive. Exception-safe.
    """
    if _SPACE_MODE:
        return _space_pre_llm_call(kwargs)
    try:
        session_id = kwargs.get("session_id") or ""
        sender_id = kwargs.get("sender_id") or ""
        peer_id = _resolve_peer(session_id, sender_id, kwargs.get("user_message"))
        _stash_turn(session_id, peer_id, kwargs.get("user_message"))

        if not peer_id or _D1 is None or not _CUSTOMER_SLUG:
            return None

        rows = store.active_preferences(
            _D1, peer_id=peer_id, persona_slug=_persona_slug(), customer_slug=_CUSTOMER_SLUG
        )
        block = store.render_preference_block(rows, peer_id=peer_id)
        return {"context": block} if block else None
    except Exception:  # noqa: BLE001 — never raise out of a hook
        logger.warning("hermes-smd-peer-memory: pre_llm_call failed", exc_info=True)
        return None


def _space_pre_llm_call(kwargs: dict[str, Any]) -> dict | None:
    """Space mode: stash the speaker's ``person:<id>`` (or forget a stale one) and
    inject only what the turn's space may read. Unresolved space: nothing."""
    try:
        session_id = kwargs.get("session_id") or ""
        sender_id = str(kwargs.get("sender_id") or "")
        _forget(session_id)  # nobody is left from the last turn if the next line fails
        current = space_memory.resolve(session_id)
        peer = space_memory.speaker(current, sender_id)
        _stash_turn(session_id, peer, kwargs.get("user_message"))
        if _D1 is None or not _CUSTOMER_SLUG:
            return None
        block = space_memory.context_block(
            _D1, current, peer, _persona_slug(), customer_slug=_CUSTOMER_SLUG
        )
        return {"context": block} if block else None
    except Exception:  # noqa: BLE001 — never raise out of a hook
        logger.warning("hermes-smd-peer-memory: pre_llm_call failed", exc_info=True)
        return None


#: What the agent is told of a call that wrote nothing.
_NOT_KEPT = "Nothing was kept, changed or ended: {} Do not say that anything was."
_NO_TURN = "whose conversation this is could not be told."
_NO_STORE = "it could not be saved just now."
_NOT_STAFF = "that is not one of the client's own people."
_NOT_THEIR_TURN = "this turn is not a message from the person."
#: And of what the second reading did not let through (``store.keep_stated``).
_NOT_READ = {
    rule_reading.WRONG: "{} Call again with that put right.",
    rule_reading.NOT_A_RULE: "nothing lasting was said. Handle what they asked as the request it is.",
    rule_reading.UNREAD: "it could not be checked just now, and SMD has it.",
}


def _not_kept(why: str, read: str = "") -> str:
    """``read``: the second reading's answer, when that is what kept nothing."""
    return json.dumps(
        {"ok": False, "error": _NOT_KEPT.format(why), **({"read": read} if read else {})}
    )


def _theirs(clean: dict[str, Any], session_id: str) -> tuple[dict[str, Any], str | None]:
    """What of ``clean`` this turn may keep, and why it may keep nothing.

    A turn that read only what the people here said goes on with it as given. One that read
    outside content may carry an instruction planted in it (ADR 0048 §2f): it keeps
    only what one of the firm's own people said by email, in those words. The
    model's wording, reason and how-to are dropped."""
    wrote = _wrote_by_session.get(session_id)
    if wrote is None:
        return clean, _NOT_THEIR_TURN
    if not SESSION_TAINT.is_tainted(session_id):
        return clean, None
    if not wrote or clean["source"] != "stated":
        return clean, space_memory.TAINTED
    quote = clean["quote"]
    # One run of their words: several, joined, could be made to say what they did not.
    said = quote[0] if isinstance(quote, list) and len(quote) == 1 else quote
    if not isinstance(said, str):
        return clean, store.NOT_QUOTED
    said = store.clip(said) if clean["preference"] else None
    return {**clean, "preference": said, "why": None, "how_to_apply": None}, None


def _people(peer: str) -> dict[str, tuple[str, ...]]:
    """The names the seat's config has for this person and for the client's other people (``Speaker.named``,
    ``Speaker.others``); none when it cannot be read."""
    try:
        listed = CustomerConfig.from_volume().people_names
    except Exception:  # noqa: BLE001 — the other checks still stand
        logger.warning("hermes-smd-peer-memory: the client's people were not read", exc_info=True)
        return {}
    return {
        "named": tuple(name for address, name in listed if address == peer),
        "others": tuple(name for address, name in listed if address != peer),
    }


def _keep_theirs(clean: dict[str, Any], person: store.Speaker) -> str:
    """What one of the client's own people stated in an email: checked, read again and kept, and what is said of it."""
    assert _D1 is not None
    theirs = store.rows_of(_D1, person)
    kept = store.keep_stated(
        _D1, person, clean["preference"], clean["quote"], theirs, ends=clean["replaces"]
    )
    logger.info(
        "hermes-smd-peer-memory: stated preference %s, ended=%d (session=%s)",
        kept.answer,
        len(kept.ended),
        person.session_id,
    )
    if kept.answer == rule_reading.UNREAD:
        what = "a person's own instruction on how to work with them; not kept: it could not be read"
        rules_by_hand.record(person.session_id, what)
    if kept.answer == store.REFUSED:
        return _not_kept(kept.why)
    if kept.answer in _NOT_READ:
        return _not_kept(_NOT_READ[kept.answer].format(kept.why), kept.answer)
    done = {"preference": kept.preference} if kept.preference else {}
    return json.dumps({"ok": True, **done, "ended": list(kept.ended)})


def _after_the_turn(clean: dict[str, Any], session_id: str, peer: str, wrote: str) -> str:
    """:func:`_keep_theirs` for a person and words code gives, from a verified email whose turn is over."""
    assert _CUSTOMER_SLUG is not None
    peer = peer.strip().lower()
    if not person_notes.is_staff(peer, CustomerConfig.from_volume()):
        return _not_kept(_NOT_STAFF)
    if _SPACE_MODE:  # whose space it was said in went with the turn
        return _not_kept(space_memory.UNRESOLVED)
    return _keep_theirs(
        clean,
        store.Speaker(
            customer_slug=_CUSTOMER_SLUG,
            peer_id=peer,
            persona_slug=_persona_slug(),
            session_id=session_id,
            wrote=wrote,
            **_people(peer),
        ),
    )


def record_peer_preference_tool(args: dict[str, Any], **kwargs: Any) -> str:
    """Keep, change or end one preference of the person speaking, and say which.

    The only place a preference is checked and written. The answer key is ``ok``,
    not ``recorded`` (ss-console#2552): this string is the last thing the model
    reads before composing its reply, and handing it the word "recorded" is part
    of how a confirm email came to read "That preference is recorded to your
    profile".

    ``peer`` and ``wrote`` come from code alone (``person_notes.KEEP``): the person and what they wrote, once
    the turn that knew both is over.
    """
    clean, error = store.parse_capture_args(args)
    if error or clean is None:
        return _not_kept(f"{error}.")
    try:
        session_id = provenance.resolve_session(kwargs.get("session_id"))
        if kwargs.get("peer") and _D1 is not None and _CUSTOMER_SLUG:
            return _after_the_turn(
                clean, session_id, kwargs["peer"], str(kwargs.get("wrote") or "")
            )
        peer = _sender_by_session.get(session_id) if session_id else None
        # A webhook route is a channel: a preference kept under it would be every
        # unattributed sender's.
        if not peer or peer.startswith("webhook:"):
            return _not_kept(_NO_TURN)
        if _D1 is None or not _CUSTOMER_SLUG:
            return _not_kept(_NO_STORE)
        clean, why = _theirs(clean, session_id)
        if why:
            logger.warning("hermes-smd-peer-memory: preference refused (session=%s)", session_id)
            return _not_kept(why)
        space = ""
        if _SPACE_MODE:
            current = space_memory.resolve(session_id)
            if current is None:
                return _not_kept(space_memory.UNRESOLVED)
            space = current.key
        # In a chat nothing proves which words are theirs (:func:`_wrote`): what is said there is
        # kept without them, and so never as their own instruction.
        if clean["source"] == "stated" and SESSION_INBOUND_ORIGIN.get(session_id) is not None:
            wrote = _wrote_by_session.get(session_id) or ""
            return _keep_theirs(
                clean,
                store.Speaker(
                    customer_slug=_CUSTOMER_SLUG,
                    peer_id=peer,
                    persona_slug=_persona_slug(),
                    session_id=session_id,
                    wrote=wrote,
                    space=space,
                    **_people(peer),
                ),
            )
        store.record_preference(
            _D1,
            customer_slug=_CUSTOMER_SLUG,
            peer_id=peer,
            persona_slug=_persona_slug(),
            preference=clean["preference"],
            why=clean["why"],
            how_to_apply=clean["how_to_apply"],
            source=clean["source"],
            session_id=session_id,
            space=space,
            replaces=clean["replaces"],
        )
    except store.NotListed as exc:
        return _not_kept(str(exc))
    except Exception:  # noqa: BLE001 — a tool that raises tells the model nothing useful
        logger.warning("hermes-smd-peer-memory: preference not written", exc_info=True)
        return _not_kept(_NO_STORE)
    logger.info(
        "hermes-smd-peer-memory: preference kept=%s ended=%d (session=%s source=%s)",
        clean["preference"] is not None,
        len(clean["replaces"]),
        session_id,
        clean["source"],
    )
    done = {"preference": clean["preference"]} if clean["preference"] else {}
    return json.dumps({"ok": True, **done, "ended": clean["replaces"]})


def remember_tool(args: dict[str, Any], **kwargs: Any) -> str:
    """Space mode: keep a fact in the turn's own space, and say whether it was."""
    fact, error = store.parse_remember_args(args)
    if error or fact is None:
        return _not_kept(f"{error}.")
    try:
        session_id = provenance.resolve_session(kwargs.get("session_id"))
        if not session_id:
            return _not_kept(_NO_TURN)
        if _D1 is None or not _CUSTOMER_SLUG:
            return _not_kept(_NO_STORE)
        why = space_memory.remember(
            _D1,
            fact,
            customer_slug=_CUSTOMER_SLUG,
            session_id=session_id,
            peer=_sender_by_session.get(session_id),
            persona=_persona_slug(),
        )
    except Exception:  # noqa: BLE001 — a tool that raises tells the model nothing useful
        logger.warning("hermes-smd-peer-memory: remember not written", exc_info=True)
        why = _NO_STORE
    return _not_kept(why) if why else json.dumps({"ok": True, "fact": fact})


def on_session_end(**kwargs: Any) -> None:
    """Evict the session's stash. Exception-safe."""
    try:
        _forget(kwargs.get("session_id") or "")
    except Exception:  # noqa: BLE001 — never raise out of a hook
        logger.warning("hermes-smd-peer-memory: on_session_end failed", exc_info=True)


def register(ctx) -> None:
    """Plugin entry point. Wires two hooks + the capture tool (and, on a seat that
    authors ``people:``, the ``remember`` tool), then binds D1.

    Registers the hooks and the tool (so Hermes' contract holds), then
    resolves the customer slug + agent-state binding and creates the table
    idempotently. If env is missing the plugin registers but stays INACTIVE and
    says so at WARNING — never a silent healthy-looking no-op.

    THE SEAT CAN SWITCH IT OFF (``memory.peer_memory_enabled: false``,
    2026-11-10). Then nothing at all is registered: no tool, no hook, nothing
    added to any prompt, and no table created. A seat whose people must not
    shape one another's answers (a guide seat, ADR 0105) authors it. Absent, or
    a config this process cannot read, keeps the behaviour every seat had
    before the switch existed.
    """
    if not peer_memory_enabled():
        logger.info(
            "hermes-smd-peer-memory: memory.peer_memory_enabled is false on this seat; "
            "nothing registered"
        )
        return
    ctx.register_hook("pre_llm_call", on_pre_llm_call)
    ctx.register_hook("on_session_end", on_session_end)
    register_wrapped_tool(
        ctx,
        name=TOOL_NAME,
        toolset="relationship",
        schema=TOOL_SCHEMA,
        handler=record_peer_preference_tool,
        requires_env=["SMD_CUSTOMER_SLUG"],
        description=TOOL_DESCRIPTION,
        emoji="",
    )
    person_notes.KEEP = record_peer_preference_tool
    global _SPACE_MODE
    space_mode = _SPACE_MODE = _decide_space_mode()
    if space_mode:
        register_wrapped_tool(
            ctx,
            name=space_memory.REMEMBER_TOOL,
            toolset="relationship",
            schema=space_memory.REMEMBER_SCHEMA,
            handler=remember_tool,
            requires_env=["SMD_CUSTOMER_SLUG"],
            description=space_memory.REMEMBER_DESCRIPTION,
            emoji="",
        )

    slug = os.environ.get("SMD_CUSTOMER_SLUG") or None
    if not slug:
        bind_runtime(customer_slug="", client=None)
        _set_inactive_slug(None)
        logger.warning(
            "hermes-smd-peer-memory registered but INACTIVE — SMD_CUSTOMER_SLUG missing; "
            "capture/inject will no-op until configured."
        )
        return

    state_binding = os.environ.get("SMD_D1_AGENT_STATE_BINDING") or os.environ.get(
        "SMD_D1_AUDIT_BINDING"
    )
    if not state_binding:
        bind_runtime(customer_slug=slug, client=None)
        logger.warning(
            "hermes-smd-peer-memory registered but store INACTIVE — neither "
            "SMD_D1_AGENT_STATE_BINDING nor SMD_D1_AUDIT_BINDING set; capture/inject no-op."
        )
        return

    try:
        client = D1Client(binding_name=state_binding, customer_slug=slug)
        store.ensure_schema(client)
        bind_runtime(customer_slug=slug, client=client)
        logger.info(
            "hermes-smd-peer-memory registered and ACTIVE (customer=%s state_binding=%s)",
            slug,
            state_binding,
        )
    except Exception as exc:  # noqa: BLE001 — never crash Hermes plugin load
        bind_runtime(customer_slug=slug, client=None)
        logger.error(
            "hermes-smd-peer-memory: store init failed; capture/inject will no-op: %s", exc
        )


def _decide_space_mode() -> bool:
    """Whether this seat authors ``people:``. A block that cannot be read counts
    as space mode: then nothing is injected and every write is refused, which is
    the closed side of "could not tell"."""
    try:
        return space_mod.space_mode()
    except space_mod.SpaceConfigError:
        logger.error("hermes-smd-peer-memory: people block unreadable; space mode, fail closed")
        return True


def _set_inactive_slug(slug: str | None) -> None:
    """Internal: set the slug without a client (keeps bind_runtime semantics)."""
    global _CUSTOMER_SLUG
    _CUSTOMER_SLUG = slug


__all__ = [
    "TOOL_DESCRIPTION",
    "TOOL_NAME",
    "TOOL_SCHEMA",
    "bind_runtime",
    "on_pre_llm_call",
    "on_session_end",
    "record_peer_preference_tool",
    "register",
    "remember_tool",
]
