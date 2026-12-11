"""`review`: the independent pre-delivery review of the chronology, after the
manifest and before anything is filed. Paid (one model call), then $0.

WHY (2026-10-13). The chronology's own gates (merge falsifiers, the claim
audit, the coverage gate) are the pipeline grading its own work, and three
kinds of defect have reached a firm past all of them: the system's own words
in the delivered document ("this chunk", eng#226; "Provider not identified in
this chunk" as an exhibit title, ss#2819) and a co-plaintiff's records inside
the client's chronology (ss#2893). Nothing read the package as the attorney
would before it was filed. This stage does, in two halves:

* **Code** settles what code can, from the rendered Word file (the text the
  attorney reads, tables included), the worksheet and the delivered file
  names: the system's own words and sentinels, an entry dated after today, an
  entry citing an exhibit that is not in the delivered set, an empty
  chronology (all MUST-FIX); an entry dated before the client's date of birth
  (SHOULD-FIX: the record may carry a parent's or a typo'd date, a person
  reads it). Words that a medical record may itself contain ("the model",
  "by code") are SHOULD-FIX, never a hold: a gate that refuses legitimate
  work is the defect class this review must not become.
* **A model** reads the chronology with its own adversarial prompt
  (``prompts/review-system.md``), on the firm's ``review`` tier when the
  config names one, else its strongest (``judgment``) tier. It reads every
  character, in parts when the text is long, never a truncated head; an
  update's review reads what the update added in full plus a sample of the
  delivered entries. Its
  findings hold only on checks 1 to 4 (``HOLD_CHECKS``, the closed list in
  ``proof/review.py``).

BEFORE IT DECIDES (2026-10-23) the findings go through ``review_policy``: a
system-language hit printed verbatim on the cited page is the record's wording
and a NOTE, a check 1 finding is decided on the cited page's patient
identifiers (the client's: a NOTE; anyone else's: the entry left out by rule
and disclosed), an entry dated after today goes to the repair round to have
its date re-read on the page (2026-10-24), a
check 3 hit on the firm's required wording is dropped, a check 2 on the
records-differ sentence is a note, a check 4 summary line no entry supports
is deleted when its quote names exactly one line, a check 3 phrase left is
deleted from the entries (its sentence, or a provider heading's
parenthetical; 2026-10-24), the check 2/4 MUST-FIX left get ONE repair round
with the update lane's finisher, and a check 2 whose every side is a claim
the audit confirmed on a different page is disclosed as the records
differing (2026-10-24); the chronology is then re-rendered and re-manifested
so what is filed is what was settled. The code half also holds on the system
narrating how it read a page ("the transcription", "transcribed text") and
on a provider heading whose parenthetical names document types.

A MUST-FIX left after that exits 2 (held, resumable in the chronology's ledger) with a reason
starting ``review_held:``, which the daemon pages SMD on. ``review.json`` is
the record, so a resume holds again without paying again; it is forgotten when
the rendered package changes (``review-input.sha``) or SMD asks for a redo.

THE NOTES GO IN THEIR OWN FILE. The chronology has no attorney-notes surface:
its front section (Records Reviewed and Limitations) is part of the client
document, is read by whoever the firm hands the chronology to, and was audited
as it stands. So the SHOULD-FIX and NOTE findings (and released MUST-FIX ones)
are written to a short separate Word file, added to the upload manifest only
when there is something to say. Editing the audited chronology would reopen
its audit; a separate file does not.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from pathlib import Path
from typing import Any

from .. import llm
from ..medchron import prompts
from ..medchron.audit.claims import CITE
from ..medchron.audit.claims import parse_pages as _pages
from ..proof import checks, review
from . import review_notes, review_policy, review_settle, update_review_settle, whose_page
from .base import StageRun

HOLD_CHECKS = (1, 2, 3, 4)
# Per model call: the text is split into parts, never cut. A part is sized so
# its findings table and VERDICT fit the call's output budget: 400,000 (about
# 138,000 tokens, 422 entries) ran out of output before the verdict, twice,
# 2026-10-14. A part that still runs out is split again (``_review_part``).
REVIEW_TEXT_MAX_CHARS = 100_000
REVIEW_PART_MAX_ENTRIES = 60
REVIEW_SPLIT_DEPTH = 4
INPUT_SHA = "review-input.sha"
#: The stage's exits (dag.py reads EXITS). Before 2026-10-24 a model call that
#: returned no verdict and a re-render that failed both exited 1, terminal,
#: under a reason promising "a rerun reviews again". The first is now the
#: infrastructure exit the daemon retries (compose.INFRA_EXIT); a lossy split,
#: a truncation that cannot split, and a failed re-render are defects.
EXIT_INCOMPLETE, EXIT_HELD, EXIT_RERENDER, EXIT_INFRA, EXIT_LOOK = 1, 2, 3, 75, 4
EXITS = {
    EXIT_INCOMPLETE: ("failed", "review: the pre-delivery review could not read the whole package (a defect)"),
    EXIT_HELD: ("held", "review_held: the pre-delivery review found a must-fix; nothing was filed"),
    EXIT_RERENDER: ("failed", "review: the settled chronology did not re-render (a defect); nothing was filed"),
    EXIT_INFRA: ("failed", "review incomplete (infrastructure): the model returned no verdict; a later rerun reviews"),
    EXIT_LOOK: ("failed", "review: the page check could not read a cited page; nothing was filed"),
}
REDO_SEEN = "review-redo.seen"
NOTES_TEMPLATE = "{CLIENT} - Chronology Review Notes {MM-DD-YY}.docx"
_NOTES_TAG = " - Chronology Review Notes "
_REVIEW_LIST_TAG = " - Records Review "
_DATE_HEAD = re.compile(r"^(\d{2})/(\d{2})/(\d{4})")
# An entry's date line that says its date is the page's own, copied as written.
_DATE_LINE = re.compile(r"^\d{2}/\d{2}/\d{4}\s*\([^)]*\)")
_AS_WRITTEN = re.compile(r"(?i)^\d{2}/\d{2}/\d{4}\s*\([^)]*\bas written\b")
_EXHIBIT_NO = re.compile(r"^Exhibit (\d+)\b")
# The words that only the system writes. A hit is settled: no medical record
# says "this chunk" or names a placeholder provider.
_CHUNK = re.compile(r"(?i)\b(?:in )?this chunk\b|\bprovider not identified\b")
_SETTLED_SYSTEM = {
    "this chunk",
    "in this chunk",
    "the pipeline",
    "the auditor",
    "the drafter",
    "drafting gate",
    "compose stage",
    "job rule",
    "counted by code",
    "as an ai",
}
#: A provider heading's parenthetical that names kinds of document instead of
#: a provider: a placeholder title the map wrote when no page named one
#: (Pamplona, 2026-10-24: "UCDMC (inpatient flowsheets, orders and medication
#: administration record, multiple documenting staff)").
_PAREN = re.compile(r"\(([^()]*)\)")
_DOC_TYPES = re.compile(
    r"(?i)\b(?:flowsheets?|orders|medication administration record|documenting staff|multiple\b.*\bstaff)\b"
)


def docx_text(path: Path | bytes) -> str:
    """The text of a Word file as a reader meets it: body paragraphs and every
    table cell once (a merged cell repeats in python-docx's rows). Given the
    file's bytes, those exact bytes are read (a caller that hashed them reads
    the words of what it hashed, never a second read of the path)."""
    import io

    from docx import Document

    d = Document(io.BytesIO(path) if isinstance(path, bytes) else str(path))
    out = [p.text for p in d.paragraphs]
    # The elements themselves, held: lxml keeps one proxy per live element, so
    # identity is stable while referenced (an id() of a dropped proxy is reused
    # and silently skipped most of the table here once).
    seen: set[Any] = set()
    for t in d.tables:
        for row in t.rows:
            for c in row.cells:
                if c._tc in seen:
                    continue
                seen.add(c._tc)
                out.append(c.text)
    return "\n".join(s for s in out if s.strip())


def entries(path: Path) -> list[tuple[str, str]]:
    """``(MM/DD/YYYY, provider)`` per chronology entry, off the rendered entry
    table (``render.body_table``: the left cell is the date over the provider)."""
    from docx import Document

    out: list[tuple[str, str]] = []
    for t in Document(str(path)).tables:
        for row in t.rows:
            paras = [p.text.strip() for p in row.cells[0].paragraphs]
            if paras and _DATE_HEAD.match(paras[0]) and len(row.cells) == 2:
                out.append((paras[0], paras[1] if len(paras) > 1 else ""))
    return out


def entry_bodies(path: Path) -> dict[str, str]:
    """``"MM/DD/YYYY ... provider"`` (the finding's cite, less ``entry ``) to
    the entry's right cell text, off the same rendered entry table."""
    from docx import Document

    out: dict[str, str] = {}
    for t in Document(str(path)).tables:
        for row in t.rows:
            paras = [p.text.strip() for p in row.cells[0].paragraphs]
            if paras and _DATE_HEAD.match(paras[0]) and len(row.cells) == 2:
                key = f"{paras[0]} {paras[1] if len(paras) > 1 else ''}".strip()
                out[key] = out.get(key, "") + "\n" + row.cells[1].text
    return out


def _date_forms(d: date) -> str:
    """A pattern for the numeric ways a page may write ``d``: 11/17/2026,
    11-17-26, 11.17.26, 11/17/26, with or without leading zeros."""
    out: list[str] = []
    for mo in dict.fromkeys((f"{d.month:02d}", str(d.month))):
        for dy in dict.fromkeys((f"{d.day:02d}", str(d.day))):
            for yr in (str(d.year), f"{d.year % 100:02d}"):
                out.append(rf"(?<!\d){mo}\s*[/.-]\s*{dy}\s*[/.-]\s*{yr}(?!\d)")
    return "|".join(out)


def as_written_on_page(
    found: list[review.Finding], bodies: dict[str, str], page_text: Any, delivered: str = ""
) -> list[review.Finding]:
    """An entry dated after today stays a MUST-FIX unless code confirms the
    record writes that date: the entry's date line says the date is copied as
    written, AND a page the entry cites carries that date in a numeric form.
    Then it is the record's own (mis)dating, a SHOULD-FIX the attorney reads
    in the notes, never a hold. The drafter's "as written" alone decides
    nothing (2026-11-09, a referral slip dated "11-17-26" beside the
    11/17/2025 visit it belongs to held an A&P update). ``page_text`` is
    ``(exhibit, page) -> text`` (``review_evidence.Pages.text``).

    ``delivered`` is an update's delivered chronology (``update/base.md``):
    an "as written" date line it already carries word for word is one the
    firm holds, carried by the update's proofs, and is confirmed the same
    way. An update keeps no transcript of a delivered exhibit, so a delivered
    page that is only an image (the slip above) has no text to read."""
    out: list[review.Finding] = []
    for f in found:
        key = f.cite[len("entry ") :] if f.cite.startswith("entry ") else ""
        d = _as_date(key)
        if f.check != "5 future date" or d is None or not _AS_WRITTEN.match(key):
            out.append(f)
            continue
        rx = re.compile(_date_forms(d))
        pages = dict.fromkeys(
            (int(c.group(1)), pg) for c in CITE.finditer(bodies.get(key, "")) for pg in (_pages(c.group(2)) or [1])
        )
        line = _DATE_LINE.match(key)
        held = line is not None and line.group(0).strip() in {ln.strip() for ln in delivered.splitlines()}
        if held or any(rx.search(page_text(ex, pg) or "") for ex, pg in pages):
            why = "as the delivered chronology already gives it" if held else "as the cited page itself writes it"
            out.append(
                review.code(
                    review.SHOULD,
                    "5 future date as written",
                    f"an entry is dated {key[:10]}, after today, {why}",
                    f.cite,
                )
            )
        else:
            out.append(f)
    return out


def _as_date(mdy: str) -> date | None:
    m = _DATE_HEAD.match(mdy)
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
    except ValueError:
        return None


def _system_findings(where: str, text: str) -> list[review.Finding]:
    out: list[review.Finding] = []
    for m in dict.fromkeys(x.group(0) for x in _CHUNK.finditer(text)):
        out.append(
            review.code(review.MUST, "3 system language", f"\"{m}\" is the system's wording, not the record's", where)
        )
    for w in checks.system_vocabulary(text):
        if _CHUNK.search(w):
            continue
        grade = review.MUST if w in _SETTLED_SYSTEM else review.SHOULD
        out.append(review.code(grade, "3 system language", f'"{w}" reads as the system\'s wording', where))
    for w in checks.extraction_vocabulary(text):
        out.append(
            review.code(review.MUST, "3 system language", f'"{w}" describes how the system read the record', where)
        )
    for s in checks.sentinels(text):
        out.append(review.code(review.MUST, "3 system language", f'a system marker "{s[:60]}" is in the text', where))
    return out


def heading_findings(rows: list[tuple[str, str]]) -> list[review.Finding]:
    """A provider heading whose parenthetical names document types (one
    finding per distinct parenthetical, cited to its first entry). MUST: it
    describes the file, never who the provider was; ``review_policy`` deletes
    the parenthetical and keeps the provider's name."""
    out: list[review.Finding] = []
    seen: set[str] = set()
    for mdy, prov in rows:
        for m in _PAREN.finditer(prov):
            if not _DOC_TYPES.search(m.group(1)) or m.group(0) in seen:
                continue
            seen.add(m.group(0))
            out.append(
                review.code(
                    review.MUST,
                    "3 system language",
                    f'the provider heading "{m.group(0)}" names document types, not a provider',
                    f"entry {mdy} {prov}".strip(),
                )
            )
    return out


def code_findings(
    chron: str,
    rows: list[tuple[str, str]],
    names: list[str],
    other_texts: dict[str, str],
    *,
    today: date,
    dob: date | None,
) -> list[review.Finding]:
    """What code settles about the package. Facts from ``proof.checks`` and the
    rendered entries; the grades are this lane's (see the module docstring)."""
    out = _system_findings("the chronology", chron)
    for label, text in other_texts.items():
        out += _system_findings(label, text)
    for n in names:
        out += _system_findings(f"file name {n}", n)
    out += heading_findings(rows)
    if not rows:
        out.append(
            review.code(review.MUST, "empty chronology", "the chronology has no dated entries", "Medical Summary")
        )
    for mdy, prov in rows:
        d = _as_date(mdy)
        cite = f"entry {mdy} {prov}".strip()
        if d is not None and d > today:
            out.append(review.code(review.MUST, "5 future date", f"an entry is dated {mdy}, after today", cite))
        elif d is not None and dob is not None and d < dob:
            out.append(
                review.code(
                    review.SHOULD, "5 before birth", f"an entry is dated {mdy}, before the client's date of birth", cite
                )
            )
    delivered = {int(m.group(1)) for n in names if (m := _EXHIBIT_NO.match(n))}
    cited = sorted({int(m.group(1)) for m in CITE.finditer(chron)})
    for n in [c for c in cited if c not in delivered]:
        out.append(
            review.code(
                review.MUST,
                "5 missing exhibit",
                f"the chronology cites Exhibit {n}, which is not in the delivered set",
                f"Exhibit {n}",
            )
        )
    return out


def _model(sr: StageRun) -> str:
    """The firm's ``review`` tier, else its strongest (``judgment``): the
    review is the last reader before the attorney (it once ran on the audit
    tier, 2026-10-13)."""
    tiers = sr.cfg.get("models", "tiers") or {}
    return str(tiers.get("review") or llm.model_for(sr.cfg, "judgment"))


def _lines(text: str, limit: int) -> list[str]:
    """`text` in pieces of at most `limit` characters, cut at line breaks."""
    out: list[str] = []
    cur = ""
    for line in text.splitlines(keepends=True):
        while len(line) > limit:
            if cur:
                out.append(cur)
                cur = ""
            out.append(line[:limit])
            line = line[limit:]
        if len(cur) + len(line) > limit:
            out.append(cur)
            cur = ""
        cur += line
    return [*out, cur] if cur else out


def _blocks(text: str) -> list[str]:
    """`text` as entry blocks: a new block starts at each dated line, so a part
    boundary never falls inside a chronology entry."""
    out: list[str] = []
    cur = ""
    for line in text.splitlines(keepends=True):
        if cur and _DATE_HEAD.match(line):
            out.append(cur)
            cur = ""
        cur += line
    return [*out, cur] if cur else out


def chunks(text: str, limit: int = REVIEW_TEXT_MAX_CHARS) -> list[str]:
    """`text` in pieces of at most `limit` characters and at most
    REVIEW_PART_MAX_ENTRIES entries, cut between entries (inside one only when
    a single entry is over `limit`, then at line breaks), that join back to
    exactly `text`: nothing is truncated."""
    out: list[str] = []
    cur, n = "", 0
    for b in _blocks(text):
        if cur and (len(cur) + len(b) > limit or n >= REVIEW_PART_MAX_ENTRIES):
            out.append(cur)
            cur, n = "", 0
        if len(b) > limit:
            out += _lines(b, limit)
            continue
        cur += b
        n += 1
    return [*out, cur] if cur else out


def update_material(rd: Path, sample: int = 8) -> str | None:
    """For an update, what the update ADDED, in full: the added entries, the
    added prior history, and every added Diagnostic Highlights, Exhibit List
    and Records Reviewed line; then a spot sample of delivered entries (the
    delivered text is proven carried by the update's proofs). None for a run
    that is not an update."""
    from ..medchron.update import body as B
    from ..medchron.update.proofs import added_lines

    ud = rd / "update"
    if not ((ud / "base.md").is_file() and (ud / "updated-chronology.md").is_file()):
        return None
    base, upd = (ud / "base.md").read_text(encoding="utf-8"), (ud / "updated-chronology.md").read_text(encoding="utf-8")
    bpre, bents = B.entries_of(base)
    upre, uents = B.entries_of(upd)
    added = added_lines(bents, uents)
    rest = [ln for ln in added_lines(base.splitlines(), upd.splitlines()) if ln.strip() and not B.DATED.match(ln)]
    step = max(1, len(bents) // sample)
    parts = [
        "ADDED ENTRIES:",
        *added,
        "",
        "OTHER ADDED LINES (prior history, Diagnostic Highlights, Exhibit List, Records Reviewed):",
        *[ln for ln in rest if not any(ln in e for e in added)],
        "",
        "DELIVERED ENTRIES, A SPOT SAMPLE:",
        *bents[::step][:sample],
    ]
    return "\n".join(parts)


def _user(
    sr: StageRun, chron: str, names: list[str], found: list[review.Finding], head: str = "", part: str = ""
) -> str:
    others = [u.client_name for u in sr.job.units if u.unit != sr.unit.unit]
    text = chron
    head = (head or "CHRONOLOGY, as the attorney will read it") + (
        f" (part {part}; every part is reviewed)" if part else ""
    )
    code_lines = [f"- {f.grade} | {f.check} | {f.finding} | {f.cite}" for f in found] or ["(none)"]
    return "\n".join(
        [
            f"CLIENT: {sr.unit.client_name}; date of birth {sr.unit.dob or 'not known'}; "
            f"incident {sr.job.incident_date}; today {date.today().isoformat()}",
            "OTHER CLIENTS ON THIS MATTER: " + (", ".join(others) or "none"),
            "",
            "RECORDS DELIVERED WITH THE CHRONOLOGY:",
            *[f"- {n}" for n in names],
            "",
            "CODE FINDINGS:",
            *code_lines,
            "",
            f"{head}:",
            text,
        ]
    )


def _input_sha(rows: list[dict[str, Any]]) -> str:
    h = hashlib.sha256()
    for m in rows:
        h.update(f"{m['name']}|{m['sha256']}\n".encode())
    return h.hexdigest()


def _consume_redo(rd: Path, job_dir: Path) -> None:
    """SMD's redo, once per unit per request. ``review.gate`` unlinks the job's
    marker on first sight, which on a joint matter would redo the first
    client's review and not the second's; so this lane remembers the marker it
    acted on in each unit's own run dir instead, and never unlinks it (the next
    ``resume.start_run`` does)."""
    marker = job_dir / review.REDO_MARKER
    if not marker.is_file():
        return
    token = f"{marker.stat().st_mtime_ns}:{marker.read_text(encoding='utf-8')}"
    seen = rd / REDO_SEEN
    if seen.is_file() and seen.read_text(encoding="utf-8") == token:
        return
    review.forget(rd)
    seen.write_text(token, encoding="utf-8")


def _notes(sr: StageRun, out: Path, rec: dict[str, Any] | None, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The findings the attorney should see, in their own Word file, added to
    the manifest after the chronology; removed again when there are none."""
    for old in out.glob(f"*{_NOTES_TAG}*.docx"):
        old.unlink()
    # An update's own review: what its rules settled before delivery (``update_review_settle``).
    lines = review_notes.lines(rec) + review_policy.gate_drops(out) + update_review_settle.notes(out)
    if not lines:
        return rows
    from docx import Document

    stamp = sr.date_stamp or date.today().strftime("%m-%d-%y")
    name = NOTES_TEMPLATE.replace("{CLIENT}", sr.unit.client_name).replace("{MM-DD-YY}", stamp)
    doc = Document()
    doc.add_paragraph(f"{sr.unit.client_name}: notes to the medical chronology", style="Title")
    for ln in lines:
        if ln.startswith("## "):
            doc.add_paragraph(ln[3:], style="Heading 1")
        elif ln.startswith("- "):
            doc.add_paragraph(ln[2:], style="List Bullet")
    p = out / name
    doc.save(str(p))
    data = p.read_bytes()
    row = {
        "name": name,
        "folder": rows[0]["folder"],
        "local_path": str(p),
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
    }
    sr.log(f"review notes: {sum(ln.startswith('- ') for ln in lines)} item(s) for the attorney in {name}")
    return [rows[0], row, *rows[1:]]


def _model_findings(
    sr: StageRun, rd: Path, model: str, chron: str, names: list[str], found: list[review.Finding]
) -> list[review.Finding]:
    """The model's findings over every character it is given, in parts of at
    most REVIEW_TEXT_MAX_CHARS: never a truncated read (the first 400,000 of
    1,345,475 characters once passed as reviewed, 2026-10-13). For an update
    it reads the added material in full plus a delivered sample. A part that
    does not complete raises ``ReviewIncomplete``: nothing unread passes."""
    material = update_material(rd)
    text = material if material is not None else chron
    head = "AN UPDATE TO A DELIVERED CHRONOLOGY: what the update added, in full" if material is not None else ""
    parts = chunks(text)
    if "".join(parts) != text:
        raise review.ReviewIncomplete("the review input could not be split without loss")
    system = prompts.load("review-system", sr.cfg)
    out: list[review.Finding] = []
    for i, p in enumerate(parts, 1):
        key = f"{sr.slug}-{sr.unit.unit}" + (f"-{i}" if len(parts) > 1 else "")
        part = f"{i} of {len(parts)}" if len(parts) > 1 else ""
        out += _review_part(sr, model, system, p, (names, found, head), key, part)
    return out


def _review_part(
    sr: StageRun,
    model: str,
    system: str,
    text: str,
    ctx: tuple[list[str], list[review.Finding], str],
    key: str,
    part: str,
    depth: int = 0,
) -> list[review.Finding]:
    """One part's review. A part whose review runs out of output before its
    verdict at the largest budget is reviewed again as two smaller parts (the
    same request is never resent); the findings of every part are kept, so
    one part's MUST-FIX holds the whole review. A part that cannot be split
    further raises ``ReviewIncomplete``: nothing unread passes."""
    names, found, head = ctx
    try:
        return review.run_model(sr.doorway, model, system, _user(sr, text, names, found, head, part), key, HOLD_CHECKS)
    except review.ReviewTruncated as exc:
        halves = chunks(text, len(text) // 2 + 1)
        if len(halves) < 2 or depth >= REVIEW_SPLIT_DEPTH or "".join(halves) != text:
            raise review.ReviewIncomplete(
                f"{exc}; a part of {len(text):,} characters could not be split smaller"
            ) from exc
        sr.log(f"review: part {part or '1'} ran out of output before its verdict; reviewing it in 2 smaller parts")
        out: list[review.Finding] = []
        for j, h in enumerate(halves, 1):
            sub = f"{part or '1'}.{j}"
            out += _review_part(sr, model, system, h, ctx, f"{key}-{j}", sub, depth + 1)
        return out


def _code(
    sr: StageRun, rd: Path, rows: list[dict[str, Any]], today: date | None
) -> tuple[list[review.Finding], str, list[str]]:
    """(code's findings on the package in `rows`, the chronology's text, the
    names counted as delivered)."""
    chron_path = Path(rows[0]["local_path"])
    chron = docx_text(chron_path)
    # An update files into the delivered chronology's folder, where the
    # delivered exhibits it still cites already are: they are part of the
    # set the attorney holds, so they count as delivered.
    filed = rd / "update" / "already_filed.json"
    names = [m["name"] for m in rows] + (json.loads(filed.read_text(encoding="utf-8")) if filed.is_file() else [])
    # The records review is a code-built index of the files read (update/review_list), not prose to review.
    others = {
        f"file {m['name']}": docx_text(Path(m["local_path"]))
        for m in rows[1:]
        if m["name"].endswith(".docx") and _REVIEW_LIST_TAG not in m["name"]
    }
    dob = _as_date(sr.unit.dob or "")
    found = code_findings(chron, entries(chron_path), names, others, today=today or date.today(), dob=dob)
    if any(f.check == "5 future date" and "as written" in f.cite.lower() for f in found):
        from . import review_evidence

        pages = review_evidence.Pages(sr)
        try:
            base = rd / "update" / "base.md"
            delivered = base.read_text(encoding="utf-8") if base.is_file() else ""
            found = as_written_on_page(found, entry_bodies(chron_path), pages.text, delivered)
        finally:
            pages.close()
    return found, chron, names


def _look_failed(sr: StageRun, exc: whose_page.LookFailed) -> int:
    """A page check that failed: nothing filed; a network failure retries."""
    sr.log(f"review: {exc}; nothing was filed" + ("; a later rerun looks again" if exc.transient else ""))
    return EXIT_INFRA if exc.transient else EXIT_LOOK


def _resettle_held(
    sr: StageRun, rd: Path, rec: dict[str, Any], rows: list[Any], today: date | None
) -> tuple[int | None, list[Any], str, Any]:
    """A resume re-applies the $0 rules to the findings already paid for
    (``review_settle.resettle``): no model call, the same result each time.
    Returns (an exit code or None, rows, status, record)."""
    try:
        again = review_settle.resettle(
            sr,
            rd,
            rec,
            rows,
            lambda r: _code(sr, rd, r, today)[0],
            update=update_material(rd) is not None,
            notes_tag=_NOTES_TAG,
            today=today or date.today(),
        )
    except whose_page.LookFailed as exc:
        return _look_failed(sr, exc), rows, "held", rec
    if again is None:
        return EXIT_RERENDER, rows, "held", rec
    if again[1] is not rows:
        rows = again[1]
        review.save(rd, again[0], model=str(rec.get("model") or ""), lane="chronology")
        (rd / INPUT_SHA).write_text(_input_sha(rows), encoding="utf-8")
        status, rec2 = review.gate(rd, sr.job.path.parent, consume_redo=False)
        return None, rows, status, rec2
    return None, rows, "held", rec


def run(
    sr: StageRun,
    *,
    today: date | None = None,
    verify: Any = None,
    images: Any = None,
    audit: review_policy.Audit | None = None,
) -> int:
    """``verify`` / ``images`` / ``audit``: the repair round's grader, page
    images and audit loop (``review_policy.repair_round``), for tests."""
    out = sr.slug_dir / "out" / sr.unit.unit
    rd = sr.slug_dir / "runs" / sr.unit.unit
    rd.mkdir(parents=True, exist_ok=True)
    mpath = out / "upload_manifest.json"
    rows = [m for m in json.loads(mpath.read_text(encoding="utf-8")) if _NOTES_TAG not in m["name"]]
    if not rows:
        sr.log("review: the upload manifest is empty")
        return 1
    sha = _input_sha(rows)
    if (rd / INPUT_SHA).is_file() and (rd / INPUT_SHA).read_text(encoding="utf-8") != sha:
        review.forget(rd)  # the package changed since it was reviewed
    _consume_redo(rd, sr.job.path.parent)
    status, rec = review.gate(rd, sr.job.path.parent, consume_redo=False)
    if status == "held" and rec:
        code, rows, status, rec = _resettle_held(sr, rd, rec, rows, today)
        if code is not None:
            return code
    if status == "missing":
        found, chron, names = _code(sr, rd, rows, today)
        model = _model(sr)
        # The paid findings are written down before anything is settled from
        # them: a stage that stops in between settles again from them, at $0.
        kept = review_policy.paid(rd, sha)
        try:
            found += (
                kept
                if kept is not None
                else review_policy.keep(rd, sha, _model_findings(sr, rd, model, chron, names, found))
            )
            found, settled = review_policy.package(
                sr,
                rd,
                found,
                rows,
                update=update_material(rd) is not None,
                notes_tag=_NOTES_TAG,
                verify=verify,
                images=images,
                audit=audit,
                today=today or date.today(),
            )
        except review.ReviewIncomplete as exc:
            sr.log(f"review: {exc}; nothing was filed" + ("; a later rerun reviews again" if exc.retry else ""))
            return EXIT_INFRA if exc.retry else EXIT_INCOMPLETE
        except whose_page.LookFailed as exc:
            return _look_failed(sr, exc)
        if settled is None:
            return EXIT_RERENDER
        rows = settled
        sha = _input_sha(rows)
        review.save(rd, found, model=model, lane="chronology")
        (rd / INPUT_SHA).write_text(sha, encoding="utf-8")
        status, rec = review.gate(rd, sr.job.path.parent, consume_redo=False)
    if status == "held":
        sr.log(review.held_reason(rec or {"findings": []}))
        return EXIT_HELD
    mpath.write_text(json.dumps(_notes(sr, out, rec, rows), indent=1), encoding="utf-8")
    sr.log(
        f"review {status}: {(rec or {}).get('must_fix', 0)} must-fix, {(rec or {}).get('should_fix', 0)} should-fix, {(rec or {}).get('notes', 0)} note(s); model {(rec or {}).get('model')}"
    )
    return 0
