"""The one sentence a person gets about a standing rule they gave or took back, and whether they have had it.

The broker composes the sentence, from the person's own words and the rule's own reach, when it records or removes
the rule (``rule_record_stated``, ``rule_undo``), and keeps it here against the email that asked. It goes out once:

* on the Operator's own reply to that email. The reply's checks hold it to the sentence, and
  :func:`answered` marks it said once the reply has gone;
* else, where the firm's workspace has the email, on the workspace's one reply:
  ``handover_return.deliver`` adds it (:func:`add`) in the transaction that records the reply, so it is added once
  and a send tried again carries the same words.

TO WHOEVER SAID IT. The workspace's one reply goes to the person whose request it answers, so it carries only their own
sentences. Another person's on the same row is SMD's one item, as is one the store could not vouch for.

WHAT IS TRUE IS READ WHEN IT IS SAID. "From now on" is added only while the installed store holds the rule, and "no
longer applies" only once the store does not and holds no other rule in the same words for the same documents.

Client text: the sentence holds the person's own words. A row is kept :data:`KEEP_S`, so a rule taken back twice gets
the same answer both times, then deleted at the next write (``.claude/rules/removal-layers.md``).
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from typing import Any

from . import task_intake, rule_store_read, smd_owed
from .rule_record_words import fold

try:
    from shared import wording_rules_store
except ImportError:  # the runner's copy of the same file (this repo's tests; byte-identical, pinned by a test)
    from tasks import wording_rules_store  # type: ignore[no-redef]

logger = logging.getLogger(__name__)

#: What a sentence says: the rule applies, it is gone, or it is someone else's and stays.
SET, UNDONE, LEFT = "set", "undone", "left"
KEEP_S = 7 * 24 * 60 * 60
#: The longest quotation in a sentence (the reply's checks take a sentence of at most 1,024 characters).
WORDS_MAX = 600
CORRECT_ME = "If that's not what you want, just tell me."
_TABLE = """CREATE TABLE IF NOT EXISTS rule_said (
  request_ref TEXT NOT NULL, graph_id TEXT NOT NULL, sender TEXT NOT NULL, rule_id TEXT NOT NULL, what TEXT NOT NULL,
  words TEXT NOT NULL, reach_json TEXT NOT NULL, sentence TEXT NOT NULL, at REAL NOT NULL, said_at REAL,
  PRIMARY KEY (request_ref, rule_id, what))"""


def quoted(text: str) -> str:
    """The person's words as a sentence quotes them: on one line, no closing full stop, cut at a word when long."""
    words = " ".join(str(text).split()).replace('"', "'")
    if len(words) > WORDS_MAX:
        return words[:WORDS_MAX].rsplit(" ", 1)[0] + " ..."
    return words[:-1] if words.endswith(".") and not words.endswith("..") else words


def _every(kinds: list[str]) -> str:
    if set(kinds) >= set(wording_rules_store.KINDS):
        return "every document"
    said = [f"every {wording_rules_store.kind_words(k)[0]}" for k in wording_rules_store.in_order(kinds)]
    return said[0] if len(said) == 1 else ", ".join(said[:-1]) + " and " + said[-1]


def documents(kinds: list[str]) -> set[str]:
    """``kinds`` as two rules are weighed: every kind is every document, so also the ones a rule names itself."""
    every = set(kinds) >= set(wording_rules_store.KINDS)
    return {*kinds, wording_rules_store.NAMED_IN_RULE} if every else set(kinds)


def set_sentence(text: str, subject: dict[str, Any], me: str | None = None) -> str:
    """The rule as it was recorded: the Operator's emails, or whose documents, which kinds, written to whom,
    and their own words, which alone say the kind when the rule names it itself. ``me``: the roster's name for the
    person the sentence is said to."""
    kinds, attorney = list(subject.get("doc_kinds") or []), subject.get("attorney")
    to = f" written to {wording_rules_store.READER_WORDS[subject['reader']]}" if subject.get("reader") else ""
    named = kinds == [wording_rules_store.NAMED_IN_RULE]
    if kinds == [wording_rules_store.OPERATOR_EMAILS]:
        whose = "in my emails to everyone here"
    elif attorney:
        whole = named or set(kinds) >= set(wording_rules_store.KINDS)
        what = "documents" if whole else wording_rules_store.kinds_said(kinds)
        whose = f"for {'your' if attorney == me else attorney + chr(39) + 's'} {what}{to}"
    elif named:
        whose = f"for documents{to}, for everyone here" if to else "for everyone here"
    else:
        whose = f"for {_every(kinds)}{to}, for everyone here"
    return f'Got it. From now on, {whose}: "{quoted(text)}". {CORRECT_ME}'


