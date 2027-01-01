"""Which boxes a served DISC-001 checks, read by the Operator before the answers.

For one served form set file: the form's eight pages are found by their text
layer ("DISC-001" beside "Page N of 8"; all eight or the task stops
``form_incomplete`` for SMD), rendered, and read three ways: two independent
model reads with ``reader.READER_INSTRUCTION`` (each a paid call through the
kind's doorway, so each is a ledger row) and the $0 pixel read
(``checkbox.pixel_read``). ``reader.reconcile`` decides. The list is used ONLY
when both model reads agree, the pixel read agrees on every page it
registered, nothing handwritten or attached adds an interrogatory, no reader
flagged a page it could not read, the form's revision is one the catalogue
carries and the count matches the set's ``request_count``. Anything else stops
``form_unconfirmed`` for SMD, who confirms the boxes with the served CLI's form
keys and resumes; a served set that already carries ``checked`` is never read
again. Never a guess.

What it writes: the served set's ``form``, ``form_revision``, ``checked``,
``definition_boxes`` and ``additions`` in ``served.json`` (the keys the served
schema carries), and ``form-read.json`` in the task directory, one record per
served set keyed by its index (``save_record``): every read as it came back,
the pixel ratios and the reasons, so SMD sees all three, and for a set held
for SMD (``read_found``) why it was held.

The drawn-line read (2026-12-02, ``vector.py``). A form retyped in Word draws
every box and X as vector strokes, each box shifted by its own amount from the
official form, so the pixel read registers no page; each page it cannot
register is read from the PDF's drawn lines instead, at $0, and that read is
the page's third source.

The box read (2026-12-02, ``box_read.py``), the fallback for a true scan. A form
page neither $0 read can read (or a form on which they find nothing checked at
all: its marks are too light) is read once more, box by box, with controls in every call,
and that read is the page's third source in ``reader.reconcile``. A form set
the finder HELD because no source could count its checks (``served.held``,
``served_formset.HELD`` in ``found-report.json``) is read the same way when
the firm's form switch is on; agreed, it is the Operator's, its count the
number of agreed boxes. Every read of a set is priced before the first call
(``plan_tokens``, ``price``): a read that would pass the task's cap is held.
"""

from __future__ import annotations

import base64
import json
import re
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable, Mapping

from ...budget import BudgetError
from ...limits import LimitHold
from ...matter import pdf as pdf_mod
from .. import served as served_mod
from ..outcome import DraftingFailed
from ..served_formset import HELD
from . import box_read, checkbox, vector
from .catalog import DISC_001, CatalogueError, load
from .checked import compact
from .reader import READER_INSTRUCTION, ReaderRead, ReplyError, parse_reply, reconcile

STAGES = ("form_read_a", "form_read_b")
RECORD = "form-read.json"
SERVED = "served.json"
#: The finder's report (``served_find.REPORT``): which form sets it held, and why.
FOUND = "found-report.json"
#: (stage, input tokens, output tokens) -> None; raises ``LimitHold`` when that
#: much more would pass the task's cap (the kind of work binds its rate card and limits).
Price = Callable[[str, int, int], None]
PAGES = 8
MAX_TOKENS = 2000
_REVISION = re.compile(r"DISC-001\s*\[\s*(Rev\.[^\]]+?)\s*\]")


def png(image: Any) -> bytes:
    """A grayscale page image as PNG bytes (what each reader is shown)."""
    import pymupdf

    g = checkbox.gray(image)
    return pymupdf.Pixmap(pymupdf.csGRAY, g.shape[1], g.shape[0], g.astype("uint8").tobytes(), 0).tobytes("png")


def revision_of(texts: list[str]) -> str | None:
    # Whitespace is collapsed BEFORE the dedupe: one revision printed with two
    # spaces on one page is still one revision (2026-11-20 replay: every real form).
    found = {" ".join(m.group(1).split()) for t in texts for m in _REVISION.finditer(t)}
    return next(iter(found)) if len(found) == 1 else None


def _stop(task_dir: Path, record: dict[str, Any], code: str, why: str) -> DraftingFailed:
    record["outcome"] = code
    save_record(task_dir, record)
    return DraftingFailed(f"{code}: {why}; SMD confirms the form before anything is answered")


