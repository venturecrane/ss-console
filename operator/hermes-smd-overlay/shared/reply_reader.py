"""What a person meant in a reply: a model reads it, code checks and bounds the reading.

The Operator asks people things in email and they answer in their own words. No list of words can hold what a person
may write, so one model call with no tools reads the reply against what was asked (``reply_reader_prompt.txt``), and
code decides what a reading may do. The caller renders ``asked`` from our own stored rows, never from the quote.

* The model sees the message of ours they answer, as the mailbox holds it (the broker's ``thread_answered``), then
  their own lines, numbered, with only marks where quoted text sits: no quoted word reaches it. A line of ours they
  put among their own words is a line of theirs, shown as one of ours.
* Every item asked must come back once, with an answer that item allows and real line numbers. Anything else, and a
  failed, stopped or late call, is ``unread``: never an answer.
* The first reading of a message for the same items is kept on its row in ``shared.request_index`` and is the one
  every later ask gets. It holds ids, answers and line numbers, never their words. A failure is not kept.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, NamedTuple

from shared import cost_breaker, model_call, reader_models, request_index
from shared.reply_text import reply_rows
from shared.tasks_client import TasksBrokerClient

logger = logging.getLogger(__name__)

MODEL = reader_models.REPLIES
DEADLINE_SECONDS = 30.0
EMAIL_SECONDS = 10.0
EMAIL_TRIES = 2
MAX_OUTPUT_TOKENS = 8_000  # its thinking counts here
MAX_REPLY_CHARS = 40_000
PROMPT = Path(__file__).with_name("reply_reader_prompt.txt")

UNREAD = "unread"
UNCLEAR = "unclear"
NOT_AN_ANSWER = "not_an_answer"

#: One item: ``{"id", "kind", "text", "allowed"}``, ``text`` as our line was sent, and ``does``, what a yes to it does,
#: when the line does not say so itself.
Item = dict[str, Any]
#: One line of a reply (``shared.reply_text.reply_rows``): whose it is, and its text.
Row = tuple[bool | None, str]
_NOT_SHOWN = "[quoted text, not shown]"
_TAG = re.compile(r"\[(?:rule|act|ops|draft) [0-9a-f]{8}\]", re.I)
_LEAD = re.compile(r"^(?:[\s>*\u2022-]|\d+[.)]\s)+")
_NUMBER = re.compile(r"^[\s>*]*(\d+)[.)]\s")
_PHRASE = 4  # words: enough of our email in one line to know a piece of it by


@dataclass(frozen=True)
class Reading:
    """``answers`` holds ``(answer, line numbers)`` by item id; ``own`` their lines, the first numbered 1;
    ``repeated`` the numbers of those that are our own words."""

    answers: dict[str, tuple[str, tuple[int, ...]]] = field(default_factory=dict)
    own: tuple[str, ...] = ()
    unread: bool = False
    repeated: frozenset[int] = frozenset()

    def answer(self, item_id: str, in_words: str = "") -> str:
        """What they answered. ``in_words`` is an answer that takes a word of their own: resting only on lines of
        ours they repeated, it is unclear."""
        if self.unread:
            return UNREAD
        answer, lines = self.answers.get(item_id, (NOT_AN_ANSWER, ()))
        return UNCLEAR if answer == in_words and self.repeated.issuperset(lines) else answer

    def said(self, item_id: str) -> str:
        """Their own words the answer rests on."""
        return "\n".join(self.own[n - 1] for n in self.answers.get(item_id, ("", ()))[1])


class Ours(NamedTuple):
    """What we wrote: each item's ``(id, line)``, and the lines of our email."""

    items: list[tuple[str, str]]
    sent: list[str]


class Layout(NamedTuple):
    """The reply as the model sees it. ``spans`` has, for each line of theirs, its first row, how many rows it takes
    and whether it is ours repeated. ``unsure``: text that may be theirs could not be told from our own."""

    shown: list[str]
    spans: list[list[int]]
    unsure: bool


