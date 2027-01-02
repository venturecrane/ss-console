"""What a rule SMD records takes the place of (2026-12-02).

A firm restates a rule more narrowly ("for the form interrogatories only: ...")
or gives a bare pointing rule the words before it that it points at. Recorded as a second
rule, the wider (or bare) one would keep applying beside it. So the rule record step
names the rules the new one REPLACES, carries them on the adjustment
(``replaces``), and the root intake re-checks each before dropping it: the same
person stated it, under the same property, in the same words (or the new rule's
own sentence, without the one it refers to). The broker's word alone deletes
nothing.

AUTOMATIC, ONLY WHEN NARROWER. A committed rule of the same person, class and
property is replaced by itself only when its words fold to the new rule's and
its reach differs in ``set_types`` alone, the new set narrower (the old had none,
or a strict superset); or when its words are the new rule's own sentence and the
new rule gives what it refers to, under the same reach or a narrower set. One
still waiting on its install refuses the record (it would install after its
replacement); one whose install failed is not in the store and is left alone.
Anything else is replaced only when SMD names it (``replaces``), and then only a
rule the store carries under this property, stated by the same person in the
same words when the broker still holds its row. What was learned about an
attorney's own documents is also that attorney's to replace, whoever taught it.

A replaced row is stamped (``replaced_by``, ``replaced_at``) so the duplicate
check never finds it again, but only once the new rule is seen installed
(``rule_owed_close.on_installed``); until then the new row only notes the ids
(``replaces``), so a root rejection leaves the old rule standing and found. Ids and reaches only; never a rule's words.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any

from core.knowledge_base import rule_store_read
from workspace_broker.establishment_validation import EstablishmentValidationError, _require_proposal_id
from core.knowledge_base.rule_reach import LEARNED, canon_subject
from core.knowledge_base.rule_reach_said import owner
from core.knowledge_base.rule_record_words import RecordRefused, fold

#: The most rules one record names as replaced.
MAX_REPLACES = 10


def replace_ids(raw: Any) -> list[str]:
    """The ids SMD names as replaced, validated; none when absent."""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_REPLACES or len(set(raw)) != len(raw):
        raise EstablishmentValidationError(f"replaces must be a list of up to {MAX_REPLACES} distinct rule ids")
    return [_require_proposal_id(r) for r in raw]


def _key(subject: dict[str, Any]) -> str:
    return f"{subject.get('output_class')}.{subject.get('property')}"


def _same_words(old_text: str, p: dict[str, Any]) -> bool:
    """The old rule's words are the new rule's, or its own sentence alone."""
    old = fold(old_text)
    return old == fold(p["text"]) or bool(p["refers_to"]) and old == fold(p["own_part"])


def _reach_but_sets(subject: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in canon_subject(subject).items() if k != "set_types"}


def restates(row: dict[str, Any], p: dict[str, Any]) -> bool:
    """Whether the new rule replaces this committed one by itself."""
    old, new = row["subject"], p["subject"]
    if not _same_words(row["text"], p) or _reach_but_sets(old) != _reach_but_sets(new):
        return False
    old_sets, new_sets = old.get("set_types"), new.get("set_types")
    if new_sets and (not old_sets or set(old_sets) > set(new_sets)):
        return True
    bare = bool(p["refers_to"]) and fold(row["text"]) == fold(p["own_part"])
    return bare and sorted(old_sets or ()) == sorted(new_sets or ())


def _committed(pending: Any, sender: str, scope: str) -> list[dict[str, Any]]:
    """This person's committed rules still standing, newest first."""
    conn = pending._connect()
    try:
        rows = conn.execute(
            "SELECT * FROM pending_rules WHERE instructed_by = ? AND scope = ? AND kind = 'rule' "
            "AND consumed_at IS NOT NULL AND declined_at IS NULL AND replaced_by IS NULL "
            "ORDER BY consumed_at DESC",
            (sender, scope),
        ).fetchall()
    finally:
        conn.close()
    return [pending._hydrate(r) for r in rows]


