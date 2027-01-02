"""What the second reading's answer does to a held row (``rule_held``): the one place anything is kept or let go.

    right            it is what their words mean: kept. A changed document alone, or something asked for once,
                     says nothing for certain, so one is a CANDIDATE, kept once a second instance bears it out.
    wrong            their words do not say it. A stated rule is SMD's one item. A correction somebody wrote is a
                     candidate; a change or an ask nobody explained is let go, since a second one installs the words
                     of the first, and nothing would ever have called those right.
    not_a_rule       it was about this one document, or no rule at all: let go. A stated one is SMD's one item.
    same_as <id>     it says what <id> already says. A kept item learned gains the evidence and nothing else of it
                     changes; a candidate that now has two instances is kept.
    replaces <id>    kept, in place of <id>, when that is theirs to end and is for no more than this is (:func:`_ends`).
                     For more than this, both are kept. A person's own word is kept beside somebody else's lesson,
                     which ranks below it.

The model says what the words mean. Code says who may replace what, whose it is and whether there is room
(``rule_record_verbs._adjustments``). It is installed by the one path every rule takes (``rule_record_verbs._record``),
under the held row's own id, with the person's words beside it.

WHEN IT CANNOT BE KEPT. A write that failed leaves the row held and it is offered again later; from a turn it ends, and
the turn tells SMD. A refusal ends it: a stated rule as SMD's one item, something learned as nothing.
"""

from __future__ import annotations

import hashlib
import secrets
import time
from typing import Any

from core.knowledge_base import (
    preference_marker,
    preference_purge,
    rule_held,
    rule_owed_close,
    rule_reach_said,
    rule_record_verbs,
    rule_said,
    rule_store_read,
)
from workspace_broker import waiting_rules
from workspace_broker.broker_context import BrokerContext
from core.knowledge_base.rule_reach import LEARNED, REACH_KEYS, STATED
from core.knowledge_base.rule_reach_said import ForSmd
from core.knowledge_base.rule_reach_said import owner
from core.knowledge_base.rule_record_words import NotTheirRule, RecordRefused, fold

RIGHT, WRONG, NOT_A_RULE, SAME, REPLACES = "right", "wrong", "not_a_rule", "same_as", "replaces"
SAID, EDIT, ASKED = "said", "edit", "asked"
EVIDENCE_MAX = 50
#: Why, kept off the ledger like every recorded rule's reason.
REASON = "Said by one of the client's staff in their own email, or shown by a change they made to our work."
_KEEP = ("ok", "accepted", "already_recorded", "proposal_id", "run_id", "installed_at")


def _pending(broker: BrokerContext) -> Any:
    return rule_record_verbs._store(broker).pending


def _learned(row: dict[str, Any]) -> bool:
    return row["payload"]["how"] == LEARNED


def _installed(rule_id: str = "") -> list[dict[str, Any]]:
    """The installed rules a person stated or that were learned; the one named."""
    rules, why = rule_store_read.wording_rules(rule_store_read.spec_dir())
    if rules is None:
        raise RecordRefused(f"the installed rules cannot be read now ({why})")
    ours = [r for r in rules if isinstance(r, dict) and r.get("applied_by") == preference_marker.APPLIED_AS]
    return [r for r in ours if not rule_id or r.get("rule_id") == rule_id]


def _marks(e: dict[str, str]) -> set[tuple[str, str]]:
    """What one thing seen is known by. Said: its email, whatever it says and of how many files. Changed or asked for:
    its request, its file and its email, any one of which makes two of them one instance."""
    if e["kind"] == SAID:
        return {(SAID, str(e.get("email") or e.get("file") or ""))}
    return {(k, str(e[k])) for k in ("request", "file", "email") if e.get(k)}


def instances(evidence: list[dict[str, str]]) -> list[dict[str, str]]:
    """The first of each instance in ``evidence``: several papers changed at one sitting are one, and so is one paper
    looked at twice (``shared.wording_rules.instances`` counts the same)."""
    seen: set[tuple[str, str]] = set()
    out = []
    for e in evidence:
        if not (marks := _marks(e)) & seen:
            out.append(e)
        seen |= marks
    return out[:EVIDENCE_MAX]


def _both(had: list[dict[str, str]], more: list[dict[str, str]]) -> list[dict[str, str]]:
    """``had`` with what ``more`` shows that it does not."""
    seen = set().union(*map(_marks, had))
    return [*had, *(e for e in more if not _marks(e) <= seen)][:EVIDENCE_MAX]


