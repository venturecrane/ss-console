"""The exhibits, in the firm's standard: one per provider, holding that provider's whole records in date order.

The standard the firm was delivered on every chronology through 2026-12-07 (the old route's
``jobs/stages/exhibits.py``), named, numbered and typed by the one copy both routes share,
``records_contract.exhibits``:

* ONE EXHIBIT PER PROVIDER. A cited file's provider is the provider of the visits that cite it (the most
  citations, then the earliest visit); a file whose citing visits name no provider is exhibited under
  ``Unattributed Records``. Every page of every cited file goes in, not only the pages cited: the firm reads
  an exhibit as the provider's record set. A provider's files go in by the date of the first visit that cites
  each one, then in the order the chronology first cites them.
* NUMBERED BY EACH PROVIDER'S FIRST DATE (undated last). An update numbers on from the highest exhibit number
  already delivered.
* TITLED ``Exhibit <n> - <Provider> - <MM-DD-YYYY> - <MM-DD-YYYY> (<Record Type>).pdf``.
* A CITATION is ``(Exhibit <n> - p. <page within the exhibit>)``: each exhibit keeps the (file, page) it holds
  in order (``pages``), and compose_content counts a page's place from it.

The workspace's first cut made one exhibit per FILE, holding only the cited pages and named by the file, and on
a real job filed none at all (2026-12-10: the firm's partner wrote that the chronology came with no exhibits).
The file step now holds a chronology whose citations no filed exhibit holds (``missing``).

Code chooses the pages; the seat's driver cuts them, since the pack may not import a PDF library: the
Doorway's ``cut_pages`` read gives the path of a PDF of just those pages, one file's (``{matter, file,
pages}``) or several files' one after another (``{matter, pieces: [{file, pages}, ...]}``). Code keeps it by
path (the bytes never cross the pipe). A cut larger than a step may keep is cut again in two halves, and again,
until each part fits; each part is the exhibit's ``(part k)``, its pages counted on from the part before. A
single page too large, or one the Doorway refuses to cut, is not made and is named in the review notes.

Nothing is kept twice: a cut is laid into the step's scratch folder as a link to the Doorway's file (a copy
only where a link cannot be made), and once the exhibit part is kept the cut is removed, as is a cut too large
to keep once its halves are asked for (a real matter's cuts filled a workspace volume, 2026-12-07). A resume
asks for the cuts again and the Doorway makes them again: no paid call, the pages' copying alone.
"""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from collections.abc import Callable
from typing import Any

from packs.law_ca.chronology import provider_merge as PM
from packs.law_ca.chronology.facts.numbers import expand
from packs.law_ca.exhibits import pieces_of
from records_contract import exhibits as EX
from records_contract import providers as PR
from workrunner.api import MAX_KEPT_BYTES

#: A page of an exhibit: the file it is from and its page there.
Pair = tuple[str, int]


def first_number(delivered_names: list[str]) -> int:
    """The number the first new exhibit takes: one past the highest already delivered."""
    found = [n for name in delivered_names if (n := EX.number_of(name)) is not None]
    return max(found, default=0) + 1


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2}


def _by_file_name(file: str, known: list[str], canon: PR.Canon) -> str | None:
    """A file no visit names a provider for, by its own name: a brand of the firm's alias table in it (the old
    route's rule for a file with no index row), else the one known provider all of whose words it carries
    (the most such words when several do). None when its name names nobody."""
    hit = canon.brand(file)
    if hit:
        return hit
    have = _words(file)
    fits = [(len(_words(k)), k) for k in known if _words(k) and _words(k) <= have]
    return max(fits)[1] if fits else None


