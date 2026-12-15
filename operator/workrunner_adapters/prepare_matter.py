"""A matter prepared once for the job runner's agent: every file's text by page, and a summary of each.

WHY (the Captain, 2026-12-15: quality and affordability are both required). The job runner's agent was handed
the raw matter folder and read it again in every session, PDF by PDF and scan by scan, at full price. Code now
reads the matter once, at the batch's half price, and the agent works from what it wrote. No page-bearing bytes
are under the row's home when the worker starts:

    ~/workrunner/<row>/prepared/
        index.json          every file: {"name", "file_id", "sha256", "pages", "modified", "kind", "read",
                            "no_text", "not_read", "text", "summary", "word"?, "walled"?, "duplicate_of"?},
                            and "pages_read" {sha256: n}
        record.json         the seat's matter record (seat_matter_record.py): its fields, null where not read
        text/<file>.txt     each page read, under the "=== <file> | page <n> ===" head (documents/prepared.py)
        summary/<file>.md   a long file's summary, every line ending "(<file>, page <n>)"
        word/<file>         every Word file on the matter, byte for byte (a revision builds on the live copy)
        READY               empty, written last: only a prepared/ holding it is given to the agent
    ~/workrunner/.matter/<row>/records/   chron_records.lay_out's own layout (manifest.json), outside the row
    ~/workrunner/.matter/<row>/work/      the doorway's ledger and batch claims

ALL EXISTING READERS. The layout is ``chron_records.lay_out`` ($0). A page with no text is read first from
every store that holds it, the seat's and then the workspace's (``order_pages.chained`` with
``seat_order.SeatPageStore``, $0), then by the seat chronology's own page read (``jobs.stages.vision``
``page_item`` and ``SYSTEM`` through ``jobs.llm.Doorway.batch_call``, method ``matter.paid.method(CHRONOLOGY)``),
each answer kept in the workspace's page store under the matter, so no page of the same bytes is paid twice. A
long file's summary is one batched call under finisher/prepare-summary-brief.md, kept at
``~/workrunner/prepared-cache/<matter>/summary/<sha256>-<key>.md``; each line's numbers and dates are checked
on the page it cites, at $0, and a line that fails is dropped.

THE PRIVILEGE WALL, every kind. A saved email between the firm and its client, or inside the firm, is held out
by records_contract.wall ``wall_reason`` on its addresses (the demand lane's rule, jobs/demand/pull.py), and a
printed one by ``printed_email_wall``: no text, no summary, no page read, no Word copy, ``"walled": true``. A seat
that does not give the firm's privilege settings walls every saved email (fail closed).

SPEND, IN CODE. Prepare may spend half the row's cap (``prepare_ceiling``), less what earlier prepares spent.
When every unread page's projected price (its most) fits, all are read; otherwise none is paid and each is
listed ``no_text`` for the worker's ``read``. A chronology never reads part of its records: pages past the
ceiling, or past the seat's page allowance (chron_facts ``pages_left``), end ``failed`` before anything is paid
(``over_ceiling``, ``waiting_allowance``). The doorway's ``before_batch``/``before_request`` refuse anything past
the ceiling. What is spent is written as ONE line, ``{"total_cost_usd": x}``, to a new
``worker-runs/prepare-<n>.json`` (``read-<n>.json`` for the worker's reads), created exclusively.

TIME. A batch not back by the sitting's wall is cancelled and its pages listed ``no_text`` (never read directly
at full price); a chronology's ends ``continue`` (``prepare.<pages>.<summaries>``) and the next call resumes
the same batch unpaid.

    python -m workrunner_adapters.prepare_matter prepare <row> --seat-app <app> --repo <repo> [--home ~/workrunner]
    python -m workrunner_adapters.prepare_matter read <row> <file name> <pages e.g. 3-5,9> [--home ~/workrunner]
    python -m workrunner_adapters.prepare_matter purge --matter <id> [--home ~/workrunner]
    python -m workrunner_adapters.prepare_matter probe --matter <id> [--home ~/workrunner]

``prepare`` prepares the row again (bin/ops-monitor): its last line is ``ready``, ``continue:prepare.<a>.<b>``
or ``failed:<code>``. ``read`` reads directly (a call ends inside ten minutes), within the allowance the worker was given
(``~/workrunner/<row>/read_allowance_usd``). ``prepared-cache`` is client text (a gone-means-gone layer,
.claude/rules/removal-layers.md): ``purge`` removes a matter's, ``probe`` exits nonzero while any remains.
"""

from __future__ import annotations

import argparse
import email
import email.policy
import fcntl
import hashlib
import json
import os
import re
import shutil
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from records_contract import wall as contract_wall

from packs.law_ca.documents import models
from packs.law_ca.documents.prepared import page_block, split_pages
from workrunner_adapters import chron_records as CR
from workrunner_adapters import order_pages, seat_order

PREPARED, INDEX, RECORD, TEXT, SUMMARY, WORD, READY = "prepared", "index.json", "record.json", "text", "summary", "word", "READY"  # fmt: skip
MATTERS, RECORDS, OWN, WORK = ".matter", "records", "own", "work"
RUNS, CACHE, PAGE_STORE, ALLOWANCE = "worker-runs", "prepared-cache", "page-store", "read_allowance_usd"
NO_KEY, LOCKED, OVER, WAITING = "workrunner_no_client_key", "pdf_locked", "over_ceiling", "waiting_allowance"
VISION, DIGEST = "vision", "digest"
WORD_FILES = (".docx", ".doc")
#: A batch not back within this is cancelled (direct_model BATCH_WINDOW_S); less than MIN_WINDOW_S before the
#: wall and none is submitted.
BATCH_WINDOW_S, MIN_WINDOW_S = 3600.0, 300.0
#: A file shorter than this gets no summary: its text is enough.
SUMMARY_MIN_CHARS = 8000
SUMMARY_CHARS, SUMMARY_MAX_TOKENS = 120_000, 8000
BRIEF = Path(__file__).resolve().parents[1] / "ops-machine" / "finisher" / "prepare-summary-brief.md"
_CITE = re.compile(r"\((?P<file>[^()]+), page (?P<page>\d+)\)\s*$")
_FIGURE = re.compile(r"\$?\d[\d,]*(?:\.\d+)?(?:[/-]\d{1,4}){0,2}")
_SAFE = re.compile(r"[^\w.\- ]+")
Outcome = dict[str, Any]


