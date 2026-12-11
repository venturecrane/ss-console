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
#: The lead-ins, as written and in capitals; any space in one may be a
#: non-breaking space, the stop before may carry a footnote mark ("comply.¹"),
#: and the lead-in may open inside a quote or bracket (re-review of #4348,
#: 2026-12-03: each of these left a sentence joined to the one before).
_LEADS = (
    "Responding Party", "Without waiving", "Subject to", "As to", "Plaintiff", "Limited to", "After a diligent",
    "No documents", "The documents?", "This request", "These", "Defendant", "Pursuant", "Per ", "Documents",
    "Please", "Exhibit", "To the extent",
)  # fmt: skip
_LEAD = "|".join(w.replace(" ", r"\s") for lead in _LEADS for w in (lead, lead.upper()))
_SUPER = "¹²³⁴⁵⁶⁷⁸⁹⁰"
ANCHOR = re.compile(rf"(?:(?<=[.)”\"])|(?<=[.)”\"][{_SUPER}]))\s+(?=[\"“‘(\[]?(?:{_LEAD})\b)")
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


def inside(parts: tuple[Part, ...], texts: list[str]) -> list[Part]:
    """Each place inside one of ``parts`` where one of ``texts`` is a whole
    sentence the splitter left joined to others (in capitals, after a
    non-breaking space, in quotes or brackets, with a footnote mark), as a part
    of its own: the words cut out, the rest of the part kept. Overlapping
    places keep the first."""
    out: list[Part] = []
    for p in parts:
        said = Said([p.text])
        found = sorted({(a, b) for t in texts for _, a, b in said.sentences(t)})
        end = -1
        for a, b in found:
            if a >= end:
                out.append(Part(p.text[a:b], p.role, p.key, p.ground, p.block, p.at + a))
                end = b
    return out


def pieces(parts: tuple[Part, ...], texts: list[str], leads: list[str]) -> list[Part]:
    """What a removal cuts out of longer parts: each whole sentence of
    ``texts`` (:func:`inside`), then, in the parts that leaves untouched, each
    lead-in clause holding one of ``leads``, the removed transitions
    (:func:`lead_ins`)."""
    out = inside(parts, texts)
    rest = tuple(p for p in parts if not any(q.block == p.block and p.at <= q.at < p.at + len(p.text) for q in out))
    return out + lead_ins(rest, leads)


_CLAUSE_END = re.compile(r"[,:]|[.;?!]")
_SENTENCE_END = re.compile(r"[.;?!]")


def lead_ins(parts: tuple[Part, ...], texts: list[str]) -> list[Part]:
    """Each lead-in clause holding one of ``texts`` (a removed transition) inside
    longer words: "Subject to and without waiving said objections," for
    "Without waiving said objections,". The clause runs from its sentence's
    start (the part's, or after a stop) through the first comma or colon after
    the words; a part read as a transition is the clause whole. No clause (a
    comma before the words, none after them): nothing, and the words stay for
    the recheck to stop on (lead, 2026-12-03: "Subject to and without waiving"
    is too common an opening to send to hand work)."""
    out: list[Part] = []
    for p in parts:
        said, found = Said([p.text]), set()
        for t in texts:
            for i, j in said.spans(t):
                first, last = said.toks[i], said.toks[j - 1]
                got = _clause(p, first.start, last.end)
                if got:
                    found.add(got)
        end = -1
        for a, b in sorted(found):
            if a >= end:
                out.append(Part(p.text[a:b], p.role, p.key, p.ground, p.block, p.at + a))
                end = b
    return out


def _clause(p: Part, s: int, e: int) -> tuple[int, int] | None:
    stops = list(_SENTENCE_END.finditer(p.text, 0, s))
    a = stops[-1].end() if stops else 0
    while a < s and not p.text[a].isalnum():
        a += 1
    if re.search(r"[,:]", p.text[a:s]):
        return None
    if p.role == "transition" and _lead_only(p) is None:
        return a, len(p.text.rstrip())
    # A transition that carries an answer behind its lead (review R1-1, 2026-12-04:
    # "..., Responding Party will produce the following documents:" was cut whole)
    # ends at its first comma or colon, like any other part.
    m = _CLAUSE_END.search(p.text, e)
    if not m or m.group() not in ",:":
        return None
    return a, m.end()


