"""``row_tools exhibit``: a records, bills or other exhibit built by the drafting kind's own exhibit code, at $0.

    row_tools exhibit <row> records|bills|other <letter> <file id>[:without=<pages>]... [--patient-of-record "<name>|<why>"]

WHY (a $0 rerun of a past request, 2026-12-16): a lead built a records exhibit by hand with six pages of another
person's report in it, and a bills exhibit without four of the matter's bills. The kind's exhibit code
(tasks/drafting/exhibits.py ``read_pages``, ``decide``, ``build``, ``check``, with exhibit_pages_rules) already reads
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

A picture file (JPG, PNG, TIFF, an iPhone's HEIC) becomes upright Letter pages (tasks/drafting/exhibit_image.py). A file
no page can be made from (an email, a locked PDF) refuses the build by its id: it is never left out in silence. Every
page of every file is counted in and out (``PAGES``), and an exhibit that does not add up is not built.

IDENTICAL FILES ARE ONE FILE (exhibit_copies.py), settled before any page is decided: a reading saved for one copy is
every copy's, a page that any copy's reading shows is another person's is another person's, and ``:without=`` on one is
on all. A file wholly inside another leaves; a single page held twice, a look-alike, and a page that is also in another
exhibit built for the row stay and are named. The firm's own page rules (``response_scope.exhibits.pages`` in its
settings) are applied as the drafting kind applies them, in every kind; a firm that set none leaves nothing out by them,
and a file one of its ``never`` rows names is said, for the lead to take off.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import person, whose
from document_deliverables.support import exhibit_check as xc, exhibit_copies, exhibit_names, tool_says
from document_deliverables.support.row_home import CASE_FILES
from document_deliverables.support.row_tools import filed_reading, write_whole

KINDS = {
    xc.RECORDS: ("MEDICAL RECORDS", "medical_records"),
    xc.BILLS: ("MEDICAL BILLS", "billing"),
    xc.OTHER_KIND: ("EXHIBIT", "other"),
}
#: The seat's own settings an exhibit is read by, as the drafting kind reads them: its name and ``response_scope``.
FIRM = "firm.json"
#: Each built page of an exhibit, beside it: its file and page, and its picture, for the row's other exhibits.
PAGES = "pages.json"
#: What a picture's page is short of (tasks/drafting/exhibit_image.py ``notes``), as the lead is told.
NOT_WHOLE = {
    "part": "DAMAGED {} page {}: only part of it could be read",
    "first": "MOVING PICTURE {} page {}: the file holds more pictures, and only its first is a page",
}
#: An exhibit's mark: a letter (or two) or a number, as the paper's own kind marks its exhibits.
_LETTER = re.compile(r"^(?:[A-Z]{1,2}|[1-9][0-9]{0,2})$")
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
    from document_deliverables.support.result_check import Saved, prepared

    saved = Saved(home, prepared(home))
    out = {}
    for fid, path in ids.items():
        pages = saved.pages(fid) or saved.pages(path.name)
        out.update({(fid, n): t for n, t in enumerate(pages, 1) if t.strip()})
    return out


def _lay_out(data: Path, kind: str, letter: str, files: dict[str, Path]) -> None:
    from tasks.drafting import exhibit_plan as xp  # pyright: ignore[reportMissingImports] - the task runner

    title, category = KINDS[kind]
    corpus = [{"id": i, "path": str(p), "sha256": hashlib.sha256(p.read_bytes()).hexdigest(), "ext": p.suffix.lower(),
               "name": p.name.partition(" ")[2]} for i, p in files.items()]  # fmt: skip
    placed = [{"id": c["id"], "name": c["name"], "folder": "", "category": category} for c in corpus]
    (data / "corpus.json").write_text(json.dumps(corpus, indent=1), encoding="utf-8")
    plan = {"exhibits": [{"letter": letter, "title": title, "files": placed}], "left_out": [], "walled": 0}
    (data / xp.FILE).write_text(json.dumps(plan, indent=1), encoding="utf-8")


def _one_file_each(data: Path, kind: str, letter: str,
                   files: dict[str, Path]) -> tuple[dict[str, str], exhibit_copies.Pages]:  # fmt: skip
    """The exhibit's files, each identical copy taken off before anything is read: (each copy and the file it is, the
    files that stay, opened). The copies of one file's bytes are never opened at all."""
    from tasks.drafting import exhibits as X  # pyright: ignore[reportMissingImports] - the task runner

    copies = exhibit_copies.same_bytes(files)
    _lay_out(data, kind, letter, {i: p for i, p in files.items() if i not in copies})
    pages = exhibit_copies.Pages(X.sources(data))  # a picture's or a Word file's own PDF
    copies |= (drawn := exhibit_copies.identical(pages))
    copies = {i: drawn.get(of, of) for i, of in copies.items()}
    if drawn:
        _lay_out(data, kind, letter, {i: p for i, p in files.items() if i not in copies})
    for fid, of in copies.items():
        print(f"LEFT OUT {fid}: the same file as {of}, {len(pages.of(of))} page(s)")
        pages.files.pop(fid, None)
    for fid in pages.files:
        if held := len(pages.attached[fid]):
            print(f"HOLDS FILES {fid}: {held} attached inside it, no page of the exhibit; open them")
    return copies, pages


