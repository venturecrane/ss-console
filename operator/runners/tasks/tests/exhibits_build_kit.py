"""Shared fixtures for the exhibit-build answer key (``tasks.drafting.exhibits``).

Tiny synthetic PDFs made with pymupdf, laid out as the pull and the scope step
leave a response task's data directory: ``raw/<file>`` the pulled bytes,
``corpus.json`` the pull's rows (``path``, ``sha256``), ``scope.json`` every
file's category, and ``exhibits.json`` from the real ``exhibit_plan.run``.
Every name, date and number here is invented.

The client is ``CLIENT`` (date of birth ``CLIENT_DOB``, record number
``CLIENT_MRN``); another person, ``OTHER``, has a chart of their own in the
same folder and one consent form inside the client's chart. The firm is the
drafting test kit's "Example & Example, LLP".
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from drafting_testkit import firm_data

from tasks.drafting import exhibit_plan as xp, response_scope as rs

CLIENT = "Avery Q. Testerman"
CLIENT_DOB = "03/14/1981"
CLIENT_DOB_ISO = "1981-03-14"
CLIENT_MRN = "CL-55021"
OTHER = "Jordan Placeholder"
OTHER_DOB = "07/22/1964"
OTHER_MRN = "OT-88310"
FIRM_NAME = "Example & Example, LLP"

TABLE: dict[str, Any] = {
    "letters": [
        {"letter": "A", "title": "Medical Records", "categories": ["medical_records"]},
        {"letter": "B", "title": "MEDICAL BILLS", "categories": ["billing"]},
        {"letter": "D", "title": "INCIDENT DOCUMENTS", "categories": ["incident_report", "photographs"]},
        {"letter": "E", "title": "WAGE LOSS", "categories": ["employment_wage"]},
    ],
    "never": [{"reason": "an insurance letter", "names": [r"(?i)letter.*(farmers|insur)"]}],
}
PLAN = [{"key": "set-1", "variant": "requests_for_production", "label": "x", "served": 0}]
#: The matter's facts as ``demand.facts`` writes them, with the client's date of
#: birth the build adds (ISO, from the contact's ``person.birthDate``).
FACTS: dict[str, Any] = {
    "client_name": CLIENT,
    "client_names": [CLIENT],
    "client_dob": CLIENT_DOB_ISO,
    "matter_number": "M-0001",
    "errors": [],
}


def firm(build: bool | None = True, **over: Any) -> dict[str, Any]:
    """The drafting firm file with the exhibit table; ``build`` None leaves the key out."""
    table = dict(TABLE)
    if build is not None:
        table["build"] = build
    return firm_data(response_scope={"exhibits": table}, **over)


# ---- page text -----------------------------------------------------------------------------
def record(n: int, name: str = CLIENT, dob: str | None = CLIENT_DOB, mrn: str | None = CLIENT_MRN) -> str:
    ids = f"Patient: {name}" + (f"   DOB: {dob}" if dob else "") + (f"   MRN: {mrn}" if mrn else "")
    return (
        "VALLEY ORTHOPAEDICS CLINIC - OFFICE VISIT\n"
        f"{ids}\n"
        f"Date of service: 0{(n % 9) + 1}/1{n % 9}/2025\n"
        "Chief complaint: neck pain and low back pain after a motor vehicle collision.\n"
        f"History: the patient reports pain rated {n % 10}/10, worse with lifting and sitting.\n"
        "Exam: tenderness over the paraspinal muscles, range of motion reduced by a third.\n"
        "Assessment: cervical strain; lumbar strain.\n"
        f"Plan: physical therapy twice a week, follow up in {n + 2} weeks. Visit note {n}.\n"
    )


def other_page(n: int) -> str:
    return (
        "DESERT VALLEY HOSPITAL - INPATIENT RECORD\n"
        f"Patient: {OTHER}   DOB: {OTHER_DOB}   MRN: {OTHER_MRN}\n"
        f"Nursing note {n}: the patient was resting comfortably, vital signs within normal limits.\n"
        "Medications were given as ordered and the plan of care was reviewed with the family.\n"
    )


def other_consent() -> str:
    return (
        "CONSENT FOR TREATMENT\n"
        f"Patient: {OTHER}   DOB: {OTHER_DOB}\n"
        "I consent to the examination and treatment recommended by my physician and the clinic staff.\n"
        "Signature of patient ____________________   Date 02/02/2025\n"
    )


def other_mrn_only() -> str:
    """A progress note carrying only the other person's record number."""
    return (
        "DESERT VALLEY HOSPITAL - PROGRESS NOTE\n"
        f"MRN: {OTHER_MRN}\n"
        "Subjective: the patient is improving and walking the hallway with assistance.\n"
        "Objective: incision clean and dry, no drainage. Plan: discharge planning with case management.\n"
    )


