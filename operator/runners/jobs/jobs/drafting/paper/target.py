"""Where a change lands in a paper: its parts by request number, what a change
asks of a part, and the one ending when a change cannot be made by code.

PARTS BY NUMBER. A paper's text, one markdown block per paragraph or table
(``inplace.blocks``: a filed file's paper rendered by ``carry.read_filed``, or a
first draft's markdown), is segmented by its own headings. A block that reads
``RESPONSE TO <LABEL> NO. <n>`` opens response ``n``; it runs to the next
request heading (``<LABEL> NO. <m>``, with or without ``RESPONSE TO``), a table,
the closing (``DATED``, a verification, a proof of service), the Index of
Exhibits, or the attorney's notes. The block of ``<LABEL> NO. <n>`` before it is
the request as restated. On a filed file this reading is held to the paper
reader's own (``carry.read_filed``): the two must name the same responses over
the same blocks, or the file does not read.

A bare ``INTERROGATORY NO. <n>`` heading (2026-11-23: a special interrogatory
document headed that way failed the whole job) takes its kind from the
document's own title ("SPECIAL INTERROGATORIES" or "FORM INTERROGATORIES",
whichever its front matter names first), else from the kind the document was
delivered as, else a dotted number is a form interrogatory; otherwise the
document does not read (:class:`ResponsesUnread`), never a guess.

The Index of Exhibits is its own region (:class:`Index`: each exhibit's letter,
title and lines), never part of the last response. The attorney's notes are no
response either: a heading quoted in them opens nothing. Where the firm's
phrase ends at "Exhibit", the letter is filled by code from the document's own
index, by the exhibit's title (:func:`fill`).

WHAT A CHANGE ASKS (one path, step 2). Every change this step makes is one of
eight closed kinds (:data:`ASK_KINDS`), each with a closed mode and part, and
code holds one invariant per mode (``carry.prove``): ``add`` keeps every
sentence the part had; ``remove`` writes no sentence the part did not have;
``replace`` may rewrite the part. In every mode the request as restated is
carried as filed.

THE ONE ENDING. A change code cannot make is never guessed and never filed in
part: :func:`held` ends the job ``held_for_smd`` with one closed reason
(:data:`HOLDS`), nothing filed, the firm told nothing new, SMD finishes it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from ..outcome import DraftingFailed
from ..served import SET_TYPES
from ..revise import inplace

#: The request label a response heading carries -> its set type.
LABELS: dict[str, str] = {label: kind for kind, (_name, label) in SET_TYPES.items()}
_LABEL = (
    r"(SPECIAL INTERROGATORY|FORM INTERROGATORY|REQUEST FOR PRODUCTION(?: OF DOCUMENTS)?|REQUEST FOR ADMISSION"
    r"|INTERROGATORY)"
)
#: A heading that names no kind of interrogatory.
BARE = "INTERROGATORY"
_HEAD = re.compile(r"^(RESPONSE\s+TO\s+)?" + _LABEL + r"\s+NO\.?\s*(\d+(?:\.\d+)?)\s*[:.]?\s*(.*)$", re.I | re.S)
#: "Date: December 2" too: no word boundary follows a colon (2026-12-02).
_CLOSING = re.compile(
    r"^(?:DATED\b|DATE:|RESPECTFULLY\b|VERIFICATION\b|PROOF OF SERVICE\b|DECLARATION OF SERVICE\b)", re.I
)
_MARKS = re.compile(r"[*_`]")
#: The index and notes headings: the WHOLE paragraph is the heading. A body
#: sentence that starts with the same words ("Attorney's notes are protected
#: ...") is a response's words, never the end of the responses.
_INDEX = re.compile(r"^INDEX\s+OF\s+EXHIBITS\s*:?\s*$", re.I)
_NOTES = re.compile(r"^(?:=+\s*)?(?:NOTES\s+FOR\s+THE\s+ATTORNEY|ATTORNEY(?:'S|’S)?\s+NOTES)\s*:?\s*(?:=+)?\s*$", re.I)
#: An exhibit's line: "EXHIBIT B: TITLE", "EXHIBIT B - TITLE", "EXHIBIT B TITLE",
#: "EXHIBIT AA: TITLE". The letters are capitals as written.
_EXHIBIT = re.compile(r"^(?i:EXHIBIT)\s+([A-Z]{1,2})\b\s*[:.\-–—]?\s*(.*)$")
#: Where the firm's phrase leaves the exhibit to be named: "Exhibit" at the
#: phrase's end, or before a blank ("Exhibit ___", "Exhibit [letter]").
_SLOT = re.compile(r"\b(Exhibits?)(?:\s+(?:_+|\[[^\]]*\]|\{[^}]*\}|<[^>]*>))?(?=\s*[.;,]?\s*$)")
_TITLE_FORM = re.compile(r"\b(SPECIAL(?:LY\s+PREPARED)?|FORM)\s+INTERROGATOR", re.I)
#: A bare interrogatory heading is the whole paragraph: a sentence that starts
#: "Interrogatory No. 4 asks the same" is a response's words.
_BARE_ALONE = re.compile(r"^INTERROGATORY\s+NO\.?\s*\d+(?:\.\d+)?\s*[:.]?\s*$", re.I)


class ResponsesUnread(ValueError):
    """The document does not read as numbered responses code can pin."""


def plain(block: str) -> str:
    """A block's words as a reader sees them: no markdown marks, no heading hashes."""
    return " ".join(_MARKS.sub("", re.sub(r"^#{1,6}\s+", "", block)).split())


