"""CHECK, the third of the job runner's four steps: code's checks on a worker's result before anything is held.

Called first thing in handover_from_worker ``stage_result``, the only way a ``staged/`` folder is made, so a
staged result proves this check passed. It writes ``<home>/check.json`` every time:
``{"ok", "repeat", "sha256": [the sorted sha256 of every file checked, the bytes that are held], "findings":
[{"code", "fixable", "file"?, "part"?, "paragraph"?, "claim"?, "bill"?, "row"?, "page"?}], "notes": [...],
"skipped"?: [...]}``, every key but ``skipped`` always written. Codes, names, parts and paragraph numbers only,
never matter text. A finding refuses; a note (a name or number no matter source gives, or one only in the firm's
examples) is for the agent to judge and never refuses. ``fixable: false`` marks what the worker cannot fix
(``not_prepared`` reruns prepare; ``check_unavailable``, ``no_library_example``, ``transcript_unread`` and
``check_crashed`` are SMD's). ``repeat``: every finding's code and paragraph were in the last failed check, so the
agent ends the row rather than send it back again; except that a repeat whose findings are all ``format_differs``
passes, those findings kept as notes for the agent to judge (a good document costs one more worker pass at most).

CODE NAMES WHAT IS FILED. A new document's name and folder are code's (jobs/drafting/folder.py, the title from
the firm's own example where there is one); a revision's file id and ``base_sha256`` are code's, read from the
row's delivered files and the matter's live Word files in prepared/index.json (their ``file_id``), never the
worker's. A revision may replace only a file the row delivered or the request names, and only from the live copy.

Each check is an existing one, never a copy:

* every file: a .docx, through the shared check before filing (records_contract.filing_check ``check``, the
  hand-over's parts from packs.general.handover.flow ``checks_for``) on the filing scrub's bytes, which are the
  bytes held; Word markup and our ids in the words (documents/code_checks); a .docx that is no Word file.
* every claim (``claims: [{"text", "file", "page", "quote"}]``), bill and chronology row: its file and page are
  in index.json and not walled, its quote is on that page (records_contract.order ``on_page``), its value is in
  its quote (documents/cited ``holds``; a bill's amount in cents). Each claim's value is in the document. A file
  filed as new with nothing cited is ``no_claims``.
* the document itself and the answer, part by part (result_sweep.py): a revision only on its changed paragraphs,
  and a base paragraph it drops that the request does not name is the note ``base_text_removed`` (a reworded
  paragraph reads as dropped, so it is the agent's to judge).
* a revision whose words are the base's (format only): packs.general.handover.conform ``prove_conform``.
* no run of words from a walled file in any lane (demand/checks ``walled_findings``, index.json ``walled``).
* demand: the bills checked like claims, none twice; code's total in the letter and every amount the letter states
  one of theirs or a quoted one (``amount_findings``); the claim number, insurer and date of loss equal
  prepared/record.json's.
* chronology: the worker's ``rows`` (``[{"date", "provider", "facts", "file", "page", "quote"}]``), each checked
  on its own page, written into the table by the chronology's own writer (update.py ``render_new``, or ``insert``
  onto a revised chronology's rows), so the filed rows are the checked rows.
* the worker's transcript: a page read as a picture is ``image_read``; on a four-step row (handover_route.py) a
  transcript that cannot be read is ``transcript_unread``.

A row with no prepared/READY (one still on the walled route) runs the file checks only; check.json says so.

    python -m workrunner_adapters.result_check replay <dir> [--lane L] [--class C]

runs the check at $0 over ``<dir>/documents/*`` with ``<dir>/prepared`` and ``<dir>/inputs`` (the whole matter's
pages as sources, since a past document has no claims) and prints counts only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from records_contract import filing_check
from records_contract.order import on_page

from packs.general.handover import conform, flow
from packs.law_ca import wordxml
from packs.law_ca.chronology import cites as chron_cites
from packs.law_ca.chronology import table as chron_table
from packs.law_ca.chronology import update as chron_update
from packs.law_ca.chronology import values
from packs.law_ca.demand import checks as demand_checks
from packs.law_ca.documents import cited, code_checks
from workrunner_adapters import handover_route
from workrunner_adapters import result_sweep as rs
from workrunner_adapters.result_transcript import image_findings
from workrunner_adapters.seat_home import write_whole

CHECK_JSON, PREPARED, READY, CHECKED = "check.json", "prepared", "READY", "checked"
DEMAND_LANE, CHRONOLOGY_LANE = "demand", "medchron"
UNFIXABLE = frozenset({"not_prepared", "check_unavailable", "no_library_example", "transcript_unread", "check_crashed"})
FORMS = frozenset({"new_document", "revision", "answer"})
FORMAT_DIFFERS = "format_differs"
#: The pack's kind (packs/law_ca/kinds/<kind>, the format check) for a drafting class the row names
#: (jobs/drafting/firm.py ``CLASSES``) where the two names differ; every other class is its own kind.
PACK_KIND = {"discovery_response": "discovery_responses", "memo": "legal_memo"}
#: Only where the firm's library example gives none: the chronology's header and each lane's document title.
CHRON_COLUMNS = ["Date", "Provider", "Summary", "Source"]
LANE_TITLES = {DEMAND_LANE: "Demand Letter", CHRONOLOGY_LANE: "Medical Chronology"}
_HEAD = re.compile(r"^=== (?P<name>.*) \| page (?P<page>\d+) ===[ \t]*$", re.M)
_KEYS = ("code", "class", "file", "part", "paragraph", "claim", "bill", "row", "answer", "page")
_RECORD = {
    "claim_number": re.compile(r"(?i)claim\s*(?:no\.?|number|#)\s*:?\s*([A-Z0-9-]*\d[A-Z0-9-]*)"),
    "insurer": re.compile(r"(?i)(?:insurer|carrier|insurance company)\s*:\s*([^\n]+)"),
    "date_of_loss": re.compile(r"(?i)date\s+of\s+(?:loss|incident|accident)\s*:?\s*([^\n]+)"),
}


@dataclass
class Checked:
    """The check's answer: whether it passed, its findings and notes, and the files to hold."""

    ok: bool
    findings: list[dict[str, Any]]
    files: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    repeat: bool = False
    notes: list[dict[str, Any]] = field(default_factory=list)


