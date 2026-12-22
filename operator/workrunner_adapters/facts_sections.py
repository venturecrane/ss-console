"""The facts checker's units (facts_question.py): a filed Word file's statements (body sentences and table rows,
facts_tables.py), each with its leads, cut into sections a call can hold, with the pages code seeds by a sentence's
words (facts_words.py).

SECTIONS (:func:`sections`). A section closes at about facts_question ``SECTION_CHARS`` of the document's words, and
also before its leads (the distinct pages its statements' claims and bills cite) would pass one call's cap
(``LEAD_CHARS`` of text, ``LEAD_PICTURES`` pictures): a long table, each row with its own page, is cut by rows into
sections a call holds, and a page shared by many rows is handed once in their call. Whole paragraphs where they fit.

LEADS (:func:`own_leads`). A body sentence's are the pages of every passed claim or bill whose value is in it
(verify_statements ``place``). A table row's value line's, and each sentence of its prose cells', are only those of
the claims that are most its own: of those whose value is in it, the ones that share the most of its values (a date
or a common amount alone names no row), at most :data:`ROW_LEADS` pages. A row's text pages are handed as the lines
near what the whole row says (facts_tables ``excerpt``), one material for every line of the row.

SEEDS (:func:`seeded`). The pages facts_words ``seeds`` finds for a sentence, never a page the section already holds,
each once in the section, at most :data:`SEED_SHARE` of the section's lead text (at least :data:`SEED_FLOOR`) and
within the room left under the call's cap, and all of a document's at most :data:`SEED_DOC_SHARE` of its lead text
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
#: ... and at least about one page, so a section whose sentences cite nothing still gets one.
SEED_FLOOR = 4_000
#: Seeded text per document: a tenth of all its lead text, at least about fifteen pages: a section may take its
#: quarter, but a document's seeding stays a small second look beside what its writer cited.
SEED_DOC_SHARE, SEED_DOC_FLOOR = 0.1, 60_000


def _read(ctx: Ctx, f: Any) -> tuple[list[vs.Statement], dict[str, Any]]:
    """The file's statements and their conservation count (facts_tables ``conserve``), once per file (``memo``)."""
    from workrunner_adapters import facts_question as fq
    from workrunner_adapters import facts_tables, verify_tables
    from workrunner_adapters.result_check import _changed

    memo = ctx.memo.setdefault("statements", {})
    at = (f.name, hashlib.sha256(bytes(f.data)).hexdigest())  # a planted copy has the name and other words
    if at not in memo:
        paras, _dropped = _changed(f, f.base if f.base is not None else ctx.bases.get(f.src))
        labs = {(f.name, n): w for n, w in verify_tables.labels(f.data).items()}
        firm = fq.plan(ctx)["firm"]
        lines = facts_tables.statements(f.name, bytes(f.data), paras, firm, labs)
        memo[at] = (lines, facts_tables.conserve(paras, firm, lines))
    return memo[at]


def statements(ctx: Ctx, f: Any) -> list[vs.Statement]:
    return _read(ctx, f)[0]


def conserved(ctx: Ctx, f: Any) -> dict[str, Any]:
    """Of the file's sentences, how many are asked and the rest by reason (facts_tables ``conserve``)."""
    return _read(ctx, f)[1]


def unasked(ctx: Ctx) -> list[dict[str, Any]]:
    """The ``checker_unasked`` note of each file a sentence of which no line asks (none when every one is asked)."""
    got = ctx.memo.get("statements", {})
    filed = {(f.name, hashlib.sha256(bytes(f.data)).hexdigest()) for f in ctx.files}  # never a planted copy
    return [{"code": UNASKED, "file": name, "at": [c["in_units"], c["sentences"]], "dropped": c["dropped"]}
            for (name, sha), (_l, c) in sorted(got.items()) if c["dropped"] and (name, sha) in filed]  # fmt: skip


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
        mats = [_materials(ctx, own_leads(ctx, st), st, anchors) for st in group]
        if now and over(sum(len(s.text) + 40 for s in group), mats):
            close()
        for st, ms in zip(group, mats, strict=True):  # a paragraph longer than a section is split by sentence
            if now and over(len(st.text) + 40, [ms]):
                close()
            now.append(st)
            per.append(ms)
            held.update(dict.fromkeys(ms))
            words += len(st.text) + 40
    close()
    return out


def seeded(ctx: Ctx, lines: list[vs.Statement], per: list[list[Material]], budget: list[int]
           ) -> list[list[Material]]:  # fmt: skip
    """Each statement's leads with the pages seeded for it (module doc); ``budget`` the document's seeded chars left,
    spent here."""
    from workrunner_adapters import facts_question as fq
    from workrunner_adapters import facts_words

    have = {m.label for ms in per for m in ms}
    lead = sum(size(m)[0] for m in {m: None for ms in per for m in ms})
    room = min(max(SEED_FLOOR, int(SEED_SHARE * lead)), fq.LEAD_CHARS - lead)
    near = [tuple(m.label.rsplit(" | page ", 1)) for ms in per for m in ms]
    near_at = [(f, int(p)) for f, p in near if p.isdigit()]
    out = []
    for st, ms in zip(lines, per, strict=True):
        got = list(ms)
        own = [(f, int(p)) for m in ms if (p := m.label.rsplit(" | page ", 1)[-1]).isdigit()
               for f in [m.label.rsplit(" | page ", 1)[0]]]  # fmt: skip
        for at in facts_words.seeds(ctx, st, own, near_at):
            m = fq.material(ctx, *at)
            if m is None or m.kind != "text" or m.label in have:
                continue
            if len(m.text) > room or len(m.text) > budget[0]:
                break
            have.add(m.label)
            room, budget[0] = room - len(m.text), budget[0] - len(m.text)
            got.append(replace(m, seeded=True, sha=""))
        out.append(got)
    return out


def units(ctx: Ctx, f: Any) -> list[Unit]:
    from workrunner_adapters import facts_question as fq
    from workrunner_adapters.result_drafts import word

    if not word(f.name):
        return []
    out = []
    digest = hashlib.sha256(bytes(f.data)).hexdigest()
    cut = _cut(ctx, f)
    lead = sum(size(m)[0] for _l, per in cut for m in {m: None for ms in per for m in ms})
    budget = [max(SEED_DOC_FLOOR, int(SEED_DOC_SHARE * lead))]
    for k, (lines, per) in enumerate(cut):
        occ: list[int] = []
        seen: dict[str, int] = {}
        for st in lines:  # which time this sentence occurs in its section: deleting a repeat elsewhere changes nothing
            occ.append(seen.get(vs.flat(st.text), 0))
            seen[vs.flat(st.text)] = occ[-1] + 1
        for b, (given, owns) in enumerate(fq.batches(seeded(ctx, lines, per, budget))):
            out.append(Unit(f"{f.name}#{k}#{b}", text_of(lines), given,
                            {"file": f.name, "section": k, "lines": lines, "owns": owns, "occ": occ,
                             "digest": digest}))  # fmt: skip
    return out


__all__ = ["ROW_LEADS", "UNASKED", "conserved", "unasked", "SEED_SHARE", "leads", "line", "own_leads", "sections", "seeded", "size", "statements",
           "text_of", "units"]  # fmt: skip
