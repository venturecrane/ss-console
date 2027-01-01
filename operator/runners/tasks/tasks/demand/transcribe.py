"""`transcribe`: the pages preflight could not read, by a machine, live and in
parallel, before the summary exists (2026-09-24: each unreadable bill found
after a summary re-ran it). Paid (transcription tier).

Per page, not per file: a bill whose second page is a control-character layer
costs one page, not the file. Each page is checkpointed to
``partial/<id>.jsonl`` as it returns, so a kill or a cap stop costs only the
pages not yet done, and the resume never pays for a page twice. The rendering
and the prompt are the chronology's (``stages/vision.py``): one reader, one
set of rules for an illegible token.

Two pages whose image is byte for byte the same are read once and the reading
is written to both (``repeats.ImageTwins``). A doorway whose ``batch_stages``
names ``vision`` sends the pages through the provider's batch queue at half
the price; a page still in the queue when the wait ends stops the task
resumably, and the resume collects it from the queue unpaid.

Memory is bounded by a page count, never by the file (2026-12-09: rendering
every queued page before the first read was killed by the demand cgroup's
3 GB cap on a pooled scan). Each page is rendered when a worker is free to
read it (``stages/page_images``): live, ``concurrency`` pictures at most;
queued, one batch of at most ``page_images.GROUP_B64_BUDGET`` bytes.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable

from ..limits import LimitHold
from ..matter import paid as matter_paid, policy as matter_policy, store as page_store_mod
from ..stages import page_images
from ..stages.base import append_jsonl, read_jsonl
from ..stages.pleading_margin import strip_page
from ..stages.vision import FAILED, MAX_TOKENS, REFUSED, SYSTEM, page_item, split_handwriting_field
from . import repeats


def _todo(extracted: list[dict[str, Any]]) -> list[tuple[dict[str, Any], list[int]]]:
    out = []
    for r in extracted:
        want = r.get("transcribe")
        if not want or not r.get("source_path"):
            continue
        pages = list(range(1, int(r.get("pages") or 1) + 1)) if want == "all" else [int(p) for p in want]
        out.append((r, pages))
    return out


def _done(data: Path, rid: str) -> dict[int, str]:
    return {int(x["page"]): str(x["text"]) for x in read_jsonl(data / "partial" / f"{rid}.jsonl")}


def _merge(text: str, pages: dict[int, str], total: int) -> str:
    """Put each transcription under its own ``[p.N]`` marker, marked as a
    machine's reading. An image (no markers yet) becomes page 1. A scanned
    pleading's margin line numbers are removed here, as ``extract`` removes a
    text layer's (``stages/pleading_margin``): 2026-11-05 a served set quoted a
    scanned answer with them inside its sentences. The page prompt's
    ``HANDWRITING:`` field line is removed too (``vision.split_handwriting_field``):
    it is the chronology's page mark, never page text a drafter reads."""
    pages = {n: strip_page(split_handwriting_field(t)[1]) for n, t in pages.items()}
    if "[p." not in text:
        return "\n".join(f"[p.{n}] (machine transcription)\n{pages.get(n, FAILED)}" for n in range(1, total + 1))
    parts = re.split(r"(\[p\.\d+\]\n)", text)
    out = []
    for i, part in enumerate(parts):
        m = re.fullmatch(r"\[p\.(\d+)\]\n", part)
        if m and int(m.group(1)) in pages:
            n = int(m.group(1))
            out.append(f"[p.{n}] (machine transcription)\n{pages[n]}\n")
            if i + 1 < len(parts):
                parts[i + 1] = ""  # the unreadable layer it replaces
        else:
            out.append(part)
    return "".join(out)