def _flat(text: str) -> str:
    return " ".join(str(text or "").split()).lower()


def shown(name: str) -> str:
    return Path(str(name)).name


# -- prepared/ ---------------------------------------------------------------------------------------------


class Prepared:
    """prepared/index.json and its text files: each matter file's pages by number, and its live Word files."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        index = json.loads((folder / "index.json").read_text(encoding="utf-8"))
        files = index.get("files") if isinstance(index, dict) else None
        self.files = {str(f["name"]): f for f in files or [] if isinstance(f, dict) and isinstance(f.get("name"), str)}
        self.timezone = str(index.get("timezone") or "") if isinstance(index, dict) else ""
        self._pages: dict[str, list[str]] = {}

    def walled(self, name: str) -> bool:
        return bool((self.files.get(name) or {}).get("walled"))

    def has_page(self, name: str, page: Any) -> bool:
        entry = self.files.get(name)
        if entry is None or type(page) is not int:
            return False
        count = entry.get("pages")
        return 1 <= page <= count if type(count) is int else page in (entry.get("read") or [])

    def pages(self, name: str) -> list[str]:
        """The file's page texts, index n-1 for page n; "" for a page its text file does not hold."""
        if name not in self._pages:
            self._pages[name] = _split(self._read(str((self.files.get(name) or {}).get("text") or "")), name)
        return self._pages[name]

    def text(self, name: str) -> str:
        return "\n".join(self.pages(name))

    def kept_text(self) -> list[str]:
        return [self.text(n) for n in self.files if not self.walled(n)]

    def _read(self, rel: str) -> str:
        path = (self.folder / rel).resolve()
        if not rel or not path.is_relative_to(self.folder.resolve()) or not path.is_file():
            return ""
        try:
            return path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return ""

    def word_files(self) -> list[dict[str, Any]]:
        return [f for f in self.files.values() if f.get("kind") == "docx" or str(f["name"]).lower().endswith(".docx")]

    def word_bytes(self, entry: dict[str, Any]) -> bytes | None:
        """A live Word file's bytes as prepare laid them out, only at the sha index.json gives."""
        rel = str(entry.get("path") or f"word/{Path(str(entry['name'])).name}")
        path = (self.folder / rel).resolve()
        if not path.is_relative_to(self.folder.resolve()) or not path.is_file():
            return None
        data = path.read_bytes()
        return data if hashlib.sha256(data).hexdigest() == entry.get("sha256") else None