def medication_record() -> str:
    """A medication administration record: most lines hold two or more times
    (``hh:mm``), the shape of a vendor's word index, and no index heading."""
    drugs = ["Acetaminophen 500 mg", "Ibuprofen 600 mg", "Cyclobenzaprine 5 mg", "Ondansetron 4 mg",
             "Gabapentin 300 mg", "Omeprazole 20 mg", "Docusate 100 mg", "Lidocaine patch"]  # fmt: skip
    lines = [f"{d}   given 08:00, 12:00, 16:00, 20:00" for d in drugs]
    return f"MEDICATION ADMINISTRATION RECORD\nPatient: {CLIENT}   DOB: {CLIENT_DOB}\n" + "\n".join(lines) + "\n"


def provider_letter() -> str:
    """A typed letter from a provider to the firm, inside the provider's file."""
    return (
        "VALLEY ORTHOPAEDICS CLINIC\n"
        f"Re: {CLIENT}\n"
        "Dear Counsel:\n"
        "Enclosed are the records you asked for. Our fee for copies is stated on the enclosed invoice.\n"
        "Sincerely,\nHealth Information Management\n"
    )


def typed_invoice() -> str:
    return (
        "INVOICE No. 4471\n"
        "Copy service: records retrieval, 42 pages              $61.50\n"
        "Certification fee                                     $15.00\n"
        "Total                                                 $76.50\n"
    )


def settlement_statement() -> str:
    return (
        "SETTLEMENT STATEMENT\n"
        f"Client: {CLIENT}\n"
        "Gross recovery, fees, costs and medical liens paid from the settlement.\n"
    )


def client_note(n: int, head: str = f"Patient: {CLIENT}") -> str:
    """A nurse's continuation page whose subject line names the client
    (``head``) and that carries no date of birth, record number or heading
    shared with another page."""
    return (
        f"NURSING NOTE {n} CONTINUED\n"
        f"{head}\n"
        "Seen walking in the hall and tolerated the exercises.\n"
        "Ice applied for twenty minutes. Will continue the plan of care.\n"
    )


def other_note(head: str, line: str) -> str:
    """Another person's continuation page (headed ``head``) naming the client
    whole on one line (``line``), as a copy recipient, referrer or guardian."""
    return f"{head}\nNURSING NOTE CONTINUED\n{line}\nSeen for a sore throat. Rest and fluids.\n"


def unidentified_statement() -> str:
    """A billing page code cannot tie to anyone: an account number only."""
    return (
        "STATEMENT OF CHARGES\n"
        "Account No. 77-1203\n"
        "Office visit, established patient          $150.00\n"
        "Physical therapy evaluation               $210.00\n"
        "Balance due                               $360.00\n"
    )


def fax_cover() -> str:
    return (
        "FAX COVER SHEET\n"
        f"To: {FIRM_NAME}\n"
        "From: Valley Orthopaedics Clinic, Health Information Management\n"
        "Date: 05/02/2026     Pages including cover: 13\n"
        "Re: records you requested. Confidential health information enclosed.\n"
    )


def bare_fax_cover() -> str:
    """A fax cover whose title is the one word."""
    return f"FAX\nTo: {FIRM_NAME}\nFrom: Desert Imaging Center\nPages including cover: 4\n"


def letter_with_fax_label() -> str:
    """The second page of an insurer's letter: its letterhead puts the fax label
    on its own line, with the number on the next; no greeting or closing."""
    return (
        "SAGUARO MUTUAL INSURANCE COMPANY\n"
        "Claims Department\n"
        "Fax:\n"
        "(555) 010-2299\n"
        "Page 2\n"
        "The amounts listed above were paid on the dates shown. Please contact the adjuster with any questions.\n"
    )


