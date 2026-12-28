"""One document split into the messages it holds, each with its own sender,
addressee and date. Pure: no model, no clock, no firm.

WHY (2026-12-07). Of the ten real offers, demands and acceptances the watch
left off a firm's tabs, several sat inside a chain: a carrier's offer quoted
under the firm's own reply, a firm counter forwarded inside the firm. The old
reader judged a document's side and date ONCE, for the whole document, so a
chain the firm wrote that carried the carrier's offer was "written by the
firm" and its offer was held. Entry is now decided per message (``decide``),
so code first has to know where each message starts and who sent it.

What counts as a message (``split``):

* an email's own head (``From:``/``To:``/``Date:`` as ``text.text_of`` writes
  it) and every quoted or forwarded head inside it: an Outlook block
  (``From:`` with ``Sent:`` or ``Date:``, after "-----Original Message-----"
  or bare), a forwarded block ("---------- Forwarded message ---------",
  "Begin forwarded message:"), and the "On <date>, <name> wrote:" line, also
  when it wraps onto a second line. ``>`` quote marks are removed;
* a letter: text with no head of its own (a PDF, a Word file, the text before
  the first head in a printed chain, an attachment). Its sender is its
  letterhead, its addressee the lines between its printed date and its
  "Re:" or salutation, its date the first date printed above the salutation.

Each message's ``body`` is its own text only: the lines down to the next
message's head. A quoted sentence is looked for in that body and nowhere
else, so a figure the firm's reply recites is never read as the firm's.
"""

from __future__ import annotations

import datetime as dt
import email.utils
import re
from dataclasses import dataclass

from ..proof import checks

#: How the message was found in the document.
EMAIL, FORWARDED, REPLY, ON_WROTE, LETTER, ATTACHMENT = (
    "email",
    "forwarded",
    "reply",
    "on_wrote",
    "letter",
    "attachment",
)
EMAIL_EXTS = frozenset({".msg", ".eml"})

_HEAD = re.compile(r"^\s*(from|sent|date|to|cc|bcc|subject)\s*:\s*(.*)$", re.I)
_FORWARD = re.compile(r"(?i)^\s*(-+\s*forwarded message\s*-+|begin forwarded message:?)\s*$")
_ORIGINAL = re.compile(r"(?i)^\s*-+\s*original message\s*-+\s*$")
_ON = re.compile(r"(?i)^\s*on\s+\S")
_WROTE = re.compile(r"(?i)\bwrote:\s*$")
_ATTACHMENT = re.compile(r"^\[ATTACHMENT\]\s*(.*)$")
_PAGE = re.compile(r"^=+\s*page\s+\d+\s*=+\s*$", re.I)
_QUOTE_MARKS = re.compile(r"^(\s*>)+\s?")
_SALUTATION = re.compile(r"(?i)^\s*(dear\b|to whom\b|re\s*:|subject\s*:)")
_ADDRESS = re.compile(r"[\w.+'-]+@([\w-]+(?:\.[\w-]+)+)")
#: A letter's head is at most this many lines above its salutation.
LETTER_HEAD = 40
LETTERHEAD_LINES = 6


@dataclass(frozen=True)
class Message:
    """One message of a document. ``sent`` is ISO (YYYY-MM-DD) or None."""

    index: int
    form: str
    sender: str
    to: str
    sent: str | None
    body: str
    #: An email's subject line, which is often all that says whose claim it is about; "" for a letter.
    subject: str = ""

    @property
    def is_letter(self) -> bool:
        return self.form in (LETTER, ATTACHMENT)


def domains(raw: str) -> frozenset[str]:
    """Every address domain written in ``raw``, lowercased."""
    return frozenset(m.group(1).lower() for m in _ADDRESS.finditer(raw or ""))


def parse_date(raw: str) -> str | None:
    """The calendar date a header or an "On ... wrote:" line carries, as ISO:
    RFC 2822 and ISO first (the sender's own offset, as ``extract.sent_date``),
    else the first date written in it in any form ``checks.dates`` reads."""
    s = (raw or "").strip()
    if not s:
        return None
    try:
        return email.utils.parsedate_to_datetime(s).date().isoformat()
    except (TypeError, ValueError, IndexError):
        pass
    try:
        return dt.datetime.fromisoformat(s).date().isoformat()
    except ValueError:
        pass
    found = checks.dates(s)
    return found[0].isoformat() if found else None


def _strip(line: str) -> str:
    return _QUOTE_MARKS.sub("", line).rstrip()


@dataclass
class _Head:
    start: int
    end: int  # first line after the head
    form: str
    fields: dict[str, str]


def _head_block(lines: list[str], i: int) -> _Head | None:
    """The header block starting at line ``i``: From plus Sent or Date, with
    To/Cc/Subject, in any order, one wrapped line allowed between fields."""
    fields: dict[str, str] = {}
    j, last = i, None
    while j < len(lines):
        m = _HEAD.match(lines[j])
        if m:
            key = m.group(1).lower()
            fields.setdefault(key, m.group(2).strip())
            last = key
            j += 1
            continue
        nxt = _HEAD.match(lines[j + 1]) if j + 1 < len(lines) else None
        if last in ("to", "cc", "bcc") and lines[j].strip() and nxt:
            fields[last] += " " + lines[j].strip()
            j += 1
            continue
        break
    if "from" not in fields or not ({"sent", "date"} & set(fields)) or not lines[i].lower().lstrip().startswith("from"):
        return None
    return _Head(i, j, REPLY, fields)