def save_record(task_dir: Path, record: dict[str, Any]) -> None:
    """``form-read.json`` holds one record per served set, keyed by its index
    (``{"sets": {"0": {...}}}``), merged on each write: a task with two form sets
    keeps both sets' reads, and a set held for SMD keeps why (2026-11-30)."""
    sets = records(task_dir)
    sets[str(record["set"])] = {**sets.get(str(record["set"]), {}), **record}
    _write(Path(task_dir) / RECORD, {"sets": sets})


def records(task_dir: Path) -> dict[str, dict[str, Any]]:
    """Every served set's record in ``form-read.json``, by index; {} when none."""
    p = Path(task_dir) / RECORD
    try:
        doc = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    except ValueError:
        doc = {}
    sets = doc.get("sets") if isinstance(doc, dict) else None
    return {str(k): v for k, v in sets.items() if isinstance(v, dict)} if isinstance(sets, dict) else {}


def _write(p: Path, obj: Any) -> None:
    tmp = p.with_name(f".{p.name}.tmp")
    tmp.write_text(json.dumps(obj, indent=1), encoding="utf-8")
    tmp.replace(p)


def _one_read(doorway: Any, stage: str, model: str, pngs: list[bytes], cat: Any) -> tuple[ReaderRead | None, str]:
    content: list[dict[str, Any]] = [
        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": base64.b64encode(b).decode()}}
        for b in pngs
    ]
    content.append({"type": "text", "text": READER_INSTRUCTION})
    res = doorway.call(stage, model=model, messages=[{"role": "user", "content": content}], max_tokens=MAX_TOKENS)
    text = str(getattr(res, "text", "") or "")
    try:
        return parse_reply(text, cat), text
    except ReplyError as exc:
        return None, f"{text}\n\n(not used: {exc})"


def plan_tokens(box_pages: int) -> tuple[int, int]:
    """(input, output) tokens one set's read can cost at most: the two readers
    (every form page an image) and the box read of ``box_pages`` pages."""
    bi, bo = box_read.plan_tokens(box_pages)
    per = PAGES * box_read.IMAGE_TOKENS + box_read.TEXT_TOKENS
    return len(STAGES) * per + bi, len(STAGES) * MAX_TOKENS + bo


def _blind_pages(pixel: checkbox.PixelRead, cat: Any) -> tuple[checkbox.PixelRead, list[int]]:
    """(the pixel read as reconcile takes it, the form pages the box read reads).
    A pixel read that finds nothing checked on any page it registered cannot see
    the marks (a served form checks something): it is set aside, every page
    with a box is read box by box. Else only the pages it could not register."""
    with_boxes = box_read.box_pages(cat)
    if not pixel.checked():
        return checkbox.PixelRead({}, tuple(with_boxes), {}), with_boxes
    return pixel, [p for p in pixel.unreadable_pages if p in with_boxes]


def served_set(task_dir: Path, index: int) -> dict[str, Any]:
    return json.loads((Path(task_dir) / SERVED).read_text(encoding="utf-8"))["sets"][index]


def pricer(pricing: Any, model: str, budget: Any, limits: Any) -> Price:
    """The task's own check before a paid read (``limits.check_before_paid``):
    the read's projected tokens at the model's rate, against the task's cap and
    the month with what the task has spent so far. ``LimitHold`` when it would pass,
    ``BudgetError`` when the model has no rate (the set is held, never priced at zero)."""

    def price(stage: str, tokens_in: int, tokens_out: int) -> None:
        rate = pricing.rate_for(model)
        cents = tokens_in * rate.input_per_million_cents + tokens_out * rate.output_per_million_cents
        limits.check_before_paid(projected_usd=cents / 1e8, spent_usd=float(budget.refresh()), stage=stage)

    return price


