"""The three routine-11 limits, and the one grammar their holds speak.

Three settings, checked at two moments:

* The seat's cycle page allowance is read ONCE, before the first paid stage,
  from the pages the extract stage actually found. Nothing is spent to learn
  it, so a matter that does not fit costs nothing to refuse.
* ``monthly_budget_usd`` and ``per_job_cap_usd`` are re-checked before every
  paid call in LIVE mode, through the doorway's ``before_request`` hook, and
  before every BATCH submission with the batch's projected cost, through
  ``before_batch``. So an overshoot is bounded to one call or one batch.
  Between-stage checking was the old shape and it let a task run far past its
  cap inside one long stage. Batch mode needs the other hook because a batch is
  one commitment: nothing checks between its items and the whole thing is
  billed, so the only place a limit can bind is before the submission.

The grammar (2026-09-09, ADR 0087 amendment): every hold reason starts with the
NAME OF THE SETTING that held it and carries no dollar figure -- not the cap's,
not the budget's, not the projection's. Two reasons:

1. The seat's content gates refuse an agent-drafted dollar amount on sight, so
   a reason carrying one cannot be relayed to the requester (proven live
   2026-08-31: a held-task report was refused four times and never landed).
2. ss-console is a PUBLIC repo and these strings are fixtures in it.

Page counts are fine: they are the metered unit and the firm authored the
allowance. The figures themselves live where a person can read them: the run's
state file, ``log-<stage>.txt``, and the task's console row.

KEPT AND LIFTED (Captain, 2026-12-08: "we are lifting all of the limits for
now. track them so we can price/charge for them"). Every task keeps its limits as
they stood, and the pages its page check counted, in the file the daemon names
in ``TASKS_LIMITS_FILE`` (:func:`keep`); the daemon puts them on the task's row
(``task_measures``), where the seat's read derives what a task went past. A task
queued under the seat's ``limits.mode: proceed`` also runs with ``TASKS_LIMITS``
set to ``proceed``: its limits are ``lifted`` and none of the three raises.
Without that variable every limit binds exactly as before.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

ALLOWANCE_SETTING = "chronology_package_page_allowance_per_month"
BUDGET_SETTING = "monthly_budget_usd"
CAP_SETTING = "per_job_cap_usd"
#: The child's variable that lifts the limits, and its one value.
LIFT_ENV = "TASKS_LIMITS"
LIFT = "proceed"
#: The child's variable naming the file its limits are kept in.
FILE_ENV = "TASKS_LIMITS_FILE"


def env_lifted() -> bool:
    """True only when the daemon started this child under the seat's ``limits.mode: proceed``."""
    return os.environ.get(LIFT_ENV) == LIFT


class LimitHold(Exception):
    """One limit held the run. ``setting`` is the key a person changes to lift
    it; ``reason`` is the whole sentence, which already begins with it."""

    def __init__(
        self,
        setting: str,
        reason: str,
        allowance: dict[str, int] | None = None,
        cost: dict[str, int] | None = None,
    ) -> None:
        self.setting = setting
        self.reason = reason
        # An allowance hold's figures (pages, remaining, over) for SMD's alert
        # and the approve command's default. Never part of ``reason``.
        self.allowance = allowance
        # A dollar hold's figures in integer cents (projected, spent, month,
        # limit), so ``tasks.medchron.allowance resume-limit`` can tell whether a
        # raised limit now fits. Never part of ``reason``.
        self.cost = cost
        super().__init__(reason)


def _cents(usd: float) -> int:
    return int(round(usd * 100))


