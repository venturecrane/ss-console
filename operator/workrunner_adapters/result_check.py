"""CHECK, the third of the job runner's four steps: code's checks on a worker's result before anything is held.

Called first thing in handover_from_worker ``stage_result``, the only way a ``staged/`` folder is made, so a
staged result proves this check passed. It writes ``<home>/check.json`` every time:
``{"ok", "repeat", "sha256": [the sorted sha256 of every file checked, the bytes that are held], "findings":
[{"code", "fixable", "file"?, "claim"?, "bill"?, "row"?, "page"?}], "skipped"?: [...]}``, every key but
``skipped`` always written. Codes, names and
indexes only, never matter text. ``fixable: false`` marks what the worker cannot fix and is never sent back
(``not_prepared`` reruns prepare; ``check_unavailable`` and ``no_library_example`` are SMD's setup). ``repeat``:
the same findings as the last check on this row, so the agent ends the row rather than send it back again.

CODE NAMES WHAT IS FILED. A new document's name and folder are code's (jobs/drafting/folder.py, as the seat
driver names a delivery's folder); a revision's base, its file id and its ``base_sha256`` are code's, read from
the row's delivered files and the matter's live Word files in prepared/index.json, never the worker's. A result
that names no live file to revise is filed as a new document.

Each check is an existing one, never a copy:

* every file: the shared check before filing (records_contract.filing_check ``check``, the hand-over's parts
  from packs.general.handover.flow ``checks_for``) on the filing scrub's bytes, which are the bytes held. The
  files a new version may name are the row's delivered files and the matter's own Word files. Plus Word markup
  and our ids in the words (documents/code_checks), and a .docx that is no Word file.
* every claim (``claims: [{"text", "file", "page", "quote"}]``), bill and chronology row: its file and page are
  in index.json, its quote is on that page of prepared/text (records_contract.order ``on_page``), its value is
  in its quote (documents/cited ``holds``); each claim's value is in the document. A new document with nothing
  cited is a finding.
* THE DOCUMENT ITSELF (a revision only on its changed lines): every date and dollar amount it shows, outside the
  yellow left for a person, is in a passed claim, the request or its thread, the file being revised, or is the
  date written (cited.py's rule for dates); every other number and name is also allowed from the firm's
  examples and base (revise/changes.py ``facts_problem``'s readers). Statute, rule and case citations are not
  matter facts: the drafting recipe has no rule on them for a new document, so they are taken out first
  (changes.py's citation pattern).
* a revision whose words are the base's (format only): packs.general.handover.conform ``prove_conform``.
* demand: the worker's ``bills`` checked like claims; code's total of them must be in the letter and every
  amount the letter states is one of theirs or a quoted one (demand/checks ``amount_findings``); no run of words
  from a walled file (``walled_findings``, index.json ``walled``); the claim number, insurer and date of loss,
  where the letter states them, equal prepared/record.json's.
* chronology: the worker's ``rows`` (``[{"date", "provider", "facts", "file", "page", "quote"}]``), each checked
  on its own page, are written into the document's table by the chronology's own writer (chronology/update.py
  ``render_new``, the Source cell by chronology/cites ``source_text``), so the filed rows are the checked rows.
* the worker's transcript: a page read as a picture (an image block) is ``image_read``.

A row with no prepared/READY (a reason other than a request) runs the file checks only; the cited checks are
skipped and check.json says so. A request row on a matter with no READY is ``not_prepared``.

    python -m workrunner_adapters.result_check replay <dir> [--lane L] [--class C]

runs the file checks and the sweep at $0 over ``<dir>/documents/*`` with ``<dir>/prepared`` and ``<dir>/inputs``
(the whole matter's pages as the sweep's sources, since a past document has no claims) and prints counts only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import tempfile
import time
from collections.abc import Iterator, Sequence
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
from packs.law_ca.documents.revise import changes
from workrunner_adapters.seat_home import write_whole

CHECK_JSON, PREPARED, READY, CHECKED = "check.json", "prepared", "READY", "checked"
REQUEST, DEMAND_LANE, CHRONOLOGY_LANE = "request", "demand", "medchron"
UNFIXABLE = frozenset({"not_prepared", "check_unavailable", "no_library_example"})
CHRON_COLUMNS = ["Date", "Provider", "Summary", "Source"]
LANE_TITLES = {DEMAND_LANE: "Demand Letter", CHRONOLOGY_LANE: "Medical Chronology"}
#: Where the worker's session transcripts are (Claude Code's own folder); a test seam.
PROJECTS_ENV = "OPS_CLAUDE_PROJECTS"
_HEAD = re.compile(r"^=== (?P<name>.*) \| page (?P<page>\d+) ===[ \t]*$", re.M)
_KEYS = ("code", "file", "claim", "bill", "row", "page")
_RECORD = {
    "claim_number": re.compile(r"(?i)claim\s*(?:no\.?|number|#)\s*:?\s*([A-Z0-9][A-Z0-9-]{3,})"),
    "insurer": re.compile(r"(?i)(?:insurer|carrier|insurance company)\s*:\s*([^\n]+)"),
    "date_of_loss": re.compile(r"(?i)date\s+of\s+(?:loss|incident|accident)\s*:?\s*([^\n]+)"),
}


@dataclass
class Checked:
    """The check's answer: whether it passed, its findings, and the files to hold (code-named, checked bytes)."""

    ok: bool
    findings: list[dict[str, Any]]
    files: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    repeat: bool = False