def _split(text: str, name: str) -> list[str]:
    heads = [m for m in _HEAD.finditer(text) if m.group("name").strip() == name]
    by_page: dict[int, str] = {}
    for i, m in enumerate(heads):
        by_page[int(m.group("page"))] = text[m.end() : heads[i + 1].start() if i + 1 < len(heads) else len(text)]
    return [by_page.get(n, "") for n in range(1, max(by_page, default=0) + 1)]


def prepared(home: Path) -> Prepared | None:
    """The row's prepared matter, only when READY was written last; None otherwise (or when unreadable)."""
    folder = home / PREPARED
    if not (folder / READY).is_file():
        return None
    try:
        return Prepared(folder)
    except (OSError, ValueError):
        return None


# -- what is cited: claims, bills, rows ------------------------------------------------------------------


def _cite_codes(item: Any, prep: Prepared, value: str) -> list[str]:
    """A cited item's findings: its file and page in the index and not walled, its quote on the page, ``value``
    in the quote (an amount compared in cents, $ optional)."""
    if not isinstance(item, dict) or not all(isinstance(item.get(k), str) for k in ("file", "quote", value)):
        return ["malformed"]
    if not prep.has_page(item["file"], item.get("page")):
        return ["cite_not_in_index"]
    if prep.walled(item["file"]):
        return ["cite_walled"]
    out = [] if on_page(prep.pages(item["file"]), item["page"], item["quote"]) else ["quote_not_on_page"]
    if value == "amount":
        held = rs.cents(item[value] if "$" in item[value] else "$" + item[value])
        holds = len(held) == 1 and held <= rs.cents(item["quote"])
    else:
        holds = cited.holds(str(item[value]), item["quote"])
    return out if holds else [*out, "value_not_in_quote"]


def cite_findings(items: Any, prep: Prepared, kind: str, value: str) -> tuple[list[dict[str, Any]], list[Any]]:
    """(the findings on a list of cited items, the items that passed); ``kind`` names the index key."""
    if not isinstance(items, list):
        return [{"code": f"{kind}s_malformed"}], []
    out, good, seen = [], [], set()
    for i, c in enumerate(items):
        codes = [f"{kind}_malformed" if x == "malformed" else x for x in _cite_codes(c, prep, value)]
        if not codes and kind == "bill":
            key = (c["file"], c["page"], tuple(sorted(rs.cents("$" + c["amount"].lstrip("$")))))
            codes = ["bill_duplicate"] if key in seen else []
            seen.add(key)
        where = {k: c[k] for k in ("file", "page") if isinstance(c, dict) and c.get(k) is not None}
        out += [{"code": code, kind: i, **where} for code in codes]
        if not codes:
            good.append(c)
    return out, good


# -- the files, named and resolved by code ---------------------------------------------------------------


@dataclass
class File:
    """One file to file: its bytes, the name and folder code gives it, and for a new version the file it replaces."""

    src: str
    data: bytes
    name: str
    folder: str = ""
    file_id: str = ""
    base_sha256: str = ""
    base: bytes | None = None

    def doc(self, matter: str) -> filing_check.Document:
        return filing_check.Document(self.name, self.data, matter, revises=self.file_id)