def matter_side(row_home: Path) -> Path:
    """The row's laid-out matter, outside its home: ``~/workrunner/.matter/<row>``."""
    return Path(row_home).parent / MATTERS / Path(row_home).name


def records_dir(row_home: Path) -> Path:
    """Where chron_records.lay_out wrote the row's records (its manifest.json): ``~/workrunner/.matter/<row>/records``."""
    return matter_side(row_home) / RECORDS


def _log(line: str) -> None:
    print(line, file=sys.stderr)


def _outcome(state: str, marker: str, spent: float = 0.0, code: str | None = None) -> Outcome:
    return {"state": state, "marker": marker, "spent_usd": round(spent, 6), "code": code}


# ---- spend -----------------------------------------------------------------------------------------------


def spent_on(row_home: Path, prefix: str = "") -> float:
    """What the row's runs reported spending (bin/ops-monitor-worker's sum: each file's lines that open ``{``)."""
    total = 0.0
    for p in sorted((row_home / RUNS).glob(f"{prefix}*.json")):
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("{"):
                try:
                    total += float(json.loads(line).get("total_cost_usd") or 0)
                except (ValueError, AttributeError, TypeError):
                    continue
    return total


def prepare_ceiling(row_home: Path, cap_usd: float) -> float:
    """What prepare may still spend on the row: half its cap, less what earlier prepares spent."""
    return max(0.0, cap_usd / 2 - spent_on(row_home, "prepare-"))


def record_spend(row_home: Path, spent: float, kind: str = "prepare") -> Path:
    """One single-line ``{"total_cost_usd": x}`` in a new worker-runs/<kind>-<n>.json, created exclusively: two
    writers never share a file."""
    runs = row_home / RUNS
    runs.mkdir(parents=True, exist_ok=True)
    pattern = re.compile(rf"{kind}-(\d+)\.json")
    n = max((int(m.group(1)) for p in runs.iterdir() if (m := pattern.fullmatch(p.name))), default=0) + 1
    while True:
        path = runs / f"{kind}-{n}.json"
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            n += 1
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"total_cost_usd": round(spent, 6)}) + "\n")
        return path


class Purse:
    """What may still be spent, and what was: projections are each request's most (direct_model ``price``)."""

    def __init__(self, left: float) -> None:
        from jobs.budget import Pricing  # pyright: ignore[reportMissingImports] - the jobs runner
        from workrunner_adapters import direct_model

        self.pricing = Pricing.load(direct_model.PRICING)
        self.left, self.spent, self.paid = left, 0.0, False
        #: Each stage's request shape, for the doorway's own checks: (model, images per item, max tokens, chars).
        self.shapes: dict[str, tuple[str, int, int, int]] = {}

    def project(self, model: str, *, chars: int, images: int, items: int, max_tokens: int, batch: bool) -> float:
        from workrunner_adapters.direct_model import CHARS_PER_TOKEN, IMAGE_TOKENS

        rate = self.pricing.rate_for(model)
        tokens_in = chars // CHARS_PER_TOKEN + images * IMAGE_TOKENS
        cents = tokens_in * rate.input_per_million_cents * self.pricing.cache_write_multiplier
        cents += items * max_tokens * rate.output_per_million_cents
        return cents / 1e8 * (self.pricing.batch_multiplier if batch else 1.0)

    def fits(self, cost: float) -> bool:
        return self.spent + cost <= self.left + 1e-9

    def _hold(self, cost: float) -> None:
        from jobs.limits import LimitHold  # pyright: ignore[reportMissingImports] - the jobs runner

        if not self.fits(cost):
            raise LimitHold("prepare_ceiling", "prepare_ceiling: the request would pass what the row allows")
        self.paid = True

    def gate_batch(self, stage: str, n: int, chars: int) -> None:
        model, images, max_tokens, _ = self.shapes[stage]
        self._hold(self.project(model, chars=chars, images=images * n, items=n, max_tokens=max_tokens, batch=True))

    def gate_one(self, stage: str) -> None:
        model, images, max_tokens, chars = self.shapes[stage]
        self._hold(self.project(model, chars=chars, images=images, items=1, max_tokens=max_tokens, batch=False))

    def take(self, model: str, result: Any) -> None:
        from jobs.ledger import usage_dict  # pyright: ignore[reportMissingImports] - the jobs runner

        row = {"model": model, **usage_dict(result.usage), "batch": bool(getattr(result, "batch", False))}
        self.spent += self.pricing.price_row(row)


# ---- the paid reads --------------------------------------------------------------------------------------


class _SeatStore(seat_order.SeatPageStore):
    """The seat's page store, asked at most seat_order.MAX_PAGES pages at a time; a seat that cannot answer
    holds nothing (the page is read some other way), never a failed prepare."""

    def readings(self, sha: str, pages: list[int]) -> dict[int, str]:
        out: dict[int, str] = {}
        for i in range(0, len(pages), seat_order.MAX_PAGES):
            try:
                out |= super().readings(sha, pages[i : i + seat_order.MAX_PAGES])
            except Exception:  # noqa: BLE001 - an unreachable seat is an empty store here
                return out
        return out


class _Renderer:
    """A page's picture as the seat's chronology renders it (jobs.stages.vision ``render_page``), one file open."""

    def __init__(self) -> None:
        self.path: Path | None = None
        self.doc: Any = None

    def __call__(self, path: Path, page: int, name: str) -> str:
        import pymupdf  # pyright: ignore[reportMissingImports] - the jobs runner
        from jobs.stages.vision import render_page  # pyright: ignore[reportMissingImports] - the jobs runner

        if path != self.path:
            self.close()
            self.doc, self.path = pymupdf.open(str(path)), path
        return render_page(self.doc[page - 1], _log, name, page)

    def close(self) -> None:
        if self.doc is not None:
            self.doc.close()
        self.doc = self.path = None


