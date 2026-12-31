"""CHECK, the third of the job runner's four steps: code's checks on a worker's result before anything is held.

Called first thing in handover_from_worker ``stage_result``, the only way a ``staged/`` folder is made, so a
staged result proves this check passed. It writes ``<home>/check.json`` every time:
``{"ok", "repeat", "sha256": [the sorted sha256 of every file checked, the bytes that are held], "findings":
[{"code", "fixable", "file"?, "part"?, "paragraph"?, "claim"?, "bill"?, "row"?, "page"?,
"reference"?, "differences"?: [...], "section"?, "table"?, "who"?, "what"?, "at"?: [...], "signer"?, "was"?, "say"?}],
"notes": [...], "skipped"?: [...], "structure_seen"?: {digest: n}}``, every key but ``skipped`` and
``structure_seen`` always written. Codes, names, parts and paragraph numbers only,
never matter text. A finding refuses; a note (a name or number no matter source gives, or one only in the firm's
examples) is for the lead to judge and never refuses. ``fixable: false`` marks what the lead cannot fix
(``check_unavailable``, ``check_crashed``, and ``chronology_not_measured`` once no recipe run can bring a measured one;
bin/ops-monitor hands only that last to SMD, with one page; a crashed or unavailable check resumes the lead). ``repeat``: every finding's code and paragraph were in the last failed check, so the
agent ends the row rather than send it back again; except that a repeat whose findings are all ``format_differs``
passes, those findings kept as notes for the agent to judge (a good document costs one more worker pass at most); beside
another finding it is a note too, and only the other refuses. Each
``format_differs`` names its ``differences`` from one example (result_format.py); table rows on no
rendered page among them; the example missing is a note. A drafted document's sections and tables are compared
with the firm's base and examples of its kind (result_structure.py): a difference two or more papers agree on refuses
by its own code, one a single paper shows is a ``format_differs`` line (part ``structure``). A refusal by a structure
code found again unchanged (the same file, code, section and table: ``structure_seen``, a count per finding carried from
the last check, held at 3 so the same check writes the same check.json) refuses twice, then passes as the note
``structure_passed_over`` (``was``: its code); a crashed check keeps the count. Where the checking agent runs (check_questions
``mode`` is ``agent``) this code check is skipped: its structure question (structure_question.py) judges it.

THE LEAD NAMES WHAT IS FILED. Each file keeps its own name, type and folder (a folder not given is code's,
tasks/drafting/folder.py). A new version's base is the live file's own bytes, by the file id the lead names: the copy
``row_tools fetch`` laid out (``case-files/files/<file id> <name>``), else prepare's live Word file or the row's delivered
copy, and never one fetched after the work began (revision_base ``begun_from``); its name is the live file's, so a copy the
attorney renamed or edited is revised as it is; its ``base_sha256`` is those bytes' and the finish files nothing if the live file changed since (finish_from ``revised_changed``).

Each check is an existing one, never a copy:

* every file, through the shared check before filing (records_contract.filing_check ``check``, the hand-over's
  parts from packs.general.handed.flow ``checks_for``) on the filing scrub's bytes, which are the bytes held. Word
  files only: their markup and our ids in the words (documents/code_checks), a .docx that is no Word file, and no
  full Social Security number in their words. Any other file is filed as the lead made it; a full number in a PDF's
  text, a sheet or a text file is the note ``ssn_in_file``, for the lead to judge.
* every claim (``claims: [{"text", "file", "page", "quote"}]``) and bill: not walled, on a page its
  file has, its quote on that page (records_contract.order ``on_page``) wherever a page text was saved, by prepare or
  by ``row_tools read`` (``pages/<file id>/<n>.txt``, the file named by its name or id); a quote on a page no route
  saved is the note ``quote_unchecked``, never a refusal. Its value is in its quote (documents/cited ``holds``; a
  bill's amount in cents). Each claim's value is in the Word document.
* the lead's reply (``message``): no full Social Security number, and every file filed named in it, each missing
  one by name (``reply_misses_file``): a filed document is never left unannounced. Where the checking agent is on,
  it reads the reply for any sentence that asks the person for something (reply_question.py, ``reply_asks``), and
  a reply with no clean read of its exact text waits as the facts do (``reply_not_read``), then is sent unread
  (the note ``reply_unread``).
* with prepare's matter (prepared/READY), the document itself and the answer, part by part (result_sweep.py): a
  revision only on its changed paragraphs, and a base paragraph it drops that the request does not name is the note
  ``base_text_removed``; no run of words from a walled file (demand/checks ``walled_findings``).
* a revision whose body's words are the live file's (look_only.py): refused when nothing in it differs; else the lead
  is told once, in a line, what differs beyond the look, and the same version sent again passes.
* demand: the bills checked like claims, none twice; code's total in the letter and every amount the letter states
  one of theirs, a quoted one (a law claim's too, result_law.py), one file's bills added up, or a declared ``sums``
  entry that holds (``amount_findings``, ``sum_findings``); the claim number, insurer and
  date of loss equal prepared/record.json's, or where the record has none, stated in a document the wall kept.
* every Word file, for another attorney's full name, bar number or email, and the phone or initials an example it could
  have been copied from has as theirs (attorney_marks.py): one note for each attorney, for the lead to judge.
* every PDF and Word file, page by page: no labelled page of another person, and a patient of record the lead named
  is named in the reply (exhibit_check.py).
* a chronology (a new Word file of a medical chronology row, or one in the short form): only a finished recipe run's
  output whose record shows the bar MET, the lead's corrections swept as a revision's are against the run's file
  (result_bar.py: ``chronology_not_measured``, ``chronology_not_the_measured``); a small correction of a delivered chronology is exempt, a rehearsal's is a note.
* last, only when nothing above refuses and the workspace switches it on (workspaces.json ``monitor.verify``): each
  factual statement of each Word file read against the page it rests on by readers that did not write it
  (result_verify.py): ``fact_differs_from_page`` (both readers find the cited page says otherwise) and
  ``facts_not_verified`` (``fixable: false``: no reading could be had yet; it waits 40 minutes at most). A fault in the reader itself is
  the note ``verify_crashed`` with ``verify`` skipped, never a refusal. Off, in a replay or a rehearsal it adds nothing.
What the lead read, and how, is the lead's; a document needs no library example to be checked.

    python -m document_deliverables.support.result_check replay <dir> [--lane L] [--class C]

runs the check at $0 over ``<dir>/documents/*`` with ``<dir>/prepared`` and ``<dir>/inputs`` (the whole matter's
pages as sources, since a past document has no claims) and prints counts only.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, NamedTuple

from records_contract import file_marks, filing_check, first_copy, hidden

from packs.general.handed import flow
from packs.law_ca.chronology import values
from packs.law_ca.demand import checks as demand_checks
from packs.law_ca.documents import code_checks
from document_deliverables.support import (
    attorney_marks, exhibit_check, library_lead, result_bar, result_format, result_structure,
)  # fmt: skip
from document_deliverables.support import result_sweep as rs
from document_deliverables.support.result_cites import _HEAD, Saved, cite_findings
from document_deliverables.support.result_sums import PAID, SUMS, file_sums, sum_findings
from document_deliverables.support.row_home import CASE_FILES, File, row_kind
from document_deliverables.support.lead_seat import MESSAGE
from workspace_broker.note_identifiers import _SSN_RE as _SSN  # the seat's own full-number pattern, one home
from document_deliverables.support.seat_home import write_whole
from document_deliverables.support import (
    check_questions, check_refuse, fetched_pages, look_only, result_preferences, verify_gate,
)  # fmt: skip
from document_deliverables.support import lead_says, matter_copies, reply_question, revision_base
from document_deliverables.support.result_drafts import filed_as_new, word

CHECK_JSON, PREPARED, READY, CHECKED = "check.json", "prepared", "READY", "checked"
DEMAND_WORK_KIND, CHRONOLOGY_WORK_KIND = "demand", "medchron"
UNFIXABLE = frozenset({"check_unavailable", "check_crashed"})
FORMS = frozenset({"new_document", "revision", "answer"})
FORMAT_DIFFERS = result_format.FORMAT_DIFFERS
#: Only where the document's own name gives none: each lane's document title.
WORK_KIND_TITLES = {DEMAND_WORK_KIND: "Demand Letter", CHRONOLOGY_WORK_KIND: "Medical Chronology"}
#: The lists of result.json the check reads each entry of against its file: (key, kind, the field holding the
#: value). Whoever writes result.json by hand must know each: no brief names them since 2026-12-24.
AMOUNT = demand_checks.AMOUNT_NOT_ADMITTED
#: What a lead is told to change for a refused amount: the lists it reads amounts from are CITED.
AMOUNT_SAY = (
    'Each dollar amount must be a charge listed in result.json "bills" (amount, file, page, quote, from the bill '
    'that prints it), one bill file\'s charges added up, all the bills added up, a sum declared in "sums" '
    "(amount, the bills it adds and those it takes off, by their place in bills), or an amount a claim's quote prints "
    "(a figure the law fixes: a claim with the official law page's url and quote). List the charges; an amount none "
    "of those gives is taken out or quoted from the document that prints it."
)
CITED = (("claims", "claim", "text"), ("bills", "bill", "amount"))
_KEYS = ("code", "class", "file", "url", "part", "paragraph", "claim", "bill", "sum", "row", "answer", "page",
         "reference", "differences", "section", "table", "who", "what", "at", "signer", "was", "slot", "say")  # fmt: skip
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
    lines: list[str] = field(default_factory=list)  # printed for the lead, kept nowhere
    carried: list[dict[str, Any]] = field(default_factory=list)  # filed already by a finish cut short (matter_copies)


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


# -- what is cited: claims, bills ------------------------------------------------------------------


# -- the files, named and resolved by code ---------------------------------------------------------------


class Look(NamedTuple):
    """A filed file for the lead to look at, and the finished example it was compared with."""

    name: str
    data: bytes
    example: bytes | None
    against: str = ""  # that example's name, by its slot


def _folder_module() -> Any:
    """tasks/drafting/folder.py, the one home of a delivery's folder and each class's title (it imports nothing)."""
    return exhibit_check.tasks_module("drafting/folder.py")


def _title(row: dict[str, Any], name: str) -> str:
    """The folder's title when the lead names none: the document's own name with its dates and numbers taken off
    (an example's file name is another matter's), else code's for the row."""
    title = re.sub(r"[\d()._-]+", " ", re.sub(r"\b\d{1,2}[-./]\d{1,2}[-./]\d{2,4}\b", " ", Path(name).stem))
    if len(title := " ".join(title.split())) >= 4:
        return title
    klass = str(row.get("document_class") or "")
    return WORK_KIND_TITLES.get(_work_kind(row)) or _folder_module().TITLES.get(klass, "Document")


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
        if e.get("file_id") and prep is not None:
            data = prep.word_bytes(e)
            out[str(e["file_id"])] = {"name": shown(str(e["name"])), "data": data}
    fetched = home / CASE_FILES / "files"
    for p in sorted(fetched.iterdir()) if fetched.is_dir() else []:
        fid, _, name = p.name.partition(" ")
        if name and p.is_file():
            out[fid] = {"name": name, "path": p, "fetched": True}
    for fid, x in out.items():
        data = x.pop("data", None)
        path = x.pop("path", None)
        data = data if data is not None else (path.read_bytes() if path is not None and path.is_file() else None)
        x.update(file_id=fid, data=data, sha256=hashlib.sha256(data).hexdigest() if data is not None else "")
    return list(out.values())


