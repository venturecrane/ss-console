"""A stand-in runner for the chronology kind: the fictional matter FX-0412 (fixtures/chronology) end to end.

Each step runs in declared order through the kind's own plugin, seeing only the inputs its ``reads``
declare and the results of the steps in its ``after``, and every result goes through JSON as the runner
sends it. The agents are stand-ins: the records run answers from the answer key (key.json), and the visit
runs (transcribe, labels, facts, gap, form, write, revise, repair) read the page text they are given as a
correct transcriber, labeller, fact reader and writer would; a test changes one answer to show what code does
with it.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import paper, values
from document_deliverables.runs.api import Done
from document_deliverables.runs.core import declaration
from document_deliverables.runs.core.registry import load_plugin

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "chronology"
KIND = Path(__file__).resolve().parents[1] / "kinds" / "medical_chronology"
KEY = json.loads((FIXTURE / "key.json").read_text())
PROVIDERS = KEY["providers"]
COLUMNS = KEY["update"]["row_cells"]
CHRONOLOGY = "Medical Chronology - Dana Whitcombe.docx"


#: A made-up base in the short form: portrait, its title and the six sections, its tables of the right shapes.
#: The short form's structure as delivered (headings numbered, the visits in the Medical Summary).
SUMMARY_HEADS = ["Medical Provider", "Treatment Period", "Visits", "Reference"]
DIAGNOSTIC_HEADS = ["ICD Code", "Description", "First Diagnosed", "Reference"]
EXHIBIT_HEADS = ["Exhibit No.", "Description"]
SHORT_FORM_BASE = paper.docx([
    ("title", "Medical Chronology"),
    ("heading", "Records Reviewed and Limitations"), ("line", "The records listed below were reviewed."),
    ("heading", "1. Treatment Timeline"), ("line", ""),
    ("heading", "2. Past Treatment History"), ("table", [SUMMARY_HEADS, ["x", "x", "x", "x"]]),
    ("heading", "3. Diagnostic Highlights"), ("table", [DIAGNOSTIC_HEADS, ["x", "x", "x", "x"]]),
    ("heading", "4. Medical Summary"), ("table", [["x", "x"]]),
    ("heading", "5. Exhibit List"), ("table", [EXHIBIT_HEADS, ["x", "x"]]),
])  # fmt: skip


def provider_code(name: str) -> str:
    """The key's code for a provider: its full name, or the practice its letterhead names (the cut's facility)."""
    key = values.provider_key(name)
    return next(code for code, full in PROVIDERS.items() if values.provider_key(full) == key
                or values.provider_key(full.split("(")[0]) == key)  # fmt: skip


def table_docx(rows: list[list[str]]) -> bytes:
    """A chronology Word file: the header the key names and ``rows`` under it."""
    return paper.docx([("title", "Medical Chronology"), ("table", [COLUMNS, *rows])])


def manifest(case: str) -> dict[str, Any]:
    return json.loads((FIXTURE / ("manifest.json" if case == "new" else "manifest_update.json")).read_text())


def _printed(case: str) -> dict[str, tuple[Any, Any]]:
    return {
        f"{f['file']}#{p['page']}": (p["printed_patient"], p["printed_birth_date"])
        for f in manifest(case)["files"]
        for p in f["pages"]
    }


# -- the stand-in agents ---------------------------------------------------------------------------------


def reader(case: str) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """A correct records run: every page's printed name and birth date, and the billed lines."""
    printed = _printed(case)

    def read(batch: dict[str, Any]) -> dict[str, Any]:
        given = {f"{p['file']}#{p['page']}" for p in batch["pages"]}
        pages = [{"file": k.rsplit("#", 1)[0], "page": int(k.rsplit("#", 1)[1])} for k in sorted(given)]
        pages = [{**p, "patient": printed[f"{p['file']}#{p['page']}"][0]} for p in pages]
        pages = [{**p, "birth_date": printed[f"{p['file']}#{p['page']}"][1]} for p in pages]
        billing = [
            {
                **{k: b[k] for k in ("date", "code", "description", "file", "page")},
                "amount": values.money(b["amount_cents"]),
            }
            for b in (KEY["new"]["billing"]["lines"] if case == "new" else [])
            if f"{b['file']}#{b['page']}" in given
        ]
        return {"pages": pages, "billing": billing}

    return read


