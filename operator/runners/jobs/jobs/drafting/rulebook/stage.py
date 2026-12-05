"""The firm-rules stage: read the rules into clauses, decide each item, write
the firm's words by code, check again (design C).

``run`` for a response document, drafted (``first_draft``) or filed (``revise``):

1. the job's frozen rules for the document's set type (``firm_wording.rules_for``); none, the document as given;
2. the rule read (``reading.read``: one call per job, cached), the book grown by the rules' words;
3. the clauses for this document: standing, of its type, an act code makes; plus the
   request's own instructions (``StageDoc.instructions``) for their numbers only;
4. the grid (``grid.ask``: one call per document, cached) for judged clauses;
   ``always`` clauses decided by code for every item;
5. the makers (``makers.py``), one cell at a time on the document's own
   blocks; a ground with no book sentence is left (``phrase_missing``), never
   written: an objection is only the firm's book words or a rule's phrase (r22);
   a removal cuts only words the rule asked to cut (``parts.asked``);
6. the check again: every sentence made is in its response, every sentence
   removed is gone; then, when the firm switched it on, the finished document
   against every rule code did not make (``check.py``).

Nothing here halts a request over a firm rule (rule keeper R1, 2026-12-04):
what the stage cannot do is LEFT, the response as given, the notes naming it
(:data:`NOTES`, ``left_notes``), never model text. Rules not read, a grid
refused, a clause in conflict, a removal sharing its sentence, and a recheck
miss (then the WHOLE document as given) are the ``left_notes.CODES``. A row
the request or a letter asked still holds the job (``book_run.stage_left``).

A propounded set is checked, never written (``sets_check``), its findings for
the set lane's repair; its refused rule read still stops it (no notes there).
The result is kept at ``<data>/rulebook/<doc key>.json`` for the lane's notes.
"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any, Iterable

from ... import firm_wording
from ..endings import FIRM_MESSAGES
from ..paper import target as tg
from . import book as book_mod, check, grid, left_notes, makers, parts as parts_mod, reading, sets_check
from .book import Book
from .types import (
    ITEM_WORD,
    MADE,
    MODES,
    SET_DOC,
    Applied,
    Cell,
    Clause,
    Fresh,
    Left,
    Part,
    StageDoc,
    StageJob,
    StageResult,
)

DIR = "rulebook"
#: The notes line for each outcome, by code. ``{item}`` is the response number,
#: ``{by}`` where the clause came from (:func:`by`).
NOTES: dict[str, str] = {
    "add_objection": "Response {item}: the firm's objection added, {by}.",
    "use_phrase": "Response {item}: the firm's wording used, {by}.",
    "remove_part": "Response {item}: a sentence removed, {by}.",
    "phrase_missing": (
        "Response {item}: left as drafted; the firm's standard wording has no sentence for this objection."
    ),
    makers.EXHIBIT: "Response " + FIRM_MESSAGES["exhibit_unresolved"],
    makers.NO_TRANSITION: (
        "Response {item}: not changed ({by}); the response has no transition and the firm's standard wording has none."
    ),
    makers.NO_PARAGRAPH: "Response {item}: not changed ({by}); the response has no sentence to place it by.",
    makers.EMPTIES: "Response {item}: not changed ({by}); removing the sentence would leave a paragraph empty.",
}
#: Where a clause that is not a recorded rule came from (``Instruction.source``).
ASKED_BY = {"email": "as the request asks", "letter": "as the other side's letter asks"}


def source(c: Clause) -> str:
    """``rule:<id>``, ``email`` or ``letter``: what an Applied or Left names."""
    return c.rule if c.rule in ASKED_BY or c.rule.startswith("rule:") else f"rule:{c.rule}"


def by(c: Clause) -> str:
    return ASKED_BY.get(c.rule) or f"by rule {c.rule.removeprefix('rule:')}"


def frozen(data: Path, set_type: str | None) -> list[dict[str, Any]]:
    """The job's frozen rules that bind a document of ``set_type``
    (``firm_wording.rules_for``): a rule scoped to other set types never
    reaches this document."""
    return firm_wording.rules_for(data, set_type or None)


def _set_type(doc: StageDoc, read: str | None) -> str | None:
    """The set type a document's rules are chosen by: the plan's, the one its
    compose used (``StageDoc.hint``: the unit's variant on a first draft, the
    delivered set type on a revision); what its headings read only when the
    plan names none."""
    return doc.hint or read or None


#: An instruction's act (``revise/instructions.ACTS``) as the clause act code makes.
INSTRUCTION_ACTS = {
    "add_objection": "add_objection",
    "use_phrase": "use_phrase",
    "remove_objection": "remove_part",
    "remove_sentence": "remove_part",
}


def _instructions(doc: StageDoc, dtype: str, book: Book) -> list[Clause]:
    """The request's own instructions for this document, as clauses for their
    numbers only. An instruction for another document type, with no number, or
    of an act code does not make here (``add_fact``) is not one."""
    out = []
    for n, ins in enumerate(doc.instructions, 1):
        act = INSTRUCTION_ACTS.get(ins.act, "")
        kind = SET_DOC.get(ins.doc_type, ins.doc_type)
        if not act or (kind and kind != dtype) or not ins.numbers:
            continue
        keys = tuple(k for k in ins.keys if k in book.entries)
        numbers = tuple(str(x) for x in ins.numbers)
        grounds = ins.grounds if act == "add_objection" else ()
        out.append(Clause(ins.source, n, ins.quote, True, (dtype,), act, keys, grounds, "numbers", numbers))
    return out


def _decided(c: Clause, book: Book) -> bool:
    """A clause code makes with no judgment: ``always`` or ``numbers``, and an
    objection or a removal by book key, or one phrase that names no exhibit."""
    if c.when == "judged":
        return False
    if c.act == "use_phrase":
        return len(c.keys) == 1 and "{exhibit}" not in book.entries[c.keys[0]].text
    if c.act == "remove_part":
        return bool(c.keys)
    return bool(c.keys or c.grounds)


def _makeable(c: Clause) -> bool:
    """A clause code has something to write or remove for: an objection with a
    key or a ground, a phrase with a key; a removal names its sentences in the grid."""
    return c.act == "remove_part" or bool(c.keys if c.act == "use_phrase" else c.keys or c.grounds)


def _unkeyed(c: Clause, book: Book) -> tuple[str, ...]:
    named = {n.casefold() for k in c.keys if k in book.entries for n in book.entries[k].names}
    return tuple(g for g in c.grounds if g not in named)


def _code_cells(clauses: list[Clause], items: list[str], book: Book) -> list[Cell]:
    return [
        Cell(i, c.id, "apply", c.keys, _unkeyed(c, book))
        for c in clauses
        for i in items
        if not c.numbers or i in c.numbers
    ]


class _Doc:
    """The document being made: its reader's structure over blocks that change."""

    def __init__(self, md: str, hint: str | None, book: Book) -> None:
        self.base = tg.read(md, hint)
        self.blocks = list(self.base.blocks)
        self.book = book

    @property
    def doc(self) -> tg.Document:
        return tg.Document(self.blocks, self.base.responses, self.base.index, self.base.notes)

    def own(self, item: str) -> tuple[Part, ...]:
        d = self.doc
        return parts_mod.item_parts(d, d.by_number()[item], self.book)