def laid(home: Path, row: dict[str, Any]) -> dict[str, str]:
    """The sha256 of each copy of a live file here now, by the file's id."""
    return {x["file_id"]: x["sha256"] for x in _live(home, row, prepared(home))}


def typed(name: str, made: str) -> str:
    """A file's name with the kind of file it is: the practice system lists names without their extension, and
    a file named without it is neither checked as a Word file nor filed as a version of one (2026-12-18)."""
    ext = Path(made).suffix
    return name if not ext or name.lower().endswith(ext.lower()) else name + ext


def resolve(
    home: Path, row: dict[str, Any], result: dict[str, Any], prep: Prepared | None, owed: str, replay: bool = False
) -> tuple[list[File], list[dict[str, Any]]]:
    """Every file of the result, under the lead's own name, type and folder; a revision's base the live copy's
    bytes by the file id the lead names, its name the live file's (a copy the attorney renamed keeps its name). One
    made from an older copy is refused (revision_base ``start_over`` is its caller's). Nothing here is changed."""
    folder = _folder_module()
    stamp, live = folder.date_stamp(time.localtime()), _live(home, row, prep)
    out, findings = [], []
    for f in result.get("files") or []:
        src, task = Path(str(f["path"])), str(f.get("task") or "")  # which task of the request, for result_bar
        if revision_base.revises(result, f):
            hit = revision_base.target(f, live)
            if isinstance(hit, dict) and not revision_base.begun_from(home, f, hit, replay):
                hit = revision_base.NOT_LIVE
            elif hit == revision_base.NOT_FETCHED and not replay:
                # To be done again: a stop before that refusal was saved must not make it "fetch it first".
                marked = first_copy.marked(home, str(f.get("file_id") or ""))
                hit = revision_base.NOT_LIVE if marked else hit
            if isinstance(hit, str):
                findings.append({"code": hit, "file": src.name})
                continue
            out.append(File(str(src), src.read_bytes(), typed(hit["name"], src.name), file_id=hit["file_id"],
                            base_sha256=hit["sha256"], base=hit["data"], task=task))  # fmt: skip
            continue
        name = typed(shown(str(f.get("name") or "")) or src.name, src.name)  # as it is saved, so every check sees it
        if (again := filed_as_new(name, home, live)) is not None:
            findings.append(again)
            continue
        given = str(f.get("folder_name") or "").strip() or folder.folder_name(_title(row, name), stamp, owed)
        out.append(File(str(src), src.read_bytes(), name, folder=given, task=task))
    return out, findings


