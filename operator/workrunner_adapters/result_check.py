"""CHECK, the third of the job runner's four steps: code's checks on a worker's result before anything is held.

Called first thing in handover_from_worker ``stage_result``, the only way a ``staged/`` folder is made, so a
staged result proves this check passed. It writes ``<home>/check.json`` every time:
``{"ok", "repeat", "sha256": [the sorted sha256 of every file checked, the bytes that are held], "findings":
[{"code", "fixable", "file"?, "part"?, "paragraph"?, "claim"?, "bill"?, "row"?, "page"?}], "notes": [...],
"skipped"?: [...]}``, every key but ``skipped`` always written. Codes, names, parts and paragraph numbers only,
never matter text. A finding refuses; a note (a name or number no matter source gives, or one only in the firm's
examples) is for the lead to judge and never refuses. ``fixable: false`` marks what the lead cannot fix
(``check_unavailable``, ``check_crashed``). ``repeat``: every finding's code and paragraph were in the last failed check, so the
agent ends the row rather than send it back again; except that a repeat whose findings are all ``format_differs``
passes, those findings kept as notes for the agent to judge (a good document costs one more worker pass at most).

THE LEAD NAMES WHAT IS FILED. Each file keeps its own name, type and folder (a folder not given is code's,
jobs/drafting/folder.py). A new version's base is the live file's own bytes, by the file id the lead names: the copy
``row_tools fetch`` laid out (``case-files/files/<file id> <name>``), else prepare's live Word file or the row's delivered
copy; its name is the live file's, so a copy the attorney renamed or edited is revised as it is; its ``base_sha256``
is those bytes' and the finish files nothing if the live file changed since (finish_from ``revised_changed``).

Each check is an existing one, never a copy:

* every file, through the shared check before filing (records_contract.filing_check ``check``, the hand-over's
  parts from packs.general.handover.flow ``checks_for``) on the filing scrub's bytes, which are the bytes held. Word
  files only: their markup and our ids in the words (documents/code_checks), a .docx that is no Word file, and no
  full Social Security number in their words. Any other file is filed as the lead made it.
* every claim (``claims: [{"text", "file", "page", "quote"}]``), bill and chronology row: not walled, on a page its
  file has, its quote on that page (records_contract.order ``on_page``) wherever a page text was saved, by prepare or
  by ``row_tools read`` (``pages/<file id>/<n>.txt``, the file named by its name or id); a quote on a page no route
  saved is the note ``quote_unchecked``, never a refusal. Its value is in its quote (documents/cited ``holds``; a
  bill's amount in cents). Each claim's value is in the Word document.
* the lead's reply (``message``): no full Social Security number, and every file filed named in it, each missing
  one by name (``reply_misses_file``): a filed document is never left unannounced.
* with prepare's matter (prepared/READY), the document itself and the answer, part by part (result_sweep.py): a
  revision only on its changed paragraphs, and a base paragraph it drops that the request does not name is the note
  ``base_text_removed``; no run of words from a walled file (demand/checks ``walled_findings``).
* a revision whose words are the base's (format only): packs.general.handover.conform ``prove_conform``.
* demand: the bills checked like claims, none twice; code's total in the letter and every amount the letter states
  one of theirs or a quoted one (``amount_findings``); the claim number, insurer and date of loss equal
  prepared/record.json's.
* chronology: the worker's ``rows`` (``[{"date", "provider", "facts", "file", "page", "quote"}]``), each checked
  on its own page where saved, written into the table by the chronology's own writer (update.py ``render_new``, or
  ``insert`` onto a revised chronology's rows), so the filed rows are the checked rows.
What the lead read, and how, is the lead's; a document needs no library example to be checked.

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
from workrunner_adapters import result_sweep as rs
from workrunner_adapters.handover_job import CASE_FILES
from workrunner_adapters.lead_seat import MESSAGE
from workspace_broker.note_identifiers import _SSN_RE as _SSN  # the seat's own full-number pattern, one home
from workrunner_adapters.seat_home import write_whole

CHECK_JSON, PREPARED, READY, CHECKED = "check.json", "prepared", "READY", "checked"
DEMAND_LANE, CHRONOLOGY_LANE = "demand", "medchron"
UNFIXABLE = frozenset({"check_unavailable", "check_crashed"})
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


class Saved:
    """Every page text code can check a quote on: prepare's (prepared/, when it ran) and the pages ``row_tools
    read`` saved (``pages/<file id>/<n>.txt``, its header naming the file), by file name or file id."""

    def __init__(self, home: Path, prep: Prepared | None) -> None:
        self.prep = prep
        self.read: dict[str, dict[int, str]] = {}
        for p in sorted((home / "pages").glob("*/*.txt")) if (home / "pages").is_dir() else []:
            if not p.stem.isdigit():
                continue
            text = p.read_text(encoding="utf-8", errors="replace")
            head = _HEAD.match(text)
            body = text[head.end() :] if head else text
            for key in {p.parent.name, *([head.group("name").strip()] if head else [])}:
                self.read.setdefault(key, {})[int(p.stem)] = body

    def walled(self, name: str) -> bool:
        return self.prep is not None and self.prep.walled(name)

    def out_of_range(self, name: str, page: Any) -> bool:
        """A page prepare knows the file has no such page of (never a file only the lead read)."""
        return self.prep is not None and name in self.prep.files and not self.prep.has_page(name, page)

    def pages(self, name: str) -> list[str]:
        """The file's page texts, index n-1 for page n; "" for a page no route saved."""
        known = self.prep.pages(name) if self.prep is not None and name in self.prep.files else []
        read = self.read.get(name, {})
        return [(known[n - 1] if n <= len(known) else "") or read.get(n, "")
                for n in range(1, max([len(known), *read]) + 1)]  # fmt: skip

    def saved(self, name: str, page: Any) -> bool:
        pages = self.pages(name)
        return type(page) is int and 1 <= page <= len(pages) and bool(pages[page - 1].strip())


