"""The facts checker's units (facts_question.py): a filed Word file's statements (body sentences and table rows,
facts_tables.py), each with its leads, cut into sections a call can hold, with the pages code seeds by a sentence's
words (facts_words.py).

SECTIONS (:func:`sections`). A section closes at about facts_question ``SECTION_CHARS`` of the document's words, and
also before its leads (the distinct pages its statements' claims and bills cite) would pass one call's cap
(``LEAD_CHARS`` of text, its seeded pages counted, ``LEAD_PICTURES`` pictures): a long table, each row with its own page, is cut by rows into
sections a call holds, and a page shared by many rows is handed once in their call. Whole paragraphs where they fit.

LEADS (:func:`own_leads`). A body sentence's are the pages of every passed claim or bill whose value is in it
(verify_statements ``place``). A table row's value line's, and each sentence of its prose cells', are only those of
the claims that are most its own: of those whose value is in it, the ones that share the most of its values (a date
or a common amount alone names no row), at most :data:`ROW_LEADS` pages. A row's text pages are handed as the lines
near what the whole row says (facts_tables ``excerpt``), one material for every line of the row.

SEEDS (:func:`_seed`, as the section is cut). The pages facts_words ``why`` finds for a sentence, never a page the
section already holds, each once in the section; a sentence's top page (when it is not the sentence's own lead) limited
only by the call's room, any other at most :data:`SEED_SHARE` of the section's lead text (at least
:data:`SEED_FLOOR`) and within the room its section's call has left; a top page a full call has no room for starts the
statement's own section (the one way a seed costs a call), and all of a document's at most :data:`SEED_DOC_SHARE` of its lead text
(at least :data:`SEED_DOC_FLOOR`): seeding is a second look for what no claim cites, never a second reading of the
matter.

No name, value, matter or document is typed in here.
"""

from __future__ import annotations

import hashlib
from dataclasses import replace
from typing import Any

from workrunner_adapters import verify_statements as vs
from workrunner_adapters.check_questions import Ctx, Material, Unit

#: The note of a file a sentence of which no line asks (facts_tables ``conserve``).
UNASKED = "checker_unasked"
#: A table row's own pages: a row is one line of a bill or a schedule, cited from one or two pages.
ROW_LEADS = 2
#: Seeded text per section, as a share of its lead text: a second look, a quarter of what the writer cited.
SEED_SHARE = 0.25
#: ... and at least two pages of a long record (a medical page runs past 4,000 characters), so a section whose
#: sentences cite little still gets its sentence's top page and the near second.
SEED_FLOOR = 10_000
#: Seeded text per document: a sixth of all its lead text, at least about fifteen pages: a document's seeding stays
#: a second look beside what its writer cited.
SEED_DOC_SHARE, SEED_DOC_FLOOR = 0.15, 60_000
#: The share of the document's seeding kept for sentences' top pages: a page below the top, or for a sentence its
#: writer cited, is seeded only from the rest, so a wrong citation's true page is not crowded out by second looks.
EXTRA_KEEP = 0.5


def _read(ctx: Ctx, f: Any) -> tuple[list[vs.Statement], dict[str, Any]]:
    """The file's statements and their conservation count (facts_tables ``conserve``), once per file (``memo``)."""
    from workrunner_adapters import facts_parts, facts_tables, verify_tables
    from workrunner_adapters import facts_question as fq

    memo = ctx.memo.setdefault("statements", {})
    at = (f.name, hashlib.sha256(bytes(f.data)).hexdigest())  # a planted copy has the name and other words
    if at not in memo:
        every = facts_parts.paragraphs(bytes(f.data))
        paras = facts_parts.read(bytes(f.data), f.base if f.base is not None else ctx.bases.get(f.src))
        labs = {(f.name, n): w for n, w in verify_tables.labels(f.data).items()}
        firm = fq.plan(ctx)["firm"]
        lines = facts_tables.statements(f.name, bytes(f.data), paras, firm, labs, every)
        memo[at] = (lines, facts_tables.conserve(every, paras, firm, lines))
    return memo[at]