def _automatic(pending: Any, p: dict[str, Any], scope: str, state_of: Callable[[dict[str, Any]], str]) -> list:
    out = []
    for row in _committed(pending, p["sender"], scope):
        if _key(row["subject"]) != _key(p["subject"]) or not restates(row, p):
            continue
        state = state_of(row)
        if state == "pending":
            raise RecordRefused(
                f"rule {row['proposal_id']}, which this one replaces, was committed on run "
                f"{row.get('consumed_run_id')} and is not yet installed; probe it before recording again. "
                "Nothing was recorded"
            )
        if state == "installed":
            out.append({"proposal_id": row["proposal_id"], "subject": row["subject"]})
    return out


def _theirs(row: dict[str, Any], p: dict[str, Any]) -> bool:
    """Whether the old rule is one recorded as stated, or a lesson about their own documents."""
    lesson = (row["payload"] or {}).get("how") == LEARNED and p.get("own_name")
    return row["instructed_by"] == p["sender"] or bool(
        lesson and owner(row["subject"]) == owner({"attorney": p["own_name"]})
    )


def _named(pending: Any, p: dict[str, Any], rule_id: str, store: rule_store_read.Store) -> dict[str, Any]:
    key = _key(p["subject"])
    if rule_id not in (store.props.get(key) or frozenset()):
        raise RecordRefused(
            f"rule {rule_id} is not an installed rule of {key}, so it cannot be replaced; nothing was recorded"
        )
    row = pending.get(rule_id)
    # One read a second time (``held``) says in its own words what the old one is to be from now on.
    same = bool(p.get("held")) or row is None or _same_words(row["text"], p)
    if row is not None and (not _theirs(row, p) or not same):
        raise RecordRefused(
            f"rule {rule_id} was stated by someone else or in other words; a rule replaces only the same "
            "person's same sentence. Nothing was recorded"
        )
    return {"proposal_id": rule_id, "subject": row["subject"] if row else None}


def replacing(
    pending: Any, p: dict[str, Any], scope: str, state_of: Callable[[dict[str, Any]], str]
) -> list[dict[str, Any]]:
    """``[{proposal_id, subject}]`` the record replaces: the automatic ones, then
    the ones SMD named (``p["replaces"]``). Raises :class:`RecordRefused`."""
    out = _automatic(pending, p, scope, state_of)
    found = {r["proposal_id"] for r in out}
    named = [r for r in p["replaces"] if r not in found]
    if named:
        store = rule_store_read.read_store()
        out += [_named(pending, p, rule_id, store) for rule_id in named]
    return out


def note_replaces(pending: Any, proposal_id: str, proposal_ids: list[str]) -> None:
    """Keep on the new rule's row the ids it will replace once it installs."""
    if not proposal_ids:
        return
    conn = pending._connect()
    try:
        with conn:
            conn.execute(
                "UPDATE pending_rules SET replaces=? WHERE proposal_id=?", (json.dumps(proposal_ids), proposal_id)
            )
    finally:
        conn.close()


def on_installed(pending: Any, proposal_id: str) -> int:
    """The rule ``proposal_id`` was seen installed: stamp the committed rows it
    replaces. A row keeps its first stamp; a rule never installed stamps none."""
    conn = pending._connect()
    try:
        row = conn.execute("SELECT replaces FROM pending_rules WHERE proposal_id=?", (proposal_id,)).fetchone()
        ids = json.loads(row[0]) if row and row[0] else []
        with conn:
            cursor = conn.executemany(
                "UPDATE pending_rules SET replaced_by=?, replaced_at=? "
                "WHERE proposal_id=? AND consumed_at IS NOT NULL AND replaced_by IS NULL",
                [(proposal_id, time.time(), str(pid)) for pid in ids],
            )
        return cursor.rowcount or 0
    finally:
        conn.close()


__all__ = ["MAX_REPLACES", "note_replaces", "on_installed", "replace_ids", "replacing", "restates"]
