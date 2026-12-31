"""What somebody at the firm said, or changed in our work, held until a second reading says what it is.

    rule_held   agent only: what waits for the second reading, for the Operator's sweeper.

One row of ``pending_rules`` each, ``kind`` :data:`KIND`: the rule in one line, the person's own words for it, what it
covers, whose it is and where it came from. The row IS the rule: once read as right it is committed under its own id
(:func:`becomes`), so what was held, what is installed and what a person takes back have one name.

HELD OR CANDIDATE. A held row waits for a reading, :data:`HELD_S` at most; a STATED rule never read is SMD's one item, a
lesson never read is dropped. A
CANDIDATE was read and is not yet certain: a change to a document with nobody saying why, or a lesson the person's words
do not plainly say. It is shown to nobody and never leaves this table until a second instance bears it out
(``rule_kept``); one never borne out ends after :data:`CANDIDATE_S`, with no item.

ONCE PER EMAIL AND WORDS. ``key`` names the email and the words of it a row rests on, so a request finished twice holds
one row. It outlives the words, which are blanked when the row ends: a rule taken back is not learned again from the
email that gave it (:func:`forget`).

Client text: the rule, the person's words and what else they wrote in that email. Removal: ``preference_purge``;
``.claude/rules/removal-layers.md``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
import time
from typing import Any

from .establishment_constants import PROPOSAL_ID_HEX_BYTES, RULE_TTL_SECONDS
from .establishment_validation import _hash_text
from .rule_reach import LEARNED
from .rule_record_words import fold

logger = logging.getLogger(__name__)

KIND = "rule_held"
SCOPE = "firm_adjust"
HELD_S = RULE_TTL_SECONDS
CANDIDATE_S = 90 * 86_400
#: How long a row whose writing failed waits before it is offered again: each offer costs a reading.
AGAIN_S = 60 * 60
#: How an ended row's words were left: turned down, or kept and then taken back.
DECLINED, UNDONE = "declined", "undone"
#: An installed item that left to make room for a rule a person stated; a held row nobody read in time.
ROOM, EXPIRED = "room", "expired"
#: How long the caller a row was handed to has it to itself. The seat runs two sweepers.
CLAIM_S = 10 * 60
_BY_KEY = "SELECT * FROM pending_rules WHERE scope=? AND json_extract(payload_json, '$.key')=? ORDER BY created_at"
_ALL_OPEN = (
    "SELECT * FROM pending_rules WHERE kind=? AND consumed_at IS NULL AND declined_at IS NULL AND lapsed_at IS NULL "
    "ORDER BY created_at"
)


def key_of(source: str, words: list[str], emails: bool) -> str:
    """The email (or changed file) and the words of it a row rests on, as one name without either. A sentence may be
    a rule for documents and another for the Operator's own emails."""
    said = " ".join(fold(w) for w in words).rstrip(" .,;:!")  # quoted with its full stop or without
    parts = [str(source).strip().casefold(), said, "emails" if emails else "documents"]
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:32]


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _all(pending: Any, query: str, args: tuple[Any, ...]) -> list[dict[str, Any]]:
    conn = pending._connect()
    try:
        rows = conn.execute(query, args).fetchall()
    finally:
        conn.close()
    return [pending._hydrate(r) for r in rows]


def find(pending: Any, key: str) -> dict[str, Any] | None:
    """The newest row that rests on these words, in any state."""
    found = _all(pending, _BY_KEY, (SCOPE, key))
    return found[-1] if found else None


def with_words(pending: Any) -> list[dict[str, Any]]:
    """Every row here that still holds somebody's words: open, or ended as SMD's item. What a purge looks through."""
    return _all(pending, "SELECT * FROM pending_rules WHERE kind=? AND text != '' ORDER BY created_at", (KIND,))


def open_rows(pending: Any) -> list[dict[str, Any]]:
    """Every held row and candidate, oldest first."""
    return _all(pending, _ALL_OPEN, (KIND,))


def is_candidate(row: dict[str, Any]) -> bool:
    return bool((row["payload"] or {}).get("candidate"))


def is_open(row: dict[str, Any]) -> bool:
    ends = ("consumed_at", "declined_at", "lapsed_at")
    return row["kind"] == KIND and all(row[k] is None for k in ends)


