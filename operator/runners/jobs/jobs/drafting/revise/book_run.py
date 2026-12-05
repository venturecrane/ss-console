"""A set revision with the firm's rules applied by the firm-rules stage
(``rulebook``): the path ``ReviseSetRun`` takes when the firm's
``phrase_book`` lists the ``revise`` stage. Off, nothing here runs and the
revision is today's (``rules.py``: quoted words only).

On, per job:

1. the attorney's own instructions read once from his email and checked
   (``instructions.py``); a refusal fails the job, nothing filed;
2. per document in scope, the stage applies the rules in force and those
   instructions (``rulebook.stage.run``), returning the document's markdown and
   which response each rule or instruction was applied to;
3. code then settles the candidate-objection markers a rule or instruction
   names (``markers.py``), writes the facts the attorney stated, per attorney,
   and keeps the Index of Exhibits true to the responses (``index_fix.py``), in
   the document or in its paired index file;
4. each document is edited paragraph by paragraph in the filed file and proven
   (``carry.prove``): only responses a rule, instruction, marker or fact
   names change, each within its ask's mode, every other part as filed;
5. the notes say per document what changed and why, and what was left and
   why (``notes_book.py``), and when the delivery carries attorney notes they
   are filed as a new version too.

Every model answer goes through the job's doorway, so the $0 rehearsal replays
the same calls from recordings.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import re
from pathlib import Path
from typing import Any, Iterator

from ... import firm_wording
from ...demand import deliver
from .. import served
from ..outcome import DraftingFailed, DraftingHold
from ..rulebook import book as book_mod, hook as rule_hook, left_notes, reading as rule_reading, stage as rule_stage
from ..rulebook.types import SET_DOC, Applied, Finding, Instruction, Left, StageDoc, StageJob, StageResult
from ..paper import carry, target as tg
from . import exhibits_run, fetch_filed, index_fix, instructions as ins_mod, markers, notes_book, prior as prior_mod
from . import instructions_replay as replay, set_units as su, staff_kept, write_asks

INSTRUCTIONS = "instructions.json"
STAGE_FILE = "stage.json"
#: The stage's reason for an objection the firm's book has no sentence for (``rule_stage.NOTES``).
PHRASE_MISSING = "phrase_missing"
INDEX_PLAN = "index-plan.json"
NOTES_DIR = "notes"
#: Why a response changed when the change is a proposed objection taken.
MARKER_SOURCE = "marker"
#: The delivered ending of a request some of whose changes no standard change
#: writes: the rest are made and filed, these are SMD's (``endings``).
LEFT = "revise_item_left"


def on(run: Any) -> bool:
    return rule_hook.enabled(run.firm, "revise")


def book(run: Any) -> Any:
    """The firm's phrase book; a firm that switched the stage on with no
    readable book is our configuration's fault, never a silent old path."""
    try:
        got = book_mod.load(run.firm)
    except (book_mod.BookError, OSError, KeyError) as exc:
        raise DraftingFailed(f"config_missing: the firm's phrase book cannot be read: {exc}"[:300]) from None
    if got is None:
        raise DraftingFailed("config_missing: the revise stage is on and the firm has no phrase book")
    return got


def _job(run: Any) -> StageJob:
    return StageJob(
        data=run.data,
        firm=run.firm,
        ask=run._ask(run.firm.model("audit")),
        log=run.log,
        request_text=str(run.job.request_text or ""),
        mode="revise",
    )


def _docs(run: Any) -> list[ins_mod.Doc]:
    return [
        ins_mod.Doc(f"{k:02d}", run._ujson(k, "base.json")["set_type"], tuple(run._ujson(k, "base.json")["numbers"]))
        for k in run._scoped()
    ]


def _stage_doc(run: Any, k: int, read: ins_mod.Read) -> StageDoc:
    base = run._ujson(k, "base.json")
    return StageDoc(
        key=f"{k:02d}",
        md=(run._udir(k) / "base.md").read_text(encoding="utf-8") + _paired_index(run, k),
        doc_type=base["set_type"],
        hint=run._hint(k),
        instructions=read.instructions.get(f"{k:02d}", ()),
    )


