"""``records_job_list``: every open records job, for the seat's runtime read (2026-12-07).

The overlay's runtime read runs as the gateway, and ``records_job_status`` drops
``reason`` for every caller but root and lists only the twenty newest jobs, so the
read never saw a job's lane note or the workspace's take. This read-only verb, the
twin of ``medchron_job_list``, lists every job not yet delivered or failed with
its ids, times and state, and the reason ONLY when it is the code's own lane
bookkeeping (``lane_unproven: ...`` or ``workrunner...``): a reason SMD wrote,
such as a hold's, never leaves the broker this way. No requester, matter, request
text or review id. Each test fails if the line it defends is removed.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_records_verbs import AGENT_UID, call, root, seat, submit  # noqa: F401 - seat is the pytest fixture these tests take by name

from workspace_broker import verbs

NOTE = "lane_unproven: matter-records"
TAKEN = "workrunner: taken by the firm's workspace (matter-records)"
KEYS = {"job_id", "created_at", "updated_at", "state", "reason"}


def _jobs(broker, **who) -> dict[str, dict]:
    out = call(broker, "records_job_list", **who)
    assert out["ok"] is True
    return {j["job_id"]: j for j in out["jobs"]}


def _five(b) -> dict[str, str]:
    """A noted waiting job, a taken one, a held one, a delivered one and a failed one."""
    ids = {k: submit(b, message_ref=f"{k}-" + "x" * 40, request_text=f"Please send the {k} records.")["job_id"]
           for k in ("noted", "taken", "held", "delivered", "failed")}  # fmt: skip
    root(b, "records_job_record", job_id=ids["noted"], state="queued", reason=NOTE)
    root(b, "records_job_record", job_id=ids["taken"], state="running", reason=TAKEN)
    root(b, "records_job_record", job_id=ids["held"], state="running")
    root(b, "records_job_record", job_id=ids["held"], verdict="held", reason="scope_unresolved: which visit")
    root(b, "records_job_record", job_id=ids["delivered"], state="running")
    root(b, "records_job_record", job_id=ids["delivered"], state="delivered")
    root(b, "records_job_record", job_id=ids["failed"], state="running")
    root(b, "records_job_record", job_id=ids["failed"], state="failed", reason="fetch_failed: x")
    return ids


@pytest.mark.parametrize("who", [{}, {"pid": 1, "uid": AGENT_UID}, {"pid": 1, "uid": 0}])
def test_every_open_job_with_only_the_codes_own_reasons(seat, who) -> None:
    """FALSIFIER: pass every reason through and the hold's words SMD wrote leave the broker."""
    ids = _five(seat["broker"])
    got = _jobs(seat["broker"], **who)
    assert set(got) == {ids["noted"], ids["taken"], ids["held"]}  # terminal jobs are not listed
    assert all(set(j) == KEYS for j in got.values())  # no requester, matter, text or review id
    assert (got[ids["noted"]]["state"], got[ids["noted"]]["reason"]) == ("queued", NOTE)
    assert (got[ids["taken"]]["state"], got[ids["taken"]]["reason"]) == ("running", TAKEN)
    assert (got[ids["held"]]["state"], got[ids["held"]]["reason"]) == ("held", None)


def test_the_list_is_not_cut_at_twenty(seat) -> None:
    b = seat["broker"]
    ids = {
        submit(b, message_ref=f"m{n}-" + "x" * 40, request_text=f"Please send set {n}.")["job_id"] for n in range(25)
    }
    assert set(_jobs(b)) == ids


def test_the_verb_is_registered_for_the_gateway_the_agent_and_root() -> None:
    assert verbs.TABLE["records_job_list"].auth == verbs.TABLE["records_job_status"].auth