#: The firm's form for FX-0412: the key's columns, one heading, its word for the incident.
FORM = {"columns": COLUMNS, "date_column": 0, "provider_column": 1, "summary_column": 2, "source_column": 3,
        "headings": ["Findings"], "incident": "the incident"}  # fmt: skip
_PAGE = re.compile(r"(?ms)^\[p\.(\d+)\]\n(.*?)(?=^\[p\.\d+\]|^=== FILE:|\Z)")
_FILE = re.compile(r"(?ms)^=== FILE: (.+?) \(fileId [^)]*\) ===\n(.*?)(?=^=== FILE:|\Z)")
_DATE = re.compile(r"(?im)^date(?: of service)?:\s*(\d{1,2}/\d{1,2}/\d{4})")
#: Lines that are the page's furniture, never a fact: the letterhead, the patient, date and provider lines, a
#: title in capitals, a signature, an account line; and a billed line (a bill's lines are billing, not facts).
_FURNITURE = re.compile(r"(?i:.*\|.*|patient:.*|date.*|provider:.*|therapist:.*|guarantor:.*|insurance:.*|"
                        r"statement date:.*|.*signed:.*|in-office radiographs.*|\[.*\]|.*\$\d.*)|[A-Z0-9 ,()&.-]+")  # fmt: skip


def label_answer(pages_txt: str) -> dict[str, Any]:
    """A correct labeller: each page's date of service and the facility its letterhead names."""
    rows = []
    for m in _PAGE.finditer(pages_txt):
        text = m.group(2)
        head = text.strip().splitlines()[0] if text.strip() else ""
        facility = head.split("|")[0].strip() if "|" in head else ""
        dates = [{"d": d, "r": "service"} for d in _DATE.findall(text)]
        rows.append({"page": int(m.group(1)), "dates": dates, "facility": facility,
                     "starts": "continued" not in text and "(page" not in text})  # fmt: skip
    return {"pages": rows}


def facts_answer(pages_txt: str) -> dict[str, Any]:
    """A correct fact reader: every line of the chunk's pages that is not furniture, one row each."""
    rows: list[dict[str, Any]] = []
    for fm in _FILE.finditer(pages_txt):
        for pm in _PAGE.finditer(fm.group(2)):
            for line in (x.strip() for x in pm.group(2).splitlines()):
                if line and not _FURNITURE.fullmatch(line):
                    rows.append({"cat": "exam", "fact": line.rstrip("."), "concept": "", "site": "", "side": "",
                                 "status": "present", "value": "", "when": "", "neg": False,
                                 "file": fm.group(1), "p": int(pm.group(1))})  # fmt: skip
    return {"rows": rows, "codes": [], "billing": [], "conflicts": [], "left_out": []}


def write_answer(request: dict[str, Any]) -> dict[str, Any]:
    """A correct writer: every row's fact as its own sentence, under the form's one heading."""
    text = " ".join(r["fact"][0].upper() + r["fact"][1:] + "." for r in request["rows"])
    return {"paragraphs": [{"heading": "Findings", "text": text, "rows": [r["id"] for r in request["rows"]]}]}