def _rows(data: Path, people: list[dict[str, Any]], readings: dict[tuple[str, int], list[str]],
          firm: dict[str, Any] | None) -> list[dict[str, Any]]:  # fmt: skip
    """Every page read and decided for the client most of the pages are, under the firm's own page rules. A page with
    more than one saved reading (one file saved twice, read twice) is another person's when any of them says so."""
    from tasks.drafting import exhibits as X  # pyright: ignore[reportMissingImports] - the task runner

    out: list[dict[str, Any]] = []
    for k in range(max([len(r) for r in readings.values()], default=1)):
        texts = {at: r[min(k, len(r) - 1)] for at, r in readings.items()}
        best: list[dict[str, Any]] = []
        for p in people:
            rows = X.read_pages(data, firm, _facts(p), texts, copies=False)
            if not best or sum(r["whose"] == "client" for r in rows) > sum(r["whose"] == "client" for r in best):
                best = rows
        out = [b if b["whose"] == "other" else a for a, b in zip(out, best, strict=True)] if out else best
    return X.decide(data, out, firm)


def _cannot_open(rows: list[dict[str, Any]], without: dict[str, set[int]], files: dict[str, Path]) -> str | None:
    """A file given that no page can be made from, refused by its id; None when every file opened."""
    from tasks.drafting import exhibit_image  # pyright: ignore[reportMissingImports] - the task runner

    drawn = {r["id"] for r in rows if r.get("missing_part") != "lost"}
    bad = {r["id"] for r in rows if (r.get("unopenable") or r.get("unbuildable") or r.get("missing")
                                     or r["id"] not in drawn) and r["page"] not in without.get(r["id"], set())}  # fmt: skip
    for fid in sorted(bad):
        if exhibit_image.unread_heic(files[fid]):
            print(f"CANNOT OPEN {fid}: an iPhone photograph (HEIC), and this workspace's Python has no reader for it"
                  " (pillow-heif: SMD runs ops-tasks-venv). No other tool here converts one. Build the exhibit without it,"
                  " and say in the reply, by file name, which photograph is not in it and that a JPG can be added")  # fmt: skip
            continue
        print(f"CANNOT OPEN {fid}: no page could be made from it. Make a PDF or pictures of what it holds, put each in"
              f" {CASE_FILES}/files/ named '<{fid}-1> <name>', and build with those ids")  # fmt: skip
    return f"cannot_open {len(bad)}" if bad else None