class _Make:
    def __init__(self, d: _Doc, word: str) -> None:
        self.d, self.word = d, word
        self.applied: list[Applied] = []
        self.left: list[Left] = []
        self.notes: list[str] = []
        self.expect: list[tuple[str, str, bool]] = []
        self.removes: set[tuple[str, str]] = set()
        #: Responses whose transition left leading into nothing was cut: each must not end on one.
        self.tails: list[str] = []
        #: Every (item, key) a write asked for, written or already there.
        self.writes: list[tuple[str, str]] = []
        #: The notes lines of what was left: all that stays true when the document goes back as given.
        self.kept: list[str] = []
        #: Every (item, key) one rule writes and another removes (``recheck``).
        self.clash: set[tuple[str, str]] = set()

    def _done(
        self, c: Clause, item: str, key: str, how: str, sentence: str, present: bool, checked: bool = True
    ) -> None:
        self.applied.append(Applied(source(c), item, key))
        self.notes.append(NOTES[how].format(item=item, by=by(c)))
        if checked:
            self.expect.append((item, sentence, present))

    def _leave(self, c: Clause, item: str, reason: str) -> None:
        self.left.append(Left(source(c), item, reason))
        if reason in NOTES and not left_notes.worded(reason, source(c)):  # the rest: per rule, ``left_notes``
            self.notes.append(NOTES[reason].format(item=item, by=by(c)))
            self.kept.append(self.notes[-1])

    def _land(self, c: Clause, cell: Cell, key: str, got: tuple[list[str], str], sentence: str, how: str) -> None:
        blocks, why = got
        if why in ("", makers.ALREADY):
            self.writes.append((cell.item, key))
        if why == makers.ALREADY:
            return
        if why:
            self._leave(c, cell.item, why)
            return
        self.d.blocks = blocks
        self._done(c, cell.item, key, how, sentence, True)

    def cell(self, c: Clause, cell: Cell) -> None:
        book, d = self.d.book, self.d
        if c.act == "remove_part":
            self.removes |= {(cell.item, k) for k in cell.keys}
            self._remove(c, cell)
            return
        for key in cell.keys:
            sentence, why = makers.words(book, key, self.word, d.doc, cell.exhibits)
            if why:
                self._leave(c, cell.item, why)
                continue
            if c.act == "use_phrase":
                got = makers.put(d.blocks, d.own(cell.item), sentence, cell.sentences)
            else:
                got = makers.add(d.blocks, d.own(cell.item), sentence, book, book.entries[key].names)
            self._land(c, cell, key, got, sentence, c.act)
        for _g in cell.grounds:  # no book sentence: left, never written (the job holds, ``book_run.stage_left``)
            self._leave(c, cell.item, "phrase_missing")

    def _shared(self, c: Clause, cell: Cell) -> None:
        """Left: the sentence also says something the rule did not ask to cut."""
        self._leave(c, cell.item, left_notes.SHARED)
        self.removes -= {(cell.item, k) for k in cell.keys}  # left, so never rechecked as gone

    def _remove(self, c: Clause, cell: Cell) -> None:
        """Cut what ``cell`` removes: the sentences the grid named, else every
        part carrying one of its keys or saying one of their entries' words
        (``parts.spoken``: inside a longer entry's run too, so the answer alone
        goes out of "transition + answer"); then the transition left leading
        into nothing. Nothing of it there: the response complies."""
        book, d = self.d.book, self.d
        own = d.own(cell.item)
        pieces: list[Part] = []
        texts = [book.entries[k].text for k in {*cell.keys, *c.keys} if k in book.entries]
        whole = {h for t in texts for h in parts_mod.spoken(own, t)}
        if cell.sentences:
            gone = {h for s in cell.sentences for h in parts_mod.holds(own, s)}
        else:
            texts = [book.entries[k].text for k in cell.keys if k in book.entries]
            gone = {p for p in own if p.key and p.key in cell.keys}
            gone |= {h for t in texts for h in parts_mod.spoken(own, t)}
            leads = [
                book.entries[k].text for k in cell.keys if k in book.entries and book.entries[k].kind == "transition"
            ]
            pieces = parts_mod.pieces(tuple(p for p in own if p not in gone), texts, leads)
        if not gone and not pieces:  # nothing to cut; words of the entry inside a longer sentence are not "complies"
            if any(book_mod.Said([p.text for p in own]).spans(t.rstrip(" .;")) for t in texts):
                self._shared(c, cell)  # review R1-5: "<objection>, and will produce ..." said nothing
            return
        ks = frozenset({*cell.keys, *c.keys})
        cut = parts_mod.asked(sorted(gone, key=lambda p: (p.block, p.at)), whole | set(pieces), c.quote, ks)
        tail = parts_mod.dangling(own, gone & set(cut or ()))
        if cut is None or (tail is not None and not parts_mod.trails(tail, whole, ks)):
            self._shared(c, cell)  # it would cut words the rule did not ask to cut
            return
        gone = set(cut)
        blocks, why = makers.cut_parts(d.blocks, [*gone, *pieces, tail]) if tail else (d.blocks, makers.EMPTIES)
        if tail and not why:
            self.tails.append(cell.item)
        else:  # nothing left dangling, or cutting it too would leave a paragraph empty
            tail = None
            blocks, why = makers.cut_parts(d.blocks, [*gone, *pieces])
        if why:
            self._leave(c, cell.item, why)
            return
        d.blocks = blocks
        # A sentence the grid named is checked gone by its text; a removal by key by
        # its entry's words (``_residue``); the transition left leading into nothing
        # by where it stood (``tails``), never by its text, which an earlier
        # transition the response keeps may share.
        for p in sorted([*gone, *pieces], key=lambda p: (p.block, p.at)):
            self._done(c, cell.item, "", "remove_part", p.text, False, checked=bool(cell.sentences))
        if tail:
            self._done(c, cell.item, "", "remove_part", tail.text, False, checked=False)

    def recheck(self) -> list[str]:
        """What the made document does not hold that the makers wrote, or still
        holds that they removed, and every part one rule wrote that another
        removes on the same response, whichever ran first: the clauses' order
        never decides between two of the firm's rules."""
        out = []
        for item, sentence, present in self.expect:
            if bool(parts_mod.runs(self.d.own(item), sentence)) != present:
                out.append(f"response {item}: {'missing' if present else 'still holds'} {sentence[:80]!r}")
        for item, key in dict.fromkeys(self.writes):
            if (item, key) in self.removes:
                self.clash.add((item, key))
                out.append(f"response {item}: one rule writes {key!r} and another removes it")
        for item in dict.fromkeys(self.tails):
            if parts_mod.ends_open(self.d.own(item)):
                out.append(f"response {item}: still ends leading into words a rule removed")
        return out + self._residue()

    def undone(self, cells: list[Cell], by_id: dict[str, Clause]) -> list[Left]:
        """Every (rule, response) asked, once the document goes back as given
        after a recheck miss: ``rule_unmet_conflict`` where one rule writes
        what another removes, ``rule_unmet_recheck`` for the rest."""
        out = []
        for cell in cells:
            clash = any((cell.item, k) in self.clash for k in cell.keys)
            code = left_notes.UNMET_CONFLICT if clash else left_notes.UNMET_RECHECK
            out.append(Left(source(by_id[cell.clause]), cell.item, code))
        return list(dict.fromkeys(out))

    def _residue(self) -> list[str]:
        """Every removed entry whose words are still in the response, read as one
        text across its sentences and paragraphs: a removal is proven by the
        words being gone, never by which part carried the key (a sentence the
        reader did not split, or an entry split over two paragraphs, still
        carries them)."""
        out = []
        keys: dict[str, list[str]] = {}
        for item, key in sorted(self.removes):
            keys.setdefault(item, []).append(key)
        for item, removed in keys.items():
            said = book_mod.Said([p.text for p in self.d.own(item)])
            for key in removed:
                entry = self.d.book.entries.get(key)
                if entry is not None and said.spans(entry.text):
                    out.append(f"response {item}: still holds the words of {key!r}, which a rule removes")
        return out