def _on_wrote(lines: list[str], i: int) -> _Head | None:
    """An "On <date>, <name> wrote:" line, or one wrapped onto two lines."""
    if not _ON.match(lines[i]):
        return None
    for span in (1, 2):
        if i + span > len(lines):
            break
        joined = " ".join(x.strip() for x in lines[i : i + span])
        if _WROTE.search(joined):
            inner = re.sub(r"(?i)^\s*on\s+", "", _WROTE.sub("", joined)).strip().rstrip(",")
            if parse_date(inner) is None:
                return None  # "On behalf of ..., who wrote:" is prose, not a head
            return _Head(i, i + span, ON_WROTE, {"from": inner, "date": inner, "to": ""})
    return None


def _heads(lines: list[str]) -> list[_Head]:
    out: list[_Head] = []
    i, form = 0, None
    while i < len(lines):
        line = lines[i]
        if _FORWARD.match(line):
            form, i = FORWARDED, i + 1
            continue
        if _ORIGINAL.match(line):
            form, i = REPLY, i + 1
            continue
        head = _head_block(lines, i) or _on_wrote(lines, i)
        if head is not None:
            if head.form != ON_WROTE and form:
                head.form = form
            out.append(head)
            i, form = head.end, None
            continue
        if line.strip():
            form = None
        i += 1
    return out


def _clean_body(lines: list[str]) -> str:
    kept = [x for x in lines if not (_FORWARD.match(x) or _ORIGINAL.match(x) or _PAGE.match(x))]
    return "\n".join(kept).strip()


def letter(body_lines: list[str], index: int, form: str) -> Message:
    """A letter's sender (its letterhead), addressee and printed date."""
    lines = [x for x in body_lines if not _PAGE.match(x)]
    stop = next((k for k, x in enumerate(lines[:LETTER_HEAD]) if _SALUTATION.match(x)), min(len(lines), LETTER_HEAD))
    head = lines[:stop]
    dated = next((k for k, x in enumerate(head) if checks.dates(x)), None)
    sent = checks.dates(head[dated])[0].isoformat() if dated is not None else None
    top = head[:dated] if dated is not None else head
    letterhead = " | ".join(x.strip() for x in top if x.strip())
    if dated is None:
        letterhead = " | ".join(x.strip() for x in top[:LETTERHEAD_LINES] if x.strip())
    to = " | ".join(x.strip() for x in head[dated + 1 :] if x.strip()) if dated is not None else ""
    return Message(index, form, letterhead, to, sent, _clean_body(lines))


def _sections(lines: list[str]) -> list[tuple[str, list[str]]]:
    """The document cut at each ``[ATTACHMENT] name`` line: ("", main text),
    then (name, its text) per attachment."""
    out: list[tuple[str, list[str]]] = [("", [])]
    for line in lines:
        m = _ATTACHMENT.match(line)
        if m:
            out.append((m.group(1).strip() or "attachment", []))
        else:
            out[-1][1].append(line)
    return out


def _split_section(lines: list[str], first_form: str, start: int, email_head: bool) -> list[Message]:
    heads = _heads(lines)
    out: list[Message] = []
    lead_end = heads[0].start if heads else len(lines)
    lead = lines[:lead_end]
    if any(x.strip() and not _PAGE.match(x) for x in lead):
        out.append(letter(lead, start, first_form))
    for k, h in enumerate(heads):
        end = heads[k + 1].start if k + 1 < len(heads) else len(lines)
        form = EMAIL if (email_head and k == 0 and h.start == 0) else h.form
        f = h.fields
        to = " ".join(x for x in (f.get("to", ""), f.get("cc", "")) if x)
        if h.form == ON_WROTE and out:
            # A quoted "On ..., X wrote:" carries no To line: it was written to
            # whoever quotes it in their reply, the message just above it.
            to = out[-1].sender
        out.append(
            Message(
                start + len(out),
                form,
                f.get("from", ""),
                to,
                parse_date(f.get("sent") or f.get("date") or ""),
                _clean_body(lines[h.end : end]),
                f.get("subject", ""),
            )
        )
    return out


def split(text: str, ext: str = "") -> list[Message]:
    """Every message in ``text``, in the order the document prints them."""
    lines = [_strip(x) for x in (text or "").splitlines()]
    is_email = str(ext or "").lower() in EMAIL_EXTS
    out: list[Message] = []
    for n, (name, section) in enumerate(_sections(lines)):
        form = LETTER if n == 0 else ATTACHMENT
        out.extend(_split_section(section, form, len(out), email_head=is_email and n == 0))
    return out


def render(messages: list[Message]) -> str:
    """The messages numbered for the reader, who names the making one by number."""
    parts = []
    for m in messages:
        head = f"=== MESSAGE {m.index} | {m.form} | from: {m.sender or 'not shown'} | to: {m.to or 'not shown'} "
        about = f"| subject: {m.subject} " if m.subject else ""
        parts.append(head + f"| dated: {m.sent or 'not shown'} {about}===\n{m.body}")
    return "\n\n".join(parts)


__all__ = [
    "ATTACHMENT",
    "EMAIL",
    "FORWARDED",
    "LETTER",
    "ON_WROTE",
    "REPLY",
    "Message",
    "domains",
    "letter",
    "parse_date",
    "render",
    "split",
]
