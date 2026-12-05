"""The plumbing every litigation run shares: the staged state file, the
per-matter artifacts, the progress line, and the per-call hook. Split from
``run.py`` (the stages) to keep each module under the size ceiling."""

from __future__ import annotations

import datetime as dt
import json
import time
from pathlib import Path
from typing import Any, Callable

from .. import paid, stop_request
from ..limits import LimitHold
from ..matter import paid as matter_paid
from . import eventmode, extract as extract_mod, fetch as fetch_mod, inventory
from .outcome import LitigationFailed
from .progress import Progress
from .tools import dump


class RunPlumbing:
    """What every run of this family keeps the same way (litigation, deadlines,
    case file): its seat, opened on first use; its staged state file; and the
    firm's day, frozen when the job first starts so a resume keeps its date."""

    data: Path
    job: Any
    firm: Any
    _seat_factory: Callable[[], Any] | None = None
    _seat: Any = None

    @property
    def seat(self) -> Any:
        if self._seat is None:
            if self._seat_factory is None:
                from ..seat import open_seat

                self._seat = open_seat(self.job.slug)
            else:
                self._seat = self._seat_factory()
        return self._seat

    def _state(self) -> dict[str, Any]:
        p = self.data / "state.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}

    def _put(self, key: str, value: Any) -> None:
        st = self._state()
        st[key] = value
        dump(self.data / "state.json", st)

    def _frozen_today(self, today: Callable[[], dt.date] | None) -> dt.date:
        stamp = self._state().get("today")
        if not stamp:
            if today is not None:
                d = today()
            else:
                from zoneinfo import ZoneInfo

                d = dt.datetime.now(ZoneInfo(str(self.firm.get("timezone")))).date()
            stamp = d.isoformat()
            self._put("today", stamp)
        return dt.date.fromisoformat(stamp)


