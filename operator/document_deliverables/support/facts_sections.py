"""The facts checker's units (facts_question.py): a filed Word file's statements (body sentences and table rows,
facts_tables.py), each with its leads, cut into sections a call can hold, with the pages code seeds by a sentence's
words (facts_words.py).

SECTIONS (:func:`sections`). A section closes at about facts_question ``SECTION_CHARS`` of the document's words, and
also before its leads (the distinct pages its statements' claims and bills cite) would pass one call's cap
(``LEAD_CHARS`` of text, its seeded pages counted, ``LEAD_PICTURES`` pictures): a long table, each row with its own page, is cut by rows into
sections a call holds, and a page shared by many rows is handed once in their call. Whole paragraphs where they fit.

LEADS (:func:`own_leads`). A body sentence's are the pages of every passed claim or bill whose value is in it
(verify_statements ``place``). A table row's value line's, and each sentence of its prose cells', are read against the
row's whole text: every page a claim of the row's own cites (its writer's stated source), at most :data:`ROW_OWN`,
and the pages of the claims that share the most of its values (a date or a common amount alone names no row), at
most :data:`ROW_LEADS`; a prose cell's sentence also gets the pages its own words' claims cite, as a body sentence
does. A call always holds every lead of every line it owns whole (:func:`missing_own`, which the dry run counts). A row's text pages are handed as the lines near what the whole row
says (facts_tables ``excerpt``), one material for every line of the row.

SEEDS. The cut reserves room in each statement's call for its top seed page (facts_seeds ``candidates``); the seeds
are placed across the whole row after (facts_seeds.py).

No name, value, matter or document is typed in here.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, replace
from typing import Any

from document_deliverables.support import result_sweep as rs
from document_deliverables.support import verify_statements as vs
from document_deliverables.support.check_questions import Ctx, Material, Unit

#: The note of a file a sentence of which no line asks (facts_tables ``conserve``).
UNASKED = "checker_unasked"
#: A table row's own pages: a row is one line of a bill or a schedule, cited from one or two pages.
ROW_LEADS = 2
#: A row's pages its own claims cite, at most: each handed as an excerpt (facts_tables ``excerpt``), so cheap.
ROW_OWN = 6


def _read(ctx: Ctx, f: Any) -> tuple[list[vs.Statement], dict[str, Any]]:
    """The file's statements and their conservation count (facts_tables ``conserve``), once per file (``memo``)."""
    from document_deliverables.support import facts_parts, facts_tables, verify_tables
    from document_deliverables.support import facts_question as fq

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
    from document_deliverables.support.result_drafts import word

    if not word(f.name):
        return "not_a_word_file"
    lines, c = _read(ctx, f)
    if lines:
        return ""
    return "prints_nothing" if not c["sentences"] else "nothing_read"


def unasked(ctx: Ctx) -> list[dict[str, Any]]:
    """The ``checker_unasked`` note of each filed Word file a sentence of which no line asks, or that is asked
    nothing at all (none when every one is asked)."""
    from document_deliverables.support.result_drafts import word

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
    from document_deliverables.support import facts_tables

    if facts_tables.row_key(st):
        where = st.part if facts_tables.is_row(st) or not st.before or shown else f"{st.part}; its row: {st.before}"
    else:
        where = f"paragraph {st.paragraph}, sentence {st.sentence}"
        where += "" if st.part == "body" else f", {st.part}"
    return f"[{n}] ({where}) {st.text}"


def text_of(lines: list[vs.Statement]) -> str:
    from document_deliverables.support import facts_tables

    rows = {st.part for st in lines if facts_tables.is_row(st)}
    return "\n".join(line(n, st, facts_tables.row_key(st) in rows) for n, st in enumerate(lines, 1))


def _row_places(ctx: Ctx, row: str, claims: list[Any]) -> list[tuple[str, int]]:
    """A table row's pages (module doc): every page a claim of its own cites (a claim whose value the row's whole
    text holds and that names it: a text claim stating an amount, date, number or code, or a bill whose cited page
    prints another of the row's values beside its amount), at
    most :data:`ROW_OWN`, those sharing most first, and always the :data:`ROW_LEADS` sharing most (a re-cut or a new
    claim never takes a page away)."""
    from document_deliverables.support import facts_question as fq

    whole = vs.Statement("", "row", 0, 0, row, "", True)
    have = vs.keys(row)
    scored, own = [], []
    for p in vs.claimed(whole, claims):
        mine = [c for c in claims if isinstance(c, dict) and (c.get("file"), c.get("page")) == (p.source, p.page)]
        share = max((len(vs.keys(str(c.get("text") or c.get("amount") or "")) & have) for c in mine), default=0)
        bill = any("amount" in c and "text" not in c for c in mine)
        scored.append((share + (1 if bill else 0), p.source, p.page))
        texts = [c for c in mine if "text" in c and vs._claim_holds(c, row, have)  # a name alone names no row
                 and any(k[0] in vs.FACT_KINDS for k in vs.keys(str(c["text"])))]  # fmt: skip
        m = fq.material(ctx, p.source, p.page) if bill and not texts else None
        printed = vs.page_keys(m.text or m.layer) if m is not None else frozenset()
        bills = [c for c in mine if "amount" in c and "text" not in c and vs._claim_holds(c, row, have)]
        amounts = {("c", str(c)) for b in bills for c in rs.cents(str(b.get("amount") or ""))}
        if texts or (bills and (have - amounts) & printed):
            own.append((scored[-1][0], p.source, p.page))
    mine_first = [(f, n) for _s, f, n in sorted(own, key=lambda o: -o[0])][:ROW_OWN]
    top = max((s for s, _f, _p in scored), default=0)
    shared = [(f, p) for s, f, p in scored if s == top][:ROW_LEADS] if scored else []
    return list(dict.fromkeys([*mine_first, *shared]))  # its own claims' pages, and those that share the most