def _clauses(
    job: StageJob, doc: StageDoc, rules: list[dict[str, Any]], dtype: str
) -> tuple[list[Clause], Book, list[Left]]:
    """The clauses for this document and the book, and the row left when the
    rules could not be read: then the request's own instructions only, on the
    firm's book as authored (rule keeper R1: no rule halts the request)."""
    got = _read_rules(job, rules, quiet=True)
    if got is None:
        book = book_mod.load(job.firm) or Book()
        return _instructions(doc, dtype, book), book, [Left("rule:*", "", left_notes.UNCHECKED_READ)]
    clauses, book = got
    mine = [c for c in clauses if c.standing and c.act in MADE and dtype in c.doc_types and _makeable(c)]
    return mine + _instructions(doc, dtype, book), book, []


def _cells(job: StageJob, doc: StageDoc, d: _Doc, clauses: list[Clause]) -> tuple[list[Cell], list[Left]]:
    """The cells to make, and what is left before any is made: each judged
    clause when the grid was refused (the decided ones are still made), each
    cell the grid found would contradict its response. Each refusal's whole
    problem list is kept beside the job (``reading.refused``)."""
    items = d.base.numbers
    decided = [c for c in clauses if _decided(c, d.book)]
    judged = [c for c in clauses if c not in decided]
    own = {i: d.own(i) for i in items}
    left: list[Left] = []
    try:
        cells = grid.ask(Path(job.data) / DIR, judged, d.base, own, d.book, job.ask)
    except grid.GridRefused as exc:
        why = f"rule_unchecked: the rule grid for document {doc.key} was refused"
        reading.refused(job.data, doc.key, why, exc.problems)
        cells, left = [], [Left(source(c), "", left_notes.UNCHECKED_GRID) for c in judged]
    by_id = {c.id: c for c in clauses}
    clash = [c for c in cells if c.state == "conflict"]
    if clash:
        why = [f"response {c.item} would contradict clause {c.clause}" for c in clash]
        reading.refused(job.data, f"{doc.key}-conflict", f"{left_notes.UNMET_CONFLICT}: document {doc.key}", why)
        left += [Left(source(by_id[c.clause]), c.item, left_notes.UNMET_CONFLICT) for c in clash]
    order = {c.id: n for n, c in enumerate(clauses)}
    out = _code_cells(decided, items, d.book) + [c for c in cells if c.state == "apply"]
    return sorted(out, key=lambda c: (items.index(c.item), order[c.clause])), left


