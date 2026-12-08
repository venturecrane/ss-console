"""What is sent and what the reply says, decided by code from the held selection: the send's values.

For each item, in the request's order:

* ``not_found``, ``other_matter``: nothing attached;
* ``ambiguous``: nothing attached for it; its candidates (names with their folders) are named;
* ``found`` and ``other_recipient``: its files, less any internal paper the item's own words do not name
  (``internal`` when none is left); more files than one request carries attaches nothing for the item and
  names them (``too_many``); a file that is not a PDF (``not_pdf``), a whole file over the one-email limit
  (``too_large``), a cut of more pages than one cut may hold (``cut_too_long``), or a source too large to
  cut from (``too_large_source``), is named and not attached. ``other_recipient`` goes to the requester
  only.

When everything to attach together would pass what one request's replies carry (files or bytes), nothing
is attached (``over_limit``) and the seat's reply names the files instead. No sentence is written here:
the seat writes the reply from these values, in the words records_contract fixes, so the firm reads the
same words whichever route sent the documents.
"""

from __future__ import annotations

from typing import Any

from packs.law_ca.records.rules import Rules
from packs.law_ca.records.selection import page_span

Files = dict[str, dict[str, Any]]


def _label(f: dict[str, Any]) -> str:
    return f"{f['name']} ({f['folder']})" if f["folder"] else f["name"]


def _pages_of(entry: dict[str, Any], f: dict[str, Any]) -> int | None:
    span = page_span(entry["pages"], f["page_count"], uncountable=f["page_count"] is None)
    return span[1] - span[0] + 1 if span else f["page_count"]


