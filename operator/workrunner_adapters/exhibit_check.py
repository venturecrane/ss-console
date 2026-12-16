"""Whose pages a filed PDF holds, and whether a bills exhibit holds every bill: result_check's stop before filing.

WHY (a $0 rerun of a past request, 2026-12-16). A lead built a records exhibit for discovery responses by hand: it
held six pages of another person's medical report, and the bills exhibit left four of the matter's bills out. No
check looked at whose pages a filed PDF held, or at which bills a bills exhibit covered.

Code refuses only what it is sure of; every other doubt is a finding the lead settles (``client_pages``).

* SURE: ANOTHER PERSON'S PAGE (``other_persons_page``, never the lead's to clear). A page that prints a patient
  label (foreign_identity ``PATIENT_LABEL``) under which no name is a client's (the card's, or the lead's
  ``patient_of_record``), or one shares only a client's surname beside a birth date that is no client's, and that
  prints no client's birth date (``foreign``). A foreign name or birth date with no patient label (a police
  report's driver, a declarations page, a witness) is ``page_whose_unclear``. What a line says after a relative,
  guarantor, guardian, responsible party, conservator or legal representative, up to the next patient label, is not
  read. The matter's clients are ``case-files/clients.json`` (the seat's ``client_names``); with none and a page to
  decide, ``client_identity_unread``.
* SURE: NOT BUILT. An exhibit or a production (``is_exhibit``: named one at its start, "Exhibit A", "Ex. 3", whatever
  follows; filed in an exhibits folder; or naming one and no paper about it: the responses, the requests, an exhibit
  list) whose bytes are no manifest's is refused (``exhibit_not_built_by_row_tools_exhibit``, its ``class`` the kind
  to build it as: records, bills or other). A manifest counts only while it is what the tool built: the PDF a cover
  and the pages it maps, and every source on the disk with its sha256 (else ``exhibit_source_changed``).
* THE LEAD'S. In an exhibit, whose.py ``decide``'s doubts (a shared surname, the client's birth date beside another
  name, an unnamed page after another person's page, a co-client's page; in one the tool did not build, any page the
  client's only by its neighbours) are ``page_whose_unclear``, and a page with no text and no saved reading (a scan,
  a photograph) is ``page_unreadable``; a built exhibit is decided over the whole of each source file, so a report
  whose header page was left out is still that person's. A paper the lead or the lane wrote (a chronology, a letter,
  a scanned signature page) gets the labelled-page check only. ``patient_of_record`` ({"name", "why"} on the file's
  entry: a decedent, a minor missing from the card) makes the pages naming that person, in whole words, the client's;
  its why is in the run record.
* EVERY BILL. A bills exhibit: every file of the matter listing (``case-files/listing.json``, with each file's folder)
  that the drafting lane's own rule calls a bill (jobs/drafting/response_scope ``categorize``, under the seat's own
  patterns in ``case-files/scope.json`` when read) is in it, the same bytes as one in it, left out by the exhibit
  code (a note, with its class), or named in the file's ``left_out`` with a reason (a bill the lead left out by
  ``:without=`` too); any other is refused (``bill_not_in_exhibit``). A PDF code cannot open: ``pdf_pages_unread``.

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
SOURCE_CHANGED = "exhibit_source_changed"
#: The kinds ``row_tools exhibit`` builds: medical records, medical bills, and any other exhibit (scene photographs,
#: documents), which keeps every page it is given but never another patient's.
BILLS, RECORDS, OTHER_KIND = "bills", "records", "other"
OTHER = "other_patient"
#: ``whose.decide`` verdicts that are neither the client's nor another patient's: the lead settles them.
UNCLEAR = frozenset({"name_unclear", "unnamed_page", "not_reported", "co_client"})
_EXHIBIT_WORD = re.compile(r"(?i)\b(?:exhibits?|productions?|produced)\b")
#: A name that starts as an exhibit does ("Exhibit A", "Ex. 3", "EXH 12"), whatever words follow.
_EXHIBIT_START = re.compile(r"^\s*(?i:exhibit|exh?\.?)\s*(?:[A-Z]|\d+)\b")
#: A paper about exhibits or a production (the responses, the requests, the list of exhibits), not the exhibit.
_PAPER = re.compile(r"(?i)\b(?:responses?|requests?|objections?|notice|demand|propounded)\b")
_LIST = re.compile(r"(?i)\bexhibit\s+list\b|\blist\s+of\s+exhibits\b")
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


def is_exhibit(name: str, entry: dict[str, Any]) -> bool:
    """Whether a filed PDF is an exhibit or a production: named as one (at its start, whatever follows), filed in an
    exhibits folder, or naming one that is no paper about it (the responses, the requests, the exhibit list)."""
    if _LIST.search(name):
        return False
    if _EXHIBIT_START.match(name) or "exhibit" in str(entry.get("folder_name") or "").lower():
        return True
    return bool(_EXHIBIT_WORD.search(name)) and not _PAPER.search(name)


def _kind(home: Path, name: str) -> str:
    """The kind to build an exhibit as, by its name and the lane's own rules."""
    rs = jobs_module("drafting/response_scope.py")
    medical = rs.categorize({"name": name, "ext": ".pdf"}, rs.patterns(None)) == "medical_records"
    return BILLS if bill({"name": name}, home) else RECORDS if medical else OTHER_KIND