def _flat(text: str) -> str:
    return " ".join(str(text or "").split()).lower()


def shown(name: str) -> str:
    """A matter file's name as the firm knows it (the seat lays a file out as "<id> <name>")."""
    head, _, rest = Path(name).name.partition(" ")
    return rest if rest and len(head) >= 8 and head.replace("-", "").isalnum() else Path(name).name


def _id_of(entry: dict[str, Any]) -> str:
    name = Path(str(entry.get("name") or "")).name
    return str(entry.get("file_id") or (name.partition(" ")[0] if shown(name) != name else ""))


# -- prepared/ ---------------------------------------------------------------------------------------------


class Prepared:
    """prepared/index.json and its text files: each matter file's pages by number, and its live Word files."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        index = json.loads((folder / "index.json").read_text(encoding="utf-8"))
        files = index.get("files") if isinstance(index, dict) else None
        self.files = {str(f["name"]): f for f in files or [] if isinstance(f, dict) and isinstance(f.get("name"), str)}
        self._pages: dict[str, list[str]] = {}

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
    """A cited item's findings: its file and page in the index, its quote on the page, ``value`` in the quote."""
    if not isinstance(item, dict) or not all(isinstance(item.get(k), str) for k in ("file", "quote", value)):
        return ["malformed"]
    if not prep.has_page(item["file"], item.get("page")):
        return ["cite_not_in_index"]
    out = [] if on_page(prep.pages(item["file"]), item["page"], item["quote"]) else ["quote_not_on_page"]
    if not cited.holds(str(item[value]), item["quote"]):
        out.append("value_not_in_quote")
    return out


def cite_findings(items: Any, prep: Prepared, kind: str, value: str) -> tuple[list[dict[str, Any]], list[Any]]:
    """(the findings on a list of cited items, the items that passed); ``kind`` names the index key."""
    if not isinstance(items, list):
        return [{"code": f"{kind}s_malformed"}], []
    out, good = [], []
    for i, c in enumerate(items):
        codes = [f"{kind}_malformed" if x == "malformed" else x for x in _cite_codes(c, prep, value)]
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


def _title(row: dict[str, Any]) -> str:
    folder = _folder_module()
    lane = _lane(row)
    return LANE_TITLES.get(lane) or folder.TITLES.get(str(row.get("document_class") or ""), "Document")


def _live(row: dict[str, Any], prep: Prepared | None) -> list[dict[str, Any]]:
    """The files a new version may replace: the row's delivered files and the matter's live Word files."""
    out = [{"file_id": str(d["file_id"]), "name": shown(str(d.get("name") or "")), "sha256": d.get("sha256"),
            "entry": None} for d in row.get("delivered") or [] if isinstance(d, dict) and d.get("file_id")]  # fmt: skip
    for e in prep.word_files() if prep is not None else []:
        fid = _id_of(e)
        if fid:
            out = [x for x in out if x["file_id"] != fid]
            out.append({"file_id": fid, "name": shown(str(e["name"])), "sha256": e.get("sha256"), "entry": e})
    return out