def _queued(
    data: Path,
    doorway: Any,
    model: str,
    jobs: list[tuple[dict[str, Any], int, str]],
    keep: Callable[[dict[str, Any], int, str, str | None], None],
    log: Callable[[str], None],
) -> int:
    """One group of pages through the batch queue; returns how many are still
    in it. A page that failed or was refused is marked as the live path marks
    it; a page still in the queue is not marked at all, so the stage stops and
    a resume collects it."""
    by_id = {}
    items = []
    for r, n, b64 in jobs:
        item = page_item(r, n, b64)
        by_id[item.custom_id] = (r, n)
        items.append(item)

    def landed(item: Any, res: Any, err: str | None) -> None:
        r, n = by_id[item.custom_id]
        if res is None:
            log(f"  {str(r['name'])[:30]} p{n}: {str(err)[:200]}")
        if res is None:
            keep(r, n, REFUSED if err == "refusal" else FAILED, None)
        else:
            keep(r, n, res.text, res.stop_reason)  # a refusal's text is kept as before, never stored

    summary = doorway.batch_call(
        "vision",
        items,
        landed,
        model=model,
        system=SYSTEM,
        max_tokens=MAX_TOKENS,
        effort="",
        batch_dir=data / "batch-vision",
    )
    return len(summary.timed_out)


class BatchPending(RuntimeError):
    """Pages a batch has not returned yet: a resume collects them. Its own
    class, so the demand run records it under its code (``batch_pending``)."""


class _Store:
    """The store of paid page text (``matter/store``) for this corpus: a page
    the chronology's method already read for a file with the same sha256 is
    written from it, never paid again; a fresh reading is kept (raw: the
    merge removes its handwriting field as from a fresh one)."""

    def __init__(self, work_kind: str, model: str, matter_id: str, log: Callable[[str], None], record_to: Path | None):
        self.store = page_store_mod.from_env(work_kind, log=log, record_to=record_to)
        self.method = matter_paid.method(matter_policy.DEMAND, model).version
        self.matter = matter_id
        self._shas: dict[str, str] = {}

    def sha(self, r: dict[str, Any]) -> str:
        rid = str(r["id"])
        if rid not in self._shas:
            try:
                self._shas[rid] = matter_paid.sha_file(Path(r["source_path"])) if self.store.on else ""
            except OSError:
                self._shas[rid] = ""
        return self._shas[rid]


def _rows(data: Path, only: frozenset[str] | None) -> list[dict[str, Any]]:
    """The extracted documents, or just the ``only`` ones."""
    rows = [json.loads(line) for line in (data / "extracted.jsonl").read_text(encoding="utf-8").splitlines() if line]
    return rows if only is None else [r for r in rows if str(r.get("id")) in only]


def _wanted(data: Path, rows: list[dict[str, Any]], st: _Store, matter_id: str) -> list[tuple[dict[str, Any], int]]:
    """Each queued page not yet read; a page the store holds is written from it here and not wanted."""
    import pymupdf

    want: list[tuple[dict[str, Any], int]] = []
    for r, pages in _todo(rows):
        have = _done(data, r["id"])
        with pymupdf.open(r["source_path"]) as doc:
            count = len(doc)
        for n in pages:
            if n not in have and n <= count:
                hit = st.store.get(st.sha(r), n, st.method, matter_id)
                if hit is not None:
                    append_jsonl(data / "partial" / f"{r['id']}.jsonl", {"page": n, "text": hit})
                    continue
                want.append((r, n))
    return want