def _keep(job: StageJob, doc: StageDoc, res: StageResult) -> None:
    p = Path(job.data) / DIR / f"{doc.key or 'doc'}.json"
    body = {
        "applied": [vars(a) for a in res.applied],
        "left": [vars(x) for x in res.left],
        "findings": [vars(f) for f in res.findings],
        "notes": list(res.notes),
    }
    reading.save(p, json.dumps(body, indent=1))


def _read_rules(job: StageJob, rules: list[dict[str, Any]], quiet: bool = False) -> tuple[list[Clause], Book] | None:
    """The rules read into clauses. Refused: the record kept, then the job's
    ending raised, or None when ``quiet`` (a response document goes on)."""
    try:
        return reading.read(job.data, rules, book_mod.load(job.firm) or Book(), job.ask, remember=quiet)
    except reading.ReadRefused as exc:
        why = "rule_unchecked: the firm's rules could not be read into clauses"
        err = reading.refused(job.data, "rules", why, exc.problems, exc.key() if quiet else None)
        if quiet:
            return None
        raise err from None


def run(job: StageJob, doc: StageDoc) -> StageResult:
    """One document through the stage, a first draft or a revision alike.
    Unchanged with no frozen rule and no instruction, or for a document that
    reads as neither numbered responses nor a propounded set. A propounded set
    is checked only: its findings go back to the set lane (``sets_check``)."""
    if job.mode not in MODES or not (firm_wording.frozen(job.data) or doc.instructions):
        return StageResult(md=doc.md)
    try:
        base = tg.read(doc.md, doc.hint)
    except tg.ResponsesUnread:
        base = None
    if base is None or not base.responses:
        set_type, reqs = sets_check.requests(doc.md)
        rules = frozen(job.data, _set_type(doc, set_type))
        if not rules or not reqs:
            return StageResult(md=doc.md)
        res = sets_check.run(job.data, doc.md, (_read_rules(job, rules) or ([], Book()))[0], job.ask)
        _keep(job, doc, res)
        return res
    rules = frozen(job.data, _set_type(doc, base.set_type))
    if not (rules or doc.instructions):
        return StageResult(md=doc.md)
    return _responses(job, doc, rules, base)