def request_letter() -> str:
    return (
        f"{FIRM_NAME}\n"
        "100 Example Avenue, Suite 200, Exampletown\n"
        "April 3, 2026\n"
        "Custodian of Records\n"
        "Re: Request for Medical Records and Billing\n"
        f"Our client: {CLIENT}   Date of Birth: {CLIENT_DOB}\n"
        "Dear Custodian of Records:\n"
        "This office represents the above named client. Please provide complete copies of all medical\n"
        "records and itemized billing. A signed authorization is enclosed.\n"
        f"Sincerely,\n{FIRM_NAME}\n"
    )


def authorization() -> str:
    return (
        "AUTHORIZATION FOR RELEASE OF PROTECTED HEALTH INFORMATION\n"
        "(HIPAA, 45 CFR 164.508)\n"
        f"Patient Name: {CLIENT}   Date of Birth: {CLIENT_DOB}\n"
        f"I authorize Valley Orthopaedics Clinic to release my records to {FIRM_NAME}.\n"
        "This authorization expires one year from the date signed.\n"
        "Signature of patient or representative ____________________\n"
    )


def esign_authorization() -> str:
    """An authorization signed electronically: the envelope line at its top."""
    return "DocuSign Envelope ID: 3F2A9C1B-0D4E-4A11-9B7C-5E6F7A8B9C0D\n" + authorization()


def titled_authorization() -> str:
    """The exact form title, no envelope line."""
    return (
        "AUTHORIZATION FOR USE OR DISCLOSURE OF HEALTH INFORMATION\n"
        f"Patient Name: {CLIENT}   Date of Birth: {CLIENT_DOB}\n"
        f"I authorize Valley Orthopaedics Clinic to disclose my records to {FIRM_NAME}.\n"
    )


def letter_naming_a_fax() -> str:
    """A provider's letter whose body mentions a fax cover sheet: a letter, not a cover."""
    return (
        "VALLEY ORTHOPAEDICS CLINIC\n"
        f"Re: {CLIENT}\n"
        "Dear Counsel:\n"
        "The fax cover sheet we sent on May 2 listed the wrong page count; the records are complete.\n"
        "Sincerely,\nHealth Information Management\n"
    )


def lien_bill() -> str:
    """A treating provider's itemized bill on a lien, billed to the firm for
    the client's care: the client's damages evidence."""
    return (
        "DESERT SPINE CHIROPRACTIC\n"
        "INVOICE 7731\n"
        f"Bill To: {FIRM_NAME}, attorney for {CLIENT}\n"
        "Patient: " + CLIENT + "   Services on lien\n"
        "98941 chiropractic manipulation, 3-4 regions      $85.00\n"
        "97110 therapeutic exercise                        $60.00\n"
        "Total due                                         $145.00\n"
    )


def faxed_other_chart(n: int) -> str:
    """Another patient's chart page, faxed to the firm: the fax header names
    the firm, the page carries no labelled date of birth."""
    return (
        f"05/02/2026 10:1{n} FAX TO {FIRM_NAME.upper()} PAGE {n}\n"
        "DESERT VALLEY HOSPITAL - PROGRESS NOTE\n"
        f"Patient: {OTHER}   MRN: {OTHER_MRN}\n"
        "Assessment: lumbar strain, improving. Plan: continue home exercise.\n"
    )


def intake_qa(n: int) -> str:
    """A nurse's phone intake written as questions and answers, inside a chart."""
    return (
        "VALLEY ORTHOPAEDICS CLINIC - PHONE TRIAGE\n"
        f"Patient: {CLIENT}   DOB: {CLIENT_DOB}\n"
        f"Q: Where is the pain today? (call {n})\nA: Lower back and neck.\n"
        "Q: Any numbness?\nA: No.\n"
    )


def vendor_invoice() -> str:
    """A records vendor's invoice billed to the firm."""
    return (
        "EXAMPLE RECORDS RETRIEVAL\n"
        "INVOICE 2026-0412\n"
        f"Bill To: {FIRM_NAME}\n100 Example Avenue, Suite 200\n"
        "Records retrieval, Valley Orthopaedics Clinic            $61.50\n"
        "Total due                                                $61.50\n"
    )


def intentionally_blank() -> str:
    return "This page intentionally left blank.\n"


def statement_page(n: int) -> str:
    """A page of a recorded statement: question-and-answer lines."""
    return (
        f"Page {n}\n"
        "Q. Where were you going when the collision happened?\n"
        "A. I was driving home from work on Example Road.\n"
        "Q. Did you see the other car before it struck you?\n"
        "A. Only in the mirror, a second before.\n"
    )


