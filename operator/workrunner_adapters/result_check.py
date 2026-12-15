"""CHECK, the third of the job runner's four steps: code's checks on a worker's result before anything is held.

Called first thing in handover_from_worker ``stage_result``; that is the only way a ``staged/`` folder is made,
so a staged result proves this check passed. It writes ``<home>/check.json`` every time,
``{"ok", "findings": [{"code", "file"?, "claim"?, "page"?}], "skipped"?: [...]}``: codes, names and indexes
only, never matter text. Each part is an existing check, never a copy:

* every file, all kinds: the one shared check before filing (records_contract.filing_check ``check``) with the
  hand-over's parts (packs.general.handover.flow ``checks_for``): the firm's format against inputs/examples, no
  mark of ours, the right matter, and a new version names only a file the row was handed. Every part reads the
  filing scrub's bytes (filing_check ``ready``), and those are the bytes held, never the raw ones. Plus Word
  markup and our own ids in the visible words (documents/code_checks ``markup_in``, ``ids_in``). A file named
  .docx that is not a readable Word file is a finding: the format check alone is silent on one. A new Word
  document with no firm example to measure it by is a finding too (``no_library_example``, as the general
  kind's gather holds it).
* every claim, all kinds (result.json ``claims``: ``[{"text", "file", "page", "quote"}]``): its file and page
  are in prepared/index.json, its quote is on that page of prepared/text (records_contract.order ``on_page``,
  the one quote check), and its value is in its own quote (documents/cited ``holds``). A new document with no
  claim at all is a finding.
* a revision whose words are the delivered file's words (format only): packs.general.handover.conform
  ``prove_conform`` against the delivered bytes it names by ``base_sha256``.
* demand (the row's lane ``demand``): demand/checks ``amount_findings``, every amount the letter states held
  to the amounts the confirmed claims quote (and their sum).
* chronology: every cite is a file and a page of index.json (the claim check above, for every kind).

A row with no prepared/READY (a reason other than a request, or a request with no matter) runs the file checks
only; the claim check is skipped and ``check.json`` says so. A request row on a matter that has no READY is a
finding (``not_prepared``): the worker had no prepared pages to cite, so nothing it says can be checked.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from records_contract import filing_check
from records_contract.order import on_page

from packs.general.handover import conform, flow
from packs.law_ca import wordxml
from packs.law_ca.demand import bills
from packs.law_ca.demand import checks as demand_checks
from packs.law_ca.documents import cited, code_checks
from workrunner_adapters.seat_home import write_whole
from workrunner_adapters.seat_revise import KEPT

CHECK_JSON = "check.json"
PREPARED = "prepared"
READY = "READY"
#: Where the checked (scrubbed) bytes are written; the staged seat holds these, never the worker's.
CHECKED = "checked"
REQUEST = "request"
DEMAND_LANE = "demand"
_HEAD = re.compile(r"^=== (?P<name>.*) \| page (?P<page>\d+) ===[ \t]*$", re.M)
_FINDING_KEYS = ("code", "file", "claim", "page")


@dataclass
class Checked:
    """The check's answer: whether it passed, its findings, and the result's files pointed at checked bytes."""

    ok: bool
    findings: list[dict[str, Any]]
    files: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


# -- prepared/ ---------------------------------------------------------------------------------------------


class Prepared:
    """prepared/index.json and its text files, read once: each matter file's pages by number."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        index = json.loads((folder / "index.json").read_text(encoding="utf-8"))
        files = index.get("files") if isinstance(index, dict) else None
        self.files: dict[str, dict[str, Any]] = {
            str(f["name"]): f for f in files or [] if isinstance(f, dict) and isinstance(f.get("name"), str)
        }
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
            self._pages[name] = _split(self._text_of(name), name)
        return self._pages[name]

    def _text_of(self, name: str) -> str:
        rel = str((self.files.get(name) or {}).get("text") or "")
        path = (self.folder / rel).resolve()
        if not rel or not path.is_relative_to(self.folder.resolve()):
            return ""
        try:
            return path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return ""


def _split(text: str, name: str) -> list[str]:
    heads = [m for m in _HEAD.finditer(text) if m.group("name").strip() == name]
    by_page: dict[int, str] = {}
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        by_page[int(m.group("page"))] = text[m.end() : end]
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