def resolve(home: Path, row: dict[str, Any], result: dict[str, Any], prep: Prepared | None, owed: str) -> list[File]:
    """Every file of the result, named by code; a revision's base, id and sha read from the row and the matter."""
    folder = _folder_module()
    stamp, title, live = folder.date_stamp(time.localtime()), _title(row), _live(row, prep)
    out, n = [], 0
    for f in result.get("files") or []:
        src = Path(str(f["path"]))
        wanted = shown(str(f.get("revises") or f.get("name") or src.name))
        hit = None
        if result.get("form") == "revision":  # the worker names the file; code finds it among the live ones
            hit = next((x for x in live if f.get("file_id") and x["file_id"] == f["file_id"]), None)
            hit = hit or next((x for x in live if x["name"] == wanted), None)
        if hit is not None and hit.get("sha256"):
            base = prep.word_bytes(hit["entry"]) if prep is not None and hit["entry"] else None
            if base is None:
                laid = home / "inputs" / "delivered" / hit["name"]
                base = laid.read_bytes() if laid.is_file() else None
            base = base if base is not None and hashlib.sha256(base).hexdigest() == hit["sha256"] else None
            out.append(File(str(src), src.read_bytes(), hit["name"], file_id=hit["file_id"],
                            base_sha256=str(hit["sha256"]), base=base))  # fmt: skip
            continue
        n += 1
        name = f"{title} {stamp}{f' ({n})' if n > 1 else ''}{src.suffix.lower()}"
        out.append(File(str(src), src.read_bytes(), name, folder=folder.folder_name(title, stamp, owed)))
    return out


def _word_findings(name: str, data: bytes) -> list[dict[str, Any]]:
    if not name.lower().endswith(".docx"):
        return []
    if code_checks.paragraphs(data) is None:
        return [{"code": "not_a_word_file", "file": name}]
    found = [("markup_in_text", code_checks.markup_in(data)), ("internal_id_in_text", bool(code_checks.ids_in(data)))]
    return [{"code": c, "file": name} for c, hit in found if hit]


def _conform_findings(f: File, checks: filing_check.Checks) -> list[dict[str, Any]]:
    """A new version whose words are its base's: proven format only, or a finding."""
    if f.base is None or not f.name.lower().endswith(".docx"):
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


@dataclass
class Sources:
    """What a document's values may come from: strict (dates and amounts) and the wider set for numbers and names."""

    strict: list[str]
    wide: list[str]


def _texts(folder: Path) -> list[str]:
    """Every request and firm text in a folder: plain text read as it is, Word files as their shown words."""
    out = []
    for p in sorted(folder.rglob("*")) if folder.is_dir() else []:
        if p.suffix.lower() == ".docx":
            out.append(cited.shown_text(p.read_bytes()))
        elif p.suffix.lower() in (".txt", ".md", ".eml"):
            out.append(p.read_text(encoding="utf-8", errors="replace"))
    return out


def _new_lines(f: File) -> str:
    """A new version's changed lines (all of a new document's): the words the sweep reads."""
    now = cited.shown_text(f.data)
    if f.base is None:
        return now
    was = set(cited.shown_text(f.base).splitlines())
    return "\n".join(line for line in now.splitlines() if line not in was)


def _without(text: str, spans: list[tuple[int, int]]) -> str:
    """``text`` with each span blanked (the same length kept, so other spans still point where they did)."""
    for a, b in spans:
        text = text[:a] + " " * (b - a) + text[b:]
    return text


#: Legal authority, which is no matter fact (the drafting recipe has no rule on it for a new document,
#: jobs/drafting/citations.py: "Legal authority ... is never a FILE cite"): the revise recipe's own citation
#: pattern (changes.py), a parenthetical naming a code section or a reporter, a code or rule section by name, and
#: a case name. Taken out before the sweep reads a number or a name.
_AUTHORITY = re.compile(
    r"\([^()]*(?:§|\bCal\.|\bU\.S\.|\bF\.\s?\d?d|\bS\.\s?Ct\.|\bCACI\b)[^()]*\)"
    r"|\b(?:[A-Z][\w.]*\s+){0,4}(?:Code|Rules?)\b(?:\s+of\s+(?:[A-Z][\w.]*\s*){1,3})?,?\s*(?:§+|sections?|rules?)\s*\d[\w.()-]*"
    r"|\b[A-Z][\w'.&-]*(?:\s+[A-Z][\w'.&-]*){0,4}\s+v\.\s+[A-Z][\w'.&-]*(?:\s+[A-Z][\w'.&-]*){0,4}"
)
_CAPITAL = re.compile(r"\b[A-Z][a-zA-Z'’-]+")


