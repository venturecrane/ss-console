"""``row_tools exhibit``: a records, bills or other exhibit built by the drafting lane's own exhibit code, at $0.

    row_tools exhibit <row> records|bills|other <letter> <file id>[:without=<pages>]... [--patient-of-record "<name>|<why>"]

WHY (a $0 rerun of a past request, 2026-12-16): a lead built a records exhibit by hand with six pages of another
person's report in it, and a bills exhibit without four of the matter's bills. The lane's exhibit code
(jobs/drafting/exhibits.py ``read_pages``, ``decide``, ``build``, ``check``, with exhibit_pages_rules) already reads
every page, leaves another person's page out and names it, and builds the PDF as a cover and the kept pages; this
verb runs it on the files the lead fetched (``row_tools fetch``) and the pages already saved for them (``read``,
``save``, prepare), so a scan is decided from its saved reading and nothing is paid. Nothing is filed, and no check
depends on it: result_check reads every filed page itself (exhibit_check.py).

The matter's clients (the seat's ``client_names``) are laid out first in ``case-files/clients.json``; on a matter of
several clients the exhibit is the client most of its pages are. ``--patient-of-record`` builds a decedent's or a
minor's records as that person's (set the same on the result entry, and name them in the reply). ``:without=3-5,9``
leaves those pages of a file out. Printed: the PDF, each page left out or kept for review by code (ids, page numbers
and codes), each page still to read, and for a bills exhibit each bill of the listing it does not hold.

``other``: any other exhibit, such as scene photographs or documents. It keeps every page given (a fax cover, a
photograph); only a page whose patient label is another person's (exhibit_check ``foreign``) refuses the build until
it is left out with ``:without=``.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import person, whose
from workrunner_adapters import exhibit_check as xc
from workrunner_adapters.chron_records import is_pdf
from workrunner_adapters.row_tools import CASE_FILES, filed_reading, write_whole

KINDS = {
    xc.RECORDS: ("MEDICAL RECORDS", "medical_records"),
    xc.BILLS: ("MEDICAL BILLS", "billing"),
    xc.OTHER_KIND: ("EXHIBIT", "other"),
}
_LETTER = re.compile(r"^[A-Z]$")
_ID = re.compile(r"^(?P<id>[^:\s]+)(?::without=(?P<pages>[\d,\-]+))?$")


def clients(seat: Any, home: Path, row: dict[str, Any]) -> str:
    """The matter's clients as the seat's client card has them, in ``case-files/clients.json``; the count or a code."""
    (home / CASE_FILES / xc.CLIENTS).unlink(missing_ok=True)  # an earlier read never stands in for this one
    if not row.get("matter_id"):
        return "no_matter"
    got = seat("client_names", {"matter_id": str(row["matter_id"])})
    people = [c for c in got.get("clients") or [] if isinstance(c, dict) and str(c.get("name") or "").strip()]
    if not got.get("ok") or not people:
        return f"clients_{got.get('error') or 'none'}"
    write_whole(home / CASE_FILES / xc.CLIENTS, json.dumps(people, indent=1))
    return str(len(people))


def _facts(person: dict[str, Any]) -> dict[str, Any]:
    names = [str(person["name"]), *(str(n) for n in person.get("other_names") or [] if str(n).strip())]
    return {"client_name": names[0], "client_names": names, "client_dob": str(person.get("birth_date") or "")}


def _texts(home: Path, ids: dict[str, Path]) -> dict[tuple[str, int], str]:
    """Every page reading saved for the files: ``row_tools read``/``save`` and prepare's, by file id or name."""
    from workrunner_adapters.result_check import Saved, prepared

    saved = Saved(home, prepared(home))
    out = {}
    for fid, path in ids.items():
        pages = saved.pages(fid) or saved.pages(path.name)
        out.update({(fid, n): t for n, t in enumerate(pages, 1) if t.strip()})
    return out


def _lay_out(data: Path, kind: str, letter: str, files: dict[str, Path]) -> None:
    from jobs.drafting import exhibit_plan as xp  # pyright: ignore[reportMissingImports] - the jobs runner

    title, category = KINDS[kind]
    corpus = [{"id": i, "path": str(p), "sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "ext": p.suffix.lower(),
               "name": p.name.partition(" ")[2]} for i, p in files.items()]  # fmt: skip
    placed = [{"id": c["id"], "name": c["name"], "folder": "", "category": category} for c in corpus]
    (data / "corpus.json").write_text(json.dumps(corpus, indent=1), encoding="utf-8")
    plan = {"exhibits": [{"letter": letter, "title": title, "files": placed}], "left_out": [], "walled": 0}
    (data / xp.FILE).write_text(json.dumps(plan, indent=1), encoding="utf-8")