def statement_title() -> str:
    return "RECORDED STATEMENT\nTaken by telephone on March 4, 2026\nAdjuster: Example Claims Service\n"


def word_index(part: int) -> str:
    terms = [
        "abdomen", "abrasion", "ache", "acute", "allergy", "ambulate", "analgesic", "ankle", "anterior",
        "anxiety", "arm", "assessment", "back", "bilateral", "blood", "brace", "bruise", "cervical",
    ]  # fmt: skip
    lines = [
        f"{t} {part}:{i + 3}, {part + 1}:{(i * 7) % 25 + 1}, {part + 4}:{(i * 3) % 25 + 2}" for i, t in enumerate(terms)
    ]
    return "WORD INDEX\nThis list is computer generated\n" + "\n".join(lines) + "\n"


def garbled() -> str:
    """A text layer that is not the page's words: letter-digit soup, no common word."""
    toks = ["xq7rz", "b4kkt", "pl9vw", "zz3qm", "kr8tn", "wq2xp", "mn5vb", "tr6pq", "gh1zx", "vb0kl"]
    return "\n".join(" ".join(toks[(i + j) % len(toks)] for j in range(9)) for i in range(10)) + "\n"


def incident_report() -> str:
    return (
        "TRAFFIC COLLISION REPORT\n"
        f"Party 1: {CLIENT}   DOB: {CLIENT_DOB}\n"
        "Location: Example Road at First Street. Vehicle 2 failed to stop and struck vehicle 1 from behind.\n"
        "Officer narrative: both drivers were interviewed at the scene; party 1 reported neck pain.\n"
    )


# ---- PDFs ------------------------------------------------------------------------------------
#: A page spec: text, or one of the markers below.
BLANK = object()
SCANNED = object()  # a picture of a page, no text layer
BLANK_SCAN = object()  # a picture of an empty page (a duplex scan's back), no text layer
PEN_SCAN = object()  # the same, with one thin 60%-grey pen line (a lone signature or note)


@dataclass(frozen=True)
class Stamped:
    """A typed page with a small picture on it (a logo, a stamp, a filled-in
    value drawn as an image): two pages with the same ``text`` and a different
    ``seed`` carry the same words and a different picture."""

    text: str
    seed: int


def _stamp(seed: int) -> Any:
    import pymupdf

    src = pymupdf.open()
    s = src.new_page(width=120, height=40)
    s.insert_text((6, 26), f"value {seed}", fontsize=14)
    pix = s.get_pixmap(dpi=40)
    src.close()
    return pix


def pdf(pages: list[Any]) -> bytes:
    import pymupdf

    doc = pymupdf.open()
    for spec in pages:
        page = doc.new_page()
        if spec is BLANK:
            continue
        if spec is BLANK_SCAN or spec is PEN_SCAN:
            white = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 170, 220), False)
            white.set_rect(white.irect, (255, 255, 255))
            page.insert_image(page.rect, pixmap=white)
            if spec is PEN_SCAN:  # an inch and a half, three-quarters of a point wide
                page.draw_line((200, 500), (308, 500), color=(0.6, 0.6, 0.6), width=0.75)
            continue
        if spec is SCANNED:
            src = pymupdf.open()
            s = src.new_page()
            s.insert_text((72, 72), "CONSENT FOR TREATMENT\nPatient signature on file", fontsize=11)
            pix = s.get_pixmap(dpi=60)
            src.close()
            page.insert_image(page.rect, pixmap=pix)
            continue
        if isinstance(spec, Stamped):
            page.insert_image(pymupdf.Rect(400, 700, 520, 740), pixmap=_stamp(spec.seed))
            spec = spec.text
        page.insert_text((40, 60), str(spec), fontsize=8)
    data = doc.tobytes(no_new_id=True)
    doc.close()
    return data