def statements(ctx: Ctx, f: Any) -> list[vs.Statement]:
    return _read(ctx, f)[0]


def conserved(ctx: Ctx, f: Any) -> dict[str, Any]:
    """Of the file's sentences, how many are asked and the rest by reason (facts_tables ``conserve``)."""
    return _read(ctx, f)[1]


def not_asked(ctx: Ctx, f: Any) -> str:
    """Why a filed file is asked nothing ("" when it is asked): ``not_a_word_file``, ``prints_nothing``, or
    ``nothing_read`` (every sentence it prints excluded: unchanged from its base or the firm's own text)."""
    from workrunner_adapters.result_drafts import word

    if not word(f.name):
        return "not_a_word_file"
    lines, c = _read(ctx, f)
    if lines:
        return ""
    return "prints_nothing" if not c["sentences"] else "nothing_read"


def unasked(ctx: Ctx) -> list[dict[str, Any]]:
    """The ``checker_unasked`` note of each filed Word file a sentence of which no line asks, or that is asked
    nothing at all (none when every one is asked)."""
    from workrunner_adapters.result_drafts import word

    out = []
    for f in ctx.files:
        if not word(f.name):
            continue
        _lines, c = _read(ctx, f)
        if why := not_asked(ctx, f):
            out.append({"code": UNASKED, "file": f.name, "not_asked": why, "at": [0, c["sentences"]],
                        "excluded": c["excluded"]})  # fmt: skip
        elif c["dropped"]:
            out.append({"code": UNASKED, "file": f.name, "at": [c["in_units"], c["sentences"]],
                        "dropped": c["dropped"]})  # fmt: skip
    return out


def line(n: int, st: vs.Statement, shown: bool = False) -> str:
    """The statement as the checker is asked it; a prose cell's sentence with its row's value line as its context,
    unless that line is ``shown`` among the same lines."""
    from workrunner_adapters import facts_tables

    if facts_tables.row_key(st):
        where = st.part if facts_tables.is_row(st) or not st.before or shown else f"{st.part}; its row: {st.before}"
    else:
        where = f"paragraph {st.paragraph}, sentence {st.sentence}"
        where += "" if st.part == "body" else f", {st.part}"
    return f"[{n}] ({where}) {st.text}"


def text_of(lines: list[vs.Statement]) -> str:
    from workrunner_adapters import facts_tables

    rows = {st.part for st in lines if facts_tables.is_row(st)}
    return "\n".join(line(n, st, facts_tables.row_key(st) in rows) for n, st in enumerate(lines, 1))


def _row_places(st: vs.Statement, claims: list[Any]) -> list[tuple[str, int]]:
    have = vs.keys(st.text)
    scored = []
    for p in vs.claimed(st, claims):
        mine = [c for c in claims if isinstance(c, dict) and (c.get("file"), c.get("page")) == (p.source, p.page)]
        share = max((len(vs.keys(str(c.get("text") or c.get("amount") or "")) & have) for c in mine), default=0)
        bill = any("amount" in c and "text" not in c for c in mine)
        scored.append((share + (1 if bill else 0), p.source, p.page))
    if not scored:
        return []
    top = max(s for s, _f, _p in scored)
    return [(f, p) for s, f, p in scored if s == top][:ROW_LEADS]


def own_leads(ctx: Ctx, st: vs.Statement) -> list[tuple[str, int]]:
    """The pages the lead's passed claims and bills cite for one statement (module doc)."""
    from workrunner_adapters import facts_question as fq

    from workrunner_adapters import facts_tables

    claims = fq.plan(ctx)["claims"]
    if facts_tables.row_key(st):  # a row's value line, or a sentence of one of its prose cells
        return _row_places(st, claims) if st.valued else []
    out: list[tuple[str, int]] = []
    for p in vs.place(st, claims):
        out += [] if (p.source, p.page) in out else [(p.source, p.page)]
    return out


