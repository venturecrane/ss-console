"""What a records request gets, item by item: settled by code from what independent reads name.

The work runner's ``matter_documents`` kind (packs/law_ca/matter_documents) has one agent run split the
request into items (:func:`check_items` holds each to the request's own words) and two or three runs name,
per item, the files of the matter's listing it is in (:func:`parse_picks`). Nothing a run writes is a
sentence, a page range or an outcome: :func:`settle` decides each item's one outcome from the listing, the
request's own words and the reads, by these rules:

* a file whose whole name the request names goes whole (:func:`records_contract.whole.names_whole`, which
  holds no date or page range is asked); two such files with different bytes are ``ambiguous``; other files
  carrying every asked word are said, unattached (``also``);
* otherwise the item takes the files two reads name alike (a third read is asked only where the first two
  differ); no two alike is ``ambiguous`` among them all;
* an internal paper (:func:`records_contract.internal.internal`) is never sent unless the item's own words
  name it; an item whose every file is internal is ``internal``;
* the same bytes (sha256) are one document;
* one file goes; several go only when the item is plural ("records", "all ...") and each carries every
  asked word; else ``ambiguous`` (up to :data:`MAX_CANDIDATES`) or ``too_many``;
* nothing named is ``not_found`` only when no listed file's name or folder relates to the asked words
  (:func:`records_contract.relate.relates`); otherwise ``unclear``, naming the related files;
* pages are cut only when the item's own words state them (:func:`records_contract.pages.stated`, read
  whole or the item is "tell me which pages"), never for a file the request names whole, inside the file's page
  count and the contract's cut limit; otherwise the whole file goes, within the limits
  (records_contract.limits), else it is refused with its reason;
* the request as a whole is held to nine files and the replies one request can carry, else every item is
  ``over_limit``.

Pure: no I/O. A listing row is ``{id, name, folder, type, size}``, with ``sha256`` and ``page_count`` for the
files code asked about (:func:`facts_needed`).
"""

from __future__ import annotations

import re
from typing import Any

from records_contract import batches as batches_mod
from records_contract import pages as pages_mod
from records_contract.asked import MAX_ITEMS, norm, own_words
from records_contract.internal import NO_MARKS, Marks, internal
from records_contract.limits import MAX_EXTRACT_PAGES, MAX_FILE_BYTES, MAX_FILES, MAX_TOTAL_BYTES
from records_contract.relate import real_phrase, relates, score
from records_contract.whole import names_whole, text_matches

#: The most files an ambiguous item lists; past it the item is ``too_many``.
MAX_CANDIDATES = 5
#: The most related files an unclear item, or the "also in the file" line, lists.
MAX_RELATED = 5
#: The most files one read may name for one item; past it the read is unusable.
MAX_PICKS = 40
#: The kinds of matter file a reply can attach: a PDF, and an Outlook email the seat renders to a PDF.
SENDABLE = frozenset({"pdf", "msg"})
#: Words that make an item ask for every file that carries its words.
_EVERY = frozenset({"all", "every", "each", "both"})
#: Words that end the head of an item's noun phrase: "the report FROM Dr. Example".
_PREPOSITIONS = frozenset("from of for by on in re regarding dated at to with about between".split())
#: Head words that end in "s" and name one thing ("policy limits"); "-is", "-us" and "-ss" are singular too.
_SINGULAR_S = frozenset({"limits", "series", "news", "means", "species"})


class Unusable(ValueError):
    """A run's file is not what its brief asks for; the kind runs it once more, then stops."""


# -- what a run left --------------------------------------------------------------------------------------