class _Reader:
    """The wanted pages read one at a time (or queued in a batch), each reading written to its page and to
    every page that carries the same image."""

    def __init__(self, data: Path, st: _Store, doorway: Any, model: str, log: Callable[[str], None], matter_id: str):
        self.data, self.st, self.doorway, self.model, self.log, self.matter = data, st, doorway, model, log, matter_id
        self.twins = repeats.ImageTwins()

    def write(self, r: dict[str, Any], n: int, text: str, stop: str | None) -> None:
        """One page's reading, stored only when the model finished it
        (``stop``: its stop reason)."""
        append_jsonl(self.data / "partial" / f"{r['id']}.jsonl", {"page": n, "text": text})
        self.st.store.put(self.st.sha(r), n, self.st.method, text, self.matter, stop_reason=stop)

    def keep(self, r: dict[str, Any], n: int, text: str, stop: str | None) -> None:
        """The reading, written to the page and to every page with its image."""
        for row, page in self.twins.landed(r, n, text, stop):
            self.write(row, page, text, stop)

    def pictures(self, want: list[tuple[dict[str, Any], int]]) -> Any:
        """Each page to read with its picture, rendered as it is pulled; a page
        whose image was already pulled is written from that page's reading
        (now, or when it lands) and never sent."""
        with page_images.Pages(self.log) as pg:
            for r, n in want:
                b64 = pg.image(r["source_path"], n, str(r["name"]))
                first, read = self.twins.see(r, n, b64)
                if first:
                    yield r, n, b64
                elif read is not None:
                    self.write(r, n, *read)

    def one(self, job: tuple[dict[str, Any], int, str]) -> None:
        r, n, b64 = job
        item = page_item(r, n, b64)
        try:
            res = self.doorway.call(
                "vision",
                model=self.model,
                system=SYSTEM,
                messages=item.messages,
                max_tokens=MAX_TOKENS,
                effort="",
                custom_id=item.custom_id,
            )
            text, stop = (REFUSED if res.stop_reason == "refusal" else res.text), res.stop_reason
        except LimitHold:
            raise
        except Exception as exc:  # noqa: BLE001 - a page that will not transcribe is marked, never dropped
            self.log(f"  {str(r['name'])[:30]} p{n}: {str(exc)[:200]}")
            text, stop = FAILED, None
        self.keep(r, n, text, stop)

    def read(self, want: list[tuple[dict[str, Any], int]], concurrency: int) -> int:
        """Read every wanted page; the count of pages still in the batch queue (0 when none is)."""
        pending = 0
        try:
            if "vision" in getattr(self.doorway, "batch_stages", ()):
                groups = page_images.byte_groups(self.pictures(want), lambda job: len(job[2]))
                for group in groups:
                    pending += _queued(self.data, self.doorway, self.model, group, self.keep, self.log)
                    if pending:  # the queue is slow: stop here, the resume collects it before sending more
                        groups.close()
                        break
            else:
                page_images.stream_pool(self.pictures(want), self.one, concurrency)
        finally:
            repeats.save(self.data, "scanned", self.twins.record(), add=True)
            if self.twins.count:
                self.log(f"transcribe: {self.twins.count} page(s) carried the same image as a page read once")
        return pending


def _merged(data: Path, rows: list[dict[str, Any]], only: frozenset[str] | None) -> list[str]:
    """Each document's text with its read pages merged in; the names, kept in ``transcribed.json`` on a full run."""
    machine = []
    for r, _pages in _todo(rows):
        have = _done(data, r["id"])
        tp = Path(r["text_path"])
        tp.write_text(_merge(tp.read_text(encoding="utf-8"), have, int(r.get("pages") or 1)), encoding="utf-8")
        machine.append(str(r["name"]))
    if only is None:
        (data / "transcribed.json").write_text(json.dumps(machine, indent=1), encoding="utf-8")
    return machine


def run(
    data: Path,
    doorway: Any,
    model: str,
    log: Callable[[str], None],
    concurrency: int,
    *,
    matter_id: str = "",
    work_kind: str = "demand",
    record_to: Path | None = None,
    only: frozenset[str] | None = None,
) -> list[str]:
    """Transcribe every queued page. Returns the names of the documents whose
    text is now (partly) a machine transcription; raises ``LimitHold`` through
    when a limit stops it, leaving every finished page checkpointed. A page
    the store holds (``matter/store``, on when the seat names it) is written
    from it; ``matter_id`` is what a fresh reading is kept for (none: nothing
    is kept), ``record_to`` the task's ``page_store.json``. ``only``: just these
    documents, early (the drafting finder's scans, ``served_plan``); their pages
    are checkpointed as any page is, so the full run later pays nothing for
    them, and ``transcribed.json`` is left for that run to write."""
    rows = _rows(data, only)
    (data / "partial").mkdir(parents=True, exist_ok=True)
    st = _Store(work_kind, model, matter_id, log, record_to)
    want = _wanted(data, rows, st, matter_id)
    log(f"transcribe: {len(want)} page(s) to render and read, one at a time")
    pending = _Reader(data, st, doorway, model, log, matter_id).read(want, concurrency)
    if pending:
        raise BatchPending(
            f"{pending} page(s) are still in the batch queue; a resume collects them, nothing is paid twice"
        )
    st.store.flush()
    return _merged(data, rows, only)
