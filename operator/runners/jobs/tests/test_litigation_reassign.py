"""The staff reassignment (``jobs/litigation/reassign/``): a $0 litigation
job kind that moves matters' Person Assisting from one or more people to one
person, then the open tasks the practice system did not move itself, reading
every write back.

Every name, number and id here is invented. The fake practice system applies
a write only after a later read (the vendor answers before it applies), moves
a matter's open tasks itself for the tasks it is told to, and can refuse to
ever apply a chosen write, so the read-back loop and its bound are exercised,
not assumed."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

import goldens_kit as gk
from litigation_testkit import make_inputs, make_job
from jobs.litigation import job as job_mod
from jobs.litigation.reassign import run as run_mod, spec as spec_mod, wake as wake_mod
from jobs.litigation.reassign.write import converge

PAT = "aaaaaaaa-0000-4000-8000-000000000001"  # from, enabled
WEN = "aaaaaaaa-0000-4000-8000-000000000002"  # from, disabled
DANA = "aaaaaaaa-0000-4000-8000-000000000003"  # to, enabled (double space in the record)
ED1 = "aaaaaaaa-0000-4000-8000-000000000004"  # attorney, enabled
ED2 = "aaaaaaaa-0000-4000-8000-000000000005"  # the same attorney, a second disabled record
CHR = "aaaaaaaa-0000-4000-8000-000000000006"  # another attorney
OTHER = "aaaaaaaa-0000-4000-8000-000000000007"

STAFF = [
    {"id": PAT, "firstName": "Pat", "lastName": "Example", "enabled": True},
    {"id": WEN, "firstName": "Wendy", "lastName": "Sample", "enabled": False},
    {"id": DANA, "firstName": "Dana", "lastName": " Newhire", "enabled": True},
    {"id": ED1, "firstName": "Edward", "lastName": "Lawyer", "enabled": True},
    {"id": ED2, "firstName": "Edward", "lastName": "Lawyer", "enabled": False},
    {"id": CHR, "firstName": "Carl", "lastName": "Senior", "enabled": True},
    {"id": OTHER, "firstName": "Olive", "lastName": "Other", "enabled": True},
]


def mid(n: int) -> str:
    return f"bbbbbbbb-0000-4000-8000-{n:012d}"


def tid(n: int) -> str:
    return f"cccccccc-0000-4000-8000-{n:012d}"


CASE = "Matter/CaseDetails/StandardCaseDetails/CaseNumber"


def eid(n: int) -> str:
    return f"dddddddd-0000-4000-8000-{n:012d}"


FUTURE, PAST = "2099-01-05T09:00:00", "2001-01-05T09:00:00"


def event(n: int, matter: str | None, people: list[str], start: str = FUTURE, **more: Any) -> dict[str, Any]:
    return {"id": eid(n), "matter": {"id": matter} if matter else None, "subject": f"Event {n}", "startTime": start,
            "endTime": start[:11] + "10:00:00", "timeZone": "America/Los_Angeles", "type": "Normal",
            "additionalData": {"source": f"x{n}"}, "attendees": [{"id": i} for i in people], **more}  # fmt: skip


def world() -> dict[str, Any]:
    """matters: id -> row, layouts, file names; tasks: id -> task; events: id -> event."""
    m = {
        # Ed's litigation case, Pat assisting: moves. T1 the vendor moves; T2 it does not.
        mid(1): ({"id": mid(1), "number": "100001", "personResponsibleStaffId": ED1, "personAssistingStaffId": PAT},
                 {CASE: "CV-0001"}, []),
        # Ed's (second record) litigation case by its papers, Wendy assisting: moves. T3 a straggler.
        mid(2): ({"id": mid(2), "number": "100002", "personResponsibleStaffId": ED2, "personAssistingStaffId": WEN},
                 {}, ["Complaint for damages.pdf"]),
        # Carl's litigation case, Pat assisting: outside an "Ed's" scope.
        mid(3): ({"id": mid(3), "number": "100003", "personResponsibleStaffId": CHR, "personAssistingStaffId": PAT},
                 {CASE: "CV-0003"}, []),
        # Ed's case NOT in litigation, Pat assisting: outside a litigation-only scope.
        mid(4): ({"id": mid(4), "number": "100004", "personResponsibleStaffId": ED1, "personAssistingStaffId": PAT},
                 {}, ["Intake.pdf"]),
        # Someone else's paralegal: never a candidate.
        mid(5): ({"id": mid(5), "number": "100005", "personResponsibleStaffId": ED1, "personAssistingStaffId": OTHER},
                 {CASE: "CV-0005"}, []),
    }  # fmt: skip
    t = {
        tid(1): {"id": tid(1), "matter": {"id": mid(1)}, "subject": "Calendar the CMC", "assignees": [{"id": PAT}]},
        tid(2): {"id": tid(2), "matter": {"id": mid(1)}, "subject": "Draft responses", "dueDateOnly": "2026-03-01T00:00:00",
                 "assignees": [{"id": PAT}, {"id": CHR}, {"id": PAT}], "categories": ["Discovery"],
                 "subTasks": [{"subject": "first"}]},
        tid(3): {"id": tid(3), "matter": {"id": mid(2)}, "subject": "Serve the summons", "assignees": [{"id": WEN}]},
        tid(4): {"id": tid(4), "matter": {"id": mid(3)}, "subject": "Not ours", "assignees": [{"id": PAT}]},
    }  # fmt: skip
    e = {
        eid(1): event(1, mid(1), [PAT]),  # on a moving case: moves
        eid(2): event(2, mid(2), [OTHER, WEN, CHR]),  # several people, a moving case: Wendy -> Dana only
        eid(3): event(3, mid(3), [PAT]),  # on a case outside the request
        eid(4): event(4, None, [PAT, OTHER]),  # on no case (a staff meeting)
        eid(5): event(5, mid(1), [PAT], start=PAST),  # past: the record, listed despite From
        eid(6): event(6, mid(1), [OTHER]),  # names no FROM person
        eid(7): event(7, mid(1), [PAT], isDeleted=True),  # a tombstone the listing returned anyway
    }
    return {"matters": m, "tasks": t, "events": e}


class Vendor:
    """The practice system, with its lag: a write applies on the SECOND read
    after it; ``auto`` tasks move with their matter; ``stuck`` writes never
    apply; ``late`` writes apply only once sent twice."""

    def __init__(self, w: dict[str, Any], *, auto=(tid(1),), stuck=(), late=(), staff=None) -> None:
        self.w = copy.deepcopy(w)
        self.auto, self.stuck, self.late = set(auto), set(stuck), set(late)
        self.staff = staff or STAFF
        self.pending: dict[str, list[Any]] = {}  # key -> [reads until applied, apply fn]
        self.sent: dict[str, int] = {}
        self.writes: list[tuple[str, str, dict[str, Any]]] = []
        self.reads: dict[str, int] = {}
        self.event_listings: list[dict[str, Any]] = []

    def _tick(self, key: str) -> None:
        self.reads[key] = self.reads.get(key, 0) + 1
        p = self.pending.get(key)
        if p:
            p[0] -= 1
            if p[0] <= 0:
                del self.pending[key]
                p[1]()

    def get(self, path: str, **params: Any) -> Any:
        if params.get("Offset"):
            return {"value": []}
        if path == "/staff":
            return {"value": self.staff}
        if path == "/matters":
            return {"value": [row for row, _l, _f in self.w["matters"].values()] if params["Status"] == "Open" else []}
        if path == "/tasks":
            return {"value": [t for t in self.w["tasks"].values() if t["matter"]["id"] == params["MatterId"]]}
        if path == "/events":  # firm-wide; ``From`` is NOT honoured here, so the job's own date check is tested
            self.event_listings.append(params)
            return {"value": copy.deepcopy(list(self.w.get("events", {}).values()))}
        parts = path.strip("/").split("/")
        if parts[0] in ("tasks", "events"):
            self._tick(path)
            return copy.deepcopy(self.w[parts[0]][parts[1]])
        row, layout, files = self.w["matters"][parts[1]]
        if path.endswith("/layouts"):
            return {"value": [{"values": [{"key": k, "value": v} for k, v in layout.items()]}]}
        if path.endswith("/documents/files"):
            return {"value": [{"id": f"f{i}", "name": n} for i, n in enumerate(files)]}
        self._tick(path)
        return copy.deepcopy(row)

    def request(self, method: str, path: str, *, json: Any = None, params: Any = None) -> Any:
        self.writes.append((method, path, copy.deepcopy(json)))
        self.sent[path] = self.sent.get(path, 0) + 1
        kind, key = path.strip("/").split("/")
        if key in self.stuck or (key in self.late and self.sent[path] < 2):
            return {}
        if kind == "matters":
            self.pending[path] = [2, lambda: self._patch_matter(key, json)]
        elif kind == "events":
            self.pending[path] = [2, lambda: self._put_event(key, json)]
        else:
            self.pending[path] = [2, lambda: self._put_task(key, json)]
        return {}

    def _patch_matter(self, key: str, body: dict[str, Any]) -> None:
        """As the vendor does (proven 2026-10-15): the main from
        ``personAssistingStaffId``, the additional list ONLY from
        ``personAssistingStaffIds``; ``personAssistingStaffs`` is accepted and
        ignored, and the list read back never holds the main."""
        row = self.w["matters"][key][0]
        if "personAssistingStaffIds" in body:
            row["personAssistingStaffs"] = [
                {"id": i, "href": f"/staff/{i}", "rel": "staff"} for i in body["personAssistingStaffIds"]
            ]
        if "personAssistingStaffId" in body:
            old, row["personAssistingStaffId"] = row.get("personAssistingStaffId"), body["personAssistingStaffId"]
            for t in self.w["tasks"].values():
                if t["matter"]["id"] == key and t["id"] in self.auto and old != row["personAssistingStaffId"]:
                    t["assignees"] = [{"id": row["personAssistingStaffId"] if a["id"] == old else a["id"]}
                                      for a in t["assignees"]]  # fmt: skip

    def _put_event(self, key: str, body: dict[str, Any]) -> None:
        """A full replace: the fields the body omits are gone."""
        cur = self.w["events"][key]
        self.w["events"][key] = {"id": key, "matter": {"id": body["matterId"]} if body.get("matterId") else None,
                                 **{k: v for k, v in body.items() if k not in ("matterId", "attendees")},
                                 "attendees": [{"id": i} for i in body["attendees"]], "isDeleted": cur.get("isDeleted")}  # fmt: skip

    def _put_task(self, key: str, body: dict[str, Any]) -> None:
        self.w["tasks"][key]["assignees"] = [{"id": i} for i in body["assigneeIds"]]


class Seat:
    def __init__(self, vendor: Vendor) -> None:
        self.client = vendor


SPEC = {
    "from_names": ["Pat Example", "Wendy"],
    "to_name": "Dana Newhire",
    "attorney_names": ["Ed"],
    "litigation_only": True,
    "statuses": ["Open", "Pending"],
}


def make_run(tmp_path: Path, vendor: Vendor, **spec: Any) -> run_mod.ReassignRun:
    jd = make_job(tmp_path / "job", report="reassign", reassign={**SPEC, **spec}, scope={"all": True},
                  request_text="update all cases assigned to Pat Example or Wendy to Dana Newhire")  # fmt: skip
    return run_mod.ReassignRun(
        jd, inputs_dir=str(make_inputs(tmp_path / "inputs")), seat_factory=lambda: Seat(vendor), log=lambda m: None,
        poll_seconds=0.0, settle_seconds=0.0, write_pause=0.0, sleep=lambda s: None,
    )  # fmt: skip


def verdict(r: run_mod.ReassignRun) -> dict[str, Any]:
    return json.loads(r.run().to_json())


def assignees(v: Vendor, t: str) -> list[str]:
    return [a["id"] for a in v.w["tasks"][t]["assignees"]]


# ---- the move, end to end ---------------------------------------------------------------


def test_eds_litigation_cases_move_and_the_vendor_moves_some_tasks_itself(tmp_path: Path) -> None:
    v = Vendor(world())
    out = verdict(make_run(tmp_path, v))
    assert out["verdict"] == "delivered", out
    c = out["counts"]
    assert (c["cases_to_move"], c["cases_moved"], c["cases_not_moved"]) == (2, 2, 0)
    assert (c["tasks_auto_moved"], c["tasks_swept"], c["tasks_moved"], c["tasks_not_moved"]) == (1, 2, 3, 0)
    assert c["cases_outside_scope"] == 2 and c["tasks_naming_from"] == 3
    assert v.w["matters"][mid(1)][0]["personAssistingStaffId"] == DANA
    assert v.w["matters"][mid(2)][0]["personAssistingStaffId"] == DANA
    # outside the scope: untouched, and counted by responsible attorney
    assert v.w["matters"][mid(3)][0]["personAssistingStaffId"] == PAT
    assert v.w["matters"][mid(4)][0]["personAssistingStaffId"] == PAT
    assert assignees(v, tid(4)) == [PAT]
    d = out["reassign"]
    assert d["outside_by_attorney"] == {"Carl Senior": 1, "Edward Lawyer": 1}
    assert d["from"] == ["Pat Example", "Wendy Sample"] and d["to"] == "Dana Newhire"
    assert d["attorneys"] == ["Edward Lawyer"] and d["from_with_nothing"] == []
    # the main and the (empty) additional list are written together, and the vendor's own task move is not re-sent
    patches = [w for w in v.writes if w[0] == "PATCH"]
    assert sorted(p[1] for p in patches) == [f"/matters/{mid(1)}", f"/matters/{mid(2)}"]
    assert all(p[2] == {"personAssistingStaffId": DANA, "personAssistingStaffIds": []} for p in patches)
    assert not any(w[1] == f"/tasks/{tid(1)}" for w in v.writes)
    assert out["proof"]["readback"] == "confirmed" and "alerts" not in out["proof"]


def test_the_straggler_put_keeps_co_assignees_categories_and_owner(tmp_path: Path) -> None:
    v = Vendor(world())
    verdict(make_run(tmp_path, v))
    puts = [w for w in v.writes if w == ("PUT", f"/tasks/{tid(2)}", w[2])]
    assert len(puts) == 1
    body = puts[0][2]
    assert body["assigneeIds"] == [DANA, CHR]  # Pat swapped for Dana, Carl kept, deduped
    assert body["staffId"] == ED1  # the matter's responsible staff owns the full replace
    assert body["categories"] == ["Discovery"] and body["subject"] == "Draft responses"
    assert body["dueDateOnly"] == "2026-03-01" and body["matterId"] == mid(1)
    assert assignees(v, tid(2)) == [DANA, CHR] and assignees(v, tid(3)) == [DANA]


def test_the_straggler_puts_are_pinned_on_the_wire(tmp_path: Path) -> None:
    """Every task PUT the move sends (a full replace: operator/CLAUDE.md, the task
    PUT), byte for byte: goldens/task_puts/litigation_reassign.json. One task
    carries categories, one does not. ``JOBS_WRITE_KIT_GOLDENS=1`` rewrites it."""
    v = Vendor(world())
    verdict(make_run(tmp_path, v))
    got = gk.wire_writes([w for w in v.writes if w[0] == "PUT" and w[1].startswith("/tasks/")])
    path = gk.GOLDENS / "task_puts" / "litigation_reassign.json"
    assert gk.write_or_compare(path, got, gk.allowed("task_puts")["litigation_reassign"]) == []


def test_a_task_that_takes_on_its_second_put_converges(tmp_path: Path) -> None:
    v = Vendor(world(), late=(tid(3),))
    out = verdict(make_run(tmp_path, v))
    assert out["counts"]["tasks_not_moved"] == 0 and assignees(v, tid(3)) == [DANA]
    assert v.sent[f"/tasks/{tid(3)}"] == 2


def test_a_task_that_never_converges_is_listed_never_dropped(tmp_path: Path) -> None:
    v = Vendor(world(), stuck=(tid(3),))
    out = verdict(make_run(tmp_path, v))
    assert out["verdict"] == "held" and out["reason"].startswith("readback_mismatch: 0 of 2 case(s) and 1 task(s)")
    assert out["counts"]["tasks_not_moved"] == 1 and out["reassign"]["tasks_not_moved"] == {"100002": 1}
    assert "proof" not in out  # never a "confirmed" read-back beside a change that did not take
    assert v.sent[f"/tasks/{tid(3)}"] == run_mod.ATTEMPTS  # bounded


def test_falsifier_a_matter_write_that_never_takes_is_reported_by_its_read_back(tmp_path: Path) -> None:
    """Fails if the read-back is skipped: the vendor ACCEPTS the PATCH and never
    applies it, so only reading the matter again can tell."""
    v = Vendor(world(), stuck=(mid(2),))
    out = verdict(make_run(tmp_path, v))
    assert out["verdict"] == "held" and out["reason"].startswith("readback_mismatch: 1 of 2 case(s)")
    assert out["counts"]["cases_moved"] == 1 and out["reassign"]["cases_not_moved"] == ["100002"]
    assert v.reads[f"/matters/{mid(2)}"] > run_mod.ATTEMPTS  # read after every write, more than once
    assert assignees(v, tid(3)) == [WEN]  # its tasks are left with the case


def test_falsifier_no_case_taking_the_change_is_never_delivered(tmp_path: Path) -> None:
    """2026-10-30: every write was refused before it was sent, 0 of 7 cases
    moved, and the verdict read "delivered" with the read-back "confirmed".
    Fails if ``_delivered`` stops checking what did not move."""
    v = Vendor(world(), stuck=(mid(1), mid(2)))
    out = verdict(make_run(tmp_path, v))
    assert out["verdict"] == "held" and out["stage"] == "matters"
    assert out["reason"].startswith("readback_mismatch: 2 of 2 case(s)")
    assert out["counts"]["cases_moved"] == 0 and "proof" not in out


def test_a_held_move_resumes_and_delivers_once_the_change_takes(tmp_path: Path) -> None:
    """The hold reopens the stage it stuck in, so the next run retries what is
    left and reports every case the job moved, the earlier ones included."""
    v = Vendor(world(), stuck=(mid(2),))
    r = make_run(tmp_path, v)
    assert verdict(r)["verdict"] == "held"
    v.stuck.clear()
    again = run_mod.ReassignRun(
        r.job.job_dir, inputs_dir=str(tmp_path / "inputs"), seat_factory=lambda: Seat(v), log=lambda m: None,
        poll_seconds=0.0, settle_seconds=0.0, write_pause=0.0, sleep=lambda s: None,
    )  # fmt: skip
    out = verdict(again)
    assert out["verdict"] == "delivered" and out["proof"]["readback"] == "confirmed"
    assert (out["counts"]["cases_moved"], out["counts"]["cases_not_moved"]) == (2, 0)


def test_converge_with_the_read_back_removed_would_claim_success() -> None:
    """The mutation the falsifier above guards: a check that does not read."""
    still, _ = converge(["k"], lambda k: None, lambda k: True, sleep=lambda s: None)
    assert still == []  # a no-read check "succeeds", which is why every check reads the far end
    still, reads = converge(["k"], lambda k: None, lambda k: False, attempts=2, polls=3, sleep=lambda s: None)
    assert still == ["k"] and reads == 1 + 2 * 3


# ---- scope ------------------------------------------------------------------------------


def test_all_cases_and_no_attorney_moves_everything_pat_and_wendy_assist(tmp_path: Path) -> None:
    v = Vendor(world())
    out = verdict(make_run(tmp_path, v, litigation_only=False, attorney_names=[]))
    assert out["counts"]["cases_moved"] == 4 and out["counts"]["cases_outside_scope"] == 0
    assert v.w["matters"][mid(5)][0]["personAssistingStaffId"] == OTHER


def test_a_from_person_with_nothing_in_scope_is_named(tmp_path: Path) -> None:
    w = world()
    del w["matters"][mid(2)]
    out = verdict(make_run(tmp_path, Vendor(w)))
    assert out["reassign"]["from_with_nothing"] == ["Wendy Sample"]


def test_nothing_in_scope_delivers_the_counts_and_writes_nothing(tmp_path: Path) -> None:
    v = Vendor(world())
    out = verdict(make_run(tmp_path, v, attorney_names=["Olive"]))
    assert out["verdict"] == "delivered" and out["counts"]["cases_to_move"] == 0
    assert out["proof"]["nothing_to_file"] is True and v.writes == []


# ---- refusals ---------------------------------------------------------------------------


def test_an_ambiguous_name_refuses_and_writes_nothing(tmp_path: Path) -> None:
    staff = [
        *STAFF,
        {"id": "aaaaaaaa-0000-4000-8000-000000000099", "firstName": "Wendy", "lastName": "Second", "enabled": True},
    ]
    v = Vendor(world(), staff=staff)
    out = verdict(make_run(tmp_path, v))
    assert out["verdict"] == "held" and out["reason"].startswith("staff_unresolved: from ambiguous")
    assert out["reassign"]["unresolved"] == {"role": "from", "kind": "ambiguous", "name": "Wendy", "matches": 2}
    assert v.writes == []


def test_a_disabled_person_to_move_to_refuses(tmp_path: Path) -> None:
    v = Vendor(world())
    out = verdict(make_run(tmp_path, v, to_name="Wendy Sample", from_names=["Pat Example"]))
    assert out["verdict"] == "held" and out["reason"] == "staff_unresolved: to inactive"
    assert v.writes == []


def test_names_resolve_with_whitespace_case_and_a_first_name_prefix() -> None:
    assert spec_mod.resolve("dana   NEWHIRE", STAFF, "to").active_ids == (DANA,)
    ed = spec_mod.resolve("Ed's", STAFF, "attorney")
    assert ed.name == "Edward Lawyer" and ed.ids == (ED1, ED2)  # one person, two records
    with pytest.raises(spec_mod.Unresolved, match="from unknown"):
        spec_mod.resolve("Nobody", STAFF, "from")


# ---- proof run, journal, envelope ---------------------------------------------------------


def test_a_proof_run_stops_before_the_first_write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JOBS_PROOF_RUN", "1")
    v = Vendor(world())
    out = verdict(make_run(tmp_path, v))
    assert out["verdict"] == "dry_run" and out["stage"] == "matters"
    assert out["counts"]["cases_to_move"] == 2 and out["counts"]["tasks_naming_from"] == 3
    assert v.writes == []


def test_every_write_is_journaled_and_rides_the_verdict(tmp_path: Path) -> None:
    v = Vendor(world(), late=(tid(3),))
    r = make_run(tmp_path, v)
    out = verdict(r)
    rows = r.journal.rows()
    assert [x["phase"] for x in rows] == ["intent", "result"] * len(v.writes)
    assert [(w["method"], w["path"]) for w in out["writes"]] == [(m, p) for m, p, _b in v.writes]
    assert all(set(w) == {"method", "path", "status", "ok"} for w in out["writes"])


def test_the_runner_refuses_a_malformed_reassignment(tmp_path: Path) -> None:
    with pytest.raises(job_mod.LitigationJobError):
        job_mod.load(make_job(tmp_path / "a", report="reassign", reassign={**SPEC, "statuses": []}))
    with pytest.raises(job_mod.LitigationJobError):
        job_mod.load(make_job(tmp_path / "b", reassign=SPEC))  # a status list carrying a reassignment


def test_the_wake_carries_names_numbers_and_counts_only() -> None:
    text = wake_mod.compose(
        job_id="01KTJ0BX0000000000000000AA", skill="litigation-status", state="delivered",
        fields={"counts": {"cases_moved": 2, "tasks_not_moved": 1}}, env={"requester": "admin@firm.example"},
        trig="request", stage=None, hold_line=None,
        detail={"from": ["Pat Example", "<script>"], "to": "Dana Newhire", "attorneys": [],
                "litigation_only": True, "statuses": ["Open", "Pending"], "cases_not_moved": ["100002", "a b c"],
                "tasks_not_moved": {"100002": 1}, "outside_by_attorney": {"Carl Senior": 1}},
    )  # fmt: skip
    assert "Kind: litigation. Report: reassign." in text
    assert "Moved from: Pat Example." in text and "<script>" not in text
    assert "Cases not moved: 100002." in text and "Tasks not moved: 100002 1." in text
    assert "Attorneys: all." in text and "Scope: litigation cases only; statuses Open, Pending." in text


def test_the_reassignment_waits_for_its_own_proof_run() -> None:
    from jobs.lane_proof import lane_key

    assert lane_key("litigation", {"report": "reassign"}) == "litigation-status.reassign"
    assert lane_key("litigation", {}) == "litigation-status"


# ---- the additional assisting list (the 2026-10-15 dry-run defect) ------------------------


def _extra(v: Vendor, m: str) -> list[str]:
    return [x["id"] for x in v.w["matters"][m][0].get("personAssistingStaffs") or []]


def _listed_world(**rows: tuple[str, list[str]]) -> dict[str, Any]:
    """Ed's litigation cases only, each (main, additional list)."""
    w: dict[str, Any] = {"matters": {}, "tasks": {}}
    for n, (main, extra) in enumerate(rows.values(), start=11):
        w["matters"][mid(n)] = (
            {"id": mid(n), "number": f"2000{n}", "personResponsibleStaffId": ED1, "personAssistingStaffId": main,
             "personAssistingStaffs": [{"id": i, "href": f"/staff/{i}", "rel": "staff"} for i in extra]},
            {CASE: f"CV-{n}"}, [],
        )  # fmt: skip
    return w