def head(block: str) -> tuple[bool, str, str, str] | None:
    """(is a response heading, set type or ``BARE``, number, the text after the heading) or None."""
    if block.startswith("|"):
        return None
    m = _HEAD.match(plain(block))
    if not m:
        return None
    label = re.sub(r"\s+OF DOCUMENTS$", "", " ".join(m.group(2).upper().split()))
    if label == BARE and not m.group(1) and not _BARE_ALONE.match(plain(block)):
        return None
    return bool(m.group(1)), BARE if label == BARE else LABELS.get(label, ""), m.group(3), m.group(4).strip()


def label_match(text: str) -> re.Match[str] | None:
    """A request or response heading at the start of ``text`` (its label, number and words)."""
    return _HEAD.match(plain(text))


def _title_kind(blocks: list[str], heads: list[Any]) -> str:
    """The interrogatory kind the document's TITLE names, or "": the first
    front-matter paragraph written in capitals that names one. Prose in the
    front matter ("like Plaintiff's responses to Form Interrogatories") is not
    the title and is not read."""
    for b, h in zip(blocks, heads):
        if h is not None:
            return ""
        p = plain(b)
        m = _TITLE_FORM.search(p)
        if m and p == p.upper():
            return LABELS["FORM INTERROGATORY" if m.group(1).upper() == "FORM" else "SPECIAL INTERROGATORY"]
    return ""


def _resolve(blocks: list[str], heads: list[Any], hint: str | None) -> list[Any]:
    """Every bare interrogatory heading given its kind: the kind it was
    delivered as, then the title, then a dotted number means form.
    ``ResponsesUnread`` when none says."""
    if not any(h is not None and h[1] in (BARE, "") for h in heads):
        return heads
    kinds = {LABELS["SPECIAL INTERROGATORY"], LABELS["FORM INTERROGATORY"]}
    kind = (hint if hint in kinds else "") or _title_kind(blocks, heads)
    out: list[Any] = []
    for h in heads:
        if h is not None and h[1] == "":
            raise ResponsesUnread(f"a heading names a kind of request this reader does not know (no. {h[2]})")
        if h is not None and h[1] == BARE:
            got = kind or (LABELS["FORM INTERROGATORY"] if "." in h[2] else "")
            if not got:
                raise ResponsesUnread(
                    f"INTERROGATORY NO. {h[2]} does not say special or form, and neither does the document's title"
                )
            h = (h[0], got, h[2], h[3])
        out.append(h)
    return out


@dataclass
class Response:
    number: str
    set_type: str
    #: The block index of its ``RESPONSE TO`` heading.
    head: int
    #: The block indexes of its own paragraphs, after the heading.
    body: list[int] = field(default_factory=list)
    #: The block indexes of the request as restated before it.
    request: list[int] = field(default_factory=list)
    #: The heading block carries response words of its own after the label.
    inline: bool = False

    @property
    def editable(self) -> list[int]:
        return ([self.head] if self.inline else []) + self.body


@dataclass
class Exhibit:
    letter: str
    title: str
    #: The block index of its ``EXHIBIT <letter>:`` line.
    head: int
    #: The block indexes of the lines listed under it.
    lines: list[int] = field(default_factory=list)


@dataclass
class Index:
    #: The block index of the ``INDEX OF EXHIBITS`` heading (-1: an index file
    #: whose first block is already an exhibit line).
    head: int
    #: Every block of the index after its heading.
    blocks: list[int] = field(default_factory=list)
    exhibits: list[Exhibit] = field(default_factory=list)