@dataclass(frozen=True)
class Limits:
    """One task's copy of the firm's controls plus the month's state as the
    broker read it. A laptop run leaves the month fields None and is metered by
    the threshold and the cap alone; a seat run without them is a refusal (the
    driver's fail-closed check), because unmetered is not a state a client seat
    is allowed to be in."""

    cap_usd: float
    monthly_budget_usd: float
    usd_per_scanned_page: float
    usd_per_audit_claim: float
    month_cents_used: int | None = None
    allowance_remaining_pages: int | None = None
    allowance_month: str | None = None
    allowance_cycle_label: str | None = None
    #: What a cap hold calls the cap. A task SMD capped below the firm's
    #: ``per_job_cap_usd`` says so; the setting name still leads the reason, so
    #: every reader that keys on it (hold_class, work-health) reads it unchanged.
    cap_label: str = "the task's cost cap"
    #: Under the seat's ``limits.mode: proceed``: no check raises (module docstring).
    lifted: bool = False

    def stood(self) -> dict[str, Any]:
        """The limits as they stood for this task, in cents and pages (``task_measures``)."""
        out: dict[str, Any] = {
            "cap_cents": _cents(self.cap_usd),
            "budget_cents": _cents(self.monthly_budget_usd),
            "month_cents_used": int(self.month_cents_used or 0),
        }
        if self.allowance_remaining_pages is not None:
            out["pages_left"] = int(self.allowance_remaining_pages)
        return out

    def with_cap(self, cap_usd: float) -> Limits:
        """These limits with another per-task cap (a task that builds exhibits,
        ``drafting/exhibit_stage.use_cap``); every other figure unchanged."""
        return replace(self, cap_usd=cap_usd)

    @property
    def month_spent_usd(self) -> float:
        return (self.month_cents_used or 0) / 100.0

    @property
    def month_label(self) -> str:
        """What the hold sentence calls the period. The cycle label is PROSE
        ("the cycle ending Oct 14"); the unanchored case keeps `YYYY-MM`. The
        agent relays this sentence verbatim, so a machine range here would read
        "remain in 2026-09-15..2026-10-15's allowance"."""
        return self.allowance_cycle_label or self.allowance_month or "this period"

    # ---- once, before the first paid stage ---------------------------------
    def check_before_first_paid(
        self,
        *,
        pages: int,
        projected_usd: float,
        spent_usd: float,
        stage: str,
        approved_pages: int = 0,
    ) -> None:
        """Allowance, then the two cost limits. The page check costs nothing and
        answers the bigger question (does this matter fit what the firm bought),
        so it goes first.

        There is deliberately NO per-matter page gate here (removed 2026-09-10,
        Captain). The firm buys a CYCLE allowance; how it spends it is its own
        business, so one matter that consumes the whole cycle is a legitimate
        use of it and not a refusal. A per-matter page line was the per-task cost
        cap wearing client-facing clothes: both were sized off the same measured
        rate, so it refused matters the cycle allowance could plainly afford --
        one matter measured 3,098+ pages against a 3,000-page line while the
        firm's full 15,000-page allowance sat unused. Margin is not exposed by
        its removal: ``monthly_budget_usd`` binds in DOLLARS, independently, on
        every paid stage and every paid call, and dollars are what actually
        track cost (a scanned page measured ~4x a text page).

        Asked once per UNIT (2026-10-28); asked once per process, a two-client
        task's second unit was never checked at all. ``pages`` is the TASK's
        whole read (the matter's one extracted file, which every unit shares),
        and the task is debited it once (``daemon._report``), so each check is
        the task's total against what remained at submission: a shared file is
        never counted twice, and pages a later unit adds are counted with it.
        ``approved_pages`` is SMD's approved overage for this task
        (``tasks.medchron.allowance approve``): it widens the PAGE check alone, and
        the two cost limits below bind exactly as they always did."""
        if self.allowance_remaining_pages is not None:
            remaining = self.allowance_remaining_pages
            keep(self, pages=pages)
            if pages > remaining + approved_pages and not self.lifted:
                raise LimitHold(
                    ALLOWANCE_SETTING,
                    f"{ALLOWANCE_SETTING}: the matter's file is {pages:,} pages and {remaining:,} pages "
                    f"remain in {self.month_label}'s allowance; the package was not started",
                    allowance={"pages": pages, "remaining": remaining, "over": pages - remaining - approved_pages},
                )
        self.check_before_paid(projected_usd=projected_usd, spent_usd=spent_usd, stage=stage)

    # ---- before every paid stage -------------------------------------------
    def check_before_paid(self, *, projected_usd: float, spent_usd: float, stage: str, batch: bool = False) -> None:
        """The month's budget and the task's cap against what this stage -- or,
        with `batch`, this one batch submission -- is projected to add. A
        projection of zero still catches a run that has already reached either
        line."""
        if self.lifted:
            return
        what = "this batch's projected cost" if batch else "this run's projected cost"
        tail = "the batch was not submitted" if batch else "the package was not started"
        # "at" reads right for one batch inside a stage; "before" for the stage.
        when = "at" if batch else "before"
        month = self.month_spent_usd + spent_usd
        cost = self._cost(projected_usd, spent_usd)
        if month >= self.monthly_budget_usd or month + projected_usd > self.monthly_budget_usd:
            raise LimitHold(
                BUDGET_SETTING,
                f"{BUDGET_SETTING}: {what} added to the month's spend to date would exceed the "
                f"monthly cost budget; {tail} {when} {stage}",
                cost=cost,
            )
        if spent_usd >= self.cap_usd or spent_usd + projected_usd > self.cap_usd:
            raise LimitHold(
                CAP_SETTING,
                f"{CAP_SETTING}: {what} would exceed {self.cap_label} {when} {stage}; {tail}",
                cost=cost,
            )

    def _cost(self, projected_usd: float, spent_usd: float) -> dict[str, int]:
        """A dollar hold's figures, in cents: what the next step was projected to
        add, what the task had spent, and the two limits as they stood."""
        return {
            "projected_cents": _cents(projected_usd),
            "spent_cents": _cents(spent_usd),
            "budget_cents": _cents(self.monthly_budget_usd),
            "cap_cents": _cents(self.cap_usd),
        }

    # ---- before every paid call ---------------------------------------------
    def check_each_call(self, spent_usd: float, stage: str) -> None:
        """The doorway hook. No projection here: the question is only whether
        the money already spent reached a line, so the next call does not."""
        if self.lifted:
            return
        if self.month_spent_usd + spent_usd >= self.monthly_budget_usd:
            raise LimitHold(
                BUDGET_SETTING,
                f"{BUDGET_SETTING}: the month's spend reached the monthly cost budget during {stage}; the run stopped",
                cost=self._cost(0.0, spent_usd),
            )
        if spent_usd >= self.cap_usd:
            raise LimitHold(
                CAP_SETTING,
                f"{CAP_SETTING}: the run's spend reached {self.cap_label} during {stage}; the run stopped",
                cost=self._cost(0.0, spent_usd),
            )