def _plain(f: File, texts: exhibit_check.Texts) -> str:
    """A file's words: a Word file's paragraphs, a PDF's text layer (read once in the run), any other file's bytes."""
    if word(f.name):
        return rs.text_of(f.data)
    if not f.name.lower().endswith(".pdf"):
        return f.data.decode("utf-8", "replace")
    return "\n".join(texts.of(f.data) or [])  # a PDF code cannot read has no words to look in


def _word_findings(name: str, data: bytes) -> list[dict[str, Any]]:
    if code_checks.paragraphs(data) is None:
        return [{"code": "not_a_word_file", "file": name}]
    found = [("markup_in_text", code_checks.markup_in(data)), ("internal_id_in_text", bool(code_checks.ids_in(data)))]
    return [{"code": c, "file": name} for c, hit in found if hit]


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


def _changed(f: File, base: bytes | None = None) -> tuple[list[rs.Paragraph], list[dict[str, Any]]]:
    """(the paragraphs the sweep reads: a new version's changed ones, all of a new document's; a base paragraph
    the new version drops, by its number). ``base``: what the file was made from (the live file, or the measured
    recipe run's file), else the file's own base."""
    now = rs.paragraphs(f.data) or []
    base = f.base if base is None else base
    if base is None:
        return now, []
    was = rs.paragraphs(base) or []
    have, had = {(p.part, _flat(p.text)) for p in now}, {(p.part, _flat(p.text)) for p in was}
    dropped = [{"part": p.part, "paragraph": p.n, "text": p.text} for p in was
               if _flat(p.text) and (p.part, _flat(p.text)) not in have]  # fmt: skip
    return [p for p in now if (p.part, _flat(p.text)) not in had], dropped


