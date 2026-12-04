"""``DraftingRun``'s free stages, before anything is paid: the matter record,
the filing destination, the preflight count, the estimate against the caps,
and a response job's scope. Split from ``run.py`` at the module-size ceiling;
``DraftingRun`` inherits it, so every caller is unchanged.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from .. import limits as limits_mod
from ..demand import facts as facts_mod, preflight
from . import evidence_cost, exhibit_plan, exhibit_stage, response_cost
from .outcome import DraftingFailed, DraftingHold

#: Scoped and priced over what its sets read (response_scope.py, response_cost.py).
RESPONSE = "discovery_response"


class FreeStages:
    """Mixin of ``DraftingRun``: what it supplies is below."""

    if TYPE_CHECKING:
        data: Path
        job: Any
        firm: Any
        cls: str
        dview: Any
        pricing: Any
        budget: Any
        limits: Any
        evidence: Any
        log: Callable[[str], None]
        _units: Any
        doorway: Any
        reexec: Callable[[], None] | None

        @property
        def seat(self) -> Any: ...
        def _state(self) -> dict[str, Any]: ...
        def _put(self, key: str, value: Any) -> None: ...
        def _json(self, name: str) -> Any: ...
        def _write(self, name: str, obj: Any) -> None: ...
        def _is_done(self, stage: str) -> bool: ...
        def _stage(self, name: str, fn: Callable[[], Any]) -> None: ...

    # ---- free stages -----------------------------------------------------------------
    def _facts(self) -> None:
        from . import exhibit_stage

        # The client's date of birth is read only for a firm whose exhibits are built (exhibit_stage.on).
        self._write("facts.json", facts_mod.read(self.seat, self.job.matter_id, dob=exhibit_stage.on(self.firm.data)))
        self._check_facts()

    def _check_facts(self) -> None:
        errs = facts_mod.blocking_errors(self._json("facts.json"))
        if errs:
            raise DraftingFailed(
                "record_unreadable: the matter record could not be read in full: " + "; ".join(errs)[:400]
            )

    def _destination(self) -> None:
        job = self.job
        if facts_mod.matter_number(self.seat, job.matter_id) != job.matter_number:
            raise DraftingHold(
                f"destination_mismatch: the matter id does not carry matter number {job.matter_number}; nothing was read"
            )
        if job.file_to_id == job.matter_id:
            return
        if job.file_to_number not in self.firm.rehearsal_matters:
            raise DraftingHold(
                f"destination_unauthored: the job files to matter {job.file_to_number}, which is neither the matter it reads nor an "
                "authored rehearsal matter; refused"
            )
        if facts_mod.matter_number(self.seat, job.file_to_id) != job.file_to_number:
            raise DraftingHold(
                f"destination_mismatch: the filing destination's id does not carry matter number {job.file_to_number}"
            )

    def _transcribed(self) -> None:
        """Transcription, then the printed-email wall over what it read: both walks
        (``run._walk``, ``osc.OscResponse._osc_walk``) read the file this way."""
        from ..demand import transcribe
        from ..matter import store as page_store_mod
        from .run import CONCURRENCY

        f = self._json("facts.json")
        transcribing = not self._is_done("transcribe")
        self._stage(
            "transcribe",
            lambda: transcribe.run(
                self.data,
                self.doorway,
                self.firm.model("transcription"),
                self.log,
                CONCURRENCY,
                matter_id=self.job.matter_id,
                lane="drafting",
                record_to=self.job.job_dir / page_store_mod.RECORD,
            ),  # fmt: skip
        )
        if transcribing and self.reexec is not None:
            # Reading page images grows the heap far past what the rest of the
            # job needs, and the process does not give it back: a 1,083-page
            # file was killed at its 1 GiB cap while rendering, long after the
            # images were done with. Every stage so far is on disk, so a fresh process picks up
            # at the next one with none of that heap.
            self.log("  transcription done; continuing in a fresh process")
            self.reexec()
        client = set(f.get("client_emails") or [])
        self._stage("wall-transcribed", lambda: preflight.wall_printed_emails(self.data, self.dview, client, self.log))

    def _preflight(self) -> None:
        # The ledger path is priced stage by stage from the file's real pages
        # (evidence_cost.py), never by the digest path's flat tail.
        tail = (
            (lambda rows: evidence_cost.project(rows, self.firm.data, self.pricing, self.cls))
            if self.evidence.ledger
            else None
        )
        report = preflight.run(self.data, self.dview, self._json("facts.json"), self.log, tail=tail)
        if not report["documents"]:
            raise DraftingHold(
                "no_readable_documents: the matter file has no readable documents to draft from; nothing was spent"
            )

    def _estimate(self) -> None:
        if self.job.allowance_remaining is not None and self.job.allowance_remaining <= 0 and not self.budget.refresh():
            raise limits_mod.LimitHold(
                "drafting_allowance_per_cycle",
                "drafting_allowance_per_cycle: this cycle's drafting jobs are used; nothing was spent",
            )
        # PR3: a response job is priced over its scoped corpus (response_cost.py).
        est = self._json(response_cost.FILE) if self.cls == RESPONSE else self._json("preflight.json")["estimate"]
        spent = self.budget.refresh()
        try:
            self.limits.check_before_paid(
                projected_usd=max(0.0, float(est["usd"]) - spent), spent_usd=spent, stage="the first paid stage"
            )
        except limits_mod.LimitHold as hold:
            raise limits_mod.LimitHold(
                hold.setting,
                f"{hold.reason} (estimate before anything was paid: {est['pages']:,} pages, "
                f"{est['characters']:,} characters, {est['transcription_pages']:,} pages to transcribe, "
                f"{est['usd']:.2f} USD)",
            ) from None

    def _scope(self) -> None:
        """PR3 hook: a response job reads only what its sets need; the estimate
        over that, its finish time, and the units cheapest first (response_cost.py)."""
        plan = self._state()["units"]
        est = response_cost.scope_and_estimate(
            self.data, self.firm.data, self.pricing, plan, self._json("facts.json"),
            self.firm.model("transcription"), self.log,
        )  # fmt: skip
        self._put("units", response_cost.cheapest_first(plan, est))
        self._units = None
        # Each pulled file in its exhibit, when the firm authored the table (exhibit_plan.py).
        exhibit_plan.run(self.data, self.firm.data, plan)
        # The exhibit readings priced into the estimate, or the exhibits held (exhibit_stage.py).
        exhibit_stage.price(self, est, plan)
        self._put("expected_finish", est["expected_finish"])

    def _exhibits(self) -> None:
        """The exhibit PDFs, read and built before any unit is drafted
        (exhibit_stage.py); the page pictures' heap is left behind in a fresh process."""
        fresh = not self._is_done("exhibits")
        self._stage("exhibits", lambda: exhibit_stage.stage(self, self._state()["units"]))
        rec = exhibit_stage.built_record(self.data)
        if fresh and rec is not None and rec.get("built") and self.reexec is not None:
            self.log("  exhibits built; continuing in a fresh process")
            self.reexec()