def check_count(limits: Limits, remaining: int | None, setting: str, what: str) -> None:
    """A kind's per-cycle document count (drafting, demand), read once before the first paid stage: none
    left (``remaining``, this task excluded) holds the task before anything is spent; None is no count.

    Under the seat's ``limits.mode: proceed`` it never holds (a task past the count ran on 2026-12-09 only
    after this check stopped one at 12:14 PM MST). The count as it stood is already on the task's row: the
    broker's ledger wrote it in the queue's own transaction (``workspace_broker/task_measures.write``), and
    the seat's read derives the crossing from it. Nothing here writes a second figure: a task queued inside
    the count and run after later ones finds none left, and recording that would bill it as well."""
    if remaining is None or remaining > 0 or limits.lifted:
        return
    raise LimitHold(setting, f"{setting}: {what}; nothing was spent")


def keep(limits: Limits, *, pages: int | None = None) -> None:
    """Write the task's limits as they stood (and the pages its page check
    counted, the largest seen) to ``TASKS_LIMITS_FILE``; nothing without it."""
    path = os.environ.get(FILE_ENV)
    if not path:
        return
    target = Path(path)
    try:
        kept = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        kept = {}
    kept.update(limits.stood())
    if pages is not None:
        kept["pages"] = max(int(kept.get("pages") or 0), int(pages))
    tmp = target.with_name(f".{target.name}.tmp")
    tmp.write_text(json.dumps(kept, sort_keys=True), encoding="utf-8")
    tmp.replace(target)