def of_emails(rule: dict[str, Any]) -> bool:
    """Whether a rule is for the Operator's own emails, so for no document."""
    return wording_rules_store.OPERATOR_EMAILS in (rule.get("doc_kinds") or ())


def _which(rule: dict[str, Any]) -> str:
    """Which of two rules in the same words is meant: the one for emails always says so, and one for documents does
    while those words are also a rule for emails."""
    if of_emails(rule):
        return " in my emails to everyone here"
    return " for documents" if in_force(rule["text"], {"doc_kinds": [wording_rules_store.OPERATOR_EMAILS]}) else ""


def undone_sentence(rule: dict[str, Any]) -> str:
    return f'Done. "{quoted(rule["text"])}" no longer applies{_which(rule)}.'


def someone_elses(rule: dict[str, Any]) -> str:
    return f'"{quoted(rule["text"])}"{_which(rule)} was set by someone else here, so I\'ve left it in place.'


def reach(rule: dict[str, Any]) -> dict[str, Any]:
    """Whose documents a rule covers, which kinds and written to whom, as two rules are compared."""
    return {
        "doc_kinds": sorted(rule.get("doc_kinds") or []),
        "set_types": sorted(rule.get("set_types") or []),
        "attorney": fold(str(rule.get("attorney") or "")),
        "reader": str(rule.get("reader") or ""),
    }


def _rules() -> list[dict[str, Any]]:
    rules, _why = rule_store_read.wording_rules(rule_store_read.spec_dir())
    return [r for r in rules or [] if isinstance(r, dict)]


def _when(rule: dict[str, Any]) -> str:
    return str(rule.get("at") or "")


def _same(text: str, subject: dict[str, Any], *, either: bool) -> list[dict[str, Any]]:
    """The installed rules in these words, for the same person or everyone and the same reader, for the same kinds.
    One whose own words name its documents is the same rule whatever kinds are declared beside it; ``either``: so
    is one of listed kinds when ``subject`` is by its words. One for the Operator's emails is never one for documents."""
    named, want = wording_rules_store.NAMED_IN_RULE, reach(subject)

    def same(rule: dict[str, Any]) -> bool:
        have = reach(rule)
        if of_emails(have) != of_emails(want):
            return False
        by_words = named in have["doc_kinds"] or (either and named in want["doc_kinds"])
        return have == (want | {"doc_kinds": have["doc_kinds"]} if by_words else want)

    return [r for r in _rules() if fold(str(r.get("text") or "")) == fold(text) and same(r)]


def installed(text: str, subject: dict[str, Any]) -> dict[str, Any] | None:
    """The installed rule that already says this, whoever stated it, the one stated last; None if none."""
    return max(_same(text, subject, either=False), key=_when, default=None)


def in_force(text: str, subject: dict[str, Any]) -> bool:
    """Whether an installed rule still says this, whoever stated it."""
    return bool(_same(text, subject, either=True))


def overtaken(rule: dict[str, Any]) -> bool:
    """Whether another installed rule for some of the same documents was stated after ``rule``: where two disagree the
    one stated later wins (``document_deliverables/support/firm_rules.HEAD``). One person's own and everyone's are never
    weighed by time."""
    mine = reach(rule)

    def meets(other: dict[str, Any]) -> bool:
        return (
            other["attorney"] == mine["attorney"]
            and bool(documents(other["doc_kinds"]) & documents(mine["doc_kinds"]))
            and (not other["reader"] or not mine["reader"] or other["reader"] == mine["reader"])
        )

    return any(_when(r) > _when(rule) and meets(reach(r)) for r in _rules())


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute(_TABLE)
    return conn