def test_from_only_in_the_list_with_to_already_the_main_is_moved_out_of_the_list(tmp_path: Path) -> None:
    v = Vendor(_listed_world(a=(DANA, [PAT])))
    out = verdict(make_run(tmp_path, v))
    assert out["counts"]["cases_to_move"] == 1 and out["counts"]["cases_moved"] == 1, out
    row = v.w["matters"][mid(11)][0]
    assert row["personAssistingStaffId"] == DANA and _extra(v, mid(11)) == []
    assert v.writes[0][2] == {"personAssistingStaffId": DANA, "personAssistingStaffIds": []}


def test_from_in_the_list_with_another_main_is_replaced_in_the_list_main_unchanged(tmp_path: Path) -> None:
    v = Vendor(_listed_world(a=(OTHER, [PAT, CHR])))
    verdict(make_run(tmp_path, v))
    assert v.w["matters"][mid(11)][0]["personAssistingStaffId"] == OTHER
    assert _extra(v, mid(11)) == [DANA, CHR]


def test_from_as_main_with_another_person_in_the_list_keeps_the_list(tmp_path: Path) -> None:
    v = Vendor(_listed_world(a=(PAT, [CHR])))
    verdict(make_run(tmp_path, v))
    assert v.w["matters"][mid(11)][0]["personAssistingStaffId"] == DANA
    assert _extra(v, mid(11)) == [CHR]


