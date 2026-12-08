"""The matter's listing, and the select run's answer held to it: values only, every file id this matter's.

The Doorway's ``listing`` read is the seat's own listing of the envelope's one matter::

    {"files": [{"file_id", "name", "folder", "size", "page_count", "ext"}]}

The select agent returns ``select.json``::

    {"items": [{"asked": "a run of the request's own words",
                "reason": "found | not_found | ambiguous | other_matter | other_recipient",
                "files": [{"file_id", "pages": "3-11" (absent or "" for the whole file)}],
                "candidates": ["file_id", ...],
                "matter": "the other matter as the request names it (other_matter only)",
                "for_another_person": true | false (required, a real boolean)}]}

An answer code cannot hold to the request and the listing is refused whole, with the reason: an ``asked``
that is not the request's own words, a file id that is not in this matter's listing (another matter's
file of the same name is never taken), a reason it does not know, a page range outside the file's pages,
an ``ambiguous`` with fewer than two or more than five candidates. A refused answer is asked once more;
a second refusal holds the job. Nothing the agent wrote besides these values is kept.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from packs.law_ca.records.rules import Rules

REASONS = ("found", "not_found", "ambiguous", "other_matter", "other_recipient", "narrow")
MIN_CANDIDATES, MAX_CANDIDATES = 2, 5
_RANGE = re.compile(r"^\s*(\d+)\s*(?:-|–|to|through)\s*(\d+)\s*$|^\s*(\d+)\s*$")


class Refused(ValueError):
    """The answer cannot be held to the request and the listing; the message says why."""


def listing(raw: Any) -> dict[str, dict[str, Any]]:
    """The matter's files by id, each with its name, folder, size and page count (None when not counted)."""
    rows = raw.get("files") if isinstance(raw, dict) else None
    if not isinstance(rows, list):
        raise Refused("the listing holds no files")
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        if not isinstance(r, dict) or not isinstance(r.get("file_id"), str) or not isinstance(r.get("name"), str):
            raise Refused("a listed file has no id or name")
        size, count = r.get("size"), r.get("page_count")
        out[r["file_id"]] = {
            "file_id": r["file_id"],
            "name": r["name"],
            "folder": str(r.get("folder") or ""),
            "size": size if type(size) is int and size >= 0 else None,
            "page_count": count if type(count) is int and count > 0 else None,
            "ext": str(r.get("ext") or "").lower().lstrip("."),
        }
    return out


def page_span(pages: Any, count: int | None, *, uncountable: bool = False) -> tuple[int, int] | None:
    """A stated range as (first, last), or None for the whole file; Refused when it is not inside the file.

    ``uncountable``: the file cannot be counted at all (not a PDF, or past what the seat fetches), so the
    range is kept as stated and the send names the file instead of cutting it (decide.py); the seat checks
    again. An unknown count on a file that can be counted is refused, never guessed."""
    if pages in (None, ""):
        return None
    m = _RANGE.match(str(pages))
    if m is None:
        raise Refused(f"pages {pages!r} is not a page range")
    first = int(m.group(1) or m.group(3))
    last = int(m.group(2) or m.group(3))
    if count is None and uncountable and 1 <= first <= last:
        return first, last
    if count is None or not 1 <= first <= last <= count:
        raise Refused(f"pages {pages!r} are not inside the file's pages")
    return first, last


def uncountable(f: dict[str, Any], rules: Rules) -> bool:
    """A file whose pages the seat will not count: not a PDF, or past what it fetches to cut from."""
    return f["ext"] != "pdf" or (f["size"] or 0) > rules.max_source_bytes


def _ids(raw: Any, files: dict[str, dict[str, Any]], what: str) -> list[str]:
    if not isinstance(raw, list) or any(not isinstance(x, str) for x in raw):
        raise Refused(f"{what} is not a list of file ids")
    missing = [x for x in raw if x not in files]
    if missing:
        raise Refused(f"{what} names a file that is not in this matter's listing: {missing[0]}")
    return list(dict.fromkeys(raw))


#: (file id) -> the file's page count, fetched for a range on a file the listing does not count; None
#: when it cannot be counted (the range is then refused, never guessed).
CountOf = Callable[[str], "int | None"]


