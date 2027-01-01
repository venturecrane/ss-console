"""``miss-collect.py --history --attribute`` (2026-12-02): which collector
change moved a hand cause. The second history run separated 10 causes where
the first separated 13; a sub-code only splits, so the loss is in a change
that merges, and this names it per request. Every value is invented."""

from __future__ import annotations

import json

import pytest

from bin.lib import miss_attribute as ma
from bin.lib import miss_derive as md
from bin.lib import miss_history as mh
from bin.lib import miss_signature as ms
from bin.lib import miss_subs as mx

J = [f"01KTJ0BX00000000000000000{n}" for n in range(1, 8)]


@pytest.fixture(scope="module")
def reg() -> ms.Registry:
    return ms.load()


def _row(action: str, minute: int, **meta) -> dict:
    return {"id": f"{action}-{minute}", "ts": f"2026-12-02T15:{minute:02d}:00.000Z", "action_type": action,
            "metadata": json.dumps(meta)}  # fmt: skip


def _task(n: int, reason: str, work_kind: str = "MEDCHRON") -> list[dict]:
    return [_row(f"{work_kind}_JOB_SUBMITTED", n, task_id=J[n]),
            _row(f"{work_kind}_JOB_FAILED", n + 10, task_id=J[n], reason=reason)]  # fmt: skip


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
    rows = _task(1, "refused: list_matter: one thing") + _task(2, "list_matter: another thing")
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
    rows = _task(1, "the runner stopped", "DRAFTING") + _task(2, "a page was missing", "DRAFTING")
    reqs = [mh.Request("r1", [J[1]], hand={"c03"}), mh.Request("r2", [J[2]], hand={"c04"})]
    out = _lines(reg, rows, reqs)
    assert "ATTRIBUTE now separated=0 vs_now=+0" in out
    assert "ATTRIBUTE now_but_articles_kept separated=2 vs_now=+2" in out


def test_a_census_stop_dropped_for_a_ledger_code_is_named(reg):
    rows = _task(1, "list_matter: x") + _task(2, "list_matter: y")
    reqs = [mh.Request("r1", [J[1]], "k", "intake/list_matter", hand={"c01"}), mh.Request("r2", [J[2]], hand={"c02"})]
    out = _lines(reg, rows, reqs)
    assert "ATTRIBUTE now separated=0 vs_now=+0" in out
    assert "ATTRIBUTE now_but_census_stop_always separated=1 vs_now=+1" in out
    # what the census stop knew that the ledger miss did not: here the stage and the hardcoded kind
    assert [ln for ln in out if ln.startswith("CENSUSSTOP ")] == [
        "CENSUSSTOP c01 row=r1 census=drafting--medchron--stop--intake--list_matter--x "
        "ledger=medchron--medchron--stop--x--list_matter--x differs=stage,work_kind"
    ]


# -- the three SPLIT signatures of MISS-PROOF-3 take subs from what the seat recorded ------------


def test_unexpected_takes_its_sub_from_the_exception_class(reg):
    from bin.lib import miss_subs as mx

    got = {r: mx.derive(reg, "unexpected", r) for r in (
        "unexpected: PermissionError at set-1:compose: x", "unexpected: TimeoutError at find: x",
        "unexpected: FileNotFoundError at render: x", "unexpected: KeyError at digest: x",
        "unexpected: ZeroDivisionError at x: y", "unexpected: RuntimeError at x: y")}  # fmt: skip
    assert list(got.values()) == ["permission_error", "timeout", "os_error", "key_error", "other", "runtime_error"]