def _bytes_of(entry: dict[str, Any], f: dict[str, Any]) -> int:
    """What the file adds to a reply: its size, or a cut's share of it by pages (its size when unknown)."""
    size = f["size"] or 0
    pages, count = _pages_of(entry, f), f["page_count"]
    return -(-size * pages // count) if entry["pages"] and pages and count else size


def _limit(entry: dict[str, Any], f: dict[str, Any], rules: Rules) -> str | None:
    """Why one chosen file cannot be attached, as the outcome code; None when it can."""
    if entry.get("unsearched"):
        return str(entry["unsearched"])  # a combined file not searched for the pages asked: never sent whole
    if f["ext"] != "pdf":
        return "not_pdf"
    if not entry["pages"]:
        return "too_large" if (f["size"] or 0) > rules.max_file_bytes else None
    if (_pages_of(entry, f) or 0) > rules.max_cut_pages:
        return "cut_too_long"
    return "too_large_source" if (f["size"] or 0) > rules.max_source_bytes else None


def _row(entry: dict[str, Any], f: dict[str, Any]) -> dict[str, Any]:
    row = {k: f[k] for k in ("file_id", "name", "folder", "size")}
    return {**row, "pages": entry["pages"], "page_count": _pages_of(entry, f)}


def _found(item: dict[str, Any], files: Files, marks: dict[str, Any], rules: Rules) -> dict[str, Any]:
    """A found item's outcome: what it attaches and what it names instead."""

    def internal(e: dict[str, Any]) -> bool:
        f = files[e["file_id"]]
        return rules.internal(f["name"], f["folder"], item["asked"], marks)

    chosen = [e for e in item["files"] if not internal(e)]
    if not chosen:
        return {"outcome": "internal", "files": [], "refused": []}
    if len(chosen) > rules.max_files:
        rows = [_row(e, files[e["file_id"]]) for e in chosen]
        return {"outcome": "too_many", "files": [], "refused": rows, "count": len(chosen)}
    attach, refused = [], []
    for e in chosen:
        why = _limit(e, files[e["file_id"]], rules)
        row = _row(e, files[e["file_id"]])
        (refused if why else attach).append({**row, "why": why} if why else row)
    return {"outcome": "attached" if attach else refused[0]["why"], "files": attach, "refused": refused}


def _ambiguous(item: dict[str, Any], files: Files, marks: dict[str, Any], rules: Rules) -> dict[str, Any]:
    """The candidates a reply may name: never an internal paper the item's words do not name. One left is
    the document (found); none left, nothing in the matter's file is it (not found)."""
    left = [
        c for c in item["candidates"] if not rules.internal(files[c]["name"], files[c]["folder"], item["asked"], marks)
    ]
    if len(left) == 1:
        return _found({**item, "files": [{"file_id": left[0], "pages": ""}]}, files, marks, rules)
    if not left:
        return {"outcome": "not_found"}
    return {
        "outcome": "ambiguous",
        "candidates": [{k: files[c][k] for k in ("file_id", "name", "folder")} for c in left],
    }


def outcomes(items: list[dict[str, Any]], files: Files, marks: dict[str, Any], rules: Rules) -> list[dict[str, Any]]:
    """Each item with its outcome, the files it attaches, and the files it names instead."""
    out = []
    for item in items:
        base = {"n": item["n"], "asked": item["asked"], "files": [], "refused": [], "candidates": []}
        base |= {"for_another_person": item["for_another_person"], "matter": item.get("matter", "")}
        if item["reason"] in ("found", "other_recipient"):
            got = _found(item, files, marks, rules)
            out.append({**base, **got, "to_requester_only": item["reason"] == "other_recipient"})
        elif item["reason"] == "ambiguous":
            out.append({**base, **_ambiguous(item, files, marks, rules)})
        else:
            out.append({**base, "outcome": item["reason"]})
    return out


def overflow(decided: list[dict[str, Any]], files: Files, rules: Rules) -> str | None:
    """Why everything to attach together passes what one request's replies carry, or None when it fits:
    ``count`` (more files than a request carries), ``size`` (more bytes), or ``replies`` (the files will
    not pack into the replies a request may take)."""
    attach = [f for d in decided for f in d["files"]]
    sized = [{**f, "size": _bytes_of({"pages": f["pages"]}, files[f["file_id"]])} for f in attach]
    if len(attach) > rules.max_files:
        return "count"
    if sum(f["size"] for f in sized) > rules.max_total_bytes:
        return "size"
    return None if rules.fits_replies(sized) else "replies"


#: The check's findings that hold the send for SMD's review on the seat.
HOLDING_FINDINGS = ("wrong_file", "another_matter", "internal_paper", "about_another_person")


def held(
    chosen: list[dict[str, Any]], files: Files, findings: list[dict[str, Any]], rules: Rules
) -> list[dict[str, Any]]:
    """What holds the send for SMD's review, as ``{n, code}``: it can only add a hold, never lift one.

    The check's findings that doubt a chosen file or whose record it is, a check that did not finish, an
    item about someone other than the client, and an item none of whose chosen files shares a word with
    the item's own words (the lane's ranking words, records_contract.relate)."""
    # A doubt the check could not tie to an item is a doubt about the whole check: held as check_missing,
    # the one code the seat takes with no item number.
    out = [
        {"n": f["n"], "code": f["code"]} if f["n"] is not None else {"n": None, "code": "check_missing"}
        for f in findings
        if f["code"] in HOLDING_FINDINGS
    ]
    out += [{"n": None, "code": "check_missing"} for f in findings if f["code"] == "could_not_read"]
    for item in chosen:
        if item["for_another_person"]:
            out.append({"n": item["n"], "code": "about_another_person"})
        rows = [files[e["file_id"]] for e in item["files"]]
        if rows and not any(rules.relates(f["name"], f["folder"], item["asked"]) for f in rows):
            out.append({"n": item["n"], "code": "unrelated_name"})
    return [dict(t) for t in dict.fromkeys(tuple(sorted(h.items(), key=str)) for h in out)]


def payload(matter: str, decided: list[dict[str, Any]], files: Files, rules: Rules) -> dict[str, Any]:
    """The send's values: the items and what to attach (nothing when it would pass the limits). No sentence:
    the seat writes the reply from these values, in the words records_contract fixes."""
    limit = overflow(decided, files, rules)
    held_all = limit is not None
    attach = [] if held_all else [f for d in decided for f in d["files"]]
    items = [
        {
            "n": d["n"],
            "asked": d["asked"],
            "outcome": "over_limit" if held_all and d["files"] else d["outcome"],
            "files": d["files"],
            "refused": d["refused"],
            "candidates": d["candidates"],
            "count": d.get("count", len(d["files"])),
            "to_requester_only": bool(d.get("to_requester_only")),
            "for_another_person": bool(d.get("for_another_person")),
            **({"matter": d["matter"]} if d.get("matter") else {}),
            **({"over": limit} if held_all and d["files"] else {}),
        }
        for d in decided
    ]
    return {"matter": matter, "items": items, "attach": attach}