def _rows(data: Path, people: list[dict[str, Any]], texts: dict[tuple[str, int], str]) -> list[dict[str, Any]]:
    """Every page read and decided for the client most of the pages are."""
    from jobs.drafting import exhibits as X  # pyright: ignore[reportMissingImports] - the jobs runner

    best: list[dict[str, Any]] = []
    for p in people:
        rows = X.read_pages(data, None, _facts(p), texts)
        if not best or sum(r["whose"] == "client" for r in rows) > sum(r["whose"] == "client" for r in best):
            best = rows
    return X.decide(data, best, None)


def _report(rows: list[dict[str, Any]], without: dict[str, set[int]]) -> dict[str, list[dict[str, Any]]]:
    from jobs.drafting import exhibits as X  # pyright: ignore[reportMissingImports] - the jobs runner

    out: dict[str, dict[tuple[str, str], list[int]]] = {"left_out": {}, "review": {}, "read": {}}
    for r in rows:
        if r["page"] in without.get(r["id"], set()):
            r["decision"] = "leave_out_named"
            out["left_out"].setdefault((r["id"], "by_lead"), []).append(r["page"])
        elif r["decision"] == "needs_read":
            out["read"].setdefault((r["id"], "needs_read"), []).append(r["page"])
        elif r["decision"] not in X.KEPT:
            out["left_out"].setdefault((r["id"], X.class_of(r)), []).append(r["page"])
        elif r["decision"] == "keep_named":
            out["review"].setdefault((r["id"], X.review_class(r)), []).append(r["page"])
    return {k: [{"id": i, "why": w, "pages": X.compress(p)} for (i, w), p in v.items()] for k, v in out.items()}


def exhibit(seat: Any, home: Path, row: dict[str, Any], rest: list[str]) -> str:
    """Build one exhibit from fetched files and saved readings; the page count, or the code."""
    from jobs.drafting import exhibits as X  # pyright: ignore[reportMissingImports] - the jobs runner
    from workrunner_adapters.prepare_ondemand import parse_pages

    rest, por = _of_record(rest)
    if por == "usage":
        return "usage"
    picks = [_ID.match(x) for x in rest[2:]]
    if len(rest) < 3 or rest[0] not in KINDS or not _LETTER.match(rest[1]) or not all(picks):
        return "usage"
    kind, letter = rest[0], rest[1]
    got = clients(seat, home, row)
    if not got[:1].isdigit():
        return got
    scope(seat, home)
    fetched = {p.name.partition(" ")[0]: p for p in sorted((home / CASE_FILES / "files").glob("* *"))}
    ids = [m["id"] for m in picks if m]
    if any(i not in fetched for i in ids):
        return "fetch_first"
    without = {m["id"]: set(parse_pages(m["pages"])) for m in picks if m and m["pages"]}
    out = home / xc.EXHIBITS / letter
    shutil.rmtree(out, ignore_errors=True)
    (out / "data").mkdir(parents=True)
    files = {i: fetched[i] for i in ids}
    _lay_out(out / "data", kind, letter, files)
    texts = _texts(home, files)
    people = xc.clients(home) + ([por] if isinstance(por, dict) else [])
    rows, words = _rows(out / "data", people, texts), _page_texts(files, texts)
    if isinstance(por, dict):
        _of_record_pages(rows, words, por)
    if kind == xc.OTHER_KIND and (held := _other(rows, without, words, people)):
        return held
    report = _report(rows, without)
    if kind == xc.OTHER_KIND and (held := _emptied(rows)):
        return held
    X.write_map(out / "data", rows)
    for k, label in (("left_out", "LEFT OUT"), ("review", "REVIEW"), ("read", "READ FIRST")):
        for x in report[k]:
            print(f"{label} {x['id']} pages {x['pages']} {x['why']}")
    if report["read"]:
        return f"needs_read {len(report['read'])}"  # read and save those pages, then build again
    try:
        built = X.build(out / "data", out)
    except Exception as exc:  # noqa: BLE001 - a build that fails is a plain line for the lead, never a crash
        return f"build_failed {type(exc).__name__}"
    return _built(home, out, kind, built, rows, words)


def _of_record_pages(rows: list[dict[str, Any]], words: dict[tuple[str, int], str], por: dict[str, Any]) -> None:
    """The patient of record's pages, which the lane's rules call another person's (no birth date on the card to hold
    them to): kept, as the client's, when the patient label names that person and no one else."""
    names = whose.client_names(por)
    for r in rows:
        shown = xc.printed(words.get((r["id"], r["page"]), ""), None)["patients"]
        if r.get("whose") != "client" and shown and all(person.name_match(x, names) == "full" for x in shown):
            r["whose"], r["decision"] = "client", "keep"


