"""A made-up three-visit matter for the visit-facts method, and stand-in agents that answer it correctly.

The records: an emergency department note of 03/04/2025 over two text pages, a physical therapy page that
prints two sessions (04/02/2025 and 04/09/2025), and a page with no text layer that continues the second
session. Every name, date and value is invented. The stand-ins answer as a correct transcriber, labeller,
fact reader, form maker and writer would; a test changes one answer to show what code does with it. The
other steps' agents (sort, records, image reads) are chron_support's.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import values
from packs.law_ca.tests import chron_support as cs

CLIENT = {"name": "Robin Example", "birth_date": "1979-05-21"}
ED, PT = "Northgate_ED_Record.pdf", "Desert_Bloom_PT_Notes.pdf"
NORTHGATE, DESERT = "NORTHGATE MEDICAL CENTER", "DESERT BLOOM PHYSICAL THERAPY"
BANNER = "Patient: Robin Example   DOB: 05/21/1979"
TEXTS = {
    (ED, 1): f"{NORTHGATE}\nEmergency Department Record\n{BANNER}\nDate of Service: 03/04/2025\n"
    "Chief complaint: neck pain after a rear-end collision.\nBP 142/90. Pulse 88.",
    (ED, 2): f"{NORTHGATE}\nEmergency Department Record (continued)\n{BANNER}\n"
    "Assessment: cervical strain.\nPlan: ibuprofen 600 mg, follow up in two weeks.",
    (PT, 1): f"{DESERT}\nDaily Treatment Notes\n{BANNER}\nVisit 5, Date: 04/02/2025\n"
    "Therapeutic exercise 25 minutes. Neck pain 6 of 10.\nVisit 6, Date: 04/09/2025\n"
    "Manual therapy 15 minutes. Neck pain 4 of 10.",
}
#: The page with no text layer: what its picture shows (the transcriber's answer and the image reader's page).
PICTURE = (PT, 2)
PICTURE_TEXT = f"Daily Treatment Notes (continued)\n{BANNER}\nHome exercise program reviewed.\nCervical range of motion improved by 10 degrees."
FORM = {"columns": ["Date", "Provider", "Summary", "Source"], "date_column": 0, "provider_column": 1,
        "summary_column": 2, "source_column": 3,
        "headings": ["Chief Complaint & History", "Findings", "Diagnoses", "Treatment Given", "Recommendations"],
        "incident": "the Subject Incident"}  # fmt: skip
#: The facts each page states, as a correct reader returns them.
FACTS: dict[tuple[str, int], list[dict[str, Any]]] = {
    (ED, 1): [{"cat": "complaint", "fact": "neck pain after a rear-end collision"},
              {"cat": "vital", "fact": "BP 142/90", "value": "142/90"}, {"cat": "vital", "fact": "pulse 88", "value": "88"}],
    (ED, 2): [{"cat": "impression", "fact": "cervical strain"},
              {"cat": "medication", "fact": "ibuprofen 600 mg", "value": "600 mg"},
              {"cat": "plan", "fact": "follow up in two weeks"}],
    (PT, 1): [],  # by session: SESSION_FACTS
    PICTURE: [{"cat": "treatment", "fact": "home exercise program reviewed"},
              {"cat": "exam", "fact": "cervical range of motion improved by 10 degrees", "value": "10 degrees"}],
}  # fmt: skip
SESSION_FACTS = {
    "Visit 5": [{"cat": "treatment", "fact": "therapeutic exercise 25 minutes", "value": "25 minutes"},
                {"cat": "complaint", "fact": "neck pain 6 of 10", "value": "6 of 10"}],
    "Visit 6": [{"cat": "treatment", "fact": "manual therapy 15 minutes", "value": "15 minutes"},
                {"cat": "complaint", "fact": "neck pain 4 of 10", "value": "4 of 10"}],
}  # fmt: skip
CAT_HEADING = {"complaint": "Chief Complaint & History", "history": "Chief Complaint & History", "vital": "Findings",
               "exam": "Findings", "result": "Findings", "impression": "Diagnoses", "treatment": "Treatment Given",
               "medication": "Treatment Given", "plan": "Recommendations"}  # fmt: skip


def lay_out(folder: Path) -> None:
    """The records folder as the seat's driver lays it out: manifest.json beside the page texts."""
    files: dict[str, list[dict[str, Any]]] = {}
    for (name, n), text in TEXTS.items():
        (folder / f"{Path(name).stem}-{n}.txt").write_text(text)
        files.setdefault(name, []).append({"page": n, "has_text_layer": True, "text": f"{Path(name).stem}-{n}.txt"})
    (folder / "picture.txt").write_text(PICTURE_TEXT)
    files[PT].append({"page": 2, "has_text_layer": False, "text": None, "image": "picture.txt"})
    manifest = {"files": [{"file": f, "page_count": len(ps), "pages": ps} for f, ps in files.items()]}
    (folder / "manifest.json").write_text(json.dumps(manifest))