def visit_answer(call_key: str, kept: dict[str, bytes]) -> dict[str, Any] | None:
    """The visit runs' answers, or None for a run that is not one of them."""
    if call_key.startswith("transcribe:"):
        listed = json.loads(kept["pages.json"])
        return {"transcripts.json": {"pages": [{"file": p["file"], "page": p["page"], "handwriting": "no",
                                                "text": kept[p["image"]].decode()} for p in listed]}}  # fmt: skip
    if call_key.startswith("labels:"):
        return {"labels.json": label_answer(kept["pages.txt"].decode())}
    if call_key.startswith("gap:"):
        return {"rows.json": {"rows": []}}
    if call_key.startswith("facts:"):
        return {"rows.json": facts_answer(kept["pages.txt"].decode())}
    if call_key.startswith("form"):
        return {"form.json": FORM, "chronology.docx": table_docx([["x"] * len(COLUMNS)])}
    if call_key.startswith("write:"):
        return {"write.json": write_answer(json.loads(kept["request.json"]))}
    if call_key.startswith("revise:"):
        return {"additions.json": {"additions": []}}
    if call_key.startswith("repair:"):
        return {"repair.json": {"replace": [], "add": [], "drop": []}}
    if call_key.startswith("measure:"):
        return {"measure.json": measure_answer(kept, facts_answer)}
    if call_key.startswith("compose"):
        if "write" in json.loads(kept["job.json"]):  # briefs v5 on: only the narrative
            return {"narrative.json": narrative_answer(kept)}
        return {"chronology.docx": compose_answer(kept)}
    if call_key == "group":
        return {"groups.json": group_answer(kept)}
    return None


def group_answer(kept: dict[str, bytes]) -> dict[str, Any]:
    """The grouping run's answer: the providers as code's first pass had them, with no further evidence."""
    by: dict[str, list[dict[str, Any]]] = {}
    for f in json.loads(kept["groups_in.json"])["files"]:
        by.setdefault(f["provider_now"], []).append({"file": f["file"], "printed_name": f["provider_now"]})
    return {"groups": [{"name": n, "files": fs} for n, fs in by.items()]}


def gap_paragraph(text: str) -> str:
    """A treatment gap line set as a short form sets it: centered, bold 9 pt, spaced, ruled above and below."""
    from xml.sax.saxutils import escape

    rule = '<w:{} w:val="single" w:sz="4" w:space="1" w:color="auto"/>'
    ppr = (f'<w:pPr><w:pBdr>{rule.format("top")}{rule.format("bottom")}</w:pBdr>'
           '<w:spacing w:before="120" w:after="120"/><w:jc w:val="center"/></w:pPr>')  # fmt: skip
    return f'<w:p>{ppr}<w:r><w:rPr><w:b/><w:sz w:val="18"/></w:rPr><w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>'


def styled_gaps(data: bytes) -> bytes:
    """``data`` with every plain "Treatment Gap" paragraph set as ``gap_paragraph`` sets it."""
    import html

    from packs.law_ca.chronology import table

    def swap(m: re.Match[str]) -> str:
        return gap_paragraph(html.unescape(m.group(1)))

    plain = r'<w:p><w:r><w:t xml:space="preserve">(Treatment Gap[^<]*)</w:t></w:r></w:p>'
    return table.with_xml(data, re.sub(plain, swap, table.read_xml(data)))


def compose_answer(kept: dict[str, bytes]) -> bytes:
    """A correct composer: code's content laid out in the short form (an update: the delivered visits kept, the
    new placed by date), the connecting prose stating nothing code did not give."""
    from packs.law_ca.chronology import compose_check as CC, update as UP

    task = json.loads(kept["job.json"])
    c = task["content"]
    rows = [["\n".join(v["left"]), "\n".join([*(f"{h}: {t}" for h, t in v["paragraphs"]), *([v["marks"]] if v["marks"] else [])])]
            for v in c["medical_summary"]]  # fmt: skip
    if "delivered.docx" in kept:
        old = CC.old_dated(CC.summary_rows(kept["delivered.docx"]))
        new = [(tuple(r), v["date"] or "") for r, v in zip(rows, c["visits"], strict=True)]
        rows = [list(x) for x, _ in UP._placed([(tuple(r), d) for r, d in old], new)]
    read = c["records"]["read"]
    diagnostic: list = [DIAGNOSTIC_HEADS, ["x", "x", "x", "x"]]
    return styled_gaps(paper.docx([
        ("title", f"Medical Chronology: {task['client']['name']}"),
        ("heading", "Records Reviewed and Limitations"),
        ("line", f"{len(read)} files were reviewed, {sum(f['pages'] for f in read)} pages in all."),
        ("heading", "1. Treatment Timeline"), *(("line", g) for g in c["treatment_gaps"]),
        ("heading", "2. Past Treatment History"), ("table", [SUMMARY_HEADS, *c["past_treatment_history"]]),
        ("heading", "3. Diagnostic Highlights"), ("table", diagnostic), ("line", "The records state no ICD codes."),
        ("heading", "4. Medical Summary"), ("table", rows),
        ("heading", "5. Exhibit List"), ("table", [EXHIBIT_HEADS, *c["exhibit_list"]]),
    ]))  # fmt: skip


