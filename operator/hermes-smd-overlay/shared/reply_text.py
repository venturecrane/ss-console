"""The reader's own words in a reply: the text above the quoted history.

AgentMail hands the seat ``extracted_text`` (the provider already removed the
quote). Graph can: ``uniqueBody`` is exactly that. But asking the delta poll for
``uniqueBody`` is unproven on a live tenant, and a delta poll that fails stops a
firm's whole inbound, so the Graph side derives the same thing here, from the
body it already fetched, with a pure and deterministic cut.

The cut keeps every line ABOVE the first line that opens quoted history:

* a line starting with ``>`` (plain-text quoting);
* ``-----Original Message-----`` (classic Outlook) and ``---------- Forwarded
  message ---------`` (Gmail);
* a long underscore rule (``________________________________``, Outlook's
  HTML reply separator after it is reduced to text);
* ``On <date>, <person> wrote:`` (Gmail, Apple Mail), including the shape where
  the sender's address wraps the ``wrote:`` onto one of the next two lines;
* a ``From:`` header line followed within a few lines by ``Sent:`` / ``Date:`` /
  ``To:`` / ``Subject:`` (Outlook's quoted header block, its labels bold or
  not). A lone ``From:`` line is not enough, since the reader might write one,
  unless it is a mail client's own ``From: Name <address>``; nor is ``Sent:``
  unless it carries a full date and time.

Missing a quote marker is NOT a safe failure on its own: the quoted numbered
list would then read as the reader's words and name every item. So the digest
parser carries a second guard of its own (it skips any line shaped like a
digest item line, ``N. matter ...``), and this cut is the first. Cutting too
early would lose the reader's words, so the markers are the specific,
well-known ones and nothing looser.

:func:`own_words` is what is NEW in an email, and the one answer to it for whatever a person's own words may start: the
broker looks for a stated rule there and nowhere else, and what is learned after a reply is read from the same words.

:func:`split_reply` makes the same cut and also returns the newest quoted message by
itself; :func:`reply_rows` gives the lines in order for ``shared.reply_reader``.
"""

from __future__ import annotations

import re

_QUOTE_LINE = re.compile(r"^\s*>")
_SEPARATOR = re.compile(
    r"^\s*(?:-{2,}\s*original message\s*-{2,}|-{2,}\s*forwarded message\s*-{2,}|"
    r"begin forwarded message:|_{10,})\s*$",
    re.IGNORECASE,
)
_ON_WROTE_START = re.compile(r"^\s*\**on\s.+", re.IGNORECASE)
_WROTE_END = re.compile(r"wrote:\**\s*$", re.IGNORECASE)
_WROTE_WRAPS = 2
_FROM_HEADER = re.compile(r"^\s*\**from:\**\s*\S", re.IGNORECASE)
_LONE_HEADER = re.compile(
    r"^\s*\**(?:from:\**\s*[^<>]*<[^<>\s]+@[^<>\s]+>|sent:\**\s.*\b\d{4}\b.*\b\d{1,2}:\d{2}\b.*)\s*$",
    re.IGNORECASE,
)
_HEADER_FOLLOW = re.compile(r"^\s*\**(sent|date|to|subject|cc|bcc):\**\s*", re.IGNORECASE)
_HEADER_LOOKAHEAD = 4
#: The signature separator, per RFC 3676 section 4.3: a line of exactly "-- ", its space often lost.
_SIGNATURE = re.compile(r"^--\s*$")
_MARKS = re.compile(r"^\s*((?:>\s?)+)")


# What :func:`own_words` reads a mail program's own lines by: their shape, in any language, never their words.
# "-----Message d'origine-----", or a line drawn across the page.
_RULE = re.compile(r"^\s*(?:--(?=.*[^\s-])|(?:_{5,}|-{5,})\s*$)")
_LONE_FROM = re.compile(r"^\s*\**from:\**\s", re.IGNORECASE)
_LABEL = re.compile(r"^\W*[^\W\d][^:\uff1a]{0,30}[:\uff1a]\W*\w")
_ADDRESS = re.compile(r"<[^<>@\s:]{1,99}@[^<>@\s:]{1,99}>")
_ANY_ADDRESS = re.compile(r"[^\s<>@:]{1,99}@[^\s<>@:]{1,99}\.\w")
_YEAR = re.compile(r"(?<!\d)(?:19|20)\d\d(?!\d)")
_CLOCK = re.compile(r"(?<!\d)\d{1,2}[:.h]\d\d(?!\d)")
_COLON_END = re.compile(r"[:\uff1a]\**\s*$")
_SENTENCE_END = re.compile(r"(?<![ap]\.m)[.!?:\uff1a]\s*$", re.IGNORECASE)
#: How many lines a header may be wrapped over, the blank ones among them counted.
_WRAPS = 5