def shared_scan_pdf(n: int) -> bytes:
    """``n`` pages, every other one a scanned picture with a one-line text
    layer, the rest typed records, with every page's picture listed in ONE
    resource dictionary all pages share (as some scanners write a file): a
    page's image list is then as long as the file."""
    import pymupdf

    doc = pymupdf.open()
    for i in range(n):
        p = doc.new_page()
        if i % 2:
            p.insert_image(p.rect, pixmap=_stamp(i))
            p.insert_text((40, 60), f"Scanned page {i}", fontsize=8)
        else:
            p.insert_text((40, 60), record(i), fontsize=8)
    names: dict[str, int] = {}
    for i in range(n):
        page = doc[i]
        for img in page.get_images(full=True):
            name = f"{img[7]}p{i}"
            names[name] = img[0]
            for cx in page.get_contents():
                doc.update_stream(cx, doc.xref_stream(cx).replace(img[7].encode(), name.encode()))
    shared = doc.get_new_xref()
    doc.update_object(shared, "<<" + " ".join(f"/{k} {v} 0 R" for k, v in names.items()) + ">>")
    for i in range(n):
        kind, val = doc.xref_get_key(doc[i].xref, "Resources")
        if kind == "xref":
            doc.xref_set_key(int(val.split()[0]), "XObject", f"{shared} 0 R")
        else:
            doc.xref_set_key(doc[i].xref, "Resources/XObject", f"{shared} 0 R")
    data = doc.tobytes(no_new_id=True)
    doc.close()
    return data


def form_scan_pdf(seed: int, n: int) -> bytes:
    """``n`` scanned pages, each drawn as a form that wraps its own picture (as
    some scanners write a file): the page's drawing words are the same on
    every page and in every such file; only the pictures differ (``seed``)."""
    import pymupdf

    src = pymupdf.open()
    for i in range(n):
        pg = src.new_page()
        pg.insert_image(pg.rect, pixmap=_stamp(seed * 100 + i))
    doc = pymupdf.open()
    for i in range(n):
        pg = doc.new_page()
        pg.show_pdf_page(pg.rect, src, i)
    data = doc.tobytes(no_new_id=True)
    doc.close()
    src.close()
    return data


def unresolved_scan_pdf(title: str, n: int) -> bytes:
    """``n`` pages that each draw a picture by a name the page does not define
    (a damaged scan): the drawing words are the same in every such file, and
    only ``title`` makes the files' bytes differ."""
    import pymupdf

    doc = pymupdf.open()
    for _ in range(n):
        pg = doc.new_page()
        pg.insert_text((72, 72), " ")  # gives the page a contents stream to rewrite
        doc.update_stream(pg.get_contents()[0], b"q 600 0 0 800 0 0 cm /Ghost Do Q")
    doc.set_metadata({"title": title})
    data = doc.tobytes(no_new_id=True)
    doc.close()
    return data


def unresolved_form_scan_pdf(title: str, n: int) -> bytes:
    """``n`` pages each drawn as a form whose picture name does not resolve
    inside the form (:func:`unresolved_scan_pdf`, wrapped as a scanner wraps)."""
    import pymupdf

    src = pymupdf.open(stream=unresolved_scan_pdf(title, n), filetype="pdf")
    doc = pymupdf.open()
    for i in range(n):
        doc.new_page().show_pdf_page(doc[i].rect, src, i)
    doc.set_metadata({"title": title})
    data = doc.tobytes(no_new_id=True)
    doc.close()
    src.close()
    return data


def _pages_in(blob: bytes, ext: str) -> int:
    if ext != ".pdf":
        return 1
    import pymupdf

    try:
        with pymupdf.open(stream=blob, filetype="pdf") as doc:
            return len(doc)
    except Exception:  # noqa: BLE001 - a broken PDF in a test counts no pages, as the scope stage counts it
        return 0


#: A typed note of 200 to 399 characters: not thin, so a picture's cover decides whether it is read.
MID_NOTE = "\n".join(["Follow up visit note, the patient reports steady improvement in neck pain."] * 4)


def cover_pdf() -> bytes:
    """Pages where the share of the page the pictures cover decides
    ``readable.vision_pages``: a full-page picture, a logo, one picture drawn
    twice (a quarter in all), overlapping copies summing to a quarter, a
    picture partly off the page, each with ``MID_NOTE`` and twice over (the
    second time with one shared picture)."""
    import pymupdf

    doc = pymupdf.open()
    w, h = 612, 792
    layouts = [
        [pymupdf.Rect(0, 0, w, h)],
        [pymupdf.Rect(40, 40, 140, 80)],
        [pymupdf.Rect(0, 0, w / 2, h / 4), pymupdf.Rect(w / 2, h / 4, w, h / 2)],
        [pymupdf.Rect(0, 0, w / 4, h / 4)] * 3 + [pymupdf.Rect(0, 0, w / 4, h / 8)],
        [pymupdf.Rect(-100, -100, w / 2, h / 2)],
    ]
    for i, rects in enumerate(layouts * 2):
        p = doc.new_page(width=w, height=h)
        for k, r in enumerate(rects):
            p.insert_image(r, pixmap=_stamp(1 if i >= len(layouts) else 100 + k))
        p.insert_text((40, 500), MID_NOTE, fontsize=7)
    data = doc.tobytes(no_new_id=True)
    doc.close()
    return data


