"""The firm's confirmed wording rules, put into what a task sends the model.

WHY (2026-11-06). A firm's wording rule ("never cite the medical records in a
brief") was installed on the seat and read only by chat turns, while every
document the firm receives is made by a queued task. So the rule bound to nothing
the firm got, the firm was told "recorded, but not yet in effect", and SMD pasted
rules into prompt files by hand. The seat's spec applier now writes each rule
with the kinds and the attorney it covers to ``classes/work_product/wording.json``
(overlay ``shared/wording_rules.py``); this module reads it through
``wording_rules_store``, the twin the install letter reads through, and hands the
kinds of work the block of rules in scope.

WHICH RULES, IN CODE. :func:`freeze` runs once per task, after the matter record
is read: it selects by the task's document kind and the attorney the matter
record names (``facts.json`` ``responsible_attorney``, the attorney whose name
the document goes out under) and the document's reader (the kind's reader in the
document-kind registry, ``operator_connector_sdk.library.readers``; for a demand
its variant's, so a demand freezes once its variant is read), and writes the
selection to ``wording-rules.json`` in the task's data. Compose and repair read only that file (:func:`block_for`), so
a resumed task writes by the rules it started with. A rule for another kind or
another attorney is never in it.

READ ONCE MORE BEFORE THE DRAFTING STEP (Captain, 2026-12-08). A rule an
administrator writes applies at once, and the email that asked for a document
may state rules for it: the seat records them in the same turn, seconds after
the task froze its rules. :func:`refresh` runs once, right before the task's
first document is composed: every rule now in force for the task's kind,
attorney and reader that it did not freeze is added (never one taken away), so
a rule stated in the request's own email, or recorded while the task read the
file, binds the request. A rule limited to set types is not added then: its
check runs before anything is paid (``drafting/rules_uncoded.before_spend``).
Once composing has begun the rules stand as they are, and a store that cannot
be read then adds nothing.

DARK UNTIL THE SEAT IS SWITCHED ON. The seat's ``logic_in_code.wording_rules``
(read through the connector's copy of ``logic_in_code.py``, which this venv
installs). In ``observe``, every seat's value until it is switched on,
:func:`freeze` writes nothing and reads nothing, :func:`block_for` returns
``""``, and every kind of work sends the model the bytes it sent before this existed.

AN UNTRUSTWORTHY STORE HOLDS THE TASK (switched on only). A store that is present
and cannot be trusted (a torn manifest, a digest mismatch, a schema this code
does not read) is not "no rules": a draft written without a rule the firm
confirmed is the defect this exists to end, and ADR 0083's 2026-08-10 amendment
refuses a ``work_product`` spec the seat cannot trust. So :func:`freeze` raises
:class:`StoreUnusable` before anything is paid, the kind holds the task for SMD,
and :func:`alert_unusable` pages from the daemon. This differs on purpose from
the layout rules (``drafting/firm_rules.py``), which draft on the firm's
authored layout and page: a layout the firm already accepted is a safe base to
fall back to, and a document with no word of a confirmed rule is not.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from smokeball_connector import logic_in_code

from . import seat_layout, wording_rules_store

ENV_DIR = "TASKS_SPEC_DIR"
#: The spec applier's install dir (``spec_applier/__main__.py``).
DEFAULT_DIR = seat_layout.SPECS
#: The task's frozen selection, beside its state.
FILE = "wording-rules.json"
#: The seat switch (``logic_in_code.WORDING_RULES``).
SWITCH = logic_in_code.WORDING_RULES
#: The proof alert that puts an untrustworthy store on SMD's desk: the code the
#: layout rules already page with (``proof/gate.py`` CODES), one vocabulary.
UNUSABLE_CODE = "rule_store_unusable"


#: The document kind a demand task writes.
DEMAND_KIND = "demand_letter"


class StoreUnusable(RuntimeError):
    """The installed wording store is present and cannot be trusted."""


def _spec_dir() -> Path:
    return Path(os.environ.get(ENV_DIR) or DEFAULT_DIR)


def switched_on() -> bool:
    return logic_in_code.load_switch(SWITCH).enforcing


def _said(value: Any) -> str:
    """Words as two rows are compared: spacing, case and curly quotes folded."""
    return " ".join(str(value or "").translate(_QUOTES).split()).casefold()


def _text_key(rule: dict[str, Any]) -> str:
    """A rule as two rows are compared: its text, its wording and its phrases.
    A rule restated with corrected wording or phrases is a different rule, never
    folded into the old one."""
    parts = [_said(rule.get("text"))]
    for field in ("wording", "phrases"):
        got = rule.get(field)
        parts.append("\x1f".join(_said(w) for w in got) if isinstance(got, list) else "")
    # The same words for other set types are another rule (the narrower
    # restatement of a wider rule stands beside it until the store drops one).
    # Absent, the key is the one it was before ``set_types`` existed.
    scoped = rule.get("set_types")
    if scoped:
        parts.append("\x1f".join(sorted(str(t) for t in scoped)))
    # What was learned from past work is never folded into a rule somebody stated.
    if wording_rules_store.learned(rule):
        parts.append(wording_rules_store.LEARNED)
    return hashlib.sha256("\x1e".join(parts).encode("utf-8")).hexdigest()


_QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'})
_NEVER = datetime.min.replace(tzinfo=timezone.utc)


def _when(rule: dict[str, Any]) -> datetime:
    """When the rule was stated; a missing or unreadable ``at`` reads as oldest."""
    try:
        got = datetime.fromisoformat(str(rule.get("at") or "").replace("Z", "+00:00"))
    except ValueError:
        return _NEVER
    return got if got.tzinfo else got.replace(tzinfo=timezone.utc)


def fold(rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rules whose words are the same, folded to one (2026-11-23: the firm's
    rule store held the same rule twice, and every rule was asked about and
    applied twice). The folded rule keeps the OLDEST row's id, so a task's notes
    name the rule as first stated, and carries the NEWEST row's ``at``, so a
    later rule's precedence over an earlier one is by the last time it was said;
    it stands where its newest row stood. The other ids, and every id a row
    already carried as ``aliases`` (a rule that replaced another), are kept as
    ``aliases``. Reach (kinds, attorney, reader, set types) is the oldest row's.
    A list with no repeated words is returned as it came."""
    groups: dict[str, list[int]] = {}
    for i, rule in enumerate(rules):
        groups.setdefault(_text_key(rule), []).append(i)
    out: list[tuple[int, dict[str, Any]]] = []
    for idx in groups.values():
        if len(idx) == 1:
            out.append((idx[0], rules[idx[0]]))
            continue
        oldest = min(idx, key=lambda i: (_when(rules[i]), i))
        newest = max(idx, key=lambda i: (_when(rules[i]), i))
        kept = str(rules[oldest]["rule_id"])
        named = [str(rules[i]["rule_id"]) for i in idx] + [str(a) for i in idx for a in rules[i].get("aliases") or []]
        aliases = [a for a in dict.fromkeys(named) if a != kept]
        words = {k: rules[newest][k] for k in ("wording", "phrases") if k in rules[newest]}
        rule = {**rules[oldest], **words, "at": rules[newest].get("at", ""), "aliases": aliases}
        # The date the firm reads is its ``at``'s: the newest row's, or none.
        rule.pop("stated_on", None)
        rule.update({"stated_on": rules[newest]["stated_on"]} if "stated_on" in rules[newest] else {})
        out.append((newest, rule))
    return [rule for _i, rule in sorted(out, key=lambda pair: pair[0])]