def test_stopped_by_smd_reads_smds_words_after_the_ledgers_structure(reg):
    rows = [_row("DRAFTING_TASK_SUBMITTED", 1, task_id=J[1], request_ref="<a@x>", document_class="k"),
            _row("DRAFTING_TASK_FAILED", 2, task_id=J[1], reason="stopped_by_smd: by captain: hand-drafted it"),
            _row("DRAFTING_TASK_SUBMITTED", 3, task_id=J[2], request_ref="<b@x>", document_class="k"),
            _row("DRAFTING_TASK_SUBMITTED", 4, task_id=J[3], request_ref="<b@x>", document_class="k"),
            _row("DRAFTING_TASK_FAILED", 5, task_id=J[2], reason="stopped_by_smd: by captain: wrong matter"),
            _row("DRAFTING_TASK_FAILED", 6, task_id=J[3], reason="stopped_by_smd: by captain: hand-drafted it")]  # fmt: skip
    subs_ = {m.task: m.sub for m in md.Deriver(reg).feed(rows).misses()}
    assert subs_ == {J[1]: "hand_finish", J[2]: "wrong_input", J[3]: "duplicate"}  # structure wins on J3


def test_a_retry_after_the_earlier_task_ended_is_not_a_duplicate(reg):
    # review r30 M2: J1 failed before J2 was submitted for the same request, so J2 is a retry.
    rows = [_row("DRAFTING_TASK_SUBMITTED", 1, task_id=J[1], request_ref="<a@x>", document_class="k"),
            _row("DRAFTING_TASK_FAILED", 2, task_id=J[1], reason="audit_unsettled: x"),
            _row("DRAFTING_TASK_SUBMITTED", 3, task_id=J[2], request_ref="<a@x>", document_class="k"),
            _row("DRAFTING_TASK_FAILED", 4, task_id=J[2], reason="stopped_by_smd: by sd: stopped so we could hand-draft it")]  # fmt: skip
    assert [m.sub for m in md.Deriver(reg).feed(rows).misses() if m.code == "stopped_by_smd"] == ["hand_finish"]


def test_a_work_kind_hold_is_read_from_the_brokers_audit_row_with_its_kind_of_task(reg):
    # DRAFTING_TASK_KIND_HELD: the broker's row for the kind gate's same-state note,
    # on the ledger the hourly collector reads (review r30 H2; no task table is read).
    rows = [_row("DRAFTING_TASK_SUBMITTED", 1, task_id=J[1], document_class="discovery_response", mode="revise"),
            _row("DRAFTING_TASK_KIND_HELD", 2, task_id=J[1], state="submitted", document_class="discovery_response",
                 reason="lane_unproven: document-drafter.revise_discovery_response"),
            _row("DRAFTING_TASK_SUBMITTED", 3, task_id=J[2], document_class="discovery_set",
                 reason="lane_unproven: document-drafter.discovery_set")]  # fmt: skip
    (m,) = md.Deriver(reg).feed(rows).misses()  # a reason on any other row is not a hold
    assert (m.task, m.kind, m.event, m.stage, m.code, m.sub) == (
        J[1], "discovery_response.revise", "held", "work_kind_gate", "lane_unproven", "revise")  # fmt: skip
    for key, sub in (("document-drafter.discovery_set", "fresh"), ("document-drafter.amended_discovery_response",
                     "amended"), ("unknown-lane.x", "unknown"), ("document-drafter.library_setup", "library_setup")):  # fmt: skip
        assert mx.derive(reg, "lane_unproven", f"lane_unproven: {key}") == sub


def test_a_hand_finish_never_counts_toward_separation_and_the_key_never_decides_what_is_kept(reg):
    # review r30 H1: a helped miss copies its stop, so it says how a request ended, never why. It is
    # printed but never counted, on every run, and no signature is kept or dropped by a request's causes.
    rows = (_task(1, "list_matter: x") + _task(2, "list_matter: y") + _task(3, "vision: z")
            + [_row("MEDCHRON_TASK_DELIVERED", 30, task_id=J[1], run={"event": "hand_delivery", "by": "smd", "code": "list_matter"})])  # fmt: skip
    misses = md.Deriver(reg).feed(rows).misses()
    for r2_hand in ({"c01"}, {"c02"}):
        reqs = [mh.Request("r1", [J[1]], hand={"c01"}), mh.Request("r2", [J[2], J[3]], hand=r2_hand, hand_done=True)]
        sigs = mh.signatures(reqs, misses)
        assert any(m.event == "helped" for m in sigs["r2"].values())  # kept whatever r2's causes are
    reqs = [mh.Request("r1", [J[1]], hand={"c01"}), mh.Request("r2", [J[2], J[3]], hand={"c02"}, hand_done=True)]
    got = {v.cause: (v.verdict, v.own) for v in mh.judge(reqs, mh.signatures(reqs, misses))[0]}
    assert got["c01"] == ("SHARED", 0)  # its only other signature is r2's stop too; the helped one is not a cause
    assert got["c02"] == ("SEPARATED", 1)  # by its second task's stop
    out = _lines(reg, rows, reqs)
    assert "ATTRIBUTE now separated=1 vs_now=+0" in out
    assert "ATTRIBUTE proof_1_collector separated=1 vs_now=+0" in out


