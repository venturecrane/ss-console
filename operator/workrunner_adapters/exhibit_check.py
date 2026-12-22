"""No filed file holds another person's labelled page: result_check's stop before filing.

WHY (a $0 rerun of a past request, 2026-12-16). A lead built a records exhibit for discovery responses by hand: it
held six pages of another person's medical report. No check looked at whose pages a filed file held.

One check, on every filed PDF and Word file, page by page, the cover included: no manifest, exhibit name or folder
is trusted or skipped. A PDF page is its own text layer (a blank page is filled from the reading ``row_tools read``
or prepare saved for that file, when there is one); a Word file is one page (packs.law_ca.wordxml).

* ``other_persons_page`` (never the lead's to clear): the page prints a patient label ("Patient", "Patient Name",
  "Pt", or a bare "Name" beside a birth-date label; a label line is read with the line after it) under which no name
  is a client's (``case-files/clients.json``, the seat's ``client_names``) or the lead's ``patient_of_record``, or
  one shares only a client's surname beside a birth date that is no client's, and the page prints no client's birth
  date (``foreign``). What a line says after a relative, guarantor, guardian, responsible party, conservator or legal
  representative, up to the next patient label, is not read. Any other name or date (a police report's driver, a
  declarations page, a witness, an exhibit index) is never a finding here.
* ``patient_of_record`` ({"name", "why"} on a file's entry: a decedent, a minor the card lacks) is the lead's stated
  judgment: that person's pages are the client's, the why is in the run record, and the reply must name them in full
  (``patient_of_record_not_in_reply``); without a full name and a why, ``patient_of_record_needs_a_full_name_and_why``.
* With no clients read and a labelled page, ``client_identity_unread``; a PDF that does not open, ``pdf_does_not_open``.
* ``other_birth_date_page``: a page with no patient label of another person whose labelled birth date ("DOB",
  "Date of Birth", "Birth Date") is none of the client's: each client card's, and each one printed on this file's
  pages that name a client or the patient of record in full (two-digit years by their last two digits, a future date
  dropped: ``person.born_match``). Another person's record with no name on the page, or a police report's driver or a
  declarations page: the lead takes it out, or saves a reading of it naming the client or the patient of record.
* ``follows_other_persons_page``: each page after another person's page (either code, not cleared) that names no one
  and prints no birth date, up to the next page that names the client in a patient label. The lead takes it out, or
  saves a reading of it that names the client or the patient of record, which clears that page only.
* A reading is saved with ``row_tools save <row> <pdf> <page> <reading file>``.
* ``page_not_read``: a PDF page with no text layer, or one whose ink lies mostly outside its text layer (a header line
  over a scanned body: records_contract.page_reading), and no saved reading of it but that same layer (a scan, a
  photograph, a signature). The lead
  reads it and saves the reading for that PDF's own bytes and page (``row_tools save <row> <pdf> <page> <reading>``, a
  one-line reading for a photograph), and the one rule above runs on that text.
* ``damaged_page_left_out``: a page of a file given to ``row_tools exhibit`` that could not be drawn, so the exhibit
  filed is without it. The lead gets a good copy and builds again, or names the file in full in the reply.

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

from records_contract import page_reading as PR

from packs.law_ca import wordxml
from packs.law_ca.chronology import person, values, whose
from workrunner_adapters.lead_seat import MESSAGE
from workrunner_adapters.row_tools import CASE_FILES

EXHIBITS, CLIENTS, LISTING = "exhibits", "clients.json", "listing.json"
#: The seat's own response_scope patterns (its drafting settings), beside the listing: the bill rule it uses.
SCOPE = "scope.json"
#: The pages an exhibit was built without because they could not be drawn, by the built PDF's sha256: {sha: [[file
#: name, page]]}. Kept through a rebuild: a copy of an earlier build may be the one filed.
DAMAGED = "damaged.json"
#: The kinds ``row_tools exhibit`` builds: medical records, medical bills, and any other exhibit.
BILLS, RECORDS, OTHER_KIND = "bills", "records", "other"
#: Where a field label stands: a line's start, or after a delimiter (a bar, a semicolon, a tab, two spaces), so a
#: form question ("Does the patient: Yes No") is no label (foreign_identity ``PATIENT_LABEL``).
_AT = r"(?m)(?:^|(?<=[|;\t])|(?<=\s\s))[ \t]*"
_NAME = r"\s*[:#]\s*(?P<name>[A-Z][A-Za-z'\-]+(?:,[ \t]*|[ \t]+)[A-Z][A-Za-z'\-]+(?:[ \t]+[A-Z][A-Za-z'\-.]*){0,2})"
_PATIENT = re.compile(_AT + r"(?i:patient(?:\s+name)?|pt\.?(?:\s+name)?)" + _NAME)
#: A bare "Name:" is a patient label only beside a birth-date label.
_BARE = re.compile(_AT + r"(?i:name)" + _NAME)
#: Who a line names besides the patient, with foreign_identity ``RELATIVE``: a minor's guardian or a conservator.
_CARER = re.compile(r"(?i)\b(?:guardian|responsible\s+party|conservator|legal\s+rep(?:resentative)?)\b")
#: The next label a name capture can run into on its line ("Avery Testerman   DOB").
_LABEL_TAIL = re.compile(r"(?i)\s+(?:d\.?o\.?b\.?|date|mrn|acct|account|sex|age|id)\b.*$")
#: "Avery Testerman's" in a lead's reading names Avery Testerman.
_POSSESSIVE = re.compile(r"['\u2019]s\b")
#: Two pieces of text are one printed line when their baselines are within this share of the font size.
_SAME_LINE = 0.3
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


def _fi() -> Any:
    return jobs_module("medchron/gates/foreign_identity.py")


def printed(text: str, born: str | None) -> dict[str, Any]:
    """The patient names and birth date a page prints, by its labels, each line read with the line after it. Of two
    birth dates, one not the client's is kept."""
    fi, lines = _fi(), text.splitlines()
    names: list[str] = []
    dates: list[str] = []
    for i, raw in enumerate(lines):
        line = _own(raw + ("\n" + lines[i + 1] if i + 1 < len(lines) else ""))
        real = [d for d in fi.DOB_LABEL.findall(line) if not fi.placeholder_dob(*d)]
        dates += [f"{mo}/{dy}/{yr}" for mo, dy, yr in real]
        found = [*_PATIENT.finditer(line), *(_BARE.finditer(line) if fi.DOB_LABEL.search(line) else [])]
        names += [
            _LABEL_TAIL.sub("", m["name"]).strip()
            for m in found
            if fi.full_name(m["name"], line[m.end() :].partition("\n")[0])
        ]
    other = [d for d in dates if person.born_match(d, born, date.today()) is False]
    return {"patients": list(dict.fromkeys(" ".join(n.split()) for n in names)),
            "birth_date": (other or dates or [None])[0], "dates": dates}  # fmt: skip


