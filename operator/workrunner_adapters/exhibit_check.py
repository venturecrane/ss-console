"""Whose pages a filed PDF holds, and whether a bills exhibit holds every bill: result_check's stop before filing.

WHY (a $0 rerun of a past request, 2026-12-16). A lead built a records exhibit for discovery responses by hand: it
held six pages of another person's medical report, and the bills exhibit left four of the matter's bills out. No
check looked at whose pages a filed PDF held, or at which bills a bills exhibit covered.

Every PDF the lead files, through code that already decides it:

* BUILT BY THE TOOL. An exhibit or a production (by its name; not the responses or requests about one) whose bytes
  are no manifest's (``row_tools exhibit``) is refused (``exhibit_not_built_by_row_tools_exhibit``, its ``class`` the
  kind to build it as: records, bills or other): which pages and bills a hand-made one holds cannot be trusted.
* WHOSE PAGE. Each page's printed patient name and birth date, read by the medical records' own labels
  (jobs/medchron/gates/foreign_identity ``PATIENT_LABEL``, ``DOB_LABEL``; what a line says after a relative,
  guarantor, guardian, responsible party, conservator or legal representative, up to the next patient label, is
  not read), then decided by packs.law_ca.chronology.whose ``decide`` against the matter's clients
  (``case-files/clients.json``, the seat's ``client_names``, written by ``row_tools list`` and ``row_tools exhibit``).
  Another patient's page is refused (``other_persons_page``). A page whose person is unclear (a name that only shares
  the surname, the client's birth date beside another name, an unnamed page after another person's page, a
  co-client's page; in a PDF the tool did not build, any page that is the client's only by the pages around it) is
  the finding ``page_whose_unclear``: leave it out, or open it and list its page in the file's ``client_pages``. A
  built exhibit is decided over the whole of each source file (its fetched copy, a scan's page by its saved reading),
  so a report whose header page was left out is still that person's; its kept pages are reported.
* EVERY PAGE READ. A page with no text and no saved reading (a scan) is the finding ``page_unreadable``, settled the
  same way, before anything else is decided; a PDF code cannot open is the finding ``pdf_pages_unread``. When a page
  prints a patient name or birth date and the clients cannot be read: ``client_identity_unread``, never a pass.
* EVERY BILL. A bills exhibit: every file of the matter listing (``case-files/listing.json``, with each file's folder)
  that the drafting lane's own rule calls a bill (jobs/drafting/response_scope ``categorize``, under the seat's own
  patterns in ``case-files/scope.json`` when read) is in it, the same bytes as one in it, left out by the exhibit
  code (a note, with its class), or named in the file's ``left_out`` with a reason (a bill the lead left out by
  ``:without=`` too); any other is refused (``bill_not_in_exhibit``).

Codes, file ids and page numbers only, never a name or a date.
"""

from __future__ import annotations

import functools
import hashlib
import importlib.util
import io
import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import person, values, whose
from packs.law_ca.chronology.pages import key
from workrunner_adapters.row_tools import CASE_FILES

EXHIBITS, MANIFEST, CLIENTS, LISTING = "exhibits", "exhibit.json", "clients.json", "listing.json"
#: The seat's own response_scope patterns (its drafting settings), beside the listing: the bill rule it uses.
SCOPE = "scope.json"
NOT_BUILT = "exhibit_not_built_by_row_tools_exhibit"
#: The kinds ``row_tools exhibit`` builds: medical records, medical bills, and any other exhibit (scene photographs,
#: documents), which keeps every page it is given but never another patient's.
BILLS, RECORDS, OTHER_KIND = "bills", "records", "other"
OTHER = "other_patient"
#: ``whose.decide`` verdicts that are neither the client's nor another patient's: the lead settles them.
UNCLEAR = frozenset({"name_unclear", "unnamed_page", "not_reported", "co_client"})
_EXHIBIT_WORD = re.compile(r"(?i)\b(?:exhibits?|productions?|produced)\b")
#: A paper about a production (the responses, the requests), not the documents produced.
_PAPER = re.compile(r"(?i)\b(?:responses?|requests?|objections?|notice|demand|propounded)\b")
#: The next label a "Patient:" capture can run into on its line ("Avery Testerman   DOB"): where a name ends, as
#: foreign_identity ``full_name`` reads it.
#: Who a line names besides the patient, with foreign_identity ``RELATIVE``: a minor's guardian or a conservator.
_CARER = re.compile(r"(?i)\b(?:guardian|responsible\s+party|conservator|legal\s+rep(?:resentative)?)\b")
_LABEL_TAIL = re.compile(r"(?i)\s+(?:d\.?o\.?b\.?|date|mrn|acct|account|sex|age|id)\b.*$")
_JOBS = Path(__file__).resolve().parents[1] / "runners" / "jobs" / "jobs"


