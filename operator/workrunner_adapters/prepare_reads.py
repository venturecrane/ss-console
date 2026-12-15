"""The prepared matter's spend, its paid page reads and the worker's read on demand (prepare_matter.py).

Everything prepare may pay for goes through here: the row's ceiling and spend files, the purse that projects
each request at its most, the doorway that reads a page as the seat chronology does, and ``read_pages``, the
worker's direct read within its own allowance.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any


from packs.law_ca.documents import models
from packs.law_ca.documents.prepared import page_block, split_pages
from workrunner_adapters import chron_records as CR
from workrunner_adapters import order_pages, seat_order

#: The paid route (the job runner's prepare and the worker's page read, on the row's own cap):
#: it runs a model on the key it is given and does not call paid_guard.refuse_on_client_key
#: (paid_guard.py, tests/test_paid_guard.py).
PAID_ROUTE = True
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


def row_spent(row_home: Path) -> float:
    """Everything the row has spent (bin/ops-monitor-worker's sum): every run's reported spend, and a worker's
    whole limit (``worker-<n>.given``) where its run left no result."""
    total = spent_on(row_home)
    for given in sorted((row_home / RUNS).glob("*.given")):
        if spent_on_file(given.with_suffix(".json")) is None:
            try:
                total += float(re.sub(r"[^0-9.]", "", given.read_text(encoding="utf-8", errors="replace")) or 0)
            except ValueError:
                continue
    return total


def spent_on_file(path: Path) -> float | None:
    """One run's reported spend, or None when the file holds no line that opens ``{``."""
    try:
        lines = [x for x in path.read_text(encoding="utf-8", errors="replace").splitlines() if x.startswith("{")]
    except OSError:
        return None
    return sum(float(json.loads(x).get("total_cost_usd") or 0) for x in lines) if lines else None


def prepare_ceiling(row_home: Path, cap_usd: float) -> float:
    """What prepare may still spend on the row: half its cap less what earlier prepares spent, and never more
    than the cap less everything the row has spent."""
    return max(0.0, min(cap_usd / 2 - spent_on(row_home, "prepare-"), cap_usd - row_spent(row_home)))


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


def _safe(name: str, taken: set[str]) -> str:
    base = _SAFE.sub("_", name).strip()[:120] or "file"
    shown, n = base, 2
    while shown.casefold() in taken:
        stem, ext = os.path.splitext(base)
        shown, n = f"{stem} ({n}){ext}", n + 1
    taken.add(shown.casefold())
    return shown


def _client(client: Any) -> Any:
    if client is not None:
        return client
    from workrunner_adapters.wrapper_api import WrapperClient

    return WrapperClient()


def _has_key(client: Any) -> bool:
    ready = getattr(type(client), "ready", None)
    return not callable(ready) or bool(client.ready())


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
    try:  # the worker launcher's, at each start (bin/ops-monitor-worker): this worker's own allowance
        given = json.loads((row_home / ALLOWANCE).read_text(encoding="utf-8"))
        left = float(given["allowance_usd"]) - (spent_on(row_home, "read-") - float(given.get("reads_before_usd") or 0))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {"ok": False, "error": "no_read_allowance"}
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