def plan(
    rows: list[dict[str, Any]],
    entries: list[dict[str, Any]],
    pages_of: dict[str, list[int]],
    canon: PR.Canon | None = None,
    billing: list[dict[str, Any]] | None = None,
    text_of: Callable[[str], str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The exhibits to make, in number order (numbers not yet given): each ``{provider, dates, files, pages,
    cited}``; and the provider merges made (provider_merge.py: one provider under several names, by rules code
    can check, ``text_of`` a file's printed text for the phone or address two names share).

    ``rows``: the cite step's rows (each its visit ``entries`` and its ``cites``): the files they cite are
    exhibited. ``entries``: every visit (``id``, ``provider``, ``date``, ``cites``): a file's provider is voted
    from the visits that cite it, by the old route's rules (``records_contract.providers``: the firm's aliases,
    clinicians to the facility, capitals, a brand over a clinician, a real name over a placeholder, the most
    votes, the first seen); a file no visit names goes by its own name (``_by_file_name``), else to
    ``Unattributed Records``. ``pages_of``: every page of each records file (a file not listed is exhibited by
    its cited pages alone). ``billing``: the billed lines, whose dates date their pages too.

    An exhibit is dated by its files' pages (the visits and billed lines on them); with none, by every visit of
    its provider, as the old route falls back to the provider's first date. Never an empty span when any date
    is known; with none at all the file step holds the title (``missing``)."""
    canon = canon or PR.Canon()
    cited: dict[str, set[int]] = {}
    for row in rows:
        for c in row["cites"]:
            cited.setdefault(str(c["file"]), set()).add(int(c["page"]))
    by_id = {e["id"]: e for e in entries if e.get("id")}
    voters: dict[str, list[str]] = {}  # each file's visits, one vote each, in the order they cite it
    for e in entries:
        for f in dict.fromkeys(str(c["file"]) for c in e.get("cites") or []):
            voters.setdefault(f, []).append(e["id"])
    for row in rows:  # a row's visits vote for the files the row cites
        for f in dict.fromkeys(str(c["file"]) for c in row["cites"]):
            voters.setdefault(f, []).extend(i for i in row.get("entries") or [] if i not in voters[f])
    named: dict[str, list[str]] = {}
    dates: dict[str, set[str]] = {}
    for f, ids in voters.items():
        for i in ids:
            e = by_id.get(i) or {}
            named.setdefault(f, []).append(str(e.get("provider") or "").strip())
            if e.get("date"):
                dates.setdefault(f, set()).add(str(e["date"]))
    for row in rows:  # a row's own date, where a visit's cites do not reach its file
        for c in row["cites"]:
            if row.get("date"):
                dates.setdefault(str(c["file"]), set()).add(str(row["date"]))
    for line in billing or []:
        if line.get("date") and line.get("file"):
            dates.setdefault(str(line["file"]), set()).add(str(line["date"]))
    provider: dict[str, str | None] = {}
    for f in cited:
        votes = [v for v in named.get(f, []) if v and not PR.PLACEHOLDER.search(v)]
        provider[f] = canon(PR.lane_name(votes, canon)) if votes else None
    # One provider whatever its capitals: names equal but for case are one group, under the spelling seen first.
    spelled: dict[str, str] = {}
    for f, p in provider.items():
        if p:
            provider[f] = spelled.setdefault(p.casefold(), p)
    # One provider under several names, merged by rules code can check (provider_merge.py), never by likeness.
    files_of: dict[str, list[str]] = {}
    for f, p in provider.items():
        if p:
            files_of.setdefault(p, []).append(f)
    into, merged = PM.merges(list(files_of), files_of, text_of)
    for f, p in provider.items():
        if p:
            provider[f] = into[p]
    known = sorted({p for p in provider.values() if p})
    for f, p in provider.items():
        if p is None:
            provider[f] = _by_file_name(f, known, canon) or EX.UNATTRIBUTED
    groups: dict[str, list[str]] = {}
    for f in cited:
        groups.setdefault(str(provider[f]), []).append(f)
    every: dict[str, set[str]] = {}  # each provider's visits' dates: the fallback of an exhibit whose pages carry none
    for e in entries:
        v = str(e.get("provider") or "").strip()
        if v and e.get("date") and not PR.PLACEHOLDER.search(v):
            name = spelled.get(canon(v).casefold(), canon(v))
            every.setdefault(into.get(name, name), set()).add(str(e["date"]))
    spans: dict[str, list[str]] = {}
    for prov, files in groups.items():
        own = {d for f in files for d in dates.get(f, ())}
        spans[prov] = sorted(own or every.get(prov) or set())
    first_of = {prov: (d[0] if d else "") for prov, d in spans.items()}
    seen = list(cited)
    out = []
    for prov in EX.order(first_of):
        # By each file's first date, then in the order the chronology first cites them (the old route's order:
        # a file's first date, then its first-cited exhibit number).
        files = sorted(groups[prov], key=lambda f: (min(dates.get(f) or {"9999-99-99"}), seen.index(f)))
        pairs = [(f, pg) for f in files for pg in (pages_of.get(f) or sorted(cited[f]))]
        out.append({"provider": prov, "dates": spans[prov], "files": files, "pages": pairs,
                    "cited": {(f, pg) for f in files for pg in cited[f]}})  # fmt: skip
    return out, merged


#: The codes of the Doorway's refusals of a cut, and the reason each gives a page the notes name: a cut
#: that came out larger than its pages can weigh, and a file that could not be cut (not a PDF, cut short).
REFUSED_CUTS = {"cut_oversize": "too_large", "cut_unreadable": "unreadable"}


def _refusal(exc: Exception) -> str | None:
    """The reason of a refused cut, or None for any other refused read."""
    return next((reason for code, reason in REFUSED_CUTS.items() if code in str(exc)), None)


def _query(matter: str, pairs: list[Pair]) -> dict[str, Any]:
    """The ``cut_pages`` read of ``pairs``: one file's form when they are one file's, else its pieces."""
    pieces = pieces_of(pairs)
    return {"matter": matter, **pieces[0]} if len(pieces) == 1 else {"matter": matter, "pieces": pieces}


def _cut(ctx: Any, matter: str, pairs: list[Pair]) -> list[tuple[list[Pair], Path | None, str]]:
    """The PDF parts of ``pairs``, each within the keep ceiling, as (pairs, file, reason). A single page
    over it, or one the Doorway refuses to cut, comes back alone with its reason (and no file for a refused
    one). A cut halved is removed first."""
    reason = "too_large"
    try:
        got: Path | None = Path(str(ctx.read("cut_pages", _query(matter, pairs))["path"]))
    except Exception as exc:  # a refused read reaches the step as an error of the pipe's own type
        refused = _refusal(exc)
        if refused is None:
            raise
        got, reason = None, refused
    if got is not None and (got.stat().st_size <= MAX_KEPT_BYTES or len(pairs) == 1):
        return [(pairs, got, reason)]
    if len(pairs) == 1:
        return [(pairs, None, reason)]
    if got is not None:
        got.unlink(missing_ok=True)  # too large to keep: its halves are cut instead, and it is never used
    half = len(pairs) // 2
    return _cut(ctx, matter, pairs[:half]) + _cut(ctx, matter, pairs[half:])


def _lay(path: Path, target: Path) -> None:
    """``path`` in the scratch folder as ``target``: a link, a copy only across devices."""
    target.unlink(missing_ok=True)
    try:
        os.link(path, target)
    except OSError:
        shutil.copyfile(path, target)


def make(
    ctx: Any,
    matter: str,
    rows: list[dict[str, Any]],
    entries: list[dict[str, Any]],
    pages_of: dict[str, list[int]],
    start: int,
    canon: PR.Canon | None = None,
    billing: list[dict[str, Any]] | None = None,
    text_of: Callable[[str], str] | None = None,
) -> dict[str, Any]:
    """Every exhibit, kept: ``{"exhibits": [{name, sha256, size, number, title, provider, file, files, pages,
    part}], "too_large": [...], "provider_merges": [...]}``. ``pages`` is the [file, page] each part holds, in order."""
    made: list[dict[str, Any]] = []
    too_large: list[dict[str, Any]] = []
    scratch = Path(str(ctx.scratch()))
    n = start - 1
    planned_all, merged = plan(rows, entries, pages_of, canon, billing, text_of)
    for planned in planned_all:
        usable: list[tuple[list[Pair], Path]] = []
        for part_pairs, path, reason in _cut(ctx, matter, planned["pages"]):
            if path is None or path.stat().st_size > MAX_KEPT_BYTES:
                too_large.append({"file": part_pairs[0][0], "page": part_pairs[0][1], "reason": reason})
                if path is not None:
                    path.unlink(missing_ok=True)
            else:
                usable.append((part_pairs, path))
        if not any(pair in planned["cited"] for pairs, _p in usable for pair in pairs):
            for _pairs, path in usable:
                path.unlink(missing_ok=True)
            # No cited page of it could be made: it takes no exhibit number (an Exhibit List row no citation
            # names is one the firm reads as a mistake, 2026-12-10), and the notes name its cited pages.
            continue
        n += 1  # numbers and parts run over what was made: never Exhibit 2 then 4, never part 1 then 3
        held = [f for pairs, _p in usable for f, _pg in pairs]
        files = [f for f in planned["files"] if f in held]
        title = EX.title(n, planned["provider"], EX.span(planned["dates"]), EX.record_type(files))
        for k, (part_pairs, path) in enumerate(usable, start=1):
            name = EX.file_name(title if len(usable) == 1 else f"{title} (part {k})")
            local = f"exhibit-{n}-{k}.pdf"  # a plain name in scratch; the exhibit's own may hold any character
            _lay(path, scratch / local)
            ref = dict(ctx.keep_file(name, local))
            path.unlink(missing_ok=True)  # kept: the cut is no longer needed (a resume cuts it again)
            (scratch / local).unlink(missing_ok=True)
            made.append({**ref, "number": n, "title": title, "provider": planned["provider"], "file": files[0],
                         "files": files, "pages": [[f, p] for f, p in part_pairs], "part": k,
                         "dates": planned["dates"]})  # fmt: skip
    return {"exhibits": made, "too_large": too_large, "provider_merges": merged}


def held_pages(exhibits: list[dict[str, Any]]) -> dict[int, int]:
    """Each exhibit number and how many pages its parts hold together."""
    out: dict[int, int] = {}
    for x in exhibits:
        n = x.get("number") if isinstance(x.get("number"), int) else EX.number_of(str(x.get("name") or ""))
        if n is not None:
            out[n] = out.get(n, 0) + len(x.get("pages") or [])
    return out


#: A citation as the firm writes it, exactly: ``(Exhibit 4 - p. 3-5, 15)``.
EXACT = re.compile(r"\(Exhibit \d+ - p\. \d+(?:-\d+)?(?:, \d+(?:-\d+)?)*\)")
#: Anything written as an exhibit citation, however spelled (``(Exhibit 4, p. 3)`` among them).
LOOSE = re.compile(r"\(\s*Exhibit\s*(\d+)[^()]*\)")


def missing(
    text: str, listed: list[tuple[int, str]], exhibits: list[dict[str, Any]], delivered: set[int], *, rows: int
) -> list[str]:
    """What keeps the chronology from being filed with its exhibits: [] when it and they agree.

    The backstop to the builder, which makes the exhibits, their titles, the Exhibit List and every citation
    from the same exhibit records (2026-12-10: one chronology filed with no exhibits at all, two more citing
    and listing exhibits never filed, 1,080 citations pointing at nothing). Held when:

    * the job made rows and no exhibit at all;
    * an exhibit's title does not carry its date span as the firm writes it (one date for a provider seen on
      one day, two otherwise, never none);
    * a citation of a new exhibit is not written exactly ``(Exhibit N - p. X)`` (``(Exhibit N, p. X)`` is not);
    * a citation names an exhibit number no filed exhibit has, or a page past that exhibit's last;
    * the Exhibit List's rows for the new exhibits are not exactly the filed exhibits' titles;
    * the Exhibit List names an exhibit the chronology never cites.

    ``listed``: the chronology's Exhibit List rows (number, description). ``delivered``: on an update, the
    numbers the delivered chronology's own list names, filed before and standing as the firm has them."""
    held = held_pages(exhibits)
    if rows and not held:
        return [f"no exhibit was made for the {rows} rows of the chronology"]
    out = [
        f"{x['name']} does not carry its date span" for x in exhibits if not EX.dated(str(x["name"]), x.get("dates"))
    ]
    cited: set[int] = set()
    for m in LOOSE.finditer(text):
        n = int(m[1])
        cited.add(n)
        if n in delivered and n not in held:
            continue  # the firm's own row, as delivered
        if not EXACT.fullmatch(m[0]):
            out.append(f"{m[0]} is not written (Exhibit {n} - p. X)")
        elif n not in held:
            out.append(f"{m[0]} cites an exhibit that was not made")
        elif past := [p for p in expand(m[0].split("p.", 1)[1][:-1]) if not 1 <= p <= held[n]]:
            out.append(f"{m[0]} cites a page Exhibit {n} does not hold (it holds {held[n]}; p. {past[0]})")
    want = {n: " ".join(EX.list_description(t).split()) for n, t in titles(exhibits).items()}
    got = {n: " ".join(d.split()) for n, d in listed if n not in delivered or n in held}
    for n in sorted(set(want) | set(got)):
        if got.get(n) != want.get(n):
            out.append(f"Exhibit List row {n} is {got.get(n)!r}, the filed exhibit is {want.get(n)!r}")
    out += [f"Exhibit List names Exhibit {n}, which the chronology never cites" for n in sorted(set(got) - cited)]
    return list(dict.fromkeys(out))


def titles(exhibits: list[dict[str, Any]]) -> dict[int, str]:
    """Each exhibit number and its title, off the exhibit records (a result saved before 2026-12-10 has no
    title: its file name stands in)."""
    out: dict[int, str] = {}
    for x in exhibits:
        n = x.get("number") if isinstance(x.get("number"), int) else EX.number_of(str(x.get("name") or ""))
        if n is not None:
            out.setdefault(n, str(x.get("title") or str(x["name"]).removesuffix(".pdf")))
    return out


__all__ = ["EXACT", "LOOSE", "REFUSED_CUTS", "first_number", "held_pages", "make", "missing", "plan", "titles"]