def built_as(home: Path, name: str, texts: list[str] | None, record: dict[str, Any] | None) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:  # fmt: skip
    """The manifest when it still is what the tool built: the PDF a cover and the pages it maps, every source on the
    disk with the sha256 the manifest holds. Else no manifest, and why."""
    if record is None:
        return None, []
    mapped = sum(len(d.get("pages") or []) for d in record.get("documents") or [])
    if texts is not None and len(texts) != 1 + mapped:
        return None, []  # not the PDF the tool built: an exhibit is then refused as not built
    changed = []
    for d in record.get("documents") or []:
        path = Path(str(d.get("source") or ""))
        sha = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        if not d.get("sha256") or sha != d["sha256"]:
            changed.append({"code": SOURCE_CHANGED, "file": name, "part": str(d.get("id"))})
    return record, changed


def _names(people: list[dict[str, Any]]) -> list[Any]:
    return [n for c in people for n in whose.client_names(c)]


def foreign(text: str, people: list[dict[str, Any]], today: date | None = None) -> bool:
    """Sure another person's page: it prints a patient label, no name under it is a client's (or the patient of
    record's) or one shares only a client's surname beside a birth date that is no client's, and the page prints no
    client's birth date. A foreign name or birth
    date with no patient label (a police report's driver, a declarations page, a witness) is never sure."""
    got = printed(text, people[0].get("birth_date") if people else None)  # of two birth dates, one not the client's
    labelled = [x for x in str(got.get("patient") or "").split(" and ") if x.strip()]
    if not labelled:
        return False
    names, when = _names(people), today or date.today()
    born = [person.born_match(got.get("birth_date"), c.get("birth_date"), when) for c in people]
    if any(b is True for b in born):
        return False  # a client's own birth date under another name: perhaps a name the card lacks, never sure
    other_born = got.get("birth_date") is not None and all(b is False for b in born)
    return all(person.name_match(x, names) == "other" or (person.name_match(x, names) == "surname" and other_born)
               for x in labelled)  # fmt: skip


def of_record(entry: dict[str, Any]) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """The lead's ``patient_of_record`` on a file's entry ({"name", "why"}: a decedent, a minor missing from the
    card): the pages that name them are the client's. Its why is in the run record; with either missing, a finding."""
    raw = entry.get("patient_of_record")
    if raw is None:
        return None, []
    name = str(raw.get("name") or "").strip() if isinstance(raw, dict) else ""
    why = str(raw.get("why") or "").strip() if isinstance(raw, dict) else ""
    if not name or not why or person.name_of(name) is None:
        return None, [{"code": "patient_of_record_needs_a_full_name_and_why", "file": str(entry.get("name") or "")}]
    return {"name": name, "birth_date": None, "other_names": []}, []