#: Codes a cited item may carry that are notes for the lead, never refusals: a quote on a page no route saved.
UNCHECKED = "quote_unchecked"


def _cite_codes(item: Any, saved: Saved, value: str) -> list[str]:
    """A cited item's codes: not walled, on a page its file has, its quote on that page where a page text was saved
    (else ``quote_unchecked``, a note), ``value`` in the quote (an amount compared in cents, $ optional)."""
    if not isinstance(item, dict) or not all(isinstance(item.get(k), str) for k in ("file", "quote", value)):
        return ["malformed"]
    if saved.out_of_range(item["file"], item.get("page")):
        return ["cite_not_in_index"]
    if saved.walled(item["file"]):
        return ["cite_walled"]
    if not saved.saved(item["file"], item.get("page")):
        out = [UNCHECKED]
    else:
        out = [] if on_page(saved.pages(item["file"]), item["page"], item["quote"]) else ["quote_not_on_page"]
    if value == "amount":
        held = rs.cents(item[value] if "$" in item[value] else "$" + item[value])
        holds = len(held) == 1 and held <= rs.cents(item["quote"])
    else:
        holds = cited.holds(str(item[value]), item["quote"])
    return out if holds else [*out, "value_not_in_quote"]


def cite_findings(
    items: Any, saved: Saved, kind: str, value: str
) -> tuple[list[dict[str, Any]], list[Any], list[dict[str, Any]]]:
    """(the findings on a list of cited items, the items that passed, the notes); ``kind`` names the index key."""
    if not isinstance(items, list):
        return [{"code": f"{kind}s_malformed"}], [], []
    out, good, notes, seen = [], [], [], set()
    for i, c in enumerate(items):
        codes = [f"{kind}_malformed" if x == "malformed" else x for x in _cite_codes(c, saved, value)]
        where = {k: c[k] for k in ("file", "page") if isinstance(c, dict) and c.get(k) is not None}
        notes += [{"code": UNCHECKED, kind: i, **where}] if UNCHECKED in codes else []
        codes = [x for x in codes if x != UNCHECKED]
        if not codes and kind == "bill":
            key = (c["file"], c["page"], tuple(sorted(rs.cents("$" + c["amount"].lstrip("$")))))
            codes = ["bill_duplicate"] if key in seen else []
            seen.add(key)
        out += [{"code": code, kind: i, **where} for code in codes]
        if not codes:
            good.append(c)
    return out, good, notes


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