def _paired_index(run: Any, k: int) -> str:
    """The Index of Exhibits of the index file paired with production document
    ``k``, as an index region after its responses, so the stage names exhibit
    letters from it (4 of 7 real requests filed the index as its own file,
    2026-11-23). Only the stage reads it: the filed document is built from its
    own base (``render``), so the region never reaches the file."""
    for j in range(len(run.units)):
        b = run._ujson(j, "base.json") or {}
        if b.get("index") and b.get("paired") == k:
            doc = tg.read((run._udir(j) / "base.md").read_text(encoding="utf-8"))
            if doc.index is not None:
                lines = [doc.blocks[i] for i in doc.index.blocks]
                return "\n" + "\n\n".join(["INDEX OF EXHIBITS", *lines]) + "\n"
    return exhibits_run.region(run, k)  # no index filed: the exhibits this revision built, if any


def _read(run: Any) -> ins_mod.Read:
    return ins_mod.Read.from_dict(run._json(INSTRUCTIONS))


# ---- revise-rules / revise-base / revise-estimate -----------------------------------
def pair_indexes(run: Any) -> None:
    """Each index file paired with the request's one production document."""
    bases = [run._ujson(k, "base.json") for k in range(len(run.units))]
    for k, b in enumerate(bases):
        if not b.get("index"):
            continue
        j, why = index_fix.pair(bases, k)
        if j is None:
            raise DraftingFailed(f"{why}; nothing was filed")
        run._uwrite(k, "base.json", {**b, "paired": j})


def estimate(run: Any) -> int:
    docs = [_stage_doc(run, k, ins_mod.Read({})) for k in run._scoped()]
    asks = ins_mod.plan_chars(str(run.job.request_text or ""), _docs(run), book(run))
    return rule_stage.plan_chars(_job(run), docs) + asks


# ---- revise-values ---------------------------------------------------------------------
def values(run: Any) -> None:
    bk = book(run)
    if not (run.data / INSTRUCTIONS).is_file():
        try:
            got = ins_mod.read(str(run.job.request_text or ""), _docs(run), bk, run._ask(run.firm.model("audit")))
        except ins_mod.InstructionsRefused as exc:
            replay.keep(run.data / replay.REFUSED, str(run.job.request_text or ""), _docs(run), exc)
            got = _doable(exc)
        _structure(run, got)
        run._write(INSTRUCTIONS, got.to_dict())
    read = _read(run)
    write_asks.precheck(run)  # a write with no records holds before the stage or any write is paid ($0)
    for k in run._scoped():
        if firm_checked(run._ujson(k, STAGE_FILE)):
            continue  # a resume: this document went through the stage already, under this check
        _stage_unit(run, k, read)
    stage_left(run)  # a change the stage could not make holds before any write is paid
    write_asks.price(run, lambda k: staged(run, k)[:2])  # after every stage, before the first write


def stage_left(run: Any) -> None:
    """Hold when the stage left a response the REQUEST or the other side's
    LETTER asked to change: a set filed without what the attorney asked is a
    wrong document (2026-12-02). An objection the firm's book has no sentence
    for is ``objection_not_in_book``, named by document and number: an added
    objection is only ever the book's words or a firm rule's phrase, and SMD
    finishes the rest. Any other change left (an exhibit the index cannot
    name, no place to put it) is ``stage_left``. Nothing is filed. Also
    checked again before the first upload (``set_run._plan``), after any
    rebase ran the stage again. What a firm RULE asked and the stage left
    holds nothing: it is filed as given and named in the notes (rule keeper
    R1, 2026-12-04; ``rule_rows``)."""
    missing, other = [], []
    for k in run._scoped():
        left = [
            x for x in (run._ujson(k, STAGE_FILE) or {}).get("left") or [] if not left_notes.firm(x.get("source", ""))
        ]
        missing += [
            f"unit {k:02d} No. {n}"
            for n in dict.fromkeys(str(x["item"]) for x in left if x["reason"] == PHRASE_MISSING)
        ]
        rest = [x for x in left if x["reason"] != PHRASE_MISSING]
        if rest:
            items = ", ".join(dict.fromkeys(str(x["item"]) for x in rest))
            why = ", ".join(dict.fromkeys(str(x["reason"]) for x in rest))
            other.append(f"unit {k:02d} response(s) {items} ({why})")
    if missing:
        raise tg.held("objection_not_in_book", "; ".join(missing))
    if other:
        raise tg.held("stage_left", "; ".join(other))


