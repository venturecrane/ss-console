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
    # what the census stop knew that the ledger miss did not: here the stage and the hardcoded lane
    assert [ln for ln in out if ln.startswith("CENSUSSTOP ")] == [
        "CENSUSSTOP c01 row=r1 census=drafting--medchron--stop--intake--list_matter--x "
        "ledger=medchron--medchron--stop--x--list_matter--x differs=lane,stage"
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
    rows = [_row("DRAFTING_JOB_SUBMITTED", 1, job_id=J[1], request_ref="<a@x>", document_class="k"),
            _row("DRAFTING_JOB_FAILED", 2, job_id=J[1], reason="stopped_by_smd: by captain: hand-drafted it"),
            _row("DRAFTING_JOB_SUBMITTED", 3, job_id=J[2], request_ref="<b@x>", document_class="k"),
            _row("DRAFTING_JOB_FAILED", 4, job_id=J[2], reason="stopped_by_smd: by captain: wrong matter"),
            _row("DRAFTING_JOB_SUBMITTED", 5, job_id=J[3], request_ref="<b@x>", document_class="k"),
            _row("DRAFTING_JOB_FAILED", 6, job_id=J[3], reason="stopped_by_smd: by captain: hand-drafted it")]  # fmt: skip
    from bin.lib import miss_derive as md

    subs_ = {m.job: m.sub for m in md.Deriver(reg).feed(rows).misses()}
    assert subs_ == {J[1]: "hand_finish", J[2]: "wrong_input", J[3]: "duplicate"}  # structure wins on J3


def test_a_lane_hold_is_read_from_the_seats_job_table_with_its_kind_of_job(reg, tmp_path):
    import sqlite3

    from bin.lib import miss_derive as md

    db = tmp_path / "audit.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE audit_log (id TEXT, ts TEXT, action_type TEXT, matter_ref TEXT, metadata TEXT)")
    conn.execute("CREATE TABLE drafting_jobs (id TEXT, updated_at TEXT, reason TEXT)")
    conn.execute("INSERT INTO audit_log VALUES (?,?,?,?,?)",
                 ("a1", "2026-12-02T15:01:00.000Z", "DRAFTING_JOB_SUBMITTED", "",
                  json.dumps({"job_id": J[1], "document_class": "discovery_response", "mode": "revise"})))  # fmt: skip
    conn.executemany("INSERT INTO drafting_jobs VALUES (?,?,?)", [
        (J[1], "2026-12-02T15:02:00.000Z", "lane_unproven: document-drafter.revise_discovery_response"),
        (J[2], "2026-12-02T15:02:00.000Z", "stopped_by_smd: by captain: x")])  # fmt: skip
    conn.commit()
    conn.close()
    (m,) = md.Deriver(reg).feed(mh.read_ledger(db)).misses()
    assert (m.job, m.kind, m.event, m.stage, m.code, m.sub) == (
        J[1],
        "discovery_response.revise",
        "held",
        "lane_gate",
        "lane_unproven",
        "revise",
    )
    for key, sub in (("document-drafter.discovery_set", "fresh"), ("document-drafter.amended_discovery_response",
                     "amended"), ("unknown-lane.x", "unknown"), ("document-drafter.library_setup", "library_setup")):  # fmt: skip
        assert mx_derive(reg, f"lane_unproven: {key}") == sub


def mx_derive(reg, reason):
    from bin.lib import miss_subs as mx

    return mx.derive(reg, "lane_unproven", reason)


def test_a_hand_finish_never_takes_a_recorded_signature_away(reg):
    # r1 (c01): stopped, then SMD delivered by hand on the ledger: its helped signature is c01's own.
    # r2 (c02): the same stop, and the census says a person finished it: the added helped miss copies
    # the stop and would land on r1's helped signature (MISS-PROOF-2, 13 to 10). It is not added there,
    # so the collector of proof 1 and the collector now separate the same causes. r2 owns its second
    # job's stop.
    rows = (_job(1, "list_matter: x") + _job(2, "list_matter: y") + _job(3, "vision: z")
            + [_row("MEDCHRON_JOB_DELIVERED", 30, job_id=J[1], run={"event": "hand_delivery", "by": "smd", "code": "list_matter"})])  # fmt: skip
    reqs = [mh.Request("r1", [J[1]], hand={"c01"}), mh.Request("r2", [J[2], J[3]], hand={"c02"}, hand_done=True)]
    out = _lines(reg, rows, reqs)
    assert "ATTRIBUTE now separated=2 vs_now=+0" in out
    assert "ATTRIBUTE proof_1_collector separated=2 vs_now=+0" in out
    assert "ATTRIBUTE now_but_no_hand_finishes separated=2 vs_now=+0" in out
    sigs = mh.signatures(reqs, md.Deriver(reg).feed(rows).misses())
    assert not [m for m in sigs["r2"].values() if m.by == "census"]  # the census hand finish added nothing


def test_a_hand_finish_on_a_signature_nobody_owns_is_still_added(reg):
    rows = _job(1, "list_matter: x") + _job(2, "vision: z")
    reqs = [mh.Request("r1", [J[1], J[2]], hand={"c01"}, hand_done=True)]
    sigs = mh.signatures(reqs, md.Deriver(reg).feed(rows).misses())
    assert [m.code for m in sigs["r1"].values() if m.event == "helped"] == ["list_matter"]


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