def _own(line: str) -> str:
    """The text without what it says of a relative, guarantor or guardian: from each such word up to the next
    "Patient"/"Pt" label (``Patient: X DOB: Y Guarantor: Z DOB: W`` keeps X and Y)."""
    kept, at = [], 0
    while got := [m for m in (_fi().RELATIVE.search(line, at), _CARER.search(line, at)) if m]:
        rel = min(got, key=lambda m: m.start())
        kept.append(line[at : rel.start()])
        nxt = _PATIENT.search(line, rel.end())
        if nxt is None:
            return "   ".join(kept)
        at = nxt.start()
    return "   ".join([*kept, line[at:]])


def load(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def damaged(home: Path, name: str, data: bytes, message: str) -> list[dict[str, Any]]:
    """Each damaged page the filed PDF was built without whose file the reply does not name."""
    pages = (load(home / EXHIBITS / DAMAGED) or {}).get(hashlib.sha256(data).hexdigest(), [])
    said = " ".join(message.split()).lower()
    return [{"code": "damaged_page_left_out", "file": name, "reference": source, "page": n,
             "say": f"Page {n} of {source} could not be read, so it is not in {name}. Get a good copy and build again,"
                    f" or say so in the reply, naming {source}."}
            for source, n in pages if " ".join(source.split()).lower() not in said]  # fmt: skip


def clients(home: Path) -> list[dict[str, Any]]:
    got = load(home / CASE_FILES / CLIENTS)
    people = (
        [c for c in got if isinstance(c, dict) and str(c.get("name") or "").strip()] if isinstance(got, list) else []
    )
    return [{**c, "birth_date": values.date_of(c.get("birth_date"))} for c in people]  # a bad date is no date


def foreign(text: str, people: list[dict[str, Any]], today: date | None = None) -> bool:
    """Sure another person's page: a patient label, no name under it a client's (or one only sharing a client's
    surname beside a birth date that is no client's), and no client's birth date on the page."""
    got = printed(text, people[0].get("birth_date") if people else None)
    if not got["patients"]:
        return False
    names = [n for c in people for n in whose.client_names(c)]
    born = [person.born_match(got["birth_date"], c.get("birth_date"), today or date.today()) for c in people]
    if any(b is True for b in born):
        return False  # a client's own birth date under another name: perhaps a name the card lacks, never sure
    other_born = got["birth_date"] is not None and all(b is False for b in born)
    match = [person.name_match(x, names) for x in got["patients"]]
    return all(m == "other" or (m == "surname" and other_born) for m in match)


def page_texts(data: bytes) -> list[str] | None:
    """Each page's text layer, read by MuPDF (the jobs venv's ``pymupdf``; pypdf, read page by page in Python, took
    ten times as long on a long exhibit and stalled a check); by pypdf when MuPDF is not installed or does not open
    the file; None when it is no PDF code can open."""
    got = _mupdf_texts(data)
    return got if got is not None else _pypdf_texts(data)


def _mupdf_texts(data: bytes) -> list[str] | None:
    try:
        import pymupdf  # pyright: ignore[reportMissingImports] - the jobs venv has it; CI may not

        pymupdf.TOOLS.mupdf_display_errors(False)  # a damaged file is a fallback here, never stderr noise
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            return [_lines(page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)) for page in doc]  # no image re-encoded
    except Exception:  # noqa: BLE001 - ImportError, or a file MuPDF does not open: pypdf is asked next
        return None