class Reader:
    """One row's paid reads: its doorway's client, its purse, the page store it keeps answers in."""

    def __init__(self, work: Path, matter: str, client: Any, purse: Purse, page_root: Path,
                 render: Callable[[Path, int, str], str] | None = None) -> None:  # fmt: skip
        from jobs.matter import paid, policy  # pyright: ignore[reportMissingImports] - the jobs runner
        from workrunner_adapters import chron_page_store

        self.work, self.matter, self.client, self.purse = work, matter, client, purse
        self.vision_model = models.of("prepare:vision")
        self.method = paid.method(policy.CHRONOLOGY, self.vision_model).version
        page_root.mkdir(parents=True, exist_ok=True)
        self.store = chron_page_store.open_store(page_root)
        self.render = render or _Renderer()

    def door(self, window: float, batched: bool) -> Any:
        from jobs.ledger import Ledger  # pyright: ignore[reportMissingImports] - the jobs runner
        from jobs.llm import Doorway  # pyright: ignore[reportMissingImports] - the jobs runner

        self.work.mkdir(parents=True, exist_ok=True)
        return Doorway(ledger=Ledger(self.work / "usage-ledger.jsonl"), client=self.client, log=_log,
                       batch_stages=frozenset({VISION, DIGEST}) if batched else frozenset(),
                       max_wait_s=max(window, 1.0), before_request=self.purse.gate_one,
                       before_batch=self.purse.gate_batch)  # fmt: skip

    def window(self, stage: str, deadline: float | None) -> float:
        """How long the stage's batch may be waited on: to the wall, and no claim past BATCH_WINDOW_S."""
        from jobs.batch_files import batch_files  # pyright: ignore[reportMissingImports] - the jobs runner

        left = BATCH_WINDOW_S if deadline is None else deadline - time.monotonic()
        ages = [
            time.time() - _stamp(rec.get("submitted_ts")) for rec in batch_files(self.work / "batch", stage).values()
        ]
        return min(left, BATCH_WINDOW_S - max(ages, default=0.0))

    def claimed(self, stage: str) -> bool:
        from jobs.batch_files import batch_files  # pyright: ignore[reportMissingImports] - the jobs runner

        return bool(batch_files(self.work / "batch", stage))

    def give_up(self, stage: str) -> None:
        """Every claimed batch of the stage cancelled and forgotten (what finished in it is still billed)."""
        from jobs.batch_files import batch_files  # pyright: ignore[reportMissingImports] - the jobs runner

        for fn, rec in batch_files(self.work / "batch", stage).items():
            try:
                self.client.messages.batches.cancel(str(rec.get("id")))
            except Exception as exc:  # noqa: BLE001 - a batch that cannot be cancelled ends on its own
                _log(f"  prepare: could not cancel a batch: {type(exc).__name__}")
            (self.work / "batch" / fn).unlink(missing_ok=True)

    def page_cost(self, n: int, batch: bool) -> float:
        from jobs.stages.vision import MAX_TOKENS, SYSTEM, USER_TEXT  # pyright: ignore[reportMissingImports]

        chars = n * (len(SYSTEM) + len(USER_TEXT))
        return self.purse.project(self.vision_model, chars=chars, images=n, items=n, max_tokens=MAX_TOKENS, batch=batch)

    def pages(self, wanted: list[tuple[dict[str, Any], int]], window: float, batched: bool) -> tuple[dict[tuple[str, int], str], bool]:  # fmt: skip
        """Each wanted (entry, page) read by the seat chronology's own page read; ({(sha, page): text}, whether
        a batch is still processing). An answer is kept in the page store; a failed or refused page stays unread."""
        from jobs.limits import LimitHold  # pyright: ignore[reportMissingImports] - the jobs runner
        from jobs.stages import page_images, vision  # pyright: ignore[reportMissingImports] - the jobs runner

        by_id = {_rid(e): e for e, _ in wanted}
        got: dict[tuple[str, int], str] = {}
        self.purse.shapes[VISION] = (
            self.vision_model,
            1,
            vision.MAX_TOKENS,
            len(vision.SYSTEM) + len(vision.USER_TEXT),
        )

        def on_result(item: Any, result: Any, error: str | None) -> None:
            if result is None or error is not None:
                return
            self.purse.take(self.vision_model, result)
            entry, page = by_id[item.meta["id"]], int(item.meta["page"])
            if result.stop_reason in ("end_turn", "stop_sequence") and result.text.strip():
                if self.store is not None:
                    self.store.put(entry["sha256"], page, self.method, result.text, self.matter, stop_reason=result.stop_reason)  # fmt: skip
                got[(entry["sha256"], page)] = vision.handwriting_field(result.text)

        def items() -> Iterator[Any]:
            for entry, page in wanted:
                rec = {"id": _rid(entry), "name": entry["name"]}
                yield vision.page_item(rec, page, self.render(Path(entry["_path"]), page, entry["name"]))

        door, waiting = self.door(window, batched), False
        try:
            for group in page_images.byte_groups(items(), vision._image_bytes):
                waiting |= bool(door.batch_call(VISION, group, on_result, model=self.vision_model, system=vision.SYSTEM,
                                                max_tokens=vision.MAX_TOKENS, effort="", cache_blocks=("system",),
                                                batch_dir=self.work / "batch").timed_out)  # fmt: skip
        except LimitHold:
            _log("  prepare: the ceiling holds; the rest of the pages are left unread")
        finally:
            if self.store is not None:
                self.store.flush()
            if isinstance(self.render, _Renderer):
                self.render.close()
        return got, waiting


def _rid(entry: dict[str, Any]) -> str:
    return "p" + str(entry["sha256"])[:20]


def _stamp(text: Any) -> float:
    try:
        return time.mktime(time.strptime(str(text), "%Y-%m-%dT%H:%M:%S"))
    except (TypeError, ValueError):
        return time.time()


# ---- the layout ------------------------------------------------------------------------------------------


def _kind(path: Path | None, default: str = "pdf") -> str:
    ext = path.suffix.lower() if path else ""
    kinds = {".pdf": "pdf", ".docx": "docx", ".doc": "doc", ".msg": "email", ".eml": "email"}
    return kinds.get(ext, "image" if ext in CR.IMAGES else default)


def _modified(path: Path | None) -> str | None:
    if path is None or not path.exists():
        return None
    return datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat(timespec="seconds")


def _entry(name: str, file_id: str, path: Path | None, *, kind: str, source: Path | None = None, **over: Any) -> dict[str, Any]:  # fmt: skip
    sha = over.pop("sha256", None) or (CR.sha256_of(path) if path is not None and path.is_file() else None)
    return {"name": name, "file_id": file_id, "sha256": sha, "pages": 0, "modified": _modified(source or path),
            "kind": kind, "read": [], "no_text": [], "not_read": None, "text": None, "summary": None,
            "_path": str(path) if path else None, "_pages": {}, **over}  # fmt: skip