def read_served_form(
    pdf: Path | None,
    task_dir: Path,
    index: int,
    doorway: Any,
    model: str,
    *,
    texts: list[str] | None = None,
    images: Mapping[int, Any] | None = None,
    encode: Callable[[Any], bytes] = png,
    log: Callable[[str], None] = lambda _m: None,
    price: Price | None = None,
) -> list[str]:
    """The checked numbers of served set ``index``, written into ``served.json``.
    ``texts`` (each page's text layer, ``matter/pdf.page_texts``) and ``images``
    (form page -> image) are read from the file at ``pdf`` when not given. Raises ``form_incomplete`` /
    ``form_unconfirmed`` (``DraftingFailed``, resumable) for SMD."""
    s = served_set(task_dir, index)
    if s.get("checked"):
        return list(s["checked"])  # SMD confirmed it, or an earlier read did: never read twice
    texts = texts if texts is not None else [str(t) for t in pdf_mod.page_texts(pdf or "")]
    found = sorted({n for n in (checkbox.form_page(t, DISC_001, PAGES) for t in texts) if n is not None})
    record: dict[str, Any] = {"set": index, "form_pages_found": [n + 1 for n in found]}
    if found != list(range(PAGES)):
        missing = [n + 1 for n in range(PAGES) if n not in found]
        raise _stop(task_dir, record, "form_incomplete", f"the served form is missing form page(s) {missing}")
    rev = revision_of(texts)
    record["revision"] = rev
    try:
        cat = load(DISC_001, rev or "")
    except CatalogueError:
        raise _stop(task_dir, record, "form_unconfirmed", f"the form's revision ({rev}) is not one we carry") from None
    images = images if images is not None else checkbox.form_pages(Path(pdf or "").read_bytes())
    # A page the pixel read cannot register is read from the PDF's drawn lines (``vector.py``).
    seen = vector.fill(checkbox.pixel_read(images, cat=cat), pdf, cat)
    pixel, blind = _blind_pages(seen, cat)
    if price is not None:
        try:
            price(box_read.STAGE if blind else STAGES[0], *plan_tokens(len(blind)))
        except LimitHold as exc:
            raise _stop(task_dir, record, "form_unconfirmed", f"reading its boxes would pass the cap ({exc.reason})")
        except BudgetError as exc:
            raise _stop(task_dir, record, "form_unconfirmed", f"reading its boxes cannot be priced ({exc})") from None
    pngs = [encode(images[n]) for n in range(PAGES) if n in images]
    reads = [_one_read(doorway, st, model, pngs, cat) for st in STAGES]
    seed = f"{s.get('source') or ''}:{index}"
    boxes = box_read.read(doorway, model, images, blind, cat, seed=seed, encode=encode) if blind else None
    rec = reconcile(reads[0][0], reads[1][0], pixel, cat, boxes=boxes)
    record.update(
        reads=[{"stage": st, "reply": raw, "read": asdict(r) if r else None} for st, (r, raw) in zip(STAGES, reads)],
        pixel={"ratios": dict(pixel.ratios), "unreadable_pages": [p + 1 for p in pixel.unreadable_pages]},
        # What the $0 reads saw before a read that saw nothing checked was set aside (``_blind_pages``).
        seen={"ratios": dict(seen.ratios), "unreadable_pages": [p + 1 for p in seen.unreadable_pages]},
        boxes=None if boxes is None else _boxes_record(boxes),
        reconciled=asdict(rec),
    )
    unreadable = [u for r, _ in reads if r for u in r.unreadable]
    why = list(rec.to_smd) if (not rec.agreed or rec.additions or unreadable) else []
    count = s.get("request_count")
    if not why and isinstance(count, int) and count != len(rec.checked):
        why.append(f"{len(rec.checked)} boxes are checked but the set's count is {count}")
    if why:
        raise _stop(task_dir, record, "form_unconfirmed", "; ".join(why)[:300])
    record["outcome"] = "agreed"
    save_record(task_dir, record)
    raw = json.loads((Path(task_dir) / SERVED).read_text(encoding="utf-8"))
    raw["sets"][index].update(
        form=cat.form,
        form_revision=cat.revision,
        checked=list(rec.checked),
        definition_boxes=list(rec.definition_boxes),
        additions=False,
    )
    if served_mod.held(raw["sets"][index]) and served_mod.COUNT not in raw["sets"][index]:
        # The finder held it for no count; the agreed boxes are its count, and it is the Operator's.
        raw["sets"][index].update(drafted_by=served_mod.OPERATOR, request_count=len(rec.checked))
        for k in (served_mod.HELD, served_mod.PAPER):  # an Operator set is never held (``served.parse``)
            raw["sets"][index].pop(k, None)
        _unhold_report(task_dir, str(raw["sets"][index]["source"]), len(rec.checked))
    _write(Path(task_dir) / SERVED, raw)
    log(f"  form read: {len(rec.checked)} boxes checked ({compact(rec.checked, cat)}), every read agrees")
    return list(rec.checked)


