"""Whether an attorney's sentence about documents outside the store's kinds is already kept (2026-12-29).

``preference_record`` keeps such a sentence as it was said: ``AS_SAID`` with ``scope``, their plain words for which
documents. Before it does, :func:`recorded` looks at the one email the words were found in. The same words in a later
email are said anew, and are not looked at here.

A rule from that email answers for these words only when it is about the same thing (wording or layout) and says all
that they do. Where it is for other documents, nothing is kept and SMD hears of it: one sentence is one rule. Words
taken back, however long ago, never come back from that email.
"""

from __future__ import annotations

from typing import Any

from . import preference_marker, preference_purge, rule_record_verbs, rule_said, rule_store_read
from .broker_context import BrokerContext
from .rule_reach import canon_subject
from .rule_record_words import NotTheirRule, RecordRefused, same_rule, within


def _standing(broker: BrokerContext, rule_id: str) -> dict[str, Any] | None:
    """The rule's words and what it is for, installed or on its way; None when it is neither."""
    rules, why = rule_store_read.wording_rules(rule_store_read.spec_dir())
    if rules is None:
        raise RecordRefused(f"the installed rules cannot be read now ({why})")
    installed = next((r for r in rules if isinstance(r, dict) and r.get("rule_id") == rule_id), None)
    row = rule_record_verbs._store(broker).pending.get(rule_id)
    if installed or not row or rule_record_verbs._install_state(broker, row, settle=False) != "pending":
        return installed
    return {**row["subject"], "text": row["text"]}


def _same_documents(rule: dict[str, Any], subject: dict[str, Any]) -> bool:
    one, other = canon_subject(rule), canon_subject(subject)
    return all(one.get(k) == other.get(k) for k in ("doc_kinds", "scope"))


def recorded(broker: BrokerContext, sender: str, p: dict[str, Any]) -> str:
    """The id of the rule that already says what ``p`` does, or "" when it is to be recorded. Raises ``NotTheirRule``
    when it is not to be: taken back, or already a rule for other documents."""
    db, email, subject = str(broker.audit_db_path or ""), p["email"], p["subject"]
    here = preference_marker.recorded_from(db, sender, email["internet_message_id"])
    gone = preference_purge.taken_back(broker)
    if here is None or gone is None:
        raise RecordRefused("the audit log cannot be read now")
    done = rule_record_verbs._store(broker).pending.find_committed_duplicate(
        instructed_by=sender, scope=rule_record_verbs.SCOPE, text=p["text"], subject=subject
    )
    if done is not None:
        if done["proposal_id"] in gone:
            raise NotTheirRule("these words were taken back, and the rule is being removed now")
        if rule_record_verbs._install_state(broker, done, settle=False) == "failed":
            raise RecordRefused(f"rule {done['proposal_id']} with these words failed to install; owed to SMD")
        return str(done["proposal_id"])
    if not here:
        return ""
    _email, own = rule_record_verbs._evidence(broker, sender, email["graph_message_id"])
    words, why = {r["rule_id"]: r["words"] for r in rule_said.undone(db)}, ""
    for rule_id in here:
        if rule_id in gone:
            # Its words are deleted in time. With none to compare it may be this one, so SMD is told instead.
            if rule_id not in words or same_rule(own, p["text"], words[rule_id]):
                why = "the sender took these words back"
            continue
        rule = _standing(broker, rule_id)
        if rule and rule.get("property") == subject["property"] and within(own, p["text"], str(rule["text"])):
            if _same_documents(rule, subject):
                return rule_id
            why = why or f"rule {rule_id} is already recorded from this sentence, for other documents"
    if why:
        raise NotTheirRule(why)
    return ""


__all__ = ["recorded"]
