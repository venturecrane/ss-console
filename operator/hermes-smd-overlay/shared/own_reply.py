"""What a person said that should last, looked for once their reply has gone, and kept.

Whether it was kept used to depend on the Operator Agent choosing to call a tool while it answered, and a list of
phrases stopped a reply that promised. Here one model call (``shared.reply_reader``'s) reads what the person wrote, the
reply they got and what they already have here, and says what is still to be kept, whether the reply promised it, only
did it once or passed over it. Code checks the reading and acts on it.

* AFTER THE REPLY, NEVER BEFORE IT. :func:`note_sent` marks the email when a reply to one of the client's own people
  has gone; :func:`sweep`, on a thread of its own beside the establishment sweeper's, reads it once that turn is over. Nothing here can
  hold, change or delay a reply, and nothing here writes to the person.
* WHERE EACH GOES. How to work with this person: their own notes (``person_notes.KEEP``). How work is made: the one way
  in for rules (``stated_rules.keep``). Both read it a second time. What the Operator may do, or is to do later, is
  neither a note nor a rule: it is SMD's item, so a promise nobody can keep is seen.
* A READING THAT FAILED is made once more, and then the email is SMD's item. A try that has only STARTED may still be
  running, so its email is left alone for :data:`RETRY_SECONDS` from the start of either one, and each try is one
  pass's (2026-12-31: a second pass filed "could not be read" while the second reading, a good one, was under way).
  One item an email, whatever is in it: what it says is kept on the email's row before it is sent, so sent again after
  a stop it is the same item. One that cannot be written lets the others go first (:data:`OWED_LATER_SECONDS`).
* IT NEVER COSTS A CLIENT THEIR ANSWER. It is paid from learning's own share (``cost_breaker.learning``), and waits when
  that is used. An email that would wait past the week its words are kept is SMD's item instead.

It keeps no store: the email, the reply and these marks are on the email's row in ``shared.request_index``, which is
emptied of words after a week and purged with the person. SMD's item goes into the audit log too, so it gives the
numbers of the person's sentences and never their words.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.gatekeeper import inbound_bodies

from shared import (
    person_notes,
    reply_reader,
    reply_text,
    request_index,
    rule_reading,
    rules_by_hand,
    smd_owed,
    stated_rules,
)
from shared.recipient_classifier import RecipientClass

logger = logging.getLogger(__name__)

PROMPT = Path(__file__).with_name("own_reply_prompt.txt")

#: The marks on the email's row: a reply went, each try's start, and the end.
DUE, TRIES, DONE = "after_reply", ("after_reply_1", "after_reply_2"), "after_reply_done"
#: The mark that holds SMD's item for it, from before it is written.
OWED = "after_reply_owed"
#: The most things acted on for one email, each with its own second reading; the rest are in SMD's item.
ITEMS_MAX = 5
#: How long a started try is given before the next step, and how long a turn may go on after its reply before it is read
#: anyway.
RETRY_SECONDS, TURN_SECONDS = 600.0, 900.0
#: How long an item that could not be written twice waits between tries.
OWED_LATER_SECONDS = 3600.0
#: The age at which an email nothing could be spent on is SMD's: a day before its words are dropped.
UNREAD_MAX_SECONDS = (request_index.TEXT_RETENTION_DAYS - 1) * 86400.0
#: An email's item that could not be written: how often, and when next. In memory: a restart tries once more.
_unwritten: dict[str, tuple[int, float]] = {}

SET, REMOVED = "set", "removed"
HELD = "held"
THIS_PERSON, THEIR_WORK, ACT_OR_LIMIT = "this_person", "their_work", "act_or_limit"
#: What the reading declares of a rule, in the words of ``establish_propose``'s own schema.
FIELDS = ("about", "kinds", "whose", "reader", "matter")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_DO = "read that email and see that it holds"
#: Room in SMD's 300 characters for what :func:`rules_by_hand.owe` adds.
_WHAT_MAX = 170


def note_sent(origin: Any, reply_to: Any, recipient_class: Any, sent_id: Any) -> None:
    """A reply has gone: mark its email to be read, when it answered one of the client's own people directly (a
    device's email is answered to somebody else). Never raises."""
    try:
        sender = str(origin.sender_address or "").strip().lower()
        if recipient_class is RecipientClass.INTERNAL and sender == str(reply_to).strip().lower():
            request_index.reading(origin.message_id, DUE, {"sent": str(sent_id or "")})
    except Exception:  # noqa: BLE001 - the reply is out; what follows it never touches it
        logger.error("own_reply: a sent reply was not marked to be read", exc_info=True)


def _pieces(own_text: str) -> list[str]:
    return [p for line in own_text.splitlines() for p in _SENTENCE.split(line.strip()) if p]