def _settle(name: str, n: int, code: str, why: str, settled: set[int]) -> tuple[bool, dict[str, Any]]:
    """A page for the lead: a finding, or a note once the lead opened it and listed it in ``client_pages``."""
    row = {"code": code, "file": name, "page": n, "class": why}
    return (False, {**row, "code": "page_settled_by_lead"}) if n in settled else (True, row)


def file_findings(home: Path, name: str, data: bytes, entry: dict[str, Any], saved: Any,
                  today: date | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:  # fmt: skip
    """One filed PDF. Refused only where code is sure: an exhibit the tool did not build, a source changed since,
    a page whose patient label names another person. Every other doubt is a finding the lead settles."""
    texts = page_texts(data)
    built, findings = built_as(home, name, texts, manifests(home).get(hashlib.sha256(data).hexdigest()))
    exhibit = built is not None or is_exhibit(name, entry)
    if built is None and exhibit:
        findings.append({"code": NOT_BUILT, "file": name, "class": _kind(home, name)})
    notes: list[dict[str, Any]] = []
    if built is not None and built.get("kind") == BILLS:
        more, notes = bill_findings(home, name, built, entry)
        findings += more
    por, wrong = of_record({**entry, "name": name})
    findings += wrong
    if por is not None:
        notes.append({"code": "patient_of_record", "file": name, "claim": str(entry["patient_of_record"]["why"])})
    if texts is None:  # no page of it can be read, so whose they are cannot be either
        return [*findings, {"code": "pdf_pages_unread", "file": name}], notes
    docs, pdf_page = _docs(home, texts, built, saved)
    settled = {n for n in entry.get("client_pages") or [] if type(n) is int}
    blank = {key(k, n) for k, ts in docs for n, t in enumerate(ts, 1) if not t.strip()} & set(pdf_page)
    for k in sorted(blank, key=pdf_page.__getitem__) if exhibit else []:  # a scan or photograph: the lead opens it
        is_finding, row = _settle(name, pdf_page[k], "page_unreadable", "no_text_no_reading", settled)
        (findings if is_finding else notes).append(row)
    text = {key(k, n): t for k, ts in docs for n, t in enumerate(ts, 1)}
    shown = {k: printed(t, None) for k, t in text.items() if t.strip()}
    labelled = {k for k, v in shown.items() if v.get("patient")}
    if not (labelled if not exhibit else [k for k, v in shown.items() if any(v.values())]):
        return findings, notes  # nothing that names anyone: an exhibit's pages above, a paper's labelled pages only
    people = clients(home) + ([por] if por else [])
    if not clients(home) and por is None:
        return [*findings, {"code": "client_identity_unread", "file": name}], notes
    for k, v in decide(docs, people, today or date.today()).items():
        n = pdf_page.get(k)
        if n is None or k in blank:
            continue  # a page left out of the built exhibit, or one settled above
        if k in labelled and foreign(text[k], people, today):
            findings.append({"code": "other_persons_page", "file": name, "page": n})  # never the lead's to clear
            continue
        if por is not None and v["verdict"] == "co_client" and v.get("co_client") == por["name"]:
            continue  # the patient of record's page: the client's
        if not exhibit and k not in labelled:
            continue  # a paper the lead or the lane wrote: only its labelled pages are read
        inherited = v.get("inherited") and (built is None or v.get("patient") or v.get("birth_date"))
        if v["verdict"] in UNCLEAR or v["verdict"] == OTHER or (exhibit and inherited):
            why = v["verdict"] if v["verdict"] in UNCLEAR else ("name_unclear" if k in shown else "unnamed_page")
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
            entry = entries.get(str(f.src)) or {}
            entry = {**entry, "folder_name": f.folder or entry.get("folder_name") or ""}  # the folder code files it in
            found, noted = file_findings(home, f.name, f.data, entry, saved)
            findings, notes = findings + found, notes + noted
    return findings, notes


__all__ = ["BILLS", "CLIENTS", "EXHIBITS", "MANIFEST", "NOT_BUILT", "OTHER_KIND", "RECORDS", "SCOPE", "SOURCE_CHANGED", "built_as", "foreign", "is_exhibit", "bill", "check", "clients", "decide", "file_findings",
           "jobs_module", "printed"]  # fmt: skip
