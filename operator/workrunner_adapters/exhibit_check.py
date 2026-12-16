"""Whose pages a filed PDF holds, and whether a bills exhibit holds every bill: result_check's stop before filing.

WHY (a $0 rerun of a past request, 2026-12-16). A lead built a records exhibit for discovery responses by hand: it
held six pages of another person's medical report, and the bills exhibit left four of the matter's bills out. No
check looked at whose pages a filed PDF held, or at which bills a bills exhibit covered.

Every PDF the lead files, through code that already decides it:

* WHOSE PAGE. Each page's printed patient name and birth date, read by the medical records' own labels
  (jobs/medchron/gates/foreign_identity ``PATIENT_LABEL``, ``DOB_LABEL``: a relative's or payer's line is not read),
  then decided by packs.law_ca.chronology.whose ``decide`` against the matter's clients (``case-files/clients.json``,
  the seat's ``client_names``, written by ``row_tools list`` and ``row_tools exhibit``). A page whose ``decide``
  verdict is another patient's is refused (``other_persons_page``). A page whose person is unclear (a name that only
  shares the surname, the client's birth date beside another name, an unnamed page after another person's page, a
  co-client's page; an unclear name ``decide`` keeps only for the client's pages around it, too) is the finding
  ``page_whose_unclear`` for the lead to settle: leave it out, or open it and list
  its page in the file's ``client_pages``. A PDF ``row_tools exhibit`` built (its bytes are a manifest's) is decided
  document by document, a scan's page by the reading saved for its source page. A page code cannot read is kept by
  ``decide``'s rule for its file and named in a note. When a page prints a patient name or birth date and the
  matter's clients cannot be read, the check says so (``client_identity_unread``): it never passes unread.
* EVERY BILL. A bills exhibit ``row_tools exhibit`` built: every file of the matter listing (``case-files/listing.json``)
  that the drafting lane's own rule calls a bill (jobs/drafting/response_scope ``categorize``) is in it, left out by
  the exhibit code (a note, with its class), or named in the file's ``left_out`` with a reason; any other is refused
  (``bill_not_in_exhibit``). A PDF named as a bills exhibit that the tool did not build is refused
  (``bills_exhibit_not_built_by_row_tools_exhibit``): which bills it holds cannot be read from it.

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

from packs.law_ca.chronology import person, whose
from packs.law_ca.chronology.pages import key
from workrunner_adapters.row_tools import CASE_FILES

EXHIBITS, MANIFEST, CLIENTS, LISTING = "exhibits", "exhibit.json", "clients.json", "listing.json"
BILLS, RECORDS = "bills", "records"
OTHER = "other_patient"
#: ``whose.decide`` verdicts that are neither the client's nor another patient's: the lead settles them.
UNCLEAR = frozenset({"name_unclear", "unnamed_page", "not_reported", "co_client"})
_EXHIBIT_WORD = re.compile(r"(?i)\bexhibit\b")
#: The next label a "Patient:" capture can run into on its line ("Avery Testerman   DOB"): where a name ends, as
#: foreign_identity ``full_name`` reads it.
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
    for line in text.splitlines():
        if fi.RELATIVE.search(line):
            continue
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


def load(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def clients(home: Path) -> list[dict[str, Any]]:
    got = load(home / CASE_FILES / CLIENTS)
    return [c for c in got if isinstance(c, dict) and str(c.get("name") or "").strip()] if isinstance(got, list) else []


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


def _docs(texts: list[str], built: dict[str, Any] | None, saved: Any) -> tuple[list[tuple[str, list[str]]], list[int]]:
    """The PDF's documents as ``decide`` reads them, and each decided page's number in the PDF: a built exhibit's
    documents after its cover, a scan's page by its source page's saved reading; else the PDF as one document."""
    if built is None:
        return [("pdf", texts)], list(range(1, len(texts) + 1))
    docs, at, n = [], [], 1  # page 1 is the cover
    for d in built.get("documents") or []:
        mine = []
        for src in d.get("pages") or []:
            n += 1
            own = texts[n - 1] if n <= len(texts) else ""
            pages = saved.pages(str(d["id"])) or saved.pages(str(d.get("name") or ""))
            mine.append(own if own.strip() else (pages[src - 1] if 0 < src <= len(pages) else ""))
            at.append(n)
        docs.append((str(d["id"]), mine))
    return docs, at


def bill(row: dict[str, Any]) -> bool:
    rs = jobs_module("drafting/response_scope.py")
    return (
        not row.get("deleted")
        and rs.categorize({"name": row.get("name"), "ext": row.get("ext")}, rs.patterns(None)) == "billing"
    )


def bill_findings(home: Path, name: str, built: dict[str, Any], entry: dict[str, Any]) -> tuple[list[Any], list[Any]]:
    """Every bill of the matter listing in a bills exhibit, left out by the exhibit code, or named left out."""
    listing = load(home / CASE_FILES / LISTING)
    if not isinstance(listing, list):
        return [{"code": "listing_unread_run_row_tools_list", "file": name}], []
    held = {str(d.get("id")) for d in built.get("documents") or []}
    by_code = {str(d.get("id")): str(d.get("why") or "") for d in built.get("left_out_documents") or []}
    named = {str(x.get("file_id")) for x in entry.get("left_out") or []
             if isinstance(x, dict) and str(x.get("reason") or "").strip()}  # fmt: skip
    bills = [str(r.get("id")) for r in listing if isinstance(r, dict) and bill(r)]
    out = [
        {"code": "bill_not_in_exhibit", "file": name, "bill": b} for b in bills if b not in held | named | set(by_code)
    ]
    notes = [{"code": "bill_left_out_by_code", "file": name, "bill": b, "class": by_code[b]}
             for b in bills if b in by_code and b not in held | named]  # fmt: skip
    return out, notes


def file_findings(home: Path, name: str, data: bytes, entry: dict[str, Any], saved: Any,
                  today: date | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:  # fmt: skip
    """One filed PDF: whose each page is, and for a bills exhibit every bill."""
    built = manifests(home).get(hashlib.sha256(data).hexdigest())
    findings: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    if built is None and bill({"name": name}) and _EXHIBIT_WORD.search(name):
        findings.append({"code": "bills_exhibit_not_built_by_row_tools_exhibit", "file": name})
    elif built is not None and built.get("kind") == BILLS:
        findings, notes = bill_findings(home, name, built, entry)
    texts = page_texts(data)
    if texts is None:
        return findings, [*notes, {"code": "pdf_pages_unread", "file": name}]
    docs, at = _docs(texts, built, saved)
    if not any(v for _k, ts in docs for t in ts for v in printed(t, None).values()):
        return findings, notes  # no page prints a patient name or a birth date: nothing names anyone
    people = clients(home)
    if not people:
        return [*findings, {"code": "client_identity_unread", "file": name}], notes
    verdicts = decide(docs, people, today or date.today())
    settled = {n for n in entry.get("client_pages") or [] if type(n) is int}
    pdf_page = dict(zip((key(k, n) for k, ts in docs for n in range(1, len(ts) + 1)), at))
    for k, v in verdicts.items():
        n = pdf_page[k]
        if v["verdict"] == OTHER:
            findings.append({"code": "other_persons_page", "file": name, "page": n})
        elif v["verdict"] in UNCLEAR or (v.get("inherited") and (v.get("patient") or v.get("birth_date"))):
            # A printed name ``whose`` keeps only for the pages around it is still the lead's to settle.
            why = v["verdict"] if v["verdict"] in UNCLEAR else "name_unclear"
            row = {"code": "page_whose_unclear", "file": name, "page": n, "class": why}
            (notes if n in settled else findings).append(
                {**row, "code": "page_settled_by_lead"} if n in settled else row
            )
        elif v.get("not_reported"):
            notes.append({"code": "page_unread_kept", "file": name, "page": n})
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


__all__ = ["BILLS", "CLIENTS", "EXHIBITS", "MANIFEST", "RECORDS", "bill", "check", "clients", "decide", "file_findings",
           "jobs_module", "printed"]  # fmt: skip