def rule_rows(run: Any) -> list[tuple[str, str, str, str]]:
    """Every firm-rule row the stage left, as (document, item, reason, source),
    for the delivered reason (``left_notes.reason``)."""
    out = []
    for k in run._scoped():
        for x in (run._ujson(k, STAGE_FILE) or {}).get("left") or []:
            out.append((f"unit {k:02d}", str(x["item"]), str(x["reason"]), str(x.get("source", ""))))
    return out + exhibits_run.refused(run)  # a letter with no built file: that response as filed


def _doable(exc: ins_mod.InstructionsRefused) -> ins_mod.Read:
    """A request some of whose changes no standard change writes: the changes
    code can make go ahead, and the rest are SMD's (``LEFT``, ``left_reason``).
    A read refused outright, or one with nothing code can make, files nothing."""
    if isinstance(exc, ins_mod.InstructionsLeft):
        _region(exc.read)
        if any(exc.read.instructions.values()) or exc.read.facts:
            return exc.read
        what = "the request asks changes no standard change writes, so none was filed"
    elif _only_missing(exc.problems):
        raise tg.held("structure_change", "the request names a response no document in scope has")
    else:
        what = "the instructions in the request could not be read so that every response it names is accounted for"
    raise DraftingFailed(f"revise_unchecked: {what}: {exc}"[:480])


#: The instructions reader's words for a response, or a series, no document in scope has.
_MISSING = re.compile(r"(?:response|the) (\S+?)(?: series)? " + re.escape(tg.NOT_IN_FILE))
#: Its words for a number the email names that no kept instruction covers (``instructions.uncovered``).
_UNCOVERED = re.compile(r"the email names response\(s\) (.+?) in words no instruction kept")


def _only_missing(problems: list[str]) -> bool:
    """A read kept back ONLY by numbers the file does not have: each problem is
    one such number, or the email naming only such numbers. A read with any
    other problem stays unread (``revise_unchecked``, as today): the file's shape
    is never blamed for a read that failed for another reason."""
    missing = {m.group(1) for p in problems for m in _MISSING.finditer(p)}
    if not missing:
        return False
    for p in problems:
        if _MISSING.search(p):
            continue
        m = _UNCOVERED.search(p)
        named = {x.strip() for x in m.group(1).split(",")} if m else set()
        if not named or any(x not in missing and x.split(".")[0] not in missing for x in named):
            return False
    return True


def _region(read: ins_mod.Read) -> None:
    """A change asked of a fixed part of the paper (its caption, signature or
    proof of service): never made by code, never half filed."""
    if any(tg.region_asked(x.quote, x.numbers) for x in read.left):
        raise tg.held("region_change", "the request asks a change to a part of the paper no response holds")


def _structure(run: Any, read: ins_mod.Read) -> None:
    """Each response the request names restates its request as served: a
    file restating it otherwise is not the set the request is about."""
    records = su.prior_records(run.data)
    for k in run._scoped():
        named = [n for i in read.instructions.get(f"{k:02d}", ()) for n in i.numbers]
        named += [f.number for f in read.facts if f.unit == f"{k:02d}"]
        base = run._ujson(k, "base.json")
        text = su.served_text(records, base["name"], base["set_type"]) if named else None
        off = tg.restated_as_served(run._doc(k), served.numbered(text), named) if text else []
        if off:
            raise tg.held("structure_change", f"{base['name']} restates request(s) {', '.join(off)} other than served")


def _left(run: Any) -> tuple[ins_mod.Left, ...]:
    """The changes the request asks that code left for SMD (``_doable``)."""
    return _read(run).left if (run.data / INSTRUCTIONS).is_file() else ()


