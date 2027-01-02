"""The two tools for standing rules (``shared.stated_rules``): ``establish_propose``, which records one, and ``establish_undo``, which takes one back.

THE OPERATOR AGENT READS THE MEANING and declares it in the fields; the broker checks what is declared, and the
sentence for the reply says back what was recorded. The examples of what is and is not a rule are here
and nowhere else.

``establish_undo`` is offered by the turn's own note, which lists the rules this sender may take back, and only when
there are any (``stated_rules.undo_note``)."""

from __future__ import annotations

import sys
from collections.abc import Callable
from typing import Any

from core.knowledge_base import wording_rules_store

from shared import cost_breaker, own_reply, stated_rules, wording_rules
from shared.tool_registration import register_wrapped_tool
from shared.workspace_broker import SOCKET_ENV

from . import sweeper as lapse_sweeper

TOOL_UNDO = "establish_undo"

_PROPOSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "rule": {
            "type": "string",
            "description": (
                "The one rule they want followed, in one plain line that says it by itself to "
                "someone who never sees this email. Only what they said: every condition and "
                "exception they gave, and nothing they did not."
            ),
        },
        "proof": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "Their own words for this rule, as one or more pieces, each copied character for "
                "character from what they wrote in THIS email. Give every piece the rule rests "
                "on, a heading above a list or the sentence that 'this' points to included. "
                "Leave out what they asked for this one time only, and other rules."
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
        "kinds": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "The kinds of document they mean, each in lower case with underscores. Use these "
                f"where one fits: {', '.join(wording_rules_store.KINDS)}. For any other kind, its "
                f"plain name ('complaint'). '{wording_rules_store.EVERY}' when they mean all "
                "documents. In a thread about one demand letter, 'the letter' is that demand "
                "letter. Empty when they do not say and it is plainly the work this thread is "
                f"about, and for '{stated_rules.ABOUT_EMAILS}'."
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
            "description": (
                "Only when they limit the rule to documents written to one reader ('in letters to "
                "{reader}'), one of: {readers}. Otherwise null."
            ),
        },
        "matter": {
            "type": ["string", "null"],
            "description": (
                "Only when they limit the rule to one matter ('for this case, always ...'): that "
                "matter's number. Otherwise null."
            ),
        },
    },
    "required": ["rule", "proof", "about", "kinds", "whose"],
    "additionalProperties": False,
}


def propose_schema() -> dict[str, Any]:
    """The rule tool's fields, the readers being those this seat lists now; a law firm's when it lists none, or its
    settings cannot be read (the broker checks what is declared either way)."""
    readers = wording_rules.seat_readers() or wording_rules_store.READERS
    fields = _PROPOSE_SCHEMA["properties"]
    said = fields["reader"]["description"].format(
        reader=wording_rules_store.reader_words(readers[0]), readers=", ".join(readers)
    )
    reader = {**fields["reader"], "enum": [*readers, None], "description": said}
    return {**_PROPOSE_SCHEMA, "properties": {**fields, "reader": reader}}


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


def start_sweeper(sweep: Callable[[], Any], interval_s: float) -> Any:
    """The establishment sweeper's thread, which writes to staff, and beside it one of its own for learning, whose
    model calls would keep a letter waiting: the rules held for a second reading (``stated_rules.keep_held``), which
    the workspace handed to the seat or a turn could not have read, and one sent reply read for what its person said that
    should last (``own_reply.sweep``). It spends only its own share (``cost_breaker.learning``)."""

    def learn() -> Any:
        with cost_breaker.learning() as may:
            if may:
                stated_rules.keep_held(ask)
            own_reply.sweep(ask, propose_schema()["properties"], may)
        return lapse_sweeper.SweepResult()

    letters = lapse_sweeper.start_sweeper_thread(sweep=sweep, interval_s=interval_s)
    lapse_sweeper.start_sweeper_thread(sweep=learn, interval_s=interval_s, name="smd-learning")
    return letters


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


__all__ = ["PROPOSE_DESCRIPTION", "TOOL_UNDO", "propose_schema", "register", "start_sweeper"]