def _for_root(evidence: list[dict[str, str]]) -> list[dict[str, str]]:
    """``evidence`` as it is installed: a thing asked for is an ``edit`` with its email and request, which count alike.
    An earlier release refuses every rule of the client's over one entry of a kind it does not know."""
    return [{**e, "kind": EDIT} if e["kind"] == ASKED else e for e in evidence]


def certain(evidence: list[dict[str, str]]) -> bool:
    """Whether what was seen is enough to act on: somebody said it of work we had made, or it was seen twice."""
    return any(e["kind"] == SAID for e in evidence) or len(instances(evidence)) > 1


def beside(broker: BrokerContext, row: dict[str, Any]) -> list[dict[str, Any]]:
    """What the row may be the same as, or replace, each with what it covers: the person's own rules, and what is
    learned or not yet certain about the same person's documents."""
    whom = owner(row["subject"])

    def near(rule: dict[str, Any]) -> bool:
        same = bool(whom) and owner(rule) == whom
        return rule.get("instructed_by") == row["instructed_by"] or same and rule.get("how") == LEARNED

    kept = [(str(r["rule_id"]), str(r["text"]), str(r.get("how") or STATED), r) for r in _installed() if near(r)]
    maybe = [
        (c["proposal_id"], c["text"], LEARNED, c["subject"])
        for c in rule_held.open_rows(_pending(broker))
        if rule_held.is_candidate(c) and owner(c["subject"]) == whom
    ]
    whose = str(row["payload"].get("whose") or "")
    own = str(row["subject"].get("attorney") or "") if whose == rule_reach_said.SENDER and not _learned(row) else ""
    return [
        {"id": i, "text": t, "how": how, "covers": rule_reach_said.covers(reach, own)}
        for i, t, how, reach in [*kept, *maybe]
    ]


def drop(broker: BrokerContext, row: dict[str, Any], **left: Any) -> None:
    """Let the row go, with nobody told."""
    left = left or {"ended": rule_held.DECLINED}
    rule_held.end(_pending(broker), row, rule_reach_said.RECORDED_BY, **left)


def to_smd(broker: BrokerContext, row: dict[str, Any], why: str) -> None:
    """End a stated rule as SMD's one item, which names the row; its words stay there for SMD."""
    append = getattr(broker.ledger, "append", None)
    if waiting_rules.hand_over(str(broker.audit_db_path), append, [row], f"not kept ({why})"):
        raise RecordRefused("SMD's item for the rule could not be written")
    pending = _pending(broker)
    rule_held.end(pending, row, rule_reach_said.RECORDED_BY, keep_words=True, ended=rule_held.DECLINED)


def _let_go(broker: BrokerContext, row: dict[str, Any], why: str, smds: bool = True) -> dict[str, Any]:
    if _learned(row) or not smds:
        drop(broker, row)
    else:
        to_smd(broker, row, why)
    return {"ok": True, "accepted": True, "declined": True, "say": ""}


def _said(broker: BrokerContext, row: dict[str, Any], out: dict[str, Any], request: dict[str, Any]) -> dict[str, Any]:
    """``out`` with the sentence for the reply to the email the row came from. Nothing learned is ever spoken of,
    nor a rule handed once that reply had gone (``after_reply``)."""
    out, email = {k: out.get(k) for k in _KEEP}, row["payload"].get("email") or {}
    if _learned(row) or row["payload"].get("after_reply") or not email.get("internet_message_id"):
        return {**out, "say": ""}
    rule_id, ref, db = str(out["proposal_id"]), email["internet_message_id"], str(broker.audit_db_path)
    settled = bool(out["installed_at"] or out["already_recorded"] and not out["run_id"])
    rule_owed_close.sent_back(db, ref, request.get("sent_back"), rule_id, settled)
    rule = {"id": rule_id, "text": row["text"], **row["subject"]}
    say = rule_said.set_sentence(row["text"])
    return {**out, "say": rule_said.note(db, email, row["instructed_by"], rule, rule_said.SET, say)}