def _live(home: Path, row: dict[str, Any], prep: Prepared | None) -> list[dict[str, Any]]:
    """Every live copy a new version may be built on, with its bytes where the workspace holds them: the files the
    lead fetched as the firm has them now (``row_tools fetch``: ``case-files/files/<file id> <name>``), the matter's
    live Word files prepare laid out, and the row's delivered files as laid out."""
    out: dict[str, dict[str, Any]] = {}
    for d in row.get("delivered") or []:
        if isinstance(d, dict) and d.get("file_id"):
            laid = home / "inputs" / "delivered" / shown(str(d.get("name") or ""))
            out[str(d["file_id"])] = {"name": shown(str(d.get("name") or "")), "path": laid}
    for e in prep.word_files() if prep is not None else []:
        if e.get("file_id"):
            data = prep.word_bytes(e)
            out[str(e["file_id"])] = {"name": shown(str(e["name"])), "data": data}
    fetched = home / CASE_FILES / "files"
    for p in sorted(fetched.iterdir()) if fetched.is_dir() else []:
        fid, _, name = p.name.partition(" ")
        if name and p.is_file():
            out[fid] = {"name": name, "path": p}
    for fid, x in out.items():
        data = x.pop("data", None)
        path = x.pop("path", None)
        data = data if data is not None else (path.read_bytes() if path is not None and path.is_file() else None)
        x.update(file_id=fid, data=data, sha256=hashlib.sha256(data).hexdigest() if data is not None else "")
    return list(out.values())


def _target(f: dict[str, Any], live: list[dict[str, Any]]) -> Any:
    """The live file a new version replaces, by the file id the lead names (else by its name, never one of two),
    with the bytes it is built on; or the code the lead can act on."""
    wanted = shown(str(f.get("revises") or ""))
    hits = [x for x in live if f.get("file_id") and x["file_id"] == str(f["file_id"])]
    hits = hits or ([x for x in live if x["name"] == wanted] if wanted and not f.get("file_id") else [])
    if len(hits) > 1:
        return "ambiguous_revise_target"
    if not hits or hits[0]["data"] is None:
        return "revise_base_not_fetched"  # row_tools fetch <row> <file id> first: the base is the live copy
    if f.get("base_sha256") and f["base_sha256"] != hits[0]["sha256"]:
        return "base_not_live"
    return hits[0]


def resolve(
    home: Path, row: dict[str, Any], result: dict[str, Any], prep: Prepared | None, owed: str
) -> tuple[list[File], list[dict[str, Any]]]:
    """Every file of the result, under the lead's own name, type and folder; a revision's base the live copy's
    bytes by the file id the lead names, its name the live file's (a copy the attorney renamed keeps its name)."""
    folder = _folder_module()
    stamp, live = folder.date_stamp(time.localtime()), _live(home, row, prep)
    out, findings = [], []
    for f in result.get("files") or []:
        src = Path(str(f["path"]))
        if f.get("file_id") or (result.get("form") == "revision" and f.get("revises")):
            hit = _target(f, live)
            if isinstance(hit, str):
                findings.append({"code": hit, "file": src.name})
                continue
            out.append(File(str(src), src.read_bytes(), hit["name"], file_id=hit["file_id"],
                            base_sha256=hit["sha256"], base=hit["data"]))  # fmt: skip
            continue
        given = str(f.get("folder_name") or "").strip() or folder.folder_name(_title(row, home), stamp, owed)
        out.append(File(str(src), src.read_bytes(), shown(str(f.get("name") or "")) or src.name, folder=given))
    return out, findings


def word(name: str) -> bool:
    return name.lower().endswith(".docx")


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


def _row_facts(rows: list[Any], saved: Saved, request: list[str]) -> list[dict[str, Any]]:
    """Each row's facts read on its own page, where it was saved: their dates and amounts are on that page or in the
    request (a row on a page no route saved is the lead's, its quote noted unchecked)."""
    out = []
    for i, r in enumerate(rows):
        if not saved.saved(r["file"], r["page"]):
            continue
        page = saved.pages(r["file"])[r["page"] - 1]
        found, _ = rs.sweep({"row": i}, [rs.Paragraph("row", i + 1, str(r.get("facts") or ""))],
                            rs.Sources([page, r["quote"], *request]))  # fmt: skip
        out += [{"code": x["code"], "row": i, "file": r["file"], "page": r["page"]} for x in found]
    return out


# -- the check -------------------------------------------------------------------------------------------


def _lane(row: dict[str, Any]) -> str:
    return str((row.get("envelope") or {}).get("lane") or "")


