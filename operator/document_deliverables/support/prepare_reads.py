"""The prepared matter's spend, its paid page reads and the worker's read on demand (prepare_matter.py).

Everything prepare may pay for goes through here: the row's ceiling and spend files, the purse that projects
each request at its most, the doorway that reads a page as the seat chronology does, and ``read_pages``, the
worker's direct read within its own allowance.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Any


from packs.law_ca.documents import models
from document_deliverables.support import seat_order

#: The paid route (the runner's prepare and the worker's page read, on the row's own cap):
#: it runs a model on the key it is given and does not call paid_guard.refuse_on_client_key
#: (paid_guard.py, tests/test_paid_guard.py).
PAID_ROUTE = True
PREPARED, INDEX, RECORD, TEXT, SUMMARY, WORD, READY = "prepared", "index.json", "record.json", "text", "summary", "word", "READY"  # fmt: skip
MATTERS, RECORDS, OWN, WORK = ".matter", "records", "own", "work"
RUNS, CACHE, PAGE_STORE, ALLOWANCE = "worker-runs", "prepared-cache", "page-store", "read_allowance_usd"
#: The wall's inputs, kept on the matter side for the worker's own reads; the sittings a chronology left pages unread.
WALL, UNREAD_SITTINGS, PAGES_UNREAD = "wall.json", "unread_sittings", "pages_unread"
NO_KEY, LOCKED, OVER, WAITING = "workrunner_no_client_key", "pdf_locked", "over_ceiling", "waiting_allowance"
VISION, DIGEST = "vision", "digest"
WORD_FILES = (".docx", ".doc")
#: A batch not back within this is cancelled (direct_model BATCH_WINDOW_S); less than MIN_WINDOW_S before the
#: wall and none is submitted.
BATCH_WINDOW_S, MIN_WINDOW_S = 3600.0, 300.0
#: A file shorter than this gets no summary: its text is enough.
SUMMARY_MIN_CHARS = 8000
SUMMARY_CHARS, SUMMARY_MAX_TOKENS = 120_000, 8000
BRIEF = Path(__file__).resolve().parent / "prepare-summary-brief.md"
_CITE = re.compile(r"\((?P<file>.+), page (?P<page>\d+)\)\s*$")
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
    """What the row's runs reported spending (the earlier Supervisor's sum: each file's lines that open ``{``)."""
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
    """Everything the row has spent (the earlier Supervisor's sum): every run's reported spend, and a run's
    whole limit (``<kind>-<n>.given``) where it left no result."""
    return spent_on(row_home) + unsettled(row_home)


def spent_on_file(path: Path) -> float | None:
    """One run's reported spend, or None when the file holds no line that opens ``{``, or one that does not read
    (its reservation then counted whole, :func:`unsettled`; :func:`spent_on` passes such a line by)."""
    try:
        lines = [x for x in path.read_text(encoding="utf-8", errors="replace").splitlines() if x.startswith("{")]
        return sum(float(json.loads(x).get("total_cost_usd") or 0) for x in lines) if lines else None
    except (OSError, ValueError, AttributeError, TypeError):
        return None


def unsettled(row_home: Path, prefix: str = "") -> float:
    """The limits of runs that reserved spend (``<kind>-<n>.given``) and left no result: each counted whole."""
    total = 0.0
    for given in sorted((row_home / RUNS).glob(f"{prefix}*.given")):
        if spent_on_file(given.with_suffix(".json")) is None:
            try:
                total += float(re.sub(r"[^0-9.]", "", given.read_text(encoding="utf-8", errors="replace")) or 0)
            except ValueError:
                continue
    return total


def prepare_ceiling(row_home: Path, cap_usd: float) -> float:
    """What prepare may still spend on the row: half its cap less what earlier prepares spent (or reserved and
    never settled), and never more than the cap less everything the row has spent."""
    before = spent_on(row_home, "prepare-") + unsettled(row_home, "prepare-")
    return max(0.0, min(cap_usd / 2 - before, cap_usd - row_spent(row_home)))