def put(pending: Any, item: dict[str, Any], named: str = "") -> dict[str, Any]:
    """Hold ``item`` (``{sender, rule, subject, payload}``); in place of row ``named``'s words when given."""
    rule_id = named
    now, rule = time.time(), str(item["rule"])
    while not rule_id or not named and pending.get(rule_id) is not None:  # never another row's id
        rule_id = secrets.token_hex(PROPOSAL_ID_HEX_BYTES)
    conn = pending._connect()
    try:
        with conn:
            conn.execute(
                "INSERT INTO pending_rules (proposal_id, scope, subject_json, text, text_sha256, instructed_by, "
                "for_admin, created_at, expires_at, kind, payload_json) VALUES (?,?,?,?,?,?,0,?,?,?,?) "
                "ON CONFLICT(proposal_id) DO UPDATE SET subject_json=excluded.subject_json, text=excluded.text, "
                "text_sha256=excluded.text_sha256, instructed_by=excluded.instructed_by, expires_at=excluded.expires_at, "
                "kind=excluded.kind, payload_json=excluded.payload_json, declined_at=NULL, declined_by=NULL, "
                "lapsed_at=NULL, lapse_notified_at=NULL",
                (rule_id, SCOPE, _json(item["subject"]), rule, _hash_text(rule), item["sender"], now, now + HELD_S,
                 KIND, _json(item["payload"])),
            )  # fmt: skip
    finally:
        conn.close()
    return pending.get(rule_id)


def change(pending: Any, row: dict[str, Any], expires_at: float | None = None, **payload: Any) -> dict[str, Any]:
    """The row with these fields of its payload set."""
    conn = pending._connect()
    try:
        with conn:
            conn.execute(
                "UPDATE pending_rules SET payload_json=?, expires_at=? WHERE proposal_id=?",
                (_json({**row["payload"], **payload}), expires_at or row["expires_at"], row["proposal_id"]),
            )
    finally:
        conn.close()
    return pending.get(row["proposal_id"])


def to_candidate(pending: Any, row: dict[str, Any]) -> None:
    change(pending, row, row["created_at"] + CANDIDATE_S, candidate=True)


def becomes(pending: Any, rule_id: str, subject: dict[str, Any], text: str) -> dict[str, Any]:
    """The row as a rule about to be committed. :func:`back` when the commit does not happen."""
    conn = pending._connect()
    try:
        with conn:
            conn.execute(
                "UPDATE pending_rules SET kind='rule', subject_json=?, text=?, text_sha256=?, expires_at=? "
                "WHERE proposal_id=? AND kind=? AND consumed_at IS NULL AND declined_at IS NULL AND lapsed_at IS NULL",
                (_json(subject), text, _hash_text(text), time.time() + HELD_S, rule_id, KIND),
            )
    finally:
        conn.close()
    return pending.get(rule_id)


def back(pending: Any, rule_id: str) -> None:
    """A row whose commit failed is held again, and offered again once :data:`AGAIN_S` has passed."""
    conn = pending._connect()
    try:
        with conn:
            conn.execute(
                "UPDATE pending_rules SET kind=?, payload_json=json_set(payload_json, '$.again_at', ?) "
                "WHERE proposal_id=? AND consumed_at IS NULL AND kind IN ('rule', ?)",
                (KIND, time.time() + AGAIN_S, rule_id, KIND),
            )
    finally:
        conn.close()


def committed(pending: Any, rule_id: str) -> None:
    """Of a committed row only the rule itself stays: the person's other words go."""
    row = pending.get(rule_id)
    if row and row["payload"]:
        conn = pending._connect()
        try:
            with conn:
                left = {k: row["payload"][k] for k in ("key", "how") if k in row["payload"]}
                conn.execute("UPDATE pending_rules SET payload_json=? WHERE proposal_id=?", (_json(left), rule_id))
        finally:
            conn.close()


def end(
    pending: Any, row: dict[str, Any], by: str, *, keep_words: bool = False, now: float | None = None, **left: Any
) -> None:
    """End a row that is not committed; nobody is written to about one. ``keep_words``: SMD's item names the row, so its words stay for SMD."""
    now, rule_id = time.time() if now is None else now, row["proposal_id"]
    payload = {**(row["payload"] if keep_words else {"key": row["payload"].get("key", "")}), **left}
    conn = pending._connect()
    try:
        with conn:
            conn.execute(
                "UPDATE pending_rules SET declined_at=?, declined_by=?, lapse_notified_at=?, payload_json=?, "
                "text=CASE WHEN ? THEN text ELSE '' END WHERE proposal_id=? AND consumed_at IS NULL",
                (now, by, now, _json(payload), keep_words, rule_id),
            )
    finally:
        conn.close()