def _clean(f: dict[str, Any]) -> dict[str, Any]:
    return {**{k: f[k] for k in _KEYS if f.get(k) not in (None, "")}, "fixable": f["code"] not in UNFIXABLE}


def _cited(
    result: dict[str, Any], saved: Saved, lane: str
) -> tuple[list[dict[str, Any]], dict[str, list[Any]], list[dict[str, Any]]]:
    """Every claim, bill and chronology row checked on its page: (findings, the ones that passed by key, notes)."""
    findings: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    good: dict[str, list[Any]] = {}
    for key, kind, value in (("claims", "claim", "text"), ("bills", "bill", "amount"), ("rows", "row", "date")):
        if key in result or (key == "rows" and lane == CHRONOLOGY_LANE):
            found, good[key], noted = cite_findings(result.get(key, []), saved, kind, value)
            findings, notes = findings + found, notes + noted
    return findings, good, notes


def _file_checks(
    files: list[File], row: dict[str, Any], pack: str, home: Path
) -> tuple[list[dict[str, Any]], list[File]]:
    """The shared check on every file and the Word checks on its ready bytes: (findings, the files as held)."""
    matter = str(row.get("matter_id") or "")
    klass = str(row.get("document_class") or "")
    checks = flow.checks_for(pack, home / "inputs" / "examples", PACK_KIND.get(klass, klass))
    handed = frozenset(f.file_id for f in files if f.file_id) | frozenset(
        x["file_id"] for x in _live(home, row, prepared(home))
    )
    out = filing_check.check([f.doc(matter) for f in files], matter=matter, handed_files=handed or None, checks=checks)
    held = []
    for f in files:
        kept = File(f.src, filing_check.ready(f.doc(matter), checks).data, f.name, f.folder, f.file_id,
                    f.base_sha256, f.base)  # fmt: skip
        if word(f.name):  # Word checks on Word files only: any other file is filed as the lead made it
            out += _word_findings(f.name, kept.data) + (_conform_findings(kept, checks) if f.file_id else [])
        held.append(kept)
    return out, held


def run(home: Path, row: dict[str, Any], result: dict[str, Any], *, pack: str = "law_ca", owed: str = "",
        replay: bool = False) -> Checked:  # fmt: skip
    """Every check on ``result``; ``check.json`` written whatever the answer."""
    prep, lane, skipped = prepared(home), _lane(row), []
    findings: list[dict[str, Any]] = []
    form = result.get("form")
    if form not in FORMS:
        findings.append({"code": "form_unknown"})
    try:
        files, found = resolve(home, row, result, prep, owed or str(row.get("id") or ""))
        findings += found
    except (OSError, KeyError, TypeError, ValueError):
        files, findings = [], [*findings, {"code": "result_file_unreadable"}]
    saved = Saved(home, prep)
    found, good, notes = _cited(result, saved, lane)
    findings += found + message_findings(str(result.get(MESSAGE) or ""), [f.name for f in files])
    if lane == CHRONOLOGY_LANE and good.get("rows") and files:
        built, found = _chron_rows(files[0], good["rows"], _columns(home))
        findings += found + _row_facts(good["rows"], saved, _texts(home / "inputs" / "request"))
        if built is not None:
            files[0].data = built
    more, files = _file_checks(files, row, pack, home)
    findings += more
    findings += [{"code": "ssn_in_file", "file": f.name} for f in files if _SSN.search(rs.text_of(f.data))]
    if prep is not None:
        found, noted = _document_findings(home, files, prep, good, lane, result, replay)
        findings, notes = findings + found, notes + noted
    else:
        skipped.append("document_sweep")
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
        words += [letter] if word(f.name) else []  # a claim is looked for in the Word files' words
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


def message_findings(message: str, filed: list[str]) -> list[dict[str, Any]]:
    """The lead's reply: no full Social Security number, and every file filed named in it (a filed document is never
    left unannounced), each missing one by name. An empty message lets the seat word its own sentence."""
    if not message.strip():
        return []
    out = [{"code": "ssn_in_message"}] if _SSN.search(message) else []
    said = _flat(message)
    return out + [{"code": "reply_misses_file", "file": n} for n in filed
                  if _flat(n) not in said and _flat(Path(n).stem) not in said]  # fmt: skip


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


__all__ = ["CHECK_JSON", "CHECKED", "Checked", "File", "Prepared", "Saved", "cite_findings", "crashed", "message_findings",
           "prepared", "run"]  # fmt: skip