def _lead(row_home: Path) -> Path:
    """The folder of the row's conversation's lead (bin/ops-supervisor ``$ST/lead-<conversation>``)."""
    key = re.sub(r"[^a-z0-9:]", "", _read(row_home / "conversation")) or row_home.name
    return row_home.parent.parent / "state" / "monitor" / f"lead-{key}"


def lead_run(row_home: Path) -> str:
    """The lead that runs the row's tools now, as bin/ops-supervisor started it: its Claude session id (``sid`` in the
    lead's folder) and its newest run (``runs/<n>.given``, one per start or resume), as ``<sid>:<n>``. A fresh lead
    after a crash or failover has another session; a resume, another run. "" when no lead's folder names one (an SMD
    session's hand run, a test)."""
    lead = _lead(row_home)
    sid = _read(lead / "sid")
    runs = [int(g.stem) for g in (lead / "runs").glob("*.given") if g.stem.isdigit()]
    return f"{sid}:{max(runs)}" if sid and runs and " " not in sid else ""


def conversation_left(row_home: Path) -> float:
    """What the row's conversation has left of its runaway stop, as bin/ops-supervisor counts it: the stop and the open
        rows its lead last ran with (``cap`` and ``homes`` in the lead's folder) less lead_spend ``conversation``; and
        never more than this row's own cap less its spend. A row no lead has run for is a conversation of its own. Spend
    that cannot be read, here or by bin/ops-supervisor (``spend-unread``), leaves nothing."""
    from document_deliverables.support.lead_spend import conversation

    try:
        own = float((row_home / "cap_usd").read_text(encoding="utf-8").strip()) - row_spent(row_home)
    except (OSError, ValueError):
        return 0.0
    lead = _lead(row_home)
    if (lead / "spend-unread").exists():
        return 0.0  # bin/ops-supervisor could not read it: the lead goes on, nothing starts beside it
    try:
        cap = float(_read(lead / "cap"))
    except ValueError:
        return own
    try:
        return min(own, cap - conversation(lead, [Path(h) for h in _read(lead / "homes").split()]))
    except Exception:  # noqa: BLE001 - spend that cannot be read refuses the side run; the lead goes on without it
        return 0.0


def side_ceiling(row_home: Path) -> float:
    """What a run beside the lead (row_tools ``prepare``, ``recipe``, the check's ``verify``) may spend: half of what
    the conversation has left, the other half the lead's; and, with the lead's current run's limit (its newest
    ``runs/<n>.given``), never more than half of that less what every side run on the conversation's rows has spent
    since that run began (a run with no result yet at its whole limit)."""
    half = conversation_left(row_home) / 2
    lead = _lead(row_home)
    runs = sorted((int(g.stem), g) for g in (lead / "runs").glob("*.given") if g.stem.isdigit())
    if runs:
        given = runs[-1][1]
        try:
            since = datetime.fromisoformat(_read(given.with_suffix(".since")).replace("Z", "+00:00")).timestamp()
            limit = float(re.sub(r"[^0-9.]", "", _read(given)) or 0)
        except ValueError:
            return 0.0  # the lead's run unread: nothing beside it
        homes = [Path(h) for h in _read(lead / "homes").split()] or [row_home]
        taken = sum(_taken(g) for h in homes for k in BESIDE for g in (h / RUNS).glob(f"{k}-*.given")
                    if g.stat().st_mtime >= since)  # fmt: skip
        half = min(half, limit / 2 - taken)
    return max(0.0, half)


#: The runs beside the lead: the ones it starts itself (side_run.py), and the check's independent read
#: (result_verify.py), so a reading is counted against the same half.
BESIDE = ("prepare", "recipe", "verify")


