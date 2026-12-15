"""`billing_extract`: read every billing document visually and transcribe what
is PRINTED on it. Paid (transcription tier).

Text extraction cannot do this job: itemized statements yield zero dollar
amounts to a text layer, and a text layer that reads "$1,$00.00" where the
image reads "$1,800.00" loses precisely the figures a settlement demand is
built on. So every page is read as an image.

The division of labour is the point of the design: the model TRANSCRIBES
printed figures and never computes. Sums, comparisons and reconciliation are
done in Python afterwards, so every number can be traced to a page and every
total recomputed. Three pages per call (an eight-page chunk of itemised
charges generates output until it hits max_tokens); a chunk that will not
parse is halved and retried, a single dense page gets a larger budget and
then a totals-only read, and a page that still fails is a named gap.

A page that fails every read is a legitimate record (a handwritten ledger, a
fax too faint to read), not a pipeline defect, so it does not stop the job
(stop audit row 17, 2026-10-24). It is written to `billing_gaps.json` as
{file, page, reason}, which the Limitations section names, and the worksheet
lists it under "Pages Not Read" as not totalled. No amount is ever invented
for it: its chunk stays a FAILED_PAGE marker, and every total built from this
extraction is labelled a floor while a gap exists. On a joint matter each
unit gets its own copy (`billing_gaps-<unit>.json`): a page nobody could read
cannot be attributed to either plaintiff, so each unit's document names it.
"""

from __future__ import annotations

import concurrent.futures as cf
import hashlib
import json
import re
import threading
from pathlib import Path
from collections.abc import Callable, Iterator, Mapping
from typing import Any

from .. import llm, unopened
from . import page_images
from .base import StageRun, append_jsonl, read_json, read_jsonl

PAGES_PER_CALL = 3
WORKERS = 6
FIRST_CAP = 8000
RENDER_DPI = 115

SCHEMA_NOTE = """Return ONE json object, no prose, no code fence:

{
 "doc_type": "MEDICAL_BILL|LEDGER|LIEN_SUBROGATION|VENDOR_INVOICE|CERTIFICATE|RECORDS_ONLY|OTHER",
 "provider": "<the treating provider or clinic exactly as printed>",
 "patient": "<patient name exactly as printed, or null>",
 "date_first": "<earliest date of SERVICE on these pages, MM/DD/YYYY, or null>",
 "date_last":  "<latest date of SERVICE on these pages, MM/DD/YYYY, or null>",
 "printed_totals": [ {"label":"<the words next to it>", "amount":"<as printed>", "page":<n>} ],
 "printed_payments": [ {"label":"<the words next to it>", "amount":"<as printed>", "date":"<MM/DD/YYYY or null>", "page":<n>} ],
 "line_items":     [ {"date":"<MM/DD/YYYY>", "description":"<short>", "charge":"<as printed>", "page":<n>} ],
 "notes": "<anything ambiguous, illegible, or that looks like a duplicate>"
}

RULES:
- Transcribe only. NEVER add, total, sum, or compute any figure. If a total is
  printed, copy it. If none is printed, printed_totals is [].
- Copy amounts exactly as shown including $ and commas. If a digit is
  illegible write it as "?" inside the number, e.g. "$1,?00.00".
- printed_payments are amounts the pages show as PAID or received: an
  insurance payment, a patient payment, a "total payments" or "amount paid"
  line. Copy each with the words printed next to it and the date printed with
  it. A charge, an adjustment, a write-off or a balance is not a payment. If
  no payment is printed, printed_payments is [].
- date_first/date_last are DATES OF SERVICE, not statement or print dates.
- doc_type VENDOR_INVOICE means a bill to the LAW FIRM from a service vendor
  (record retrieval, chronology services, imaging couriers) rather than
  treatment of the patient.
- doc_type LIEN_SUBROGATION means a health plan or its recovery vendor
  asserting reimbursement for benefits it paid, not a provider's charge.
- If these pages are clinical records with no charges, doc_type RECORDS_ONLY
  and printed_totals []."""

TOTALS_ONLY = """
OVERRIDE: this page carries too many line items to list. Set "line_items" to
[] and transcribe ONLY the printed totals, the printed payments, the
provider, the patient and the date range. Add "line_items_omitted": true."""


def _render(page: Any, _log: Any, _name: str, _pno: int) -> str:
    import base64

    return base64.standard_b64encode(page.get_pixmap(dpi=RENDER_DPI).tobytes("png")).decode()


