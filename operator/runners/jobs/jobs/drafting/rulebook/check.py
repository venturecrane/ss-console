"""The firm's rules checked once more after drafting (rule keeper, 2026-12-04).

The stage writes what code can write and checks it again (``stage._Make.recheck``):
a clause decided by code (``always`` or ``numbers``, an objection, phrase or
removal by book key) is made and rechecked there, so it is code-checked.
Everything else a rule asks reached the drafter as words, or was judged per
response by the grid, and nothing checked the finished draft against it: a
rule missed there went out missed (12-04: a special-interrogatory "only this
objection" rule missed on four answers, a wage-loss objection missed on one
production response the grid did not read as wage loss, "give only what is
asked" missed twice on one form interrogatory).

So, when the firm switches it on (``phrase_book.check_after``, ``book.check_after``),
each response document the stage finished is put to a reader:

1. The rules asked (:func:`asked`): every rule reaching the document that code
   did not wholly make (a rule whose standing clauses for this document are all
   decided by code is code-checked already), and none of kind ``layout``,
   ``exhibits`` or ``none`` (the layout compiler, the exhibit build and the
   before-spend stop own those).
2. ONE model call per document (:func:`answer`) returns, per rule, ``met``
   yes or no and the response numbers that do not follow it. Values only: code
   checks every rule is answered exactly once, every number is a response the
   document heads, ``no`` names one and ``yes`` none. A refused answer is asked
   once more with code's problems; still refused, every asked rule is left
   :data:`UNCHECKED`. Answers are kept by the sha of what was asked, so a
   re-render asks nothing.
3. Code acts (:func:`after`): a response a rule is not met on is fixed by the
   stage's own makers where the rule has a clause code makes (its book
   objection added, its keyed sentence removed: ``stage._Make.cell``,
   :data:`FIXED_BY`), and the whole fix is rechecked; a recheck miss keeps the
   document as the stage finished it. A rule is called fixed on a response
   only when every clause it asks is one code made there; what code cannot
   fix, or fixed only in part, goes to step 4.
4. A response still unmet is rewritten once by a model, only that response,
   to follow the rules named on it (``rewrite.py``); code keeps the rewrite
   only when it changes nothing outside that response, adds no number, keeps
   the firm's book sentences, and the same check asked again finds it met.
   Otherwise it goes out as code left it, :data:`UNMET` on that response.

Nothing here halts the request (rule keeper R1): a rule left is named in the
attorney notes by its stored words (``left_notes.LINES``), and the delivered
reason leads with the code (``left_notes.DEFECTS``), so the hourly triage names
it every time: code is owed for it. Ids, numbers and codes only are kept beside
the job (``rulebook/check-<doc>.json``); never a rule's words or a response's.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from ..paper import target as tg
from ..verify.items import parse_json
from . import book as book_mod, grid, left_notes, reading, rewrite
from .book import Book
from .types import ITEM_WORD, MADE, Cell, Clause, Left, StageDoc, StageJob, StageResult

STAGE = "rulebook-check"
MAX_TOKENS = 4_000
#: Asks per document: the first, then once more with code's problems.
ROUNDS = 2
UNMET = left_notes.UNMET_CHECKED
UNCHECKED = left_notes.UNCHECKED_CHECK
#: Kinds of rule another part applies (``shared/wording_rules_store.RULE_KINDS``): never asked here.
OWNED_ELSEWHERE = ("layout", "exhibits", "none")

SYSTEM = (
    "You read a law firm's discovery responses and the firm's standing rules, and say for each rule whether "
    "every response it applies to follows it. You never write wording. Return ONLY a JSON object "
    '{"rules": [{"rule": <the rule number as listed>, "met": "yes" | "no", "responses": [<the number of each '
    'response that does not follow the rule, as headed>]}]}, one entry per rule. "yes" with an empty list when '
    'every response the rule applies to follows it, or it applies to none; "no" with every response that does '
    "not follow it."
)


def on(firm: Any, mode: str) -> bool:
    """Whether the firm switched the after-draft check on for ``mode``."""
    return mode in book_mod.check_after(getattr(firm, "data", None))


def _decided(c: Clause, book: Book) -> bool:
    from . import stage

    return c.act in MADE and stage._decided(c, book)


def asked(rules: list[dict[str, Any]], clauses: list[Clause], dtype: str, book: Book) -> list[dict[str, Any]]:
    """The rules put to the reader for a document of ``dtype``: each reaching it
    (``rules`` are the job's frozen rules for its set type) that is not of a
    kind applied elsewhere, has a standing clause for this document type (or
    was read into none), and is not wholly made by code."""
    out = []
    for r in rules:
        if r.get("kind") in OWNED_ELSEWHERE:
            continue
        cs = [c for c in clauses if c.rule == str(r.get("rule_id"))]
        mine = [c for c in cs if c.standing and dtype in c.doc_types]
        if (cs and not mine) or (mine and all(_decided(c, book) for c in mine)):
            continue
        out.append(r)
    return out


def user(rules: list[dict[str, Any]], doc: tg.Document, problems: list[str] | None = None) -> str:
    lines = ["THE FIRM'S RULES:"]
    lines += [f"\n[{n}] {reading.rule_text(r)}" for n, r in enumerate(rules, 1)]
    lines.append("\nTHE RESPONSES:")
    for r in doc.responses:
        lines.append(
            f"\n=== REQUEST {r.number} ===\n{doc.request_of(r)}\n--- RESPONSE {r.number} ---\n{doc.text_of(r)}"
        )
    if problems:
        lines.append("\nYOUR LAST ANSWER WAS REFUSED BY CODE FOR:\n" + "\n".join(f"- {p}" for p in problems))
    return "\n".join(lines) + "\n"


def verify(raw: Any, count: int, numbers: list[str]) -> tuple[dict[int, tuple[str, ...]], list[str]]:
    """({rule number: the responses it is not met on}, problems). Every rule
    1..``count`` once; ``met`` yes or no; each response one the document heads;
    ``no`` names at least one, ``yes`` none."""
    rows = raw.get("rules") if isinstance(raw, dict) else None
    if not isinstance(rows, list):
        return {}, ['expected {"rules": [...]}']
    out: dict[int, tuple[str, ...]] = {}
    problems: list[str] = []
    for row in rows:
        n = grid.item_of(row.get("rule") if isinstance(row, dict) else None, [str(i) for i in range(1, count + 1)])
        if not n.isdigit() or not 1 <= int(n) <= count:
            problems.append(f"{row!r:.60}: not a rule number listed")
            continue
        if int(n) in out:
            problems.append(f"rule {n}: answered twice")
            continue
        met = grid._one(row.get("met"))
        raw_items = row.get("responses") or []
        items = [grid.item_of(x, numbers) for x in raw_items] if isinstance(raw_items, list) else None
        if met is None or items is None:
            problems.append(f"rule {n}: met is yes or no, responses a list")
        elif bad := [str(x) for x, i in zip(raw_items, items) if i not in numbers]:
            problems.append(f"rule {n}: {', '.join(bad)} is not a response the document heads")
        elif (met == "N") != bool(items):
            problems.append(f"rule {n}: 'no' names the responses it is not met on, 'yes' names none")
        else:
            out[int(n)] = tuple(dict.fromkeys(items))
    problems += [f"rule {n}: not answered" for n in range(1, count + 1) if n not in out and not problems]
    return (out, []) if not problems else ({}, problems)


def answer(job: StageJob, key: str, rules: list[dict[str, Any]], doc: tg.Document) -> dict[int, tuple[str, ...]] | None:
    """The verified answer for this document, from the kept answer when the
    same was asked before, else asked (:data:`ROUNDS` at most); None refused."""
    first = user(rules, doc)
    sha = hashlib.sha256(first.encode("utf-8")).hexdigest()[:16]
    kept = Path(job.data) / "rulebook" / f"check-answer-{_stem(key)}-{sha}.json"
    if kept.is_file():
        try:
            return {int(k): tuple(v) for k, v in json.loads(kept.read_text(encoding="utf-8")).items()}
        except (OSError, ValueError, TypeError):
            pass
    if job.ask is None:
        return None
    problems: list[str] = []
    for _ in range(ROUNDS):
        text = job.ask(STAGE, SYSTEM, user(rules, doc, problems or None), MAX_TOKENS)
        got, problems = verify(parse_json(text), len(rules), doc.numbers)
        if not problems:
            reading.save(kept, json.dumps({str(k): list(v) for k, v in got.items()}))
            return got
    reading.refused(job.data, f"{key}-check", f"{UNCHECKED}: document {key}", problems)
    return None


def _stem(key: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in key) or "doc"


#: The acts code makes on a response a reader found a rule unmet on: the firm's
#: objection added by its book keys, a sentence removed by key (``parts.asked``
#: guards the cut). Never a phrase: with no sentence named it would replace the
#: response's answer (``makers.put``).
FIXED_BY = ("add_objection", "remove_part")


def _clauses(rule: dict[str, Any], clauses: list[Clause], dtype: str) -> list[Clause]:
    return [c for c in clauses if c.rule == str(rule.get("rule_id")) and c.standing and dtype in c.doc_types]


def _fixers(rule: dict[str, Any], clauses: list[Clause], dtype: str) -> tuple[list[Clause], bool]:
    """(the rule's clauses for this document code makes on a miss, whether
    they are all it asks). A rule with any other clause, or read into none,
    is never called fixed: what code made is kept, the rule is still named."""
    mine = _clauses(rule, clauses, dtype)
    out = [c for c in mine if c.act in FIXED_BY and c.keys]
    return out, bool(mine) and len(out) == len(mine)


def after(job: StageJob, doc: StageDoc, res: StageResult, rules: list[dict[str, Any]], dtype: str) -> StageResult:
    """``res`` once the finished document is checked against the firm's rules:
    misses code can fix made, the rest left by rule and response. ``res`` as
    given when the check is off, nothing is asked, or the rules were not read."""
    if not on(job.firm, job.mode) or any(x.reason == left_notes.UNCHECKED_READ for x in res.left):
        return res
    try:
        base = tg.read(res.md, doc.hint)
        clauses, book = reading.read(job.data, rules, book_mod.load(job.firm) or Book(), job.ask, remember=True)
    except (tg.ResponsesUnread, reading.ReadRefused):
        return res
    want = asked(rules, clauses, dtype, book)
    if not want or not base.responses:
        return res
    got = answer(job, doc.key, want, base)
    if got is None:
        left = [Left(f"rule:{r['rule_id']}", "", UNCHECKED) for r in want]
        return _done(job, doc, res, res.md, [], [], left, [], {"asked": [str(r["rule_id"]) for r in want]})
    return _act(job, doc, res, want, got, clauses, book, dtype)


def _act(
    job: StageJob,
    doc: StageDoc,
    res: StageResult,
    want: list[dict[str, Any]],
    got: dict[int, tuple[str, ...]],
    clauses: list[Clause],
    book: Book,
    dtype: str,
) -> StageResult:
    from . import stage

    d = stage._Doc(res.md, doc.hint, book)
    make = stage._Make(d, ITEM_WORD[dtype])
    misses = [(r, item) for n, r in enumerate(want, 1) for item in got.get(n, ())]
    whole: set[str] = set()
    tried = False
    for r, item in misses:
        fixers, alone = _fixers(r, clauses, dtype) if doc.fix else ([], False)
        whole |= {str(r["rule_id"])} if alone else set()
        for c in fixers:
            tried = True
            make.cell(c, Cell(item, c.id, "apply", c.keys))
    off = make.recheck() if tried else []
    if off:  # a fix that does not stand: the document as the stage finished it
        reading.refused(job.data, f"{doc.key}-check-recheck", f"{UNMET}: document {doc.key}", off)
    made = set() if off else {(a.source, a.item) for a in make.applied}
    noted = set() if off else {(x.source, x.item) for x in make.left}
    unmet = [
        Left(f"rule:{r['rule_id']}", item, UNMET)
        for r, item in misses
        if (f"rule:{r['rule_id']}", item) not in noted
        and not (str(r["rule_id"]) in whole and (f"rule:{r['rule_id']}", item) in made)
    ]
    md = res.md if off or not made else d.doc.md
    still: dict[str, list[dict[str, Any]]] = {}
    for x in unmet if doc.fix else []:
        still.setdefault(x.item, []).append(next(r for r in want if f"rule:{r['rule_id']}" == x.source))
    keep: dict[str, list[str]] = {}
    for a in [*res.applied, *([] if off else make.applied)]:
        if a.key in book.entries and "{exhibit}" not in book.entries[a.key].text:
            keep.setdefault(a.item, []).append(book.text(a.key, ITEM_WORD[dtype]))
    md, rewritten = rewrite.run(job, doc.key, md, doc.hint, still, want, keep) if still else (md, [])
    record = {
        "asked": [str(r["rule_id"]) for r in want],
        "unmet": [[str(r["rule_id"]), item] for r, item in misses],
        "made": sorted([s.removeprefix("rule:"), i] for s, i in made),
        "rewritten": rewritten,
    }
    left = [x for x in unmet if x.item not in rewritten]
    notes = [f"Response {i}: rewritten to follow the firm's rules, then checked again." for i in rewritten]
    if off or not made:
        return _done(job, doc, res, md, [], [], left, notes, record)
    return _done(job, doc, res, md, make.applied, make.left, left, [*make.notes, *notes], record)


def _done(
    job: StageJob,
    doc: StageDoc,
    res: StageResult,
    md: str,
    applied: list[Any],
    left: list[Left],
    unmet: list[Left],
    notes: list[str],
    record: dict[str, Any],
) -> StageResult:
    reading.save(Path(job.data) / "rulebook" / f"check-{_stem(doc.key)}.json", json.dumps(record, indent=1))
    return StageResult(
        md,
        (*res.applied, *applied),
        (*res.left, *left, *unmet),
        res.findings,
        (*res.notes, *notes),
    )


def plan_chars(job: StageJob, rules: list[dict[str, Any]], doc: tg.Document) -> int:
    """The characters the check would send for this document, both rounds,
    for the estimate before spend; 0 when it is off or no rule reaches it."""
    if not rules or not on(job.firm, job.mode):
        return 0
    return ROUNDS * (len(SYSTEM) + len(user(rules, doc))) + rewrite.plan_chars(rules, doc)


__all__ = ["MAX_TOKENS", "ROUNDS", "STAGE", "SYSTEM", "UNCHECKED", "UNMET", "after", "answer", "asked", "on", "verify"]