def page_text(file: str, page: int) -> str:
    return PICTURE_TEXT if (file, page) == PICTURE else TEXTS[(file, page)]


def read_answer(batch: dict[str, Any]) -> dict[str, Any]:
    """The records run's stand-in: every page names the client; no billed line."""
    listed = [{"file": p["file"], "page": p["page"], "patient": CLIENT["name"], "birth_date": "05/21/1979"}
              for p in batch["pages"]]  # fmt: skip
    return {"pages": listed, "entries": [], "merges": [], "billing": []}


def labels_answer(pages_txt: str) -> dict[str, Any]:
    """A correct labeller: each page's service dates and facility, read off the page."""
    rows = []
    for m in re.finditer(r"(?ms)^\[p\.(\d+)\]\n(.*?)(?=^\[p\.\d+\]|\Z)", pages_txt):
        text = m.group(2)
        dates = [{"d": d, "r": "service"} for d in re.findall(r"Date(?: of Service)?: (\d\d/\d\d/\d{4})", text)]
        fac = next((f for f in (NORTHGATE, DESERT) if f in text), "")
        rows.append({"page": int(m.group(1)), "dates": dates, "facility": fac, "starts": "continued" not in text})
    return {"pages": rows}


def _session_of(text: str) -> str | None:
    return next((s for s in SESSION_FACTS if s in text), None)


def facts_answer(pages_txt: str) -> dict[str, Any]:
    """A correct fact reader: the facts of every page the chunk shows (a two-session page by its lines)."""
    rows: list[dict[str, Any]] = []
    for fm in re.finditer(r"(?ms)^=== FILE: (.+?) \(fileId [^)]*\) ===\n(.*?)(?=^=== FILE:|\Z)", pages_txt):
        name = fm.group(1)
        for pm in re.finditer(r"(?ms)^\[p\.(\d+)\]\n(.*?)(?=^\[p\.\d+\]|\Z)", fm.group(2)):
            n, text = int(pm.group(1)), pm.group(2)
            found = FACTS.get((name, n), [])
            if (name, n) == (PT, 1):
                found = SESSION_FACTS.get(_session_of(text) or "", [])
            rows += [{"neg": False, "concept": "", "site": "", "side": "", "status": "present", "value": "",
                      "when": "", **f, "file": name, "p": n} for f in found]  # fmt: skip
    return {"rows": rows, "codes": [], "billing": [], "conflicts": [], "left_out": []}


def write_answer(request: dict[str, Any]) -> dict[str, Any]:
    """A correct writer: each row's fact as its own sentence under its category's heading."""
    paras: dict[str, dict[str, Any]] = {}
    for r in request["rows"]:
        h = CAT_HEADING[r["cat"]]
        p = paras.setdefault(h, {"heading": h, "text": "", "rows": []})
        p["text"] = (p["text"] + " " + r["fact"][0].upper() + r["fact"][1:] + ".").strip()
        p["rows"].append(r["id"])
    order = list(dict.fromkeys(CAT_HEADING.values()))
    return {"paragraphs": sorted(paras.values(), key=lambda p: order.index(p["heading"]))}


