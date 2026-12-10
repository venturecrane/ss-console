"""The seat tells the firm's workspace what a records request works from: read only, one JSON line.

    python -m jobs.records.plan_by_workspace <job_id> --by workrunner

For a request waiting, or taken by the work runner (``jobs.workspace_plan``). It writes nothing: no ledger
row, no daemon state, no file. Printed (``seat_view.to_json``):

* ``request``: the request's own words (its subject and the new text of its body), which every item the
  workspace splits out must be a run of;
* ``matter``: the one Open or Pending matter those words name, read by code (``matter.from_email``), with
  its number and its client by name; or ``whole`` with the answer to the whole request (``no_matter``,
  ``one_matter``, ``not_open``) and nothing else to read;
* ``index``: the matter's files (id, name, folder path, type, size), the listing the reads name files from;
* ``internal_words``, ``internal_folders``: the firm's own marks for internal papers, beside the shared
  default every firm keeps;
* the caps (``per_job_cap_usd``, ``monthly_budget_usd``, ``month_cents_used``).

EXIT: 0 and the plan; 2 refused; 3 a read of the seat failed for now (the same command again goes on).
"""

from __future__ import annotations

import sys
from typing import Any

from .. import workspace_plan
from . import firm as firm_mod, seat_view
from .workspace_job import BINDING, build


def open_seat(lane: Any) -> Any:
    """The seat's Smokeball client (``seat_view.open_seat``); a test points this at a made-up firm."""
    return seat_view.open_seat(lane)


def read(lane: Any, job_id: str, env: dict[str, Any]) -> dict[str, Any]:
    """A request's plan (``workspace_plan.Reader``)."""
    v = seat_view.read(lane, env, open_seat(lane))
    try:
        firm = firm_mod.load(getattr(lane, "inputs_dir", None))
        caps = {"per_job_cap_usd": firm.per_job_cap_usd, "monthly_budget_usd": firm.monthly_budget_usd}
    except firm_mod.RecordsConfigError:
        caps = {"per_job_cap_usd": None, "monthly_budget_usd": None}
    return {**seat_view.to_json(v), **caps, "month_cents_used": lane.broker.month_cents(job_id)}


READER = workspace_plan.Reader(binding=BINDING, read=read)


def main(argv: list[str] | None = None) -> int:
    prog, about = "jobs.records.plan_by_workspace", (__doc__ or "").split("\n\n")[0]
    return workspace_plan.main(argv, READER, build, prog, about)


__all__ = ["READER", "main", "open_seat", "read"]


if __name__ == "__main__":
    sys.exit(main())