def leads(ctx: Ctx, lines: list[vs.Statement]) -> list[tuple[str, int]]:
    """The pages the lead's passed claims and bills cite for these sentences, each once, in order."""
    out: list[tuple[str, int]] = []
    for st in lines:
        out += [at for at in own_leads(ctx, st) if at not in out]
    return out


def size(m: Material) -> tuple[int, int]:
    return (len(m.layer), 1) if m.kind == "picture" else (len(m.text), 0)


def _materials(ctx: Ctx, ats: list[tuple[str, int]], st: vs.Statement | None = None,
               anchors: dict[str, str] | None = None) -> list[Material]:  # fmt: skip
    """The pages as handed: a table row's text pages (for its value line and its cells' sentences alike) as the
    lines near what the whole row says (facts_tables ``excerpt``), so a page the row's lines share is one material."""
    from workrunner_adapters import facts_question as fq
    from workrunner_adapters import facts_tables

    out = [m for at in ats if (m := fq.material(ctx, *at)) is not None]
    key = facts_tables.row_key(st) if st is not None else ""
    if not key:
        return out
    near = (anchors or {}).get(key, st.text if st is not None else "")
    return [replace(m, text=facts_tables.excerpt(m.text, near), sha="") if m.kind == "text" else m for m in out]


def sections(ctx: Ctx, f: Any) -> list[list[vs.Statement]]:
    """The file's statements in sections (module doc)."""
    return [lines for lines, _per in _cut(ctx, f)]


def _cut(ctx: Ctx, f: Any) -> list[tuple[list[vs.Statement], list[list[Material]]]]:
    from workrunner_adapters import facts_question as fq

    groups: dict[tuple[str, int], list[vs.Statement]] = {}
    from workrunner_adapters import facts_tables

    anchors: dict[str, str] = {}
    for st in statements(ctx, f):
        if key := facts_tables.row_key(st):
            anchors[key] = f"{anchors.get(key, '')} {st.text}".strip()
    for st in statements(ctx, f):
        groups.setdefault((st.part, st.paragraph), []).append(st)
    mats = {id(st): _materials(ctx, own_leads(ctx, st), st, anchors) for g in groups.values() for st in g}
    doc_lead = sum(size(m)[0] for m in {m: None for ms in mats.values() for m in ms})
    budget = [max(SEED_DOC_FLOOR, int(SEED_DOC_SHARE * doc_lead))] * 2  # [left, whole]
    out: list[tuple[list[vs.Statement], list[list[Material]]]] = []
    now: list[vs.Statement] = []
    per: list[list[Material]] = []
    held: dict[Material, None] = {}
    words = 0

    def over(add_words: int, ms: list[list[Material]]) -> bool:
        new = {m: None for got in ms for m in got if m not in held}
        chars = sum(size(m)[0] for m in [*held, *new])
        pics = sum(size(m)[1] for m in [*held, *new])
        return words + add_words > fq.SECTION_CHARS or chars > fq.LEAD_CHARS or pics > fq.LEAD_PICTURES

    def close() -> None:
        nonlocal now, per, held, words
        if now:
            out.append((now, per))
        now, per, held, words = [], [], {}, 0

    for group in groups.values():
        if now and over(sum(len(s.text) + 40 for s in group), [mats[id(st)] for st in group]):
            close()
        for st in group:  # a paragraph longer than a section is split by sentence
            ms = mats[id(st)]
            if now and over(len(st.text) + 40, [ms]):
                close()
            spent = budget[0]
            seeds = _seed(ctx, st, ms, {**held, **dict.fromkeys(ms)}, budget)
            if now and _why(ctx, st) == CALL_ROOM:  # a found page the call has no room for: a section of its own
                budget[0] = spent
                close()
                seeds = _seed(ctx, st, ms, dict.fromkeys(ms), budget)
            if _why(ctx, st) == CALL_ROOM:
                ctx.memo["seed_why"][_k(st)] = "section_budget"
            ms = ms + seeds
            held.update(dict.fromkeys(ms))
            now.append(st)
            per.append(ms)
            words += len(st.text) + 40
    close()
    return out