def _lines(layout: dict[str, Any]) -> str:
    """A page's text with each printed line on one line, as pypdf gives it: text set in the same direction and on the
    same baseline as the text before it, measured across that direction (a page turned 90 or 270 degrees too), joins
    it with a space. A form's label and its value set as two pieces ("Patient Name:" and the name beside it, "DOB:"
    and the date beside it) are read as one label line, whichever reader read the page."""
    out: list[str] = []
    last: tuple[float, float, float] | None = None
    for block in layout.get("blocks") or []:
        for line in block.get("lines") or []:
            spans = line.get("spans") or []
            text = "".join(str(s.get("text") or "") for s in spans).strip()
            if not text:
                continue
            dx, dy = (round(float(v), 2) for v in line.get("dir") or (1, 0))
            ox, oy = (float(v) for v in spans[0]["origin"])
            base = (dx, dy, oy * dx - ox * dy)  # the writing direction, and the distance across it (rotated text too)
            size = max(float(s.get("size") or 0) for s in spans)
            if out and last is not None and last[:2] == base[:2] and abs(base[2] - last[2]) <= size * _SAME_LINE:
                out[-1] += " " + text
            else:
                out.append(text)
            last = base
    return "\n".join(out)


def _pypdf_texts(data: bytes) -> list[str] | None:
    try:
        from pypdf import PdfReader  # pyright: ignore[reportMissingImports] - the jobs venv has it; CI may not

        return [p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages]
    except Exception:  # noqa: BLE001 - a file that does not open has no page to read
        return None


class Texts:
    """One check run's page texts: each file's bytes read once, kept by their sha256 for that run only, so a file
    read by more than one rule (the identity check, the number check) or filed twice is read one time."""

    def __init__(self) -> None:
        self._got: dict[str, list[str] | None] = {}

        self._inks: dict[str, dict[int, float | None]] = {}

    def of(self, data: bytes) -> list[str] | None:
        key = hashlib.sha256(data).hexdigest()
        if key not in self._got:
            self._got[key] = page_texts(data)
        return self._got[key]

    def inks(self, data: bytes) -> dict[int, float | None]:
        """Each page's ink in its text layer (chron_records ``page_ink``), by page from 1; read once per run."""
        from workrunner_adapters.chron_records import pdf_inks

        key = hashlib.sha256(data).hexdigest()
        if key not in self._inks:
            self._inks[key] = pdf_inks(data)
        return self._inks[key]


