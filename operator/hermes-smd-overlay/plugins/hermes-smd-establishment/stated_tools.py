"""The two tools for standing rules (``shared.stated_rules``): ``establish_propose``, which records one, and ``establish_undo``, which takes one back.

THE OPERATOR AGENT READS THE MEANING and declares it in the fields; the broker checks what is declared, and the
sentence for the reply says back what was recorded. The examples of what is and is not a rule are here
and nowhere else.

``establish_undo`` is offered by the turn's own note, which lists the rules this sender may take back, and only when
there are any (``stated_rules.undo_note``)."""

from __future__ import annotations

import sys
from typing import Any

from shared import stated_rules, wording_rules_store
from shared.tool_registration import register_wrapped_tool
from shared.workspace_broker import SOCKET_ENV

TOOL_UNDO = "establish_undo"

PROPOSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "quote": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "The rule in the person's own words, as one or more pieces, each copied character "
                "for character from what they wrote in THIS email, in the order they stand. They "
                "are joined and saved, and followed by someone who never sees the email, so give "
                "every piece that person needs: the whole sentence, and with it a heading above a "
                "list ('Please never:'), a line after the list, or the sentence that 'this' or "
                "'the same' points to. Leave out greetings, thanks and other rules."
            ),
        },
        "about": {
            "type": "string",
            "enum": [
                "wording",
                "layout",
                "files",
                stated_rules.ABOUT_EMAILS,
                stated_rules.ABOUT_PERSON,
                "something_else",
            ],
            "description": (
                "What the sentence is about. 'wording': what the client's documents say and how. "
                "'layout': how they look on the page (order, headings, tables, fonts). "
                "'files': what is made or saved along with them, what files are named and which "
                "folder of the matter they go in ('save a PDF beside every demand letter'). "
                f"'{stated_rules.ABOUT_EMAILS}': how the emails you write to people here read, "
                "their paragraphs and order included ('when you email us, ...'). "
                f"'{stated_rules.ABOUT_PERSON}': how else you work with this person themselves. "
                "'something_else': anything else, such as copying someone ('cc me on every demand "
                "letter'), approval or permission ('nothing goes out until I have seen it', 'you "
                "can file these without asking'), and sending or holding documents ('hold the letters "
                "until Friday'), even when the sentence names a kind of document."
            ),
        },
        "doc_kinds": {
            "type": "array",
            "items": {
                "type": "string",
                "enum": [*wording_rules_store.KINDS, wording_rules_store.NAMED_IN_RULE],
            },
            "description": (
                "The kinds of document they mean, every kind when they mean all documents. In a "
                "thread about one demand letter, 'the letter' is that demand letter. "
                f"'{wording_rules_store.NAMED_IN_RULE}' is for a kind not on this list, when the "
                "words in `quote` name it ('every complaint should ...'), alone or beside kinds "
                "that are; never for one that is. Empty when "
                "they do not say and it is plainly the work this thread is about, and for "
                f"'{stated_rules.ABOUT_EMAILS}'."
            ),
        },
        "whose": {
            "type": "string",
            "description": (
                "Whose documents they mean. 'sender' for the person's own: 'demand letters I sign', "
                "'the ones with my name on them', 'in my briefs'. Another attorney's full name when "
                "they say it is for that attorney's documents. 'everyone' for all others: 'all our "
                "demand letters', or no word of whose, even where they call the case, the client or "
                "one letter theirs. For your emails: 'sender' when they mean those to them alone "
                "('keep your replies to me short'), 'everyone' for those to everyone here ('us', "
                "'the office', 'a firm rule')."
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
    "Record a standing rule: how the person wants documents made and saved, or your emails to "
    "people here written, from now on, not only this once. Call it once per rule. Read what they mean and "
    "declare it in the fields: code only checks that it is allowed. It returns the one sentence "
    "your reply carries, which says back what was recorded, so a wrong reading is seen and taken "
    "back. Never ask them which documents or whose."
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
    "Take back a standing rule when the person says in this email, in any words, that they want "
    "it gone. It returns the one sentence your reply carries about it. "
    "It is only for the standing rules listed in this turn's note: never for undoing work on a "
    "document, a filing or a message, and never on a guess."
)


def ask(payload: dict[str, Any]) -> dict[str, Any]:
    """One request of the broker by either tool, with the time a save takes."""
    plugin = sys.modules[__name__.rpartition(".")[0]]
    return plugin._broker_request(payload, timeout=stated_rules.SAVE_SECONDS)


def _undo(args: dict[str, Any], **kwargs: Any) -> str:
    plugin = sys.modules[__name__.rpartition(".")[0]]
    return stated_rules.undo_tool(args, kwargs, plugin._ADMIN_STASH, ask)


def register(ctx: Any) -> None:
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


__all__ = ["PROPOSE_DESCRIPTION", "PROPOSE_SCHEMA", "TOOL_UNDO", "register"]