def note(db_path: str, email: dict[str, str], sender: str, rule: dict[str, Any], what: str, sentence: str) -> str:
    """Keep ``sentence`` about ``rule`` (its ``id``, ``text`` and reach) for ``email``'s one reply. The same rule and
    outcome asked again keeps the first row, and its sentence is the one returned."""
    now = time.time()
    conn = _connect(db_path)
    try:
        with conn:
            conn.execute("DELETE FROM rule_said WHERE at < ?", (now - KEEP_S,))
            conn.execute(
                "INSERT OR IGNORE INTO rule_said "
                "(request_ref, graph_id, sender, rule_id, what, words, reach_json, sentence, at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (email["internet_message_id"], email["graph_message_id"], sender, rule["id"], what, rule["text"],
                 json.dumps(reach(rule)), sentence, now),
            )  # fmt: skip
        kept = conn.execute(
            "SELECT sentence FROM rule_said WHERE request_ref = ? AND rule_id = ? AND what = ?",
            (email["internet_message_id"], rule["id"], what),
        ).fetchone()
        return str(kept["sentence"])
    finally:
        conn.close()


def undone(db_path: str, sender: str = "") -> list[dict[str, Any]]:
    """The rules taken back in the last :data:`KEEP_S`, newest first; ``sender``'s own askings when named."""
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            "SELECT * FROM rule_said WHERE what = ? AND at >= ? AND (? = '' OR sender = ?) ORDER BY at DESC",
            (UNDONE, time.time() - KEEP_S, sender, sender),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def stated_in(db_path: str, sender: str, graph_ids: list[str]) -> list[dict[str, Any]]:
    """The rules ``sender`` stated in these emails, newest first, each with whether it was taken back (``gone``)."""
    conn = _connect(db_path)
    try:
        marks = ",".join("?" * len(graph_ids))
        rows = conn.execute(
            "SELECT s.*, EXISTS (SELECT 1 FROM rule_said u WHERE u.rule_id = s.rule_id AND u.what = ?) AS gone "  # noqa: S608 - marks is one "?" per id; every value is bound
            f"FROM rule_said s WHERE s.what = ? AND s.sender = ? AND s.graph_id IN ({marks}) ORDER BY s.at DESC",
            (UNDONE, SET, sender, *graph_ids),
        ).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def _refs(row: Any) -> list[str]:
    """Every email the hand-over ``row`` answers: its request, and each one added to it."""
    also = task_intake._json(row["envelope_json"]).get(task_intake.ALSO)
    more = [str(a.get("request_ref") or "") for a in also if isinstance(a, dict)] if isinstance(also, list) else []
    return [str(row["request_ref"] or ""), *more]


def _unsaid(conn: sqlite3.Connection, refs: list[str]) -> list[Any]:
    marks = ",".join("?" * len(refs))
    query = f"SELECT rowid, * FROM rule_said WHERE said_at IS NULL AND request_ref IN ({marks}) ORDER BY at"  # noqa: S608 - marks is one "?" per id; every value is bound
    return conn.execute(query, refs).fetchall()


def goes_to(db_path: str, ops: Any, row: Any) -> str:
    """The person ``row``'s one reply goes to, when a sentence waits on it, or ''. A sentence kept for the request
    email itself names them; else the mailbox does, read as the reply reads it. Never raises."""
    if row is None:
        return ""
    from .reply_binding import request_email  # reply_binding imports handover_return: read at call time

    ref = str(row["request_ref"] or "")
    try:
        conn = _connect(db_path)
        try:
            known = conn.execute("SELECT sender FROM rule_said WHERE request_ref = ?", (ref,)).fetchone()
            if known is not None or not _unsaid(conn, _refs(row)):
                return str(known["sender"]) if known is not None else ""
        finally:
            conn.close()
        return str((request_email(ops, ref) or {}).get("sender") or "")
    except Exception:  # noqa: BLE001 - who it goes to cannot be read: SMD hears of the sentence instead
        logger.warning("rule_said: the reply's reader could not be read", exc_info=True)
        return ""