def _unread(layer: str, ink: float | None) -> bool:
    """A filed page not read by its layer (records_contract.page_reading ``layer_short_of_page``)."""
    return PR.layer_short_of_page(layer, ink)


def _a_reading(saved: str, layer: str) -> bool:
    """A saved reading of a page that is more than its own text layer laid out again (an earlier rule laid a header
    line over a scan out as the page's reading)."""
    return bool(saved.strip()) and " ".join(saved.split()) != " ".join(layer.split())


def bill(row: dict[str, Any], home: Path | None = None) -> bool:
    """A bill by the drafting lane's own rule: its name and folder, under the seat's own patterns when read."""
    rs = jobs_module("drafting/response_scope.py")
    body = load(home / CASE_FILES / SCOPE) if home is not None else None
    # Its patterns alone: the module is read by path here, so its exhibit table (a package import) is never read.
    own = body.get("patterns") if isinstance(body, dict) else None
    pats = rs.patterns({rs.KEY: {"patterns": own}} if own else None)
    shown = {"name": row.get("name"), "ext": row.get("ext"), "folder": row.get("folder") or ""}
    return not row.get("deleted") and rs.categorize(shown, pats) == "billing"


def of_record(entry: dict[str, Any], name: str, message: str) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """The lead's ``patient_of_record`` on a file's entry: that person, and the findings on it."""
    raw = entry.get("patient_of_record")
    if raw is None:
        return None, []
    full = " ".join(str(raw.get("name") or "").split()) if isinstance(raw, dict) else ""
    why = str(raw.get("why") or "").strip() if isinstance(raw, dict) else ""
    if not why or len(full.split()) < 2 or person.name_of(full) is None:
        return None, [{"code": "patient_of_record_needs_a_full_name_and_why", "file": name}]
    said = re.search(r"(?<!\w)" + r"\s+".join(map(re.escape, full.split())) + r"(?!\w)", message, re.I)
    found = [] if said else [{"code": "patient_of_record_not_in_reply", "file": name}]
    return {"name": full, "birth_date": None, "other_names": []}, found


def _pages(name: str, data: bytes, read: list[str], texts: Texts | None = None) -> list[str] | None:
    """A filed file's pages: a PDF's text layer, a page not read by its layer (``_unread``) by the reading saved for
    these very bytes (``read``: result_cites ``Saved.of_bytes``); a Word file as one page."""
    if name.lower().endswith(".docx"):
        try:
            return [wordxml.text_of(wordxml.read_xml(data))]
        except wordxml.WordError:
            return [""]  # the Word checks refuse a file that does not open
    texts = texts or Texts()
    layer = texts.of(data)
    if layer is None:
        return None
    inks = texts.inks(data) if any(n < len(read) and _a_reading(read[n], t) for n, t in enumerate(layer)) else {}
    return [read[n] if n < len(read) and _a_reading(read[n], t) and _unread(t, inks.get(n + 1)) else t
            for n, t in enumerate(layer)]  # fmt: skip


