"""The page check: each visit's one entry against the pages of that visit, and its one repair. $0 itself;
the repair is one run, through the ``ask`` the caller gives.

Ported from the old route (``runners/tasks/tasks/stages/visit_check.py``), which ran it after the fact list's
write on every visit and on the scored samples: its output is part of what was scored. The parity test runs
both on the same made-up entries and pages until the old route is removed.

* ``check``: fabrication per paragraph (``rules.fabrication``); a citation that only misses a kept page
  printing its value is widened by code in place (``_rewidth``); coverage of the visit's pages
  (``rules.misses``, a visit's entry only); the length flag against the visit's ceiling (``words``).
* ``run_visit``: check; when a flag of a class in `repair_on` is up (``DEFAULT_REPAIR_ON``: citation, number,
  length), ONE repair run (``request.repair_request``, ``briefs/repair_v4.txt``); every returned paragraph
  checked again by code, and one with a held problem, or more problems than the paragraph it replaces, or
  (when shortening) losing a number, negation, drug or finding word, changes nothing (``apply_repair``);
  then check again. A paragraph with a held flag the repair asks to drop is removed: no page states it.
* ``held``: a problem of a held class left (``DEFAULT_HOLD``: citation, number; ``repeats`` is the caller's
  count of a visit's entries), or coverage misses over the firm's limit when it holds coverage.

A request too large to send raises ``RequestTooLarge`` from the caller's ``ask``: nothing is billed, and the
entry stands as code checked it.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import replace
from typing import Any, Hashable, Mapping

from packs.law_ca.chronology.facts import negation as N
from packs.law_ca.chronology.facts.numbers import CITES, TRAILING_CITES, FILE_CITE, cite_text, cites_of
from packs.law_ca.chronology.pagecheck.reading import number_keys
from packs.law_ca.chronology.pagecheck import words as W
from packs.law_ca.chronology.pagecheck.entry import Entry, Result, VisitPages
from packs.law_ca.chronology.pagecheck.request import own_names, repair_request, request_pages, validator, with_cited
from packs.law_ca.chronology.pagecheck.rules import fabrication, items_of, misses, unfixable

#: The flag classes (the old route's ``medchron/visit_classes.py``): what a firm may hold on, and what asks
#: for the paid repair. Under the fact list the coverage rule asked back what the list leaves out on purpose,
#: and 9 of 10 sampled negation flags were false, so by default only a wrong citation or number, or an entry
#: over its ceiling, asks.
HOLD_CLASSES = ("citation", "number", "repeats", "negation", "finding", "coverage")
DEFAULT_HOLD = ("citation", "number", "repeats")
REPAIR_CLASSES = ("citation", "number", "negation", "finding", "coverage", "length")
DEFAULT_REPAIR_ON = ("citation", "number", "length")


class RequestTooLarge(Exception):
    """The caller's ``ask`` would not send the repair request: too large for the model."""


def exhibit_cites(text: str, alias: dict[str, Hashable]) -> str:
    """Each ``(FILE: name, p. N)`` in a repair's text whose name numbers
    (``alias``) rewritten as ``(Exhibit K - p. N)``, as first-pass cites are."""

    def one(m: re.Match) -> str:
        keys = cites_of(m.group(0), alias)
        return cite_text(keys) if keys and all(isinstance(k, int) for k, _ in keys) else m.group(0)

    return FILE_CITE.sub(one, text or "")


def _rewidth(e: Entry, problems: list[dict], alias: dict[str, Hashable]) -> int:
    """Widen each paragraph's citation to the pages its labelled values sit on."""
    paras, n = e.paras(), 0
    for i in sorted({p["para"] for p in problems if p.get("widen_to")}):
        b = e.blocks[paras[i]]
        add = {tuple(k) for p in problems if p["para"] == i and p.get("widen_to") for k in p["widen_to"]}
        body = TRAILING_CITES.sub("", b)
        e.blocks[paras[i]] = f"{body} {cite_text(cites_of(b, alias) | add)}"
        n += 1
    return n


