"""The discovery unit plan (``DraftingRun`` mixes it in).

Split from ``served.py`` at the module-size ceiling. A propounded set plans
exactly where it always did, after the transcription and the caption stage
(``finish.units``): the sets the request names, the firm's default sets when
it authored them and the request names none or asks for "the usual", the
standard package when it asks for "sets of discovery" naming no kind
(``set_package.py``), one unit
per (party, set) when it serves several (``parties.py``). A response job plans
from SMD's served sets (``served.py``), and only that check runs before
anything is paid (``_plan_before_spend``): it reads the hand file alone, never
a caption.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from . import (
    amended,
    challenge,
    parties,
    plan_early,
    provenance,
    response_owned,
    rules_uncoded,
    served_find,
    set_package,
    sets,
    unit_holds,
)
from .forms import lane_hook, read_stage
from .outcome import DraftingFailed
from .run_free import RESPONSE
from .served import PLAN_STOPS, PLANNED_CLASSES, clients_of, frozen, has_plan, outcomes, plan_units, review_map
from ..attorneys.seat import roster_for
from .served import stop_note
from .served_find import other_side


class DiscoveryPlan:
    """Mixin: ``DraftingRun`` supplies cls, data, job, firm and the state
    helpers; ``finish.Finish`` supplies units, _names and _served_on."""

    if TYPE_CHECKING:  # what DraftingRun (run.py) and Finish (finish.py) supply
        cls: str
        data: Path
        job: Any
        firm: Any
        doorway: Any
        budget: Any
        pricing: Any
        limits: Any
        _title: str
        log: Callable[[str], None]

        def _state(self) -> dict[str, Any]: ...
        def _put(self, key: str, value: Any) -> None: ...
        def _stage(self, name: str, fn: Callable[[], Any]) -> None: ...
        def units(self) -> list[Any]: ...
        def _names(self, u: Any = None) -> dict[str, str]: ...
        def _served_on(self) -> list[str]: ...
        def _close_request(self) -> None: ...
        def _estimate(self) -> None: ...
        def _scope(self) -> None: ...
        def _caption(self) -> None: ...

    def _before_the_read(self) -> None:
        """What a job settles before its file is read (``run._walk``): the
        estimate, and for a discovery job its plan. The request door closes
        (``run._close_request``) before the first of them that reads the request:
        the finder, which reads it for the served sets to answer, and the early
        caption and plan, which read it for which sets, on which parties."""
        if self.cls == RESPONSE:
            # PR3 hook: the plan, then the scope, then the estimate over what is read.
            self._close_request()
            self._plan_before_spend()
            self._stage("scope", self._scope)
            self._estimate()
            return
        self._estimate()
        self._plan_before_spend()  # a planned class's served sets, before anything is paid
        if self.cls == "discovery_set" and plan_early.settled(self.data):
            # The caption and the party plan before the file is read, when the
            # paper read now is the one read after (plan_early.py): a party the
            # matter does not have stops after one caption read.
            self._close_request()
            self._stage("caption", self._caption)
            self._stage("plan", self.units)

    def _plan_before_spend(self) -> None:
        """A response job's served sets, after the estimate and before the
        transcription. Its stops (``served_*``) end the job with nothing paid
        and leave SMD ``smd-needs.json`` with the job's frozen wording rules.
        A plan already in state.json is reused. Nothing else plans early: a
        propounded set plans after its caption stage, as it always has."""
        if self.cls not in PLANNED_CLASSES:
            return
        try:
            # The served sets found in the matter file first; SMD's hand
            # served.json, when there, is the override (served_find.py).
            self._stage("find", self._find_served)
            self._stage("plan", self.units)
            response_owned.before_spend(self)  # each response set's parties and title (response_owned.py)
            rules_uncoded.before_spend(self)  # a set carrying a firm rule no code applies (rules_uncoded.py)
            lane_hook.before_spend(self)  # a served form set's policy, rules and boxes (forms/lane_hook.py)
        except DraftingFailed as exc:
            code = str(exc).split(":", 1)[0]
            if code in PLAN_STOPS or code in lane_hook.STOPS or code in ("challenge_unread", rules_uncoded.REASON):
                hand = code in lane_hook.POLICY_STOPS or code == rules_uncoded.REASON
                stop_note(self.job.job_dir, self.data, str(exc), served_shape=not hand)
            raise

    def _find_served(self) -> None:
        """The ``find`` stage: one capped call per served candidate through the
        job's own doorway and spend ledger (stage ``served-find``)."""
        model = self.firm.model("transcription")
        rate = self.pricing.rate_for(model)

        def ask(text: str) -> str:
            messages: list[dict[str, Any]] = [{"role": "user", "content": text}]
            return self.doorway.call(
                served_find.STAGE, model=model, system=served_find.SYSTEM, messages=messages,
                max_tokens=served_find.MAX_TOKENS, effort="",
            ).text  # fmt: skip

        def spent() -> float:
            self.budget.refresh()
            return float(self.budget.by_stage().get(served_find.STAGE, 0.0))

        def next_cost(chars: int) -> float:
            # About 3 characters a token for the input (an over-estimate), every output token asked for.
            cents = chars / 3 * rate.input_per_million_cents + served_find.MAX_TOKENS * rate.output_per_million_cents
            return cents / 1e8

        served_find.find(
            self.data,
            self.job.job_dir,
            self.job.request_text,
            served_find.Reader(ask, spent, next_cost, transcribe=self._transcribe_scans),
            clients=clients_of(self.data),
            other_side=other_side(self.data),
            title=self._title,
            form_by_operator=lane_hook.by_operator(self.firm.data),
            firm=provenance.our_firm(self.firm.attorneys, roster_for(self)),
        )
        # Each served form set the Operator drafts: its boxes read before the plan
        # (forms/read_stage.py); a firm with no form policy reads and spends nothing.
        read_stage.read_found(
            self.data, self.job.job_dir, self.doorway, model,
            by_operator=lane_hook.by_operator(self.firm.data), log=self.log,
            price=read_stage.pricer(self.pricing, model, self.budget, self.limits),
        )  # fmt: skip
        if amended.active(self.data):
            # Amended responses: the job is the amended lane's from here (its proof
            # key), and the other side's letters are read before the plan.
            amended.mark_envelope(self.job.job_dir)
            amended.challenge_stage(self.data, self.job.job_dir, amended.asker(self))

    def _transcribe_scans(self, ids: list[str]) -> bool:
        """The finder's scanned discovery papers, transcribed before it reads them:
        the transcription stage's own pages, checkpointed, so that stage pays
        nothing for them again. False (nothing read: each stays a scan, held)
        when none has pages to read or they pass ``served_find.SCAN_PAGES``."""
        from ..demand import transcribe
        from ..matter import store as page_store_mod
        from .run import CONCURRENCY

        pages = served_find.scan_pages(self.data, ids)
        if not pages or pages > served_find.SCAN_PAGES:
            return False
        self.log(f"  find: transcribing {pages} page(s) of {len(ids)} scanned discovery paper(s) before the read")
        transcribe.run(
            self.data, self.doorway, self.firm.model("transcription"), self.log, CONCURRENCY,
            matter_id=self.job.matter_id, lane="drafting", record_to=self.job.job_dir / page_store_mod.RECORD,
            only=frozenset(ids),
        )  # fmt: skip
        return True

    def _freeze_plan(self, plan: list[dict[str, Any]]) -> None:
        self._put("units", plan)

    def _plan(self) -> list[dict[str, Any]]:
        """A fresh unit plan (``finish.units`` freezes it). With no default
        sets authored, a propounded set plans exactly as it always did."""
        if self.cls == "discovery_response":
            served = frozen(self.data, self.job.job_dir, lane_hook.by_operator(self.firm.data))
            if amended.active(self.data):
                ch = challenge.load(self.data)
                if ch is None:
                    raise challenge.Unread("the letters were not read before the plan")
                return amended.plan_units(served, ch)
            return plan_units(served)
        if self.cls != "discovery_set":
            return parties.plan_units([], [])
        req = self.job.request_text
        found, keyed = sets.variants(req), False
        defaults = sets.default_variants(self.firm.data) or []
        if defaults and (sets.wants_defaults(req) or not (found or sets.names_any_set(req))):
            found = [*found, *(u for u in defaults if u.key not in {f.key for f in found})]
            keyed = True
        elif not found and set_package.wants_package(req):
            # "Sets of discovery" with no kind named: the earlier request's kinds
            # ("also"), else the standard package; never a question (set_package.py).
            found, basis = set_package.plan(req, self.job)
            self._put(set_package.BASIS_KEY, basis)
            keyed = True
        return parties.plan_units(found, self._served_on() if found else [], keyed=keyed)

    def served_outcomes(self) -> list[dict[str, Any]] | None:
        """Every served set as filed or being prepared by us; None without a served plan."""
        plan = self._state().get("units") or []
        if not has_plan(plan):
            return None
        names = {u.key: self._names(u)["draft"] for u in self.units()}
        rows = outcomes(frozen(self.data, self.job.job_dir, lane_hook.by_operator(self.firm.data)), plan, names)
        return amended.relabel(unit_holds.mark(rows, plan, self.data), self.data)  # a held set is SMD's

    def served_review(self) -> dict[str, dict[str, Any]] | None:
        """What the review's response checks count against; None without a served plan."""
        plan = self._state().get("units") or []
        if not has_plan(plan):
            return None
        return review_map(frozen(self.data, self.job.job_dir, lane_hook.by_operator(self.firm.data)), plan)