def _plain(text: str) -> str:
    text = _TAG.sub(" ", text).replace("*", "").lower()
    return " ".join(text.translate({0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"'}).split())


def stands_in(line: str, message: str) -> bool:
    """Whether a line of ours stands whole in ``message``, however a mail app wrapped it."""
    return bool(_plain(line)) and _plain(line) in _plain(message)


def _line(text: str) -> str:
    return _plain(_LEAD.sub("", text))


def _what_we_wrote(asked: Sequence[Item], email: str) -> Ours:
    """An item whose own line is not in ``email`` is known by its number there, when one line has that number."""
    lines = [
        (m.group(1) if (m := _NUMBER.match(ln)) else "", _line(ln)) for ln in email.splitlines()
    ]
    items = [(str(a["id"]), _line(str(a["text"]))) for a in asked]
    for (item, text), a in zip(tuple(items), asked, strict=True):
        number = _NUMBER.match(str(a["text"]))
        if number and not any(line.startswith(text) for _, line in lines):
            named = [line for n, line in lines if line and n == number.group(1)]
            items += [(item, named[0])] if len(named) == 1 else []
    return Ours(items, [line for _, line in lines if line] or [text for _, text in items])


def _item_of(said: str, items: Sequence[tuple[str, str]]) -> str:
    """The item whose text ``said`` is, or begins with: the line we sent may carry more. ``""`` for none or two."""
    texts = [text for _, text in items]
    if said not in texts:
        said = next((t for t in texts if t and re.match(rf"{re.escape(t)}(?!\w)", said)), "")
        if sum(1 for t in texts if said.startswith(t) or t.startswith(said)) > 1:
            return ""
    return items[texts.index(said)][0] if texts.count(said) == 1 else ""


def _ours(rows: Sequence[Row], ours: Ours) -> tuple[str, int, str]:
    """The item our own line that opens ``rows`` is for, how many rows that line takes (0 when it is not ours),
    and the line.

    A line is ours when it is an item's text or a line of our email, whole, as a mail app may wrap it; one with
    a quote mark also when it begins with an item's text."""
    known = {text for _, text in ours.items} | set(ours.sent)
    said, found = "", ("", 0, "")
    for n, (theirs, line) in enumerate(rows, 1):
        said = f"{said} {_plain(line)}" if said else _line(line)
        if not said or theirs is not rows[0][0]:
            break
        if said in known or theirs is False and not found[0] and _item_of(said, ours.items):
            found = (_item_of(said, ours.items) or found[0], n, said)
        if not any(k.startswith(said) for k in known):
            break
    return found


def _for_an_item(said: str, ours: Ours) -> bool:
    """Whether ``said`` is, or begins with, the line of any item, two alike included."""
    return any(text and said.startswith(text) for _, text in ours.items)


def _runs(lines: Sequence[tuple[int, str]], ours: Ours) -> set[int]:
    """The rows, of those in ``lines``, that quote our email with no marks: our lines in our order, an item's among
    them, from our opening line or to our closing one. Item lines alone, however many, are lines they put there, and
    so is one with a word like "Thanks," after it that our email has too."""
    sent = ours.sent
    ends = {line for line in [*sent[:1], *sent[-1:]] if not _for_an_item(line, ours)}
    runs: list[list[tuple[int, str]]] = []
    after: set[int] = set()
    for at, said in lines:
        places = {i for i, line in enumerate(sent) if line == said}
        follows = places & after
        if follows:
            runs[-1].append((at, said))
        else:
            runs.append([(at, said)])
        after = {i + 1 for i in follows or places}
    return {
        at
        for run in runs
        if any(said in ends for _, said in run) and any(_for_an_item(said, ours) for _, said in run)
        for at, _ in run
    }


def _is_quoted(rows: Sequence[Row], sent: Sequence[str]) -> bool:
    """Whether the message below an unmarked header is our email: half its lines or more stand there."""
    below = " ".join(_line(line) for theirs, line in rows if theirs is None)
    return 2 * sum(1 for line in sent if line in below) >= len(sent)


def _lay_out(asked: Sequence[Item], rows: Sequence[Row], email: str | None = "") -> Layout:
    """``email`` is ``""`` when they answer none of ours, and None when it could not be read."""
    ours = _what_we_wrote(asked, email or "")
    whole = f" {' '.join(ours.sent)} "
    answered = bool(email) and _is_quoted(rows, ours.sent)
    found: list[tuple[int, str, int, str]] = []
    at = 0
    while at < len(rows):
        item, took, said = _ours(rows[at:], ours)
        found.append((at, item, took, said))
        at += took or 1
    quoted = _runs([(at, said) for at, _, took, said in found if took and rows[at][0]], ours)
    below = [said for at, _, took, said in found if took and rows[at][0] is None]
    cut = bool(email) and not answered and any(_for_an_item(said, ours) for said in below)
    out, spans, unsure = [], [], False
    for at, item, took, _ in found:
        theirs, line = rows[at]
        if theirs is None and not took:
            said = _line(line)
            foreign = not (f" {said} " in whole and len(said.split()) >= _PHRASE)
            unsure = unsure or email is None or cut and foreign
            theirs = answered and foreign
        if not theirs or at in quoted:
            mark = f"[our own line for item {item}]" if item else _NOT_SHOWN
            if not out or out[-1] != mark:
                out.append(mark)
            continue
        spans.append([at, took or 1, int(took > 0)])
        if took:
            line = " ".join(text for _, text in rows[at : at + took])
            line = (
                f"line for item {item}, repeated by them"
                if item
                else f"words, repeated by them: {line}"
            )
            line = f"[our own {line}]"
        out.append(f"{len(spans)}: {line}")
    return Layout(out, spans, unsure)


def _rows(body: str) -> list[Row]:
    return [(theirs, line.strip()) for theirs, line in reply_rows(body) if line.strip()]


def _reading(rows: Sequence[Row], spans: Sequence[Sequence[int]], **what: Any) -> Reading:
    own = tuple(" ".join(line for _, line in rows[at : at + took]) for at, took, _ in spans)
    return Reading(own=own, repeated=frozenset(n for n, s in enumerate(spans, 1) if s[2]), **what)


def _message(asked: Sequence[Item], rows: Sequence[str], email: str) -> str:
    items = json.dumps(list(asked), ensure_ascii=False, indent=1)
    ours = f"OUR EMAIL\n{email}\n\n" if email else ""
    return f"{ours}ASKED\n{items}\n\nREPLY\n" + "\n".join(rows)


@lru_cache(maxsize=64)
def _fetched(message_id: str) -> str:
    """The message of ours that this one answers. Raises when it cannot be read, so only an answer is kept."""
    return TasksBrokerClient(timeout=EMAIL_SECONDS).thread_answered(message_id).strip()


def _our_email(message_id: str) -> str | None:
    """Our email, ``""`` when they answer none of ours, or None when it could not be read."""
    for _ in range(EMAIL_TRIES if message_id else 0):
        try:
            return _fetched(message_id)
        except Exception as exc:  # noqa: BLE001 - it is read without it
            logger.warning("reply_reader: our own email was not read (%s)", type(exc).__name__)
    return None


def call(message: str, prompt: Path = PROMPT) -> str:
    """The model's own text for one no-tool reading. Raises on anything that stopped it."""
    breaker = cost_breaker.seat_breaker()
    if breaker is None:
        raise model_call.ModelCallError("the seat cost meter is unavailable")
    breaker.assert_allowed()
    request = {
        "model": MODEL,
        "max_tokens": MAX_OUTPUT_TOKENS,
        "output_config": {"effort": "medium"},
        "system": prompt.read_text(encoding="utf-8"),
        "messages": [{"role": "user", "content": message}],
    }
    key = (os.environ.get(model_call.KEY_ENV) or "").strip()
    response = model_call.call(request, key=key, deadline=time.monotonic() + DEADLINE_SECONDS)
    cents = math.ceil(model_call.usage_cents(response, model_call.pricing_table()[MODEL]))
    try:
        cost_breaker.record_call(breaker, cents)
    except Exception:  # noqa: BLE001 - the call is made; its reading stands
        logger.warning("reply_reader: cost record failed (%s cents)", cents, exc_info=True)
    if response.get("stop_reason") != "end_turn":
        raise model_call.ModelCallError("the answer was cut short")
    return model_call.response_text(response)


def _checked(text: str, asked: Sequence[Item], lines: int) -> dict[str, list[Any]]:
    """``{id: [answer, lines]}``, or ValueError when any of it is not an answer to what was asked."""
    items = json.loads(text[text.find("{") : text.rfind("}") + 1])["items"]
    found = {i["id"]: [i["answer"], i.get("lines") or []] for i in items}
    if len(items) != len(asked) or set(found) != {a["id"] for a in asked}:
        raise ValueError("not every item was answered once")
    for a in asked:
        answer, at = found[a["id"]]
        if answer not in a["allowed"]:
            raise ValueError("an answer the item does not allow")
        if any(type(n) is not int or not 1 <= n <= lines for n in at):
            raise ValueError("a line that is not theirs")
        if not at and answer not in (UNCLEAR, NOT_AN_ANSWER):
            raise ValueError("an answer that rests on no line")
    return found


def _read_now(
    asked: Sequence[Item], layout: Layout, email: str | None
) -> dict[str, list[Any]] | None:
    try:
        if layout.unsure:
            raise ValueError("their words cannot be told from ours without our email")
        if sum(map(len, layout.shown)) > MAX_REPLY_CHARS:
            raise ValueError("too long to read")
        text = call(_message(asked, layout.shown, email or ""))
        return _checked(text, asked, len(layout.spans))
    except Exception as exc:  # noqa: BLE001 - whatever stopped it, nothing was read
        logger.warning("reply_reader: unread (%s: %s)", type(exc).__name__, exc)
        return None


def _once(message_id: str, key: str, found: Any = None) -> Any:
    """The reading kept for this message, else ``found``."""
    if not message_id:
        return found
    try:
        kept = request_index.reading(message_id, key, found)
    except Exception:  # noqa: BLE001 - a reading that cannot be kept is still this turn's
        logger.error("reply_reader: the reading could not be kept", exc_info=True)
        return found
    return found if kept is None else kept


def read(asked: Sequence[Item], body: str, *, message_id: str = "") -> Reading:
    """What the person who wrote ``body`` answered to each of ``asked``. Never raises.

    ``body`` is the whole plain-text message, quoted history included; ``message_id`` the provider's id for it."""
    rows = _rows(body)
    if not asked or all(theirs is False for theirs, _ in rows):
        return _reading(rows, _lay_out(asked, rows).spans)
    key = hashlib.sha256(json.dumps(list(asked), sort_keys=True).encode()).hexdigest()[:16]
    found = _once(message_id, key)
    if found is None:
        email = _our_email(message_id)
        layout = _lay_out(asked, rows, email)
        if not layout.spans and not layout.unsure:
            return Reading()
        answers = _read_now(asked, layout, email)
        if answers is None:
            return _reading(rows, layout.spans, unread=True)
        found = _once(message_id, key, {"lines": layout.spans, "answers": answers})
    answers = {i: (answer, tuple(at)) for i, (answer, at) in found["answers"].items()}
    return _reading(rows, found["lines"], answers=answers)


__all__ = [
    "MAX_REPLY_CHARS",
    "MODEL",
    "NOT_AN_ANSWER",
    "PROMPT",
    "UNCLEAR",
    "UNREAD",
    "Item",
    "Reading",
    "call",
    "read",
]