def check(home: Path, files: list[Any], result: dict[str, Any], saved: Any,
          texts: Texts | None = None) -> tuple[list[Any], list[Any]]:  # fmt: skip
    """Every filed PDF and Word file (result_check ``File``s, each with the lead's entry by its path), each PDF's
    pages read once in the run (``texts``)."""
    texts = texts or Texts()
    entries = {str(Path(str(e.get("path")))): e for e in result.get("files") or [] if isinstance(e, dict)}
    message = str(result.get(MESSAGE) or "")
    findings: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    for f in files:
        if not f.name.lower().endswith((".pdf", ".docx")):
            continue
        entry = entries.get(str(f.src)) or {}
        por, found = of_record(entry, f.name, message)
        findings += found
        if por is not None:
            notes.append({"code": "patient_of_record", "file": f.name, "claim": str(entry["patient_of_record"]["why"])})
        read = saved.of_bytes(f.data) if f.name.lower().endswith(".pdf") else []
        pages = _pages(f.name, f.data, read, texts)
        if pages is None:
            findings.append({"code": "pdf_does_not_open", "file": f.name})
            continue
        if f.name.lower().endswith(".pdf"):  # a scan or photograph no one read: whose it is cannot be known
            layer, inks = texts.of(f.data) or [], texts.inks(f.data)
            findings += [{"code": "page_not_read", "file": f.name, "page": n} for n, t in enumerate(layer, 1)
                         if _unread(t, inks.get(n)) and not (n <= len(read) and _a_reading(read[n - 1], t))]  # fmt: skip
            findings += damaged(home, f.name, f.data, message)
        people = clients(home) + ([por] if por else [])
        if any(printed(t, None)["patients"] for t in pages) and not people:
            findings.append({"code": "client_identity_unread", "file": f.name})
            continue
        theirs, born, after = _theirs(pages, read, people)
        findings += [{"code": "other_persons_page", "file": f.name, "page": n} for n in sorted(theirs)]
        findings += [{"code": "other_birth_date_page", "file": f.name, "page": n} for n in sorted(born)]
        findings += [{"code": "follows_other_persons_page", "file": f.name, "page": n} for n in after]
    return findings, notes


def _known(people: list[dict[str, Any]], shown: list[dict[str, Any]], mine: list[bool]) -> list[str]:
    """The client's birth dates: each card's, and each four-digit-year date on this file's pages naming them."""
    seen = [
        values.date_of(d)
        for p, m in zip(shown, mine, strict=True)
        if m
        for d in p["dates"]
        if len(d.rpartition("/")[2]) == 4
    ]
    today = date.today().isoformat()
    return sorted({str(c["birth_date"]) for c in people if c.get("birth_date")} | {d for d in seen if d and d <= today})


def _verdict(dates: list[str], known: list[str]) -> bool | None:
    """True: a birth date of the page is the client's; False: one is printed and none is; None: nothing to judge
    (``person.born_match``: a two-digit year by its last two digits, a date in the future dropped)."""
    got = [person.born_match(d, k, date.today()) for d in dates for k in known]
    return True if True in got else (False if False in got else None)


def _theirs(pages: list[str], read: list[str], people: list[dict[str, Any]]) -> tuple[set[int], set[int], list[int]]:
    """Another person's pages by a patient label (``foreign``, never cleared); pages whose labelled birth date is none
    of the client's (``_known``; a police report's driver, a declarations page: cleared by a saved reading naming the
    client); and the pages after another person's page that name no one and print no birth date, up to the next
    labelled page of the client's. A saved reading naming the client clears its own page only (``row_tools save``)."""
    names = [n for c in people for n in whose.client_names(c)]
    shown = [printed(t, None) for t in pages]
    mine = [any(person.name_match(x, names) == "full" for x in p["patients"]) for p in shown]
    known = _known(people, shown, mine)
    cleared = {n for n in range(1, len(pages) + 1)
               if n <= len(read) and person.names_person(_POSSESSIVE.sub("", read[n - 1]), names)}  # fmt: skip
    by_name = {n for n, (t, p) in enumerate(zip(pages, shown, strict=True), 1) if p["patients"] and foreign(t, people)}
    by_dob = {n for n, p in enumerate(shown, 1) if n not in by_name and _verdict(p["dates"], known) is False}
    after: list[int] = []
    following = False
    for n, (t, p) in enumerate(zip(pages, shown, strict=True), 1):
        if n in by_name or (n in by_dob and n not in cleared):
            following = True
        elif mine[n - 1]:
            following = False  # a labelled page of the client's ends the run
        elif following and t.strip() and not p["patients"] and not p["dates"] and n not in cleared:
            after.append(n)
    return by_name, by_dob - cleared, after


__all__ = ["BILLS", "CLIENTS", "EXHIBITS", "LISTING", "OTHER_KIND", "RECORDS", "SCOPE", "Texts", "bill", "check", "clients",
           "foreign", "jobs_module", "load", "page_texts", "printed"]  # fmt: skip