def _firm_says(firm: dict[str, Any] | None, files: dict[str, Path], home: Path) -> None:
    """What the firm's settings say of an exhibit: how many page rules are applied, and each file given that they
    never put in one, for the lead to take off."""
    from tasks.drafting import exhibit_firm_pages as fp, exhibit_plan as xp, response_scope as rs  # pyright: ignore[reportMissingImports] - the task runner

    n = len(fp.rules(firm))
    print("FIRM PAGE RULES " + ("not read: ask again" if firm is None else str(n) if n else "none set: none applied"))
    table = xp.table(firm)
    if table:
        print(f"FIRM'S EXHIBITS, {exhibit_names.LETTERS_FOR}: {exhibit_names.letters(firm)}")
        print(exhibit_names.OTHER_PAPERS)
    listing = xc.load(home / CASE_FILES / xc.LISTING)
    listed = {str(f.get("id")): f for f in listing if isinstance(f, dict)} if isinstance(listing, list) else {}
    for fid, path in files.items() if table else []:
        f = {"name": path.name.partition(" ")[2], "ext": path.suffix.lower(), "folder": "", **listed.get(fid, {})}
        if why := xp.never({**f, "category": rs.categorize(f, rs.patterns(firm))}, table):
            print(f"FIRM RULE {fid}: never an exhibit ({why}); take it off unless the request names it")


def _same_pages(rows: list[dict[str, Any]], pages: exhibit_copies.Pages, words: dict[tuple[str, int], str],
                without: dict[str, set[int]]) -> None:  # fmt: skip
    """A file wholly inside another left out, named beside its pages; a page held twice and a look-alike kept and
    named. Only a page going in the exhibit is compared, and only with one that is."""
    from tasks.drafting import exhibits as X  # pyright: ignore[reportMissingImports] - the task runner

    by_lead = [(i, n) for i, ns in without.items() for n in sorted(ns)]
    live = [(r["id"], r["page"]) for r in rows if r["decision"] in (*X.KEPT, "needs_read")]
    live = [at for at in live if at not in by_lead]
    gone = exhibit_copies.inside(pages, set(live))
    for r in rows:
        if (r["id"], r["page"]) in gone and (r["id"], r["page"]) in live:
            r.update(decision="leave_out", copy_of=gone[(r["id"], r["page"])])
    kept = [p for p in live if p not in gone]
    twice = exhibit_copies.repeats(kept, pages)
    left = {p: o for p, o in exhibit_copies.repeats([*by_lead, *kept], pages).items() if p in kept and o in by_lead}
    near = {p: o for p, o in exhibit_copies.alike(kept, pages, words).items() if p not in twice}
    for pairs, said in (
        ({p: o for p, o in gone.items() if p in live}, "LEFT OUT {} pages {}: exact copy of {} pages {}"),
        (twice, "SAME PAGE {} pages {} and {} pages {}: exact copies, both kept; open them"),
        (left, "STILL IN {} pages {}: exact copy of {} pages {}, which you left out"),
        (near, "LOOKS ALIKE {} pages {} and {} pages {}: not exact copies, both kept; open them"),
    ):
        for run in exhibit_copies.runs(pairs):
            print(said.format(*run))


def _report(rows: list[dict[str, Any]], without: dict[str, set[int]]) -> dict[str, list[dict[str, Any]]]:
    from tasks.drafting import exhibits as X  # pyright: ignore[reportMissingImports] - the task runner

    out: dict[str, dict[tuple[str, str], list[int]]] = {"left_out": {}, "review": {}, "read": {}}
    for r in rows:
        if r["page"] in without.get(r["id"], set()):
            r["decision"] = "leave_out_named"
            out["left_out"].setdefault((r["id"], "by_lead"), []).append(r["page"])
        elif r["decision"] == "needs_read":
            out["read"].setdefault((r["id"], "needs_read"), []).append(r["page"])
        elif r.get("copy_of"):
            continue  # named with the page it copies (_same_pages)
        elif r["decision"] not in X.KEPT:
            why = f"firm_rule:{X.class_of(r)}" if r.get("by_firm_rule") else X.class_of(r)
            out["left_out"].setdefault((r["id"], why), []).append(r["page"])
        elif r["decision"] == "keep_named":
            out["review"].setdefault((r["id"], X.review_class(r)), []).append(r["page"])
    return {k: [{"id": i, "why": w, "pages": X.compress(p)} for (i, w), p in v.items()] for k, v in out.items()}


def exhibit(seat: Any, home: Path, row: dict[str, Any], rest: list[str]) -> str:
    """Build one exhibit from fetched files and saved readings; the page count, or the code."""
    from document_deliverables.support.prepare_ondemand import parse_pages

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
    people = xc.clients(home) + ([por] if isinstance(por, dict) else [])
    copies, pages = _one_file_each(out / "data", kind, letter, files)
    try:
        return _decided(home, out, kind, files, copies, pages, without, people, por if isinstance(por, dict) else None)
    finally:
        pages.close()