def dangling(parts: tuple[Part, ...], gone: set[Part]) -> Part | None:
    """The part left leading into nothing: the last one kept, when it is a
    transition or ends ":" and the part right after it is cut (a response
    never ends on a colon; one that already ended so before is not touched)."""
    kept = [i for i, p in enumerate(parts) if p not in gone]
    if not kept or kept[-1] + 1 >= len(parts):
        return None
    last = parts[kept[-1]]
    return last if ends_open((last,)) else None


def ends_open(parts: tuple[Part, ...]) -> bool:
    """Whether the last of ``parts`` leads into words after it: a transition,
    or a sentence ending ":"."""
    last = parts[-1] if parts else None
    return bool(last) and (last.role == "transition" or last.text.rstrip(" \"'”").endswith(":"))


#: A transition's own "Responding Party responds as follows:": no answer behind the lead.
_RESPONDS = re.compile(r"(?i)^\S+(?:\s+\S+)?\s+responds?\s+as\s+follows:?$")


def _lead_only(p: Part) -> Part | None:
    """A sentence that opens with a transition's lead and carries an answer
    behind it ("Without waiving said objections, Responding Party will
    produce ..."), as the lead alone; None when it is no such sentence."""
    rest = vocab.lead_rest(p.text)
    if rest is None or _RESPONDS.match(rest):
        return None
    m = vocab.LEAD.match(p.text)
    at = m.start("rest") if m else -1
    return Part(p.text[:at].rstrip(), p.role, p.key, p.ground, p.block, p.at) if at > 0 else None


def _bare_transition(p: Part) -> bool:
    """A transition with no answer behind it: the book's or the paper's own."""
    return (p.role == "transition" or vocab.transition(p.text)) and (
        vocab.lead_rest(p.text) is None or bool(_RESPONDS.match(vocab.lead_rest(p.text) or ""))
    )


def asked(cut: list[Part], whole: set[Part], quote: str, keys: frozenset[str] = frozenset()) -> list[Part] | None:
    """The removal guard (rule keeper R1, 2026-12-04): what a removal may cut of
    ``cut``, checked by the WORDS removed, never by a sentence's role. Each part
    must be, whole, one of: a removed book entry's sentence (a part keyed by one
    of ``keys``, the entries the removal names, or in ``whole``, the runs that
    say a removed entry's words, :func:`spoken`, and the pieces :func:`inside`
    and :func:`lead_ins` cut out); the clause's own words
    (``quote``, the rule's words the clause was read from); or a transition with
    no answer behind it. Anything else, a sentence whose lead alone could go
    among them (review R1-6: the rest of what was named would stay, and the
    removal would read as done), would cut or claim words the rule did not ask
    to cut: None, and nothing of the removal is made (the stage leaves it
    ``shared_sentence``). A lead-in is cut out of a longer sentence only as a
    piece (:func:`lead_ins`), which ends at its first comma or colon."""
    own = Said([quote]) if quote.strip() else None
    for p in cut:
        if not (p.key in keys or p in whole or _bare_transition(p) or (own is not None and own.spans(p.text))):
            return None
    return list(cut)


def trails(tail: Part, whole: set[Part], keys: frozenset[str] = frozenset()) -> bool:
    """Whether the part a removal leaves leading into nothing (:func:`dangling`)
    may go with it: a removed entry's sentence (keyed by one of ``keys``, or in
    ``whole``) or a transition with no answer behind it, never a sentence that
    still says something ("Responding Party will produce the following:"), even
    one the book keys (review R1-2)."""
    return tail.key in keys or tail in whole or _bare_transition(tail)


def holds(parts: tuple[Part, ...], sentence: str) -> list[Part]:
    """The parts that are ``sentence``: every run of it (:func:`runs`), flattened."""
    return [p for r in runs(parts, sentence) for p in r]