def test_a_request_with_only_a_helped_miss_is_unseen(reg):
    rows = [_row("MEDCHRON_TASK_SUBMITTED", 1, task_id=J[1]),
            _row("MEDCHRON_TASK_DELIVERED", 2, task_id=J[1], run={"event": "hand_delivery", "by": "smd"})]  # fmt: skip
    reqs = [mh.Request("r1", [J[1]], hand={"c01"})]
    (v,) = [x for x in mh.judge(reqs, mh.signatures(reqs, md.Deriver(reg).feed(rows).misses()))[0] if x.cause == "c01"]
    assert v.verdict == "UNSEEN"


def test_the_live_bar_drops_every_input_the_seat_never_has(reg):
    # review r30 H3: a census stop, a census hand finish and a classifier sub are diagnostic only.
    rows = _task(1, "audit_unrepaired: x") + _task(2, "audit_unrepaired: y")
    misses = md.Deriver(reg).feed(rows).misses()
    reqs = [mh.Request("r1", [J[1]], hand={"c01"}), mh.Request("r2", [J[2]], hand={"c02"}),
            mh.Request("r3", [], "k", "intake/no_task_created", hand={"c03"}, hand_done=True)]  # fmt: skip
    for m in misses:  # what a classifier pick would do to the shared stop
        m.sub = "guard_any" if m.task == J[1] else ""
    full, _ = mh.report(reqs, misses, reg)
    assert "BAR diagnostic causes separated 3/23" in " ".join(full)
    line, ok = mh.live_bar(reqs, md.Deriver(reg).feed(rows).misses())
    assert line == "BAR live-equivalent causes separated 0/23 DESIGN COMES BACK" and not ok


def test_a_sub_code_alone_never_loses_a_request(reg):
    rows = _task(1, "update_held: two files carry the newest date") + _task(2, "update_held: x")
    reqs = [mh.Request("r1", [J[1]], hand={"c05"}), mh.Request("r2", [J[2]], hand={"c06"})]
    out = _lines(reg, rows, reqs)
    assert "ATTRIBUTE now separated=2 vs_now=+0" in out and not [ln for ln in out if ln.startswith("LOST ")]


def test_nothing_moved_prints_no_lost_line(reg):
    rows = _task(1, "vision: x") + _task(2, "merge: y")
    reqs = [mh.Request("r1", [J[1]], hand={"c01"}), mh.Request("r2", [J[2]], hand={"c02"})]
    out = _lines(reg, rows, reqs)
    assert not [ln for ln in out if ln.startswith(("LOST ", "MOVED "))]
    assert all(ln.endswith("separated=2 vs_now=+0") for ln in out if ln.startswith("ATTRIBUTE "))


def test_a_plain_sentence_reason_reads_new(reg):
    # review r30 M3: a reason with no leading code is uncoded, and uncoded is never a known cause.
    rows = _task(1, "the runner stopped before the draft was written", "DRAFTING")
    (m,) = md.Deriver(reg).feed(rows).misses()
    assert m.code == "uncoded" and not reg.known(m.work_kind, m.code, m.sub)
    assert reg.known("drafting", "audit_unrepaired") and not reg.known("medchron", "uncoded", "render")
    reqs = [mh.Request("r1", [J[1]], hand={"c01"})]
    lines, _ = mh.report(reqs, [m], reg)
    assert "NEW causes=1 requests=1" in lines
