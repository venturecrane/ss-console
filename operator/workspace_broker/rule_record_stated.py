"""A firm administrator's written rule, recorded and in force in the same turn (2026-12-08).

    rule_record_stated   agent only, and only on a seat whose
                         ``logic_in_code.rules_by_hand`` is ``enforce``.

WHY. On a rules-by-hand seat an attorney who stated a standing rule was told
"Got it, we'll do it that way from now on." while the rule waited, unseen, for
SMD to record it by hand (2026-12-08: three rules in a drafting request, an owed
item that paged nobody for 16 minutes). The Captain's rule: when an attorney
with the authority writes a rule, the Operator takes it and applies it from then
on, right then, with no read-back and no SMD step. SMD hears of it only when the
write itself fails.

WHO HAS THE AUTHORITY: the firm's Named Administrators (``scope.admins``), the
people who may apply a firm rule without waiting on anyone. Anyone else's rule
is not recorded here.

THE SAME CHECKS AND PATH as SMD's own recorder (``rule_record_verbs.preview``
and ``_record``): a rostered sender, the email a received message from them in
this mailbox's Inbox and logged arriving, not a forward, the rule's text
verbatim in what they wrote and saying something of its own; then propose,
commit and watch the install exactly as a confirmed yes does. The model only
names the email, the words and the document kinds; every fact the rule rests on
is read here, from the seat's config and the mailbox.

WHAT DIFFERS from SMD's hand recorder: no dry-run digest (nobody reads one; the
checks run once, fresh, under the establishment lock), the recorder is the
fixed :data:`RECORDED_BY` and the reason the fixed :data:`REASON`, a rule whose
first word may point at an earlier sentence is refused (nobody is there to
supply it), and nothing replaces an installed rule. The audit row is
``RULE_RECORDED_BY_SMD`` with ``automatic: true``.

TWO KINDS OF NO. ``technical: false``: the rule is not the person's to record
this way (not an administrator, words not theirs, nothing of its own, someone
else's email, a forward, a rule that points elsewhere or would replace one):
nothing is written and SMD is not told. ``technical: true``: anything else (the
mailbox or the store could not be read, a ceiling, a conflict with a rule
already committed): the write failed, and the seat pages SMD.
"""

from __future__ import annotations

from typing import Any

from . import medchron_ledger, rule_record_verbs
from .broker_context import BrokerContext
from .establishment_validation import EstablishmentValidationError
from .logic_in_code import ENFORCE, RULES_BY_HAND, load_switch
from .rule_record_words import NotTheirRule, RecordRefused, may_not_stand_alone

VERB = "rule_record_stated"
#: Who applied it, on the installed rule: SMD's operations address (the intake requires any non-empty address).
RECORDED_BY = "team@smd.services"
#: Why, kept off the ledger like every recorder's reason.
REASON = "Stated by a firm administrator in their own email on a seat where rules apply as stated."


def _refused(reason: str, technical: bool) -> dict[str, Any]:
    return {**rule_record_verbs._refusal(reason), "technical": technical}


def _authority(broker: BrokerContext, sender: Any) -> dict[str, Any] | None:
    """The refusal when this seat does not take stated rules, or the sender may not state one; else None."""
    path = str(broker.customer_path) if getattr(broker, "customer_path", None) else None
    switch = load_switch(RULES_BY_HAND, path)
    if switch.error is not None or switch.mode != ENFORCE:
        return _refused("this seat does not record stated rules (logic_in_code.rules_by_hand)", False)
    admins = medchron_ledger.admins_from_customer_yaml(path) if path else None
    if admins is None:
        return _refused("the seat's administrators (scope.admins) cannot be read", True)
    if str(sender or "").strip().lower() not in admins:
        return _refused("the sender is not one of the firm's administrators (scope.admins)", False)
    return None


def record_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """Record the rule as stated, or refuse with nothing written. ``accepted`` says which;
    a refusal's ``technical`` says whether SMD must hear of it."""
    if broker.ledger is None or broker.establishment is None:
        raise ValueError("rule_record_stated needs the audit ledger and the establishment spool")
    refused = _authority(broker, request.get("sender"))
    if refused is not None:
        return refused
    fields = {k: request.get(k) for k in ("sender", "message_id", "text", "subject")}
    try:
        p = rule_record_verbs.preview(broker, {**fields, "recorded_by": RECORDED_BY, "reason": REASON})
        if may_not_stand_alone(p["text"]):
            raise NotTheirRule("the rule opens with a word that may point at an earlier sentence")
        if p["replacing"]:
            raise NotTheirRule("the rule would replace an installed rule; SMD decides that")
        out = rule_record_verbs._record(broker, p, automatic=True)
    except NotTheirRule as exc:
        return _refused(str(exc), False)
    except (RecordRefused, EstablishmentValidationError) as exc:
        return _refused(str(exc), True)
    return {k: out.get(k) for k in ("ok", "accepted", "already_recorded", "proposal_id", "run_id", "installed_at")}


__all__ = ["REASON", "RECORDED_BY", "VERB", "record_verb"]