def _laid(records: Path, manifest: dict[str, Any], sources: dict[str, Path]) -> list[dict[str, Any]]:
    """The manifest's records and Word files as index entries, each page's text where it has a layer."""
    where = json.loads((records / CR.INDEX).read_text(encoding="utf-8"))
    out = []
    for f in manifest["files"]:
        path = Path(where[f["file_id"] or f["file"]])
        source = sources.get(str(f.get("parent_file_id") or f["file_id"]))
        e = _entry(f["file"], f["file_id"], path, kind=_kind(path), source=source, pages=int(f["page_count"]),
                   sha256=f.get("sha256"), _parent=f.get("parent_file_id"))  # fmt: skip
        for p in f["pages"]:
            if p.get("text"):
                e["_pages"][int(p["page"])] = (records / p["text"]).read_text(encoding="utf-8")
        out.append(e)
    for d in manifest["documents"]:
        path = sources.get(d["file_id"])
        out.append(_entry(d["file"], d["file_id"], path, kind="docx", pages=1,
                          _pages={1: (records / d["text"]).read_text(encoding="utf-8")}))  # fmt: skip
    return out


def lay_out(matter_dir: Path, records: Path, tools: CR.PdfTools, own_records: bool) -> list[dict[str, Any]]:
    """Every file of the matter as an index entry (``_pages``: the text read so far, ``_path``: its bytes)."""
    CR.lay_out(matter_dir, records, tools)
    manifest = json.loads((records / CR.MANIFEST).read_text(encoding="utf-8"))
    sources = {CR.split_id(p.name)[0] or CR.split_id(p.name)[1]: p for p in matter_dir.iterdir() if p.is_file()}
    entries = _laid(records, manifest, sources)
    unread = {u["file_id"] for u in manifest["not_read"]}
    own = manifest["own_delivery"]
    if own and own_records:  # a file named like an exhibit is a chronology's own delivery, but a draft's record
        lay = CR._Layout(records / OWN, tools)
        for o in own:
            path = sources[o["file_id"] or o["file"]]
            (lay.word if path.suffix.lower() in (CR.WORD, *CR.OLD_WORD) else lay.record)(path, o["file"], o["file_id"])
        (records / OWN / CR.INDEX).write_text(json.dumps(lay.index), encoding="utf-8")
        entries += _laid(records / OWN, lay.manifest(), sources)
        manifest["not_read"] += lay.unread
    else:
        entries += [_entry(o["file"], o["file_id"], sources.get(o["file_id"]), kind="pdf", not_read="own_delivery") for o in own]  # fmt: skip
    for fid, path in sources.items():
        if path.suffix.lower() in CR.EMAILS and fid not in unread:
            entries.append(_email(path, fid))
    for u in manifest["not_read"]:
        path = sources.get(u["file_id"])
        entries.append(_entry(u["file"], u["file_id"], path, kind=_kind(path, "other"), not_read=_why(path, u["why"])))
    entries += _subfolder_and_attached_word(matter_dir, records)
    by_id = {e["file_id"]: e for e in entries}
    for d in manifest["duplicates"]:
        first = by_id.get(d["duplicate_of"]) or {}
        entries.append({**first, "name": d["file"], "file_id": d["file_id"], "duplicate_of": first.get("name")})
    return entries


def _read_word(path: Path) -> str | None:
    try:
        from jobs.matter.word import record_docx_text  # pyright: ignore[reportMissingImports] - the jobs runner

        return record_docx_text(path) if path.suffix.lower() == CR.WORD else None
    except Exception:  # noqa: BLE001 - a Word file no reader opens is still copied, its text not read
        return None


def _word_entry(name: str, file_id: str, path: Path, source: Path) -> dict[str, Any]:
    text = _read_word(path)
    return _entry(name, file_id, path, kind=_kind(path), source=source, pages=1 if text else 0,
                  _pages={1: text} if text else {}, not_read=None if text else CR.WORD_NOT_READ,
                  _parent=file_id.partition("#")[0] if "#" in file_id else None)  # fmt: skip


def _subfolder_and_attached_word(matter_dir: Path, records: Path) -> list[dict[str, Any]]:
    """The Word files lay_out does not walk: any in a subfolder, and each attached to a saved email (its bytes
    written beside the records, outside the row)."""
    out = []
    for path in sorted(p for p in matter_dir.rglob("*") if p.is_file() and p.parent != matter_dir):
        if path.suffix.lower() in WORD_FILES:
            fid, name = CR.split_id(path.name)
            out.append(_word_entry(name, fid or str(path.relative_to(matter_dir)), path, path))
    for mail in sorted(p for p in matter_dir.iterdir() if p.is_file() and p.suffix.lower() in CR.EMAILS):
        fid, name = CR.split_id(mail.name)
        try:
            attached = CR.email_attachments(mail)
        except Exception:  # noqa: BLE001 - an email no reader opens is listed unread already
            continue
        for k, (att, data, _error) in enumerate(attached, start=1):
            if data is None or Path(att).suffix.lower() not in WORD_FILES:
                continue
            laid = records / ".word" / f"{_SAFE.sub('_', fid)}-{k}{Path(att).suffix.lower()}"
            laid.parent.mkdir(parents=True, exist_ok=True)
            laid.write_bytes(data)
            out.append(_word_entry(f"{Path(name).stem} - {Path(att).name}", f"{fid}#{k}", laid, mail))
    return out


def _email(path: Path, file_id: str) -> dict[str, Any]:
    """A saved email's own words as one page (its attachments are files of their own)."""
    from workrunner_adapters import doc_pages

    name = CR.split_id(path.name)[1]
    try:
        text = doc_pages.email_text(path)
    except Exception:  # noqa: BLE001 - an email no reader opens is listed unread
        return _entry(name, file_id, path, kind="email", not_read=CR.EMAIL_UNREADABLE)
    return _entry(name, file_id, path, kind="email", pages=1, _pages={1: text})


def _why(path: Path | None, why: str) -> str:
    """lay_out's code, or ``pdf_locked`` for a PDF that opens only with a password."""
    if why != CR.UNREADABLE_PDF or path is None:
        return why
    try:
        import pymupdf  # pyright: ignore[reportMissingImports] - the jobs runner
        from jobs import unopened  # pyright: ignore[reportMissingImports] - the jobs runner

        with pymupdf.open(str(path)) as doc:
            return LOCKED if unopened.locked(doc) else why
    except Exception:  # noqa: BLE001 - not openable at all: lay_out's own code stands
        return why


# ---- the record and the wall -----------------------------------------------------------------------------