def test_falsifier_a_list_write_that_never_takes_is_not_moved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fails if the list's read-back is removed: the main is already TO, so a
    check of the main alone would call the matter moved while FROM stays."""
    v = Vendor(_listed_world(a=(DANA, [PAT])), stuck=(mid(11),))
    out = verdict(make_run(tmp_path, v))
    assert out["counts"]["cases_moved"] == 0 and out["reassign"]["cases_not_moved"] == ["200011"]
    assert out["verdict"] == "held" and out["reason"].startswith("readback_mismatch: 1 of 1 case(s)")


def test_the_ignored_field_name_would_not_move_the_list() -> None:
    """The fake honours only ``personAssistingStaffIds``, as the vendor does, so
    a regression to ``personAssistingStaffs`` leaves FROM in the list."""
    v = Vendor(_listed_world(a=(DANA, [PAT])))
    v.request("PATCH", f"/matters/{mid(11)}", json={"personAssistingStaffs": [], "personAssistingStaffId": DANA})
    for _ in range(3):
        v.get(f"/matters/{mid(11)}")
    assert _extra(v, mid(11)) == [PAT]


def test_assisting_desired_state_rules() -> None:
    from jobs.litigation.reassign import assisting

    f = {PAT, WEN}
    assert assisting.desired(PAT, [CHR], f, DANA) == (DANA, [CHR])
    assert assisting.desired(OTHER, [PAT, WEN, CHR], f, DANA) == (OTHER, [DANA, CHR])
    assert assisting.desired(PAT, [DANA, WEN], f, DANA) == (DANA, [])  # TO leaves the list when it is the main
    assert assisting.body("", [PAT], f, DANA) == {"personAssistingStaffIds": [DANA]}  # no main is never sent empty


# ---- calendar events (2026-12-14: the outgoing person's upcoming calendar) ----------------


def attendees(v: Vendor, e: str) -> list[str]:
    return [a["id"] for a in v.w["events"][e]["attendees"]]


def event_puts(v: Vendor) -> list[tuple[str, str, dict[str, Any]]]:
    return [w for w in v.writes if w[1].startswith("/events/")]


def test_upcoming_events_on_the_moved_cases_follow_them_and_the_rest_are_counted(tmp_path: Path) -> None:
    v = Vendor(world())
    out = verdict(make_run(tmp_path, v))
    assert out["verdict"] == "delivered", out
    c = out["counts"]
    assert (c["events_naming_from"], c["events_to_move"], c["events_moved"], c["events_not_moved"]) == (4, 2, 2, 0)
    assert c["events_outside_scope"] == 2
    assert attendees(v, eid(1)) == [DANA]
    assert attendees(v, eid(2)) == [OTHER, DANA, CHR]  # only the FROM person replaced, the others kept in order
    assert attendees(v, eid(3)) == [PAT] and attendees(v, eid(4)) == [PAT, OTHER]  # outside: left as they were
    assert attendees(v, eid(5)) == [PAT]  # past: the record, even though the listing returned it
    assert sorted(p for _m, p, _b in event_puts(v)) == [f"/events/{eid(1)}", f"/events/{eid(2)}"]
    d = out["reassign"]
    assert d["events_scope"] == "cases" and d["events_outside"] == {"another case": 1, "no case": 1}
    assert v.event_listings and v.event_listings[0]["From"].endswith("T00:00:00")
    assert v.event_listings[0]["ExcludeDeletedEvents"] is True


def test_every_calendar_event_when_the_email_asks_moves_events_on_no_case_too(tmp_path: Path) -> None:
    v = Vendor(world())
    out = verdict(make_run(tmp_path, v, all_events=True))
    c = out["counts"]
    assert out["verdict"] == "delivered" and (c["events_moved"], c["events_outside_scope"]) == (4, 0)
    assert attendees(v, eid(3)) == [DANA] and attendees(v, eid(4)) == [DANA, OTHER]
    assert attendees(v, eid(5)) == [PAT] and attendees(v, eid(6)) == [OTHER]
    assert out["reassign"]["events_scope"] == "all"


def test_an_event_put_resends_the_event_as_read(tmp_path: Path) -> None:
    """The connector's full-replace body: the matter link, times, zone and the
    LawToolBox data survive; a PUT that dropped them would clear them."""
    v = Vendor(world())
    verdict(make_run(tmp_path, v))
    body = next(b for _m, p, b in event_puts(v) if p == f"/events/{eid(2)}")
    assert body["matterId"] == mid(2) and body["startTime"] == FUTURE and body["timeZone"] == "America/Los_Angeles"
    assert body["additionalData"] == {"source": "x2"} and body["type"] == "Normal" and body["subject"] == "Event 2"
    assert v.w["events"][eid(2)]["matter"] == {"id": mid(2)} and v.w["events"][eid(2)]["additionalData"] == {
        "source": "x2"
    }


def test_an_event_applied_late_is_read_again_before_it_is_called_failed(tmp_path: Path) -> None:
    v = Vendor(world(), late=(eid(1),))
    out = verdict(make_run(tmp_path, v))
    assert out["verdict"] == "delivered" and attendees(v, eid(1)) == [DANA]
    assert v.sent[f"/events/{eid(1)}"] == 2


def test_an_event_that_never_takes_holds_the_job_and_resumes_with_only_what_is_left(tmp_path: Path) -> None:
    v = Vendor(world(), stuck=(eid(2),))
    r = make_run(tmp_path, v)
    out = verdict(r)
    assert out["verdict"] == "held" and out["stage"] == "events"
    assert "and 1 calendar event(s) did not take" in out["reason"] and "proof" not in out
    assert out["counts"]["events_not_moved"] == 1 and out["reassign"]["events_not_moved"] == {
        "no change on read-back": 1
    }
    assert v.sent[f"/events/{eid(2)}"] == run_mod.ATTEMPTS
    v.stuck.clear()
    before = len(event_puts(v))
    again = run_mod.ReassignRun(
        r.job.job_dir, inputs_dir=str(tmp_path / "inputs"), seat_factory=lambda: Seat(v), log=lambda m: None,
        poll_seconds=0.0, settle_seconds=0.0, write_pause=0.0, sleep=lambda s: None,
    )  # fmt: skip
    out = verdict(again)
    assert out["verdict"] == "delivered" and out["counts"]["events_moved"] == 2
    assert [p for _m, p, _b in event_puts(v)[before:]] == [f"/events/{eid(2)}"]  # the moved one is not touched again


def test_a_repeating_event_is_not_written_and_is_named_as_not_moved(tmp_path: Path) -> None:
    w = world()
    w["events"][eid(1)]["type"] = "Recurring"
    v = Vendor(w)
    out = verdict(make_run(tmp_path, v))
    assert out["verdict"] == "held" and out["reassign"]["events_not_moved"] == {"repeating": 1}
    assert not any(p == f"/events/{eid(1)}" for _m, p, _b in event_puts(v)) and attendees(v, eid(1)) == [PAT]
    assert attendees(v, eid(2)) == [OTHER, DANA, CHR]  # the rest still moved


def test_a_proof_run_counts_the_events_and_writes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JOBS_PROOF_RUN", "1")
    v = Vendor(world())
    out = verdict(make_run(tmp_path, v, all_events=True))
    assert out["verdict"] == "dry_run" and out["counts"]["events_to_move"] == 4 and v.writes == []


def test_a_job_queued_before_the_calendar_step_reads_all_events_as_false(tmp_path: Path) -> None:
    assert spec_mod.validate(SPEC)["all_events"] is False
    with pytest.raises(spec_mod.SpecError):
        spec_mod.validate({**SPEC, "all_events": "yes"})


def test_the_wake_names_the_calendar_scope_and_fixed_reasons_only() -> None:
    text = wake_mod.compose(
        job_id="01KTJ0BX0000000000000000AA", skill="litigation-status", state="delivered",
        fields={"counts": {"events_moved": 3}}, env={"requester": "admin@firm.example"},
        trig="request", stage=None, hold_line=None,
        detail={"from": ["Pat Example"], "to": "Dana Newhire", "statuses": ["Open"], "events_scope": "all",
                "events_outside": {"no case": 2, "<b>": 1}, "events_not_moved": {}},
    )  # fmt: skip
    assert "Calendar events: every upcoming event, on any case or none." in text
    assert "Events left outside the scope: no case 2." in text and "<b>" not in text
    assert "Events not moved: none." in text and "Counts: events_moved 3." in text


class _GoneBeforeWrite(Vendor):
    """Someone takes the outgoing person off an event after the plan and before the write."""

    def get(self, path: str, **params: Any) -> Any:
        if path == f"/events/{eid(1)}" and not self.reads.get(path):
            self.w["events"][eid(1)]["attendees"] = [{"id": OTHER}]
        return super().get(path, **params)


def test_an_event_someone_already_changed_is_left_and_does_not_hold_the_job(tmp_path: Path) -> None:
    v = _GoneBeforeWrite(world())
    out = verdict(make_run(tmp_path, v))
    assert out["verdict"] == "delivered", out
    assert not any(p == f"/events/{eid(1)}" for _m, p, _b in event_puts(v)) and attendees(v, eid(1)) == [OTHER]


def test_a_resume_after_the_events_date_has_passed_writes_nothing_more(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import datetime as dt

    from jobs.litigation.reassign import events as events_mod

    v = Vendor(world(), stuck=(eid(2),))
    r = make_run(tmp_path, v)
    assert verdict(r)["verdict"] == "held"
    sent = v.sent[f"/events/{eid(2)}"]
    v.stuck.clear()
    monkeypatch.setattr(events_mod, "today", lambda zone: dt.date(2100, 1, 1))  # every planned event is past now
    again = run_mod.ReassignRun(
        r.job.job_dir, inputs_dir=str(tmp_path / "inputs"), seat_factory=lambda: Seat(v), log=lambda m: None,
        poll_seconds=0.0, settle_seconds=0.0, write_pause=0.0, sleep=lambda s: None,
    )  # fmt: skip
    out = verdict(again)
    assert out["verdict"] == "delivered" and v.sent[f"/events/{eid(2)}"] == sent  # not written into the past


class _CalendarDown(Vendor):
    down = True

    def get(self, path: str, **params: Any) -> Any:
        if path == "/events" and self.down:
            return "not a listing"
        return super().get(path, **params)


def test_a_calendar_listing_that_fails_never_stops_the_cases_and_resumes(tmp_path: Path) -> None:
    v = _CalendarDown(world())
    r = make_run(tmp_path, v)
    out = verdict(r)
    assert out["verdict"] == "failed" and out["stage"] == "events" and out["reason"].startswith("read_incomplete:")
    assert v.w["matters"][mid(1)][0]["personAssistingStaffId"] == DANA and assignees(v, tid(3)) == [DANA]
    v.down = False
    again = run_mod.ReassignRun(
        r.job.job_dir, inputs_dir=str(tmp_path / "inputs"), seat_factory=lambda: Seat(v), log=lambda m: None,
        poll_seconds=0.0, settle_seconds=0.0, write_pause=0.0, sleep=lambda s: None,
    )  # fmt: skip
    out = verdict(again)
    assert out["verdict"] == "delivered" and out["counts"]["events_moved"] == 2


def test_events_are_recorded_done_round_by_round(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from jobs.litigation.reassign import events as events_mod

    monkeypatch.setattr(run_mod, "EVENT_CHUNK", 1)
    v = Vendor(world())
    r = make_run(tmp_path, v, all_events=True)
    assert verdict(r)["verdict"] == "delivered"
    done = events_mod.done_ids(r.data)
    assert {k: done[k] for k in (eid(1), eid(2), eid(3), eid(4))} == dict.fromkeys(
        (eid(1), eid(2), eid(3), eid(4)), "moved"
    )


class _TakenOverBeforeTheMove(Vendor):
    """Someone else is made the case's paralegal after select and before the move."""

    def get(self, path: str, **params: Any) -> Any:
        if path == f"/matters/{mid(2)}" and not self.reads.get(path):
            self.w["matters"][mid(2)][0]["personAssistingStaffId"] = OTHER
        return super().get(path, **params)


def test_a_case_skipped_at_the_move_keeps_its_events(tmp_path: Path) -> None:
    v = _TakenOverBeforeTheMove(world())
    out = verdict(make_run(tmp_path, v))
    assert out["verdict"] == "delivered", out
    c = out["counts"]
    assert c["cases_skipped"] == 1 and (c["events_to_move"], c["events_moved"], c["events_outside_scope"]) == (1, 1, 3)
    assert attendees(v, eid(2)) == [OTHER, WEN, CHR]  # the skipped case's event is left with it
    assert out["reassign"]["events_outside"] == {"another case": 1, "no case": 1, "case not moved": 1}


def test_an_event_someone_already_changed_is_counted_as_left_not_moved(tmp_path: Path) -> None:
    v = _GoneBeforeWrite(world())
    c = verdict(make_run(tmp_path, v))["counts"]
    assert (c["events_moved"], c["events_skipped"]) == (1, 1)