def quote_header(lines: list[str], index: int) -> int:
    """How many lines the header that opens a quoted message takes at ``index``; 0 when none does.

    A ``>`` line is quoted without being a header, so it answers 0."""
    line = lines[index]
    if _SEPARATOR.match(line):
        return 1
    if _ON_WROTE_START.match(line):
        for extra, following in enumerate(lines[index : index + 1 + _WROTE_WRAPS]):
            opens = _QUOTE_LINE.match(following) or _ON_WROTE_START.match(following)
            if not following.strip() or (extra and opens):  # "On it. Yes", then the quote
                break
            if _WROTE_END.search(following):
                return extra + 1
    if _FROM_HEADER.match(line):
        window = lines[index + 1 : index + 1 + _HEADER_LOOKAHEAD]
        if any(_HEADER_FOLLOW.match(candidate) for candidate in window):
            return 1
    return 1 if _LONE_HEADER.match(line) else 0


def header_field(line: str) -> bool:
    """A ``Sent:`` / ``To:`` / ``Subject:`` line of a quoted header block: nobody's words."""
    return _HEADER_FOLLOW.match(line) is not None


def _opens_quote(lines: list[str], index: int) -> bool:
    return _QUOTE_LINE.match(lines[index]) is not None or quote_header(lines, index) > 0


def _past_header(lines: list[str], index: int) -> int:
    """The first line of the quoted message whose header starts at ``index``."""
    if index < len(lines) and _SEPARATOR.match(lines[index]):
        index += 1
        while index < len(lines) and not lines[index].strip():
            index += 1
    if index < len(lines) and not _SEPARATOR.match(lines[index]):
        index += quote_header(lines, index)
    while index < len(lines) and header_field(lines[index]):
        index += 1
    while index < len(lines) and not lines[index].strip():
        index += 1
    return index


def _depth(line: str) -> int:
    marks = _MARKS.match(line)
    return marks.group(1).count(">") if marks else 0


def _cut(body: str) -> tuple[list[tuple[bool | None, str]], list[str]]:
    """Each line of ``body`` as ``(theirs, line without its marks)``, and the newest message they quote.

    ``theirs`` is None below a header where no line is marked: only the quoted email can say who wrote it."""
    lines = body.splitlines()
    bare = [_MARKS.sub("", ln) for ln in lines]
    start = next((i for i in range(len(lines)) if _opens_quote(lines, i)), len(lines))
    rows: list[tuple[bool | None, str]]
    rows = [(i < start, lines[i] if i < start else bare[i]) for i in range(len(lines))]
    newest: list[str] = []
    at = _past_header(bare, start)
    level = _depth(lines[at]) if at < len(lines) else 0
    reading = True
    for i in range(at, len(lines)):
        if not _depth(lines[i]):
            if quote_header(lines, i):
                break
            if level:
                rows[i] = (True, lines[i])
            elif reading:
                newest.append(lines[i])
                rows[i] = (None if not _HEADER_FOLLOW.match(lines[i]) else False, lines[i])
            continue
        if _depth(lines[i]) > level or quote_header(bare, i):
            reading = False
        if reading:
            newest.append(bare[i])
    # A header wrapped over two lines leaves its later fields here, and a subject outlives its message.
    return rows, [ln for ln in newest if not _HEADER_FOLLOW.match(ln)]


def reply_rows(body: str) -> list[tuple[bool | None, str]]:
    """Every line of ``body`` in order, as ``(theirs, text)``: what they wrote (True), what they quote (False), and
    what stands below a header with no marks (None), which may be either."""
    return _cut(body)[0]