def _seed(ctx: Ctx, st: vs.Statement, ms: list[Material], held: dict[Material, None], budget: list[int]
          ) -> list[Material]:  # fmt: skip
    """The pages seeded for one statement (module doc), within its section's share, the call's room and the
    document's budget (``budget``, spent here); why, kept for the dry run (``seed_why``)."""
    from workrunner_adapters import facts_question as fq
    from workrunner_adapters import facts_words

    def at(m: Material) -> tuple[str, int] | None:
        f, _s, p = m.label.rpartition(" | page ")
        return (f, int(p)) if p.isdigit() else None

    lead = sum(size(m)[0] for m in held if not m.seeded)
    seeds = sum(size(m)[0] for m in held if m.seeded)
    share, call = max(SEED_FLOOR, int(SEED_SHARE * lead)) - seeds, fq.LEAD_CHARS - lead - seeds
    have = {m.label for m in held}
    own = [a for m in ms if (a := at(m))]
    pages, why = facts_words.why(ctx, st, own, [a for m in held if not m.seeded and (a := at(m))])  # near: as below
    near = [a for m in held if not m.seeded and (a := at(m))]
    best = facts_words.tops(ctx, st, [*own, *near]) if why == "seeded" else set()
    got: list[Material] = []
    for page in pages:
        m = fq.material(ctx, *page)
        first = why == "seeded" and not got
        top = page in best  # a page as high as any, not the sentence's lead: only the call's room limits it
        room = call if top else min(share, call)
        if m is None or m.kind != "text":
            why = "other" if first else why
            continue
        if m.label in have:  # another sentence's lead or seed: it is in the call already
            why = "in_section" if first else why
            continue
        left = budget[0] if top else budget[0] - EXTRA_KEEP * budget[1]  # the top pages' share is kept for them
        if len(m.text) > room or len(m.text) > left:
            stop = "doc_budget" if len(m.text) > left else CALL_ROOM if len(m.text) > call else "section_budget"
            why = stop if first else why
            break
        have.add(m.label)
        share, call, budget[0] = share - len(m.text), call - len(m.text), budget[0] - len(m.text)
        got.append(replace(m, seeded=True, sha=""))
    ctx.memo.setdefault("seed_why", {})[_k(st)] = why
    return got


#: A seed's reason while the cut decides: its section's call has no room left for it.
CALL_ROOM = "call_room"


def _k(st: vs.Statement) -> tuple[str, str, int, int]:
    return (st.file, st.part, st.paragraph, st.sentence)


def _why(ctx: Ctx, st: vs.Statement) -> str:
    return str(ctx.memo.get("seed_why", {}).get(_k(st), ""))


def units(ctx: Ctx, f: Any) -> list[Unit]:
    from workrunner_adapters import facts_question as fq
    from workrunner_adapters.result_drafts import word

    if not word(f.name):
        return []
    out = []
    digest = hashlib.sha256(bytes(f.data)).hexdigest()
    for k, (lines, per) in enumerate(_cut(ctx, f)):
        occ: list[int] = []
        seen: dict[str, int] = {}
        for st in lines:  # which time this sentence occurs in its section: deleting a repeat elsewhere changes nothing
            occ.append(seen.get(vs.flat(st.text), 0))
            seen[vs.flat(st.text)] = occ[-1] + 1
        for b, (given, owns) in enumerate(fq.batches(per)):
            out.append(Unit(f"{f.name}#{k}#{b}", text_of(lines), given,
                            {"file": f.name, "section": k, "lines": lines, "owns": owns, "occ": occ,
                             "digest": digest}))  # fmt: skip
    return out


__all__ = ["ROW_LEADS", "UNASKED", "conserved", "not_asked", "unasked", "SEED_SHARE", "leads", "line", "own_leads", "sections", "size", "statements",
           "text_of", "units"]  # fmt: skip