def own_leads(ctx: Ctx, st: vs.Statement, anchors: dict[str, str] | None = None) -> list[tuple[str, int]]:
    """The pages the lead's passed claims and bills cite for one statement (module doc). ``anchors``: each row's
    whole text, by row key (the file's own when not given)."""
    from document_deliverables.support import facts_question as fq
    from document_deliverables.support import facts_tables

    claims = fq.plan(ctx)["claims"]
    if row := facts_tables.row_key(st):  # a row's value line, or a sentence of one of its prose cells
        if anchors is None:
            anchors = next((_anchors(ctx, f) for f in ctx.files if f.name == st.file), {})
        text = anchors.get(row, st.text)
        got = _row_places(ctx, text, claims) if vs.valued(text) else []
        if not facts_tables.is_row(st):  # a prose cell's sentence carries its own subject: its own claims too
            got += [at for p in vs.place(st, claims) if (at := (p.source, p.page)) not in got]
        return got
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
    from document_deliverables.support import facts_question as fq
    from document_deliverables.support import facts_tables

    out = [m for at in ats if (m := fq.material(ctx, *at)) is not None]
    key = facts_tables.row_key(st) if st is not None else ""
    if not key:
        return out
    near = (anchors or {}).get(key, st.text if st is not None else "")
    return [replace(m, text=facts_tables.excerpt(m.text, near), sha="") if m.kind == "text" else m for m in out]


@dataclass
class Section:
    """One section as cut: its statements, each one's pages (leads, then seeds once placed), and each one's seed
    candidates (facts_seeds ``candidates``)."""

    lines: list[vs.Statement]
    per: list[list[Material]]
    cands: list[tuple[list[tuple[str, int]], str, set[Any], float]]

    def labels(self) -> set[str]:
        return {m.label for ms in self.per for m in ms}

    def room(self, top: bool) -> int:
        """The characters a seed may add: a top page the call's room, a near second also its section's share."""
        from document_deliverables.support import facts_question as fq
        from document_deliverables.support import facts_seeds

        held = {m: None for ms in self.per for m in ms}
        lead = sum(size(m)[0] for m in held if not m.seeded)
        seeds = sum(size(m)[0] for m in held if m.seeded)
        call = fq.LEAD_CHARS - lead - seeds
        share = max(facts_seeds.SEED_FLOOR, int(facts_seeds.SEED_SHARE * lead)) - seeds
        return call if top else min(call, share)


def at(m: Material) -> tuple[str, int] | None:
    f, _s, p = m.label.rpartition(" | page ")
    return (f, int(p)) if p.isdigit() else None


def key(st: vs.Statement) -> tuple[str, str, int, int]:
    return (st.file, st.part, st.paragraph, st.sentence)


def sections(ctx: Ctx, f: Any) -> list[list[vs.Statement]]:
    """The file's statements in sections (module doc)."""
    return [s.lines for s in _seeded(ctx, f)]


def _anchors(ctx: Ctx, f: Any) -> dict[str, str]:
    """Each table row's whole text (every line of it), by row key."""
    from document_deliverables.support import facts_tables

    memo = ctx.memo.setdefault("anchors", {})
    at_f = (f.name, hashlib.sha256(bytes(f.data)).hexdigest())
    if at_f not in memo:
        anchors: dict[str, str] = {}
        for st in statements(ctx, f):
            if k := facts_tables.row_key(st):
                anchors[k] = f"{anchors.get(k, '')} {st.text}".strip()
        memo[at_f] = anchors
    return memo[at_f]