@functools.cache
def jobs_module(rel: str) -> Any:
    """A jobs-runner module that imports only the standard library, read from this checkout by its path: the jobs
    runner is never put on the path here (an overlay test that puts it there hides Hermes' own ``tools``)."""
    path = _JOBS / rel
    spec = importlib.util.spec_from_file_location(f"_jobs_by_path_{path.stem}", path)
    if spec is None or spec.loader is None:
        raise ImportError(str(path))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # a dataclass in it looks its own module up
    spec.loader.exec_module(module)
    return module


def printed(text: str, born: str | None) -> dict[str, Any]:
    """The patient name and birth date a page prints, by the records' own labels. Two names make one field of two
    people (``whose``: never the client's on its name alone); of two birth dates, one not the client's is kept."""
    fi = jobs_module("medchron/gates/foreign_identity.py")
    names: list[str] = []
    dates: list[str] = []
    for line in (_own(fi, raw) for raw in text.splitlines()):
        dates += [f"{mo}/{dy}/{yr}" for mo, dy, yr in fi.DOB_LABEL.findall(line) if not fi.placeholder_dob(mo, dy, yr)]
        names += [
            _LABEL_TAIL.sub("", m.group(1)).strip()
            for m in fi.PATIENT_LABEL.finditer(line)
            if fi.full_name(m.group(1), line[m.end() :])
        ]
    distinct = list(dict.fromkeys(" ".join(n.split()) for n in names))
    today = date.today()
    other = [d for d in dates if person.born_match(d, born, today) is False]
    return {"patient": " and ".join(distinct) or None, "birth_date": (other or dates or [None])[0]}


def _relative(line: str, at: int) -> re.Match[str] | None:
    fi = jobs_module("medchron/gates/foreign_identity.py")
    got = [m for m in (fi.RELATIVE.search(line, at), _CARER.search(line, at)) if m]
    return min(got, key=lambda m: m.start()) if got else None


def _own(fi: Any, line: str) -> str:
    """The line without what it says of a relative, guarantor or guardian: from each such word up to the next patient
    label (``Patient: X DOB: Y Guarantor: Z DOB: W`` keeps X and Y)."""
    kept, at = [], 0
    while (rel := _relative(line, at)) is not None:
        kept.append(line[at : rel.start()])
        nxt = fi.PATIENT_LABEL.search(line, rel.end())
        if nxt is None:
            return "   ".join(kept)
        at = nxt.start()
    return "   ".join([*kept, line[at:]])