def _names(text: str, revision: bool, ordinary: frozenset[str]) -> set[str]:
    """The names ``text`` uses. A revision's changed lines are read by the revise recipe's own reader
    (changes.py ``names``); a new document by the answer check's rule (answer.py: a capitalised word that does not
    open its sentence), the papers' common words (changes.py) aside."""
    if revision:
        return changes.names(text, ordinary)
    common = changes._COMMON
    out = set()
    for sentence in changes.sentences(text):
        body = sentence.lstrip('"“(')
        out |= {m.group(0) for m in _CAPITAL.finditer(body) if m.start() > 0 and m.group(0).lower() not in common}
    return out


def sweep(name: str, text: str, src: Sources, *, amounts: bool = True, revision: bool = False) -> list[dict[str, Any]]:
    """Every date, amount, number and name ``text`` shows that no source gives: one finding per class."""
    text = changes._CITE.sub(" ", _AUTHORITY.sub(" ", text))
    out = []
    strict, wide = [*src.strict, time.strftime("%B %-d, %Y")], [*src.strict, *src.wide]
    if values.dates_in(text) - set().union(*(values.dates_in(s) for s in strict)):
        out.append({"code": "date_not_cited", "file": name})
    if amounts and demand_checks.amounts(text) - set().union(*(demand_checks.amounts(s) for s in strict)):
        out.append({"code": "amount_not_cited", "file": name})
    money = [m.span() for m in re.finditer(r"\$\s?\d[\d,]*(?:\.\d+)?", text)]
    bare = _without(_without(text, [(a, b) for a, b, _ in values.date_spans(text)]), money)
    numbers = {m.group(0).rstrip(",") for m in changes._NUMBER.finditer(bare)}
    if any(not changes._known(n, *wide) for n in numbers):
        out.append({"code": "number_not_cited", "file": name})
    found = _names(text, revision, changes.openers(*wide))
    if any(not changes._named(n, *wide) for n in found):
        out.append({"code": "name_not_cited", "file": name})
    return out


# -- demand and chronology -------------------------------------------------------------------------------


def _demand_findings(f: File, prep: Prepared, good_bills: list[Any], kept: list[str]) -> list[dict[str, Any]]:
    """Code's total in the letter, every amount one of the bills' or a quoted one, nothing walled, the record."""
    words = code_checks.paragraphs(f.data) if f.name.lower().endswith(".docx") else None
    if words is None:
        return []
    letter = "\n".join(words)
    charges = [{"amount": min(demand_checks.amounts("$" + str(b["amount"]).lstrip("$"))), "agreed": True}
               for b in good_bills if demand_checks.amounts("$" + str(b["amount"]).lstrip("$"))]  # fmt: skip
    out = [
        {"code": str(x["code"]), "file": f.name}
        for x in demand_checks.amount_findings(f.name, letter, charges, "", kept)
    ]
    walled = [n for n, e in prep.files.items() if e.get("walled")]
    found = demand_checks.walled_findings(
        f.name, letter, [prep.text(n) for n in walled], [prep.text(n) for n in prep.files if n not in walled],
        [Path(n).stem for n in prep.files],
    )  # fmt: skip
    out += [{"code": str(x["code"]), "file": f.name} for x in found]
    return out + _record_findings(f.name, letter, prep)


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
        want = str(record.get(key) or "") if isinstance(record, dict) else ""
        got = said.group(1)
        same = values.dates_in(got) == values.dates_in(want) if key == "date_of_loss" else _flat(want) in _flat(got)
        if not want or not same:
            out.append({"code": f"{key}_not_record", "file": name})
    return out


def _chron_rows(f: File, rows: list[Any], columns: list[str]) -> tuple[bytes | None, list[dict[str, Any]]]:
    """The checked rows written into the document's table by the chronology's own writer."""
    made = []
    for r in rows:
        iso = values.date_of(str(r["date"]))
        cells = [values.us_date(iso) if iso else str(r["date"]), str(r.get("provider") or ""), str(r.get("facts") or ""),
                 chron_cites.source_text([{"file": shown(str(r["file"])), "page": int(r["page"])}])]  # fmt: skip
        made.append({"date": iso, "cells": cells})
    try:
        return chron_update.render_new(f.data, columns, made), []
    except chron_table.TableError:
        return None, [{"code": "chronology_table_missing", "file": f.name}]