def _is(broker: BrokerContext, row: dict[str, Any], rule: dict[str, Any], request: dict[str, Any]) -> dict[str, Any]:
    """The row says what installed ``rule`` says: it ends as that rule."""
    rule_id = str(rule["rule_id"])
    if preference_purge.leaving(broker, rule_id):
        raise RecordRefused(f"rule {rule_id} with these words is being removed now")
    if _learned(row) and rule.get("how") == LEARNED:
        _add_evidence(broker, row, rule)
    ref = row["payload"]["email"]["internet_message_id"]
    if ref and not _learned(row):
        rule_owed_close.close_restated(broker.audit_db_path, rule_id, ref)
    out = {"ok": True, "accepted": True, "already_recorded": True, "proposal_id": rule_id}
    out = _said(broker, row, out, request)
    drop(broker, row, became=rule_id)
    return out


def _add_evidence(broker: BrokerContext, row: dict[str, Any], rule: dict[str, Any]) -> None:
    """Hand the root intake the kept item again with what was seen now: under an id it already holds it adds the
    evidence that is new and changes nothing else, and without that id nothing at all
    (``shared.wording_rules.merge``)."""
    run_id, at = secrets.token_hex(16), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    adjustment = {
        "id": rule["rule_id"],
        "text": rule["text"],
        "sha256": hashlib.sha256(str(rule["text"]).encode()).hexdigest(),
        "instructed_by": rule["instructed_by"],
        "applied_by": preference_marker.APPLIED_AS,
        "at": str(rule.get("at") or at),
        **{k: rule[k] for k in REACH_KEYS if rule.get(k)},
        "how": LEARNED,
        "evidence": _for_root(row["payload"]["evidence"]),
    }
    submission = {
        "phase": "install",
        "scope": rule_record_verbs.SCOPE,
        "evidence_only": True,  # the rule may be gone by the time the run is taken: it is never put back
        "run_id": run_id,
        "output_class": rule_reach_said.OUTPUT_CLASS,
        "property": rule["property"],
        "adjustment": adjustment,
        "instructed_by": rule_reach_said.RECORDED_BY,
        "source_ref": row["payload"]["email"]["internet_message_id"][:200] or row["proposal_id"],
        "created_at": time.time(),
    }
    rule_record_verbs._store(broker)._materialize_run(run_id, submission, [], move=False)


def _covers(have: dict[str, Any], want: dict[str, Any]) -> bool:
    """Whether one reach takes in all of another: what says the same of less is not the same rule."""
    store, sets = rule_said.wording_rules_store, have.get("set_types")
    covers, of = store.covers_kind, (owner, store.subject_of, lambda reach: str(reach.get("reader") or ""))
    wider = all(not part(have) or fold(part(have)) == fold(part(want)) for part in of)
    wider = wider and (not sets or bool(want.get("set_types")) and set(want["set_types"]) <= set(sets))
    return wider and all(covers(have.get("doc_kinds") or [], kind) for kind in want.get("doc_kinds") or [])


def _own_name(row: dict[str, Any]) -> str:
    """The name the row's person's own documents go by, or ``""``."""
    return rule_reach_said.own(row["instructed_by"])


def _may_end(row: dict[str, Any], rule: dict[str, Any]) -> bool:
    """Whether ``rule`` is this person's to end: their own, or a lesson about their own documents."""
    me = owner({"attorney": _own_name(row)}) if rule.get("how") == LEARNED else ""
    return _own(row, rule) or bool(me) and owner(rule) == me


def _ends(row: dict[str, Any], rule: dict[str, Any]) -> list[str]:
    """``rule``, when keeping the row ends it: theirs to end, of the same property, and for nothing the row is not."""
    here = rule.get("property") == row["subject"]["property"] and _covers(row["subject"], rule)
    return [str(rule["rule_id"])] if here and _may_end(row, rule) else []