def _said(row: dict[str, Any]) -> str:
    """What the person wrote new in this email, as the broker finds it there (``reply_text.own_words``): what they said
    in an earlier one, quoted below, was read then. The provider's own word for what is new comes first, as it does
    there. Raises when only part of it is at hand."""
    mid, text = row["vendor_message_id"], str(row["request_text"] or "")
    body = inbound_bodies.new_text_for(mid) or inbound_bodies.body_for(mid)
    if not body and text.endswith("...") and len(text) > request_index.TEXT_CHARS // 2:
        raise ValueError("the email is longer than what is kept of it")
    return reply_text.own_words(body or text)


def _kept(row: dict[str, Any], broker: Callable[..., Any]) -> list[dict[str, Any]]:
    """What the person has here: their notes and the rules they may take back, those just ended included."""
    notes = person_notes.listed(row["sender"], row["received_at"]) if person_notes.KEEP else []
    answer = broker({"action": stated_rules.VERB_LIST, "sender": row["sender"]})
    rules = [
        {**r, "ended": r["whose"] == "already_undone"}
        for r in answer["rules"]
        if r["whose"] != "someone_else"
    ]
    return [*notes, *rules]


def message(
    pieces: list[str], reply: str, kept: list[dict[str, Any]], fields: dict[str, Any]
) -> str:
    """What the model is shown. ``fields`` is the rule tool's own schema, so the two say one thing."""
    shown = [
        f"({'note' if 'tag' in k else 'rule'}, {'ended' if k['ended'] else 'in place'}) {k['text']}"
        for k in kept
    ]
    told = {("rule_about" if f == "about" else f): fields[f]["description"] for f in FIELDS}
    parts = {
        "EMAIL": "\n".join(f"{n}: {p}" for n, p in enumerate(pieces, 1)),
        "REPLY": reply,
        "KEPT": "\n".join(f"{n}: {k}" for n, k in enumerate(shown, 1)) or "(none)",
        "FIELDS": "\n".join(f"- {name}: {text}" for name, text in told.items()),
    }
    return "\n\n".join(f"{name}\n{text}" for name, text in parts.items())


def _numbers(found: Any, allowed: set[int]) -> list[int]:
    if not isinstance(found, list) or any(type(n) is not int or n not in allowed for n in found):
        raise ValueError("a number it was not shown")
    return sorted(set(found))


def _one(found: dict[str, Any], pieces: int, kept: list[dict[str, Any]]) -> dict[str, Any]:
    claim, about, rule = found["claim"], found["about"], " ".join(str(found["rule"] or "").split())
    if claim not in (SET, REMOVED) or about not in (THIS_PERSON, THEIR_WORK, ACT_OR_LIMIT):
        raise ValueError("not an answer")
    item = {
        "claim": claim,
        "about": about,
        "rule": rule,
        "lines": _numbers(found["lines"], set(range(1, pieces + 1))),
        "ends": _numbers(found["ends"], {n for n, k in enumerate(kept, 1) if not k["ended"]}),
    }
    if not item["lines"] or claim == SET and not rule:
        raise ValueError("an item that rests on nothing")
    if claim == REMOVED or about != THEIR_WORK:
        return item
    declared = {f: found.get("rule_about" if f == "about" else f) for f in FIELDS}
    if not isinstance(declared["about"], str) or not isinstance(declared["whose"], str):
        raise ValueError("a rule for nobody's work")
    if stated_rules.for_one_person(declared):
        item["about"] = THIS_PERSON
    elif declared["about"] == "something_else":  # an act or a limit, by the rule tool's own words
        item["about"] = ACT_OR_LIMIT
    return {**item, "declared": declared}


