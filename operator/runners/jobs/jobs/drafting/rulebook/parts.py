"""A response read into its sentences, each with its role, phrase-book key and
ground (design C, "Parts checker"): a pure function, no I/O.

The mechanics are the hand-filing gate's (engagements, ``hand_filing/
firm_rules_check.py``: ``sentences`` and ``role``), with the firm's words taken
out of the code: a sentence's key and ground come from the phrase book, never a
constant here. What stays in code is how English discovery prose divides into
sentences, and the lead-ins any objection or transition starts with.

Each sentence keeps where it sits (``Part.block``, ``Part.at``: the block of
``responses.read`` and the offset in it), so code can write before, over or
without it in the document's own text.
"""

from __future__ import annotations

import re

from ..paper import target as tg, vocab
from .book import Book, Said, bare
from .types import Part, PartsDoc

#: Where one sentence of a response ends and the next begins: after a full stop,
#: a closing bracket or quote, before the lead-ins discovery prose uses.
ANCHOR = re.compile(
    r"(?<=[.)”\"])\s+(?=(?:Responding Party|Without waiving|Subject to|As to|Plaintiff|Limited to|After a diligent"
    r"|No documents|The documents?|This request|These|Defendant|Pursuant|Per |Documents|Please|Exhibit"
    r"|To the extent)\b)"
)
#: A form interrogatory's lettered (or roman) subpart marker, "(b)".
_MARK = r"\((?:[a-h]|[ivx]{1,4})\)"
#: A subpart marker after a sentence or a subpart's end starts a new sentence
#: (2026-12-02: "(a) Invented Clinic. (b) <firm phrase>" read as one sentence,
#: so a phrase written into subpart (b) was never found and the job stopped
#: ``rule_unmet`` on three form interrogatory responses).
#: Only after a sentence's end, a closing bracket or a quote, never after ";" or
#: ":": an inline list "(i) ...; (ii) ..." inside one sentence stays one sentence.
_SUB = re.compile(rf"(?<=[.)”\"])\s+(?={_MARK}(?:\s|$))")
_SUB_LEAD = re.compile(rf"({_MARK})(?:\s+|$)")
#: The objection reader is the paper vocabulary's, one for every caller (``vocab.OBJECTION``).
TRANSITION, _TRANS_LEAD, OBJECTION = vocab.TRANSITION, vocab.TRANS_LEAD, vocab.OBJECTION


def _pieces(text: str) -> list[str]:
    return [p for piece in ANCHOR.split(text) for p in _SUB.split(piece)]


def sentences(text: str) -> list[tuple[int, str]]:
    """(offset, sentence) in ``text``, each sentence an exact substring of it.
    A subpart's marker is a sentence of its own, so the words after it read
    as they would anywhere else."""
    out: list[tuple[int, str]] = []
    pos = 0
    for piece in _pieces(text):
        at = text.find(piece, pos)
        pos = at + len(piece)
        s = piece.strip()
        if not s:
            continue
        at += piece.find(s)
        for lead in (_SUB_LEAD, _TRANS_LEAD):
            m = lead.match(s)
            if m:
                out.append((at, m.group(1)))
                at, s = at + m.end(), s[m.end() :]
        if s:
            out.append((at, s))
    return out


def role(sentence: str, book: Book | None) -> tuple[str, str, str]:
    """(role, book key, ground) of one sentence."""
    key = book.find(sentence) if book else None
    if key and book:
        e = book.entries[key]
        r = {"objection": "objection", "transition": "transition"}.get(e.kind, "disposition")
        return r, key, ", ".join(e.names) if r == "objection" else ""
    if vocab.transition(sentence):
        return "transition", "", ""
    if vocab.objects(sentence):
        return "objection", "", ""
    return "other", "", ""