def narrative_answer(kept: dict[str, bytes]) -> dict[str, Any]:
    """A correct narrative writer: only the parts job.json asks for, stating only what it gives."""
    task = json.loads(kept["job.json"])
    read = task["records"]["read"]
    said: dict[str, Any] = {
        "title": [f"Medical Chronology: {task['client']['name']}"],
        "records": [f"{len(read)} files were reviewed, {sum(f['pages'] for f in read)} pages in all."],
        "diagnostic_note": "The records state no ICD codes.",
        "diagnostic": [[c, "Stated diagnosis", (task["icd_mentions"][c] or [{"date": ""}])[0]["date"], ""]
                       for c in task["icd_codes"]],
    }  # fmt: skip
    return {k: v for k, v in said.items() if k in task["write"]}


_LABEL = re.compile(r"^S(\d+): (.*)$")


def measure_answer(kept: dict[str, bytes], facts_of: Callable[[str], dict[str, Any]]) -> dict[str, Any]:
    """A correct reader of the bar's measure: every fact the chunk's pages print (the fact reader's rows) that
    no entry sentence holds, missing; every sentence a page of the chunk prints, supported by that page."""
    pages_txt, entry = kept["pages.txt"].decode(), kept["entry.txt"].decode()
    said = [(int(m.group(1)), m.group(2)) for m in map(_LABEL.match, entry.splitlines()) if m]
    entry_low = " ".join(t.lower() for _, t in said)
    units = _page_units(pages_txt)
    page_of = {(f, p): t for f, p, t in units}
    missing = [{"fact": r["fact"], "file": r["file"], "p": r["p"]} for r in facts_of(pages_txt)["rows"]
               if _printed_on(r["fact"], page_of.get((r["file"], r["p"]), "")) and r["fact"].lower() not in entry_low]  # fmt: skip
    held = []
    for n, t in said:
        page = next(((f, p) for f, p, text in units if _printed_on(t, text)), None)
        if page is not None:
            held.append({"s": n, "file": page[0], "p": page[1]})
    return {"missing": missing, "supported": held}


def _page_units(pages_txt: str) -> list[tuple[str, int, str]]:
    """(file, page, text) of every page a chunk shows."""
    return [(fm.group(1), int(pm.group(1)), pm.group(2)) for fm in _FILE.finditer(pages_txt)
            for pm in _PAGE.finditer(fm.group(2))]  # fmt: skip


def _printed_on(sentence: str, pages_txt: str) -> bool:
    """A correct reader's support: every number the sentence states is printed on these pages, and most of its
    words are."""
    from packs.law_ca.chronology import measure_match as mm

    nums, said = mm.numbers(sentence), mm.words(sentence)
    return nums <= mm.numbers(pages_txt) and len(said & mm.words(pages_txt)) >= 0.6 * max(len(said), 1)


#: Invented files that are not medical records, added to a copy of the manifest by a test (never the fixture).
LETTER = {
    "file": "Letter_to_Fictional_Mutual.pdf",
    "parent_file_id": "email-0007",
    "pages": [
        "FICTIONAL LAW GROUP\nRe: Dana Whitcombe, claim FMH-000-1234\nDear adjuster, please find enclosed ...",
        "Sincerely,\nAn Invented Associate",
    ],
}
PHOTO = {"file": "Scene_photo_1.jpg", "image": "A photograph of a step stool on a kitchen floor."}