def left_reason(run: Any) -> str | None:
    """A delivered verdict's reason when changes were left for SMD (``LEFT``):
    their response numbers and why, never the email's words; None otherwise."""
    left = _left(run)
    if not left:
        return None
    said = [
        f"responses {', '.join(x.numbers)} ({x.why})" if x.numbers else f"no response named ({x.why})" for x in left
    ]
    return f"{LEFT}: {len(left)} change(s) the request asks are left for SMD: {'; '.join(said)}"[:480]


def firm_checked(raw: Any) -> bool:
    """A stage result or render record made under this release's firm's-words
    check (``rulebook.hook.FIRM_CHECK``, one figure for both lanes). One without
    it was made by a release before the check (an added objection could be a
    model's sentence, r22 2026-12-02): a resume runs the stage again
    (:func:`staged`, :func:`values`) and ``set_run._stale`` makes the unit again."""
    return isinstance(raw, dict) and raw.get("firm_check") == rule_hook.FIRM_CHECK


def _stage_unit(run: Any, k: int, read: Any) -> None:
    run._uwrite(k, STAGE_FILE, _result_to(rule_stage.run(_job(run), _stage_doc(run, k, read))))


def _result_to(res: StageResult) -> dict[str, Any]:
    return {
        "firm_check": rule_hook.FIRM_CHECK,
        "md": res.md,
        "applied": [vars(a) for a in res.applied],
        "left": [vars(x) for x in res.left],
        "findings": [vars(f) for f in res.findings],
        "notes": list(res.notes),
    }


def _result_from(raw: dict[str, Any]) -> StageResult:
    return StageResult(
        md=raw["md"],
        applied=tuple(Applied(**a) for a in raw.get("applied") or []),
        left=tuple(Left(**x) for x in raw.get("left") or []),
        findings=tuple(Finding(**f) for f in raw.get("findings") or []),
        notes=tuple(raw.get("notes") or []),
    )


# ---- revise-render ---------------------------------------------------------------------
def _stage_bodies(
    doc: tg.Document, res: StageResult, hint: str | None, why: dict[str, list[str]]
) -> dict[str, list[str]]:
    """The responses the stage changed, each only where it applied something."""
    try:
        got = tg.read(res.md, hint)
    except tg.ResponsesUnread as exc:
        raise su.Refused("revise_layout_lost", f"the firm-rules stage returned a document that does not read: {exc}")
    if got.numbers != doc.numbers:
        raise su.Refused("revise_layout_lost", "the firm-rules stage changed which responses the document has")
    applied: dict[str, list[str]] = {}
    for a in res.applied:
        applied.setdefault(str(a.item), []).append(a.source)
    out: dict[str, list[str]] = {}
    gb = got.by_number()
    for r in doc.responses:
        if tg.plain(doc.text_of(r)) == tg.plain(got.text_of(gb[r.number])):
            continue
        if r.number not in applied:
            raise su.Refused("revise_layout_lost", f"response {r.number} changed with nothing applied to it")
        out[r.number] = [got.blocks[i] for i in gb[r.number].editable]
        why.setdefault(r.number, []).extend(applied[r.number])
    return out


def _standing_grounds(run: Any, bk: Any, set_type: str, planned: str | None = None) -> set[str]:
    """The objection keys the firm's STANDING rules ask for in this kind of
    document, from the stage's own reading of them (``rule-read.json``): a
    rule's one-matter segment ("Response #9: add privacy") never reaches
    another response's marker. A rule the stage did not read names none."""
    # The rules of the set type the plan delivered (the one compose used), else the one read.
    rules = firm_wording.covering(run._rules_in_force(), run.cls, planned or set_type)
    if not rules:
        return set()
    try:
        clauses, grown = rule_reading.read(run.data, rules, bk, None)
    except rule_reading.ReadRefused:
        return set()
    dtype = SET_DOC.get(set_type, "")
    keys: set[str] = set()
    for c in clauses:
        if c.standing and c.act == "add_objection" and dtype in c.doc_types:
            keys |= set(c.keys) | markers.named_by(c.grounds, grown)
    return keys