def _folder_module() -> Any:
    """jobs/drafting/folder.py, the one home of a delivery's folder and each class's title, read from this checkout
    by its path: it imports nothing, and the jobs runner is never put on the path here (an overlay test that puts
    it there hides Hermes' own ``tools``)."""
    import importlib.util

    path = Path(__file__).resolve().parents[1] / "runners" / "jobs" / "jobs" / "drafting" / "folder.py"
    spec = importlib.util.spec_from_file_location("_drafting_folder", path)
    if spec is None or spec.loader is None:
        raise ImportError(str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _examples(home: Path) -> list[Path]:
    folder = home / "inputs" / "examples"
    return sorted(p for p in folder.iterdir() if p.suffix.lower() == ".docx") if folder.is_dir() else []


def _title(row: dict[str, Any], home: Path) -> str:
    """The document's title: the firm's example's own name with its dates and numbers taken off, else code's."""
    for p in _examples(home):
        title = re.sub(r"[\d()._-]+", " ", re.sub(r"\b\d{1,2}[-./]\d{1,2}[-./]\d{2,4}\b", " ", p.stem))
        title = " ".join(title.split())
        if len(title) >= 4:
            return title
    lane = str((row.get("envelope") or {}).get("lane") or "")
    return LANE_TITLES.get(lane) or _folder_module().TITLES.get(str(row.get("document_class") or ""), "Document")


def _columns(home: Path) -> list[str]:
    """The chronology's header: the first table row of the firm's example that has a Date column."""
    for p in [*_examples(home), *sorted((home / "inputs" / "base").glob("*.docx"))]:
        try:
            xml = chron_table.read_xml(p.read_bytes())
        except Exception:  # noqa: BLE001 - an example code cannot read gives no header
            continue
        for t in wordxml.spans(xml, "w:tbl"):
            for r in wordxml.spans(xml, "w:tr", t.start + 1, t.end)[:3]:
                cells = [" ".join(c.split()) for c in chron_table.cells_of(xml[r.start : r.end])]
                if any(c.lower() == "date" for c in cells):
                    return cells
    return list(CHRON_COLUMNS)


def _live(row: dict[str, Any], prep: Prepared | None) -> list[dict[str, Any]]:
    """The files a new version may name: the row's delivered files and the matter's live Word files."""
    out = [{"file_id": str(d["file_id"]), "name": shown(str(d.get("name") or "")), "sha256": d.get("sha256"),
            "entry": None} for d in row.get("delivered") or [] if isinstance(d, dict) and d.get("file_id")]  # fmt: skip
    for e in prep.word_files() if prep is not None else []:
        fid = str(e.get("file_id") or "")
        if fid:
            out = [x for x in out if x["file_id"] != fid]
            out.append({"file_id": fid, "name": shown(str(e["name"])), "sha256": e.get("sha256"), "entry": e})
    return out


def _named_in(name: str, texts: list[str]) -> bool:
    said, stem = _flat(" ".join(texts)), Path(name).stem
    return _flat(name) in said or (len(stem) >= 4 and _flat(stem) in said)


def _target(f: dict[str, Any], live: list[dict[str, Any]], row: dict[str, Any], request: list[str]) -> Any:
    """The live file a revision replaces, or the code refusing it: only a file the row delivered or the request
    names, never one of two of the same name, and only from the live copy."""
    wanted = shown(str(f.get("revises") or f.get("name") or Path(str(f["path"])).name))
    hits = [x for x in live if f.get("file_id") and x["file_id"] == f["file_id"]]
    hits = hits or [x for x in live if x["name"] == wanted]
    if len(hits) > 1:
        return "ambiguous_revise_target"
    delivered = {str(d.get("file_id")) for d in row.get("delivered") or [] if isinstance(d, dict)}
    if not hits or not (hits[0]["file_id"] in delivered or _named_in(hits[0]["name"], request)):
        return "revise_target_not_requested"
    if f.get("base_sha256") and f["base_sha256"] != hits[0]["sha256"]:
        return "base_not_live"
    return hits[0]


def resolve(
    home: Path, row: dict[str, Any], result: dict[str, Any], prep: Prepared | None, owed: str
) -> tuple[list[File], list[dict[str, Any]]]:
    """Every file of the result, named by code; a revision's base, id and sha read from the row and the matter."""
    folder = _folder_module()
    stamp, title, live = folder.date_stamp(time.localtime()), _title(row, home), _live(row, prep)
    request = _texts(home / "inputs" / "request")
    out, findings, n = [], [], 0
    for f in result.get("files") or []:
        src = Path(str(f["path"]))
        if src.suffix.lower() != ".docx":
            findings.append({"code": "not_a_docx", "file": src.name})
            continue
        if result.get("form") == "revision":
            hit = _target(f, live, row, request)
            if isinstance(hit, str):
                findings.append({"code": hit, "file": src.name})
                continue
            base = prep.word_bytes(hit["entry"]) if prep is not None and hit["entry"] else None
            if base is None:
                laid = home / "inputs" / "delivered" / hit["name"]
                base = laid.read_bytes() if laid.is_file() else None
            base = base if base is not None and hashlib.sha256(base).hexdigest() == hit["sha256"] else None
            out.append(File(str(src), src.read_bytes(), hit["name"], file_id=hit["file_id"],
                            base_sha256=str(hit["sha256"] or ""), base=base))  # fmt: skip
            continue
        n += 1
        name = f"{title} {stamp}{f' ({n})' if n > 1 else ''}.docx"
        out.append(File(str(src), src.read_bytes(), name, folder=folder.folder_name(title, stamp, owed)))
    return out, findings


def _word_findings(name: str, data: bytes) -> list[dict[str, Any]]:
    if code_checks.paragraphs(data) is None:
        return [{"code": "not_a_word_file", "file": name}]
    found = [("markup_in_text", code_checks.markup_in(data)), ("internal_id_in_text", bool(code_checks.ids_in(data)))]
    return [{"code": c, "file": name} for c, hit in found if hit]


def _conform_findings(f: File, checks: filing_check.Checks) -> list[dict[str, Any]]:
    """A new version (its held bytes) whose words are its base's: proven format only, or a finding."""
    if f.base is None:
        return []
    try:
        if conform.words_by_paragraph(wordxml.read_xml(f.base)) != conform.words_by_paragraph(wordxml.read_xml(f.data)):
            return []  # a words revision: the shared check holds its format, the sweep its new words
    except wordxml.WordError:
        return []
    fmt = checks.format
    if fmt is None:
        return [{"code": "check_unavailable", "file": f.name}]
    try:
        conform.prove_conform(f.base, f.data, lambda data: list(fmt(f.name, data, checks.examples)))
    except conform.Unconformed as exc:
        return [{"code": f"conform_{exc.code}", "file": f.name}]
    return []


# -- the document's own words ----------------------------------------------------------------------------


def _texts(folder: Path) -> list[str]:
    """Every request and firm text in a folder: plain text read as it is, Word files as their words."""
    out = []
    for p in sorted(folder.rglob("*")) if folder.is_dir() else []:
        if p.suffix.lower() == ".docx":
            out.append(rs.text_of(p.read_bytes()))
        elif p.suffix.lower() in (".txt", ".md", ".eml", ".json"):
            out.append(p.read_text(encoding="utf-8", errors="replace"))
    return out


def _changed(f: File) -> tuple[list[rs.Paragraph], list[dict[str, Any]]]:
    """(the paragraphs the sweep reads: a new version's changed ones, all of a new document's; a base paragraph
    the new version drops, by its number)."""
    now = rs.paragraphs(f.data) or []
    if f.base is None:
        return now, []
    was = rs.paragraphs(f.base) or []
    have, had = {(p.part, _flat(p.text)) for p in now}, {(p.part, _flat(p.text)) for p in was}
    dropped = [{"part": p.part, "paragraph": p.n, "text": p.text} for p in was
               if _flat(p.text) and (p.part, _flat(p.text)) not in have]  # fmt: skip
    return [p for p in now if (p.part, _flat(p.text)) not in had], dropped


def _record_findings(name: str, letter: str, prep: Prepared) -> list[dict[str, Any]]:
    """The claim number, insurer and date of loss the letter states, each equal to the matter record's."""
    try:
        record = json.loads((prep.folder / "record.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        record = {}
    out = []
    for key, pattern in _RECORD.items():
        said = pattern.search(letter)
        if said is None:
            continue
        want, got = (str(record.get(key) or "") if isinstance(record, dict) else ""), said.group(1)
        if key == "date_of_loss":
            first = values.dates_listed(got)[:1]
            same = bool(first) and set(first) == values.dates_in(want)
        else:
            same = bool(_flat(want)) and (_flat(want) in _flat(got) or _flat(got) in _flat(want))
        if not same:
            out.append({"code": f"{key}_not_record", "file": name})
    return out


def _chron_rows(f: File, rows: list[Any], columns: list[str]) -> tuple[bytes | None, list[dict[str, Any]]]:
    """The checked rows written into the table by the chronology's own writer: into a revised chronology's rows
    as they stand (``insert``), or as a new document's rows (``render_new``)."""
    made = []
    for r in rows:
        iso = values.date_of(str(r["date"]))
        cells = [values.us_date(iso) if iso else str(r["date"]), str(r.get("provider") or ""), str(r.get("facts") or ""),
                 chron_cites.source_text([{"file": shown(str(r["file"])), "page": int(r["page"])}])]  # fmt: skip
        made.append({"date": iso, "cells": cells})
    try:
        if f.base is not None:
            at = next((i for i, c in enumerate(columns) if c.lower() == "date"), 0)
            return chron_update.insert(f.base, columns, at, made), []
        return chron_update.render_new(f.data, columns, made), []
    except chron_table.TableError:
        return None, [{"code": "chronology_table_missing", "file": f.name}]


def _row_facts(rows: list[Any], prep: Prepared, request: list[str]) -> list[dict[str, Any]]:
    """Each row's facts read on its own page: their dates and amounts are on that page or in the request."""
    out = []
    for i, r in enumerate(rows):
        page = prep.pages(r["file"])[r["page"] - 1]
        found, _ = rs.sweep({"row": i}, [rs.Paragraph("row", i + 1, str(r.get("facts") or ""))],
                            rs.Sources([page, r["quote"], *request]))  # fmt: skip
        out += [{"code": x["code"], "row": i, "file": r["file"], "page": r["page"]} for x in found]
    return out


# -- the check -------------------------------------------------------------------------------------------


def _lane(row: dict[str, Any]) -> str:
    return str((row.get("envelope") or {}).get("lane") or "")


def _clean(f: dict[str, Any]) -> dict[str, Any]:
    return {**{k: f[k] for k in _KEYS if f.get(k) not in (None, "")}, "fixable": f["code"] not in UNFIXABLE}


def _cited(result: dict[str, Any], prep: Prepared, lane: str) -> tuple[list[dict[str, Any]], dict[str, list[Any]]]:
    """Every claim, bill and chronology row checked on its page: (findings, the ones that passed, by key)."""
    findings: list[dict[str, Any]] = []
    good: dict[str, list[Any]] = {}
    for key, kind, value in (("claims", "claim", "text"), ("bills", "bill", "amount"), ("rows", "row", "date")):
        if key in result or (key == "rows" and lane == CHRONOLOGY_LANE):
            found, good[key] = cite_findings(result.get(key, []), prep, kind, value)
            findings += found
    return findings, good


def _file_checks(
    files: list[File], row: dict[str, Any], pack: str, home: Path
) -> tuple[list[dict[str, Any]], list[File]]:
    """The shared check on every file and the Word checks on its ready bytes: (findings, the files as held)."""
    matter = str(row.get("matter_id") or "")
    klass = str(row.get("document_class") or "")
    checks = flow.checks_for(pack, home / "inputs" / "examples", PACK_KIND.get(klass, klass))
    handed = frozenset(f.file_id for f in files if f.file_id) | frozenset(
        x["file_id"] for x in _live(row, prepared(home))
    )
    out = filing_check.check([f.doc(matter) for f in files], matter=matter, handed_files=handed or None, checks=checks)
    held = []
    for f in files:
        kept = File(f.src, filing_check.ready(f.doc(matter), checks).data, f.name, f.folder, f.file_id,
                    f.base_sha256, f.base)  # fmt: skip
        out += _word_findings(f.name, kept.data) + (_conform_findings(kept, checks) if f.file_id else [])
        if not f.file_id and not checks.examples:
            out.append({"code": "no_library_example", "file": f.name})
        held.append(kept)
    return out, held


def run(home: Path, row: dict[str, Any], result: dict[str, Any], *, pack: str = "law_ca", owed: str = "",
        replay: bool = False) -> Checked:  # fmt: skip
    """Every check on ``result``; ``check.json`` written whatever the answer."""
    prep, lane, skipped, notes = prepared(home), _lane(row), [], []
    four = handover_route.four_step(home, str(row.get("reason") or ""))  # every row but one on the walled route
    findings: list[dict[str, Any]] = []
    form = result.get("form")
    if form not in FORMS:
        findings.append({"code": "form_unknown"})
    elif form == "answer" and result.get("files"):
        findings.append({"code": "answer_has_files"})
    try:
        files, found = resolve(home, row, result, prep, owed or str(row.get("id") or ""))
        findings += found
    except (OSError, KeyError, TypeError, ValueError):
        files, findings = [], [*findings, {"code": "result_file_unreadable"}]
    good: dict[str, list[Any]] = {}
    if prep is None:
        skipped.append("claims")
        if four and row.get("matter_id"):
            findings.append({"code": "not_prepared"})
    else:
        found, good = _cited(result, prep, lane)
        findings += found
        if any(not f.file_id for f in files) and not replay and not any(good.get(k) for k in ("claims", "rows")):
            findings.append({"code": "no_claims"})
    if prep is not None and lane == CHRONOLOGY_LANE and good.get("rows") and files:
        built, found = _chron_rows(files[0], good["rows"], _columns(home))
        findings += found + _row_facts(good["rows"], prep, _texts(home / "inputs" / "request"))
        if built is not None:
            files[0].data = built
    more, files = _file_checks(files, row, pack, home)
    findings += more
    if prep is not None:
        found, notes = _document_findings(home, files, prep, good, lane, result, replay)
        findings += found
    images, more_notes, read_all = image_findings(home, required=four and not replay)
    findings, notes = findings + images, notes + more_notes
    skipped += [] if read_all else ["transcript"]
    return _written(home, findings, notes, files, skipped)


def _sources(home: Path, prep: Prepared, good: dict[str, list[Any]], replay: bool) -> rs.Sources:
    claims, bill_list, rows = good.get("claims", []), good.get("bills", []), good.get("rows", [])
    quoted = [str(c[k]) for c in claims for k in ("text", "quote")] + [str(b["quote"]) for b in bill_list]
    quoted += [str(r[k]) for r in rows for k in ("quote", "facts", "provider", "date") if r.get(k)]
    record = prep.folder / "record.json"
    matter = [*prep.kept_text(), *([record.read_text(encoding="utf-8")] if record.is_file() else [])]
    examples = [rs.text_of(p.read_bytes()) for p in _examples(home)]
    cited_cents = [c for x in [*claims, *bill_list] for c in rs.cents(str(x.get("text") or x.get("amount") or ""))]
    return rs.Sources(
        [*quoted, *_texts(home / "inputs" / "request"), *(prep.kept_text() if replay else [])], matter,
        [*examples, *_texts(home / "inputs" / "base")], examples, cited_cents, rs.firm_today(prep.timezone),
    )  # fmt: skip


def _document_findings(
    home: Path, files: list[File], prep: Prepared, good: dict[str, list[Any]], lane: str, result: dict[str, Any],
    replay: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:  # fmt: skip
    """The sweep of every file's paragraphs and of the answer, each claim's value in the document, nothing walled,
    what a revision dropped, and the demand's checks: (findings, notes)."""
    src, request = _sources(home, prep, good, replay), _texts(home / "inputs" / "request")
    claims, bill_list = good.get("claims", []), good.get("bills", [])
    walled = [prep.text(n) for n in prep.files if prep.walled(n)]
    out, notes, words = [], [], []
    for f in files:
        paras, dropped = _changed(f)
        base = rs.Sources([*src.strict, rs.text_of(f.base)], src.matter, src.firm, src.examples, src.cited_cents,
                          src.today) if f.base is not None else src  # fmt: skip
        found, noted = rs.sweep({"file": f.name}, paras, base, amounts=lane != DEMAND_LANE)
        out, notes = out + found, notes + noted
        asked = _flat(" ".join(request))
        notes += [{"code": "base_text_removed", "file": f.name, "part": d["part"], "paragraph": d["paragraph"]}
                for d in dropped if _flat(d["text"]) not in asked]  # fmt: skip
        letter = rs.text_of(f.data)
        words.append(letter)
        found = demand_checks.walled_findings(
            f.name, letter, walled, prep.kept_text(), [Path(n).stem for n in prep.files]
        )
        out += [{"code": str(x["code"]), "file": f.name} for x in found]
        if lane == DEMAND_LANE:
            charges = [
                {"amount": min(c), "agreed": True} for b in bill_list if (c := rs.cents("$" + b["amount"].lstrip("$")))
            ]
            found = demand_checks.amount_findings(
                f.name, letter, charges, "", [*[str(c["quote"]) for c in claims], *request]
            )
            out += [{"code": str(x["code"]), "file": f.name} for x in found] + _record_findings(f.name, letter, prep)
    out += [{"code": "claim_not_in_document", "claim": i} for i, c in enumerate(claims)
            if words and not any(cited.holds(str(c["text"]), w) for w in words)]  # fmt: skip
    said = [str(a) for a in result.get("answer") or [] if isinstance(a, str)]
    said += [
        str(v) for a in result.get("answer") or [] if isinstance(a, dict) for v in a.values() if isinstance(v, str)
    ]
    found, noted = rs.sweep({}, [rs.Paragraph("answer", i + 1, t) for i, t in enumerate(said)], src)
    out += [{"code": "answer_not_cited", "answer": x["paragraph"] - 1} for x in found]
    notes += [{"code": n["code"], "class": n.get("class"), "answer": n["paragraph"] - 1} for n in noted]
    return out, notes + ([{"code": "date_written_unchecked"}] if src.today is None else [])


def _key(f: dict[str, Any]) -> tuple[Any, ...]:
    return (
        f.get("code"),
        f.get("file"),
        f.get("part"),
        f.get("paragraph"),
        f.get("claim"),
        f.get("bill"),
        f.get("row"),
    )


def _written(home: Path, findings: list[dict[str, Any]], notes: list[dict[str, Any]], files: list[File],
             skipped: list[str]) -> Checked:  # fmt: skip
    cleaned = [_clean(f) for f in findings]
    shas = sorted(hashlib.sha256(f.data).hexdigest() for f in files)
    try:
        last = json.loads((home / CHECK_JSON).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        last = {}
    before = {_key(f) for f in last.get("findings") or [] if isinstance(f, dict)} if isinstance(last, dict) else set()
    repeat = (
        bool(cleaned) and isinstance(last, dict) and last.get("ok") is False and {_key(f) for f in cleaned} <= before
    )
    kept_notes = [{**{k: n[k] for k in _KEYS if n.get(k) not in (None, "")}} for n in notes]
    if repeat and all(f["code"] == FORMAT_DIFFERS for f in cleaned):
        # The same format finding twice: the firm's own examples vary, so the agent judges it, not a person.
        kept_notes += [{k: v for k, v in f.items() if k != "fixable"} for f in cleaned]
        cleaned = []
    done = Checked(ok=not cleaned, findings=cleaned, skipped=skipped, repeat=repeat, notes=kept_notes)
    doc: dict[str, Any] = {"ok": done.ok, "repeat": repeat, "sha256": shas, "findings": cleaned, "notes": kept_notes}
    doc |= {"skipped": skipped} if skipped else {}
    write_whole(home / CHECK_JSON, json.dumps(doc, indent=1))
    if done.ok:
        done.files = _held(home, files)
    return done


def crashed(home: Path) -> None:
    """check.json when the check or the staging raised: failed, and not the worker's to fix."""
    doc = {"ok": False, "repeat": False, "sha256": [], "findings": [{"code": "check_crashed", "fixable": False}],
           "notes": []}  # fmt: skip
    write_whole(home / CHECK_JSON, json.dumps(doc, indent=1))


def _held(home: Path, files: list[File]) -> list[dict[str, Any]]:
    """Each file's checked bytes in ``<home>/checked/<sha256>/<its code name>``, as handover_from_worker files them."""
    out = []
    for f in files:
        path = home / CHECKED / hashlib.sha256(f.data).hexdigest() / f.name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(f.data)
        if f.file_id:
            out.append({"path": str(path), "file_id": f.file_id, "base_sha256": f.base_sha256})
        else:
            out.append({"path": str(path), "name": f.name, "folder_name": f.folder})
    return out


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.result_check")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("replay")
    r.add_argument("dir")
    r.add_argument("--lane", default="")
    r.add_argument("--class", dest="klass", default="")
    r.add_argument("--pack", default="law_ca")
    a = ap.parse_args(argv)
    from workrunner_adapters.result_replay import replay

    got = replay(Path(a.dir), a.lane, a.klass, a.pack)
    print(f"documents {got['documents']} refused {got['refused']} crashed {got['crashed']}")
    for code, n in got["codes"].items():
        print(f"{code} {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["CHECK_JSON", "CHECKED", "Checked", "File", "Prepared", "cite_findings", "crashed", "prepared", "run"]  # fmt: skip