def sorter(sort: dict[str, str] | None = None) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """A correct sorter: the key's files are records (billing a bill); a letter is correspondence, a photo a
    photograph. ``sort`` overrides a file's kind."""

    def judge(listed: dict[str, Any]) -> dict[str, Any]:
        out = []
        for f in listed["files"]:
            name = f["file"]
            kind, reason = ("medical_bill" if "Billing" in name else "medical_record"), ""
            if name == LETTER["file"]:
                kind, reason = "other", "correspondence"
            if name == PHOTO["file"]:
                kind, reason = "other", "photograph"
            if name.endswith(".docx"):
                kind, reason = "other", "correspondence"
            kind = (sort or {}).get(name, kind)
            out.append({"file": name, "kind": kind, "reason": reason})
        return {"files": out}

    return judge


def add_files(ctx: "Ctx", letter: bool = True, photo: bool = False) -> None:
    """A copy of the case's manifest, in the test's own folder, with invented non-medical files added."""
    folder = ctx.records / "extra"
    folder.mkdir(exist_ok=True)
    data = json.loads((ctx.records / "manifest.json").read_text())
    if letter:
        listed = []
        for n, text in enumerate(LETTER["pages"], start=1):
            (folder / f"letter-{n}.txt").write_text(text)
            listed.append({"page": n, "has_text_layer": True, "text": f"extra/letter-{n}.txt", "image": None})
        data["files"].append({"file": LETTER["file"], "parent_file_id": LETTER["parent_file_id"], "pages": listed})
    if photo:
        (folder / "photo.txt").write_text(PHOTO["image"])
        page = {"page": 1, "has_text_layer": False, "text": None, "image": "extra/photo.txt"}
        data["files"].append({"file": PHOTO["file"], "pages": [page]})
    (ctx.records / "manifest.json").write_text(json.dumps(data))


def as_seat_lays_it_out(ctx: "Ctx", tmp: Path) -> None:
    """The case's manifest as the seat's driver now writes it: a page with no text layer has no image path
    (the seat renders it on request), every file states its page_count; copied into the test's own folder."""
    data = json.loads((ctx.records / "manifest.json").read_text())
    for f in data["files"]:
        f["page_count"] = len(f["pages"])
        for p in f["pages"]:
            if not p["has_text_layer"]:
                p["image"] = None
    (ctx.records / "manifest.json").write_text(json.dumps(data))


def add_word_and_duplicate(ctx: "Ctx") -> None:
    """A Word file (page_count 0, its text) and a duplicate of the imaging file, in a copy of the manifest."""
    (ctx.records / "extra").mkdir(exist_ok=True)
    (ctx.records / "extra" / "word.txt").write_text("Dear Dr. Castellan, please send the records. " * 100)
    data = json.loads((ctx.records / "manifest.json").read_text())
    for f in data["files"]:
        f.setdefault("file_id", "id-" + f["file"])
    data["files"].append(
        {"file": "Request_letter.docx", "file_id": "w-1", "page_count": 0, "text": "extra/word.txt", "pages": []}
    )
    data["duplicates"] = [
        {"file": "Imaging copy (from email).pdf", "file_id": "e-9#1", "duplicate_of": "id-Saguaro_Valley_Imaging.pdf"}
    ]
    (ctx.records / "manifest.json").write_text(json.dumps(data))


def add_not_read(ctx: "Ctx", *items: dict[str, Any]) -> None:
    """The case's manifest, copied in the test's own folder, with files the driver could not open."""
    data = json.loads((ctx.records / "manifest.json").read_text())
    data["not_read"] = list(items)
    (ctx.records / "manifest.json").write_text(json.dumps(data))


_SERVICE = re.compile(r"(?i)(date of service|date):\s*(\d{1,2}/\d{1,2}/\d{4})")
_OTHER = {
    "dob": "birth",
    "date of injury": "injury",
    "next appointment": "next_appointment",
    "statement date": "statement",
}
_LINE = re.compile(r"(\d{1,2}/\d{1,2}/\d{4})\s+\d{5}\s+.*?(\$\d[\d,]*\.\d{2})")