def _allowed_keys(run: Any, bk: Any, ins: tuple[Instruction, ...], number: str, standing: set[str]) -> set[str]:
    keys = set(standing)
    for i in ins:
        if number in i.numbers and i.act == "add_objection":
            keys |= set(i.keys)
    return keys


def _settle(run: Any, k: int, doc: tg.Document, bodies: dict[str, list[str]], plan: dict[str, Any]) -> None:
    bk, st = book(run), run._ujson(k, "base.json")["set_type"]
    ins = _read(run).instructions.get(f"{k:02d}", ())
    planned = run._hint(k)  # the plan's set type, the one compose used
    standing = _standing_grounds(run, bk, st, planned)
    adopt_own = markers.adopts(firm_wording.covering(run._rules_in_force() or [], run.cls, planned or st))
    missing: list[str] = []
    for r in doc.responses:
        cur = bodies.get(r.number) or [doc.blocks[i] for i in r.editable]
        if not any(markers.spans(b) for b in cur):
            continue
        allowed = _allowed_keys(run, bk, ins, r.number, standing)
        new, done = markers.settle(r.number, cur, bk, st, allowed, adopt_own)
        for s in done:
            if s.left == markers.PHRASE_MISSING and adopt_own:
                missing.append(s.number)
            if s.left:
                plan["left"].append([s.number, s.left, s.ground[:80]])
            elif s.among or s.how == markers.BOOK_WORDS:  # which entry a ground matching several took
                plan.setdefault("marker_choices", []).append([s.number, s.key, s.how, list(s.among)])
        if new != cur:
            bodies[r.number] = new
            plan["why_changed"].setdefault(r.number, []).append(MARKER_SOURCE)
    if missing:
        # A firm rule asks the draft's candidate objections in and the book has
        # no words for these: never the draft's own sentence (r22, 2026-12-02).
        # Inside ``staged``: before the price and the first paid write.
        raise tg.held("objection_not_in_book", "; ".join(f"unit {k:02d} No. {n}" for n in dict.fromkeys(missing)))


def _facts(run: Any, k: int, doc: tg.Document, bodies: dict[str, list[str]], plan: dict[str, Any]) -> None:
    by = doc.by_number()
    for f in _read(run).facts:
        if f.unit != f"{k:02d}" or f.number not in by:
            continue
        cur = bodies.get(f.number) or [doc.blocks[i] for i in by[f.number].editable]
        if not cur or tg.plain(f.text) in tg.plain(" ".join(cur)):
            continue
        bodies[f.number] = [*cur[:-1], f"{cur[-1]} {f.text}"]
        plan["facts"].append({"number": f.number, "text": f.text})
        plan["why_changed"].setdefault(f.number, []).append("email")


def _index_target(run: Any, k: int, doc: tg.Document) -> tuple[int, tg.Document] | None:
    if doc.index is not None:
        return k, doc
    for j in range(len(run.units)):
        b = run._ujson(j, "base.json") or {}
        if b.get("index") and b.get("paired") == k:
            return j, tg.read((run._udir(j) / "base.md").read_text(encoding="utf-8"))
    return None


def staged(run: Any, k: int) -> tuple[tg.Document, dict[str, list[str]], dict[str, Any], Any]:
    """Unit ``k`` as the writes find it: the filed document, its responses as
    the firm-rules stage, the markers and the email's facts left them, the plan
    so far and the stage's result. ``render`` builds on it, and the whole-job
    price (``write_asks.price``) reads it before the first write. A stage
    result an earlier release kept (a job stopped between its stage and its
    render across a release) is made again here, and held as any other is."""
    readable(run, k)
    if not firm_checked(run._ujson(k, STAGE_FILE)):
        _stage_unit(run, k, _read(run))
        stage_left(run)
    doc = tg.read((run._udir(k) / "base.md").read_text(encoding="utf-8"), run._hint(k))
    res = _result_from(run._ujson(k, STAGE_FILE))
    plan: dict[str, Any] = {"why_changed": {}, "facts": [], "left": [], "index_did": []}
    plan["left"] += [[x.item, x.reason, x.source] for x in res.left]
    if k == run._scoped()[0]:  # each response a change was left on, named once in the notes
        plan["left"] += [[n, LEFT, ""] for n in dict.fromkeys(n for x in _left(run) for n in x.numbers)]
    with _refused(run, k):
        bodies = _stage_bodies(doc, res, run._hint(k), plan["why_changed"])
        exhibits_run.refuse(run, k, doc, bodies, plan, res.applied)  # a letter with no PDF: that response as filed
        _settle(run, k, doc, bodies, plan)
        _facts(run, k, doc, bodies, plan)
    return doc, bodies, plan, res