def read_record(seat: Any, matter: str, work: Path) -> dict[str, Any]:
    """The seat's matter record and the firm's privilege settings (seat_matter_record.py), and the matter's
    parties (seat_order ``matter_parties``); every field null and no privilege when the seat does not answer."""
    from workrunner_adapters.seat_matter_record import FIELDS

    def ask(op: str, args: dict[str, Any]) -> dict[str, Any]:
        try:
            got = seat(op, args) if seat is not None else {}
        except Exception:  # noqa: BLE001 - a seat that cannot answer: fail closed, never a failed prepare
            return {}
        return got if isinstance(got, dict) and got.get("ok") else {}

    got = ask("matter_record", {"matter_id": matter})
    work.mkdir(parents=True, exist_ok=True)
    parties = []
    if ask("matter_parties", {"matter_id": matter, "dest": str(work / "parties.json")}):
        parties = json.loads((work / "parties.json").read_text(encoding="utf-8")).get("parties") or []
    record = {k: (got.get("record") or {}).get(k) for k in FIELDS}
    return {"matter": matter, "read": bool(got), **record, "parties": parties, "_privilege": got.get("privilege")}


def _parties(path: Path) -> tuple[str, list[str]] | None:
    """(sender, recipients) of a saved email by address, the demand lane's reader for a .msg; None unreadable."""
    try:
        if path.suffix.lower() == ".msg":
            from jobs.demand.pull import _open_msg  # pyright: ignore[reportMissingImports] - the jobs runner

            msg = _open_msg(path)
            return None if msg is None else (str(msg["sender"]), list(msg["recipients"]))
        m = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
        rcpt = [a for h in ("To", "Cc", "Bcc") for a in contract_wall.addresses(m.get(h))]
        return (next(iter(contract_wall.addresses(m.get("From"))), ""), rcpt)
    except Exception:  # noqa: BLE001 - an email no reader opens cannot be placed: it is walled
        return None


def wall(entries: list[dict[str, Any]], record: dict[str, Any]) -> None:
    """Each saved email the wall holds out, its attachments with it, and each printed email: ``walled``."""
    privilege = record.get("_privilege") or None
    client = set(record.get("client_emails") or [])
    firm = tuple(privilege["firm_domains"]) if privilege else ()
    consumer = tuple(privilege["consumer_domains"]) if privilege else ()
    held: set[str] = set()
    for e in entries:
        if e["kind"] == "email" and e.get("_path") and not e.get("duplicate_of"):
            who = _parties(Path(e["_path"])) if privilege else None
            if who is None or contract_wall.wall_reason(who[0], who[1], firm, client, consumer):
                held.add(e["file_id"])
    for e in entries:
        text = "\n".join(e["_pages"][n] for n in sorted(e["_pages"]))[:3000]
        printed = privilege and e["kind"] != "email" and contract_wall.printed_email_wall(text, firm, consumer, client)
        if e["file_id"] in held or e.get("_parent") in held or printed:
            e.update(walled=True, _pages={})


# ---- writing it out --------------------------------------------------------------------------------------


def _safe(name: str, taken: set[str]) -> str:
    base = _SAFE.sub("_", name).strip()[:120] or "file"
    shown, n = base, 2
    while shown.casefold() in taken:
        stem, ext = os.path.splitext(base)
        shown, n = f"{stem} ({n}){ext}", n + 1
    taken.add(shown.casefold())
    return shown


def write_texts(out: Path, entries: list[dict[str, Any]]) -> None:
    """text/<file>.txt for each entry with a page read, word/<file> for each Word file, and the page lists."""
    (out / TEXT).mkdir(parents=True, exist_ok=True)
    (out / WORD).mkdir(parents=True, exist_ok=True)
    taken: set[str] = set()
    words: set[str] = set()
    for e in entries:
        if e.get("duplicate_of"):
            continue
        if e.get("walled"):
            e.update(read=[], no_text=[], text=None, summary=None)
            continue
        if e["_path"] and Path(e["_path"]).suffix.lower() in WORD_FILES and not e.get("word"):
            e["word"] = f"{WORD}/{_safe(e['name'], words)}"
            shutil.copyfile(e["_path"], out / e["word"])
        if e["not_read"]:
            continue
        e["read"] = sorted(e["_pages"])
        e["no_text"] = [n for n in range(1, e["pages"] + 1) if n not in e["_pages"]]
        if e["_pages"]:
            e["text"] = e.get("text") or f"{TEXT}/{_safe(e['name'], taken)}.txt"
            body = "".join(page_block(e["name"], n, e["_pages"][n]) for n in e["read"])
            (out / e["text"]).write_text(body, encoding="utf-8")
    originals = {e["name"]: e for e in entries if not e.get("duplicate_of")}
    for e in entries:
        if e.get("duplicate_of"):
            first = originals.get(e["duplicate_of"]) or {}
            e.update(
                {
                    k: first.get(k)
                    for k in ("read", "no_text", "text", "summary", "pages", "walled", "word")
                    if k in first
                }
            )


def write_index(out: Path, matter: str, entries: list[dict[str, Any]], record: dict[str, Any]) -> None:
    files = [{k: v for k, v in e.items() if not k.startswith("_")} for e in entries]
    pages_read = {e["sha256"]: len(e["read"]) for e in entries if e["sha256"] and not e.get("duplicate_of")}
    body = json.dumps({"matter": matter, "files": files, "pages_read": pages_read}, indent=1)
    (out / INDEX).write_text(body, encoding="utf-8")
    shown = {k: v for k, v in record.items() if not k.startswith("_")}
    (out / RECORD).write_text(json.dumps(shown, indent=1), encoding="utf-8")


# ---- the summaries ---------------------------------------------------------------------------------------


def _chunks(text: str) -> list[str]:
    """A file's text in pieces of at most SUMMARY_CHARS, cut at a page head."""
    out, held = [], ""
    for p in re.split(r"(?m)^(?==== .+ \| page \d+ ===$)", text):
        if held and len(held) + len(p) > SUMMARY_CHARS:
            out.append(held)
            held = ""
        held += p
    return [*out, held] if held else out


def checked(text: str, entry: dict[str, Any]) -> str:
    """Only the summary lines that cite one of this file's pages read, and whose every number and date is on
    that page (documents/cited.py ``holds``, the claim check's own rule)."""
    from packs.law_ca.documents.cited import holds

    kept = []
    for line in text.splitlines():
        m = _CITE.search(line)
        page = entry["_pages"].get(int(m["page"])) if m and m["file"].strip() == entry["name"] else None
        if page is not None and all(holds(v, page) for v in _FIGURE.findall(line[: m.start()])):  # type: ignore[union-attr]
            kept.append(line.rstrip())
    return "\n".join(kept) + ("\n" if kept else "")