class DocPages(Mapping[int, str]):
    """A document's pages as base64 PNGs, each rendered when it is read and
    not kept (2026-12-09: the whole document, and in batch mode the whole
    billing set, was rendered before the first call; a pooled bill outgrew
    the lane's memory cap). Rendering stays serialized
    (``page_images.RENDER_LOCK``): rendering under concurrency once returned
    None for 166 cited pages, so workers may ask for a page, never render two
    at once. :meth:`close` drops the open document."""

    def __init__(self, path: str, n: int) -> None:
        self.path, self.n = str(path), n
        self._pages = page_images.Pages(lambda _m: None, render=_render)

    def __getitem__(self, p: int) -> str:
        if not 1 <= int(p) <= self.n:
            raise KeyError(p)
        return self._pages.image(self.path, int(p), "")

    def __iter__(self) -> Iterator[int]:
        return iter(range(1, self.n + 1))

    def __len__(self) -> int:
        return self.n

    def close(self) -> None:
        with page_images.RENDER_LOCK:
            self._pages.close()


def render_doc(path: str) -> tuple[Mapping[int, str], int, bool]:
    """The document's pages (rendered as each is read, ``DocPages``) and its
    page count.

    The third value is True for a file locked with a password: nothing is
    rendered, and the caller records every page as a gap (``unopened``). A
    locked bill once crashed this render ("document closed or encrypted") and
    failed a whole job after its earlier paid stages had run. Its page count
    is never allowed below 1, so a count that reads as 0, or not at all, still
    leaves the file named."""
    import pymupdf

    doc = pymupdf.open(path)
    if unopened.locked(doc):
        try:
            n = len(doc)
        except Exception:  # noqa: BLE001 - a locked file may not report its pages
            n = 1
        doc.close()
        return {}, max(n, 1), True
    n = len(doc)
    doc.close()
    return DocPages(path, n), n, False


def locked_record(name: str, n: int) -> dict[str, Any]:
    """A password-protected document as an extraction row: every page a
    FAILED_PAGE gap, no usage, no model call. ``locked`` makes the gap's
    reason the password one."""
    pages = list(range(1, n + 1))
    return {
        "file": name,
        "pages": n,
        "chunks": [{"FAILED_PAGE": p} for p in pages],
        "usage": [],
        "failures": pages,
        "locked": True,
    }


def range_messages(imgs: Mapping[int, str], name: str, start: int, end: int, totals_only: bool = False) -> list[dict]:
    content: list[dict[str, Any]] = [
        {
            "type": "text",
            "text": f"Document: {name}\nPages {start}-{end} follow. "
            + SCHEMA_NOTE
            + (TOTALS_ONLY if totals_only else ""),
        }
    ]
    for p in range(start, end + 1):
        content.append({"type": "text", "text": f"--- page {p} ---"})
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": imgs[p]}})
    return [{"role": "user", "content": content}]


def parse(result: llm.Result) -> dict[str, Any] | None:
    txt = re.sub(r"^```(?:json)?|```$", "", (result.text or "").strip(), flags=re.M).strip()
    if not txt:
        return None
    try:
        got = json.loads(txt)
    except json.JSONDecodeError:
        return None
    return got if isinstance(got, dict) else None


def usage_of(result: llm.Result) -> list[int]:
    return [int(getattr(result.usage, "input_tokens", 0) or 0), int(getattr(result.usage, "output_tokens", 0) or 0)]


def range_id(idx: int, name: str, start: int, end: int) -> str:
    """A custom_id the Batch API accepts, unique per document AND position:
    two documents can share a name, and the API refuses a duplicate id."""
    return f"b{idx}-{hashlib.sha256(name.encode('utf-8')).hexdigest()[:12]}-{start}-{end}"


def first_ranges(n: int) -> list[tuple[int, int]]:
    return [(s, min(s + PAGES_PER_CALL - 1, n)) for s in range(1, n + 1, PAGES_PER_CALL)]