# -- the claims ----------------------------------------------------------------------------------------------


def _claim_codes(claim: Any, prep: Prepared) -> list[str]:
    if not isinstance(claim, dict) or not all(isinstance(claim.get(k), str) for k in ("text", "file", "quote")):
        return ["claim_malformed"]
    if not prep.has_page(claim["file"], claim.get("page")):
        return ["cite_not_in_index"]
    out = []
    if not on_page(prep.pages(claim["file"]), claim["page"], claim["quote"]):
        out.append("quote_not_on_page")
    if not cited.holds(claim["text"], claim["quote"]):
        out.append("value_not_in_quote")
    return out


def claim_findings(claims: Sequence[Any], prep: Prepared) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(the findings on the claims, the claims that passed)."""
    out, good = [], []
    for i, c in enumerate(claims):
        codes = _claim_codes(c, prep)
        page = c.get("page") if isinstance(c, dict) and type(c.get("page")) is int else None
        name = c.get("file") if isinstance(c, dict) and isinstance(c.get("file"), str) else None
        out += [{"code": code, "claim": i, **({"file": name} if name else {}), **({"page": page} if page else {})}
                for code in codes]  # fmt: skip
        if not codes:
            good.append(c)
    return out, good


# -- the files -----------------------------------------------------------------------------------------------


def _handed(home: Path, row: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The file ids a new version may name: the row's delivered files, and those laid out in inputs/delivered."""
    out = {str(d["file_id"]): dict(d) for d in row.get("delivered") or [] if isinstance(d, dict) and d.get("file_id")}
    try:
        laid = json.loads((home / "inputs" / KEPT).read_text(encoding="utf-8")).get("files") or {}
    except (OSError, ValueError):
        laid = {}
    for fid, f in laid.items() if isinstance(laid, dict) else ():
        out[str(fid)] = {**out.get(str(fid), {}), **(f if isinstance(f, dict) else {})}
    return out


def _base_bytes(home: Path, handed: dict[str, dict[str, Any]], file_id: str, base_sha: str) -> bytes | None:
    """The delivered file a new version is made from, as laid out, and only at the sha the result names."""
    name = str((handed.get(file_id) or {}).get("name") or "")
    path = home / "inputs" / "delivered" / Path(name).name
    if not name or not path.is_file():
        return None
    data = path.read_bytes()
    return data if hashlib.sha256(data).hexdigest() == base_sha else None


def _documents(result: dict[str, Any], matter: str, handed: dict[str, dict[str, Any]]) -> list[filing_check.Document]:
    docs = []
    for f in result.get("files") or []:
        data = Path(str(f["path"])).read_bytes()
        if f.get("file_id"):
            name = str((handed.get(str(f["file_id"])) or {}).get("name") or Path(str(f["path"])).name)
            docs.append(filing_check.Document(Path(name).name, data, matter, revises=str(f["file_id"])))
        else:
            docs.append(filing_check.Document(Path(str(f["name"])).name, data, matter))
    return docs


def _word_findings(doc: filing_check.Document) -> list[dict[str, Any]]:
    if not doc.name.lower().endswith(".docx"):
        return []
    if code_checks.paragraphs(doc.data) is None:
        return [{"code": "not_a_word_file", "file": doc.name}]
    out = []
    if code_checks.markup_in(doc.data):
        out.append({"code": "markup_in_text", "file": doc.name})
    if code_checks.ids_in(doc.data):
        out.append({"code": "internal_id_in_text", "file": doc.name})
    return out


def _conform_findings(
    home: Path, f: dict[str, Any], doc: filing_check.Document, handed: dict[str, Any], checks: filing_check.Checks
) -> list[dict[str, Any]]:
    """A new version whose words are the delivered file's: proven format only, or a finding."""
    base = _base_bytes(home, handed, str(f["file_id"]), str(f.get("base_sha256") or ""))
    if base is None or code_checks.paragraphs(base) is None or code_checks.paragraphs(doc.data) is None:
        return []
    try:
        same = conform.words_by_paragraph(wordxml.read_xml(base)) == conform.words_by_paragraph(
            wordxml.read_xml(doc.data)
        )
    except wordxml.WordError:
        return []
    if not same:
        return []  # a words revision: the shared check above holds its format
    fmt = checks.format
    if fmt is None:
        return [{"code": "check_unavailable", "file": doc.name}]
    try:
        conform.prove_conform(base, doc.data, lambda data: list(fmt(doc.name, data, checks.examples)))
    except conform.Unconformed as exc:
        return [{"code": f"conform_{exc.code}", "file": doc.name}]
    return []


