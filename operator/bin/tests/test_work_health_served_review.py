"""Work health for a held paper the attorney was told we are reviewing (2026-11-30).

A response job holds a paper that may not be a set served on our client (our
own response, another case's paper, a scan): the firm is told only "We are
reviewing "<paper>" before any response." The served-set row carries
``review`` (the paper) and ``reason`` (why, for SMD). Work health must say
that truly (review it, send the outcome, record ``--reviewed``), never "draft
it, file it"; a reviewed row leaves the list; and two rows under one label are
two items, never one. Values invented.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from bin.lib import work_health_proof as proof

NOW = datetime(2026, 11, 30, 10, 0, tzinfo=timezone.utc)
JOB = "01M73RVKPTYZP2A1CF3R5P0ERW"
REASON = "This paper carries another case's number (99-0042; this matter's is 30-0001) and names no party of record."
SROG = "Responses to Special Interrogatories, Set One"


def _job(rows: list[dict]) -> dict:
    return {"id": JOB, "state": "delivered", "matter_number": "100001", "updated_at": "2026-11-30T09:00:00Z",
            "message_ref": "", "delivery_json": json.dumps({"served_sets": rows})}  # fmt: skip


def _review_row(label: str = f'{SROG} ("x.pdf")', status: str = "being prepared by us", **more) -> dict:
    return {"set": label, "drafted_by": "smd", "status": status, "document": None, "review": '"x.pdf"',
            "reason": REASON, **more}  # fmt: skip


def _items(rows: list[dict]):
    return proof.served_owed_items("example-seat", [_job(rows)], [], NOW)


def test_a_review_row_says_review_it_with_its_reason_never_draft_it():
    (it,) = _items([_review_row()])
    assert '"x.pdf"' in it.what and REASON in it.what and "reviewing it before any response" in it.what
    assert "--reviewed" in it.todo and "Draft it" not in it.todo and "file it on the matter" not in it.todo


def test_a_reviewed_row_is_owed_nothing():
    assert _items([_review_row(status="reviewed", outcome="No response is owed.", told=True)]) == []


def test_two_rows_under_one_label_are_two_items_with_their_own_keys():
    real = {"set": SROG, "drafted_by": "smd", "status": "being prepared by us", "document": None}
    foreign = _review_row(label=SROG)  # a hand row with no paper name: the same label as the real set
    got = _items([real, foreign])
    assert len(got) == 2 and len({i.key for i in got}) == 2
    assert "Draft it" in got[0].todo and "--reviewed" in got[1].todo


def test_a_unique_label_keeps_its_key_as_before():
    (it,) = _items([{"set": SROG, "drafted_by": "smd", "status": "being prepared by us", "document": None}])
    assert it.key == f"example-seat|job_hand_step|proof:{JOB}:{proof.OWED}:{SROG}"
