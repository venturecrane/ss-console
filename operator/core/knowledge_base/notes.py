"""One person's notes: how each person likes the Operator to work with them (ADR 0048), kept and given back.

``pre_llm_call`` is the only place Hermes says who is speaking. :func:`on_pre_llm_call` keeps that, with what they
wrote, against the session, and adds the person's active notes to the turn. The tool's handler checks and writes in one
place, so its answer is what happened; whose note it is comes from the session and never from the agent, so a turn cannot
touch another person's. A session that cannot be told is refused.

The latest thing a person said is what is followed: the agent names the listed note a message changes or ends by its tag
(``replaces``), and code checks that the tag is one of that person's own. What a person states in an email is kept only
beside their own words for it and after a second reading (:func:`notes_store.keep_stated`); on a turn that read outside
content those words are all that is kept (:func:`_theirs`). No trait is ever inferred: the schema has no field for one.

ON A SEAT SEVERAL PEOPLE SHARE (``people:`` in its settings, ADR 0091) every note is kept in the space it was said in and
a turn sees only the spaces it may read (``notes_space``).

Every hook is exception-safe: a failure is logged and adds nothing to the turn. ``plugins/hermes-smd-peer-memory``
registers these with Hermes.
"""

from __future__ import annotations

import json
import logging
import os
from collections import OrderedDict
from typing import Any, TypedDict

from core.gatekeeper import inbound
from core.gatekeeper.inbound import (
    SESSION_INBOUND_ORIGIN,
    SESSION_TAINT,
    bind_turn,
    origin_of_turn,
)

from core.knowledge_base import notes_space as space_memory
from core.knowledge_base import notes_store as store
from shared import person_notes, provenance, rule_confirm, rule_reading, rules_by_hand, seat_config
from shared import space as space_mod
from shared.customer_config import CustomerConfig
from shared.d1_client import D1Client

logger = logging.getLogger(__name__)

#: The setting that names the client whose notes these are.
SLUG_ENV = "SMD_CUSTOMER_SLUG"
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


# What the seat has, bound at load by open_store().
# ``None`` means "store not active" — the hooks degrade to no-op rather than raise.
_D1: D1Client | None = None
_CUSTOMER_SLUG: str | None = None
# Whether this seat authors ``people:``, decided once at load (``people``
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


def bind_runtime(*, customer_slug: str | None, client: D1Client | None, space_mode: bool | None = None) -> None:
    """Bind the runtime collaborators that make the hooks active.

    Until this runs, or with ``client`` ``None``, nothing is kept or added.
    ``space_mode`` is left as it was when ``None``.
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
    collapses every email correspondent into one shared peer. The webhook router records the
    verified sender of the inbound (``SESSION_INBOUND_ORIGIN``, the reply
    channel's recipient-lock anchor) — prefer that address; it is verified
    attribution, never content-derived. The turn finds it by the delivery Hermes
    ran it for (``core.gatekeeper.inbound.origin_of_turn``), and a turn with none keeps the
    channel identity rather than ever guessing a person. Channels that thread a real per-user id (Telegram) have
    no recorded origin and keep their ``sender_id`` unchanged.
    """
    try:
        origin = origin_of_turn(session_id, user_message)
    except Exception:  # noqa: BLE001 - resolution must never break the hook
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
    except Exception:  # noqa: BLE001 - never raise out of a hook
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
        block = space_memory.context_block(_D1, current, peer, _persona_slug(), customer_slug=_CUSTOMER_SLUG)
        return {"context": block} if block else None
    except Exception:  # noqa: BLE001 - never raise out of a hook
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
    return json.dumps({"ok": False, "error": _NOT_KEPT.format(why), **({"read": read} if read else {})})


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


class _Names(TypedDict, total=False):
    named: tuple[str, ...]
    others: tuple[str, ...]


def _people(peer: str) -> _Names:
    """The names the seat's config has for this person and for the client's other people (``Speaker.named``,
    ``Speaker.others``); none when it cannot be read."""
    try:
        listed = CustomerConfig.from_volume().people_names
    except Exception:  # noqa: BLE001 - the other checks still stand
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
    kept = store.keep_stated(_D1, person, clean["preference"], clean["quote"], theirs, ends=clean["replaces"])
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

    The only place a preference is checked and written. The answer key is ``ok``, not ``recorded``: this string is the
    last thing the model reads before it writes its reply, and it repeats the word it is handed.

    ``peer`` and ``wrote`` come from code alone (``person_notes.KEEP``): the person and what they wrote, once
    the turn that knew both is over.
    """
    clean, error = store.parse_capture_args(args)
    if error or clean is None:
        return _not_kept(f"{error}.")
    try:
        session_id = provenance.resolve_session(kwargs.get("session_id"))
        if kwargs.get("peer") and _D1 is not None and _CUSTOMER_SLUG:
            return _after_the_turn(clean, session_id, kwargs["peer"], str(kwargs.get("wrote") or ""))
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
    except Exception:  # noqa: BLE001 - a tool that raises tells the model nothing useful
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
    except Exception:  # noqa: BLE001 - a tool that raises tells the model nothing useful
        logger.warning("hermes-smd-peer-memory: remember not written", exc_info=True)
        why = _NO_STORE
    return _not_kept(why) if why else json.dumps({"ok": True, "fact": fact})


def on_session_end(**kwargs: Any) -> None:
    """Evict the session's stash. Exception-safe."""
    try:
        _forget(kwargs.get("session_id") or "")
    except Exception:  # noqa: BLE001 - never raise out of a hook
        logger.warning("hermes-smd-peer-memory: on_session_end failed", exc_info=True)


def decide_space_mode() -> bool:
    """Whether this seat authors ``people:``, bound and returned. A block that cannot be read counts as one: then
    nothing is added to a turn and every write is refused, the closed side of "could not tell"."""
    global _SPACE_MODE
    try:
        _SPACE_MODE = space_mod.space_mode()
    except space_mod.SpaceConfigError:
        logger.error("hermes-smd-peer-memory: people block unreadable; space mode, fail closed")
        _SPACE_MODE = True
    return _SPACE_MODE


def open_store() -> None:
    """Bind the seat's store and make its table. A seat without the settings, or whose store will not open, keeps and
    adds nothing, and says so in the log."""
    slug = os.environ.get(SLUG_ENV) or None
    binding = os.environ.get("SMD_D1_AGENT_STATE_BINDING") or os.environ.get("SMD_D1_AUDIT_BINDING")
    bind_runtime(customer_slug=slug, client=None)
    if not slug or not binding:
        logger.warning(
            "hermes-smd-peer-memory registered but INACTIVE: %s not set; nothing is kept or added",
            "the agent-state binding is" if slug else f"{SLUG_ENV} is",
        )
        return
    try:
        client = D1Client(binding_name=binding, customer_slug=slug)
        store.ensure_schema(client)
    except Exception as exc:  # noqa: BLE001 - never crash Hermes' plugin load
        logger.error("hermes-smd-peer-memory: the store did not open; nothing is kept or added: %s", exc)
        return
    bind_runtime(customer_slug=slug, client=client)


__all__ = [
    "SLUG_ENV",
    "TOOL_DESCRIPTION",
    "TOOL_NAME",
    "TOOL_SCHEMA",
    "bind_runtime",
    "decide_space_mode",
    "on_pre_llm_call",
    "on_session_end",
    "open_store",
    "record_peer_preference_tool",
    "remember_tool",
]