def _true_now(r: Any, store: rule_store_read.Store) -> bool | None:
    """Whether the sentence is true now; None when the store cannot be read."""
    if r["what"] == LEFT:
        return True
    state = store.presence(r["rule_id"])
    if state == rule_store_read.UNUSABLE:
        return None
    if r["what"] == SET:
        return state == rule_store_read.PRESENT
    return state == rule_store_read.ABSENT and not in_force(r["words"], json.loads(r["reach_json"]))


def add(conn: sqlite3.Connection, row: Any, text: str, to: str) -> str:
    """The unsaid sentences of ``to``, the person ``row``'s one reply goes to, that are true now, as paragraphs for it,
    each marked said in the caller's own transaction. One the reply's ``text`` already carries is not added again. One
    that cannot go on it is marked too, and SMD gets one item for them all."""
    conn.execute(_TABLE)
    found = _unsaid(conn, _refs(row))
    if not found:
        return ""
    store, have = rule_store_read.read_store(), fold(text)
    out: list[str] = []
    owed: list[str] = []
    for r in found:
        true = _true_now(r, store)
        if true is False:
            continue
        conn.execute("UPDATE rule_said SET said_at = ? WHERE rowid = ?", (time.time(), r["rowid"]))
        if r["sender"] != to:
            owed.append(f"rule {r['rule_id']} ({r['what']}): {r['sender']} said it, and the reply went to someone else")
        elif true is None:
            owed.append(f"rule {r['rule_id']} ({r['what']}): the rule store could not be read when the reply went")
        elif fold(r["sentence"]) not in have and r["sentence"] not in out:
            out.append(r["sentence"])
    if owed:
        _owe(conn, row, owed)
    return "\n\n".join(out)


def _owe(conn: sqlite3.Connection, row: Any, owed: list[str]) -> None:
    detail = "; ".join(["a sentence about a standing rule was not said", *owed, "check the rule, send them nothing"])
    conn.execute(
        "INSERT INTO smd_owed (id, created_at, kind, request_ref, matter_number, detail) VALUES (?,?,?,?,?,?)",
        (smd_owed._ulid(), smd_owed._iso_utc(), smd_owed.KIND_RULE_UNRECORDED, row["request_ref"],
         row["matter_number"], detail[: smd_owed.DETAIL_MAX]),
    )  # fmt: skip


def answered(db_path: str | None, graph_id: str, body: str) -> None:
    """The Operator's own reply to the email went out: each sentence it carried is said. Never raises: the reply is
    already out, and an unmarked sentence is only said again."""
    if not (db_path and graph_id):
        return
    try:
        conn = _connect(db_path)
        try:
            with conn:
                rows = conn.execute(
                    "SELECT rowid, sentence FROM rule_said WHERE graph_id = ? AND said_at IS NULL", (graph_id,)
                ).fetchall()
                for r in rows:
                    if fold(r["sentence"]) in fold(body):
                        conn.execute("UPDATE rule_said SET said_at = ? WHERE rowid = ?", (time.time(), r["rowid"]))
        finally:
            conn.close()
    except sqlite3.Error:
        logger.warning("rule_said: a reply's sentence was not marked said", exc_info=True)


#: What stands in the seat's note where a sentence was: the workspace's reply gets it from code.
IN_NOTE = (
    "(They said how later documents are to be done. Code adds one sentence about that to your reply: leave it out.)"
)


def out_of_note(db_path: str | None, request_ref: str, text: str) -> str:
    """The seat's closing text for the workspace, each sentence code will add itself replaced by :data:`IN_NOTE`.
    Never raises: a note that cannot be checked is kept as it is."""
    if not (db_path and text):
        return text
    try:
        conn = _connect(db_path)
        try:
            for r in _unsaid(conn, [request_ref]):
                text = text.replace(r["sentence"], IN_NOTE)
        finally:
            conn.close()
    except sqlite3.Error:
        logger.warning("rule_said: a seat note was not checked", exc_info=True)
    return text


__all__ = [
    "IN_NOTE",
    "KEEP_S",
    "LEFT",
    "SET",
    "UNDONE",
    "add",
    "answered",
    "goes_to",
    "in_force",
    "installed",
    "note",
    "of_emails",
    "out_of_note",
    "overtaken",
    "quoted",
    "reach",
    "set_sentence",
    "someone_elses",
    "stated_in",
    "undone",
    "undone_sentence",
]