def _summary_cost(purse: Purse, model: str, brief: str, pieces: list[str]) -> float:
    return purse.project(model, chars=sum(map(len, pieces)) + len(brief) * len(pieces), images=0, items=len(pieces),
                         max_tokens=SUMMARY_MAX_TOKENS, batch=True)  # fmt: skip


def summarize(reader: Reader, out: Path, cache: Path, entries: list[dict[str, Any]], model: str, window: float) -> bool:  # fmt: skip
    """summary/<file>.md for each long file: from the cache, else one batched call per piece while the ceiling
    holds. True when a batch is still processing."""
    from jobs.limits import LimitHold  # pyright: ignore[reportMissingImports] - the jobs runner
    from jobs.llm import Item  # pyright: ignore[reportMissingImports] - the jobs runner

    brief = BRIEF.read_text(encoding="utf-8")
    key = hashlib.sha256(f"{brief}\n{model}".encode()).hexdigest()[:12]
    (out / SUMMARY).mkdir(parents=True, exist_ok=True)
    (cache / SUMMARY).mkdir(parents=True, exist_ok=True)
    todo: dict[str, tuple[dict[str, Any], Path, list[str]]] = {}
    planned = 0.0
    for e in entries:
        if not e.get("text") or e.get("duplicate_of") or e.get("walled"):
            continue
        text = (out / e["text"]).read_text(encoding="utf-8")
        if len(text) < SUMMARY_MIN_CHARS:
            continue
        part = "-" + hashlib.sha256(json.dumps(e["read"]).encode()).hexdigest()[:8] if e["no_text"] else ""
        kept = cache / SUMMARY / f"{e['sha256']}-{key}{part}.md"
        if kept.is_file():
            e["summary"] = _place(out, e, kept)
            continue
        pieces = _chunks(text)
        cost = _summary_cost(reader.purse, model, brief, pieces)
        if reader.purse.fits(planned + cost):
            todo[e["sha256"]], planned = (e, kept, pieces), planned + cost
    if not todo:
        return False
    answers: dict[str, str] = {}
    items = [Item(f"s{sha[:20]}-{i}", [{"role": "user", "content": [{"type": "text", "text": f"File: {e['name']}\n\n{p}"}]}])
             for sha, (e, _k, pieces) in todo.items() for i, p in enumerate(pieces)]  # fmt: skip
    reader.purse.shapes[DIGEST] = (model, 0, SUMMARY_MAX_TOKENS, len(brief) + SUMMARY_CHARS)

    def on_result(item: Any, result: Any, error: str | None) -> None:
        if result is not None and error is None:
            reader.purse.take(model, result)
            if result.stop_reason in ("end_turn", "stop_sequence"):
                answers[item.custom_id] = result.text

    try:
        summary = reader.door(window, batched=True).batch_call(
            DIGEST, items, on_result, model=model, system=brief, max_tokens=SUMMARY_MAX_TOKENS, batch_dir=reader.work / "batch")  # fmt: skip
    except LimitHold:
        return False
    for sha, (e, kept, pieces) in todo.items():
        got = [answers.get(f"s{sha[:20]}-{i}") for i in range(len(pieces))]
        text = checked("\n".join(g for g in got if g), e) if all(g is not None for g in got) else ""
        if text.strip():
            kept.write_text(text, encoding="utf-8")
            e["summary"] = _place(out, e, kept)
    return bool(summary.timed_out)


def _place(out: Path, entry: dict[str, Any], kept: Path) -> str:
    rel = f"{SUMMARY}/{Path(str(entry['text'])).stem}.md"
    shutil.copyfile(kept, out / rel)
    return rel


# ---- prepare ---------------------------------------------------------------------------------------------