class _Reader:
    def __init__(self, sr: StageRun, model: str) -> None:
        self.sr, self.model = sr, model

    def one_call(
        self, imgs: Mapping[int, str], name: str, start: int, end: int, cap: int = FIRST_CAP, totals_only: bool = False
    ) -> tuple[dict[str, Any] | None, list[int]]:
        r = self.sr.doorway.call(
            "billing",
            model=self.model,
            max_tokens=cap,
            effort="",
            messages=range_messages(imgs, name, start, end, totals_only),
            cache_blocks=(),
            timeout=600.0,
        )
        return parse(r), usage_of(r)

    def read_doc(
        self,
        name: str,
        imgs: Mapping[int, str],
        n: int,
        first: dict[tuple[int, int], tuple[dict | None, list | None]] | None = None,
    ) -> dict[str, Any]:
        first = first or {}
        out: dict[str, Any] = {"file": name, "pages": n, "chunks": [], "usage": [], "failures": []}
        lock = threading.Lock()

        def work(rng: tuple[int, int]) -> list[dict[str, Any]]:
            start, end = rng
            got, usage = first[rng] if rng in first else self.one_call(imgs, name, start, end)
            with lock:
                if usage:
                    out["usage"].append(usage)
            if got is not None:
                return [got]
            if start == end:
                # A single page that overflowed 8k is dense, not broken: a much
                # larger budget, then totals-only, before giving up.
                for cap, only in ((32000, False), (8000, True)):
                    got, usage = self.one_call(imgs, name, start, end, cap=cap, totals_only=only)
                    with lock:
                        out["usage"].append(usage)
                    if got is not None:
                        if only:
                            got["line_items_omitted"] = True
                            with lock:
                                out.setdefault("totals_only_pages", []).append(start)
                        return [got]
                with lock:
                    out["failures"].append(start)
                return [{"FAILED_PAGE": start}]
            mid = (start + end) // 2
            self.sr.log(f"        retrying {start}-{end} as {start}-{mid} / {mid + 1}-{end}")
            return work((start, mid)) + work((mid + 1, end))

        ranges = first_ranges(n)
        if first:
            for rng in ranges:  # the batch answered the first level; failures recurse serially
                out["chunks"].extend(work(rng))
        else:
            with cf.ThreadPoolExecutor(max_workers=WORKERS) as ex:
                for res in ex.map(work, ranges):
                    out["chunks"].extend(res)
        return out

    def batch_items(self, items: list[llm.Item], first: dict[int, dict], batch_dir: Path) -> None:
        """One group of first-level ranges through the batch queue; each
        answer (or ``(None, None)`` for a failure or a range still in the
        queue, read again live by ``read_doc``) lands in ``first[doc][range]``."""

        def on_result(item: llm.Item, r: llm.Result | None, err: str | None) -> None:
            i, name, rng = item.meta["idx"], item.meta["name"], item.meta["range"]
            if err is not None or r is None:
                self.sr.log(f"        {name[:40]} p{rng[0]}-{rng[1]}: {str(err)[:200]}")
                first[i][rng] = (None, None)
                return
            first[i][rng] = (parse(r), usage_of(r))

        s = self.sr.doorway.batch_call(
            "billing",
            items,
            on_result,
            model=self.model,
            max_tokens=FIRST_CAP,
            effort="",
            cache_blocks=(),
            batch_dir=batch_dir,
        )
        for cid in s.timed_out:
            it = next(x for x in items if x.custom_id == cid)
            first[it.meta["idx"]][it.meta["range"]] = (None, None)


def _image_bytes(item: llm.Item) -> int:
    """The encoded pictures one range's request carries."""
    return sum(len(b["source"]["data"]) for b in item.messages[0]["content"] if b.get("type") == "image")


Finish = Callable[[int, dict[str, Any], dict[str, Any]], None]


def _read_live(sr: StageRun, reader: _Reader, pending: list[tuple[int, Any]], count: int, finish: Finish) -> None:
    """Each pending document read call by call, its pages rendered as each is read."""
    for i, t in pending:
        imgs, n, locked = render_doc(t["path"])
        sr.log(f"[{i}/{count}] {n:>3}pp  {t['name'][:56]}" + (LOCKED_NOTE if locked else ""))
        if locked:
            finish(i, t, locked_record(t["name"], n))
            continue
        finish(i, t, reader.read_doc(t["name"], imgs, n))
        if isinstance(imgs, DocPages):
            imgs.close()


