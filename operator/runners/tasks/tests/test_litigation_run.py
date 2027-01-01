"""The litigation task end to end on a fake seat and a scripted model: the
staged walk, the read-back, the state commit, resume, holds and failures."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from litigation_testkit import (
    LIBRARY,
    M1,
    M2,
    STAFF_B,
    LitSeat,
    ScriptedLit,
    first_text,
    good_result,
    make_inputs,
    make_task,
    matter_docs,
    read_as,
)
from tasks.litigation import manifest, vocab
from tasks.litigation.run import LitigationRun
from jobs_testkit import make_pdf
import datetime as dt

TODAY = dt.date(2026, 10, 7)


def _run(
    tmp_path: Path, client: ScriptedLit, seat: LitSeat | None = None, task: str = "job", **kw
) -> tuple[LitigationRun, LitSeat]:
    seat = seat or LitSeat({M1: matter_docs()})
    jd = make_task(tmp_path / task, **kw)
    r = LitigationRun(
        jd,
        inputs_dir=str(make_inputs(tmp_path / "inputs")),
        pricing=str(tmp_path / "pricing.json"),
        state_dir=tmp_path / "state",
        seat_factory=lambda: seat,
        client=client,
        log=lambda m: None,
        today=lambda: TODAY,
        readback_pause=0.0,
    )
    return r, seat


@pytest.fixture(autouse=True)
def _pricing(tmp_path: Path, pricing_path: Path) -> None:
    (tmp_path / "pricing.json").write_text(pricing_path.read_text())


def test_a_full_run_delivers_a_read_back_workbook_and_commits_state(tmp_path):
    r, seat = _run(tmp_path, ScriptedLit())
    v = r.run()
    assert v.verdict == "delivered", v.reason
    assert v.matters_total == 1 and v.matters_reread == 1 and v.cents > 0
    f = v.files[0]
    assert f["role"] == "workbook" and f["name"].startswith("Litigation status 2026-10-07") and f["sha256"]
    assert seat.created and seat.created[0]["name"] == "Litigation Status"
    st = manifest.load_prior(tmp_path / "state", M1)
    assert st["defendants"][0]["answered"]["source"]["name"] == "Answer Delta.pdf"
    assert set(st["fields_read"]) == set(vocab.GROUPS)
    assert "f-b1" in manifest.load_manifest(tmp_path / "state", M1)
    out = json.loads(v.to_json())
    assert set(out) == {
        "verdict",
        "stage",
        "cents",
        "matters_total",
        "matters_reread",
        "flags_new",
        "files",
        "folder_id",
        "proof",
    }
    proof = out["proof"]
    assert proof["readback"] == "confirmed" and proof["review"] == "code_only" and proof["review_cents"] == 0
    assert proof["files"] == [{k: x[k] for k in ("name", "file_id", "size", "sha256")} for x in v.files]
    assert [x["role"] for x in v.files] == ["workbook", "per_case_workbook", "printout_pdf"]


def test_an_unchanged_matter_is_not_read_again(tmp_path):
    r, seat = _run(tmp_path, ScriptedLit())
    assert r.run().verdict == "delivered"
    client2 = ScriptedLit()
    r2, _ = _run(tmp_path, client2, seat=seat, task="second", task_id="01KTJ0BX0000000000000000BB")
    v = r2.run()
    assert v.verdict == "delivered", v.reason
    assert v.matters_reread == 0 and client2.calls == []


def test_a_new_court_paper_rereads_but_a_new_medical_bill_does_not(tmp_path):
    from tasks.litigation.firm import load

    firm = load(make_inputs(tmp_path / "in"))
    files = [{"id": "a", "name": "Complaint", "ext": ".pdf", "modified": "2026-03-01T00:00:00"}]
    # A prior the gates would pass, so only the new files decide what is read.
    prior = {"fields_read": list(vocab.GROUPS), "case_status": {"value": vocab.NOT_FILED, "source": {"file_id": "a"}}}
    man = manifest.current_manifest(files)
    bill = files + [{"id": "b", "name": "Clinic bill", "ext": ".pdf", "modified": "2026-09-01T00:00:00"}]
    assert manifest.plan_matter(bill, prior, man, firm, TODAY)["reason"] == "unchanged"
    pos = files + [{"id": "c", "name": "POS Delta", "ext": ".pdf", "modified": "2026-09-01T00:00:00"}]
    p = manifest.plan_matter(pos, prior, man, firm, TODAY)
    assert p["reason"] == "changed" and p["trigger_files"] == ["c"]
    email = files + [{"id": "e", "name": "Re: lunch", "ext": ".msg", "modified": "2026-09-01T00:00:00"}]
    em = manifest.plan_matter(email, prior, man, firm, TODAY)
    assert em["reason"] == "changed" and em["unscreened"] == ["e"] and em["read_groups"] == []  # screened by text
    seed = manifest.plan_matter(files, {**prior, "fields_read": ["case", "defendants"]}, {"a": ""}, firm, TODAY)
    assert seed["read_groups"] == ["discovery"] and seed["reason"] == "missing_fields"
    two = manifest.plan_matter(files, {**prior, "provenance": {"two_pass": True}}, man, firm, TODAY)
    assert two["audit"] == "none" and two["read_groups"] == []  # the accepted list is not re-audited


def test_a_gate_refusal_holds_and_files_nothing(tmp_path):
    def bad(n):
        res = good_result(n)
        res["defendants"][0]["status"] = vocab.NOT_SERVED  # its own proof of service says served
        return res

    r, seat = _run(tmp_path, ScriptedLit(result_fn=bad))
    v = r.run()
    assert v.verdict == "held" and v.reason.startswith("gate_refused: ") and v.stage == "gates"
    assert not seat.sent and manifest.load_prior(tmp_path / "state", M1) is None


def test_the_shown_list_carries_discovery_depositions_and_defendant_dates(tmp_path):
    """2026-12-03 markups: the list the firm sees carries each case's discovery
    sets (the Discovery Details screen first), its deponents (the calendar) and
    each defendant's filed / sent for service / served / answered."""
    r, seat = _run(tmp_path, ScriptedLit(calendar_fn=lambda _w: read_as("deposition", who="Delta Example")))
    seat.layouts[M1] = {"L1": {"Matter/DiscoveryDetails/Interrogatories[0]/Party": "Delta Example",
                               "Matter/DiscoveryDetails/Interrogatories[0]/Due": "10/20/2026"}}  # fmt: skip
    seat.events[M1] = [
        {"subject": "Deposition of Delta Example", "startTime": "2026-10-28T09:00:00", "isDeleted": False, "ltb": True}
    ]
    assert r.run().verdict == "delivered"
    [m] = json.loads((r.data / "shown.json").read_text())
    [s] = m["discovery"]["rows"]
    assert (s["party"], s["due"]["date"], s["due"]["tag"]) == ("Delta Example", "2026-10-20", "Discovery Details")
    [d] = m["depositions"]["rows"]
    assert (d["deponent"], d["role"], d["date_set"]["date"], d["date_set"]["tag"]) == (
        "Delta Example",
        "defendant",
        "2026-10-28",
        "calendar",
    )
    assert d["date_taken"]["date"] is None  # prints "Not in file"
    [dd] = m["defendant_dates"]
    assert (dd["served"]["date"], dd["answered"]["date"], dd["filed"]["date"]) == (
        "2026-04-10",
        "2026-04-30",
        "2026-03-02",
    )