def image_reader(text: str, numbers_too: bool) -> dict[str, Any]:
    """A correct image reader: the dates of service and the charges one page picture shows, labelled, and
    every other date and amount with its kind (and its numbers when asked)."""
    others = []
    for label, kind in _OTHER.items():
        others += [
            {"date": d, "kind": kind} for d in re.findall(rf"(?i){label}:\s*(\d{{1,2}}/\d{{1,2}}/\d{{4}})", text)
        ]
    seen: dict[str, Any] = {
        "service_dates": [{"date": m.group(2), "label": m.group(1)} for m in _SERVICE.finditer(text)],
        "other_dates": others,
        "charges": [{"amount": m.group(2), "date": m.group(1)} for m in _LINE.finditer(text)],
        "other_amounts": [
            {"amount": a, "kind": k.lower()}
            for k, a in re.findall(r"(?i)(payment|adjustment|balance)\D*?(\$\d[\d,]*\.\d{2})", text)
        ],
    }
    if numbers_too:
        seen["numbers"] = [n.rstrip(",") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)]
    return seen


def images_reader(kept: dict[str, bytes]) -> dict[str, Any]:
    """The stand-in for one batched image-read run: each listed page's picture read on its own."""
    listed = json.loads(kept["pages.json"])
    return {
        "pages": [
            {"file": p["file"], "page": p["page"], **image_reader(kept[p["image"]].decode(), p["numbers_too"])}
            for p in listed
        ]
    }


# -- the stand-in runner's Ctx -----------------------------------------------------------------------------