def _of_record(rest: list[str]) -> tuple[list[str], dict[str, Any] | str | None]:
    """``--patient-of-record "<name>|<why>"`` taken off the arguments: the person, ``usage``, or None."""
    if "--patient-of-record" not in rest:
        return rest, None
    at = rest.index("--patient-of-record")
    name, _, why = (rest[at + 1] if at + 1 < len(rest) else "").partition("|")
    if len(name.split()) < 2 or not why.strip():
        return rest, "usage"
    print("PATIENT OF RECORD: set it on the result entry with this why, and name them in the reply")
    return rest[:at] + rest[at + 2 :], {"name": " ".join(name.split()), "birth_date": None, "other_names": []}


def _page_texts(files: dict[str, Path], texts: dict[tuple[str, int], str]) -> dict[tuple[str, int], str]:
    """Each page's words: its text layer, else the reading saved for it."""
    out = dict(texts)
    for fid, path in files.items():
        layer = xc.page_texts(path.read_bytes()) if is_pdf(path) else None  # by its bytes, not its listed name
        out |= {(fid, n): t for n, t in enumerate(layer or [], 1) if t.strip() and not out.get((fid, n), "").strip()}
    return out


def _other(rows: list[dict[str, Any]], without: dict[str, set[int]], words: dict[tuple[str, int], str],
           people: list[dict[str, Any]]) -> str | None:  # fmt: skip
    """Any other exhibit (photographs, documents) keeps every page it is given: a page no code can read (a photograph)
    or one the lane's rules would leave out (a fax cover, an authorization) is kept, for the lead to open and settle.
    Only a page whose patient label is sure to be another person's refuses the build, to leave out with
    ``:without=``; another name or birth date with no patient label is kept for the lead to settle."""
    foreign: dict[str, list[int]] = {}
    for r in rows:
        if r["page"] in without.get(r["id"], set()):
            continue
        if xc.foreign(words.get((r["id"], r["page"]), ""), people):
            foreign.setdefault(r["id"], []).append(r["page"])
        elif r["decision"] not in ("keep", "keep_named"):
            r["decision"] = "keep_named"  # the check names it until the lead settles it
            print(f"OPEN {r['id']} page {r['page']}: kept; open it before you file")
    for fid, pages in foreign.items():
        print(f"OTHER PERSON {fid} pages {','.join(map(str, pages))}: leave them out with :without=")
    return f"other_persons_page {sum(map(len, foreign.values()))}" if foreign else None


def _emptied(rows: list[dict[str, Any]]) -> str | None:
    """A document given whose every page is left out: a plain refusal, to take it off the exhibit."""
    from jobs.drafting import exhibits as X  # pyright: ignore[reportMissingImports] - the jobs runner

    kept = {r["id"] for r in rows if r["decision"] in X.KEPT}
    gone = sorted({r["id"] for r in rows} - kept)
    return f"nothing_kept {','.join(gone)}: every page left out; take it off the exhibit" if gone else None


def _built(home: Path, out: Path, kind: str, built: list[dict[str, Any]], rows: list[dict[str, Any]],
           words: dict[tuple[str, int], str]) -> str:  # fmt: skip
    from jobs.drafting import exhibits as X  # pyright: ignore[reportMissingImports] - the jobs runner

    if not built:
        return "nothing_kept"
    if (hold := X.check(out / "data", built)) is not None:
        return hold.partition(":")[0]
    held = {str(d["id"]) for d in built[0]["documents"]}
    pdf, n = Path(built[0]["path"]), 1  # page 1 is the cover
    for d in built[0]["documents"]:  # each kept page's reading under the built PDF's own page: a read scan is read
        for src in d["pages"]:
            n += 1
            if (text := words.get((str(d["id"]), int(src)), "")).strip():
                filed_reading(home, pdf.name, n, text)
    gone = {str(r["id"]) for r in rows} - held
    if kind == xc.BILLS:
        listing = xc.load(home / CASE_FILES / xc.LISTING)
        for r in listing if isinstance(listing, list) else []:
            if isinstance(r, dict) and xc.bill(r, home) and str(r.get("id")) not in held | gone:
                print(f"BILL NOT IN EXHIBIT {r.get('id')}")  # add it, or name it in the reply with why it is left out
    print(built[0]["path"])
    return f"{built[0]['pages']} pages"


def scope(seat: Any, home: Path) -> str:
    """The seat's own response_scope patterns (its drafting settings), the bill rule its jobs use, in
    ``case-files/scope.json``; none read is the lane's defaults."""
    (home / CASE_FILES / xc.SCOPE).unlink(missing_ok=True)
    got = seat("drafting_levers", {})
    body = got.get("response_scope") if got.get("ok") else None
    if not isinstance(body, dict):
        return "defaults"
    write_whole(home / CASE_FILES / xc.SCOPE, json.dumps(body, indent=1))
    return "seat"


__all__ = ["KINDS", "clients", "exhibit", "scope"]
