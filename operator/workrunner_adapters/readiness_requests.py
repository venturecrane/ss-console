"""``--requests <hash,...>``: the jobs of the requests an SMD request card names, for an exact replay (readiness_sweep).

A request card's key (D1 ``operator_request_cards.card_key``, migrations/0122) is
``<sha256 hex of the seat's message id>:<kind>``, made by the seat from the request email's vendor message id
(hermes-smd-overlay shared/request_cards.py ``card_key``). The seat's request index (``REQUESTS_DB``, table
``requests``) keeps each request's vendor message id beside its internet message id, which is what every lane's
ledger row names as the request it serves (``request_ref``). So, on the seat, read only (seat_kept
``request_jobs``): each indexed request whose vendor id hashes to a given hash, then every ledger row whose
request_ref is that request's internet message id (or its vendor id). Here: each hash's latest delivered job, any
attempt, is the one replayed. A hash the index holds no request for, or whose request no ledger row serves, or
none of whose jobs was delivered, is named in ``requests_not_found`` with why, and the sweep never passes with
one. Hashes only on the command line; the seat answers ids and codes only.
"""

from __future__ import annotations

import re
from typing import Any

#: A request card's hash: the first 64 hex characters of its key.
HASH = re.compile(r"^[0-9a-f]{64}$")


def jobs_for_requests(seat: Any, hashes: list[str]) -> tuple[list[str], list[dict[str, str]]]:
    """(each hash's latest delivered job id, in the order given; each hash not mapped, with why)."""
    from workrunner_adapters.readiness_finder import ledger_specs

    specs = [[t, i] for t, i, _c, _s, _of in ledger_specs()]
    got = seat("request_jobs", {"hashes": list(hashes), "specs": specs})
    if not got.get("ok"):
        why = f"unreadable:{str(got.get('error') or '')[:40]}"
        return [], [{"request": h, "why": why} for h in hashes]
    found: dict[str, Any] = got.get("requests") or {}
    jobs: list[str] = []
    missing: list[dict[str, str]] = []
    for h in hashes:
        mine = found.get(h)
        if mine is None:
            missing.append({"request": h, "why": "not_in_request_index"})
            continue
        rows = list(mine.get("jobs") or [])
        if not rows:
            missing.append({"request": h, "why": "no_job_serves_it"})
            continue
        delivered = [r for r in rows if r.get("state") == "delivered"]
        if not delivered:
            missing.append({"request": h, "why": "no_delivered_job"})
            continue
        latest = max(delivered, key=lambda r: (str(r.get("created_at") or ""), int(r.get("order") or 0)))
        if latest["job"] not in jobs:
            jobs.append(str(latest["job"]))
    return jobs, missing


__all__ = ["HASH", "jobs_for_requests"]