class Ctx(cs.Ctx):
    """chron_support's stand-in runner over the made-up three-visit matter, with the visit-facts agents."""

    def __init__(self, tmp: Path, **over: Any) -> None:
        inputs = {"matter": "FX-0907", "client_name": CLIENT["name"], "client_birth_date": CLIENT["birth_date"]}
        super().__init__(tmp, inputs={**inputs, **over.pop("inputs", {})}, reader=read_answer, **over)
        (self.records / "records").unlink()
        lay_out(self.records)
        self.over: dict[str, Any] = {}
        self.given: dict[str, dict[str, bytes]] = {}

    def blobs_text(self, call_key: str, name: str = "pages.txt") -> str:
        """What one run was given under ``name``."""
        return self.given[call_key][name].decode()

    def work(self, call_key: str, brief: str, *, reads: list[Any], **kw: Any) -> dict[str, Any]:
        self.given[call_key] = {r["name"]: self.blobs[r["sha256"]] for r in reads if "sha256" in r}
        return super().work(call_key, brief, reads=reads, **kw)

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "page_image":
            self.reads.append((target, query))
            path = self.tmp / f"image-{Path(query['file']).stem}-{query['page']}.txt"
            path.write_text(page_text(query["file"], query["page"]))
            return {"path": str(path)}
        if target in ("examples", "rules"):
            self.reads.append((target, query))
            return {"path": str(self.tmp)}
        return super().read(target, query)

    def _made(self, call_key: str, kept: dict[str, bytes]) -> dict[str, Any]:
        for prefix, answer in self.over.items():
            if call_key.startswith(prefix):
                return answer(kept) if callable(answer) else answer
        if call_key.startswith("transcribe:"):
            listed = json.loads(kept["pages.json"])
            got = [{"file": p["file"], "page": p["page"], "handwriting": "no", "text": kept[p["image"]].decode()}
                   for p in listed]  # fmt: skip
            return {"transcripts.json": {"pages": got}}
        if call_key.startswith("labels:"):
            return {"labels.json": labels_answer(kept["pages.txt"].decode())}
        if call_key.startswith(("facts:", "gap:")):
            if call_key.startswith("gap:"):
                return {"rows.json": {"rows": []}}
            return {"rows.json": facts_answer(kept["pages.txt"].decode())}
        if call_key.startswith("form"):
            return {"form.json": FORM, "chronology.docx": cs.paper.docx([("table", [FORM["columns"], ["x"] * 4])])}
        if call_key.startswith("write:"):
            return {"write.json": write_answer(json.loads(kept["request.json"]))}
        if call_key.startswith("prose:"):
            return {"map.md": PROSE_ED.encode()}
        if call_key.startswith("revise:"):
            return {"additions.json": {"additions": []}}  # a reviser that finds nothing the entry lacks
        if call_key.startswith("repair:"):
            return {"repair.json": {"replace": [], "add": [], "drop": []}}
        if call_key.startswith("measure:"):
            return {"measure.json": cs.measure_answer(kept, facts_answer)}
        return super()._made(call_key, kept)


def measure_passes(ctx: Ctx) -> None:
    """The bar's readers find nothing wrong: for a test whose stand-in states something no page of the made-up
    matter prints (an invented addition), and whose subject is not the measure (test_chronology_measure.py)."""
    ctx.over["measure:"] = lambda kept: {"measure.json": _all_supported(cs.measure_answer(kept, facts_answer), kept)}


def _all_supported(answer: dict[str, Any], kept: dict[str, bytes]) -> dict[str, Any]:
    """The answer with every sentence supported by the chunk's first page."""
    first = re.search(r"(?m)^=== FILE: (.+?) \(fileId [^)]*\) ===\n\[p\.(\d+)\]", kept["pages.txt"].decode())
    if first is None:
        return answer
    labels = re.findall(r"(?m)^S(\d+): ", kept["entry.txt"].decode())
    return {**answer, "supported": [{"s": int(n), "file": first.group(1), "p": int(first.group(2))} for n in labels]}


def no_rows_for_the_ed(monkeypatch: Any) -> None:
    """The ED visit's pages give no fact row (so its entry goes to the prose writer)."""
    monkeypatch.setattr(sys.modules[__name__], "FACTS", {**FACTS, (ED, 1): [], (ED, 2): []})


PROSE_ED = (
    "## ENTRIES\n03/04/2025\nSomeone Else | Chief Complaint & History\n\n"
    "Neck pain after a rear-end collision. (FILE: Northgate_ED_Record.pdf, p. 1)\n\n"
    "## INDEX\n2025-03-04 | NORTHGATE MEDICAL CENTER | -- | Northgate_ED_Record.pdf\n\n## BILLING-DATES\nnone\n\n"
    "## CONFLICTS / REFERENCED-BUT-ABSENT\nnone\n\n## FILES-SEEN\n=== FILE: Northgate_ED_Record.pdf: entries: 1\n"
)


def rows_filed(ctx: Ctx) -> list[list[str]]:
    """The filed chronology's Medical Summary rows as [date, provider, the visit's whole right cell, the
    exhibit pages it cites]."""
    from packs.law_ca.chronology import compose_check as CC

    data = cs.filed(ctx, f"Medical Chronology - {CLIENT['name']}.docx")
    return [[*left.split("\n", 1), right, cs.exhibit_pages_of(right)]
            for left, right in CC.summary_rows(data)]  # fmt: skip


__all__ = ["CLIENT", "Ctx", "FORM", "PICTURE", "measure_passes", "rows_filed", "values"]
