"""Step 5b of the relay (2026-11-23): a reply to firm staff asks them nothing.

Split out of ``relay_checks`` (its size ceiling), as ``limit_check`` was.
``relay_checks.body_and_facts`` calls :func:`question_held` after the limit
rule. Like ``relay_checks``, the plugin drops and re-imports this module on
every load, so its ``_plugin`` and its redraft counter are that load's own;
the hold is recorded through the plugin's ``_held``, read off the plugin
module at call time as every step does.

The standing rule (the Captain, after A&P 2026-11-23): any message we cause in
an attorney's thread asks nothing. An in-turn reply on a law-firm seat that
asks its reader a question, offers choices or asks for a confirmation
(``shared.firm_question``) is held and redrafted as statements of what was or
will be done, or as ``firm_question.LOOK_INTO`` alone (always, when the matter
is unclear), which pages SMD when it goes. Past its cap the model is told to
send exactly that line, and a hold left unsent pages SMD as
``reply_held:firm_question``.

Not checked: a bound reply (a job's delivery, an SMD note, a chronology hold's
one question: words the broker or a job wrote), a reply to SMD's own address,
a seat of any other vertical, and every line of the turn's required blocks
(code's words).

Skills that told the model to ask the firm a question on purpose, as of this
check (each now gets the redraft): demand-letter-drafter, document-drafter,
litigation-status and case-file-manager ("reply asking which matter"),
file-work-requests (which plaintiff), medical-chronology-maintainer (which date
of birth or incident date), combined-post-intake and vendor-invoice-intake
(which matter). None is allowed past it: the rule has no exception. A matter is
never guessed: "which matter" becomes the look-into sentence with SMD paged.
"""

from __future__ import annotations

import sys
from types import ModuleType
from typing import Any

from shared import firm_question

from . import held_notice

_PACKAGE = __name__.rpartition(".")[0]
#: The plugin module this copy serves (``relay_checks._plugin``, likewise).
_plugin: ModuleType = sys.modules[_PACKAGE]
#: Step 5b's own redraft count, per load as the other steps' counters are.
_QUESTION_HOLDS = held_notice.HoldCounter()

#: The hold reason; its cap is ``firm_question.MAX_REDRAFTS``, and past it the
#: model is told to send exactly ``firm_question.LOOK_INTO`` and nothing else
#: (``firm_question.AT_CAP``: A&P authors no held notice, so silence would be
#: all the attorney got).
QUESTION_HOLD_REASON = "firm_question"
#: The counter's key for an email with no id (``HoldCounter.note`` counts
#: nothing for an empty key, so the cap would never fire).
_NO_MESSAGE_ID = "<no message id>"


def question_held(
    cfg: Any,
    origin: Any,
    bound: Any,
    reply_to: Any,
    send_text: str,
    send_html: str,
    say: Any = None,
    session_id: str = "",
) -> bool:
    """Step 5b: hold an in-turn reply to firm staff that asks them something.
    False to go on."""
    hold = firm_question.hold(
        cfg.vertical,
        bound is not None,
        reply_to,
        send_text,
        send_html,
        say,
        lambda: _QUESTION_HOLDS.note(origin.message_id or _NO_MESSAGE_ID),
        firm_question.AT_CAP,
        session_id,
    )
    if hold is not None:
        _plugin._held(QUESTION_HOLD_REASON, origin, rule=hold[0], _detail=hold[1])
    return hold is not None


__all__ = ["QUESTION_HOLD_REASON", "question_held"]