@contextmanager
def matter_lock(cache: Path) -> Iterator[bool]:
    """The matter's prepared-cache folder held by this row alone (two rows on one matter at once), or False."""
    cache.mkdir(parents=True, exist_ok=True)
    fd = os.open(cache / ".lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True
    finally:
        os.close(fd)


def _matter_key(matter: str) -> str:
    return _SAFE.sub("_", matter).replace(" ", "_") or "_"


def _client(client: Any) -> Any:
    if client is not None:
        return client
    from workrunner_adapters.wrapper_api import WrapperClient

    return WrapperClient()


def _has_key(client: Any) -> bool:
    ready = getattr(type(client), "ready", None)
    return not callable(ready) or bool(client.ready())


def prepare(row_home: Path, matter_dir: Path, seat: Any, row: dict[str, Any], cap_usd: float, *,
            client: Any = None, tools: CR.PdfTools | None = None, render: Callable[[Path, int, str], str] | None = None,
            deadline: float | None = None) -> Outcome:  # fmt: skip
    """The row's matter prepared (module doc). ``deadline``: the sitting's pause point (monotonic)."""
    row_home = Path(row_home)
    out, matter = row_home / PREPARED, str(row.get("matter_id") or "")
    if not matter:
        return _outcome("ready", "no_matter", code="no_matter")  # nothing to prepare: the task says so
    if (out / READY).exists():
        return _outcome("ready", "prepare.ready")
    client = _client(client)
    if not _has_key(client):
        return _outcome("failed", f"needs_smd:{NO_KEY}", code=NO_KEY)
    with matter_lock(row_home.parent / CACHE / _matter_key(matter)) as held:
        if not held:
            return _outcome("continue", "prepare.0.0")
        purse = Purse(prepare_ceiling(row_home, cap_usd))
        side = matter_side(row_home)
        reader = Reader(side / WORK, matter, client, purse, row_home.parent / PAGE_STORE, render)
        try:
            ended = _prepare(reader, Path(matter_dir), out, side / RECORDS, seat, row, tools or CR.Poppler(), deadline, cap_usd)  # fmt: skip
        except CR.NoSpace:
            ended = _outcome("failed", "needs_smd:no_space", code="no_space")
        if purse.paid:
            record_spend(row_home, purse.spent)
        return {**ended, "spent_usd": round(purse.spent, 6)}


def _store_pages(entries: list[dict[str, Any]], stores: Any, skip: set[str]) -> list[tuple[dict[str, Any], int]]:
    """Each record page with no text filled from the stores that hold it; the (entry, page)s still unread."""
    from jobs.stages.vision import handwriting_field  # pyright: ignore[reportMissingImports] - the jobs runner

    wanted = []
    for e in entries:
        if e["not_read"] or e.get("walled") or e.get("duplicate_of") or e["kind"] not in ("pdf", "image"):
            continue
        if e["file_id"] in skip:
            continue
        missing = [n for n in range(1, e["pages"] + 1) if n not in e["_pages"]]
        held = stores.readings(e["sha256"], missing) if missing and stores.on else {}
        e["_pages"] |= {n: handwriting_field(t) for n, t in held.items()}
        wanted += [(e, n) for n in missing if n not in held]
    return wanted


def chronology_gate(seat: Any, row: dict[str, Any], records: Path, entries: list[dict[str, Any]], cap_usd: float) -> tuple[str | None, set[str]]:  # fmt: skip
    """A chronology's pages against the seat's page allowance, read as the chronology reads it (chron_facts):
    (the failing code or None, the file ids a delivery already covers)."""
    try:
        facts = seat("chron_facts", {"job": str(row.get("id") or ""), "matter_id": str(row["matter_id"]),
                                     "request_ref": "", "cap_usd": cap_usd})  # fmt: skip
    except Exception:  # noqa: BLE001 - the allowance cannot be read: nothing is paid
        facts = {}
    if not facts.get("ok"):
        return WAITING, set()
    covered = set(CR.expand_covered(records, list(facts.get("covered") or [])))
    pages = sum(e["pages"] for e in entries if e["kind"] in ("pdf", "image") and not e.get("walled")
                and not e.get("duplicate_of") and not e["not_read"] and e["file_id"] not in covered)  # fmt: skip
    limits = facts.get("limits") or {}
    if limits.get("overage") != "proceed" and pages > max(int(limits.get("pages_left") or 0), 0):
        return WAITING, covered
    return None, covered


def _prepare(reader: Reader, matter_dir: Path, out: Path, records: Path, seat: Any, row: dict[str, Any],
             tools: CR.PdfTools, deadline: float | None, cap_usd: float) -> Outcome:  # fmt: skip
    chronology = str((row.get("envelope") or {}).get("lane") or "") == "medchron"
    entries = lay_out(matter_dir, records, tools, own_records=not chronology)
    record = read_record(seat, reader.matter, reader.work)
    wall(entries, record)
    covered: set[str] = set()
    if chronology:
        code, covered = chronology_gate(seat, row, records, entries, cap_usd)
        if code:
            return _outcome("failed", f"needs_smd:{code}", code=code)
    root = reader.store.root if reader.store is not None else None
    wanted = _store_pages(
        entries, order_pages.chained(_SeatStore(seat) if seat is not None else None, root=root), covered
    )
    wall(entries, record)  # a printed email's text may have come from a store
    wanted = [(e, n) for e, n in wanted if not e.get("walled")]
    fits = reader.purse.fits(reader.page_cost(len(wanted), batch=True))
    if chronology and wanted and not fits:
        return _outcome("failed", f"needs_smd:{OVER}", code=OVER)  # never part of a chronology's records
    if wanted and fits:  # all or none: past the ceiling every page is listed no_text, read on demand
        window = reader.window(VISION, deadline)
        if window < MIN_WINDOW_S and not reader.claimed(VISION):
            return _paused(out, reader.matter, entries, record)
        got, waiting = reader.pages(wanted, window, batched=True)
        for e, n in wanted:
            if (e["sha256"], n) in got:
                e["_pages"][n] = got[(e["sha256"], n)]
        if waiting and chronology:
            return _paused(out, reader.matter, entries, record)
        if waiting:
            reader.give_up(VISION)  # not back by the wall: the rest no_text, never read at full price
        wall(entries, record)
    write_texts(out, entries)
    window = reader.window(DIGEST, deadline)
    if window < MIN_WINDOW_S and not reader.claimed(DIGEST):
        return _paused(out, reader.matter, entries, record)
    model = models.of("prepare:summary:medchron" if chronology else "prepare:summary")
    if summarize(reader, out, out.parent.parent / CACHE / _matter_key(reader.matter), entries, model, window):
        if chronology:
            return _paused(out, reader.matter, entries, record)
        reader.give_up(DIGEST)
    write_index(out, reader.matter, entries, record)
    (out / READY).write_text("", encoding="utf-8")
    return _outcome("ready", "prepare.ready")


def _paused(out: Path, matter: str, entries: list[dict[str, Any]], record: dict[str, Any]) -> Outcome:
    write_texts(out, entries)
    write_index(out, matter, entries, record)
    pages = sum(len(e["read"]) for e in entries if not e.get("duplicate_of"))
    summaries = sum(1 for e in entries if e.get("summary") and not e.get("duplicate_of"))
    return _outcome("continue", f"prepare.{pages}.{summaries}")


# ---- the worker's read, on demand ------------------------------------------------------------------------


def parse_pages(text: str) -> list[int]:
    """ "3-5,9" -> [3, 4, 5, 9]; ValueError on anything else."""
    out: set[int] = set()
    for part in text.replace(" ", "").split(","):
        lo, _, hi = part.partition("-")
        a, b = int(lo), int(hi or lo)
        if a < 1 or b < a:
            raise ValueError(part)
        out |= set(range(a, b + 1))
    return sorted(out)


def _where(records: Path) -> dict[str, str]:
    try:
        return dict(json.loads((records / CR.INDEX).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}


def read_pages(row_home: Path, file: str, pages: list[int], *, client: Any = None,
               render: Callable[[Path, int, str], str] | None = None) -> dict[str, Any]:  # fmt: skip
    """The named pages of one prepared file read, store-first, then directly, within the row's read allowance;
    its text and the index updated. ``{"ok", "text", "read", "no_text", "error"?}``."""
    from jobs.stages.vision import handwriting_field  # pyright: ignore[reportMissingImports] - the jobs runner

    out = row_home / PREPARED
    index = json.loads((out / INDEX).read_text(encoding="utf-8"))
    entry = next((f for f in index["files"] if file in (f["name"], f["file_id"]) and not f.get("duplicate_of")), None)
    if entry is None or entry.get("walled") or entry.get("not_read"):
        return {"ok": False, "error": "file_not_prepared" if entry is None else ("walled" if entry.get("walled") else str(entry["not_read"]))}  # fmt: skip
    try:
        allowance = float((row_home / ALLOWANCE).read_text().strip())
    except (OSError, ValueError):
        return {"ok": False, "error": "no_read_allowance"}
    left = allowance - spent_on(row_home, "read-")
    if left <= 0:
        return {"ok": False, "error": "read_allowance_spent"}
    client = _client(client)
    if not _has_key(client):
        return {"ok": False, "error": NO_KEY}
    side = matter_side(row_home)
    entry["_path"] = {**_where(side / RECORDS), **_where(side / RECORDS / OWN)}.get(entry["file_id"] or entry["name"])
    purse = Purse(left)
    reader = Reader(side / WORK, str(index["matter"]), client, purse, row_home.parent / PAGE_STORE, render)
    new = [n for n in pages if n in entry["no_text"]]
    store = order_pages.workspace_store(reader.store.root) if reader.store is not None else None
    got = {n: handwriting_field(t) for n, t in (order_pages.Chained(store).readings(entry["sha256"], new) if new and store else {}).items()}  # fmt: skip
    rest = [(entry, n) for n in new if n not in got]
    if rest and not purse.fits(reader.page_cost(len(rest), batch=False)):
        return {"ok": False, "error": "over_read_allowance"}
    if rest and entry["_path"]:
        read, _waiting = reader.pages(rest, 0.0, batched=False)  # directly: a call ends inside ten minutes
        got |= {n: t for (_s, n), t in read.items()}
    if purse.paid:
        record_spend(row_home, purse.spent, "read")
    _merge(out, index, entry, got)
    return {"ok": True, "text": str(out / entry["text"]) if entry.get("text") else None, "read": sorted(got),
            "no_text": entry["no_text"], "spent_usd": round(purse.spent, 6)}  # fmt: skip


def _merge(out: Path, index: dict[str, Any], entry: dict[str, Any], got: dict[int, str]) -> None:
    """The pages read into the file's text, in page order, and the index's lists after them."""
    entry.pop("_path", None)
    if not got:
        return
    if not entry.get("text"):
        taken = {Path(f["text"]).stem.casefold() for f in index["files"] if f.get("text")}
        entry["text"] = f"{TEXT}/{_safe(entry['name'], taken)}.txt"
    path = out / entry["text"]
    have = {n: t for (_f, n), t in split_pages(path.read_text(encoding="utf-8")).items()} if path.is_file() else {}
    have |= got
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(page_block(entry["name"], n, have[n]) for n in sorted(have)), encoding="utf-8")
    entry["read"] = sorted(have)
    entry["no_text"] = [n for n in entry["no_text"] if n not in have]
    for f in index["files"]:
        if f.get("duplicate_of") == entry["name"]:
            f.update({k: entry[k] for k in ("read", "no_text", "text")})
    if entry.get("sha256"):
        index["pages_read"][entry["sha256"]] = len(entry["read"])
    (out / INDEX).write_text(json.dumps(index, indent=1), encoding="utf-8")


# ---- purge and probe (gone means gone) -------------------------------------------------------------------


def purge(home: Path, matter: str) -> int:
    """The matter's prepared-cache folder removed; how many files went."""
    folder = home / CACHE / _matter_key(matter)
    n = sum(1 for p in folder.rglob("*") if p.is_file()) if folder.is_dir() else 0
    shutil.rmtree(folder, ignore_errors=True)
    return n


def probe(home: Path, matter: str) -> list[str]:
    folder = home / CACHE / _matter_key(matter)
    return sorted(str(p) for p in folder.rglob("*") if p.is_file() and p.name != ".lock") if folder.is_dir() else []


#: How long one ``prepare`` call from bin/ops-monitor may wait on its batches before it ends ``continue``.
SITTING_S = 3000.0


def again(row_home: Path, seat_app: str, repo: Path) -> str:
    """The row prepared again from the seat's own row (``handover_row``), as one line: ``ready``,
    ``continue:<marker>`` or ``failed:<code>``."""
    from workrunner_adapters.seat_calls import RealSeat

    seat = RealSeat(seat_app, repo, log=_log, scratch=matter_side(row_home) / "scratch")
    try:
        got = seat("handover_row", {"owed_id": row_home.name})
    except Exception as exc:  # noqa: BLE001 - an unreachable seat: the row is prepared on the next call
        return f"continue:prepare.unreachable.{type(exc).__name__}"
    if not got.get("ok"):
        return f"failed:handover_row_{got.get('error') or 'unread'}"
    try:
        cap = float((row_home / "cap_usd").read_text().strip())
    except (OSError, ValueError):
        return "failed:no_cap"
    end = prepare(row_home, row_home / "inputs" / "matter", seat, got["row"], cap,
                  deadline=time.monotonic() + SITTING_S)  # fmt: skip
    if end["state"] == "failed":
        return f"failed:{end['code']}"
    return "ready" if end["state"] == "ready" else f"continue:{end['marker']}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.prepare_matter")
    sub = ap.add_subparsers(dest="cmd", required=True)
    rd = sub.add_parser("read")
    for name in ("row", "file", "pages"):
        rd.add_argument(name)
    pr = sub.add_parser("prepare")
    pr.add_argument("row")
    pr.add_argument("--seat-app", required=True)
    pr.add_argument("--repo", required=True)
    for name in ("purge", "probe"):
        sub.add_parser(name).add_argument("--matter", required=True)
    for p in sub.choices.values():
        p.add_argument("--home", default=str(Path.home() / "workrunner"))
    args = ap.parse_args(argv)
    home = Path(args.home)
    if args.cmd == "purge":
        print(f"PURGED {purge(home, args.matter)}")
        return 0
    if args.cmd == "probe":
        left = probe(home, args.matter)
        print(f"PROBE {len(left)}")
        return 1 if left else 0
    if args.cmd == "prepare":
        print(again(home / args.row, args.seat_app, Path(args.repo)))
        return 0
    try:
        pages = parse_pages(args.pages)
    except ValueError:
        print("READ bad_pages", file=sys.stderr)
        return 2
    got = read_pages(home / args.row, args.file, pages)
    if not got["ok"]:
        print(f"READ {args.row} {got['error']}")
        return 1
    if got["text"]:
        print(got["text"])
    print(str(home / args.row / PREPARED / INDEX))
    print(f"READ {args.row} read {','.join(map(str, got['read'])) or 'none'} no_text {','.join(map(str, got['no_text'])) or 'none'}")  # fmt: skip
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["Outcome", "Purse", "Reader", "again", "matter_side", "records_dir", "chronology_gate", "main", "parse_pages", "prepare", "prepare_ceiling",
           "probe", "purge", "read_pages", "read_record", "record_spend", "spent_on", "wall"]  # fmt: skip