@dataclass
class Document:
    blocks: list[str]
    responses: list[Response]
    index: Index | None = None
    #: The block index of the attorney's notes heading, if the document has one.
    notes: int | None = None

    @property
    def set_type(self) -> str:
        kinds = {r.set_type for r in self.responses}
        return next(iter(kinds)) if len(kinds) == 1 else ""

    @property
    def numbers(self) -> list[str]:
        return [r.number for r in self.responses]

    def by_number(self) -> dict[str, Response]:
        return {r.number: r for r in self.responses}

    def text_of(self, r: Response) -> str:
        return "\n\n".join(self.blocks[i] for i in r.editable)

    def request_of(self, r: Response) -> str:
        return "\n\n".join(self.blocks[i] for i in r.request)

    @property
    def md(self) -> str:
        return "\n\n".join(self.blocks) + "\n"

    def index_lines(self) -> list[str]:
        """The index's lines as a reader sees them, in order; [] without an index."""
        return [plain(self.blocks[i]) for i in self.index.blocks] if self.index else []

    def exhibit_titles(self) -> list[str]:
        return [e.title for e in self.index.exhibits] if self.index else []

    @property
    def is_index(self) -> bool:
        """A file that is only an Index of Exhibits: no response, an index region."""
        return not self.responses and self.index is not None


def _ends(block: str) -> bool:
    return block.startswith("|") or bool(_CLOSING.match(plain(block)))


def _after_last(blocks: list[str], heads: list[Any], pat: re.Pattern[str]) -> int | None:
    """The first heading ``pat`` names after the last response heading: an index
    or notes heading before a response is never the end of the responses."""
    last = max((i for i, h in enumerate(heads) if h is not None and h[0]), default=-1)
    return next((i for i in range(last + 1, len(blocks)) if pat.match(plain(blocks[i]))), None)


def _index(blocks: list[str], start: int | None) -> Index | None:
    """The Index of Exhibits: from its heading to the closing or the notes."""
    if start is None:
        return None
    idx = Index(start)
    for i in range(start + 1, len(blocks)):
        p = plain(blocks[i])
        if _CLOSING.match(p) or _NOTES.match(p):
            break
        idx.blocks.append(i)
        m = _EXHIBIT.match(p)
        if m:
            idx.exhibits.append(Exhibit(m.group(1), " ".join(m.group(2).split()), i))
        elif idx.exhibits:
            idx.exhibits[-1].lines.append(i)
    return idx


def _index_file_start(blocks: list[str]) -> int | None:
    """Where an index-only file's index begins: its heading as a whole paragraph,
    else a title in capitals that names it ("PLAINTIFF'S INDEX OF EXHIBITS"),
    else just before its first ``EXHIBIT <letter>`` line (a file headed only by
    the caption). None when the file lists no exhibit."""
    first = next((i for i, b in enumerate(blocks) if _EXHIBIT.match(plain(b))), None)
    if first is None:
        return None
    for i in range(first):
        p = plain(blocks[i])
        if _INDEX.match(p) or (p == p.upper() and re.search(r"\bINDEX\s+OF\s+EXHIBITS\b", p)):
            return i
    return first - 1


def _quiet(heads: list[Any], index: Index | None) -> list[Any]:
    """The headings with the request headings listed in the index removed. Both
    regions start after the last response heading, so none is ever removed."""
    out = list(heads)
    for i in index.blocks if index else ():
        if out[i] is not None and not out[i][0]:
            out[i] = None
    return out


def _response(blocks: list[str], heads: list[Any], i: int, floor: int, stops: set[int]) -> Response:
    """The response headed at block ``i``: its request above, its body below."""
    h = heads[i]
    resp = Response(h[2], h[1], i, inline=bool(h[3]))
    j = i - 1
    while j > floor and heads[j] is None and not blocks[j].startswith("|"):
        j -= 1
    prev = heads[j] if j > floor else None
    if prev is not None and not prev[0] and prev[2] == h[2]:
        resp.request = list(range(j, i))
    k = i + 1
    while k < len(blocks) and heads[k] is None and k not in stops and not _ends(blocks[k]):
        resp.body.append(k)
        k += 1
    return resp