def _demand_findings(docs: list[filing_check.Document], good: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every amount a letter states is one a confirmed claim quotes, or their sum."""
    kept = [str(c["quote"]) for c in good]
    total = sum(sum(demand_checks.amounts(str(c["text"]))) for c in good)
    figure = bills.money(total) if total else ""
    out = []
    for doc in docs:
        words = code_checks.paragraphs(doc.data) if doc.name.lower().endswith(".docx") else None
        if words is None:
            continue
        found = demand_checks.amount_findings(doc.name, "\n".join(words), [], figure, kept)
        out += [{"code": str(x["code"]), "file": doc.name} for x in found]
    return out


def _lane(row: dict[str, Any]) -> str:
    return str((row.get("envelope") or {}).get("lane") or "")


def _clean(finding: dict[str, Any]) -> dict[str, Any]:
    return {k: finding[k] for k in _FINDING_KEYS if finding.get(k) not in (None, "")}


def _ready_files(home: Path, result: dict[str, Any], ready: list[filing_check.Document]) -> list[dict[str, Any]]:
    """The result's files, each pointed at its checked bytes in ``<home>/checked/<n>/`` under its own name."""
    out = []
    for i, (f, doc) in enumerate(zip(result.get("files") or [], ready, strict=True)):
        path = home / CHECKED / str(i) / Path(str(f["path"])).name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(doc.data)
        out.append({**f, "path": str(path)})
    return out


def run(home: Path, row: dict[str, Any], result: dict[str, Any], *, pack: str = "law_ca") -> Checked:
    """Every check on ``result``; ``check.json`` written whatever the answer."""
    matter = str(row.get("matter_id") or "")
    handed = _handed(home, row)
    findings: list[dict[str, Any]] = []
    skipped: list[str] = []
    try:
        docs = _documents(result, matter, handed)
    except (OSError, KeyError, TypeError):
        docs = None
        findings.append({"code": "result_file_unreadable"})
    examples = home / "inputs" / "examples"
    checks = flow.checks_for(pack, examples, str(row.get("document_class") or ""))
    ready: list[filing_check.Document] = []
    if docs is not None:
        ids = frozenset(handed) or None
        findings += filing_check.check(docs, matter=matter, handed_files=ids, checks=checks)
        ready = [filing_check.ready(d, checks) for d in docs]
        for f, doc, made in zip(result.get("files") or [], docs, ready, strict=True):
            findings += _word_findings(made)
            if f.get("file_id"):
                findings += _conform_findings(home, f, doc, handed, checks)
            elif doc.name.lower().endswith(".docx") and not checks.examples:
                findings.append({"code": "no_library_example", "file": doc.name})
    prep = prepared(home)
    good: list[dict[str, Any]] = []
    claims = result.get("claims")
    if prep is None:
        skipped.append("claims")
        if row.get("reason") == REQUEST and matter:
            findings.append({"code": "not_prepared"})
    elif claims is not None and not isinstance(claims, list):
        findings.append({"code": "claims_malformed"})
    else:
        found, good = claim_findings(claims or [], prep)
        findings += found
        if result.get("form") == "new_document" and not claims:
            findings.append({"code": "no_claims"})
    if docs is not None and _lane(row) == DEMAND_LANE:
        findings += _demand_findings(ready, good)
    cleaned = [_clean(f) for f in findings]
    done = Checked(ok=not cleaned, findings=cleaned, skipped=skipped)
    write_whole(home / CHECK_JSON, json.dumps({"ok": done.ok, "findings": cleaned, **({"skipped": skipped} if skipped else {})}, indent=1))  # fmt: skip
    if done.ok:
        done.files = _ready_files(home, result, ready)
    return done


__all__ = ["CHECK_JSON", "CHECKED", "Checked", "Prepared", "claim_findings", "prepared", "run"]