def _keep(
    broker: BrokerContext, row: dict[str, Any], request: dict[str, Any], replaces: list[str] | None = None
) -> dict[str, Any]:
    """Install the row as the rule it is."""
    held, subject = row["payload"], row["subject"]
    if replaces is None and (same := rule_said.installed(row["text"], subject)) is not None:
        if _again(row, same):
            subject = {**subject, "property": same["property"], "doc_kinds": same["doc_kinds"]}
            replaces = [same["rule_id"]] if _may_end(row, same) else []
        elif _learned(row) or same.get("how") != LEARNED:
            return _is(broker, row, same, request)
        else:
            replaces = _ends(row, same)
    p: dict[str, Any] = {
        "sender": row["instructed_by"],
        "recorded_by": rule_reach_said.RECORDED_BY,
        "reason": REASON,
        "subject": subject,
        "text": row["text"],
        "own_part": row["text"],
        "refers_to": "",
        "replaces": replaces or [],
        "own_name": _own_name(row),
        "email": held["email"],
        "held": row["proposal_id"],
        "how": held["how"],
        "proof": held["proof"],
        "evidence": _for_root(held["evidence"]),
    }
    p["replacing"] = rule_record_verbs._replacing(broker, p)
    p["digest"] = rule_record_verbs._digest(p)
    out = rule_record_verbs._record(broker, p, automatic=True, stated_in_revision=True)
    if out["proposal_id"] != row["proposal_id"]:
        out = _said(broker, row, out, request)
        drop(broker, row, became=out["proposal_id"])
        return out
    out = _said(broker, row, out, request)
    rule_held.committed(_pending(broker), row["proposal_id"])
    return out


def _own(row: dict[str, Any], rule: dict[str, Any]) -> bool:
    return rule.get("instructed_by") == row["instructed_by"]


def _again(row: dict[str, Any], rule: dict[str, Any]) -> bool:
    """Whether a person says ``rule`` again after another took its place: the later of two that disagree wins, so it
    is kept anew with today's date."""
    said = rule_record_verbs.stated_at(row["payload"]["email"]["received_at"])
    return not _learned(row) and rule_said.overtaken(rule) and said > str(rule.get("at") or "")


def _maybe(broker: BrokerContext, row: dict[str, Any]) -> dict[str, Any]:
    rule_held.to_candidate(_pending(broker), row)
    return {"ok": True, "accepted": True, "candidate": True, "proposal_id": row["proposal_id"], "say": ""}


def _right(broker: BrokerContext, row: dict[str, Any], request: dict[str, Any]) -> dict[str, Any]:
    if _learned(row) and not certain(row["payload"]["evidence"]):
        return _maybe(broker, row)
    return _keep(broker, row, request)


def _candidate(broker: BrokerContext, row: dict[str, Any], rule_id: str) -> dict[str, Any] | None:
    """The candidate named, about the same person's documents."""
    found = _pending(broker).get(rule_id)
    if found is None or not rule_held.is_open(found) or not rule_held.is_candidate(found):
        return None
    return found if owner(found["subject"]) == owner(row["subject"]) else None


def _borne_out(
    broker: BrokerContext, maybe: dict[str, Any], row: dict[str, Any], request: dict[str, Any]
) -> dict[str, Any]:
    """The candidate with the row's instance added; kept, once it has two. Its own words never change."""
    pending, before = _pending(broker), maybe["payload"]
    evidence = _both(before["evidence"], row["payload"]["evidence"])
    ours = {} if before["proof"] else {k: row["payload"][k] for k in ("proof", "email")}
    now = rule_held.change(pending, maybe, evidence=evidence, **ours)
    if not certain(evidence):
        return {"ok": True, "accepted": True, "candidate": True, "proposal_id": maybe["proposal_id"], "say": ""}
    try:
        return _keep(broker, now, request)
    except Exception:  # a candidate still, as it was: the row it came with is offered again
        rule_held.back(pending, maybe["proposal_id"])
        rule_held.change(pending, maybe)
        raise


def _same(broker: BrokerContext, row: dict[str, Any], rule_id: str, request: dict[str, Any]) -> dict[str, Any]:
    maybe = _candidate(broker, row, rule_id)
    if maybe is not None:
        if not _learned(row):  # said outright now: the rule is theirs, in the words just read as right
            out = _keep(broker, row, request)
            if _covers(row["subject"], maybe["subject"]):
                drop(broker, maybe, became=out["proposal_id"])
            return out
        if not _covers(maybe["subject"], row["subject"]):
            return _right(broker, row, request)
        out = _borne_out(broker, maybe, row, request)
        drop(broker, row, became=rule_id)  # its instance is the candidate's from here on
        return out
    [rule] = _installed(rule_id) or [None]
    if rule is None:
        raise RecordRefused(f"rule {rule_id} is not installed, so nothing is the same as it")
    if not _covers(rule, row["subject"]):
        return _right(broker, row, request)
    if not _learned(row) and rule.get("how") == LEARNED or _again(row, rule):
        return _keep(broker, row, request, _ends(row, rule))
    return _is(broker, row, rule, request)