@contextlib.contextmanager
def _refused(run: Any, k: int) -> Iterator[None]:
    """A refusal of unit ``k`` as the job's failure: nothing filed."""
    try:
        yield
    except su.Refused as exc:
        raise DraftingFailed(f"{exc.code}: {run.units[k]['name']}: {exc.why}; nothing was filed") from None
    except ValueError as exc:  # the revised paragraphs no longer read as the same numbered responses
        raise DraftingFailed(f"revise_layout_lost: {run.units[k]['name']}: {exc}; nothing was filed"[:480]) from None


def render(run: Any, k: int) -> dict[str, Any]:
    """Unit ``k`` revised and proven; its plan and record in ``render.json``."""
    d, hint = run._udir(k), run._hint(k)
    doc, bodies, plan, res = staged(run, k)
    base_md = (d / "base.md").read_text(encoding="utf-8")
    with _refused(run, k):
        write_asks.apply(run, k, doc, bodies, plan)  # answers written from the records (one path, 3b)
        staff_kept.check(run, k, doc, bodies, plan)
        after = tg.read(carry.build(doc, bodies), hint)
        target = _index_target(run, k, doc)
        edits: dict[int, str] = {}
        if target is not None:
            change = index_fix.recompute(target[1], index_fix.produced(doc), index_fix.produced(after))
            plan["index_did"], plan["left"] = list(change.did), plan["left"] + [list(x) for x in change.left]
            if target[0] == k:
                edits = change.edits
            else:
                run._uwrite(target[0], INDEX_PLAN, {"edits": {str(i): t for i, t in change.edits.items()}})
        notes_at = _notes_edits(run, k, doc, plan) if bodies or edits else {}
        new_md = carry.build(doc, bodies, {**edits, **notes_at})
        if exhibits_run.active(run) == k:  # its Index is written from these responses (``exhibits_run.index``)
            (d / exhibits_run.FINAL).write_text(new_md, encoding="utf-8")
        plan["asks"] = tg.asks(plan["why_changed"], _read(run).instructions.get(f"{k:02d}", ()), plan["facts"])
        rec = carry.prove(
            base_md, d / "filed.docx", new_md, d / "out" / run.units[k]["name"], set(bodies),
            index_ok=bool(edits), cls=run.cls, fmt=run._fmt(), set_type=hint,
            modes={n: carry.need(set(x)) for n, x in plan["asks"].items()}, revised=_revised(run, k),
            notes_ok=bool(notes_at), firm=firm_words(run, k),
        )  # fmt: skip
    return _finish(run, k, {**plan, **rec, "notes_written": bool(notes_at)})


def firm_words(run: Any, k: int) -> carry.Firm:
    """The words a change may add as an objection: the firm's phrase book,
    filled with the response's own word for what it answers as the makers fill
    it (``types.ITEM_WORD``), the phrases of the rules in force
    (``rules.phrases``), and no others: never a sentence a model wrote
    (r22, 2026-12-02: the written-objection path was removed)."""
    from ..rulebook.book import bare
    from ..rulebook.types import ITEM_WORD
    from . import rules as rules_mod

    said = {bare(p) for r in run._rules_in_force() or [] for p in rules_mod.phrases(r)}
    dtype = SET_DOC.get(str((run._ujson(k, "base.json") or {}).get("set_type") or ""), "")
    return carry.Firm(book(run), frozenset(said), ITEM_WORD.get(dtype, ""))


def _notes_edits(run: Any, k: int, doc: tg.Document, plan: dict[str, Any]) -> dict[int, str]:
    """The paper's own notes for the attorney, written again from this change:
    the job's notes lines for this document (``notes_book.unit_lines``, the same
    writer as the notes file), above the notes as filed (``carry.notes_edits``)."""
    rules = {str(r["rule_id"]): r for r in run._rules_in_force() or []}
    return carry.notes_edits(doc, notes_book.unit_lines(run.units[k]["name"], plan, rules))