def checked(answer: str, pieces: int, kept: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The model's items, one for each thing to keep. Raises when any is not one it may give."""
    found = json.loads(answer[answer.find("{") : answer.rfind("}") + 1])["items"]
    return [_one(item, pieces, kept) for item in found]


def _proof(item: dict[str, Any], pieces: list[str]) -> list[str]:
    """Their words for it: each unbroken run of their sentences is one piece."""
    runs: list[list[str]] = []
    for i, n in enumerate(item["lines"]):
        if not i or n != item["lines"][i - 1] + 1:
            runs.append([])
        runs[-1].append(pieces[n - 1])
    return [" ".join(run) for run in runs]


class _Email:
    """One email's items, acted on. Each act returns what is left for SMD, or ''."""

    def __init__(
        self, row: dict[str, Any], own_text: str, kept: list[dict[str, Any]], broker: Any
    ) -> None:
        self.known = {"sender": row["sender"], "message_id": row["vendor_message_id"]}
        self.own_text, self.kept, self.broker = own_text, kept, broker
        self.pieces = _pieces(own_text)
        #: The item SMD has for a rule of this email that went back to the agent; the broker closes it by this.
        self.sent_back = ""

    def act(self, item: dict[str, Any]) -> str:
        if item["about"] == ACT_OR_LIMIT:
            return "a limit, a time or an act they stated, which nothing here keeps"
        ending = [self.kept[n - 1] for n in item["ends"]]
        tags = [k["tag"] for k in ending if "tag" in k]
        rules = [k["id"] for k in ending if "id" in k]
        proof = _proof(item, self.pieces)
        if item["claim"] == REMOVED:
            none = "something they want gone, not found here"
            return self._end(rules, tags, proof) if ending else none
        # Each kind's own route ends what the new one replaces of that kind. What it replaces of the other kind is
        # ended by the other route, once the new one is in its place.
        if item["about"] == THIS_PERSON and person_notes.KEEP:
            kept, why = self._note(item["rule"], proof, tags)
            tags = []
        else:
            kept, why = self._rule(item, proof)
            rules = []
            if why == HELD:
                # Not certain yet: what it would replace stands, and SMD sees that it goes.
                waits = "a rule still to be read again, and what it replaces is in place"
                return waits if tags else ""
        return self._end(rules, tags, proof) if kept else why

    def _end(self, rules: list[str], tags: list[str], proof: list[str]) -> str:
        """End each of these by its own route; what is still in place, or ''."""
        gone = [self._undo(rule_id, proof[0]) for rule_id in rules]
        gone += [self._note(None, proof, tags)[0]] if tags else []
        return "" if all(gone) else "something they want gone, still in place"

    def _note(self, rule: str | None, proof: list[str], tags: list[str]) -> tuple[bool, str]:
        """``(whether it is kept, or ended, now, what is left for SMD)``."""
        said = json.loads(
            person_notes.KEEP(  # type: ignore[misc] - asked of a seat that keeps notes
                {"preference": rule, "quote": proof, "replaces": tags},
                session_id=self.known["message_id"],
                peer=self.known["sender"],
                wrote=self.own_text,
            )
        )
        nothing_said = said.get("read") == rule_reading.NOT_A_RULE
        why = "" if said["ok"] or nothing_said else "how they want to be worked with, not kept"
        return bool(said["ok"]), why

    def _rule(self, item: dict[str, Any], proof: list[str]) -> tuple[bool, str]:
        """``(whether the client's rule is kept, what is left for SMD)``, or :data:`HELD` for another reading."""
        # A seat that keeps no notes: what is about one person is the broker's to answer, as in a turn.
        for_them = {"about": stated_rules.ABOUT_PERSON, "kinds": [], "whose": "sender"}
        declared = item.get("declared") or for_them
        rule = stated_rules.item_of(self.known, item["rule"], proof, declared)
        if self.sent_back:
            rule["sent_back"] = self.sent_back
        theirs = [k for k in self.kept if k.get("own") and not k["ended"]]
        try:
            _reading, out = stated_rules.keep(self.broker, rule, self.own_text, theirs)
        except (stated_rules.Refused, stated_rules.Failed) as exc:
            logger.warning("own_reply: a rule was not kept: %s", exc)
            return False, "a rule they stated, not kept"
        if out.get("candidate") or (out.get("held") and not out.get("proposal_id")):
            return False, HELD
        return not out.get("declined"), ""

    def _undo(self, rule_id: str, quote: str) -> bool:
        """Whether it is gone, or goes with nobody asking again: the broker keeps a withdrawal it cannot do yet."""
        request = {"action": stated_rules.VERB_UNDO, **self.known}
        try:
            stated_rules.ask(self.broker, {**request, "rule_id": rule_id, "quote": quote})
        except (stated_rules.Refused, stated_rules.Failed) as exc:
            logger.warning("own_reply: a rule was not taken back: %s", exc)
            return False
        return True


def _mark(row: dict[str, Any], key: str) -> bool:
    """Put this mark on the email's row; whether it is this pass's own, and not one another had put there."""
    now = time.time()
    return request_index.reading(row["vendor_message_id"], key, now) == now


def _owe(row: dict[str, Any], what: str, now: float) -> bool:
    """Write SMD's one item for this email: the first thing said of it, whoever asks again. Whether it is written."""
    key = row["vendor_message_id"]
    what = request_index.reading(key, OWED, what[:_WHAT_MAX]) or what[:_WHAT_MAX]
    ref = row["internet_message_id"] or key
    if rules_by_hand.owe(ref, row["sender"], what, smd_owed.KIND_RULE, _DO):
        _unwritten.pop(key, None)
        return True
    tries = _unwritten.get(key, (0, 0.0))[0] + 1
    _unwritten[key] = tries, now + (RETRY_SECONDS if tries == 1 else OWED_LATER_SECONDS)
    logger.error("own_reply: SMD's item for an email was not written (try %d)", tries)
    return False


def _read(row: dict[str, Any], broker: Callable[..., Any], fields: dict[str, Any]) -> str:
    """Read one email and act on it; what is left for SMD, or ''. Raises when it was not read."""
    own_text = _said(row)
    pieces = _pieces(own_text)
    if not pieces:
        return ""
    if len(own_text) > reply_reader.MAX_REPLY_CHARS:
        raise ValueError("too long to read")
    kept = _kept(row, broker)
    asked = message(pieces, str(row["reply"] or ""), kept, fields)
    items = checked(reply_reader.call(asked, PROMPT), len(pieces), kept)
    email, left = _Email(row, own_text, kept, broker), []
    items, more = items[:ITEMS_MAX], items[ITEMS_MAX:]
    if more:
        left.append(f"{len(more)} more things they said that may last, not looked at")
    back = row["readings"].get(rules_by_hand.SENT_BACK)
    if back and sum("declared" in item for item in [*items, *more]) == 1:
        email.sent_back = back
    # What the turn already gave SMD for this email is not given twice.
    has = rules_by_hand.SMD_HAS in row["readings"] and not back
    for item in items:
        why = email.act(item)
        if why and (item["about"] == ACT_OR_LIMIT or not has):
            left.append(f"{why} (sentence {', '.join(map(str, item['lines']))})")
    logger.info("own_reply: read, %d to keep, %d left for SMD", len(items), len(left))
    return "; ".join(left)


def _tries(row: dict[str, Any]) -> int:
    return sum(key in row["readings"] for key in TRIES)


def _ready(row: dict[str, Any], now: float, may_read: bool) -> bool:
    if OWED in row["readings"]:
        return now >= _unwritten.get(row["vendor_message_id"], (0, 0.0))[1]
    tries = _tries(row)
    if tries and now - row["readings"][TRIES[tries - 1]] < RETRY_SECONDS:
        return False
    if not may_read:
        return now - row["received_at"] >= UNREAD_MAX_SECONDS
    if tries:
        return True
    sent = row["opening_at"] or row["received_at"]
    return (row["turn_ended_at"] or 0) >= sent or now - sent >= TURN_SECONDS


def _step(
    row: dict[str, Any], broker: Callable[..., Any], fields: dict[str, Any], may_read: bool
) -> None:
    tries, what = _tries(row), "whether they said something that should last could not be read"
    if OWED not in row["readings"] and may_read and tries < len(TRIES):
        if not _mark(row, TRIES[tries]):
            return
        try:
            what = _read(row, broker, fields)
        except Exception as exc:  # noqa: BLE001 - whatever stopped it, it was not read
            logger.warning("own_reply: not read (%s: %s)", type(exc).__name__, exc)
            if tries + 1 < len(TRIES):
                return
    if not what or _owe(row, what, time.time()):
        _mark(row, DONE)


def _waiting(since: float) -> list[dict[str, Any]]:
    """The requests received since ``since`` whose reply has gone and is not yet read, oldest first, each with its
    ``readings``. Raises on an index that exists and cannot be read, as :func:`request_index.read_requests` does."""
    target = request_index.db_path()
    if not Path(target).exists():
        return []
    rows = request_index._read_rows(  # noqa: SLF001 - the index's own read contract
        target,
        (*request_index._READ_COLUMNS, "readings"),  # noqa: SLF001 - as above
        "received_at >= ? AND readings LIKE ? AND readings NOT LIKE ?",
        (since, f'%"{DUE}"%', f'%"{DONE}"%'),
    )
    return [{**r, "readings": json.loads(r["readings"])} for r in rows]


def sweep(broker: Callable[..., Any], fields: dict[str, Any], may_read: bool = True) -> int:
    """Read one waiting email, the oldest that is ready; how many were looked at. ``may_read``: whether learning has
    anything left to spend; without it nothing is read, and SMD's items are still written. Never raises."""
    try:
        now = time.time()
        since = now - request_index.TEXT_RETENTION_DAYS * 86400.0
        rows = _waiting(since)
        row = next((r for r in rows if r["sender"] and _ready(r, now, may_read)), None)
        if row is None:
            return 0
        replies = request_index.read_reply_texts(since)
        row["reply"] = replies.get(row["readings"][DUE]["sent"]) or row["reply_text"]
        _step(row, broker, fields, may_read)
        return 1
    except Exception:  # noqa: BLE001 - the next pass asks again
        logger.warning("own_reply: the replies sent were not read", exc_info=True)
        return 0


__all__ = [
    "ACT_OR_LIMIT",
    "PROMPT",
    "REMOVED",
    "SET",
    "THEIR_WORK",
    "THIS_PERSON",
    "checked",
    "message",
    "note_sent",
    "sweep",
]