def mixed_pages(n: int) -> list[Any]:
    """An ordinary file's page shapes, ``n`` pages: typed, scanned, short, stamped, blank, garbled."""
    shapes = [record(1), SCANNED, "Short typed page.\n", Stamped("Short typed page.\n", 1),
              Stamped(record(2), 2), BLANK, garbled(), Stamped(MID_NOTE, 3)]  # fmt: skip
    return [shapes[i % len(shapes)] for i in range(n)]


def jpg() -> bytes:
    import pymupdf

    src = pymupdf.open()
    s = src.new_page(width=200, height=150)
    s.insert_text((20, 40), "scene", fontsize=14)
    data = s.get_pixmap(dpi=40).tobytes("jpeg")
    src.close()
    return data


def page_texts(path: Path) -> list[str]:
    import pymupdf

    with pymupdf.open(str(path)) as doc:
        return [p.get_text() for p in doc]


def norm(text: str) -> str:
    return " ".join(text.split())


# ---- the data directory ------------------------------------------------------------------------
@dataclass
class File:
    id: str
    name: str
    folder: str
    category: str
    pages: list[Any] = field(default_factory=list)
    blob: bytes | None = None  # an image file's bytes instead of a PDF


@dataclass
class Matter:
    data: Path
    files: dict[str, File]
    sha: dict[str, str]
    paths: dict[str, Path]


def make(tmp_path: Path, files: list[File], firm_body: dict[str, Any] | None = None) -> Matter:
    """The data directory as pull, scope and ``exhibit_plan.run`` leave it."""
    data = tmp_path / "data"
    raw = data / "raw"
    raw.mkdir(parents=True)
    corpus, listed, sha, paths = [], [], {}, {}
    for f in files:
        blob = f.blob if f.blob is not None else pdf(f.pages)
        ext = Path(f.name).suffix.lower()
        p = raw / f"{f.id}{ext}"
        p.write_bytes(blob)
        sha[f.id] = hashlib.sha256(blob).hexdigest()
        paths[f.id] = p
        n = len(f.pages) if f.blob is None else _pages_in(blob, ext)
        corpus.append({"id": f.id, "name": f.name, "folder": f.folder, "ext": ext, "ok": True, "kind": "file",
                       "path": str(p), "sha256": sha[f.id], "pages": n})  # fmt: skip
        listed.append({"id": f.id, "name": f.name, "folder": f.folder, "category": f.category, "pages": n,
                       "read": False})  # fmt: skip
    (data / "corpus.json").write_text(json.dumps(corpus, indent=1))
    (data / rs.SCOPE).write_text(json.dumps({"needed": [], "files": listed}, indent=1))
    xp.run(data, firm_body if firm_body is not None else firm(), PLAN)
    return Matter(data, {f.id: f for f in files}, sha, paths)


#: The main matter. Page numbers below are 1-based, per file.
CHART = [
    fax_cover(),  # 1 cover
    request_letter(),  # 2 the firm's request letter: kept and named for review
    esign_authorization(),  # 3 an e-signed authorization
    record(1),  # 4
    record(2),  # 5
    record(2),  # 6 the same words as page 5: a repeated page is the client's record, kept
    word_index(1),  # 7 vendor word index, interior
    word_index(2),  # 8
    BLANK,  # 9
    other_consent(),  # 10 another person's consent form, inside the client's chart: the look's
    other_mrn_only(),  # 11 another person's record number only: the look's
    record(3, name="Avery R. Testerman"),  # 12 a different middle initial, the client's DOB
    record(4, name="Avery Oldname", dob=None, mrn=None),  # 13 a maiden surname, nothing else
]
#: (file id, page) -> the decision, the look applied.
CHART_DECISIONS = {
    1: "leave_out", 2: "keep_named", 3: "leave_out", 4: "keep", 5: "keep", 6: "keep", 7: "leave_out",
    8: "leave_out", 9: "leave_out", 10: "leave_out_named", 11: "leave_out_named", 12: "keep",
}  # fmt: skip
#: Page 13 may be confirmed or kept and named; never left out.
KEPT_EITHER_WAY = {"keep", "keep_named"}