def _stated(key: str, got: str, texts: list[str]) -> bool:
    """Whether a kept document states the letter's value for ``key``: a date among its dates, any other value as
    whole words of its flattened text."""
    if key == "date_of_loss":
        first = values.dates_listed(got)[:1]
        return bool(first) and any(set(first) <= values.dates_in(t) for t in texts)
    words = _flat(got)
    if not words:
        return False
    whole = re.compile(rf"(?<![a-z0-9-]){re.escape(words)}(?![a-z0-9-])")
    return any(whole.search(_flat(t)) for t in texts)


def _record_findings(name: str, letter: str, prep: Prepared) -> list[dict[str, Any]]:
    """The claim number, insurer and date of loss the letter states, each equal to the matter record's; where the
    record has no value for one, the letter's must be stated in a document the wall kept (an insurer's own email
    gives the claim number the record lacks), and a value in neither is refused."""
    try:
        record = json.loads((prep.folder / "record.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        record = {}
    out, kept = [], None
    for key, pattern in _RECORD.items():
        said = pattern.search(letter)
        if said is None:
            continue
        want, got = (str(record.get(key) or "") if isinstance(record, dict) else ""), said.group(1)
        if not _flat(want):
            kept = prep.kept_text() if kept is None else kept
            same = _stated(key, got, kept)
        elif key == "date_of_loss":
            first = values.dates_listed(got)[:1]
            same = bool(first) and set(first) == values.dates_in(want)
        else:
            same = _flat(want) in _flat(got) or _flat(got) in _flat(want)
        if not same:
            out.append({"code": f"{key}_not_record", "file": name})
    return out


# -- the check -------------------------------------------------------------------------------------------


def _work_kind(row: dict[str, Any]) -> str:
    return str((row.get("envelope") or {}).get("work_kind") or "")


def _clean(f: dict[str, Any]) -> dict[str, Any]:
    fixable = f["code"] not in UNFIXABLE and f.get("fixable") is not False  # a check may know the lead cannot fix it
    return lead_says.said({**{k: f[k] for k in _KEYS if f.get(k) not in (None, "")}, "fixable": fixable})


def _cited(
    result: dict[str, Any], saved: Saved
) -> tuple[list[dict[str, Any]], dict[str, list[Any]], list[dict[str, Any]]]:
    """Every claim and bill checked on its page: (findings, the ones that passed by key, notes)."""
    findings: list[dict[str, Any]] = []
    notes: list[dict[str, Any]] = []
    good: dict[str, list[Any]] = {}
    for key, kind, value in CITED:
        if key in result:
            found, good[key], noted = cite_findings(result.get(key, []), saved, kind, value)
            findings, notes = findings + found, notes + noted
    return findings, good, notes


def _as_a_save_leaves_it(row: dict[str, Any]) -> Callable[[bytes], bytes]:
    """What a save on this row's matter does to a live file, so a new version is told only of its own changes."""
    matter = str(row.get("matter_id") or "")
    return lambda live: file_marks.scrub(hidden.as_saved(live, matter, new=False))


def _file_checks(
    files: list[File],
    row: dict[str, Any],
    pack: str,
    home: Path,
    examples: dict[bytes, result_format.Near] | None = None,
    result: dict[str, Any] | None = None,
    seen: dict[str, int] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[File]]:
    """The shared check on every file, and the Word checks on its ready bytes, what differs from the firm's example
    named and its tables read off the rendered pages (result_format.py), and its sections and tables
    (result_structure.py; ``seen`` filled with each structure refusal's count for check.json): (findings, notes, the
    files as held)."""
    matter = str(row.get("matter_id") or "")
    checks = flow.checks_for(pack, result_format.examples_dirs(home, row), row_kind(row))
    handed = frozenset(f.file_id for f in files if f.file_id) | frozenset(
        x["file_id"] for x in _live(home, row, prepared(home))
    )
    out = filing_check.check([f.doc(matter) for f in files], matter=matter, handed_files=handed or None, checks=checks)
    held = []
    for f in files:
        kept = File(f.src, filing_check.ready(f.doc(matter), checks).data, f.name, f.folder, f.file_id,
                    f.base_sha256, f.base, f.task)  # fmt: skip
        if word(f.name):  # Word checks on Word files only: any other file is filed as the lead made it
            out += _word_findings(f.name, kept.data)
        held.append(kept)
    made = [(f.name, f.data, f.base) for f in held if word(f.name)]
    out, notes = result_format.named(home, row, made, out, examples=examples)
    new = [(f.name, Path(f.src)) for f in held if word(f.name) and not f.file_id]
    out += result_format.voice_findings(home, row, new)
    whose, unread = library_lead.whose_findings(home, row, [name for name, _src in new])  # whose examples stand
    if check_questions.mode() == check_questions.AGENT:  # the checking agent's reader judges structure there
        return out + whose, notes + unread, held
    shaped = result_structure.findings(home, row, made, result or {})
    refused, over, counted = result_structure.passed_over(home / CHECK_JSON, shaped.findings)
    (seen if seen is not None else {}).update(counted)
    said = notes + unread + shaped.notes + over  # a paper with no slot of its own is said once by both checks
    return out + whose + refused, [n for i, n in enumerate(said) if n not in said[:i]], held


def _bar(home: Path, row: dict[str, Any], result: dict[str, Any], files: list[File], replay: bool) -> Any:
    """The bar of a request that asks for a chronology, held to every file whichever task it names: a chronology handed
    back under another task's id is one all the same. Only a result that says what it left out (``left``) may bring none,
    and the bar is then said to be skipped."""
    held = result_bar.check(home, row, result, [replace(f, task="") for f in files], replay=replay)
    if held[0] and str(result.get("left") or "").strip():
        found, notes, bases, _skipped = result_bar.check(home, row, result, files, replay=replay)
        return held if found else (found, notes, bases, True)
    return held


def run(home: Path, row: dict[str, Any], result: dict[str, Any], *, pack: str = "law_ca", owed: str = "",
        replay: bool = False, looks: list[Look] | None = None,
        fetch: Callable[[str], str] | None = None, seat: matter_copies.SeatCall | None = None) -> Checked:  # fmt: skip
    """Every check on ``result``; ``check.json`` written whatever the answer. ``looks``: where the lead's own check
    asks for each file it read, to draw its pages (page_pairs.py); filing's does not. ``fetch``: how a law page a
    claim cites is read (result_law.py; the network unless given). ``seat``: the matter's files are read through it
    (matter_copies.py): a new file the matter holds is refused, a file a filing cut short filed is carried, not held
    again."""
    prep, skipped = prepared(home), []
    findings: list[dict[str, Any]] = []
    form = result.get("form")
    if form not in FORMS:
        findings.append({"code": "form_unknown"})
    # What the seat would refuse once the finish has begun, refused here before anything is filed: an answer files
    # nothing, and a file needs the row's case (row_tools cases, then matter).
    if form == "answer" and result.get("files"):
        findings.append({"code": "answer_files_nothing"})
    if result.get("files") and not row.get("matter_id"):
        findings.append({"code": "no_case_set_it_first_with_row_tools_matter"})
    try:
        files, found = resolve(home, row, result, prep, owed or str(row.get("id") or ""), replay)
        findings += found
        if not replay:
            revision_base.start_over(home, result, _live(home, row, prep), found)
    except (OSError, KeyError, TypeError, ValueError):
        files, findings = [], [*findings, {"code": "result_file_unreadable"}]
    if not replay:  # the pages the lead cited from fetched files, read as row_tools read reads them (fetched_pages)
        with contextlib.suppress(OSError):
            fetched_pages.lay_cited(home, result, prep)
    saved = Saved(home, prep, fetch)
    for f in files:
        if f.name.lower().endswith(".pdf"):
            saved.name_filed(f.name, f.data)
    found, good, notes = _cited(result, saved)
    more, good[SUMS], good[PAID] = sum_findings(result, good.get("bills", []))
    findings += more
    # Every PDF and Word file filed: no labelled page of another person.
    texts = exhibit_check.Texts()  # each filed PDF's pages read once in this run, by every rule that reads them
    more, noted = exhibit_check.check(home, files, result, saved, texts)
    findings, notes = findings + more, notes + noted
    findings += found + message_findings(str(result.get(MESSAGE) or ""), [f.name for f in files])
    examples: dict[bytes, result_format.Near] = {}
    seen: dict[str, int] = {}
    raw, (more, noted, files) = files, _file_checks(files, row, pack, home, examples, result, seen)
    files, copied, unproven, carried = matter_copies.keep_each(raw, files, seat, row, home)
    more, noted = more + copied, noted + unproven
    if looks is not None:
        for f in files:
            near = examples.get(f.data)
            looks.append(Look(f.name, f.data, near.example, near.name) if near else Look(f.name, f.data, None))
    findings, notes = findings + more, notes + noted
    # A chronology is staged only as a finished recipe run's measured output, corrected (result_bar.py).
    more, noted, bar_bases, bar_skipped = _bar(home, row, result, files, replay)
    findings, notes, skipped = findings + more, notes + noted, skipped + (["chronology_bar"] if bar_skipped else [])
    # A full number in a Word file is refused; in a PDF, sheet or text the lead filed as it is (a record may carry
    # one the firm keeps), it is noted for the lead to judge.
    hits = [f for f in files if _SSN.search(_plain(f, texts))]
    findings += [{"code": "ssn_in_file", "file": f.name} for f in hits if word(f.name)]
    notes += [{"code": "ssn_in_file", "file": f.name} for f in hits if not word(f.name)]
    marked, lines = attorney_marks.look(home, row, [(f.name, f.data) for f in files if word(f.name)])
    notes += marked + result_preferences.checked(home, result)  # the signer's own sentences only; never refuses
    revised = [(f.name, f.data, f.base) for f in files if word(f.name) and f.file_id and f.base is not None]
    found, noted = look_only.findings(home / CHECK_JSON, revised, _as_a_save_leaves_it(row))
    findings, notes = findings + found, notes + noted
    if prep is not None:
        found, noted = _document_findings(home, files, prep, good, row, result, replay, bar_bases)
        findings, notes = findings + found, notes + noted
    else:
        skipped.append("document_sweep")
    # The read is asked on what will refuse, decided once (check_refuse.py): a repeated format finding about to pass
    # as a note never keeps the facts from being read.
    every = [_clean(f) for f in findings]
    refusing, passed = check_refuse.decide(home / CHECK_JSON, every)
    answer, units = None, 0
    if check_refuse.asks(refusing):
        answer, units = verify_gate.read(home, row, result, files, saved, good, bar_bases, replay)
        found, noted, unread = answer
        found = [_clean(f) for f in found]
        every, refusing, notes, skipped = every + found, refusing + found, notes + noted, skipped + unread
    # A reply with no clean read waits as the facts do, then goes unread; one read as asking never goes (reply_question).
    if not refusing and not replay:
        found, notes = reply_question.guard(home, row, result, notes)
        every, refusing = every + [_clean(f) for f in found], refusing + [_clean(f) for f in found]
    ctx = check_refuse.Ctx(home, row, result, files, saved, good, bar_bases or {})
    noted, unread = check_refuse.not_read(answer, units, refusing, ctx, replay)
    notes, skipped = notes + noted + passed, skipped + [s for s in unread if s not in skipped]
    done = _written(home, refusing, notes, files, skipped, seen, check_refuse.repeat(home / CHECK_JSON, every))
    done.lines, done.carried = lines, carried
    return done


def _sources(home: Path, row: dict[str, Any], prep: Prepared, good: dict[str, list[Any]], replay: bool) -> rs.Sources:
    claims, bill_list = good.get("claims", []), good.get("bills", [])
    quoted = [str(c[k]) for c in claims for k in ("text", "quote")] + [str(b["quote"]) for b in bill_list]
    record = prep.folder / "record.json"
    matter = [*prep.kept_text(), *([record.read_text(encoding="utf-8")] if record.is_file() else [])]
    examples = [rs.text_of(p.read_bytes()) for p in result_format.examples(home, row)]
    cited_cents = [c for x in [*claims, *bill_list] for c in rs.cents(str(x.get("text") or x.get("amount") or ""))]
    return rs.Sources(
        [*quoted, *_texts(home / "inputs" / "request"), *(prep.kept_text() if replay else [])], matter,
        [*examples, *_texts(home / "inputs" / "base")], examples, cited_cents, rs.firm_today(prep.timezone),
    )  # fmt: skip


def _document_findings(
    home: Path, files: list[File], prep: Prepared, good: dict[str, list[Any]], row: dict[str, Any],
    result: dict[str, Any], replay: bool, bar_bases: dict[str, bytes] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:  # fmt: skip
    """The sweep of every file's paragraphs and of the answer, each claim's value in the document, nothing walled,
    what a revision dropped, and the demand's checks: (findings, notes). A chronology the bar matched to a measured
    recipe run (``bar_bases``, result_bar.py) is swept on the paragraphs the lead changed from the run's file."""
    demand, src = _work_kind(row) == DEMAND_WORK_KIND, _sources(home, row, prep, good, replay)
    request = _texts(home / "inputs" / "request")
    claims, bill_list = good.get("claims", []), good.get("bills", [])
    walled = [prep.text(n) for n in prep.files if prep.walled(n)]
    out, notes = [], []
    for f in files:
        was = f.base if f.base is not None else (bar_bases or {}).get(f.src)
        paras, dropped = _changed(f, was)
        base = rs.Sources([*src.strict, rs.text_of(was)], src.matter, src.firm, src.examples, src.cited_cents,
                          src.today) if was is not None else src  # fmt: skip
        found, noted = rs.sweep({"file": f.name}, paras, base, amounts=not demand)
        out, notes = out + found, notes + noted
        asked = _flat(" ".join(request))
        notes += [{"code": "base_text_removed", "file": f.name, "part": d["part"], "paragraph": d["paragraph"]}
                for d in dropped if _flat(d["text"]) not in asked]  # fmt: skip
        letter = rs.text_of(f.data)
        found = demand_checks.walled_findings(
            f.name, letter, walled, prep.kept_text(), [Path(n).stem for n in prep.files]
        )
        out += [{"code": str(x["code"]), "file": f.name} for x in found]
        if demand and word(f.name):  # the letters drafted; an exhibit is a copy of a source as it is
            paid = good.get(PAID, [])
            charged = [b for b in bill_list if not any(b is p for p in paid)]  # a payment taken off is no charge
            charges = [
                {"amount": min(c), "agreed": True} for b in charged if (c := rs.cents("$" + b["amount"].lstrip("$")))
            ]
            taken = {min(c) for b in paid if (c := rs.cents("$" + b["amount"].lstrip("$")))}
            found = demand_checks.amount_findings(
                f.name,
                letter,
                charges,
                "",
                [*[str(c["quote"]) for c in claims], *request],
                sums=file_sums(charged) | set(good.get(SUMS, [])) | taken,
            )
            # The stray amounts first, so the lead knows which, then what to change (AMOUNT_SAY).
            out += [{"code": str(x["code"]), "file": f.name, "say": f"{x['say'].split('. ')[0]}. {AMOUNT_SAY}"}
                    for x in found if x["code"] == AMOUNT]  # fmt: skip
            out += [{"code": str(x["code"]), "file": f.name} for x in found if x["code"] != AMOUNT]
            out += _record_findings(f.name, letter, prep)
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


def _written(home: Path, refusing: list[dict[str, Any]], notes: list[dict[str, Any]], files: list[File],
             skipped: list[str], counted: dict[str, int] | None = None, repeat: bool = False) -> Checked:  # fmt: skip
    """check.json as run decided it: ``refusing`` are the findings that refuse (check_refuse ``decide``), never
    filtered again here, so what the read was asked on and what is written cannot disagree."""
    shas = sorted(hashlib.sha256(f.data).hexdigest() for f in files)
    kept_notes = [lead_says.said({k: n[k] for k in _KEYS if n.get(k) not in (None, "")}) for n in notes]
    done = Checked(ok=not refusing, findings=refusing, skipped=skipped, repeat=repeat, notes=kept_notes)
    doc: dict[str, Any] = {"ok": done.ok, "repeat": repeat, "sha256": shas, "findings": refusing, "notes": kept_notes}
    doc |= {"skipped": skipped} if skipped else {}
    doc |= {"structure_seen": counted} if counted else {}
    write_whole(home / CHECK_JSON, json.dumps(doc, indent=1))
    if done.ok:
        done.files = _held(home, files)
    return done


def crashed(home: Path) -> None:
    """check.json when the check or the staging raised: failed, and not the worker's to fix."""
    found = [lead_says.said({"code": "check_crashed", "fixable": False})]
    doc = {"ok": False, "repeat": False, "sha256": [], "findings": found, "notes": []}
    kept = result_structure.last(home / CHECK_JSON).get("structure_seen")
    doc |= {"structure_seen": kept} if isinstance(kept, dict) and kept else {}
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
    ap = argparse.ArgumentParser(prog="python -m document_deliverables.support.result_check")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("replay")
    r.add_argument("dir")
    r.add_argument("--work-kind", "--lane", default="")
    r.add_argument("--class", dest="klass", default="")
    r.add_argument("--pack", default="law_ca")
    a = ap.parse_args(argv)
    from document_deliverables.support.result_replay import replay

    got = replay(Path(a.dir), a.work_kind, a.klass, a.pack)
    print(f"documents {got['documents']} refused {got['refused']} crashed {got['crashed']}")
    for code, n in got["codes"].items():
        print(f"{code} {n}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["CHECK_JSON", "CHECKED", "Checked", "File", "Prepared", "Saved", "cite_findings", "crashed", "message_findings",
           "prepared", "run"]  # fmt: skip
