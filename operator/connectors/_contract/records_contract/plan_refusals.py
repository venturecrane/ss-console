"""THE ONE registry of why a seat's plan read refuses (``plan_refused:<code>``), shared by both ends.

The seat raises only these (runners/jobs/jobs/workspace_plan.py ``PlanRefused`` rejects any other), and the
firm's workspace reads only these (workrunner_adapters/seat_take.py ``refusal_code`` reads any other as
``UNLABELLED``). A closed set at both ends: a code is never built from data, so no request's or matter's words
can ride on one. A lane's new refusal adds its code here, in the same change as its raise site.

WHY (2026-12-14): every lane read's own refusal ended ``refused`` alike, so a replayed records request that
ended ``plan_refused:refused`` could not be told a correct refusal from our fault.
"""

from __future__ import annotations

#: The shared gate's refusals, every lane's alike (workspace_plan ``gate``/``run``).
SHARED = frozenset({"bad_by", "no_lane", "no_job", "not_waiting", "no_envelope"})
#: The records read's own (jobs/records/seat_view.py, jobs/records/matter.py ``Unclear``).
RECORDS = frozenset(
    {
        "records_inputs_unusable",
        "listing_incomplete",
        "folder_not_listed",
        "matter_number_ambiguous",
        "thread_many_matters",
    }
)
#: The negotiation read's own (jobs/negotiation/enter_plan.py ``firm_of``, view.py ``job_view``).
NEGOTIATION = frozenset({"no_firm_domain", "seed_unusable"})
#: The demand read's own (jobs/demand/workspace_job.py ``inputs``).
DEMAND = frozenset({"demand_inputs_unusable"})
#: An error no read raises on purpose, by its kind (workspace_plan ``code_of``).
ERRORS = frozenset({"error_broker", "error_os", "error_value"})
#: A refusal with no code from this registry: a bare ``Refused`` on the seat, or a code the workspace does not
#: know. Ours to label, never a lane's "no".
UNLABELLED = "unlabelled"

CODES = SHARED | RECORDS | NEGOTIATION | DEMAND | ERRORS | {UNLABELLED}


def known(code: object) -> str:
    """``code`` if it is in the registry, else ``UNLABELLED``: nothing outside the registry passes through."""
    return code if isinstance(code, str) and code in CODES else UNLABELLED


__all__ = ["CODES", "DEMAND", "ERRORS", "NEGOTIATION", "RECORDS", "SHARED", "UNLABELLED", "known"]