def _said(home: Path, report: dict[str, Any], rows: list[dict[str, Any]], copies: bool, kept: Any) -> None:
    """Each page left out, to review or to read first, and each kept page that is not whole; then what to do with
    them (tool_says), once per run of the lead."""
    for k, label in (("left_out", "LEFT OUT"), ("review", "REVIEW"), ("read", "READ FIRST")):
        for x in report[k]:
            print(f"{label} {x['id']} pages {x['pages']} {x['why']}")
    for r in rows:
        if (part := r.get("missing_part")) in NOT_WHOLE and r["decision"] in kept:
            print(f"{NOT_WHOLE[part].format(r['id'], r['page'])}; kept as it is; open it, and say so in the reply")
    left = report["left_out"] or copies or any(r.get("copy_of") for r in rows)  # left out, by a rule or as a copy
    said = [
        *([tool_says.LEFT_OUT] if left else []),
        *([tool_says.OPEN_PAGE] if report["review"] or report["read"] else []),
    ]
    for line in tool_says.once(home, said):
        print(line)


def _decided(home: Path, out: Path, kind: str, files: dict[str, Path], copies: dict[str, str],
             pages: exhibit_copies.Pages, without: dict[str, set[int]], people: list[dict[str, Any]],
             por: dict[str, Any] | None) -> str:  # fmt: skip
    """Every page of the files that stay decided and named, then the exhibit built and its pages counted."""
    from tasks.drafting import exhibits as X  # pyright: ignore[reportMissingImports] - the task runner

    kept = {i: p for i, p in files.items() if i not in copies}
    for fid, of in copies.items():  # a page left out of one copy is left out of the one file they are
        without[of] = without.get(of, set()) | without.pop(fid, set())
    readings = _readings(_texts(home, files), copies)
    firm = xc.load(home / CASE_FILES / FIRM)
    _firm_says(firm, kept, home)
    rows = _rows(out / "data", people, readings, firm)
    if held := _cannot_open(rows, without, kept):
        return held
    said = _page_texts(pages.files, readings)
    words = {at: "\n".join(t) for at, t in said.items()}
    if por:
        _of_record_pages(rows, words, por)
    if kind == xc.OTHER_KIND:
        if held := _other(rows, without, said, people):
            return held
        _keep_all(rows, without)
    _same_pages(rows, pages, words, without)
    report = _report(rows, without)
    if kind == xc.OTHER_KIND and (held := _emptied(rows)):
        return held
    X.write_map(out / "data", rows)
    _said(home, report, rows, bool(copies), X.KEPT)
    if report["read"]:
        return f"needs_read {len(report['read'])}"  # read and save those pages, then build again
    try:
        built = X.build(out / "data", out)
    except Exception as exc:  # noqa: BLE001 - a build that fails is a plain line for the lead, never a crash
        return f"build_failed {type(exc).__name__}"
    if built and (held := _add_up(kept, pages, rows, built[0])):
        Path(built[0]["path"]).unlink(missing_ok=True)
        return held
    end = _built(home, out, kind, built, rows, words, set(copies))
    if end[:1].isdigit():
        _elsewhere(out, built[0], pages)
        _damaged(home, Path(built[0]["path"]), kept, rows)
    return end


def _readings(texts: dict[tuple[str, int], str], copies: dict[str, str]) -> dict[tuple[str, int], list[str]]:
    """Each page's saved readings under the one file its copies are, each different one once."""
    out: dict[tuple[str, int], list[str]] = {}
    for (fid, n), text in texts.items():
        held = out.setdefault((copies.get(fid, fid), n), [])
        if text not in held:
            held.append(text)
    return out