def freeze(data: Path, kind: str, attorney: Any, reader: str | None = None) -> list[dict[str, Any]]:
    """Select this task's rules once and write them to ``data/FILE``.

    Off: nothing is read or written, ``[]``. Already frozen: the frozen rules.
    """
    path = Path(data) / FILE
    if path.is_file():
        return frozen(data)
    if not switched_on():
        return []
    store = wording_rules_store.read(_spec_dir())
    if store.status == wording_rules_store.UNUSABLE:
        raise StoreUnusable(store.reason)
    rules = fold(wording_rules_store.applicable(store.rules, kind, attorney, reader))
    selected = {"kind": kind, "attorney": attorney or None, "reader": reader, "rules": rules}
    tmp = path.with_name(f".{FILE}.tmp")
    tmp.write_text(json.dumps(selected, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(path)
    return rules


#: Set on the frozen record once :func:`refresh` read the store again; the ids it added beside it.
REFRESHED = "refreshed"
ADDED = "added_before_drafting"


def _composing(state: dict[str, Any]) -> bool:
    """Has any document of the task been composed (a ``compose`` stage done, a unit's or the task's)?"""
    return any(
        (key == "compose" or str(key).endswith(":compose")) and isinstance(v, dict) and v.get("status") == "done"
        for key, v in state.items()
    )


def refresh(data: Path, state: dict[str, Any]) -> list[str]:
    """Before the task's first document is composed, add every rule now in force for it that it did not
    freeze; once per task. Returns the ids added. Never raises: a store that cannot be read adds nothing."""
    rec = record(data)
    if rec is None or rec.get(REFRESHED) or _composing(state) or not switched_on():
        return []
    try:
        store = wording_rules_store.read(_spec_dir())
    except Exception:  # noqa: BLE001 - the rules the task froze stand
        return []
    if store.status == wording_rules_store.UNUSABLE:
        return []
    had = list(rec.get("rules") or [])
    known = {str(r.get("rule_id")) for r in had} | {str(a) for r in had for a in r.get("aliases") or []}
    keys = {_text_key(r) for r in had}
    kind = str(rec.get("kind") or "")
    now = fold(wording_rules_store.applicable(store.rules, kind, rec.get("attorney"), rec.get("reader")))
    new = [r for r in now if str(r["rule_id"]) not in known and _text_key(r) not in keys and not r.get("set_types")]
    rec.update({"rules": had + new, REFRESHED: True, ADDED: [str(r["rule_id"]) for r in new]})
    path = Path(data) / FILE
    tmp = path.with_name(f".{FILE}.tmp")
    tmp.write_text(json.dumps(rec, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(path)
    return rec[ADDED]


def refreeze(data: Path, attorney: str, state: dict[str, Any]) -> bool:
    """Before the task's first document is composed, the rules frozen again for ``attorney`` when they were
    frozen for another (a drafting request that names an attorney other than the matter's is read only once
    its door closes, after the freeze: drafting/attorney_voice.py). True when they were. A store that cannot
    be read keeps the rules the task froze."""
    rec = record(data)
    same = rec is not None and wording_rules_store.name_key(rec.get("attorney")) == wording_rules_store.name_key(
        attorney
    )
    if rec is None or same or _composing(state) or not switched_on():
        return False
    path = Path(data) / FILE
    kept = path.read_bytes()
    path.unlink()
    try:
        freeze(data, str(rec.get("kind") or ""), attorney, rec.get("reader"))
    except StoreUnusable:
        path.write_bytes(kept)
        return False
    return True


def demand_kind(task: Any) -> str | None:
    """A demand task's kind for the rules, or None when it drafts no letter."""
    return DEMAND_KIND if task.wants("demand") else None


def freeze_or_hold(
    data: Path, kind: str | None, facts: dict[str, Any], hold: type[Exception], reader: str | None = None
) -> None:
    """:func:`freeze` for the attorney the matter record names and the document's
    ``reader``, raising ``hold`` (the kind's held outcome) when the store cannot
    be trusted. ``kind`` None: the task writes no document the rules cover, and
    nothing is read."""
    if kind is None:
        return
    try:
        freeze(data, kind, facts.get("responsible_attorney"), reader)
    except StoreUnusable as exc:
        raise hold(hold_reason(exc)) from None


#: The document kinds a rule's ``set_types`` binds: a response task's served sets
#: (``drafting/set_types.py``). On any other kind a rule that names set types
#: covers the document as if it named none (a rule recorded for responses and
#: memos binds its set types on the responses only). A propounded set (``discovery_set``)
#: is not one: its plan is made after spend and may hold a unit of no known type,
#: so a set-scoped rule binds every unit of a propounded task.
SET_KINDS = frozenset({"discovery_response"})


def covers(rule: dict[str, Any], kind: Any, set_type: str | None) -> bool:
    """Whether ``rule`` binds a document of ``kind`` whose set is ``set_type``.

    A rule with no ``set_types`` binds every set, exactly as before the key
    existed. A scoped rule binds a set kind's document only when that
    document's set type is one it names; a document that cannot say its set
    type (``None``) follows only unscoped rules, so a scoped rule never leaks
    into a set it does not name (the task stops before spend first:
    ``rules_uncoded.before_spend``)."""
    scoped = rule.get("set_types")
    if not scoped or kind not in SET_KINDS:
        return True
    return set_type in scoped


def record(data: Path) -> dict[str, Any] | None:
    """The task's frozen record as :func:`freeze` wrote it, every rule in it,
    or None when nothing was frozen. For readers that name rules by id or show
    SMD the whole record; a reader that applies rules asks :func:`rules_for`."""
    path = Path(data) / FILE
    if not path.is_file():
        return None
    got = json.loads(path.read_text(encoding="utf-8"))
    return got if isinstance(got, dict) else None


def frozen(data: Path) -> list[dict[str, Any]]:
    """Every rule the task froze, unfiltered (ids, phrases, dates)."""
    return list((record(data) or {}).get("rules") or [])


def stated(rule: dict[str, Any]) -> str:
    """When the firm stated ``rule``, as the firm reads it: its ``stated_on``
    (a plain date in the firm's own time zone, "December 1, 2026") when the
    store recorded one, else the date part of its ``at``, exactly as before."""
    on = rule.get("stated_on")
    return on.strip() if isinstance(on, str) and on.strip() else str(rule.get("at") or "")[:10]


def scoped_ids(data: Path) -> list[str]:
    """The ids of frozen rules whose set types bind this task's kind."""
    rec = record(data) or {}
    kind = rec.get("kind")
    return [str(r.get("rule_id")) for r in rec.get("rules") or [] if r.get("set_types") and kind in SET_KINDS]


def covering(rules: list[dict[str, Any]], kind: Any, set_type: str | None) -> list[dict[str, Any]]:
    """``rules`` that bind a document of ``kind`` for ``set_type``, in order."""
    return [r for r in rules if covers(r, kind, set_type)]


def rules_for(data: Path, set_type: str | None) -> list[dict[str, Any]]:
    """The frozen rules that bind one document of the task: its set type's."""
    rec = record(data) or {}
    return covering(list(rec.get("rules") or []), rec.get("kind"), set_type)


def attach(drafter: Any, data: Path, set_type: str | None = None) -> Any:
    """``drafter`` with the task's frozen rules for ``set_type`` set on it: every
    drafter a kind of work builds, one per document (a unit's own set type)."""
    drafter.wording = block_for(data, set_type)
    return drafter


def block_for(data: Path, set_type: str | None = None) -> str:
    """The block compose and repair append, or ``""`` when nothing applies."""
    return wording_rules_store.block(rules_for(data, set_type))


def hold_reason(exc: StoreUnusable) -> str:
    """The held verdict's reason: SMD's, never the firm's (ids and causes only)."""
    return f"rule_store_unusable: the firm's installed wording rules cannot be trusted ({exc}); nothing was spent"


def alert_unusable(d: Any, task_id: str) -> None:
    """Before the child runs, switched on: an untrustworthy store goes on SMD's desk."""
    if not switched_on():
        return
    store = wording_rules_store.read(_spec_dir())
    if store.status == wording_rules_store.UNUSABLE:
        from .proof import watch

        watch.alert(d, task_id, UNUSABLE_CODE, store.reason)


__all__ = [
    "DEFAULT_DIR",
    "DEMAND_KIND",
    "ENV_DIR",
    "FILE",
    "SET_KINDS",
    "SWITCH",
    "UNUSABLE_CODE",
    "StoreUnusable",
    "alert_unusable",
    "attach",
    "block_for",
    "covering",
    "covers",
    "fold",
    "freeze",
    "refresh",
    "frozen",
    "record",
    "rules_for",
    "scoped_ids",
    "stated",
    "demand_kind",
    "freeze_or_hold",
    "refreeze",
    "hold_reason",
    "switched_on",
]