class Ctx:
    def __init__(self, tmp: Path, case: str = "new", **over: Any) -> None:
        self.tmp, self.case = tmp, case
        self.records = tmp / "records_folder"
        self.records.mkdir()
        (self.records / "manifest.json").write_text(json.dumps(manifest(case)))
        (self.records / "records").symlink_to(FIXTURE / "records")
        self.inputs_all: dict[str, Any] = {
            "matter": "FX-0412",
            "ask": "Please prepare a medical chronology.",
            "client_name": KEY["client"]["name"],
            "client_birth_date": KEY["client"]["birth_date"],
            "pages_left": 1000,
            "treatment_gap_days": 45,
            "incident_date": "2025-03-01",
            **({"revise": True} if case == "update" else {}),
        }
        self.inputs_all.update(over.pop("inputs", {}))
        self.inputs_all = {k: v for k, v in self.inputs_all.items() if v is not None}
        self.read_answer = over.pop("reader", reader(case))
        self.image_answer: Callable[[dict[str, bytes]], Any] = over.pop("images", images_reader)
        self.sort_answer: Callable[[dict[str, Any]], Any] = over.pop("sorter", sorter())
        self.answers: dict[str, str] = over.pop("answers", {})
        self.pause_after: int | None = over.pop("pause_after", None)
        self.raises: dict[str, Exception] = over.pop("raises", {})
        self.base: bytes = over.pop("base", SHORT_FORM_BASE)
        #: What a person said clearing the step's hold (the frame's ``clearance``), or None.
        self.cleared: str | None = over.pop("clearance", None)
        self.briefs: dict[str, str] = {}
        self.blobs: dict[str, bytes] = {}
        self.calls: list[tuple[str, int | None]] = []
        self.reads: list[tuple[str, dict[str, Any]]] = []
        self.effects: list[dict[str, Any]] = []
        self.results: dict[str, Any] = {}
        self.saved_value: Any = None
        self.step = ""
        self.allowed_inputs: tuple[str, ...] = ()
        self.allowed_after: tuple[str, ...] = ()
        self.given: dict[str, dict[str, bytes]] = {}
        self.scratch_dir = tmp / "scratch"
        self.scratch_dir.mkdir()
        (tmp / "delivered").mkdir()
        (tmp / "covered.json").write_text(json.dumps({"covered": KEY["update"]["covered_files"]}))

    # reads and kept files
    def inputs(self) -> dict[str, Any]:
        return {k: v for k, v in self.inputs_all.items() if k in self.allowed_inputs}

    def read(self, target: str, query: dict[str, Any]) -> Any:
        self.reads.append((target, query))
        if target == "library":
            return {"base": 1, "examples": 1}
        if target == "examples":
            folder = self.tmp / "examples"
            folder.mkdir(exist_ok=True)
            return {"path": str(folder)}
        if target == "firm_base":
            folder = self.tmp / "firm_base"
            folder.mkdir(exist_ok=True)
            (folder / "Chronology base.docx").write_bytes(self.base)
            return {"path": str(folder)}
        if target == "records":
            return {"path": str(self.records)}
        if target == "covered":
            return {"path": str(self.tmp / "covered.json")}
        if target == "delivered":
            return {"path": str(self.tmp / "delivered")}
        if target == "page_image":
            # The page's picture as the fixture shows it: its .image.txt where it has one, else its text.
            stem = Path(query["file"]).stem
            folder = FIXTURE / "records" / stem
            seen = folder / f"page-{query['page']:02d}.image.txt"
            return {"path": str(seen if seen.is_file() else folder / f"page-{query['page']:02d}.txt")}
        if target == "cut_pages":
            out = self.tmp / f"cut-{len(self.reads)}.pdf"
            count = sum(len(p["pages"]) for p in query.get("pieces") or [query])  # one file's pages, or several
            out.write_bytes(b"%PDF " + json.dumps(query, sort_keys=True).encode() + b"x" * 50 * count)
            return {"path": str(out)}
        raise KeyError(target)

    def keep(self, name: str, data: bytes) -> dict[str, Any]:
        sha = hashlib.sha256(data).hexdigest()
        self.blobs[sha] = data
        return {"name": name, "sha256": sha, "size": len(data)}

    def kept(self, ref: dict[str, Any]) -> bytes:
        return self.blobs[ref["sha256"]]

    def scratch(self) -> str:
        return str(self.scratch_dir)

    def keep_file(self, name: str, file: str) -> dict[str, Any]:
        return self.keep(name, (self.scratch_dir / file).read_bytes())

    # the paid runs
    def work(
        self, call_key: str, brief: str, *, reads: list[Any], timeout_s: int, max_cost_micros: int | None = None
    ) -> dict[str, Any]:
        self.calls.append((call_key, max_cost_micros))
        self.briefs[call_key] = brief
        if call_key in self.raises:
            raise self.raises[call_key]
        kept = {r["name"]: self.blobs[r["sha256"]] for r in reads if "sha256" in r}
        self.given[call_key] = kept
        made = self._made(call_key, kept)
        files = [self.keep(n, d if isinstance(d, bytes) else json.dumps(d).encode()) for n, d in made.items()]
        return {"ok": True, "files": files, "usage_micros": 1000}

    def _made(self, call_key: str, kept: dict[str, bytes]) -> dict[str, Any]:
        if call_key.startswith("records:"):
            return {"read.json": self.read_answer(json.loads(kept["batch.json"]))}
        if (visit := visit_answer(call_key, kept)) is not None:
            return visit
        if call_key.startswith("sort:"):
            return {"sort.json": self.sort_answer(json.loads(kept["files.json"]))}
        if call_key.startswith("images:"):
            return {"seen.json": self.image_answer(kept)}
        raise KeyError(call_key)

    # the rest of Ctx
    def answer(self, code: str) -> str | None:
        return self.answers.get(code)

    def result_of(self, step_id: str) -> Any:
        assert step_id in self.allowed_after, f"{self.step} reads {step_id} without it in after"
        return copy.deepcopy(self.results[step_id])

    def save(self, value: Any) -> None:
        self.saved_value = json.loads(json.dumps(value))

    def clearance(self) -> str | None:
        return self.cleared

    def saved(self) -> Any:
        return self.saved_value

    def effect(self, key: str, target: str, payload: dict[str, Any]) -> None:
        self.effects.append({"key": key, "target": target, **payload})

    def should_pause(self) -> bool:
        reads = sum(1 for k, _ in self.calls if k.startswith("records:"))
        return self.pause_after is not None and self.step == "read" and reads >= self.pause_after

    def now(self) -> float:
        return 1796601600.0  # 2026-12-07, the day this was built