def forget(conn: Any, ids: list[str], by: str) -> None:
    """Delete the rows of rules now gone from the store. What stays of each, for the week an ended row is kept, is the
    ``key`` of the words it came from, so the same email read again does not bring it back."""
    now = time.time()
    for rule_id in ids:
        found = conn.execute(
            "SELECT json_extract(payload_json, '$.key') FROM pending_rules WHERE proposal_id=?", (rule_id,)
        ).fetchone()
        conn.execute("DELETE FROM pending_rules WHERE proposal_id=?", (rule_id,))
        if found and found[0]:
            conn.execute(
                "INSERT INTO pending_rules (proposal_id, scope, subject_json, text, text_sha256, instructed_by, for_admin, "
                "created_at, expires_at, kind, payload_json, declined_at, declined_by, lapse_notified_at) "
                "VALUES (?,?,'{}','','','',0,?,?,?,?,?,?,?)",
                (secrets.token_hex(PROPOSAL_ID_HEX_BYTES), SCOPE, now, now, KIND,
                 _json({"key": found[0], "ended": UNDONE}), now, by, now),
            )  # fmt: skip


def sweep(pending: Any, append: Any, now: float) -> None:
    """End what nobody will read: a stated rule past its week is SMD's one item; a lesson, held or a candidate, is
    dropped."""
    from . import waiting_rules  # at call time: it reaches this store through smd_owed

    over = [r for r in open_rows(pending) if r["expires_at"] < now]
    stated = {r["proposal_id"]: r for r in over if (r["payload"] or {}).get("how") != LEARNED}
    keep = waiting_rules.hand_over(pending._db_path, append, [*stated.values()], "never read a second time")
    for row in over:
        if row["proposal_id"] not in keep:
            end(pending, row, "sweep", keep_words=row["proposal_id"] in stated, now=now, ended=EXPIRED)


def _theirs(payload: dict[str, Any], caller: int, now: float) -> bool:
    return payload.get("caller") in (None, caller) or float(payload.get("claimed_until") or 0) <= now


def claim(pending: Any, caller: int) -> list[dict[str, Any]]:
    """The held rows for this caller (its process) to read now, each its own for :data:`CLAIM_S`: another caller is not
    shown them, so no row is read twice. Taken under the write lock."""
    now, out = time.time(), []
    conn = pending._connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        for r in map(pending._hydrate, conn.execute(_ALL_OPEN, (KIND,)).fetchall()):
            p = r["payload"]
            due = r["expires_at"] >= now and float(p.get("again_at") or 0) <= now
            if is_candidate(r) or not due or not _theirs(p, caller, now):
                continue
            r["payload"] = {**p, "caller": caller, "claimed_until": now + CLAIM_S}
            sql = "UPDATE pending_rules SET payload_json=? WHERE proposal_id=?"
            conn.execute(sql, (_json(r["payload"]), r["proposal_id"]))
            out.append(r)
        conn.commit()
    finally:
        conn.close()
    return out


def is_theirs(row: dict[str, Any], caller: int) -> bool:
    """Whether ``caller`` may answer for the row: nobody else has it now."""
    return _theirs(row["payload"], caller, time.time())


def ended_for_room(pending: Any, run_id: str, ids: Any, now: float) -> None:
    """The root intake ended these learned items to make room for the rule run ``run_id`` installed: stamp their rows
    with the rule, when and why, so none is taken for a rule still in force."""
    if not isinstance(ids, list) or not ids:
        return
    conn = pending._connect()
    try:
        with conn:
            conn.executemany(
                "UPDATE pending_rules SET replaced_at=?, payload_json=json_set(COALESCE(payload_json, '{}'), '$.ended', ?), "
                "replaced_by=(SELECT proposal_id FROM pending_rules WHERE consumed_run_id=?) "
                "WHERE proposal_id=? AND consumed_at IS NOT NULL AND replaced_by IS NULL",
                [(now, ROOM, run_id, str(i)) for i in ids],
            )
    finally:
        conn.close()


__all__ = [
    "AGAIN_S",
    "CANDIDATE_S",
    "CLAIM_S",
    "DECLINED",
    "EXPIRED",
    "HELD_S",
    "KIND",
    "ROOM",
    "UNDONE",
    "back",
    "becomes",
    "change",
    "claim",
    "committed",
    "end",
    "ended_for_room",
    "find",
    "forget",
    "is_candidate",
    "is_open",
    "is_theirs",
    "key_of",
    "open_rows",
    "put",
    "sweep",
    "to_candidate",
    "with_words",
]