def main_files() -> list[File]:
    return [
        File("1", "Valley Ortho records.pdf", "/Medical/Valley Ortho", "medical_records", CHART),
        File("2", "Inpatient chart.pdf", "/Medical/Valley Ortho", "medical_records", [other_page(n) for n in range(5)]),
        File("3", "Desert Imaging report.pdf", "/Medical/Desert Imaging", "medical_records", [record(7), record(8)]),
        File("4", "Valley Ortho ledger.pdf", "/Medical/Valley Ortho", "billing",
             [record(9).replace("OFFICE VISIT", "ITEMIZED BILL"), unidentified_statement()]),
        File("5", "Records request packet.pdf", "/Medical", "medical_records", [request_letter(), authorization()]),
        File("6", "Letter to Farmers 3-2.pdf", "/Insurance", "insurance", [record(10)]),
        File("7", "Incident report.pdf", "/Incident", "incident_report", [incident_report()]),
        File("8", "Wage request packet.pdf", "/Wage", "employment_wage", [fax_cover(), esign_authorization()]),
    ]  # fmt: skip


#: What each exhibit holds after the decide step, in Index order: (file id, kept source pages).
WANT = {
    "A": [("1", [2, 4, 5, 6, 12, 13]), ("3", [1, 2]), ("5", [1, 2])],
    "B": [("4", [1, 2])],
    "D": [("7", [1])],
}

PRODUCTION = """PLAINTIFF'S RESPONSES TO REQUESTS FOR PRODUCTION, SET ONE

REQUEST FOR PRODUCTION NO. 1:

All medical records.

RESPONSE TO REQUEST FOR PRODUCTION NO. 1:

Responding Party will produce the records attached as Exhibit A.

REQUEST FOR PRODUCTION NO. 2:

All bills.

RESPONSE TO REQUEST FOR PRODUCTION NO. 2:

Responding Party will produce Exhibits A and B.

REQUEST FOR PRODUCTION NO. 3:

All documents about the incident.

RESPONSE TO REQUEST FOR PRODUCTION NO. 3:

Responding Party will produce Exhibit D.
"""
OBJECTIONS = """PLAINTIFF'S RESPONSES TO REQUESTS FOR PRODUCTION, SET TWO

REQUEST FOR PRODUCTION NO. 1:

All social media posts.

RESPONSE TO REQUEST FOR PRODUCTION NO. 1:

Responding Party objects to this request as overbroad and not reasonably limited in time.
"""
CLOSE = "\nDATED: December 1, 2026\n\nALPHA EXAMPLE\n"


def decided(
    m: Matter,
    firm_body: dict[str, Any] | None = None,
    facts: dict[str, Any] | None = None,
    looks: dict[tuple[str, int], str] | None = None,
) -> list[dict]:
    """read_pages, the whose-page look's answers as the task applies them
    (``exhibit_stage._whose``; by default :func:`look`), then decide, through
    the module's public steps."""
    from tasks.drafting import exhibit_stage as S, exhibits as X

    body = firm_body if firm_body is not None else firm()
    rows = X.read_pages(m.data, body, facts if facts is not None else FACTS)
    S._whose(rows, look(m, rows) if looks is None else looks)
    return X.decide(m.data, rows, body)


def look(m: Matter, rows: list[dict]) -> dict[tuple[str, int], str]:
    """A faithful stand-in for the whose-page look on every page code sends it
    (``exhibit_stage._unsure``): "other" where the page names the other person
    or their record number, else "none"."""
    from tasks.drafting import exhibit_stage as S

    out = {}
    for r in rows:
        if not r.get("needs_read") and S._unsure(r):
            text = page_texts(m.paths[str(r["id"])])[int(r["page"]) - 1]
            out[(str(r["id"]), int(r["page"]))] = "other" if OTHER in text or OTHER_MRN in text else "none"
    return out


def by_page(rows: list[dict]) -> dict[tuple[str, int], dict]:
    return {(str(r["id"]), int(r["page"])): r for r in rows}