def _instead(broker: BrokerContext, row: dict[str, Any], rule_id: str, request: dict[str, Any]) -> dict[str, Any]:
    if _learned(row) and not certain(row["payload"]["evidence"]):
        return _maybe(broker, row)
    maybe = _candidate(broker, row, rule_id)
    if maybe is not None:
        out = _keep(broker, row, request)
        if _covers(row["subject"], maybe["subject"]):
            drop(broker, maybe)
        return out
    [rule] = _installed(rule_id) or [None]
    if rule is None:
        raise RecordRefused(f"rule {rule_id} is not installed, so nothing takes its place")
    if not _covers(row["subject"], rule):
        return _right(broker, row, request)  # for other work, or for less of it: both stand
    if not _learned(row) and rule.get("how") == LEARNED:
        return _keep(broker, row, request, _ends(row, rule))
    if not _may_end(row, rule):
        raise ForSmd("it would take the place of a rule someone else gave")
    if _learned(row) and rule.get("how") != LEARNED:
        raise ForSmd("something learned never takes the place of a rule a person stated")
    if rule.get("property") != row["subject"]["property"]:
        raise ForSmd("it would take the place of a rule about something else")
    return _keep(broker, row, request, [rule_id])


def _answered(broker: BrokerContext, row: dict[str, Any], request: dict[str, Any], sent_back: bool) -> dict[str, Any]:
    answer, _, rule_id = str(request.get("read") or "").strip().partition(" ")
    rule_id = rule_id.strip().lower()
    if answer == RIGHT and not rule_id:
        return _right(broker, row, request)
    if answer == WRONG and not rule_id:
        if _learned(row) and any(e["kind"] == SAID for e in row["payload"]["evidence"]):
            return _maybe(broker, row)
        # Sent back once already: that item is open, and is this rule's one.
        return _let_go(broker, row, "its words do not say it", not sent_back)
    if answer == NOT_A_RULE and not rule_id:
        return _let_go(broker, row, "read as no standing rule", not sent_back)
    if answer == SAME and rule_id:
        return _same(broker, row, rule_id, request)
    if answer == REPLACES and rule_id:
        return _instead(broker, row, rule_id, request)
    raise RecordRefused("the second reading gave no answer that can be acted on")


def settle(broker: BrokerContext, row: dict[str, Any], request: dict[str, Any], *, turn: bool) -> dict[str, Any]:
    """Do what the reading said. Raises for a turn, which tells SMD itself, with the row ended."""
    pending = _pending(broker)
    try:
        return _answered(broker, row, request, turn and bool(request.get("sent_back")))
    except NotTheirRule as exc:
        if turn:
            drop(broker, row)
            raise
        rule_held.back(pending, row["proposal_id"])
        return _let_go(broker, pending.get(row["proposal_id"]) or row, str(exc))
    except Exception:
        if turn:
            drop(broker, row)
        else:
            rule_held.back(pending, row["proposal_id"])
        raise


def already(broker: BrokerContext, row: dict[str, Any], request: dict[str, Any], ref: str = "") -> dict[str, Any]:
    """The answer for words that were settled before: the rule they became, or no. ``ref``: the email that says them."""
    payload = row["payload"] or {}
    rule_id = row["proposal_id"] if row["consumed_at"] is not None else str(payload.get("became") or "")
    if not rule_id:
        raise NotTheirRule("these words of this email were read before, and nothing was kept")
    done = _pending(broker).get(rule_id) or {}
    present = rule_store_read.read_store().presence(rule_id) == rule_store_read.PRESENT
    if not present and (
        not done.get("consumed_at") or rule_record_verbs._install_state(broker, done, settle=False) != "pending"
    ):
        raise RecordRefused(f"rule {rule_id} with these words is recorded but no longer installed")
    out = {"ok": True, "accepted": True, "already_recorded": True, "proposal_id": rule_id, "held": rule_id}
    out |= {"run_id": done.get("consumed_run_id"), "installed_at": done.get("installed_at")}
    if ref:
        rule_owed_close.sent_back(str(broker.audit_db_path), ref, request.get("sent_back"), rule_id, present)
    said = rule_said.said_of(str(broker.audit_db_path), rule_id, str(request.get("message_id") or ""))
    return {**out, "say": said}


__all__ = ["EVIDENCE_MAX", "already", "beside", "certain", "drop", "instances", "settle", "to_smd"]