def item_parts(doc: tg.Document, r: tg.Response, book: Book | None) -> tuple[Part, ...]:
    out: list[Part] = []
    for i in r.editable:
        text = doc.blocks[i]
        skip = 0
        if i == r.head:  # a heading carrying response words: only the words after it
            got = tg.label_match(text)
            tail = got.group(4).strip() if got else ""
            skip = text.rfind(tail) if tail else -1
            if skip < 0:
                continue
        mine = [Part(s, *role(s, book), i, skip + at) for at, s in sentences(text[skip:])]
        out += _keyed_runs(text, mine, book)
    return tuple(out)


#: The most parts one book entry is looked for across.
RUN_MAX = 6


def _keyed_runs(text: str, parts: list[Part], book: Book | None) -> list[Part]:
    """``parts`` of one block, each run of consecutive parts whose joined words
    are one book entry given that entry's key, longest run first: a firm phrase
    the splitter cut in two (a subpart marker or a lead-in inside it) is still
    that phrase, and a removal by its key cuts the whole run. A run may hold
    parts the book keys alone (an entry that opens with the book's own
    transition): the longer entry wins for every part of it."""
    if book is None:
        return parts
    out = list(parts)
    i = 0
    while i < len(out):
        for n in range(min(RUN_MAX, len(out) - i), 1, -1):
            run = out[i : i + n]
            key = book.find(text[run[0].at : run[-1].at + len(run[-1].text)])
            if key and key not in {p.key for p in run}:
                got_role, _, ground = role(book.entries[key].text, book)
                out[i : i + n] = [Part(p.text, got_role, key, ground, p.block, p.at) for p in run]
                i += n - 1
                break
        i += 1
    return out


def read(md: str, doc_type: str, hint: str | None = None, book: Book | None = None) -> PartsDoc:
    """The document's items and their sentences; empty when it does not read
    as numbered responses."""
    del doc_type
    try:
        doc = tg.read(md, hint)
    except tg.ResponsesUnread:
        return PartsDoc()
    return PartsDoc({r.number: item_parts(doc, r, book) for r in doc.responses})


def runs(parts: tuple[Part, ...], sentence: str) -> list[tuple[Part, ...]]:
    """Each place ``sentence`` stands in ``parts``: the run of consecutive parts
    it reads as (quotes, spacing, case, end punctuation folded). A firm phrase of
    two sentences, or one that opens "..., Responding Party responds as follows:",
    reads as two parts once written, so it is found as a run of two (2026-12-03:
    such a phrase, written correctly, was never found, and the job stopped
    ``rule_unmet``)."""
    want = [bare(s) for _, s in sentences(" ".join(str(sentence).split()))] or [bare(sentence)]
    have = [bare(p.text) for p in parts]
    n = len(want)
    return [tuple(parts[i : i + n]) for i in range(len(parts) - n + 1) if have[i : i + n] == want]


def spoken(parts: tuple[Part, ...], text: str) -> list[Part]:
    """The parts that say ``text``'s words and nothing more, alone or as a run
    of consecutive parts in one paragraph (``book.Said.whole``: punctuation,
    case, soft hyphens and subpart markers aside). What a removal cuts."""
    out: list[Part] = []
    for i in range(len(parts)):
        for n in range(1, min(RUN_MAX, len(parts) - i) + 1):
            run = parts[i : i + n]
            if run[-1].block != run[0].block:
                break
            if Said([p.text for p in run]).whole(text):
                out += run
                break
    return list(dict.fromkeys(out))


def dangling(parts: tuple[Part, ...]) -> Part | None:
    """The response's last part when it leads into words that are no longer
    there (a transition, or a sentence ending ":"): a response never ends on a
    colon."""
    last = parts[-1] if parts else None
    if last and (last.role == "transition" or last.text.rstrip(" \"'”").endswith(":")):
        return last
    return None


def holds(parts: tuple[Part, ...], sentence: str) -> list[Part]:
    """The parts that are ``sentence``: every run of it (:func:`runs`), flattened."""
    return [p for r in runs(parts, sentence) for p in r]