def _row_facts(rows: list[Any], prep: Prepared, request: list[str]) -> list[dict[str, Any]]:
    """Each row's facts read on its own page: what they state is on that page or in the request."""
    out = []
    for i, r in enumerate(rows):
        page = prep.pages(r["file"])[r["page"] - 1]
        found = sweep(r["file"], str(r.get("facts") or ""), Sources([page, r["quote"], *request], []))
        out += [{"code": x["code"], "row": i, "file": r["file"], "page": r["page"]} for x in found]
    return out


# -- the worker's transcript -----------------------------------------------------------------------------


def _blocks(node: Any) -> Iterator[dict[str, Any]]:
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _blocks(v)
    elif isinstance(node, list):
        for v in node:
            yield from _blocks(v)


def image_findings(home: Path) -> tuple[list[dict[str, Any]], bool]:
    """(an ``image_read`` finding when a worker's transcript holds an image block, whether every transcript was read)."""
    root = Path(os.environ.get(PROJECTS_ENV) or Path.home() / ".claude" / "projects")
    sessions, read_all = set(), True
    for run in sorted((home / "worker-runs").glob("*.json")):
        if run.name.startswith("prepare-"):
            continue
        for line in run.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                sid = json.loads(line).get("session_id") if line.startswith("{") else None
            except ValueError:
                sid = None
            if isinstance(sid, str) and re.fullmatch(r"[\w-]+", sid):
                sessions.add(sid)
    for sid in sorted(sessions):
        found = [*root.glob(f"*/{sid}.jsonl"), *root.glob(f"*/{sid}/**/*.jsonl")]
        read_all &= bool(found)
        for path in found:
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                if '"image"' not in line:
                    continue
                try:
                    if any(b.get("type") == "image" for b in _blocks(json.loads(line))):
                        return [{"code": "image_read"}], read_all
                except ValueError:
                    continue
    return [], read_all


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
    checks = flow.checks_for(pack, home / "inputs" / "examples", str(row.get("document_class") or ""))
    handed = frozenset(f.file_id for f in files if f.file_id) | frozenset(
        x["file_id"] for x in _live(row, prepared(home))
    )
    out = filing_check.check([f.doc(matter) for f in files], matter=matter, handed_files=handed or None, checks=checks)
    held = []
    for f in files:
        ready = filing_check.ready(f.doc(matter), checks).data
        out += _word_findings(f.name, ready) + (_conform_findings(f, checks) if f.file_id else [])
        if not f.file_id and f.name.lower().endswith(".docx") and not checks.examples:
            out.append({"code": "no_library_example", "file": f.name})
        held.append(File(f.src, ready, f.name, f.folder, f.file_id, f.base_sha256, f.base))
    return out, held


def run(home: Path, row: dict[str, Any], result: dict[str, Any], *, pack: str = "law_ca", owed: str = "",
        replay: bool = False) -> Checked:  # fmt: skip
    """Every check on ``result``; ``check.json`` written whatever the answer."""
    prep, lane, skipped = prepared(home), _lane(row), []
    findings: list[dict[str, Any]] = []
    try:
        files = resolve(home, row, result, prep, owed or str(row.get("id") or ""))
    except (OSError, KeyError, TypeError, ValueError):
        files, findings = [], [{"code": "result_file_unreadable"}]
    good: dict[str, list[Any]] = {}
    if prep is None:
        skipped.append("claims")
        if row.get("reason") == REQUEST and row.get("matter_id"):
            findings.append({"code": "not_prepared"})
    else:
        found, good = _cited(result, prep, lane)
        findings += found
        if result.get("form") == "new_document" and not replay and not any(good.get(k) for k in ("claims", "rows")):
            findings.append({"code": "no_claims"})
    if prep is not None and lane == CHRONOLOGY_LANE and good.get("rows") and files:
        built, found = _chron_rows(files[0], good["rows"], list(result.get("columns") or CHRON_COLUMNS))
        findings += found + _row_facts(good["rows"], prep, _texts(home / "inputs" / "request"))
        if built is not None:
            files[0].data = built
    more, files = _file_checks(files, row, pack, home)
    findings += more + (_document_findings(home, files, prep, good, lane, replay) if prep is not None else [])
    images, read_all = image_findings(home)
    findings += images
    skipped += [] if read_all else ["transcript"]
    return _written(home, findings, files, skipped)