def _responses(job: StageJob, doc: StageDoc, rules: list[dict[str, Any]], base: tg.Document) -> StageResult:
    """Responses, drafted or filed: read, grid, make, check again."""
    dtype = SET_DOC.get(base.set_type, "")
    if not dtype:
        return StageResult(md=doc.md)
    clauses, book, pre = _clauses(job, doc, rules, dtype)
    if not clauses:  # nothing for code to make; still checked once more (check.py)
        res = check.after(job, doc, StageResult(doc.md, left=tuple(pre)), rules, dtype)
        return _ended(job, doc, rules, res) if res.left or res.applied else StageResult(md=doc.md)
    d = _Doc(doc.md, doc.hint, book)
    cells, more = _cells(job, doc, d, clauses)
    pre += more
    by_id = {c.id: c for c in clauses}
    make = _Make(d, ITEM_WORD[dtype])
    for cell in cells:
        make.cell(by_id[cell.clause], cell)
    off = make.recheck()
    if off:  # the WHOLE document as given, every (rule, response) asked named (rule keeper R1)
        reading.refused(job.data, f"{doc.key}-recheck", f"{left_notes.UNMET_RECHECK}: document {doc.key}", off)
        left = (*pre, *make.left, *make.undone(cells, by_id))
        return _ended(job, doc, rules, StageResult(doc.md, (), left, (), tuple(make.kept)))
    res = StageResult(d.doc.md, tuple(make.applied), (*pre, *make.left), (), tuple(make.notes))
    return _ended(job, doc, rules, check.after(job, doc, res, rules, dtype))  # then checked once more (check.py)