def check_items(raw: Any, request: str) -> list[dict[str, Any]]:
    """The split run's items.json as code takes it: ``[{"n", "asked"}]``, numbered from 1. Every ``asked`` must
    be a run of the request's own words and enough to name a document; one that is not makes the run
    unusable. The same words twice are one item. An empty list is the request naming no document."""
    if not isinstance(raw, dict) or not isinstance(raw.get("items"), list):
        raise Unusable("items.json holds no items list")
    out: list[dict[str, Any]] = []
    for entry in raw["items"]:
        asked = entry.get("asked") if isinstance(entry, dict) else None
        if not isinstance(asked, str) or not own_words(asked, request) or not real_phrase(asked):
            raise Unusable("an item is not the request's own words")
        if norm(asked) not in {norm(i["asked"]) for i in out}:
            out.append({"n": len(out) + 1, "asked": " ".join(asked.split())})
    if len(out) > MAX_ITEMS:
        raise Unusable(f"more than {MAX_ITEMS} items")
    return out


def parse_picks(raw: Any, items: list[dict[str, Any]], index: list[dict[str, Any]]) -> dict[int, list[str]]:
    """A find run's picks.json as code takes it: item number -> the listed file ids it names, in order. Exactly
    one entry per item, and every id one of the listing's; anything else makes the run unusable."""
    if not isinstance(raw, dict) or not isinstance(raw.get("items"), list):
        raise Unusable("picks.json holds no items list")
    wanted, listed = {int(i["n"]) for i in items}, {str(r["id"]) for r in index}
    out: dict[int, list[str]] = {}
    for entry in raw["items"]:
        n = entry.get("n") if isinstance(entry, dict) else None
        files = entry.get("files") if isinstance(entry, dict) else None
        if type(n) is not int or n not in wanted or n in out or not isinstance(files, list):
            raise Unusable("an entry names no item, an item twice, or no files list")
        if len(files) > MAX_PICKS or not all(isinstance(f, str) and f in listed for f in files):
            raise Unusable("an entry names a file the listing does not hold")
        out[n] = list(dict.fromkeys(files))
    if set(out) != wanted:
        raise Unusable("an item has no entry")
    return out


def disagreed(a: dict[int, list[str]], b: dict[int, list[str]]) -> list[int]:
    """The items two reads name different files for."""
    return sorted(n for n in a if set(a[n]) != set(b.get(n, [])))


def agreed(runs: list[dict[int, list[str]]], n: int) -> tuple[list[str] | None, str, list[str]]:
    """Item ``n``'s settled files (those two reads name alike, or None), how (``two``, ``third`` or ``none``),
    and every file any read named."""
    named = [r[n] for r in runs]
    union = list(dict.fromkeys(f for files in named for f in files))
    if set(named[0]) == set(named[1]):
        return named[0], "two", union
    for third in named[2:3]:
        for other in named[:2]:
            if set(third) == set(other):
                return third, "third", union
    return None, "none", union


# -- reading the request's own words ------------------------------------------------------------------------


def plural(asked: str) -> bool:
    """Does the item ask for every file carrying its words? Its head (its words before the first preposition)
    starts with "all", "every", "each" or "both" ("all bills from Example Hospital", "the both"), or its head
    noun, the head's last word, is a plural: it ends in "s" but not "is", "us" or "ss" ("diagnosis",
    "status") and is not one of :data:`_SINGULAR_S`. In doubt it is not: several files are then ambiguous."""
    head = []
    for w in re.findall(r"[a-z0-9]+", asked.casefold()):
        if w in _PREPOSITIONS:
            break
        head.append(w)
    if len(head) > 1 and _EVERY & set(head[:2]):
        return True
    last = head[-1] if head else ""
    return len(last) > 3 and last.endswith("s") and not last.endswith(("is", "us", "ss")) and last not in _SINGULAR_S


# -- settling ---------------------------------------------------------------------------------------------


def _row(r: dict[str, Any], **extra: Any) -> dict[str, Any]:
    keys = ("id", "name", "folder", "type", "size", "sha256", "page_count")
    return {**{k: r.get(k) for k in keys}, **extra}