def load(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def clients(home: Path) -> list[dict[str, Any]]:
    got = load(home / CASE_FILES / CLIENTS)
    people = (
        [c for c in got if isinstance(c, dict) and str(c.get("name") or "").strip()] if isinstance(got, list) else []
    )
    return [{**c, "birth_date": values.date_of(c.get("birth_date"))} for c in people]  # a bad date is no date


def decide(docs: list[tuple[str, list[str]]], people: list[dict[str, Any]], today: date) -> dict[str, dict[str, Any]]:
    """Every page's ``whose.decide`` verdict (``doc#page``), with the matter's client the one most pages are; a page
    with no text is not reported, so its file settles it."""
    files = [{"file": k, "pages": [{"page": n} for n in range(1, len(t) + 1)]} for k, t in docs]
    best: tuple[int, dict[str, dict[str, Any]]] | None = None
    for i, client in enumerate(people):
        born = client.get("birth_date") or None
        reported = {key(k, n): printed(t, born) for k, texts in docs for n, t in enumerate(texts, 1) if t.strip()}
        got = whose.decide(files, reported, client, today, people[:i] + people[i + 1 :])
        mine = sum(v["verdict"] == whose.CLIENT for v in got.values())
        best = best if best is not None and best[0] >= mine else (mine, got)
    return best[1] if best else {}


def page_texts(data: bytes) -> list[str] | None:
    """Each page's text layer; None when it is no PDF code can open."""
    try:
        from pypdf import PdfReader  # pyright: ignore[reportMissingImports] - the jobs venv has it; CI may not

        return [p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages]
    except Exception:  # noqa: BLE001 - a file that does not open has no page to decide
        return None


def manifests(home: Path) -> dict[str, dict[str, Any]]:
    """Every exhibit ``row_tools exhibit`` built, by the sha256 of its PDF."""
    out = {}
    for p in sorted((home / EXHIBITS).glob(f"*/{MANIFEST}")) if (home / EXHIBITS).is_dir() else []:
        got = load(p)
        if isinstance(got, dict) and got.get("sha256"):
            out[str(got["sha256"])] = got
    return out


def _source(home: Path, doc: dict[str, Any], saved: Any) -> list[str]:
    """Every page of a built exhibit's source document: its text layer, a scan's page by its saved reading."""
    path = Path(str(doc.get("source") or ""))
    found = [path] if path.is_file() else sorted((home / CASE_FILES / "files").glob(f"{doc.get('id')} *"))
    own = (page_texts(found[0].read_bytes()) if found else None) or []
    read = saved.pages(str(doc["id"])) or saved.pages(str(doc.get("name") or ""))
    size = max(len(own), len(read), *(int(n) for n in doc.get("pages") or [0]))
    return [own[i] if i < len(own) and own[i].strip() else (read[i] if i < len(read) else "") for i in range(size)]


def _docs(home: Path, texts: list[str], built: dict[str, Any] | None,
          saved: Any) -> tuple[list[tuple[str, list[str]]], dict[str, int]]:  # fmt: skip
    """The documents ``decide`` reads, and the PDF's page number of each page it holds (``doc#page``). A built
    exhibit: each source document whole, kept pages and left-out ones, so a report whose header page was left out is
    still that person's; else the PDF as one document."""
    if built is None:
        return [("pdf", texts)], {key("pdf", n): n for n in range(1, len(texts) + 1)}
    docs, at, n = [], {}, 1  # page 1 is the cover
    for d in built.get("documents") or []:
        whole = _source(home, d, saved)
        for src in d.get("pages") or []:
            n += 1
            own = texts[n - 1] if n <= len(texts) else ""
            if own.strip() and 0 < src <= len(whole):
                whole[src - 1] = whole[src - 1] if whole[src - 1].strip() else own
            at[key(str(d["id"]), src)] = n
        docs.append((str(d["id"]), whole))
    return docs, at


def bill(row: dict[str, Any], home: Path | None = None) -> bool:
    """A bill by the drafting lane's own rule: its name and folder, under the seat's own patterns when read."""
    rs = jobs_module("drafting/response_scope.py")
    body = load(home / CASE_FILES / SCOPE) if home is not None else None
    # Its patterns alone: the module is read by path here, so its exhibit table (a package import) is never read.
    own = body.get("patterns") if isinstance(body, dict) else None
    pats = rs.patterns({rs.KEY: {"patterns": own}} if own else None)
    shown = {"name": row.get("name"), "ext": row.get("ext"), "folder": row.get("folder") or ""}
    return not row.get("deleted") and rs.categorize(shown, pats) == "billing"


def _fetched_sha(home: Path, fid: str) -> str | None:
    got = sorted((home / CASE_FILES / "files").glob(f"{fid} *"))
    return hashlib.sha256(got[0].read_bytes()).hexdigest() if got else None


def bill_findings(home: Path, name: str, built: dict[str, Any], entry: dict[str, Any]) -> tuple[list[Any], list[Any]]:
    """Every bill of the matter listing in a bills exhibit, left out by the exhibit code, or named left out."""
    listing = load(home / CASE_FILES / LISTING)
    if not isinstance(listing, list):
        return [{"code": "listing_unread_run_row_tools_list", "file": name}], []
    held = {str(d.get("id")) for d in built.get("documents") or []}
    shas = {str(d["sha256"]) for d in built.get("documents") or [] if d.get("sha256")}
    # A bill the lead dropped (``by_lead``) needs its reason in ``left_out``, as any other.
    by_code = {str(d.get("id")): str(d.get("why") or "") for d in built.get("left_out_documents") or []
               if d.get("why") != "by_lead"}  # fmt: skip
    named = {str(x.get("file_id")) for x in entry.get("left_out") or []
             if isinstance(x, dict) and str(x.get("reason") or "").strip()}  # fmt: skip
    bills = [str(r.get("id")) for r in listing if isinstance(r, dict) and bill(r, home)]
    held |= {b for b in bills if b not in held and _fetched_sha(home, b) in shas}  # the same bill filed twice
    out = [
        {"code": "bill_not_in_exhibit", "file": name, "bill": b} for b in bills if b not in held | named | set(by_code)
    ]
    notes = [{"code": "bill_left_out_by_code", "file": name, "bill": b, "class": by_code[b]}
             for b in bills if b in by_code and b not in held | named]  # fmt: skip
    return out, notes


def _not_built(home: Path, name: str, built: dict[str, Any] | None) -> list[dict[str, Any]]:
    """An exhibit or a production that ``row_tools exhibit`` did not build: which pages and bills a hand-made one
    holds cannot be trusted from it. ``class`` is the kind to build it as, by its name and the lane's own rule."""
    if built is not None or not _EXHIBIT_WORD.search(name) or _PAPER.search(name):
        return []
    rs = jobs_module("drafting/response_scope.py")
    medical = rs.categorize({"name": name, "ext": ".pdf"}, rs.patterns(None)) == "medical_records"
    kind = BILLS if bill({"name": name}, home) else RECORDS if medical else OTHER_KIND
    return [{"code": NOT_BUILT, "file": name, "class": kind}]


def _settle(name: str, n: int, code: str, why: str, settled: set[int]) -> tuple[bool, dict[str, Any]]:
    """A page for the lead: a finding, or a note once the lead opened it and listed it in ``client_pages``."""
    row = {"code": code, "file": name, "page": n, "class": why}
    return (False, {**row, "code": "page_settled_by_lead"}) if n in settled else (True, row)


def file_findings(home: Path, name: str, data: bytes, entry: dict[str, Any], saved: Any,
                  today: date | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:  # fmt: skip
    """One filed PDF: whose each page is, each page no one can read, and for a bills exhibit every bill."""
    built = manifests(home).get(hashlib.sha256(data).hexdigest())
    texts = page_texts(data)
    findings = _not_built(home, name, built)
    notes: list[dict[str, Any]] = []
    if built is not None and built.get("kind") == BILLS:
        findings, notes = bill_findings(home, name, built, entry)
    if texts is None:  # no page of it can be read, so whose they are cannot be either
        return [*findings, {"code": "pdf_pages_unread", "file": name}], notes
    docs, pdf_page = _docs(home, texts, built, saved)
    settled = {n for n in entry.get("client_pages") or [] if type(n) is int}
    blank = {key(k, n) for k, ts in docs for n, t in enumerate(ts, 1) if not t.strip()} & set(pdf_page)
    for k in sorted(blank, key=pdf_page.__getitem__):  # a scan with no text and no saved reading: the lead opens it
        is_finding, row = _settle(name, pdf_page[k], "page_unreadable", "no_text_no_reading", settled)
        (findings if is_finding else notes).append(row)
    if not any(v for _k, ts in docs for t in ts for v in printed(t, None).values()):
        return findings, notes  # no page prints a patient name or a birth date: nothing names anyone
    people = clients(home)
    if not people:
        return [*findings, {"code": "client_identity_unread", "file": name}], notes
    for k, v in decide(docs, people, today or date.today()).items():
        n = pdf_page.get(k)
        if n is None or k in blank:
            continue  # a page left out of the built exhibit, or one settled above
        if v["verdict"] == OTHER:
            findings.append({"code": "other_persons_page", "file": name, "page": n})
        elif v["verdict"] in UNCLEAR or (
            v.get("inherited") and (built is None or v.get("patient") or v.get("birth_date"))
        ):
            # The client's only by the pages around it: in a hand-made PDF a page that names no one may be the rest of
            # another person's report whose header was cut; a printed name ``whose`` keeps that way is unclear too.
            why = v["verdict"] if v["verdict"] in UNCLEAR else ("name_unclear" if v.get("patient") else "unnamed_page")
            is_finding, row = _settle(name, n, "page_whose_unclear", why, settled)
            (findings if is_finding else notes).append(row)
    return findings, notes


def check(home: Path, files: list[Any], result: dict[str, Any], saved: Any) -> tuple[list[Any], list[Any]]:
    """Every PDF of the result (result_check ``File``s, with the lead's entry for each by its path)."""
    entries = {str(Path(str(e.get("path")))): e for e in result.get("files") or [] if isinstance(e, dict)}
    findings: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    for f in files:
        if f.name.lower().endswith(".pdf"):
            found, noted = file_findings(home, f.name, f.data, entries.get(str(f.src)) or {}, saved)
            findings, notes = findings + found, notes + noted
    return findings, notes


__all__ = ["BILLS", "CLIENTS", "EXHIBITS", "MANIFEST", "NOT_BUILT", "OTHER_KIND", "RECORDS", "SCOPE", "bill", "check", "clients", "decide", "file_findings",
           "jobs_module", "printed"]  # fmt: skip