_SEVERAL = re.compile(r"\s*(?:,|;|\band\b)\s*")


def _ranges(pages: Any) -> list[str]:
    """The ranges one entry states: "3-5, 9-11" is two; none is the whole file."""
    if pages in (None, ""):
        return [""]
    parts = [p for p in _SEVERAL.split(str(pages)) if p.strip()]
    return parts or [""]


def _files(raw: Any, files: dict[str, dict[str, Any]], count_of: CountOf | None, rules: Rules) -> list[dict[str, Any]]:
    """Each chosen file and range, once: a file listed twice with two ranges, or one entry stating several,
    is a cut for each range, never only the last."""
    if not isinstance(raw, list) or any(not isinstance(x, dict) for x in raw):
        raise Refused("an item's files are not a list")
    _ids([x.get("file_id") for x in raw], files, "an item's files")
    out: list[dict[str, Any]] = []
    for x in raw:
        fid = x["file_id"]
        for pages in _ranges(x.get("pages")):
            f = files[fid]
            if pages and f["page_count"] is None and count_of is not None and not uncountable(f, rules):
                files[fid] = f = {**f, "page_count": count_of(fid)}  # counted now, for a range only
            span = page_span(pages, f["page_count"], uncountable=uncountable(f, rules))
            entry = {"file_id": fid, "pages": f"{span[0]}-{span[1]}" if span else ""}
            if entry not in out:
                out.append(entry)
    return out


def _item(
    n: int, raw: Any, request: str, files: dict[str, dict[str, Any]], rules: Rules, count_of: CountOf | None
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise Refused("an item is not an object")
    asked = " ".join(str(raw.get("asked") or "").split())
    if not asked or not rules.verbatim(asked, request):
        raise Refused("an item is not in the request's own words")
    if not rules.real_phrase(asked):
        raise Refused(f"an item's words {asked!r} are too few to name a document")
    reason = raw.get("reason")
    if reason not in REASONS:
        raise Refused(f"an item's reason {reason!r} is not one code knows")
    another = raw.get("for_another_person")
    if type(another) is not bool:
        raise Refused("an item's for_another_person is not true or false")
    item = {"n": n, "asked": asked, "reason": reason, "files": [], "candidates": [], "for_another_person": another}
    if reason == "other_matter":
        matter = " ".join(str(raw.get("matter") or "").split())
        if matter and not rules.verbatim(matter, request):
            raise Refused("an item's other matter is not in the request's own words")
        item["matter"] = matter
    if reason == "narrow":
        # Pages of one combined file by date, provider or visit: code finds them (narrow.py), never a guess.
        item["files"] = _files(raw.get("files"), files, None, rules)
        if len(item["files"]) != 1 or item["files"][0]["pages"]:
            raise Refused("a narrow item names one file and no pages")
    if reason in ("found", "other_recipient"):
        item["files"] = _files(raw.get("files"), files, count_of, rules)
        if not item["files"]:
            raise Refused("a found item names no file")
    if reason == "ambiguous":
        item["candidates"] = _ids(raw.get("candidates"), files, "an item's candidates")
        if not MIN_CANDIDATES <= len(item["candidates"]) <= MAX_CANDIDATES:
            raise Refused("an ambiguous item needs two to five candidates")
    return item


def parse(
    answer: Any, request: str, files: dict[str, dict[str, Any]], rules: Rules, count_of: CountOf | None = None
) -> list[dict[str, Any]]:
    """The answer's items, numbered from 1, each held to the request and this matter's listing.

    A page range on a file the listing does not count is judged against the count ``count_of`` fetches,
    written into ``files`` so what follows reads the same count; a whole file needs no count here (the
    seat names and counts it at send)."""
    items = answer.get("items") if isinstance(answer, dict) else None
    if not isinstance(items, list) or not items:
        raise Refused("the answer carried no items")
    if len(items) > rules.max_items:
        raise Refused(f"the answer names more than {rules.max_items} items")
    return [_item(n, raw, request, files, rules, count_of) for n, raw in enumerate(items, start=1)]