def _cut(ctx: Ctx, f: Any) -> list[Section]:
    """The file's sections, leads only; each statement's top seed page reserved in its call's room."""
    from document_deliverables.support import facts_question as fq
    from document_deliverables.support import facts_seeds

    anchors = _anchors(ctx, f)
    groups: dict[tuple[str, int], list[vs.Statement]] = {}
    for st in statements(ctx, f):
        groups.setdefault((st.part, st.paragraph), []).append(st)
    mats = {id(st): _materials(ctx, own_leads(ctx, st, anchors), st, anchors) for g in groups.values() for st in g}
    cands = {id(st): facts_seeds.candidates(ctx, st, mats[id(st)]) for g in groups.values() for st in g}

    def reserve(st: vs.Statement) -> list[Material]:
        pages, why, best, _score = cands[id(st)]
        m = fq.material(ctx, *pages[0]) if pages and why == "seeded" and pages[0] in best else None
        return [m] if m is not None and m.kind == "text" else []

    out: list[Section] = []
    now = Section([], [], [])
    held: dict[Material, None] = {}
    words = 0

    def over(add_words: int, ms: list[list[Material]]) -> bool:
        new = {m: None for got in ms for m in got if m not in held}
        chars = sum(size(m)[0] for m in [*held, *new])
        pics = sum(size(m)[1] for m in [*held, *new])
        return words + add_words > fq.SECTION_CHARS or chars > fq.LEAD_CHARS or pics > fq.LEAD_PICTURES

    def close() -> None:
        nonlocal now, held, words
        if now.lines:
            out.append(now)
        now, held, words = Section([], [], []), {}, 0

    for group in groups.values():
        if now.lines and over(sum(len(s.text) + 40 for s in group), [mats[id(st)] + reserve(st) for st in group]):
            close()
        for st in group:  # a paragraph longer than a section is split by sentence
            ms = mats[id(st)]
            if now.lines and over(len(st.text) + 40, [ms + reserve(st)]):
                close()
            held.update(dict.fromkeys(ms + reserve(st)))
            now.lines.append(st)
            now.per.append(list(ms))
            now.cands.append(cands[id(st)])
            words += len(st.text) + 40
    close()
    return out


def _seeded(ctx: Ctx, f: Any) -> list[Section]:
    """The file's sections with their seeds, placed once across every filed Word file of the row (facts_seeds
    ``place``); a file not among them is never seeded on an allowance of its own (a planted copy is read with exactly
    its real section's pages, facts_plants ``plant_units``)."""
    from document_deliverables.support import facts_seeds
    from document_deliverables.support.result_drafts import word

    memo = ctx.memo.setdefault("sections", {})
    at_f = (f.name, hashlib.sha256(bytes(f.data)).hexdigest())
    if at_f not in memo:
        files = [g for g in ctx.files if word(g.name)]
        here = [(g.name, hashlib.sha256(bytes(g.data)).hexdigest()) for g in files]
        if at_f not in here or any(h in memo for h in here):
            memo[at_f] = _cut(ctx, f)
            return memo[at_f]
        cuts = {h: _cut(ctx, g) for h, g in zip(here, files, strict=True)}
        facts_seeds.place(ctx, list(cuts.values()))
        memo.update(cuts)
    return memo[at_f]


def unseeded(ctx: Ctx, cuts: list[list[Section]]) -> list[Unit]:
    """The units the cut sections make before any seed (facts_seeds ``allowed`` prices them)."""
    from document_deliverables.support import facts_question as fq

    return [Unit(f"u#{k}#{b}", text_of(s.lines), given, {})
            for cut in cuts for k, s in enumerate(cut) for b, (given, _o) in enumerate(fq.batches(s.per))]  # fmt: skip


def missing_own(ctx: Ctx, units: list[Unit]) -> int:
    """How many asked lines' own leads (:func:`own_leads`, those a page exists for) are not all in the call that owns
    the line whole, or, for a line whose leads alone pass a call's cap, in its section's calls together: 0 always."""
    calls: dict[Any, list[Unit]] = {}
    for u in units:
        if "planted" not in u.context and "lines" in u.context:
            calls.setdefault((u.context["file"], u.context["section"]), []).append(u)
    out = 0
    for us in calls.values():
        anchors = next((_anchors(ctx, f) for f in ctx.files if f.name == us[0].context["file"]), {})
        for n, st in enumerate(us[0].context["lines"], 1):
            want = {m.label for m in _materials(ctx, own_leads(ctx, st, anchors), st, anchors)}
            whole = [u for u in us if u.context["owns"].get(n) == "whole"]
            have = {m.label for u in (whole[:1] or us) for m in u.material}
            out += not want <= have
    return out


def units(ctx: Ctx, f: Any) -> list[Unit]:
    from document_deliverables.support import facts_question as fq
    from document_deliverables.support.result_drafts import word

    if not word(f.name):
        return []
    out = []
    digest = hashlib.sha256(bytes(f.data)).hexdigest()
    for k, s in enumerate(_seeded(ctx, f)):
        lines = s.lines
        occ: list[int] = []
        seen: dict[str, int] = {}
        for st in lines:  # which time this sentence occurs in its section: deleting a repeat elsewhere changes nothing
            occ.append(seen.get(vs.flat(st.text), 0))
            seen[vs.flat(st.text)] = occ[-1] + 1
        for b, (given, owns) in enumerate(fq.batches(s.per)):
            out.append(Unit(f"{f.name}#{k}#{b}", text_of(lines), given,
                            {"file": f.name, "section": k, "lines": lines, "owns": owns, "occ": occ,
                             "digest": digest}))  # fmt: skip
    return out


__all__ = ["ROW_LEADS", "ROW_OWN", "UNASKED", "Section", "at", "conserved", "key", "leads", "line", "missing_own", "not_asked",
           "own_leads", "sections", "size", "statements", "text_of", "unasked", "units", "unseeded"]  # fmt: skip