def _one_per_bytes(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out = []
    for r in rows:
        key = str(r.get("sha256") or f"id:{r['id']}")
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def _not_internal(rows: list[dict[str, Any]], asked: str, marks: Marks) -> list[dict[str, Any]]:
    return [r for r in rows if not internal(r.get("name"), {"asked": asked}, marks, r.get("folder"))]


def _whole_named(asked: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return _one_per_bytes([r for r in rows if names_whole({"asked": asked}, r.get("name"), r.get("folder"))])


def _carrying(asked: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in rows if text_matches(r.get("name"), {"asked": asked}) > 0]


def _related(asked: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    hits = [r for r in rows if relates(r.get("name"), r.get("folder"), asked)]
    hits.sort(key=lambda r: -score(f"{r.get('name') or ''} {r.get('folder') or ''}", {"asked": asked}))
    return hits[:MAX_RELATED]


def _prepared(r: dict[str, Any], pages: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """One file as it would go (with its pages when the item states them), or its refusal."""
    if str(r.get("type") or "").lower().lstrip(".") not in SENDABLE:
        return None, _row(r, why="not_pdf")
    count = r.get("page_count")
    if not pages:
        if int(r.get("size") or 0) > MAX_FILE_BYTES:
            return None, _row(r, why="too_large")
        return _row(r, pages=""), None
    if type(count) is not int or count < 1:
        return None, _row(r, why="could_not", pages=pages)
    spans = pages_mod.spans(pages, count)
    if any(s < 1 or e < s or e > count for s, e in spans):
        return None, _row(r, why="pages_outside", pages=pages)
    cut = sum(e - s + 1 for s, e in spans)
    if cut > MAX_EXTRACT_PAGES:
        return None, _row(r, why="cut_too_long", pages=pages)
    # The attachment is the cut: its page count is the pages cut; the file's own stays as ``source_pages``.
    return _row(r, pages=",".join(f"{s}-{e}" if e != s else str(s) for s, e in spans), page_count=cut,
                source_pages=count), None  # fmt: skip


def _send(asked: str, files: list[dict[str, Any]], out: dict[str, Any], *, whole: bool = False) -> dict[str, Any]:
    """The files as they go. A file the request names ``whole`` goes whole, whatever page-like words its name
    carries ("Exhibit P.3"); otherwise the pages the item's words state, read whole, are cut from its one file,
    and page words code cannot read whole make every file "tell me which pages"."""
    stated = "" if whole else pages_mod.stated(asked)
    if stated is None:
        return {**out, "outcome": "not_attached", "refused": [_row(r, why="pages_unclear") for r in files]}
    if stated and len(files) > 1:
        return {**out, "outcome": "ambiguous", "candidates": [_row(r) for r in files[:MAX_CANDIDATES]]}
    pages = stated
    sent, refused = [], []
    for r in files:
        ok, no = _prepared(r, pages)
        sent += [ok] if ok else []
        refused += [no] if no else []
    return {**out, "outcome": "attached" if sent else "not_attached", "files": sent, "refused": refused}


def _from_reads(
    asked: str, picked: list[dict[str, Any]], usable: list[dict[str, Any]], marks: Marks, out: dict[str, Any]
) -> dict[str, Any]:
    """The item's outcome from the files two reads named alike (``usable``: the listing less internal papers)."""
    kept = _one_per_bytes(_not_internal(picked, asked, marks))
    if picked and not kept:
        return {**out, "outcome": "internal"}
    if not kept:
        related = _related(asked, usable)
        if related:
            return {**out, "outcome": "unclear", "related": [_row(r) for r in related]}
        return {**out, "outcome": "not_found"}
    if len(kept) == 1 or (plural(asked) and len(_carrying(asked, kept)) == len(kept)):
        return _send(asked, kept, out)
    if len(kept) <= MAX_CANDIDATES:
        return {**out, "outcome": "ambiguous", "candidates": [_row(r) for r in kept]}
    return {**out, "outcome": "too_many", "count": len(kept), "candidates": [_row(r) for r in kept]}


def decide(
    item: dict[str, Any], runs: list[dict[int, list[str]]], index: list[dict[str, Any]], marks: Marks = NO_MARKS
) -> dict[str, Any]:
    """One item's one outcome, by the rules of this module's docstring."""
    asked, n = item["asked"], int(item["n"])
    by_id = {str(r["id"]): r for r in index}
    files, how, union = agreed(runs, n)
    out: dict[str, Any] = {"n": n, "asked": asked, "agree": how, "files": [], "refused": []}
    usable = _not_internal(index, asked, marks)
    # A plural item never takes the whole-name shortcut: "all police reports" is every one of them.
    whole = [] if plural(asked) else _whole_named(asked, usable)
    if len(whole) > 1:
        return {**out, "outcome": "ambiguous", "candidates": [_row(r) for r in whole[:MAX_CANDIDATES]]}
    if whole:
        also = [r for r in _one_per_bytes([whole[0], *_carrying(asked, usable)]) if r is not whole[0]]
        return {**_send(asked, whole, out, whole=True), "also": [_row(r) for r in also[:MAX_RELATED]]}
    if files is None:
        among = _one_per_bytes(_not_internal([by_id[f] for f in union], asked, marks))
        if not among:
            return {**out, "outcome": "internal"}
        if len(among) == 1:  # byte-identical copies are one document: never "more than one could be"
            return {**out, "outcome": "unclear", "related": [_row(r) for r in among]}
        return {**out, "outcome": "ambiguous", "candidates": [_row(r) for r in among[:MAX_CANDIDATES]]}
    return _from_reads(asked, [by_id[f] for f in files], usable, marks, out)


def facts_needed(
    items: list[dict[str, Any]], runs: list[dict[int, list[str]]], index: list[dict[str, Any]]
) -> list[str]:
    """The listed files code needs the sha256 and page count of to settle: every file a read named, every
    file an item names whole, and every file carrying an item's every word. No other file is read."""
    need: list[str] = [f for run in runs for files in run.values() for f in files]
    for item in items:
        need += [str(r["id"]) for r in index if names_whole({"asked": item["asked"]}, r.get("name"), r.get("folder"))]
        need += [str(r["id"]) for r in _carrying(item["asked"], index)]
    return list(dict.fromkeys(need))


def _over(attach: list[dict[str, Any]]) -> str:
    if len(attach) > MAX_FILES:
        return "count"
    if sum(int(f.get("size") or 0) for f in attach) > MAX_TOTAL_BYTES:
        return "size"
    try:
        batches_mod.batches(attach)
    except batches_mod.BatchesRefused:
        return "replies"
    return ""


def settle(
    request: str,
    items: list[dict[str, Any]],
    index: list[dict[str, Any]],
    runs: list[dict[int, list[str]]],
    marks: Marks = NO_MARKS,
) -> dict[str, Any]:
    """Every item's one outcome, and the files the request's replies attach (each document once, in item
    order). Past the request's limits nothing is attached and every item that had files is ``over_limit``."""
    if len(runs) < 2:
        raise ValueError("settling needs two reads")
    if any(not own_words(i["asked"], request) for i in items):
        raise Unusable("an item is not the request's own words")
    decided = [decide(i, runs, index, marks) for i in items]
    attach, seen = [], set()
    for f in (f for d in decided for f in d.get("files") or []):
        key = (str(f.get("sha256") or f"id:{f['id']}"), str(f.get("pages") or ""))
        if key not in seen:
            seen.add(key)
            attach.append(f)
    reason = _over(attach)
    if reason:
        decided = [{**d, "outcome": "over_limit", "over": reason} if d.get("files") else d for d in decided]
        attach = []
    return {"items": decided, "attach": attach}


__all__ = [
    "MAX_CANDIDATES",
    "MAX_PICKS",
    "MAX_RELATED",
    "SENDABLE",
    "Unusable",
    "agreed",
    "check_items",
    "decide",
    "disagreed",
    "facts_needed",
    "parse_picks",
    "plural",
    "settle",
]
