"""The page check's one repair request: what it carries and what a reply must be. $0, no I/O.

Ported from the old route (``runners/tasks/tasks/stages/visit_check_request.py``). The request
(``repair_request``) holds the entry's paragraphs (``P1``, ``P2``, ...), the problems the check found, the
items the pages state and the entry lacks, every page of the visit by id (``E4-p12`` is exhibit 4, page 12;
``F:<name>-p3`` a file with no exhibit number) and, for an entry over its ceiling, ``shorten``. The reply
(``validator``) is ``{"replace": [{"id", "t", "pages"}], "add": [{"after", "t", "pages"}], "drop": [ids]}``,
every page an id of the request. The brief is ``briefs/repair_v4.txt``.
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from typing import Any, Hashable

from packs.law_ca.chronology.facts.numbers import Key, cites_of, in_pool
from packs.law_ca.chronology.pagecheck.reading import key_pool
from packs.law_ca.chronology.pagecheck.entry import Entry, Result, VisitPages
from packs.law_ca.chronology.pagecheck.rules import items_of


def page_id(k: Key) -> str:
    return f"E{k[0]}-p{k[1]}" if isinstance(k[0], int) else f"F:{k[0]}-p{k[1]}"


def repair_request(e: Entry, v: VisitPages, r: Result) -> str:
    paras = e.paras()
    where: dict[str, str] = {}
    for k, t in v.pages.items():
        for label in items_of(t, regions=True):
            where.setdefault(label, page_id(k))
    body = {
        "paragraphs": [{"id": f"P{n + 1}", "text": e.blocks[i]} for n, i in enumerate(paras)],
        "problems": [{"id": f"P{p['para'] + 1}", "kind": p["kind"], "item": p["item"]} for p in r.problems],
        "missing": [{"kind": k, "item": label.split(" ", 1)[1], "page": where.get(label, "")} for k, label in r.missed],
        "pages": [{"id": page_id(k), "text": t} for k, t in sorted(v.pages.items(), key=lambda kv: str(kv[0]))],
    }
    if r.long:
        body["shorten"] = {"to_words": r.long, "words_now": r.words,
                           "rule": f"at most {r.long} words: remove only repeats and administrative text, "
                                   "never a finding"}  # fmt: skip
    return json.dumps(body, indent=0)


#: Pages a residual repair is shown per flagged value that its cited pages do not print.
PAGES_PER_VALUE = 3


def printing(item: str, v: VisitPages, near: set[Key]) -> list[Key]:
    """Up to ``PAGES_PER_VALUE`` pages of `v` that print `item`, pages of the entry's own files first."""
    files = {k[0] for k in near}
    order = sorted(v.pages, key=lambda k: (k[0] not in files, str(k)))
    hit = []
    for k in order:
        if k not in near and in_pool(item, key_pool(v.pages[k])):
            hit.append(k)
            if len(hit) == PAGES_PER_VALUE:
                break
    return hit


def request_pages(
    e: Entry, v: VisitPages, alias: dict[str, Hashable], cover: bool, problems: list[dict] | tuple = ()
) -> VisitPages:
    """The pages a repair request carries. A visit's entry: its visit's pages. A residual entry: the pages
    its own citations name (2026-12-05: every page of the file, about 2.9M characters, was over the model's
    window, and the stage stopped on it on every resume), and, for each flagged number, the pages that print
    it, so the writer can re-cite a true value rather than strip it. Code checks either against `v` as before."""
    if cover:
        return v
    own = set(cites_of(e.text, alias))
    for p in problems:
        if str(p.get("kind", "")).removeprefix("bare_") == "number":
            item = str(p["item"])
            own |= set(printing(("t " + item) if re.fullmatch(r"\d{2}:\d{2}(?::\d{2})?", item) else item, v, own))
    return replace(v, pages={k: t for k, t in v.pages.items() if k in own},
                   names={k: n for k, n in v.names.items() if k in own})  # fmt: skip


def validator(e: Entry, v: VisitPages) -> Any:
    ids = {f"P{n + 1}" for n in range(len(e.paras()))}
    pids = {page_id(k): k for k in v.pages}

    def one(row: Any, need_id: bool) -> dict[str, Any] | None:
        if not isinstance(row, dict) or not str(row.get("t") or "").strip():
            return None
        pg = [pids.get(str(p)) for p in row.get("pages") or []]
        rid = str(row.get("id" if need_id else "after") or "")
        if not pg or None in pg or (need_id and rid not in ids) or (rid and rid not in ids):
            return None
        return {"id": rid, "t": str(row["t"]).strip(), "pages": pg}

    def validate(data: Any, _attempt: int) -> dict[str, list] | None:
        if not isinstance(data, dict):
            return None
        out: dict[str, list] = {"replace": [], "add": [], "drop": []}
        for part, need in (("replace", True), ("add", False)):
            for row in data.get(part) or []:
                got = one(row, need)
                if got is None:
                    return None
                out[part].append(got)
        drop = data.get("drop") or []
        if not isinstance(drop, list) or any(str(x) not in ids for x in drop):
            return None
        out["drop"] = sorted({str(x) for x in drop})
        return out

    return validate


def own_names(v: VisitPages, alias: dict[str, Hashable]) -> dict[str, Hashable]:
    """`alias` with this visit's own file names numbered as its pages are (by file id): the exhibit map
    spells a file name+ext, so two files can share one spelling there, and a ``(FILE: name, ...)`` cite
    of the visit's own file read as the other file's exhibit, a false citation flag (2026-12-05)."""
    return {**alias, **{nm: k[0] for k, nm in v.names.items() if isinstance(k[0], int)}}


def same_date(pages: dict[Key, str], iso: str, pools: dict[Key, set[str]] | None = None) -> dict[Key, str]:
    """The pages of `pages` printing the date `iso` (yyyy-mm-dd), in any spelling the check reads."""
    y, m, d = iso.split("-")
    day = f"{int(m)}/{int(d)}/{y}"
    return {k: t for k, t in pages.items() if day in ((pools or {}).get(k) or key_pool(t))}


def with_cited(e: Entry, v: VisitPages, alias: dict[str, Hashable]) -> VisitPages:
    """`v` with the `near` pages the entry cites added to its pages (``VisitPages.near``)."""
    if not v.near:
        return v
    own = cites_of(e.text, own_names(v, alias))
    add = {k: t for k, t in v.near.items() if k in own}
    if not add:
        return v
    return replace(v, pages={**v.pages, **add})


__all__ = ["page_id", "repair_request", "request_pages", "same_date", "validator", "with_cited", "own_names"]
