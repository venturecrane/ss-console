"""The establishment plugin's standing turn notes (moved out of ``__init__``
2026-11-20 so the module-size ratchet holds): the one rule note
(``shared.rules_by_hand``), the rules this sender may take back, and the client's rules for
the Operator's own emails."""

from __future__ import annotations

import sys

from shared import rules_by_hand, stated_rules

#: The class map in plain words, for the places the model chooses one. Written
#: as "the kind of output -> the class" rather than "the class -> its
#: definition", because that is the direction the model reads it in: it has a
#: sentence from a person and needs a slug, and a glossary ordered the other way
#: is one it has to search (ss-console#2546 follow-up).
_CLASS_CHOICE_MAP = (
    "internal email or a note to firm staff -> staff; a document drafted for the "
    "firm and filed to a matter -> work_product; an internal record such as a "
    "chronology row or a ledger line -> record; letters and emails to the firm's "
    "own clients -> outbound_client; to records vendors, providers or "
    "lienholders -> outbound_vendor; to opposing counsel, carriers, courts or "
    "any other outside party -> outbound_external. WHO READS IT decides, never "
    "what the document is called: 'demand letter', 'letter' and 'email' are not "
    "classes and a rule attached to one binds to nothing."
)


def turn_nudges(sender: str = "") -> list[str]:
    """The rule notes for one attributed turn: how to take a standing rule, then,
    when there are any, the rules ``sender`` may want gone and those their reply follows."""
    plugin = sys.modules[__name__.rpartition(".")[0]]
    undo = stated_rules.undo_note(sender, plugin._broker_request)
    emails = stated_rules.emails_note() if sender else ""
    return [rules_by_hand.NUDGE, *(note for note in (undo, emails) if note)]