def _taken(given: Path) -> float:
    """What a side run holds of the lead's half: its settled spend, or its whole limit while it has left no result
    (running, or killed). A settled run counted at its limit would take the half away one reservation at a time."""
    spent = spent_on_file(given.with_suffix(".json"))
    return _limit(given) if spent is None else spent


def _limit(given: Path) -> float:
    try:
        return float(re.sub(r"[^0-9.]", "", _read(given)) or 0)
    except ValueError:
        return 0.0


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def reserve(row_home: Path, kind: str, limit: float) -> Path:
    """Before a run's first paid call: a new worker-runs/<kind>-<n>.given holding its limit, created
    exclusively, so a run killed before it settles is counted at its whole limit (the earlier Supervisor).
    Returns the <kind>-<n>.json that ``settle`` writes."""
    runs = row_home / RUNS
    runs.mkdir(parents=True, exist_ok=True)
    pattern = re.compile(rf"{kind}-(\d+)\.(?:json|given)")
    n = max((int(m.group(1)) for p in runs.iterdir() if (m := pattern.fullmatch(p.name))), default=0) + 1
    while True:
        given, path = runs / f"{kind}-{n}.given", runs / f"{kind}-{n}.json"
        try:
            fd = os.open(given, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            n += 1
            continue
        if path.exists():  # an older writer's result under this number: never shared
            os.close(fd)
            n += 1
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(f"{limit:.6f}\n")
        return path


def settle(path: Path, spent: float, by_model: dict[str, float] | None = None) -> None:
    """The run's spend, one ``{"total_cost_usd": x}`` line, in the .json its reservation named. ``by_model``: what its
    calls cost by model (lead_spend.by_model), kept there as an agent's own result says it, since the ledger they come
    from goes with the matter's files."""
    said: dict[str, Any] = {"total_cost_usd": round(spent, 6)}
    if by_model:
        said["modelUsage"] = {model: {"costUSD": round(usd, 6)} for model, usd in by_model.items()}
    path.write_text(json.dumps(said) + "\n", encoding="utf-8")


class Purse:
    """What may still be spent, and what was: projections are each request's most (direct_model ``price``)."""

    def __init__(self, left: float, still_ours: Callable[[], None]) -> None:
        from tasks.budget import Pricing  # pyright: ignore[reportMissingImports] - the task runner
        from document_deliverables.support import direct_model

        self.pricing = Pricing.load(direct_model.PRICING)
        self.left, self.charged, self.paid = left, 0.0, False
        #: The usage ledgers this purse reads its spend from, each from where it stood when watched: every
        #: billed request is there (a refusal too, which never reaches a caller's on_result).
        self._ledgers: dict[Path, list[float]] = {}
        #: Called once, before the first paid call (the run's spend reservation).
        self.on_paid: Callable[[], None] | None = None
        #: Submitted batch requests not yet answered, at their projected price: held against the purse too.
        self.committed = 0.0
        #: Each stage's request shape, for the doorway's own checks: (model, images per item, max tokens, chars).
        self.shapes: dict[str, tuple[str, int, int, int]] = {}
        #: A stage priced per item in place of its shape (a page read): (batch price, direct price).
        self.per_item: dict[str, tuple[float, float]] = {}
        #: Asked before every paid call this purse gates, a batch or one request (still_ours.Gate): raises when
        #: the row is no longer the workspace's to pay for. Required, so a purse, and every call through it, has one.
        self.still_ours = still_ours

    def watch(self, ledger: Path) -> None:
        if ledger not in self._ledgers:
            self._ledgers[ledger] = [float(ledger.stat().st_size if ledger.is_file() else 0), 0.0]

    @property
    def spent(self) -> float:
        """What was paid: the ledgers' rows since watched, priced, and charges no row reported."""
        for ledger, held in self._ledgers.items():
            if not ledger.is_file():
                continue
            with ledger.open("rb") as fh:
                fh.seek(int(held[0]))
                chunk = fh.read()
            whole = chunk[: chunk.rfind(b"\n") + 1]
            held[0] += len(whole)
            for line in whole.decode("utf-8", errors="replace").splitlines():
                try:
                    held[1] += self.pricing.price_row(json.loads(line))
                except (ValueError, TypeError, AttributeError, KeyError):
                    continue
        return self.charged + sum(h[1] for h in self._ledgers.values())

    def project(self, model: str, *, chars: int, images: int, items: int, max_tokens: int, batch: bool) -> float:
        from document_deliverables.support.direct_model import CHARS_PER_TOKEN, IMAGE_TOKENS

        rate = self.pricing.rate_for(model)
        tokens_in = chars // CHARS_PER_TOKEN + images * IMAGE_TOKENS
        cents = tokens_in * rate.input_per_million_cents * self.pricing.cache_write_multiplier
        cents += items * max_tokens * rate.output_per_million_cents
        return cents / 1e8 * (self.pricing.batch_multiplier if batch else 1.0)

    def fits(self, cost: float) -> bool:
        return self.spent + self.committed + cost <= self.left + 1e-9

    def _hold(self, cost: float) -> None:
        from tasks.limits import LimitHold  # pyright: ignore[reportMissingImports] - the task runner

        if not self.fits(cost):
            raise LimitHold("prepare_ceiling", "prepare_ceiling: the request would pass what the row allows")
        if not self.paid and self.on_paid is not None:
            self.on_paid()
        self.paid = True

    def item_price(self, stage: str, batch: bool) -> float:
        """One item of the stage at its projected price."""
        if stage in self.per_item:
            return self.per_item[stage][0 if batch else 1]
        model, images, max_tokens, chars = self.shapes[stage]
        return self.project(model, chars=chars, images=images, items=1, max_tokens=max_tokens, batch=batch)

    def settle(self, stage: str) -> None:
        """One submitted request answered: its projection leaves ``committed`` (its real cost is ``take``n)."""
        self.committed = max(0.0, self.committed - self.item_price(stage, batch=True))

    def charge(self, cost: float) -> None:
        """Spend that no result reported (a cancelled batch's unanswered requests), at its projected price."""
        self.charged += cost
        self.paid = self.paid or cost > 0

    def gate_batch(self, stage: str, n: int, chars: int) -> None:
        self.still_ours()
        if stage in self.per_item:
            cost = n * self.per_item[stage][0]
        else:
            model, images, max_tokens, _ = self.shapes[stage]
            cost = self.project(model, chars=chars, images=images * n, items=n, max_tokens=max_tokens, batch=True)
        self._hold(cost)
        self.committed += cost

    def gate_one(self, stage: str) -> None:
        self.still_ours()
        if stage in self.per_item:
            self._hold(self.per_item[stage][1])
            return
        model, images, max_tokens, chars = self.shapes[stage]
        self._hold(self.project(model, chars=chars, images=images, items=1, max_tokens=max_tokens, batch=False))


# ---- the paid reads --------------------------------------------------------------------------------------


class Unreachable(Exception):
    """The seat did not answer (a transport fault, never an answer): prepare ends ``continue`` and writes no
    READY, so an outage never reads as an empty store, an empty record or a matter with no privilege settings."""

    def __init__(self, what: str) -> None:
        super().__init__(what)
        self.what = what


def transport(error: str) -> bool:
    """Whether a seat call's error is a fault of the call, never the seat's answer: RealSeat turns a raised
    call into seat_errors ``error_code`` (``seat_unreachable:...``, ``timeout_expired``, ``o_s_error``, a
    ``*_error``), and a missing payload is ``no_payload``. The seat's own refusals are fixed words."""
    head = error.split(":", 1)[0]
    return head in ("no_payload", "seat_unreachable") or head.endswith(("_error", "_expired"))


def asked(seat: Any, op: str, args: dict[str, Any], what: str) -> dict[str, Any]:
    """The seat's answer to one read, or Unreachable when the call reached nothing."""
    try:
        got = seat(op, args)
    except Exception as exc:
        raise Unreachable(what) from exc
    if not isinstance(got, dict) or transport(str(got.get("error") or "")):
        raise Unreachable(what)
    return got


def pulled(seat: Any, matter_dir: Path, matter_id: str) -> str:
    """The matter pulled into the empty ``matter_dir`` (row_tools ``prepare-run``): "" once pulled; a seat not
    reached is never an answer (:func:`asked`): nothing is left laid out and the run ends
    ``continue:prepare.unreachable.pull_matter``, so the next run pulls it again; the seat's refusal is
    ``failed:pull_<its code>``."""
    matter_dir.mkdir(parents=True, exist_ok=True)
    try:
        got = asked(seat, "pull_matter", {"matter_id": matter_id, "dest": str(matter_dir)}, "pull_matter")
    except Unreachable as gone:
        shutil.rmtree(matter_dir, ignore_errors=True)  # a part pulled is never prepared as the whole matter
        return f"continue:prepare.unreachable.{gone.what}"
    return "" if got.get("ok") else f"failed:pull_{got.get('error') or 'refused'}"


class _SeatStore(seat_order.SeatPageStore):
    """The seat's page store, asked at most seat_order.MAX_PAGES pages at a time; a seat that cannot be
    reached raises Unreachable (a refused read holds nothing, so the page is read some other way)."""

    def readings(self, sha: str, pages: list[int]) -> dict[int, str]:
        out: dict[int, str] = {}
        for i in range(0, len(pages), seat_order.MAX_PAGES):
            got = asked(self.seat, "page_readings", {"sha256": sha, "pages": pages[i : i + seat_order.MAX_PAGES]}, "page_store")  # fmt: skip
            if got.get("ok") and isinstance(got.get("pages"), dict):
                out |= {int(n): str(t) for n, t in got["pages"].items() if isinstance(t, str) and t.strip()}
        return out


class _Renderer:
    """A page's picture as the seat's chronology renders it (tasks.stages.vision ``render_page``), one file open."""

    def __init__(self) -> None:
        self.path: Path | None = None
        self.doc: Any = None

    def __call__(self, path: Path, page: int, name: str) -> str:
        import pymupdf  # pyright: ignore[reportMissingImports] - the task runner
        from tasks.stages.vision import render_page  # pyright: ignore[reportMissingImports] - the task runner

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

    #: How long the doorway sleeps between polls of a batch (llm.Doorway ``poll_s``), and the pictures one batch
    #: carries (page_images ``byte_groups``; None: its own budget).
    poll_s = 30.0
    group_bytes: int | None = None

    def __init__(self, work: Path, matter: str, client: Any, purse: Purse, page_root: Path,
                 render: Callable[[Path, int, str], str] | None = None, batch_dir: Path | None = None) -> None:  # fmt: skip
        from tasks.matter import paid, policy  # pyright: ignore[reportMissingImports] - the task runner
        from document_deliverables.support import chron_page_store

        self.work, self.matter, self.client, self.purse = work, matter, client, purse
        #: The batch claims: the matter's own (prepared-cache/<matter>/batch), so a second row on the matter
        #: resumes the first's batch rather than paying for it again.
        self.batch_dir = batch_dir or work / "batch"
        self.vision_model = models.of("prepare:vision")
        self.method = paid.method(policy.CHRONOLOGY, self.vision_model).version
        page_root.mkdir(parents=True, exist_ok=True)
        self.store = chron_page_store.open_store(page_root)
        self.render = render or _Renderer()
        self.purse.watch(work / "usage-ledger.jsonl")
        #: The custom ids a result came back for.
        self.answered: set[str] = set()
        self.purse.per_item[VISION] = (self.page_price(True), self.page_price(False))

    def door(self, window: float, batched: bool, gate: bool = True) -> Any:
        from tasks.ledger import Ledger  # pyright: ignore[reportMissingImports] - the task runner
        from tasks.llm import Doorway  # pyright: ignore[reportMissingImports] - the task runner

        self.work.mkdir(parents=True, exist_ok=True)
        return Doorway(ledger=Ledger(self.work / "usage-ledger.jsonl"), client=self.client, log=_log,
                       batch_stages=frozenset({VISION, DIGEST}) if batched else frozenset(),
                       max_wait_s=max(window, 0.0), poll_s=self.poll_s, before_request=self.purse.gate_one,
                       before_batch=self.purse.gate_batch if gate else None)  # fmt: skip

    def window(self, stage: str, deadline: float | None) -> float:
        """How long the stage's batch may be waited on: to the wall, and no claim past BATCH_WINDOW_S."""
        from tasks.batch_files import batch_files  # pyright: ignore[reportMissingImports] - the task runner

        left = BATCH_WINDOW_S if deadline is None else deadline - time.monotonic()
        ages = [time.time() - _stamp(rec.get("submitted_ts")) for rec in batch_files(self.batch_dir, stage).values()]
        return min(left, BATCH_WINDOW_S - max(ages, default=0.0))

    def claimed(self, stage: str) -> bool:
        from tasks.batch_files import batch_files  # pyright: ignore[reportMissingImports] - the task runner

        return bool(batch_files(self.batch_dir, stage))

    def give_up(self, stage: str) -> None:
        """Every claimed batch of the stage cancelled and forgotten. Its requests no result came back for are
        charged at their projected price: a cancelled batch still bills what finished in it, never $0."""
        from tasks.batch_files import batch_files  # pyright: ignore[reportMissingImports] - the task runner

        for fn, rec in batch_files(self.batch_dir, stage).items():
            unanswered = [c for c in rec.get("custom_ids") or [] if c not in self.answered]
            self.purse.charge(len(unanswered) * self.purse.item_price(stage, batch=True))
            try:
                self.client.messages.batches.cancel(str(rec.get("id")))
            except Exception as exc:  # noqa: BLE001 - a batch that cannot be cancelled ends on its own
                _log(f"  prepare: could not cancel a batch: {type(exc).__name__}")
            (self.batch_dir / fn).unlink(missing_ok=True)
        self.purse.committed = 0.0

    def collected(self, stage: str) -> None:
        """The stage's claims forgotten once every result in them is read: a claim's age is only ever an
        uncollected batch's (``window``)."""
        for fn in self._claims(stage):
            (self.batch_dir / fn).unlink(missing_ok=True)
        self.purse.committed = 0.0

    def page_price(self, batch: bool) -> float:
        """One page read, priced as the chronology route projects a page (tasks.budget ``page_usd``, billing_update's RATE:
        a page image and its share of the prompt in, a page's transcription out) at this read's model."""
        from tasks.budget import page_usd  # pyright: ignore[reportMissingImports] - the task runner

        usd = page_usd(self.purse.pricing.rate_for(self.vision_model))
        return usd * (self.purse.pricing.batch_multiplier if batch else 1.0)

    def page_cost(self, n: int, batch: bool) -> float:
        return n * self.page_price(batch)

    def affordable(self, batch: bool) -> int:
        """How many pages still fit the purse at the projected page price."""
        price = self.page_price(batch)
        return max(0, int((self.purse.left - self.purse.spent) / price + 1e-9)) if price > 0 else 0

    def pages(self, wanted: list[tuple[dict[str, Any], int]], window: float, batched: bool) -> tuple[dict[tuple[str, int], str], bool]:  # fmt: skip
        """Each wanted (entry, page) read by the seat chronology's own page read; ({(sha, page): text}, whether
        a batch is still processing). Batched: every group is submitted first, then the batches are waited on
        once, to ``window``. An answer is kept in the page store; a failed or refused page stays unread."""
        from tasks.llm import Item  # pyright: ignore[reportMissingImports] - the task runner
        from tasks.stages import vision  # pyright: ignore[reportMissingImports] - the task runner

        wanted = list({(e["sha256"], n): (e, n) for e, n in wanted}.values())  # one request per page of bytes
        by_id = {_rid(e): e for e, _ in wanted}
        got: dict[tuple[str, int], str] = {}
        self.purse.shapes[VISION] = (self.vision_model, 1, vision.MAX_TOKENS, len(vision.SYSTEM) + len(vision.USER_TEXT))  # fmt: skip
        ask = {"model": self.vision_model, "system": vision.SYSTEM, "max_tokens": vision.MAX_TOKENS, "effort": "",
               "cache_blocks": ("system",), "batch_dir": self.batch_dir}  # fmt: skip

        def on_result(item: Any, result: Any, error: str | None) -> None:
            if item.custom_id in self.answered:
                return
            self.answered.add(item.custom_id)  # a failed request is not billed; a result is, below
            if batched:
                self.purse.settle(VISION)
            if result is None or error is not None:
                return
            entry, page = by_id[item.meta["id"]], int(item.meta["page"])
            if result.stop_reason in ("end_turn", "stop_sequence") and result.text.strip():
                if self.store is not None:
                    self.store.put(entry["sha256"], page, self.method, result.text, self.matter, stop_reason=result.stop_reason)  # fmt: skip
                got[(entry["sha256"], page)] = vision.handwriting_field(result.text)

        claimed = {c for rec in self._claims(VISION).values() for c in rec.get("custom_ids") or []} if batched else set()  # fmt: skip

        def items() -> Iterator[Any]:
            for entry, page in wanted:
                if _cid(entry, page) not in claimed:  # already submitted (by this row or another): never again
                    yield vision.page_item({"id": _rid(entry), "name": entry["name"]}, page,
                                           self.render(Path(entry["_path"]), page, _rid(entry)))  # fmt: skip

        waiting = False
        try:
            self._submit(items(), batched, on_result, ask)
            still = [Item(_cid(e, n), [], {"id": _rid(e), "page": n}) for e, n in wanted if _cid(e, n) not in self.answered]  # fmt: skip
            if batched and still and self._claims(VISION):  # one wait for every batch, to the window
                waiting = bool(
                    self.door(window, True, gate=False).batch_call(VISION, still, on_result, **ask).timed_out
                )
            if batched and not waiting:
                self.collected(VISION)
        finally:
            if self.store is not None:
                self.store.flush()
        return got, waiting

    def _submit(self, items: Iterator[Any], batched: bool, on_result: Any, ask: dict[str, Any]) -> None:
        """Every page item sent in byte groups (batched: each group submitted and polled once, never waited on);
        the ceiling holding leaves the rest unread. The renderer is closed either way."""
        from tasks.limits import LimitHold  # pyright: ignore[reportMissingImports] - the task runner
        from tasks.stages import page_images, vision  # pyright: ignore[reportMissingImports] - the task runner

        try:
            door = self.door(0.0, batched)
            for group in page_images.byte_groups(items, vision._image_bytes, self.group_bytes):
                door.batch_call(VISION, group, on_result, **ask)
        except LimitHold:
            _log("  prepare: the ceiling holds; the rest of the pages are left unread")
        finally:
            if isinstance(self.render, _Renderer):
                self.render.close()

    def _claims(self, stage: str) -> dict[str, dict[str, Any]]:
        from tasks.batch_files import batch_files  # pyright: ignore[reportMissingImports] - the task runner

        return dict(batch_files(self.batch_dir, stage))


def _cid(entry: dict[str, Any], page: int) -> str:
    """A page read's request id, as vision ``page_item`` names it."""
    return f"{_rid(entry)}-p{page}"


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
    from document_deliverables.support.wrapper_api import WrapperClient

    return WrapperClient()


def _has_key(client: Any) -> bool:
    ready = getattr(type(client), "ready", None)
    return not callable(ready) or bool(client.ready())


# ---- the worker's read, on demand ------------------------------------------------------------------------