def render_index(run: Any, k: int) -> dict[str, Any]:
    """An index file: its lines as its paired production document's plan says."""
    d = run._udir(k)
    p = d / INDEX_PLAN
    edits = {int(i): t for i, t in json.loads(p.read_text(encoding="utf-8"))["edits"].items()} if p.is_file() else {}
    base_md = (d / "base.md").read_text(encoding="utf-8")
    try:
        unread = (run._ujson(k, "base.json") or {}).get("unread")
        if edits and unread:
            raise tg.held("unread", f"{run.units[k]['name']}: {unread}")
        new_md = carry.build(tg.read(base_md), {}, edits)
        rec = carry.prove(
            base_md, d / "filed.docx", new_md, d / "out" / run.units[k]["name"], set(),
            index_ok=True, cls=run.cls, fmt=run._fmt(), revised=_revised(run, k),
        )  # fmt: skip
    except su.Refused as exc:
        raise DraftingFailed(f"{exc.code}: {run.units[k]['name']}: {exc.why}; nothing was filed") from None
    did = [f"{len(edits)} line(s) brought into line with the production responses"] if edits else []
    paired = (run._ujson(k, "base.json") or {}).get("paired")
    if isinstance(paired, int):  # its lines follow that document's base (``set_run._stale``)
        rec["paired_base_sha256"] = (run._ujson(paired, "base.json") or {}).get("sha256")
    return _finish(run, k, {"why_changed": {}, "facts": [], "left": [], "index_did": did, **rec})


def readable(run: Any, k: int) -> None:
    """Unit ``k``'s base reads the same to both readers. A staff save read again
    mid-job (``set_run._rebase``) is not held by ``_base``: held here, before
    anything of it is made or filed."""
    unread = (run._ujson(k, "base.json") or {}).get("unread")
    if unread:
        raise tg.held("unread", f"{run.units[k]['name']}: {unread}")


def _revised(run: Any, k: int) -> tuple[str, ...]:
    """The parts of unit ``k`` holding Word tracked changes (``carry.read_filed``)."""
    return tuple((run._ujson(k, "base.json") or {}).get("revised") or ())


def _finish(run: Any, k: int, rec: dict[str, Any]) -> dict[str, Any]:
    rec["skipped"] = []
    rec["firm_check"] = rule_hook.FIRM_CHECK  # made under this check (``set_run._stale``)
    rec["base_sha256"] = (run._ujson(k, "base.json") or {}).get("sha256")  # what it was built on (``set_run._stale``)
    if rec.get("out"):
        blob = Path(rec["out"]).read_bytes()
        rec.update(sha256=hashlib.sha256(blob).hexdigest(), bytes=len(blob))
    run._uwrite(k, "render.json", rec)
    return rec


def render_set(run: Any) -> dict[int, dict[str, Any]]:
    """Every document in scope, then every index file its production document planned."""
    recs = {k: render(run, k) for k in run._scoped()}
    for k in range(len(run.units)):
        if (run._ujson(k, "base.json") or {}).get("index"):
            recs[k] = render_index(run, k)
    if _left(run) and not any(r.get("out") for r in recs.values()):
        # Nothing code made changed a response, and the request asks changes it
        # cannot make: the whole request is SMD's, the firm told nothing.
        raise DraftingFailed(
            "revise_unchecked: the changes code makes changed no response and the rest are left for SMD; "
            "nothing was filed"
        )
    return recs


# ---- notes ---------------------------------------------------------------------------
def notes(run: Any) -> str:
    units = []
    for k, u in enumerate(run.units):
        base = run._ujson(k, "base.json") or {}
        rec: dict[str, Any] = dict(run._ujson(k, "render.json") or {})
        if not base.get("in_scope") and not base.get("index"):
            rec = {"kept": "Not in this request's scope; left as filed."}
        rec["newer_than_delivery"] = bool(base.get("newer_than_delivery"))
        units.append((u["name"], rec))
    index = exhibits_run.notes_unit(run)  # the Index this revision built: every document in every exhibit
    units += [index] if index else []
    rules = run._rules_in_force()
    return notes_book.write("The firm's rules and your instructions, made in the filed responses", units, rules)