def _ended(job: StageJob, doc: StageDoc, rules: list[dict[str, Any]], res: StageResult) -> StageResult:
    """``res`` with a line per rule for what it left that ``left_notes`` words, kept."""
    rows = [(x.item, x.reason, x.source) for x in res.left]
    extra = left_notes.lines(rows, {str(r["rule_id"]): r for r in rules})
    res = replace(res, notes=(*res.notes, *extra)) if extra else res
    _keep(job, doc, res)
    return res


def plan_chars(job: StageJob, docs: Iterable[StageDoc]) -> int:
    """The characters the stage would send for these documents, for the
    estimate before spend: the rule read when uncached, and per document its
    grid with the retry. A rule not yet read counts as one clause."""
    every = firm_wording.frozen(job.data) if job.mode in MODES else []
    if not every:
        return 0
    book = book_mod.load(job.firm) or Book()
    types: list[str | None] = [None]  # an unscoped rule is read whatever the documents are
    total = 0
    for doc in docs:
        try:
            base = tg.read(doc.md, doc.hint)
        except tg.ResponsesUnread:
            types.append(_set_type(doc, sets_check.requests(doc.md)[0]))
            continue
        types.append(_set_type(doc, base.set_type))
        rules = frozen(job.data, types[-1])
        stand_in = [Clause(str(r["rule_id"]), 1, reading.rule_text(r), True, (), "add_objection") for r in rules]
        total += (grid.plan_chars(stand_in, base, book) + check.plan_chars(job, rules, base)) if rules else 0
    kind = (firm_wording.record(job.data) or {}).get("kind")
    read = [r for r in every if any(firm_wording.covers(r, kind, t) for t in types)]
    return reading.plan_chars(read, book, Path(job.data)) + total


def fresh(data: Path, cls: str, facts: dict[str, Any]) -> Fresh:
    """The rule ids that moved since the job froze its rules; none yet (no
    mid-job refreeze, the approved plan)."""
    del data, cls, facts
    return Fresh()
