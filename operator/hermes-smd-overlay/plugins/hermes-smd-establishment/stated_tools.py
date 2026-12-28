"""The two tools of a rules-by-hand seat (``shared.stated_rules``): ``establish_propose`` as that seat takes a standing
rule, and ``establish_undo``, which takes one back.

THE OPERATOR AGENT READS THE MEANING and declares it in the fields; the broker checks what is declared, and the
sentence for the reply says back what was recorded. The examples of what is and is not a rule about documents are here
and nowhere else.

``establish_undo`` is offered by the turn's own note, which lists the rules this sender may take back, and only when
there are any (``stated_rules.undo_note``). A seat with the switch off has neither."""

from __future__ import annotations

import json
import sys
from typing import Any

from shared import rules_by_hand, stated_rules, wording_rules_store
from shared.tool_registration import register_wrapped_tool
from shared.workspace_broker import SOCKET_ENV

TOOL_UNDO = "establish_undo"

PROPOSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "quote": {
            "type": "string",
            "description": (
                "The person's exact sentence for the rule, copied character for character from "
                "what they wrote in THIS email. Take the whole sentence, never a part of it."
            ),
        },
        "about": {
            "type": "string",
            "enum": ["wording", "layout", "something_else"],
            "description": (
                "What the sentence is about. 'wording': what the client's documents say and how. "
                "'layout': how they look on the page (order, headings, tables, fonts). "
                "'something_else': anything but how a document is written, such as your replies or "
                "emails ('keep your replies to me short'), copying someone ('cc me on every demand "
                "letter'), approval or permission ('nothing goes out until I have seen it', 'you "
                "can file these without asking'), and sending, saving, naming or holding documents "
                "('put them in the Drafts folder', 'hold the letters until Friday'), even when the "
                "sentence names a kind of document."
            ),
        },
        "doc_kinds": {
            "type": "array",
            "items": {"type": "string", "enum": list(wording_rules_store.KINDS)},
            "description": (
                "The kinds of document they mean, every kind when they mean all documents. In a "
                "thread about one demand letter, 'the letter' is that demand letter. Empty when "
                "they do not say and it is plainly the work this thread is about."
            ),
        },
        "whose": {
            "type": "string",
            "description": (
                "Whose documents they mean. 'sender' for the person's own: 'demand letters I sign', "
                "'the ones with my name on them', 'in my briefs'. Another attorney's full name when "
                "they say it is for that attorney's documents. 'everyone' for all others: 'all our "
                "demand letters', or no word of whose, even where they call the case, the client or "
                "one letter theirs."
            ),
        },
        "reader": {
            "type": ["string", "null"],
            "enum": [*wording_rules_store.READER_WORDS, None],
            "description": (
                "Only when they limit the rule to documents written to one reader ('in letters to "
                "adjusters'); otherwise null."
            ),
        },
    },
    "required": ["quote", "about", "doc_kinds", "whose"],
    "additionalProperties": False,
}

PROPOSE_DESCRIPTION = (
    "Record a standing rule: how the person wants documents written from now on, not only this "
    "once. Call it once per rule. Read what they mean and declare it in the fields: code only "
    "checks that it is allowed. It returns the one sentence your reply carries, which says back "
    "what was recorded, so a wrong reading is seen and taken back. Never ask them which documents "
    "or whose."
)

_UNDO_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "rule_id": {
            "type": "string",
            "description": (
                "The id of the rule they want gone, from this turn's list of standing rules. Empty "
                "when the rule they mean is not on it."
            ),
        },
        "quote": {
            "type": "string",
            "description": (
                "The words of THIS email that say they want it gone, copied character for "
                "character, however few ('undo that')."
            ),
        },
    },
    "required": ["rule_id", "quote"],
    "additionalProperties": False,
}

_UNDO_DESCRIPTION = (
    "Take back a standing rule about how documents are written, when the person says in this email, "
    "in any words, that they want it gone. It returns the one sentence your reply carries about it. "
    "It is only for the standing rules listed in this turn's note: never for undoing work on a "
    "document, a filing or a message, and never on a guess."
)


def _undo(args: dict[str, Any], **kwargs: Any) -> str:
    if not rules_by_hand.on():
        return json.dumps({"ok": False, "error": "there is no standing rule to undo this way"})
    plugin = sys.modules[__name__.rpartition(".")[0]]
    return stated_rules.undo_tool(args, kwargs, plugin._ADMIN_STASH, plugin._broker_request)


def propose_words(schema: dict[str, Any], description: str) -> dict[str, Any]:
    """``establish_propose``'s schema and description on this seat: its own here, else the read-back's as given."""
    if rules_by_hand.on():
        return {"schema": PROPOSE_SCHEMA, "description": PROPOSE_DESCRIPTION}
    return {"schema": schema, "description": description}


def register(ctx: Any) -> None:
    if not rules_by_hand.on():
        return
    register_wrapped_tool(
        ctx,
        name=TOOL_UNDO,
        toolset="establishment",
        schema=_UNDO_SCHEMA,
        handler=_undo,
        requires_env=[SOCKET_ENV],
        description=_UNDO_DESCRIPTION,
        emoji="",
    )


__all__ = ["PROPOSE_DESCRIPTION", "PROPOSE_SCHEMA", "TOOL_UNDO", "propose_words", "register"]