def notes_base(run: Any) -> None:
    """The delivery's attorney notes as filed, when the broker names them."""
    n = run.revise.get("notes")
    if not n:
        return
    d = run.data / NOTES_DIR
    d.mkdir(parents=True, exist_ok=True)
    fetch_filed.registered_word(n.get("name"), "the attorney notes")
    before = run._version(n["file_id"])
    fetch_filed.fetch(run.seat, run.job.file_to_id, n["file_id"], d / "filed.docx", "the attorney notes")
    fetch_filed.word_only(d / "filed.docx", "the attorney notes")
    (d / "prior.md").write_text(prior_mod.notes_md(d / "filed.docx"), encoding="utf-8")
    sha = fetch_filed.matter_sha(d / "filed.docx")
    (d / "base.json").write_text(json.dumps({"version": before, "sha256": sha}), encoding="utf-8")


def notes_plan(run: Any, changes: str) -> dict[str, Any] | None:
    """The attorney notes' new version, ready to file after the documents."""
    n = run.revise.get("notes")
    if not n:
        return None
    d = run.data / NOTES_DIR
    base = json.loads((d / "base.json").read_text(encoding="utf-8"))
    p = run.data / "versions.json"
    sent = (json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}).get("notes", {}).get("sent")
    if not sent and run._version(n["file_id"]) != base["version"]:
        # Checked before the first upload, as the documents are (``set_run._rebase``): staff
        # saved the notes again, so they are read again and their words kept beneath ours.
        notes_base(run)
        base = json.loads((d / "base.json").read_text(encoding="utf-8"))
        if run._version(n["file_id"]) != base["version"]:
            raise DraftingHold(
                f"filing_refused: {n['name']} kept changing while the revision was made; nothing was written"
            )
    md = notes_book.with_prior(changes, (d / "prior.md").read_text(encoding="utf-8"))
    out = deliver.render_plain(md, d / "out", n["name"], str(run.firm.get("firm", "display_name")))
    blob = out.read_bytes()
    return {
        "key": "notes", "role": "attorney_notes", "file_id": n["file_id"], "folder_id": n["folder_id"],
        "name": n["name"], "local_path": str(out), "sha256": hashlib.sha256(blob).hexdigest(), "bytes": len(blob),
        "base_sha256": base["sha256"], "base_version": base["version"],
    }  # fmt: skip


def rebase(run: Any, k: int) -> None:
    """Unit ``k`` after staff saved it again (``set_run._rebase`` has read the
    new version into its base): the firm-rules stage run again on THAT version,
    with the same rules and the same instructions, and the unit rendered and
    proven again; its paired index file follows. A staff save while the change
    was made used to hold the job (2026-12-01, two of the firm's changes): the
    plan was made on the version read, so it is made again on the new one,
    never replayed on it, and the staff's edits stay."""
    base = run._ujson(k, "base.json") or {}
    if base.get("index"):
        # Staff edited the index itself: its saved line edits were worked out
        # on the OLD index, so they are never replayed on this one; the paired
        # production document is rendered again (its stage result kept, no
        # spend), which works the index edits out on the index as it is now.
        p = base.get("paired")
        if isinstance(p, int) and p in run._scoped():
            render(run, p)
        else:
            (run._udir(k) / INDEX_PLAN).unlink(missing_ok=True)
        render_index(run, k)
        return
    if k in run._scoped():
        _stage_unit(run, k, _read(run))
        render(run, k)
    for j in range(len(run.units)):
        b = run._ujson(j, "base.json") or {}
        if b.get("index") and b.get("paired") == k:
            render_index(run, j)


__all__ = [
    "LEFT",
    "estimate",
    "left_reason",
    "notes",
    "notes_base",
    "notes_plan",
    "on",
    "pair_indexes",
    "rebase",
    "render_set",
    "rule_rows",
    "values",
]