def check(
    e: Entry, v: VisitPages, alias: dict[str, Hashable], cover: bool = True, levers: Mapping[str, Any] | None = None
) -> Result:
    """Fabrication (citations widened in place); coverage only for a visit's entry."""
    alias = own_names(v, alias)
    paras = [e.blocks[i] for i in e.paras()]
    seen = with_cited(e, v, alias) if cover else v
    r = Result(problems=fabrication(paras, seen.pages, alias, v.also, bare=cover, reach=v.reach))
    r.widened = _rewidth(e, r.problems, alias)
    r.problems = unfixable(r.problems)
    r.missed = misses(e.text, v.pages.values()) if cover else []
    limit = v.words if cover else W.cited_ceiling(e.text, levers)  # a window's entry: by the pages it cites
    if limit:
        r.words = W.count(e.text)
        r.long = limit if W.over(r.words, limit) else 0
    return r


def held(r: Result, hold: tuple[str, ...], max_misses: int) -> bool:
    """A problem of a held class left after the repair; every other class is reported."""
    return any(p["kind"] in hold for p in r.problems) or ("coverage" in hold and len(r.missed) > max_misses)


def by_class(results: list[Result], hold: tuple[str, ...], keep: bool) -> dict[str, int]:
    """Problems left after the repair by class: the held classes (`keep`) or the reported ones."""
    n = Counter(p["kind"] for r in results for p in r.problems)
    n["coverage"] = sum(len(r.missed) for r in results)
    return {k: c for k, c in sorted(n.items()) if c and (k in hold) == keep}


def apply_repair(
    e: Entry,
    v: VisitPages,
    reply: dict[str, list],
    alias: dict[str, Hashable],
    r: Result,
    hold: tuple[str, ...] = DEFAULT_HOLD,
    bare: bool = True,
) -> None:
    """Each returned paragraph re-checked by code (`bare` as ``check``'s `cover`: a residual entry's
    value off its cited pages is a flag here too, so stripping it is a flagged loss, 2026-12-05): one with a problem of a held
    class, or more reported problems than the paragraph it replaces, changes nothing.
    A ``(FILE: name, ...)`` cite in a returned text numbers as this visit's own
    page of that name does (its packet's file id), else as ``alias``."""
    paras = e.paras()
    own = alias = own_names(v, alias)

    def problems(text: str) -> list[dict]:
        return unfixable(fabrication([text], v.pages, alias, v.also, bare=bare, reach=v.reach))

    def ok(text: str, before: str = "") -> bool:
        got = problems(text)
        if before and r.long and not keeps(before, text, problems(before)):
            return False  # a shortened paragraph keeps every number, negation, drug and finding it had
        return not any(p["kind"] in hold for p in got) and len(got) <= (len(problems(before)) if before else 0)

    for row in reply["replace"]:
        text = f"{exhibit_cites(row['t'], own)} {cite_text(row['pages'])}"
        if ok(text, e.blocks[paras[int(row["id"][1:]) - 1]]):
            e.blocks[paras[int(row["id"][1:]) - 1]] = text
            r.accepted += 1
        else:
            r.rejected += 1
    adds: list[tuple[int, str]] = []
    for row in reply["add"]:
        text = f"{exhibit_cites(row['t'], own)} {cite_text(row['pages'])}"
        at = paras[int(row["id"][1:]) - 1] if row["id"] else len(e.blocks) - 1
        if ok(text):
            adds.append((at, text))
            r.accepted += 1
        else:
            r.rejected += 1
    asked = [paras[int(x[1:]) - 1] for x in reply.get("drop") or []]
    # A paragraph with a held flag may be removed: no page of the visit states it (re-cite or remove).
    unsupported = [i for i in asked if any(p["kind"] in hold for p in problems(e.blocks[i]))]
    gone = droppable(e, [i for i in asked if i not in unsupported]) if r.long else []
    r.dropped += len(gone)
    r.removed += len(unsupported)
    r.rejected += len(asked) - len(gone) - len(unsupported)
    gone += unsupported
    for i in gone:
        e.blocks[i] = ""  # emptied in place, so the added paragraphs' places hold
    for at, text in sorted(adds, key=lambda a: -a[0]):
        e.blocks.insert(at + 1, text)
    e.blocks = [b for b in e.blocks if b]