def read(md: str, set_type: str | None = None) -> Document:
    """The document's responses, in order, its index and its notes. ``set_type``
    is the kind it was delivered as, read only for a bare interrogatory heading
    its title does not settle. A file with no response heading that lists
    exhibits is an index file (``Document.is_index``: no responses, its index).
    ``ResponsesUnread`` when nothing reads, when one number repeats, or when the
    document mixes set types."""
    blocks = inplace.blocks(md)
    heads = [head(b) for b in blocks]
    notes = _after_last(blocks, heads, _NOTES)
    index = _index(blocks, _after_last(blocks, heads, _INDEX))
    heads = _resolve(blocks, _quiet(heads, index), set_type)
    stops = {i for i in (notes, index.head if index else None) if i is not None}
    out: list[Response] = []
    for i, h in enumerate(heads):
        if h is None or not h[0]:
            continue
        floor = (out[-1].body or [out[-1].head])[-1] if out else -1
        out.append(_response(blocks, heads, i, floor, stops))
    if not out:
        # 2026-11-23: a request delivered its Index of Exhibits as a file of its
        # own, and reading it as a response document failed the whole request.
        index = index or _index(blocks, _index_file_start(blocks))
        if index is not None and index.exhibits:
            return Document(blocks, [], index, notes)
        raise ResponsesUnread("no block reads as RESPONSE TO <request> NO. <n>")
    nums = [r.number for r in out]
    dup = sorted({n for n in nums if nums.count(n) > 1})
    if dup:
        raise ResponsesUnread(f"response number(s) {', '.join(dup)} appear more than once")
    if len({r.set_type for r in out}) > 1:
        raise ResponsesUnread("the document answers more than one kind of request")
    return Document(blocks, out, index, notes)


def numbered_as_served(doc: Document, served_numbers: list[int] | None) -> list[str]:
    """Where the responses do not number as served (or, unserved, 1 to N in
    order for a set numbered by whole numbers); empty is a pin."""
    got = doc.numbers
    if served_numbers is not None:
        want = [str(n) for n in served_numbers]
        return (
            []
            if got == want
            else [f"the responses number {', '.join(got)[:120]}; the served set {', '.join(want)[:120]}"]
        )
    # Unserved, a set numbered by whole numbers numbers 1 to N: only a served
    # record can say a set continues an earlier one's numbering (26 to 50).
    if all(n.isdigit() for n in got) and got != [str(n) for n in range(1, len(got) + 1)]:
        return [f"the responses number {', '.join(got)[:160]}, not 1 to {len(got)} in order"]
    return []


def changed(before: str, after: str, set_type: str | None = None) -> tuple[list[str], bool]:
    """(the response numbers whose words differ, whether anything outside every
    response differs) between two versions of one document: the rehearsal's
    answer-key comparison."""
    a, b = read(before, set_type), read(after, set_type)
    an, bn = a.by_number(), b.by_number()
    if list(an) != list(bn):
        return sorted(set(an) ^ set(bn)), True
    diff = [n for n in an if plain(a.text_of(an[n])) != plain(b.text_of(bn[n]))]

    def outside(d: Document) -> list[str]:
        mine = {i for r in d.responses for i in [r.head, *r.body]}
        return [plain(x) for i, x in enumerate(d.blocks) if i not in mine]

    return diff, outside(a) != outside(b)


# ---- the exhibit a firm's phrase names, by letter from the document's own index ---------------
#: Why a change was not made because its exhibit could not be named by code.
EXHIBIT_UNRESOLVED = "exhibit_unresolved"


def has_slot(phrase: str) -> bool:
    """The firm's phrase leaves the exhibit letter to be filled."""
    return bool(_SLOT.search(phrase))


def title_key(title: str) -> str:
    """An exhibit title as two are compared: case, spacing and end punctuation folded."""
    return " ".join(re.sub(r"[^\w\s]", " ", plain(title)).split()).casefold()


def _letters(letters: list[str]) -> str:
    """ "A", "A and B", "A, B and C": in index order (A..Z, then AA..)."""
    letters = sorted(letters, key=lambda x: (len(x), x))
    return letters[0] if len(letters) == 1 else ", ".join(letters[:-1]) + " and " + letters[-1]


def _word(written: str, many: bool) -> str:
    """The phrase's own word for "Exhibit", made plural for two or more."""
    stem = written[:-1] if written.lower().endswith("s") else written
    return stem + ("S" if stem.isupper() else "s") if many else stem


