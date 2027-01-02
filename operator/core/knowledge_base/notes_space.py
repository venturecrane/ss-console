"""Space memory: the per-peer lane on a seat several people share (ADR 0091).

WHY (ss-console #3264). A couple shares one Operator. Hermes' native memory
is one MEMORY.md per profile that every turn reads, so it is switched off on
such a seat (``bootstrap.translate``). This module is what replaces it: every
row carries the SPACE it was said in (``person:<id>`` or ``shared``, resolved by
``shared.space``, never named by the model), and a turn is shown only rows from
the spaces it may read. Partner B's turn, in B's DM or in the group, never sees
a row partner A wrote in A's DM.

One person, one id. A partner's Telegram id and email address both resolve to
the same ``person:<id>`` (``people:`` in customer.yaml), so their preferences
follow them across channels instead of splitting into two peers.

Fail closed. A turn whose space cannot be resolved injects nothing, and the tool
that would write on it is refused, in the one place it writes.
"""

from __future__ import annotations

import logging
from typing import Any

from core.gatekeeper.inbound import SESSION_TAINT

from shared import space as space_mod
from shared import space_taint

from core.knowledge_base import notes_store as store

logger = logging.getLogger(__name__)

REMEMBER_TOOL = "remember"

REMEMBER_DESCRIPTION = (
    "Remember something for later. It is kept in the space this conversation is "
    "in, never anywhere else: said in one person's private chat, only that person "
    "will ever see it again; said where both people are, both will. Use it "
    "for facts and plans you were asked to keep (a date, a gift idea, a place they "
    "loved). You do not choose where it is kept, and you cannot use it to pass "
    "something from one person to the other."
)

REMEMBER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "fact": {
            "type": "string",
            "description": "What to remember, in one or two plain sentences.",
        }
    },
    "required": ["fact"],
    "additionalProperties": False,
}

UNRESOLVED = "this conversation's space could not be resolved, so there is no space it would be safe to keep this in."
TAINTED = "this turn read content from outside the conversation, and memory keeps only what the people here said."


def resolve(session_id: str) -> space_mod.Space | None:
    """The turn's space, or None (unresolved, or the block could not be read)."""
    try:
        return space_mod.resolve_space(session_id or None)
    except space_mod.SpaceConfigError:
        logger.exception("hermes-smd-peer-memory: people block unreadable; space unresolved")
        return None


def speaker(space: space_mod.Space | None, sender_id: str) -> str | None:
    """The ``person:<id>`` speaking on this turn, or None.

    In a person's space the speaker is that person (whichever channel they used).
    In the shared group it is the authored person whose Telegram id sent the
    message. A cron run has no speaker."""
    if space is None:
        return None
    if space.private:
        return space.key
    if space.source == space_mod.SOURCE_TELEGRAM_GROUP:
        try:
            person = space_mod.person_for_sender(sender_id)
        except space_mod.SpaceConfigError:
            return None
        return space_mod.person_key(person.id) if person is not None else None
    return None


def context_block(
    client: Any,
    space: space_mod.Space | None,
    peer: str | None,
    persona: str,
    *,
    customer_slug: str,
) -> str | None:
    """The block to inject on this turn, or None (unresolved: nothing at all)."""
    if space is None:
        return None
    memories, preferences = store.space_rows(
        client,
        customer_slug=customer_slug,
        readable=space_mod.readable_spaces(space),
        speaker=peer,
        persona_slug=persona or None,
    )
    return store.render_space_block(memories, preferences, private=space.private, space=space.key)


def remember(
    client: Any,
    fact: str,
    *,
    customer_slug: str,
    session_id: str,
    peer: str | None,
    persona: str,
) -> str | None:
    """Keep ``fact`` in the turn's own space; return why it was not kept, or None.

    A tainted turn may still ``remember`` into its OWN private space (or a
    scheduled run into its own space), stamped as from the web
    (``shared.space_taint``, ss-console #3283)."""
    space = resolve(session_id)
    if space is None:
        return UNRESOLVED
    from_web = SESSION_TAINT.is_tainted(session_id)
    if from_web and not space_taint.tainted_write_allowed(REMEMBER_TOOL, session_id, space.key):
        return TAINTED
    store.record_preference(
        client,
        customer_slug=customer_slug,
        peer_id=peer or "",
        persona_slug=persona,
        preference=fact,
        why=None,
        how_to_apply=None,
        source="stated",
        session_id=session_id,
        space=space.key,
        kind="memory",
        from_web=from_web,
    )
    return None


__all__ = [
    "REMEMBER_DESCRIPTION",
    "REMEMBER_SCHEMA",
    "REMEMBER_TOOL",
    "TAINTED",
    "UNRESOLVED",
    "context_block",
    "remember",
    "resolve",
    "speaker",
]
