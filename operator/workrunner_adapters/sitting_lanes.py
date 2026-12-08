"""Which lane's driver a seat job is: a document job (seat_job.py), a medical chronology (seat_chron_job.py)
or a records request (seat_records_job.py).

A job already sat once keeps its lane's envelope in its home and goes straight to that driver. Otherwise
the document queue is read first (``envelope``); a job not queued there is looked for in the
chronology lane's queue, then the records lane's, each read only when the one before has no such job.
Run from a command line, a lane this python cannot run (lane_python.py) ends ``stale_install:<lane>``
before anything is taken.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from workrunner.ports.worker import Worker
from workrunner_adapters.lane_python import stale
from workrunner_adapters.seat_calls import SeatCall


def run_lane(
    job_id: str, *, home: Path, seat: SeatCall, make_worker: Callable[[], Worker], cap_usd: float
) -> tuple[str | None, dict[str, Any]]:
    """(the ending, {}) when the job is a chronology's or a records request's; else (None, the document
    queue's answer for it) for seat_job to go on with."""
    from workrunner_adapters import seat_chron_job, seat_records_job

    if seat_chron_job.is_chronology(home):
        if stale("chron"):
            return "stale_install:chron", {}
        return seat_chron_job.run_chron(job_id, home=home, seat=seat, make_worker=make_worker), {}
    if seat_records_job.is_records(home):
        if stale("records"):
            return "stale_install:records", {}
        return seat_records_job.run_records(job_id, home=home, seat=seat, make_worker=make_worker, cap_usd=cap_usd), {}
    got = seat("envelope", {"job": job_id})
    if got.get("ok") and stale("drafting"):
        return "stale_install:drafting", {}  # nothing taken: this python cannot run the lane
    if got.get("ok") or got.get("error") != "not_queued":
        return None, got
    chron = seat("chron_envelope", {"job": job_id})
    if chron.get("ok"):
        if stale("chron"):
            return "stale_install:chron", {}  # nothing taken: this python cannot run the lane
        return seat_chron_job.run_chron(
            job_id, home=home, seat=seat, make_worker=make_worker, envelope=chron["job"]
        ), {}
    records = seat("records_envelope", {"job": job_id})
    if records.get("ok"):
        if stale("records"):
            return "stale_install:records", {}  # nothing taken: this python cannot run the lane
        return seat_records_job.run_records(
            job_id, home=home, seat=seat, make_worker=make_worker, cap_usd=cap_usd, envelope=records["job"]
        ), {}
    return None, got