def _read_batched(
    sr: StageRun, reader: _Reader, pending: list[tuple[int, Any]], count: int, total: int, finish: Finish
) -> None:
    """Ranges are rendered as they are pulled and sent in groups of at most
    page_images.GROUP_B64_BUDGET bytes, one group held at a time; a
    document is finished once every one of its first-level ranges has
    come back, and its retries render again (``DocPages``)."""
    first: dict[int, dict] = {}
    open_docs: list[tuple[int, dict[str, Any], Any, int]] = []

    def ranges() -> Iterator[llm.Item]:
        for i, t in pending:
            imgs, n, locked = render_doc(t["path"])
            if locked:
                sr.log(f"[{i}/{total}] {n:>3}pp  {t['name'][:56]}{LOCKED_NOTE}")
                finish(i, t, locked_record(t["name"], n))
                continue
            first[i] = {}
            open_docs.append((i, t, imgs, n))
            for s, e in first_ranges(n):
                yield llm.Item(
                    custom_id=range_id(i, t["name"], s, e),
                    messages=range_messages(imgs, t["name"], s, e),
                    meta={"idx": i, "name": t["name"], "range": (s, e)},
                )

    def finish_answered() -> None:
        while open_docs and len(first[open_docs[0][0]]) == len(first_ranges(open_docs[0][3])):
            i, t, imgs, n = open_docs.pop(0)
            sr.log(f"[{i}/{count}] {n:>3}pp  {t['name'][:56]}")
            finish(i, t, reader.read_doc(t["name"], imgs, n, first=first.pop(i)))
            imgs.close()

    for group in page_images.byte_groups(ranges(), _image_bytes):
        sr.log(f"batch: {len(group)} first-level range(s)")
        reader.batch_items(group, first, sr.slug_dir / "batch")
        finish_answered()
    finish_answered()


def run(sr: StageRun) -> int:
    d = sr.slug_dir
    spec = read_json(d / "billing_docs.json", [])
    todo = spec.get("docs") if isinstance(spec, dict) else spec
    outp = d / "billing_extract.jsonl"
    # The evidence file exists from the moment the stage runs, even with zero
    # billing documents: build_units refuses on an authored billing set with
    # no extraction, and "nothing to extract" is an extraction result.
    outp.touch()
    done = {r.get("file") for r in read_jsonl(outp)}
    reader = _Reader(sr, llm.model_for(sr.cfg, "transcription"))
    tin = tout = hard = 0

    def finish(i: int, t: dict[str, Any], rec: dict[str, Any]) -> None:
        nonlocal tin, tout, hard
        append_jsonl(outp, rec)
        a, b = sum(u[0] for u in rec["usage"]), sum(u[1] for u in rec["usage"])
        tin, tout, hard = tin + a, tout + b, hard + len(rec["failures"])
        sr.log(
            f"        {a:,} in / {b:,} out" + (f"   !! {len(rec['failures'])} PAGE(S) LOST" if rec["failures"] else "")
        )

    pending = []
    for i, t in enumerate(todo or [], 1):
        if t["name"] in done:
            sr.log(f"[{i}/{len(todo)}] skip (done) {t['name'][:56]}")
            continue
        pending.append((i, t))
    total = len(todo or [])
    # The page count is what the render measured, never a field off the spec:
    # billing_docs.json carries {id, name, path} and nothing else.
    if "billing" not in sr.doorway.batch_stages:
        _read_live(sr, reader, pending, len(todo), finish)
    else:
        _read_batched(sr, reader, pending, len(todo), total, finish)
    sr.log(f"{tin:,} input / {tout:,} output tokens")
    gaps = write_gaps(sr, read_jsonl(outp))
    if gaps:
        sr.log(
            f"!! {len(gaps)} billing page(s) could not be transcribed by any read; each is named in "
            f"billing_gaps.json and on the worksheet as not totalled, and no amount is taken from it"
        )
        return 0
    sr.log("every page transcribed")
    return 0


LOCKED_NOTE = "   password-protected: not read, every page named as a gap"

GAP_REASON = (
    "the page could not be read: a three-page read, a single-page read with a larger budget, "
    "and a totals-only read all returned nothing usable"
)


def write_gaps(sr: StageRun, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every page of every document on file that failed every read, as
    {file, page, reason}. Built from the whole extraction file, so a rerun
    that skipped documents done earlier still names their gaps."""
    gaps: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for r in records:
        # One phrasing for a locked file everywhere the firm reads it: the
        # extract stage's Limitations line uses the same words.
        reason = unopened.REASON if r.get("locked") else GAP_REASON
        for p in r.get("failures") or []:
            key = (str(r.get("file")), int(p))
            if key not in seen:
                seen.add(key)
                gaps.append({"file": key[0], "page": key[1], "reason": reason})
    body = json.dumps(gaps, indent=1)
    (sr.slug_dir / "billing_gaps.json").write_text(body, encoding="utf-8")
    if sr.job.joint:
        for u in sr.job.units:
            (sr.slug_dir / f"billing_gaps-{u.unit}.json").write_text(body, encoding="utf-8")
    return gaps