def _add_up(files: dict[str, Path], pages: exhibit_copies.Pages, rows: list[dict[str, Any]],
            built: dict[str, Any]) -> str | None:  # fmt: skip
    """Every page of every file either in the exhibit or left out by a line above: the file's own count, taken from the
    file and not from what was read of it, against both. A refusal by its id when they do not add up."""
    from tasks.drafting import exhibit_image, exhibits as X  # pyright: ignore[reportMissingImports] - the task runner

    held = {str(d["id"]): list(d["pages"]) for d in built["documents"]}
    for fid, path in files.items():
        kind = X.kind_by_bytes(path)
        count = exhibit_image.pages(path) if kind in X.IMAGES or kind not in X.KNOWN else len(pages.of(fid))
        seen = [r["page"] for r in rows if r["id"] == fid]
        inside = held.get(fid, [])
        left = [r["page"] for r in rows if r["id"] == fid and r["decision"] not in X.KEPT]
        if seen != list(range(1, (count or 0) + 1)) or sorted([*inside, *left]) != seen:
            return f"pages_do_not_add_up {fid}: {count} in the file, {len(inside)} in the exhibit, {len(left)} left out"
        print(f"PAGES {fid}: {count} in the file, {len(inside)} in the exhibit, {len(left)} left out")
    return None


def _damaged(home: Path, pdf: Path, files: dict[str, Path], rows: list[dict[str, Any]]) -> None:
    """The pages the exhibit is without because they could not be drawn, kept for the check (exhibit_check)."""
    lost = [[files[r["id"]].name.partition(" ")[2], r["page"]] for r in rows if r.get("missing_part") == "lost"]
    if lost:
        known = xc.load(home / xc.EXHIBITS / xc.DAMAGED) or {}
        known[hashlib.sha256(pdf.read_bytes()).hexdigest()] = lost
        write_whole(home / xc.EXHIBITS / xc.DAMAGED, json.dumps(known))


def _elsewhere(out: Path, built: dict[str, Any], pages: exhibit_copies.Pages) -> None:
    """This exhibit's pages recorded, and each one another exhibit built for this row holds too, named and kept."""
    mine = [[str(d["id"]), int(n), pages.small((str(d["id"]), int(n)))] for d in built["documents"] for n in d["pages"]]
    write_whole(out / PAGES, json.dumps(mine))
    for other in sorted(out.parent.glob(f"*/{PAGES}")):
        if other.parent == out:
            continue
        there = {key: (fid, n) for fid, n, key in xc.load(other) or [] if key}
        pairs = {(fid, n): there[key] for fid, n, key in mine if key in there}
        for fid, got, theirs, at in exhibit_copies.runs(pairs):
            print(f"ALSO IN EXHIBIT {other.parent.name}: {fid} pages {got} (there {theirs} pages {at}); kept in both")


def _of_record_pages(rows: list[dict[str, Any]], words: dict[tuple[str, int], str], por: dict[str, Any]) -> None:
    """The patient of record's pages, which the kind's rules call another person's (no birth date on the card to hold
    them to): kept, as the client's, when the patient label names that person and no one else."""
    names = whose.client_names(por)
    for r in rows:
        shown = xc.printed(words.get((r["id"], r["page"]), ""), None)["patients"]
        if (
            r.get("whose") != "client"
            and not r.get("by_firm_rule")
            and shown
            and all(person.name_match(x, names) == "full" for x in shown)
        ):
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


def _page_texts(files: dict[str, Path], readings: dict[tuple[str, int], list[str]]) -> dict[tuple[str, int], list[str]]:
    """What each page says: each reading saved for it, else its text layer."""
    out = dict(readings)
    for fid, path in files.items():
        layer = xc.page_texts(path.read_bytes())  # None for what does not open as a PDF, whatever its name
        out |= {(fid, n): [t] for n, t in enumerate(layer or [], 1) if t.strip() and (fid, n) not in readings}
    return out


def _other(rows: list[dict[str, Any]], without: dict[str, set[int]], said: dict[tuple[str, int], list[str]],
           people: list[dict[str, Any]]) -> str | None:  # fmt: skip
    """A page of any other exhibit (photographs, documents) whose patient label is sure to be another person's, in any
    reading of it, refuses the build, to leave out with ``:without=``; another name or birth date with no patient label
    is kept for the lead to settle."""
    foreign: dict[str, list[int]] = {}
    for r in rows:
        taken = r["page"] in without.get(r["id"], set()) or (r.get("by_firm_rule") and r["decision"] == "leave_out")
        if not taken and any(xc.foreign(t, people) for t in said.get((r["id"], r["page"]), [])):
            foreign.setdefault(r["id"], []).append(r["page"])
    for fid, pages in foreign.items():
        print(f"OTHER PERSON {fid} pages {','.join(map(str, pages))}: leave them out with :without=")
    return f"other_persons_page {sum(map(len, foreign.values()))}" if foreign else None


