"""``--requests``: a request card's hash mapped to its jobs through the seat's own records, on invented files.

A card's key is sha256 of the request email's vendor message id (hermes-smd-overlay request_cards ``card_key``);
the seat's request index ties that id to the internet message id every ledger row names as its request
(``request_ref``). Each hash's latest delivered job is replayed; one the records do not tie to a delivered job is
named in ``requests_not_found`` and the sweep never passes with it.
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

import pytest

from workrunner_adapters import readiness_sweep
from workrunner_adapters.readiness_requests import jobs_for_requests
from workrunner_adapters.tests.test_readiness_revise_set import LocalSeat
from workrunner_adapters.tests.test_readiness_sweep import WorkspaceSeat


def _h(vendor: str) -> str:
    return hashlib.sha256(vendor.encode()).hexdigest()


def _seat(tmp: Path) -> LocalSeat:
    index = tmp / "requests.db"
    conn = sqlite3.connect(index)
    conn.execute("CREATE TABLE requests (vendor_message_id TEXT, internet_message_id TEXT, received_at REAL, "
                 "thread_ref TEXT, request_text TEXT)")  # fmt: skip
    for vendor, imid in (("AAMk-a", "<a@mail.example>"), ("AAMk-b", "<b@mail.example>"),
                         ("AAMk-d", "<d@mail.example>")):  # fmt: skip
        conn.execute("INSERT INTO requests VALUES (?, ?, 0, '', 'invented words')", (vendor, imid))
    conn.commit()
    conn.close()
    audit = tmp / "audit.db"
    conn = sqlite3.connect(audit)
    conn.execute("CREATE TABLE drafting_tasks (id TEXT, state TEXT, created_at TEXT, request_ref TEXT)")
    conn.execute("CREATE TABLE records_tasks (task_id TEXT, state TEXT, created_at TEXT, request_ref TEXT)")
    for row in (("01JAFAILED", "failed", "2026-12-01", "<a@mail.example>"),
                ("01JADELIV1", "delivered", "2026-12-02", "<a@mail.example>"),
                ("01JADELIV2", "delivered", "2026-12-03", "<a@mail.example>"),  # the latest delivered attempt
                ("01JDHELD", "held", "2026-12-04", "<d@mail.example>")):  # fmt: skip
        conn.execute("INSERT INTO drafting_tasks VALUES (?, ?, ?, ?)", row)
    conn.commit()
    conn.close()
    return LocalSeat(str(audit), index, tmp / "lane")


def test_each_hash_maps_to_its_latest_delivered_job_and_every_other_is_named(tmp_path: Path) -> None:
    hashes = [_h("AAMk-a"), _h("AAMk-b"), _h("AAMk-nobody"), _h("AAMk-d")]
    jobs, missing = jobs_for_requests(_seat(tmp_path), hashes)
    assert jobs == ["01JADELIV2"]
    assert missing == [
        {"request": _h("AAMk-b"), "why": "no_job_serves_it"},
        {"request": _h("AAMk-nobody"), "why": "not_in_request_index"},
        {"request": _h("AAMk-d"), "why": "no_delivered_job"},
    ]


def test_an_unmapped_request_never_passes_and_the_line_takes_hashes_only(tmp_path: Path) -> None:
    report = {"kinds": {"memo": {"verdict": "reached_filing"}}, "requests_not_found": [{"request": "x", "why": "y"}]}
    assert not readiness_sweep.passed(report)
    assert readiness_sweep.passed({"kinds": {"memo": {"verdict": "reached_filing"}}})
    with pytest.raises(SystemExit, match="request card hashes only"):
        readiness_sweep.main(["--firm", "fake-firm", "--out", str(tmp_path / "o"), "--requests", "please draft it"],
                             seat_of=lambda *_a: WorkspaceSeat())  # fmt: skip