def _boxes_record(b: box_read.BoxRead) -> dict[str, Any]:
    return {
        "pages": [p + 1 for p in b.pages],
        "refused_pages": [p + 1 for p in b.refused],
        "values": dict(b.values),
        "attempts": list(b.attempts),
    }


def _report_rows(task_dir: Path) -> list[dict[str, Any]]:
    p = Path(task_dir) / FOUND
    try:
        doc = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    except ValueError:
        doc = {}
    rows = doc.get("candidates") if isinstance(doc, dict) else None
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _held_for_count(task_dir: Path, s: Any) -> bool:
    """A form set the finder held because no source could count its checks:
    SMD's, no count, no checked boxes, and the finder's report says it held it
    (``served_formset.HELD``). A set SMD wrote as its own is never one."""
    if not (isinstance(s, dict) and served_mod.held(s)) or served_mod.COUNT in s or s.get("checked"):
        return False
    return any(r.get(HELD) and str(r.get("id")) == str(s["source"]) for r in _report_rows(task_dir))


def _unhold_report(task_dir: Path, source: str, count: int) -> None:
    """The finder's report row for a held set the box read counted: its hold
    lifted, the count's source named."""
    p = Path(task_dir) / FOUND
    if not p.is_file():
        return
    doc = json.loads(p.read_text(encoding="utf-8"))
    names = set()
    for r in doc.get("candidates") or []:
        if isinstance(r, dict) and str(r.get("id")) == source and r.get(HELD):
            r["held_then_read"] = r.pop(HELD)
            r["request_count"] = f"{count}: the boxes every read agreed on (form-read.json)"
            names.add(str(r.get("name") or ""))
    # The finder's "held for SMD" note on this paper no longer holds (``served_holds.note_line``).
    lifted = tuple(f'"{n}": held for SMD.' for n in names if n)
    doc["attorney_notes"] = [x for x in doc.get("attorney_notes") or [] if not str(x).startswith(lifted or ("\0",))]
    _write(p, doc)


def pixel_read(pdf: Path) -> dict[str, Any]:
    """The $0 pixel read alone of one served DISC-001 file: no model, nothing
    written (the replay's form-read stage). Its revision must be one the
    catalogue carries (``CatalogueError`` otherwise)."""
    texts = [str(t) for t in pdf_mod.page_texts(pdf)]
    cat = load(DISC_001, revision_of(texts) or "")
    px = vector.fill(checkbox.pixel_read(checkbox.form_pages(Path(pdf).read_bytes()), cat=cat), Path(pdf), cat)
    on = px.checked()
    boxes = set(cat.definition_boxes)
    return {
        "checked": sorted((k for k in on if k not in boxes), key=cat.position),
        "unregistered": [],
        "definition_boxes": sorted(k for k in on if k in boxes),
        "form": cat.form,
        "form_revision": cat.revision,
        "unreadable_pages": [p + 1 for p in px.unreadable_pages],
    }


def _source_paths(data: Path) -> dict[str, Path]:
    """Each matter document's file on disk, by its id (the pull's ``corpus.json``)."""
    p = Path(data) / "corpus.json"
    rows = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else []
    return {str(r["id"]): Path(str(r["path"])) for r in rows if isinstance(r, dict) and r.get("id") and r.get("path")}


def _unread_operator_form(s: Any) -> bool:
    return (
        isinstance(s, dict)
        and s.get("set_type") == "form_interrogatories"
        and s.get("drafted_by") == "operator"
        and bool(s.get("source"))
        and not s.get("checked")
    )


def _to_read(task_dir: Path, s: Any) -> bool:
    """A form set the read stage reads: the Operator's and unread, or held by the finder for no count."""
    return _unread_operator_form(s) or _held_for_count(task_dir, s)