def _document_findings(
    home: Path, files: list[File], prep: Prepared, good: dict[str, list[Any]], lane: str, replay: bool
) -> list[dict[str, Any]]:
    """The sweep of every Word file's shown words, each claim's value in the document, and the demand's checks."""
    request = _texts(home / "inputs" / "request")
    claims, bill_list, rows = good.get("claims", []), good.get("bills", []), good.get("rows", [])
    quoted = [str(c[k]) for c in claims for k in ("text", "quote")] + [str(b["quote"]) for b in bill_list]
    quoted += [str(r[k]) for r in rows for k in ("quote", "facts", "provider", "date") if r.get(k)]
    quoted += [prep.text(n) for n in prep.files] if replay else []
    firm = _texts(home / "inputs" / "examples") + _texts(home / "inputs" / "base")
    out, words = [], []
    for f in (f for f in files if f.name.lower().endswith(".docx")):
        base = [cited.shown_text(f.base)] if f.base is not None else []
        src = Sources([*quoted, *request, *base], firm)
        out += sweep(f.name, _new_lines(f), src, amounts=lane != DEMAND_LANE, revision=f.base is not None)
        words.append(cited.shown_text(f.data))
        if lane == DEMAND_LANE:
            out += _demand_findings(f, prep, bill_list, [*[str(c["quote"]) for c in claims], *request])
    out += [{"code": "claim_not_in_document", "claim": i} for i, c in enumerate(claims)
            if words and not any(cited.holds(str(c["text"]), w) for w in words)]  # fmt: skip
    return out


def _written(home: Path, findings: list[dict[str, Any]], files: list[File], skipped: list[str]) -> Checked:
    cleaned = [_clean(f) for f in findings]
    shas = sorted(hashlib.sha256(f.data).hexdigest() for f in files)
    try:
        last = json.loads((home / CHECK_JSON).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        last = {}
    repeat = bool(cleaned) and isinstance(last, dict) and last.get("ok") is False and last.get("findings") == cleaned
    done = Checked(ok=not cleaned, findings=cleaned, skipped=skipped, repeat=repeat)
    doc: dict[str, Any] = {"ok": done.ok, "repeat": repeat, "sha256": shas, "findings": cleaned}
    doc |= {"skipped": skipped} if skipped else {}
    write_whole(home / CHECK_JSON, json.dumps(doc, indent=1))
    if done.ok:
        done.files = _held(home, files)
    return done


def _held(home: Path, files: list[File]) -> list[dict[str, Any]]:
    """Each file's checked bytes in ``<home>/checked/<n>/<its code name>``, as handover_from_worker files them."""
    out = []
    for i, f in enumerate(files):
        path = home / CHECKED / str(i) / f.name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(f.data)
        if f.file_id:
            out.append({"path": str(path), "file_id": f.file_id, "base_sha256": f.base_sha256})
        else:
            out.append({"path": str(path), "name": f.name, "folder_name": f.folder})
    return out


# -- the $0 replay over past documents -------------------------------------------------------------------


def replay(folder: Path, lane: str = "", klass: str = "", pack: str = "law_ca") -> dict[str, Any]:
    """The check over each past document in ``folder/documents``: counts only."""
    counts: dict[str, int] = {}
    documents = (
        sorted(p for p in (folder / "documents").iterdir() if p.is_file()) if (folder / "documents").is_dir() else []
    )
    refused = 0
    for doc in documents:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            for part in (PREPARED, "inputs"):
                if (folder / part).is_dir():
                    shutil.copytree(folder / part, home / part)
            result = {"form": "new_document", "files": [{"path": str(doc), "name": doc.name}]}
            row = {"id": "replay", "matter_id": "replay", "reason": "replay", "document_class": klass,
                   "envelope": {"lane": lane}}  # fmt: skip
            got = run(home, row, result, pack=pack, owed="replay", replay=True)
        refused += 0 if got.ok else 1
        for code in {f["code"] for f in got.findings}:
            counts[code] = counts.get(code, 0) + 1
    return {"documents": len(documents), "refused": refused, "codes": dict(sorted(counts.items()))}


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.result_check")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("replay")
    r.add_argument("dir")
    r.add_argument("--lane", default="")
    r.add_argument("--class", dest="klass", default="")
    r.add_argument("--pack", default="law_ca")
    a = ap.parse_args(argv)
    got = replay(Path(a.dir), a.lane, a.klass, a.pack)
    print(f"documents {got['documents']} refused {got['refused']}")
    for code, n in got["codes"].items():
        print(f"{code} {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["CHECK_JSON", "CHECKED", "Checked", "File", "Prepared", "cite_findings", "prepared", "replay", "run"]