def test_a_date_with_no_source_prints_not_in_file_and_the_list_still_delivers(tmp_path):
    """2026-12-03 spec: one unsupported date never holds the whole list."""

    def bad(n):
        res = good_result(n)
        res["defendants"][0]["answered"] = {"date": "2026-04-30", "doc": None}  # a date with no source
        return res

    r, seat = _run(tmp_path, ScriptedLit(result_fn=bad))
    v = r.run()
    assert v.verdict == "delivered", v.reason
    [m] = json.loads((r.data / "final.json").read_text())
    assert m["defendants"][0]["answered"]["date"] is None and m["defendants"][0]["answered"]["source"] is None
    g = json.loads((r.data / "gates.json").read_text())
    [rec] = [x for x in g["not_in_file"] if x["path"].endswith(": answered")]
    assert rec["was"] == "2026-04-30" and "date without source" in rec["rules"]


def test_a_read_that_never_records_marks_the_matter_unread_and_holds(tmp_path):
    client = ScriptedLit(never_finish=True)
    r, seat = _run(tmp_path, client)
    v = r.run()
    assert v.verdict == "held" and "matter could not be read" in v.reason and v.stage == "gates"
    assert seat.sent == []
    u = json.loads((r.data / "m" / M1 / "unread.json").read_text())
    assert u["stage"] == "read1" and u["reason"].startswith("read_incomplete: ")
    # after the cap, answer-now turns: the same tools (a forced tool_choice is
    # refused by the read model), the instruction to answer, never a forced choice
    last = client.calls[-1]
    # every pass over a matter sends one tool list (both finishing tools), so the papers' cache is shared
    assert "tool_choice" not in last and [t["name"] for t in last["tools"]][-2:] == ["record_result", "record_verdicts"]
    assert "answer now" in json.dumps(last["messages"][-1]).lower()


