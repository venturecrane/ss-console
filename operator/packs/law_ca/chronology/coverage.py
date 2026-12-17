"""Every page read as the client's ends somewhere the firm can see it, or nothing is filed (``pages_unaccounted``).

WHY (2026-12-16). A real 363-page chronology met its bar and was filed while ten visits a person later found in
its records had no entry, no exhibit and no line in the review notes. The bar (measure.py) samples the visits
that exist and compares each entry with its own pages: a page that was read and landed in no visit is never in
its sample, so nothing counted it.

THE CHECK, before anything is filed. Each page ``whose`` judged the client's must end in at least one of:

* a visit with an entry: a page of a visit whose entry is a row of the chronology, or a page a row cites;
* an exhibit: a page an exhibit filed with the chronology holds, or a page of a file whose exhibit part was too
  large to file (the notes name it);
* a named line in the review notes: a page left out with its reason (a failed transcription, a non-record or
  undated page no visit holds, part of a page no visit holds), a page whose picture could not be made, a page
  the readers did not report but the job kept, or a page of a visit the notes name as not written;
* billing material, as the cut treats it (``billing_pages``): every page the cut called billing, every page with
  a billed line (read, or kept apart as unread), and every page of a bill-sorted file the cut never took. Each is
  on the worksheet, or the notes name it as a bill page left out of the entries (``billing_left_out``).

A second hold (``entries_undated``): a row filed under no visit date, or a visit the notes name as not written,
means the chronology is not done; it goes to the workspace with the counts.

A page set aside as a duplicate, as another person's or a co-client's, or in a file not read is never the
client's read page, so it is never counted here. Any page in none of the four holds the job, naming how many
pages of how many files: the file names are the firm's and stay out of the reason, as records_unaccounted keeps
them out (the saved value names each page for the person who clears it).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from typing import Any

from packs.law_ca.chronology import pages

STOP = "pages_unaccounted"


def _keys(items: Iterable[Any]) -> set[str]:
    """The page keys of ``items``: {file, page} records or [file, page, ...] lists."""
    out = set()
    for x in items or []:
        if isinstance(x, dict):
            out.add(pages.key(x["file"], x["page"]))
        else:
            out.add(pages.key(x[0], x[1]))
    return out


def _visit_pages(v: dict[str, Any]) -> set[str]:
    return _keys([*(v.get("pages") or []), *(v.get("cited") or []), *(v.get("kept_pages") or [])])


def visit_ids(cite: dict[str, Any], visits: list[dict[str, Any]], entry_ids: set[str]) -> tuple[set[str], set[str]]:
    """The visits whose entry is a row of the chronology, and those the notes name as not written: an entry not
    written by its id, a visit given no entry by its date and facility, one notes line for one visit."""
    filed = {i for r in cite.get("rows") or [] for i in r.get("entries") or []}
    lines = list(cite.get("not_written") or [])
    named = {str(n["vid"]) for n in lines if n.get("vid")}
    left = Counter((n.get("date"), n.get("provider")) for n in lines if not n.get("vid"))
    for v in visits:
        key = (v.get("date"), v.get("facility"))
        if v["vid"] not in filed | named | entry_ids and left[key] > 0:
            left[key] -= 1
            named.add(v["vid"])
    return filed, named


def accounted(results: dict[str, Any], notes_left_out: list[dict[str, Any]]) -> set[str]:
    """Every page the chronology, its exhibits, its notes or its worksheet holds (the module's four places)."""
    planned, held, cut, cite, made = (results[k] for k in ("pages", "whose", "visits", "cite", "exhibits"))
    entry_ids = {str(e["id"]) for e in results["measure"].get("entries") or []}
    filed, named = visit_ids(cite, cut.get("visits") or [], entry_ids)
    out: set[str] = set()
    for v in cut.get("visits") or []:
        if v["vid"] in filed or v["vid"] in named:
            out |= _visit_pages(v)
    out |= _keys(c for r in cite.get("rows") or [] for c in r.get("cites") or [])
    out |= _keys(p for x in made.get("exhibits") or [] for p in x.get("pages") or [])
    too_large = {x["file"] for x in made.get("too_large") or []}
    out |= {pages.key(f["file"], p["page"]) for f in planned["files"] if f["file"] in too_large for p in f["pages"]}
    out |= _keys(notes_left_out) | _keys(held.get("left_out") or []) | _keys(held.get("unreported_kept") or [])
    out |= _keys(planned.get("unshown") or []) | _keys(cite.get("unshown") or [])
    return out | billing_pages(results)


def billing_pages(results: dict[str, Any]) -> set[str]:
    """Every page of billing material, as the cut treats it: a page the cut called billing, a page with a billed
    line (read or unread), and a page of a file the sorter called a bill that the cut never took (a cut that does
    not cut bill files leaves every page of one to the worksheet). A bill file's page the cut did take is judged
    by the cut: in a visit, or residual for its own reason. Each is on the worksheet or named in the notes
    (``billing_left_out``), so none of them holds the job."""
    planned, held, cut, cite = (results[k] for k in ("pages", "whose", "visits", "cite"))
    residual = cut.get("residual") or []
    taken = _keys([p for v in cut.get("visits") or [] for p in v.get("pages") or []]) | _keys(residual)
    bills = set(planned.get("bills") or [])
    out = {k for f in planned["files"] if f["file"] in bills
           for p in f["pages"] if (k := pages.key(f["file"], p["page"])) not in taken}  # fmt: skip
    out |= {pages.key(f, p) for f, p, why in residual if why == "billing"}
    return out | _keys(cite.get("billing") or []) | _keys(held.get("unread_billing") or [])


def billing_left_out(results: dict[str, Any]) -> list[dict[str, Any]]:
    """The client's billing pages no billed line (read or unread) names, each ``{file, page, code: "billing"}``
    for the notes' "Pages left out": a statement of payments, or a bill page whose lines were not read."""
    held, cite = results["whose"], results["cite"]
    mine = {k for k, v in held["verdicts"].items() if v.get("verdict") == "client"}
    named = _keys(cite.get("billing") or []) | _keys(held.get("unread_billing") or [])
    lost = (billing_pages(results) & mine) - named
    order = [(f["file"], int(p["page"])) for f in results["pages"]["files"] for p in f["pages"]]
    return [{"file": f, "page": p, "code": "billing"} for f, p in order if pages.key(f, p) in lost]


def unaccounted(results: dict[str, Any], notes_left_out: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The client's read pages in none of the four places, in file and page order, each ``{file, page}``."""
    mine = {k for k, v in results["whose"]["verdicts"].items() if v.get("verdict") == "client"}
    lost = mine - accounted(results, notes_left_out)
    order = [(f["file"], int(p["page"])) for f in results["pages"]["files"] for p in f["pages"]]
    return [{"file": f, "page": p} for f, p in order if pages.key(f, p) in lost]


#: The stop of a chronology with an entry no visit date dates, or a visit the notes name as not written.
UNDATED = "entries_undated"


def undated(cite: dict[str, Any]) -> tuple[int, int]:
    """(rows filed under no visit date, visits named as not written): a chronology with either is not done
    (2026-12-16: a real chronology carried entries under "Date not stated" and visits it never wrote)."""
    rows = sum(1 for r in cite.get("rows") or [] if not r.get("date"))
    return rows, len(cite.get("not_written") or [])


def undated_reason(rows: int, visits: int) -> str:
    """The hold's reason: counts only."""
    return f"{rows} entries have no visit date and {visits} visits were not written"


def reason(lost: list[dict[str, Any]]) -> str:
    """The hold's reason: counts only."""
    files = len({x["file"] for x in lost})
    return f"{len(lost)} pages of {files} files read as the client's are in no entry, exhibit, review note or worksheet"


__all__ = [
    "STOP",
    "UNDATED",
    "accounted",
    "billing_left_out",
    "billing_pages",
    "reason",
    "unaccounted",
    "undated",
    "undated_reason",
    "visit_ids",
]