_TERM = re.compile(r"[A-Za-z][A-Za-z\-]+")


def terms(text: str) -> set[str]:
    """A paragraph's drugs (``items_of``'s drug items) and finding words
    (``visit_check_negation.clinical_word``, by stem): what a shortening keeps
    beside the numbers and negations (2026-12-04)."""
    plain = CITES.sub(" ", text)
    drugs = {label.split(" ", 1)[1] for label in items_of(plain) if label.startswith("drug ")}
    return drugs | {N.stem(w.lower()) for w in _TERM.findall(plain) if N.clinical_word(w)}


def _facts(text: str) -> tuple[set[str], set[tuple[str, ...]], set[str]]:
    """A paragraph's numbers, negated objects, drugs and finding words (what a shortening must keep)."""
    negs = {o for s in N.sentences(CITES.sub(" ", text)) for o in N.objects(s)}
    return set(number_keys(text)), negs, terms(text)


def keeps(before: str, after: str, flagged: list[dict]) -> bool:
    """`after` states every number, negation, drug and finding word `before`
    did, but the ones a check flagged as not on the pages."""
    bad = {str(p["item"]) for p in flagged}
    n0, g0, t0 = _facts(before)
    n1, g1, t1 = _facts(after)
    bad_terms = set().union(*(terms(b) for b in bad)) if bad else set()
    lost_numbers = {k.removeprefix("t ") for k in n0 - n1} <= bad
    return lost_numbers and all(" ".join(o) in bad for o in g0 - g1) and t0 - t1 <= bad_terms


def droppable(e: Entry, blocks: list[int]) -> list[int]:
    """The blocks (of `blocks`) whose every number, negation, drug and finding
    word another kept paragraph of the entry states: a drop never loses one."""
    out: list[int] = []
    for i in blocks:
        rest = [e.blocks[j] for j in e.paras() if j != i and j not in out]
        n, g, t = _facts(e.blocks[i])
        have_n, have_g, have_t = _facts("\n\n".join(rest))
        if n <= have_n and g <= have_g and t <= have_t:
            out.append(i)
    return out


def run_visit(
    e: Entry,
    v: VisitPages,
    alias: dict[str, Hashable],
    ask: Any,
    key: str,
    cover: bool = True,
    hold: tuple[str, ...] = DEFAULT_HOLD,
    repair_on: tuple[str, ...] = DEFAULT_REPAIR_ON,
    levers: Mapping[str, Any] | None = None,
) -> Result:
    """Check; if a flag of a class in `repair_on` is up, one repair request
    naming those flags (`ask(user, validate, key)`); check again. Every flag
    is recorded either way. `levers` are the firm's word-ceiling levers (``words``)."""
    r = check(e, v, alias, cover, levers)
    asked = replace(r, problems=[p for p in r.problems if p["kind"].removeprefix("bare_") in repair_on],
                    missed=r.missed if "coverage" in repair_on else [],
                    long=r.long if "length" in repair_on else 0)  # fmt: skip
    if not asked.problems and not asked.missed and not asked.long:
        return r
    seen = with_cited(e, v, alias) if cover else v
    rv = request_pages(e, seen, alias, cover, asked.problems)
    try:
        reply = ask(repair_request(e, rv, asked), validator(e, rv), key)
    except RequestTooLarge:  # never sent, nothing billed: the entry stands as code checked it, and is counted
        r.unsent = True
        return r
    done = Result(repaired=True, long=asked.long)
    apply_repair(e, seen, reply, alias, done, hold, bare=cover)
    after = check(e, v, alias, cover, levers)
    after.repaired, after.accepted, after.rejected, after.dropped = True, done.accepted, done.rejected, done.dropped
    after.removed = done.removed
    after.widened += r.widened
    return after


__all__ = ["DEFAULT_HOLD", "DEFAULT_REPAIR_ON", "HOLD_CLASSES", "REPAIR_CLASSES", "RequestTooLarge",
           "apply_repair", "by_class", "check", "held", "keeps", "run_visit"]  # fmt: skip