def read_found(
    data: Path,
    task_dir: Path,
    doorway: Any,
    model: str,
    *,
    by_operator: bool,
    log: Callable[[str], None],
    price: Price | None = None,
) -> list[int]:
    """The ``find`` stage's form read: every served form set the Operator drafts
    (``drafted_by`` operator, which needs ``lane_hook.by_operator`` for the firm) and
    that names its matter document (``source``) but no ``checked`` yet is read
    by ``read_served_form``, so ``served.json`` carries ``form``,
    ``form_revision`` and ``checked`` before the plan. Off (``by_operator``
    False): nothing is read and nothing is spent; a form set stays SMD's. A
    form set whose read stops (``form_incomplete`` / ``form_unconfirmed``) is
    held for SMD (``_hold``) when, after every form set is read, the task has
    another set to draft; only a task with none left stops, on its first
    failure. A form set the finder held for no count is read too
    (``_held_for_count``). Returns the indexes read, in order."""
    p = Path(task_dir) / SERVED
    if not by_operator or not p.is_file():
        return []
    sets = json.loads(p.read_text(encoding="utf-8")).get("sets") or []
    paths, done, failed = _source_paths(data), [], []
    held = records(task_dir)
    for i, s in enumerate(sets):
        if not _to_read(task_dir, s) or _held_before(held.get(str(i), {}), s):
            continue  # a set this task already held for SMD is never read (and paid for) again on a resume
        try:
            read_served_form(_form_file(paths, task_dir, i, s), task_dir, i, doorway, model, log=log, price=price)
        except DraftingFailed as exc:
            failed.append((i, exc))
            continue
        done.append(i)
    if failed:
        _settle(task_dir, failed, log)
    return done


def _form_file(paths: dict[str, Path], task_dir: Path, i: int, s: dict[str, Any]) -> Path:
    pdf = paths.get(str(s["source"]))
    if pdf is None or not pdf.is_file():
        raise _stop(task_dir, {"set": i}, "form_incomplete", f"the served form's file {s['source']} is not on disk")
    return pdf


def _settle(task_dir: Path, failed: list[tuple[int, DraftingFailed]], log: Callable[[str], None]) -> None:
    """Every form set whose read stopped is held for SMD when, with all reads done,
    the task still has a set the Operator drafts (a text set, or a form set now
    carrying ``checked``); else the first stop ends the task, nothing held."""
    sets = json.loads((Path(task_dir) / SERVED).read_text(encoding="utf-8")).get("sets") or []
    bad = {i for i, _exc in failed}
    if not any(_drafted(s) for j, s in enumerate(sets) if j not in bad):
        raise failed[0][1]
    for i, exc in failed:
        _hold(task_dir, i, str(exc))
        log(f"  form read: set {i + 1} held for SMD, the task drafts the other sets ({exc})")


def _drafted(s: Any) -> bool:
    """A set the Operator drafts with no box read missing."""
    return (
        isinstance(s, dict) and s.get("drafted_by") == "operator" and not s.get("prior_draft")
        and not _unread_operator_form(s)
    )  # fmt: skip


def _hold(task_dir: Path, index: int, why: str) -> None:
    """A served form set no read could confirm is SMD's (``drafted_by`` smd): the
    task drafts the other sets and the reply lists this one as being prepared by
    us; its ``form-read.json`` record keeps every read and why it was held
    (2026-11-30: one unreadable form set must not stop a task before any draft).
    It names why (``served.HELD``) like every other hold, so with
    ``served_holds.TELL_FIRM`` off the firm reads no line for it (2026-12-02 review)."""
    raw = json.loads((Path(task_dir) / SERVED).read_text(encoding="utf-8"))
    raw["sets"][index]["drafted_by"] = "smd"
    raw["sets"][index][served_mod.HELD] = " ".join(why.split())[:300] or "No read could confirm the form's boxes."
    _write(Path(task_dir) / SERVED, raw)
    save_record(task_dir, {"set": index, "held_for_smd": why[:300], "source": raw["sets"][index].get("source")})


def _held_before(record: dict[str, Any], s: Any) -> bool:
    """This set's record says the task held it, for this same paper (a reordered
    ``served.json`` never skips another set)."""
    return bool(record.get("held_for_smd")) and isinstance(s, dict) and record.get("source") == s.get("source")
