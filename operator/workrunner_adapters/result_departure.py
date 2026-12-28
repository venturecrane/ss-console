"""Whether the firm asked for a declared departure from its own papers, for result_structure.py.

The lead may depart from the firm's base and examples of a kind only where the firm asked for it: a ``departs`` entry
in result.json (``{"file", "code", "section", "table"?, "asked"}``) quoting the firm's own words. The quote counts
only when (2026-12-22, second review: before it, any four words the firm wrote waived any difference):

* it is a sentence of the firm's: :data:`MIN_WORDS` words or more, found in one paragraph of a message the firm sent
  in the request's thread (the request, a later ask attached to it, the received mail ``row_tools thread`` laid out,
  a thread message from one of those senders), each message its own words only: the earlier message a reply quotes
  below its words and every ``>`` line off, so neither quoted history nor a reply of ours quoted back counts;
* that paragraph names what is waived: every word of the section's heading (for an added section, the draft's
  heading), or for a table, of its section's heading or of one cell of its header row;
* the entry names exactly one difference: its file, code, section and, for a table, the table's place under that
  section (``table``, as the finding gives it). One entry waives one difference, never several.

A message of ours is never the firm's: the seat's received list leaves out the mailbox's own sent mail. A message the
Operator sent AS a staff member (ADR 0089, staff send-as) goes out from that person's own mailbox, and nothing in the
thread data laid out in the row's home marks it (the received list carries sender, time, text and files only): if
such a message came back into this mailbox's thread it would read as that staff member's, the firm's. Nothing here can
tell it apart.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping, Sequence
from email.utils import parseaddr
from pathlib import Path
from typing import Any

#: A departure's quote of the firm must be at least this many words: a sentence, never a phrase found anywhere.
MIN_WORDS = 8
#: Where the request and its thread are laid (handover_job.lay_out, flow.REQUEST_FILES; handover_job.ALSO_FILE).
REQUEST, THREAD, ALSO = "request.txt", "thread.txt", "also.txt"
SPLIT = "\n\n---\n\n"
#: The start of an earlier message a reply quotes below its own words: what follows is not the sender's.
_QUOTED = re.compile(
    r"(?im)^\s*(?:on\b[^\n]{0,300}\bwrote:|-{2,}\s*(?:original|forwarded) message|begin forwarded message:|from:\s|sent:\s)"
)
_QUOTES = str.maketrans({c: " " for c in "\"'\u2018\u2019\u201c\u201d\u00ab\u00bb`"})
_PARAGRAPH = re.compile(r"\n\s*\n")
#: Words too common to name a section by.
_SMALL = frozenset({"the", "and", "for", "with", "our", "your", "this", "that", "from", "into"})
SHORT = "the quote is shorter than a sentence (eight words)."
NOWHERE = "these words are in no message the firm sent."
UNNAMED = "the firm's words there do not name the section or table it departs from."


def norm(text: str) -> str:
    """Words as compared: case folded, quotes taken off, whitespace run together."""
    return " ".join(str(text or "").translate(_QUOTES).casefold().split())


def _run(text: str) -> str:
    """The words of a text in order, punctuation off: a quote is found only on word boundaries."""
    return " ".join(re.findall(r"[^\W_]+", norm(text)))


def words(text: str) -> set[str]:
    """The naming words of a heading or a paragraph: letters and digits, case folded, the common few left out."""
    return {w for w in re.findall(r"[^\W_]+", norm(text)) if len(w) > 2 and w not in _SMALL}


def own(text: str) -> str:
    """A message's own words: the earlier message it quotes below them off, and every ``>`` line."""
    cut = _QUOTED.search(text)
    text = text[: cut.start()] if cut else text
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith(">"))


def body(message: str) -> str:
    """A laid-out message's own words: its header lines off (``From:``, ``Received:``, ``Subject:``), then :func:`own`."""
    return own(message.partition("\n\n")[2])


def _sender(message: str) -> str:
    first = message.lstrip().splitlines()[0] if message.strip() else ""
    return parseaddr(first.partition(":")[2])[1].lower() if first.lower().startswith("from:") else ""


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def firm_words(home: Path) -> list[str]:
    """Each paragraph of every message the firm sent in the request's thread, its own words only (as compared,
    :func:`norm`)."""
    request, after = home / "inputs" / "request", home / "thread" / "after-claim.json"
    try:
        got = json.loads(after.read_text(encoding="utf-8"))
        received = [m for m in got.get("messages") or [] if isinstance(m, dict)]
    except (OSError, ValueError, AttributeError):
        received = []
    asked = _read(request / REQUEST)
    senders = {_sender(asked), _read(home / "requester").strip().lower()}
    senders |= {parseaddr(str(m.get("sender") or ""))[1].lower() for m in received}
    senders -= {""}
    out = [body(asked)] if asked.strip() else []
    out += [body(x) for x in _read(request / ALSO).split(SPLIT) if x.strip()]
    out += [own(str(m.get("text") or "")) for m in received]
    out += [body(m) for m in _read(request / THREAD).split(SPLIT) if _sender(m) in senders]
    return [norm(p) for x in out for p in _PARAGRAPH.split(x) if p.strip()]


def why_not(quote: str, names: Sequence[str], said: list[str]) -> str:
    """ "" when ``quote`` is a sentence of the firm's whose paragraph names one of ``names`` (a heading, a header
    row); else why it is not."""
    asked = _run(quote)
    if len(asked.split()) < MIN_WORDS:
        return SHORT
    found = [p for p in said if f" {asked} " in f" {_run(p)} "]  # whole words, punctuation aside
    if not found:
        return NOWHERE
    named = [w for w in (words(n) for n in names) if w]
    return "" if any(w <= words(p) for p in found for w in named) else UNNAMED


def matches(entry: Mapping[str, Any], name: str, diff: Any, heading: Callable[[str], str]) -> bool:
    """Whether a ``departs`` entry names exactly this difference: its file, code, section (as the comparison names a
    heading) and table."""
    if Path(str(entry.get("file") or "")).name != name or entry.get("code") != diff.code:
        return False
    if heading(str(entry.get("section") or "")) != heading(str(diff.section or "")):
        return False
    return entry.get("table") == diff.table


def names(diff: Any, rule: Any) -> list[str]:
    """What the firm's words may name to waive ``diff``: its section's heading, and for a table each cell of its
    header row ("the charges table" names a table headed Charges, Amount)."""
    out = [str(diff.section or "")]
    if diff.table is not None:
        out += [str(c) for t in getattr(rule, "tables", ()) or ()
                if t.section == diff.section and t.ordinal == diff.table and t.header for c in t.header]  # fmt: skip
    return out


__all__ = ["MIN_WORDS", "body", "firm_words", "matches", "names", "norm", "own", "why_not", "words"]