def split_reply(body: str) -> tuple[str, str]:
    """``(own, newest)``: the writer's own words, and the newest message they quote.

    ``own`` is everything above the quote, and, where the quote is marked with ``>``, what they wrote between and
    under its lines too: a condition typed below the quote is as much theirs as one above it. ``newest`` is the
    first quoted message without its header, up to the next header or a deeper ``>``. Older history is in neither."""
    rows, newest = _cut(body)
    own = [line for theirs, line in rows if theirs]
    return "\n".join(own).strip(), "\n".join(newest).strip()


def _dated(text: str) -> bool:
    return bool(_YEAR.search(text) and _CLOCK.search(text))


def _attribution(lines: list[str], end: int) -> int | None:
    """Where the "On <when>, <who> wrote:" that ends at ``end`` starts, however it is wrapped; None when that line ends
    none. It is read by its shape: a colon last, and before it an address in ``<>``, or a year and a time."""
    if not _COLON_END.search(lines[end]):
        return None
    if _dated(lines[end]):
        return end
    start = None
    for at in range(end, max(end - _WRAPS, 0) - 1, -1):
        if at < end and _SENTENCE_END.search(lines[at]):
            break
        # Joined with nothing between: an address is wrapped inside its own marks.
        if _ADDRESS.search("".join(ln.strip() for ln in lines[at : end + 1])):
            start = at if start is None else start
        if _dated(" ".join(lines[at : end + 1])) and (start is not None or lines[end - 1].strip()):
            return at
    return start


def _header_block(lines: list[str], index: int) -> bool:
    """Whether a "From / Sent / To" block starts here, whatever its labels are called: labelled lines on end, with an
    address or a year and a time in them."""
    block = lines[index : index + _WRAPS]
    size = next((i for i, ln in enumerate(block) if not _LABEL.match(ln)), len(block))
    held = "\n".join(block[:size])
    return size > 1 and bool(_ANY_ADDRESS.search(held) or _dated(held))


def _history(lines: list[str]) -> int:
    """The first line of what is under the writer's own words: the first sign of a quoted or forwarded message, marked
    or not."""
    wrapped = {_attribution(lines, i) for i in range(len(lines))}
    for i, line in enumerate(lines):
        if i in wrapped or _opens_quote(lines, i) or _RULE.match(line) or _LONE_FROM.match(line):
            return i
        if _header_block(lines, i):
            return i
    return len(lines)


def _between(lines: list[str]) -> list[str]:
    """What they wrote between the lines they quote: only where the mail program marked every quoted line, and theirs
    stand between marked ones with a blank line on each side. A half line it wrapped and left unmarked has none."""
    first = next((i for i, ln in enumerate(lines) if _QUOTE_LINE.match(ln)), len(lines))
    theirs: list[str] = []
    waiting: list[str] = []
    for before, line in zip(["", *lines[first:]], lines[first:], strict=False):
        marked = _QUOTE_LINE.match(line) is not None
        if line.strip() and before.strip() and marked != (_QUOTE_LINE.match(before) is not None):
            return []
        if marked:
            theirs, waiting = theirs + waiting, []
        else:
            waiting.append(line)
    return theirs if _history(theirs) == len(theirs) else []


def _above_signature(lines: list[str]) -> list[str]:
    return lines[: next((i for i, ln in enumerate(lines) if _SIGNATURE.match(ln)), len(lines))]


def own_words(body: str) -> str:
    """What the writer wrote new in this email: what stands above the first sign of an earlier message, and what they
    wrote between its marked lines (:func:`_between`). Nothing else below that sign is theirs, marked or not, an earlier
    email of their own included. Where it cannot be told whose a line is, it is left out: a person's words may keep a
    rule, and another person's must not."""
    lines = body.splitlines()
    at = _history(lines)
    own = [*_above_signature(lines[:at]), *_above_signature(_between(lines[at:]))]
    return "\n".join(own).strip()


def strip_quoted_reply(text: object) -> str:
    """``text`` above its quoted history, stripped. ``""`` for a non-string."""
    if not isinstance(text, str):
        return ""
    lines = text.replace("\r\n", "\n").split("\n")
    for index in range(len(lines)):
        if _opens_quote(lines, index):
            return "\n".join(lines[:index]).strip()
    return text.strip()


__all__ = [
    "header_field",
    "own_words",
    "quote_header",
    "reply_rows",
    "split_reply",
    "strip_quoted_reply",
]