def test_one_matters_failure_does_not_stop_the_others(tmp_path):
    from litigation_testkit import M2

    calls = {"n": 0}

    class FlakyFirst(ScriptedLit):
        def _msg(self, params):
            if "MATTER: 100001 " in first_text(params):
                calls["n"] += 1
                raise ValueError("a transport failure on this matter only")
            return super()._msg(params)

    docs2 = [("m2" + fid[1:], n, b, d) for fid, n, b, d in matter_docs()]
    seat = LitSeat({M1: matter_docs(), M2: docs2})
    r, _ = _run(tmp_path, FlakyFirst(), seat=seat)
    # The failing matter's call retries through its network budget. The wait is
    # the doorway's own field (bound when the class was defined), so patching
    # tasks.llm.time.sleep never reached it and this test slept 300 s for real.
    r.doorway.sleep = lambda _s: None
    v = r.run()
    assert v.verdict == "held" and "matter could not be read (1)" in v.reason
    assert (r.data / "m" / M2 / "read3.json").is_file() and (r.data / "m" / M1 / "unread.json").is_file()


def test_the_cap_stops_the_run_inside_a_read(tmp_path):
    r, _ = _run(tmp_path, ScriptedLit(), cents=10_000)  # the month is already at its budget
    v = r.run()
    assert v.verdict == "failed" and v.reason.startswith("limit: monthly_budget_usd")


def test_a_resume_skips_finished_stages_and_matters(tmp_path):
    client = ScriptedLit()
    r, seat = _run(tmp_path, client)
    seat.crash_after = 0  # the send raises: the intent row stays, nothing resent
    v = r.run()
    assert v.verdict == "failed" and v.stage == "file"
    calls = len(client.calls)
    seat.crash_after = None
    # the send raised before landing: a person reads the folder; here we let the
    # same file land by hand, the way a lost response would leave it
    seat.add_file(LIBRARY, seat.created[0]["id"], r._out().name, r._out().read_bytes())
    r2 = LitigationRun(
        r.task.task_dir,
        inputs_dir=str(tmp_path / "inputs"),
        pricing=str(tmp_path / "pricing.json"),
        state_dir=tmp_path / "state",
        seat_factory=lambda: seat,
        client=client,
        log=lambda m: None,
        readback_pause=0.0,
    )
    v2 = r2.run()
    assert v2.verdict == "delivered", v2.reason
    assert len(client.calls) == calls  # no read was paid for twice


def test_a_missing_file_is_an_integrity_flag_not_absence(tmp_path):
    seat = LitSeat({M1: matter_docs() + [("f-x1", "Answer Other.pdf", make_pdf(["x"]), "2026-06-01T00:00:00")]})
    seat.gone.add("f-x1")
    r, _ = _run(tmp_path, ScriptedLit(), seat=seat)
    v = r.run()
    assert v.verdict == "delivered", v.reason
    final = json.loads((r.data / "final.json").read_text())[0]
    assert any("Answer Other.pdf" in f and "content is missing" in f for f in final["matter_flags"])


PARALEGAL = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"


def test_a_paralegal_scope_lists_only_the_matters_she_assists(tmp_path):
    docs2 = [("m2" + fid[1:], n, b, d) for fid, n, b, d in matter_docs()]
    seat = LitSeat({M1: matter_docs(), M2: docs2})
    seat.matters[0]["personAssistingStaffs"] = [{"id": PARALEGAL}]
    seat.matters[1]["personAssistingStaffId"] = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"
    r, _ = _run(tmp_path, ScriptedLit(), seat=seat, scope={"paralegal_staff_ids": [PARALEGAL]})
    v = r.run()
    assert v.verdict == "delivered", v.reason
    inv = json.loads((r.data / "inventory.json").read_text())
    assert inv["listed"] == 1 and [m["id"] for m in inv["matters"]] == [M1]


def test_the_fake_seat_refuses_one_file_id_on_two_matters():
    # It serves bytes by file id alone: a shared id let one matter's bytes
    # answer for the other's listed size, a failure only some runs drew.
    with pytest.raises(ValueError, match="'f-c1' is on matters"):
        LitSeat({M1: matter_docs(), M2: matter_docs()})


def test_a_paralegal_and_attorney_scope_that_matches_nothing_holds(tmp_path):
    seat = LitSeat({M1: matter_docs()})
    seat.matters[0]["personAssistingStaffs"] = [{"id": PARALEGAL}]
    scope = {"attorney_staff_ids": [STAFF_B], "paralegal_staff_ids": [PARALEGAL]}
    r, _ = _run(tmp_path, ScriptedLit(), seat=seat, scope=scope)
    v = r.run()
    assert v.verdict == "held" and v.reason.startswith("scope_empty: ")