def _keep_all(rows: list[dict[str, Any]], without: dict[str, set[int]]) -> None:
    """Any other exhibit keeps every page it is given: a page no code can read (a photograph) or one the kind's rules
    would leave out (a fax cover, an authorization) is kept, for the lead to open and settle."""
    for r in rows:
        left = r["page"] in without.get(r["id"], set()) or r.get("missing_part") == "lost"
        if left or (r.get("by_firm_rule") and r["decision"] == "leave_out") or r["decision"] in ("keep", "keep_named"):
            continue
        r["decision"] = "keep_named"  # the check names it until the lead settles it
        print(f"OPEN {r['id']} page {r['page']}: kept; open it before you file")


def _emptied(rows: list[dict[str, Any]]) -> str | None:
    """A document given whose every page is left out: a plain refusal, to take it off the exhibit."""
    from tasks.drafting import exhibits as X  # pyright: ignore[reportMissingImports] - the task runner

    kept = {r["id"] for r in rows if r["decision"] in X.KEPT}
    copied = {r["id"] for r in rows if r.get("copy_of")}  # its pages are in the exhibit, under another file
    gone = sorted({r["id"] for r in rows} - kept - copied)
    return f"nothing_kept {','.join(gone)}: every page left out; take it off the exhibit" if gone else None


def _built(home: Path, out: Path, kind: str, built: list[dict[str, Any]], rows: list[dict[str, Any]],
           words: dict[tuple[str, int], str], copies: set[str]) -> str:  # fmt: skip
    from tasks.drafting import exhibits as X  # pyright: ignore[reportMissingImports] - the task runner

    if not built:
        return "nothing_kept"
    if (hold := X.check(out / "data", built)) is not None:
        return hold.partition(":")[0]
    held = {str(d["id"]) for d in built[0]["documents"]}
    pdf, n = Path(built[0]["path"]), 1  # page 1 is the cover
    data = pdf.read_bytes()
    for d in built[0]["documents"]:  # each kept page's reading under the built PDF's own page: a read scan is read
        for src in d["pages"]:
            n += 1
            if (text := words.get((str(d["id"]), int(src)), "")).strip():
                filed_reading(home, pdf.name, data, n, text)
    gone = ({str(r["id"]) for r in rows} - held) | copies
    if kind == xc.BILLS:
        listing = xc.load(home / CASE_FILES / xc.LISTING)
        for r in listing if isinstance(listing, list) else []:
            if isinstance(r, dict) and xc.bill(r, home) and str(r.get("id")) not in held | gone:
                print(f"BILL NOT IN EXHIBIT {r.get('id')}")  # add it, or name it in the reply with why it is left out
    print(built[0]["path"])
    return f"{built[0]['pages']} pages"


def scope(seat: Any, home: Path) -> str:
    """The seat's own response_scope patterns (its drafting settings), the bill rule its tasks use, in
    ``case-files/scope.json``, and with the firm's name in ``case-files/firm.json``, the rules an exhibit's pages are
    read by; none read is the kind's defaults."""
    for name in (xc.SCOPE, FIRM):
        (home / CASE_FILES / name).unlink(missing_ok=True)
    got = seat("drafting_levers", {})
    body = got.get("response_scope") if got.get("ok") else None
    firm = {"firm": {"display_name": str(got.get("firm_name") or "")}, "response_scope": body}
    if got.get("ok") and got.get("from", "firm") == "firm":  # else the seat could not read its settings
        write_whole(home / CASE_FILES / FIRM, json.dumps(firm, indent=1))
    if not isinstance(body, dict):
        return "defaults"
    write_whole(home / CASE_FILES / xc.SCOPE, json.dumps(body, indent=1))
    return "seat"


__all__ = ["KINDS", "clients", "exhibit", "scope"]