class RunBase(RunPlumbing):
    log: Callable[[str], None]
    limits: Any
    budget: Any
    doorway: Any
    cache: Any = None
    #: The store of paid page text (``matter/store.PageStore``); None reads without it.
    page_store: Any = None
    _progress: Progress | None = None
    #: Set while a read stage runs matters at once (``workers.in_parallel``).
    _halt: Any = None
    #: The stages a stop may end the run before (the drafting run's ``_stage``
    #: checkpoint, shared): every earlier stage is on disk and none of these
    #: sits between a document filed and its delivery recorded. Empty for a
    #: lane that keeps no Machine-stop checkpoint (litigation arms SMD's only).
    CHECKPOINT_STAGES: frozenset[str] = frozenset()

    def _plan(self) -> dict[str, Any]:
        raise NotImplementedError

    def _active(self) -> list[str]:
        raise NotImplementedError

    @staticmethod
    def _fetch_ids(p: dict[str, Any]) -> list[str]:
        raise NotImplementedError

    # ---- before the fetch: what the text cache already holds, and the disk -------------
    def _fill_from_cache(self) -> dict[str, int]:
        """{matter: files filled from the text cache instead of downloaded}."""
        filled = {
            mid: fetch_mod.fill_from_cache(
                self.cache, self.data, mid, inventory.files_of(self.data, mid), self._fetch_ids(self._plan()[mid])
            )
            for mid in self._active()
        }
        if sum(filled.values()):
            self.log(f"[fetch] {sum(filled.values())} files filled from the text cache, not downloaded")
        return filled

    def _heal_cached(self) -> None:
        """Cache-filled rows whose text copy is gone are filled again or
        downloaded before extract; any still without text stop the run
        (retryable), never become an unreadable-file finding."""
        lost = []
        for mid in self._active():
            files = inventory.files_of(self.data, mid)
            lost += fetch_mod.heal_cached(lambda: self.seat, self.cache, self.data, mid, files, self.log)
        if lost:
            raise LitigationFailed(
                f"fetch_unfinished: {len(lost)} cached files lost their text and could not be fetched"
            )

    def _disk_preflight(self) -> None:
        pending = count = 0
        for mid in self._active():
            b, n = fetch_mod.pending_bytes(
                self.data, mid, inventory.files_of(self.data, mid), self._fetch_ids(self._plan()[mid])
            )
            pending, count = pending + b, count + n
        fits, needed, free = fetch_mod.disk_check(self.data, pending)
        gb = 1 << 30
        self.log(f"[fetch] {count} files to fetch, {pending / gb:.1f} GB listed; {free / gb:.1f} GB free")
        if not fits:
            raise LitigationFailed(
                f"disk_short: {count} files to fetch need {needed / gb:.1f} GB with headroom; "
                f"the volume has {free / gb:.1f} GB free. Extend the seat's volume, then resume"
            )

    def _before_call(self, stage: str) -> None:
        """Every paid call: a quiet stage speaks (counts only), then the limits.
        With read workers, a sibling's stop ends this call before it starts,
        and this call's own hold trips that stop for every sibling."""
        if self._progress is not None:
            self._progress.beat()
        halt = self._halt
        if halt is not None:
            halt.check()
        try:
            self.limits.check_each_call(self.budget.refresh(), stage)
        except LimitHold as hold:
            if halt is not None:
                halt.trip(hold)
            raise

    def _open_paid(
        self,
        *,
        pricing: str | None,
        client: Any,
        log: Callable[[str], None],
    ) -> None:
        """The job's paid session, capped by the job's own caps or else the
        firm's, every request passing ``_before_call`` first."""
        cap = self.job.per_job_cap_usd or float(self.firm.data["per_job_cap_usd"])
        monthly = self.job.monthly_budget_usd or float(self.firm.data["monthly_budget_usd"])
        session = paid.open_session(
            self.data,
            paid.Caps(cap_usd=cap, monthly_budget_usd=monthly, month_cents_used=self.job.month_cents_used),
            pricing=pricing,
            client=client,
            log=log,
            before_request=self._before_call,
        )
        self.pricing, self.budget, self.limits, self.doorway = (
            session.pricing,
            session.budget,
            session.limits,
            session.doorway,
        )

    def _frozen_events_mode(self) -> bool:
        """The seat's ``status_from_events`` switch, read fresh when a job first
        starts and kept in its state, so one job is one mode however it resumes."""
        mode = self._state().get(eventmode.STATE_KEY)
        if mode is None:
            mode = eventmode.current(self.log)
            self._put(eventmode.STATE_KEY, mode)
        return mode == eventmode.ENFORCE

    def _is_done(self, stage: str) -> bool:
        return self._state().get(stage, {}).get("status") == "done"

    def reopen(self, stages: list[str]) -> None:
        """Reopen the named stages AND every stage after the earliest of them
        (a re-read must be re-gated and rebuilt). A read stage's per-matter
        artifacts go too, unread markers included, or the stage would skip
        every matter it already did."""
        from .run import STAGES

        known = [s for s in stages if s in STAGES]
        if not known:
            return
        first = min(STAGES.index(s) for s in known)
        for s in STAGES[first:]:
            if s in self._state():
                self._put(s, {"status": "reopened"})
        reads = [s for s in STAGES[first:] if s in ("read1", "read2", "read3")]
        root = self.data / "m"
        for mdir in root.iterdir() if root.is_dir() else []:
            for s in reads:
                (mdir / f"{s}.json").unlink(missing_ok=True)
            if reads:
                (mdir / "unread.json").unlink(missing_ok=True)

    def _stage(self, name: str, fn: Callable[[], Any]) -> None:
        if self._is_done(name):
            return
        if name in self.CHECKPOINT_STAGES:
            stop_request.check(name)  # a stop or a release's pause: every earlier stage is on disk
        t0 = time.time()
        self.log(f"[{name}] start")
        fn()
        self._note_cache()
        self._put(
            name, {"status": "done", "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "seconds": round(time.time() - t0, 1)}
        )

    def _note_cache(self) -> None:
        """A text cache that stopped writing is recorded in the job's state,
        never silent: the job reads on, and the next one pays again."""
        c = self.cache
        if c is not None and c.quiet and not self._state().get("cache_disabled"):
            self._put("cache_disabled", c.quiet_reason or "writes failed")
        if self.page_store is not None:
            self.page_store.flush()  # the job's page_store.json: store on or off, its hits and misses

    def _json(self, name: str) -> Any:
        return json.loads((self.data / name).read_text(encoding="utf-8"))

    def _printout_alerts(self) -> dict[str, Any]:
        """``proof.alerts`` the print-out owes SMD (a refused recipe,
        ``printout.alerts``); empty when it owes none."""
        from .printout import alerts

        p = self.data / "book-printout.json"
        got = alerts(self._json(p.name)) if p.is_file() else []
        return {"alerts": got} if got else {}

    def _mfile(self, mid: str, name: str) -> Path:
        return fetch_mod.matter_dir(self.data, mid) / name

    def _mjson(self, mid: str, name: str) -> Any:
        p = self._mfile(mid, name)
        return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else None

    def _ocr(self, png: bytes) -> str:
        if self._progress is not None:
            self._progress.add("vision pages")
        model, pol = self.firm.model("transcription"), extract_mod.POLICY

        def read() -> tuple[str, str]:
            return matter_paid.ocr_plain(
                self.doorway, "litigation_ocr", model=model, png=png, prompt=extract_mod.OCR_PROMPT,
                max_tokens=pol.max_tokens,
            )  # fmt: skip

        return matter_paid.stored(self.page_store, lambda render: matter_paid.method(pol, model, render), read)

    def _reading(self, stage: str, audit: bool = False) -> Progress:
        n = sum(1 for p in self._plan().values() if p["read_groups"] or (audit and p["audit"] == "all"))
        self._progress = Progress(self.log, stage, n, "matters started", every=1)
        return self._progress
