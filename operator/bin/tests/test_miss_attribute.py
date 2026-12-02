"""``miss-collect.py --history --attribute`` (2026-12-02): which collector
change moved a hand cause. The second history run separated 10 causes where
the first separated 13; a sub-code only splits, so the loss is in a change
that merges, and this names it per request. Every value is invented."""

from __future__ import annotations

import json

import pytest

from bin.lib import miss_attribute as ma
from bin.lib import miss_history as mh
from bin.lib import miss_signature as ms

J = [f"01KTJ0BX00000000000000000{n}" for n in range(1, 8)]


@pytest.fixture(scope="module")
def reg() -> ms.Registry:
    return ms.load()


def _row(action: str, minute: int, **meta) -> dict:
    return {"id": f"{action}-{minute}", "ts": f"2026-12-02T15:{minute:02d}:00.000Z", "action_type": action,
            "metadata": json.dumps(meta)}  # fmt: skip


def _job(n: int, reason: str, lane: str = "MEDCHRON") -> list[dict]:
    return [_row(f"{lane}_JOB_SUBMITTED", n, job_id=J[n]),
            _row(f"{lane}_JOB_FAILED", n + 10, job_id=J[n], reason=reason)]  # fmt: skip


def _none(dv, misses):
    return []


def _lines(reg, rows, reqs):
    return ma.attribute(reg, rows, reqs, _none)


def test_a_cause_owning_several_of_its_own_signatures_is_separated():
    one = mh.Request("r1", [J[1]], hand={"c01"})
    two = mh.Request("r2", [J[2]], hand={"c01"})
    other = mh.Request("r3", [J[3]], hand={"c02"})
    sigs = {"r1": {"a": ms.Miss("drafting", "k", "stop", "s", "code_a")},
            "r2": {"b": ms.Miss("drafting", "k", "stop", "s", "code_b")},
            "r3": {"c": ms.Miss("drafting", "k", "stop", "s", "code_c")}}  # fmt: skip
    got = {v.cause: (v.verdict, v.own) for v in mh.judge([one, two, other], sigs)[0]}
    assert got["c01"] == ("SEPARATED", 2) and got["c02"] == ("SEPARATED", 1)


def test_the_prefix_strip_that_merged_two_causes_is_named(reg):
    rows = _job(1, "refused: list_matter: one thing") + _job(2, "list_matter: another thing")
    reqs = [mh.Request("r1", [J[1]], hand={"c01"}), mh.Request("r2", [J[2]], hand={"c02"})]
    out = _lines(reg, rows, reqs)
    assert "ATTRIBUTE before separated=2 vs_now=+2" in out and "ATTRIBUTE now separated=0 vs_now=+0" in out
    assert "ATTRIBUTE now_but_prefix_kept separated=2 vs_now=+2" in out
    assert "ATTRIBUTE now_but_articles_kept separated=0 vs_now=+0" in out  # the other changes did not do it
    lost = [ln for ln in out if ln.startswith("LOST ")]
    assert lost == [
        "LOST c01 row=r1 owned_before=medchron--medchron--stop--x--refused--x now=medchron--medchron--stop--x--list_matter--x[c02]",
        "LOST c02 row=r2 owned_before=medchron--medchron--stop--x--list_matter--x now=medchron--medchron--stop--x--list_matter--x[c01]",
    ]
    assert "MOVED c01 before=SEPARATED own=1/1 now=SHARED own=0/1" in out
    assert "ATTRIBUTE proposed_refused_event separated=2 vs_now=+2" in out  # the fix, measured, not adopted


def test_articles_read_uncoded_and_the_old_rule_kept_them_apart(reg):
    rows = _job(1, "the runner stopped", "DRAFTING") + _job(2, "a page was missing", "DRAFTING")
    reqs = [mh.Request("r1", [J[1]], hand={"c03"}), mh.Request("r2", [J[2]], hand={"c04"})]
    out = _lines(reg, rows, reqs)
    assert "ATTRIBUTE now separated=0 vs_now=+0" in out
    assert "ATTRIBUTE now_but_articles_kept separated=2 vs_now=+2" in out


def test_a_census_stop_dropped_for_a_ledger_code_is_named(reg):
    rows = _job(1, "list_matter: x") + _job(2, "list_matter: y")
    reqs = [mh.Request("r1", [J[1]], "k", "intake/list_matter", hand={"c01"}), mh.Request("r2", [J[2]], hand={"c02"})]
    out = _lines(reg, rows, reqs)
    assert "ATTRIBUTE now separated=0 vs_now=+0" in out
    assert "ATTRIBUTE now_but_census_stop_always separated=1 vs_now=+1" in out


def test_a_sub_code_alone_never_loses_a_request(reg):
    rows = _job(1, "update_held: two files carry the newest date") + _job(2, "update_held: x")
    reqs = [mh.Request("r1", [J[1]], hand={"c05"}), mh.Request("r2", [J[2]], hand={"c06"})]
    out = _lines(reg, rows, reqs)
    assert "ATTRIBUTE now separated=2 vs_now=+0" in out and not [ln for ln in out if ln.startswith("LOST ")]


def test_nothing_moved_prints_no_lost_line(reg):
    rows = _job(1, "vision: x") + _job(2, "merge: y")
    reqs = [mh.Request("r1", [J[1]], hand={"c01"}), mh.Request("r2", [J[2]], hand={"c02"})]
    out = _lines(reg, rows, reqs)
    assert not [ln for ln in out if ln.startswith(("LOST ", "MOVED "))]
    assert all(ln.endswith("separated=2 vs_now=+0") for ln in out if ln.startswith("ATTRIBUTE "))