def fill(doc: Document, phrase: str, titles: tuple[str, ...]) -> tuple[str, str]:
    """(the phrase with its exhibit letters, "") or ("", why not). Each title must
    name exactly one exhibit in THIS document's index; a letter is never taken
    from anywhere but that index. A phrase with no slot is returned as is."""
    m = _SLOT.search(phrase)
    if not m:
        return phrase, ""
    if not titles:
        return "", "the firm's phrase names an exhibit and no exhibit was named for it"
    exhibits = doc.index.exhibits if doc.index else []
    letters: list[str] = []
    for t in titles:
        hits = [e.letter for e in exhibits if title_key(e.title) == title_key(t)]
        if len(hits) != 1:
            where = "is not in" if not hits else "is in more than once in"
            return "", f"the exhibit {t[:60]!r} {where} the document's index"
        letters += [x for x in hits if x not in letters]
    rest = phrase[m.end() :]
    out = f"{phrase[: m.start()]}{_word(m.group(1), len(letters) > 1)} {_letters(letters)}{rest}"
    return (out if rest.strip() else out.rstrip() + "."), ""


# ---- what a change asks of a part ---------------------------------------------------------------
#: The kinds of change this step makes by code, each (mode, part). A change of
#: any other kind is not this step's: it is left for SMD by name, or held.
ASK_KINDS: dict[str, tuple[str, str]] = {
    "whole_document_rule": ("replace", "whole"),
    "swap_stock_phrase": ("replace", "answer"),
    "add_objection": ("add", "objections"),
    "remove_objection": ("remove", "objections"),
    "remove_sentence": ("remove", "whole"),
    "insert_attorney_stated_fact": ("add", "answer"),
    # Written by the first draft's writer from the matter's records (``unit_writer``).
    "answer_from_records": ("replace", "answer"),  # its add check is write_asks', which lets a marker be filled
    "rewrite_answer": ("replace", "answer"),
}
MODES = ("add", "replace", "remove")
PARTS = ("objections", "answer", "whole")
#: The email's instruction acts (``revise/instructions.ACTS``) as ask kinds.
ACT_KINDS = {
    "use_phrase": "swap_stock_phrase",
    "add_objection": "add_objection",
    "remove_objection": "remove_objection",
    "remove_sentence": "remove_sentence",
    "add_fact": "insert_attorney_stated_fact",
    "answer_from_records": "answer_from_records",
    "rewrite_answer": "rewrite_answer",
}


def asks(why_changed: dict[str, list[str]], instructions: Any, facts: list[dict[str, str]]) -> dict[str, list[str]]:
    """Each changed response's ask kinds, from what changed it: a firm rule, the
    other side's letter or a proposed objection taken is a whole-document rule;
    the email is the acts of its instructions naming the response, and a fact
    the attorney stated. An email change no instruction names is a rule's
    (``replace``, the mode with no sentence check)."""
    stated = {str(f["number"]) for f in facts}
    out: dict[str, list[str]] = {}
    for n, sources in why_changed.items():
        kinds: set[str] = set()
        for s in sources:
            if s != "email":
                kinds.add("whole_document_rule")
                continue
            acts = {i.act for i in instructions if i.source == "email" and n in i.numbers}
            kinds |= {ACT_KINDS.get(a, "whole_document_rule") for a in acts}
            kinds |= {"insert_attorney_stated_fact"} if n in stated else set()
            kinds |= set() if acts or n in stated else {"whole_document_rule"}
        out[n] = sorted(kinds)
    return out


def mode(kinds: set[str]) -> str:
    """The one mode a part changed by ``kinds`` is held to: ``add`` or ``remove``
    only when every kind is; else ``replace``. An unknown kind is ``replace``,
    the mode with no sentence check, never a guess at a stricter one."""
    modes = {ASK_KINDS[k][0] if k in ASK_KINDS else "replace" for k in kinds}
    return next(iter(modes)) if len(modes) == 1 else "replace"


