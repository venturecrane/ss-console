"""One document split into the messages it holds, each with its own sender,
addressee and date. Pure: no model, no clock, no firm.

WHY (2026-12-07). Of the ten real offers, demands and acceptances the watch
left off a firm's tabs, several sat inside a chain: a carrier's offer quoted
under the firm's own reply, a firm counter forwarded inside the firm. A reader
that judged a document's side and date ONCE, for the whole document, held such
an offer as "written by the firm". So the readers name the MESSAGE an event is
in, and code holds their words to that message (``votes``).

What counts as a message (``split``):

* an email's own head (``From:``/``To:``/``Date:`` as ``text.text_of`` writes
  it) and every quoted or forwarded head inside it: an Outlook block
  (``From:`` with ``Sent:`` or ``Date:``, after "-----Original Message-----"
  or bare), a forwarded block ("---------- Forwarded message ---------",
  "Begin forwarded message:"), and the "On <date>, <name> wrote:" line, also
  when it wraps onto a second line. ``>`` quote marks are removed;
* a letter: text with no head of its own (a PDF, a Word file, the text before
  the first head in a printed chain, an attachment). Code reads no sender,
  addressee or date from its layout (2026-12-28: the first date printed was
  the loss's, or the day a chain was printed): the readers quote them;
* an attachment with no text code can read, shown as a message that says so.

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
_ADDRESS = re.compile(r"[\w.+'-]+@([\w-]+(?:\.[\w-]+)+)")
#: What ``text.text_of`` writes for an attachment that would not open, and what the readers are shown for it
#: and for one that gave no text at all.
UNOPENED = "[attachment could not be read:"
NO_TEXT = "[This attachment has no readable text. What it says is not known.]"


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
    def unread(self) -> bool:
        """An attachment no one can read: what it states is not known."""
        return self.body == NO_TEXT

    @property
    def is_letter(self) -> bool:
        return self.form in (LETTER, ATTACHMENT)


def domains(raw: str) -> frozenset[str]:
    """Every address domain written in ``raw``, lowercased."""
    return frozenset(m.group(1).lower() for m in _ADDRESS.finditer(raw or ""))


def parse_date(raw: str) -> str | None:
    """The calendar date a header or an "On ... wrote:" line carries, as ISO:
    RFC 2822 and ISO first (the sender's own offset),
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


def clean_body(lines: list[str]) -> str:
    """The text without the lines that only mark a page or a forward: "" for a scan nobody could read."""
    kept = [x for x in lines if not (_FORWARD.match(x) or _ORIGINAL.match(x) or _PAGE.match(x))]
    return "\n".join(kept).strip()


def _letter(lines: list[str], index: int, form: str) -> Message:
    return Message(index, form, "", "", None, clean_body(lines))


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


def sections(text: str) -> list[tuple[str, str]]:
    """``("", the document's own text)``, then ``(name, text)`` of each attachment."""
    return [(name, "\n".join(said)) for name, said in _sections((text or "").splitlines())]


def quoted(text: str, ext: str = "") -> range:
    """The numbers (``split``) of the messages a document's own text quotes under its newest one: neither that one nor
    anything attached."""
    return range(1, len(split(sections(text)[0][1], ext)))


def _split_section(lines: list[str], first_form: str, start: int, email_head: bool) -> list[Message]:
    said = clean_body(lines)
    if first_form == ATTACHMENT and (not said or said.startswith(UNOPENED)):
        return [Message(start, ATTACHMENT, "", "", None, NO_TEXT)]
    heads = _heads(lines)
    out: list[Message] = []
    lead_end = heads[0].start if heads else len(lines)
    lead = lines[:lead_end]
    if any(x.strip() and not _PAGE.match(x) for x in lead):
        out.append(_letter(lead, start, first_form))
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
                clean_body(lines[h.end : end]),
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


def header(m: Message) -> str:
    """The line the readers are shown above a message."""
    head = f"=== MESSAGE {m.index} | {m.form} | from: {m.sender or 'not shown'} | to: {m.to or 'not shown'} "
    about = f"| subject: {m.subject} " if m.subject else ""
    return head + f"| dated: {m.sent or 'not shown'} {about}==="


def render(messages: list[Message]) -> str:
    """The messages numbered for the reader, who names each event's messages by number."""
    return "\n\n".join(f"{header(m)}\n{m.body}" for m in messages)


__all__ = [
    "ATTACHMENT",
    "EMAIL",
    "FORWARDED",
    "LETTER",
    "ON_WROTE",
    "REPLY",
    "Message",
    "clean_body",
    "domains",
    "header",
    "parse_date",
    "quoted",
    "render",
    "sections",
    "split",
]