def run(ctx: Ctx, until: str | None = None) -> tuple[str, Any]:
    """The kind's steps in order; the last step's id and outcome (stops at the first that is not Done).

    A step that already has a result is not run again, as the runner keeps a saved result.
    """
    decl = declaration.load(KIND / "kind.toml")
    plugin = load_plugin(KIND / "plugin.py", f"_chron_{id(ctx)}")
    outcome: Any = None
    for step_id in decl.order:
        if step_id in ctx.results:
            continue
        step = decl.step(step_id)
        ctx.step, ctx.allowed_inputs, ctx.allowed_after = step_id, step.reads, step.after
        outcome = plugin.run_step(step_id, ctx)
        if not isinstance(outcome, Done):
            return step_id, outcome
        ctx.results[step_id] = json.loads(json.dumps(outcome.result))  # the runner's results are JSON
        if step_id == until:
            break
    return step_id, outcome


def short_form_docx(rows: list[list[str]], exhibits: list[list[str]] | None = None) -> bytes:
    """A delivered chronology in the short form whose Medical Summary holds ``rows`` (each [date, provider,
    summary, source]): the left cell the date and provider, the right the summary then the source."""
    summary = [[f"{r[0]}\n{r[1]}", f"{r[2]}\n{r[3]}"] for r in rows]
    return paper.docx([
        ("title", "Medical Chronology"),
        ("heading", "Records Reviewed and Limitations"), ("line", "Earlier records."),
        ("heading", "1. Treatment Timeline"),
        ("heading", "2. Past Treatment History"), ("table", [SUMMARY_HEADS, ["x", "x", "x", "x"]]),
        ("heading", "3. Diagnostic Highlights"), ("table", [DIAGNOSTIC_HEADS, ["x", "x", "x", "x"]]),
        ("heading", "4. Medical Summary"), ("table", summary),
        ("heading", "5. Exhibit List"), ("table", [EXHIBIT_HEADS, *(exhibits or [["3", "Palo_Verde_PT_Records"]])]),
    ])  # fmt: skip


def exhibit_pages_of(text: str) -> str:
    """Every exhibit page a cell cites, once each, as one citation per exhibit ("(Exhibit 1 - p. 1-2)")."""
    from packs.law_ca.chronology.facts.numbers import EX_CITE, cite_text, expand

    return cite_text({(int(m[1]), p) for m in EX_CITE.finditer(text) for p in expand(m[2] or "")})


def docx_rows(data: bytes) -> list[list[str]]:
    """A filed chronology's Medical Summary rows as [date, provider, summary, last line]: a delivered row made by
    ``short_form_docx`` reads back exactly as it went in."""
    from packs.law_ca.chronology import compose_check as CC

    out = []
    for left, right in CC.summary_rows(data):
        date, _, provider = left.partition("\n")
        lines = right.split("\n")
        if "(Exhibit " in right:  # a visit this job composed: its whole right cell, and the exhibit pages it cites
            out.append([date, provider, right, exhibit_pages_of(right)])
        else:
            out.append([date, provider, "\n".join(lines[:-1]) if len(lines) > 1 else right, lines[-1]])
    return out


def filed(ctx: Ctx, name: str) -> bytes:
    ref = next(e for e in ctx.effects if e["name"] == name)
    return ctx.blobs[ref["sha256"]]


def load_words() -> dict[str, str]:
    from packs.law_ca.chronology import common

    return common.words(KIND)


def text_of(data: bytes) -> str:
    """A Word file's visible words."""
    import io
    import zipfile

    from packs.law_ca.chronology import table

    return table.text_of(zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode())