# ---- the one ending ----------------------------------------------------------------------------
HELD = "held_for_smd"
#: Why a change was held, closed. ``region_change``: it asks a change to a
#: fixed part (caption, signature, proof of service); ``structure_change``: the
#: file's responses are not the ones named or served (a number the file does
#: not have, numbered other than served, a request restated other than
#: served); ``unread``: the file, or a part to change, does not read (Word's
#: tracked changes in it); ``over_cap``: the change costs more than the job's
#: cap; ``staff_edit``: the change would lose a sentence staff saved mid-job;
#: ``check_failed``: an answer written from the records failed its check twice;
#: ``revise_base_moved``: a document was saved again after the job read it,
#: found just before the first upload (``set_run._base_moved``); ``stage_left``:
#: the firm-rules stage left a response the request or the other side's letter
#: asked to change; ``objection_not_in_book``: such an objection that neither the
#: firm's book nor a firm rule's phrase has words for (``book_run.stage_left``).
#: What a firm RULE asked is never held: it is named in the notes (rule keeper R1).
HOLDS = (
    "region_change",
    "structure_change",
    "unread",
    "over_cap",
    "staff_edit",
    "check_failed",
    "revise_base_moved",
    "stage_left",
    "objection_not_in_book",
)
#: The instructions reader's words for a response number no document in scope has.
NOT_IN_FILE = "is in no document in scope"
#: A fixed part an ask names when it names no response.
_REGION = re.compile(
    r"(?i)\b(?:caption|signature|sign(?:ing|ature)?\s+block|signed\s+by|proof\s+of\s+service|verification"
    r"|declaration|title\s+page|footer|header|page\s+numbers?|closing|dated?\s+line|general\s+objections"
    r"|preliminary\s+statement)\b"
)


class Held(DraftingFailed):
    """The hold, its reason and why kept, so a resume that already filed some
    documents can say which (``set_run._plan``)."""

    def __init__(self, reason: str, why: str, filed: tuple[str, ...] = (), maybe: tuple[str, ...] = ()) -> None:
        self.reason, self.why, self.filed, self.maybe = reason, why, filed, maybe
        said = [f"already filed before this stop: {', '.join(filed)}"] if filed else []
        said += [f"may have been filed (sent, not read back): {', '.join(maybe)}"] if maybe else []
        tail = f"; {'; '.join(said)}; nothing more was filed" if said else "; nothing was filed"
        super().__init__(f"{HELD}: {reason}: {why}"[: max(0, 480 - len(tail))] + tail)


def held(reason: str, why: str, filed: tuple[str, ...] = (), maybe: tuple[str, ...] = ()) -> Held:
    """The job's one hold ending: nothing (more) filed, SMD finishes it, the
    firm told nothing new. ``filed``: the documents a resumed job filed and
    read back before; ``maybe``: those it sent but never read back."""
    if reason not in HOLDS:
        raise ValueError(f"unexpected hold reason {reason!r}")
    return Held(reason, why, filed, maybe)


def region_asked(quote: str, numbers: tuple[str, ...]) -> bool:
    """An ask naming no response that names a fixed part of the paper."""
    return not numbers and bool(_REGION.search(quote))


def _fold(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text).casefold().split())


def restated(doc: Document, r: Response) -> str:
    """Response ``r``'s request as restated, its label line's label off."""
    words = plain(" ".join(plain(doc.blocks[i]) for i in r.request))
    m = _HEAD.match(words)
    return (m.group(4) if m else words).strip()


def notes_blocks(doc: Document) -> list[int]:
    """The blocks of the paper's notes for the attorney (its title among
    ``vocab.TITLES["notes"]``) to the next attachment's title or the end: the
    one part outside the responses a change writes again (``carry.notes_edits``)."""
    from . import vocab

    mine = {i for r in doc.responses for i in [r.head, *r.body, *r.request]}
    out: list[int] = []
    for i, b in enumerate(doc.blocks):
        region = None if i in mine else vocab.title_region(plain(b))
        if out and region is not None and region != "notes":
            break
        if out or region == "notes":
            out.append(i)
    return out


def restated_as_served(doc: Document, served: dict[int, str], numbers: list[str]) -> list[str]:
    """The numbers among ``numbers`` whose request the file restates other than
    as served (case, spacing and punctuation aside). A response that restates no
    request, or a number the served set does not have, is not compared."""
    by = doc.by_number()
    out = []
    for n in numbers:
        r = by.get(n)
        if r is None or not r.request or not n.isdigit() or int(n) not in served:
            continue
        if _fold(restated(doc, r)) != _fold(served[int(n)]):
            out.append(n)
    return out


__all__ = [
    "ACT_KINDS",
    "ASK_KINDS",
    "EXHIBIT_UNRESOLVED",
    "HELD",
    "HOLDS",
    "Held",
    "MODES",
    "PARTS",
    "Document",
    "Exhibit",
    "Index",
    "Response",
    "ResponsesUnread",
    "changed",
    "fill",
    "has_slot",
    "head",
    "held",
    "label_match",
    "asks",
    "mode",
    "notes_blocks",
    "numbered_as_served",
    "plain",
    "read",
    "region_asked",
    "restated",
    "restated_as_served",
    "title_key",
]
