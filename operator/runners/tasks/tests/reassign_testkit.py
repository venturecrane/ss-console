"""A fake practice system and the two tasks of a staff reassignment, for its tests here and the broker's.

Every name, number and id here is invented. The fake applies a write only after a later read (the vendor answers before
it applies), moves a matter's open tasks itself for the tasks it is told to, and can refuse to ever apply a chosen
write, so the read-back loop and its bound are exercised, not assumed."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from litigation_testkit import make_inputs, make_task
from tasks.litigation.reassign import run as run_mod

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
        if path == "/events":  # firm-wide; ``From`` is NOT honoured here, so the task's own date check is tested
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
    "all_events": False,
    "leave": [],
    "keep_to": [],
    "approved": None,
}


def task_run(task_dir: Path, inputs: Path, vendor: Vendor) -> run_mod.ReassignRun:
    return run_mod.ReassignRun(
        task_dir, inputs_dir=str(inputs), seat_factory=lambda: Seat(vendor), log=lambda m: None,
        poll_seconds=0.0, settle_seconds=0.0, write_pause=0.0, sleep=lambda s: None,
    )  # fmt: skip


def make_first(tmp_path: Path, vendor: Vendor, **spec: Any) -> run_mod.ReassignRun:
    """The task a request queues: it makes the list and writes nothing."""
    jd = make_task(tmp_path / "first", report="reassign", reassign={**SPEC, **spec}, scope={"all": True},
                  request_text="update all cases assigned to Pat Example or Wendy to Dana Newhire")  # fmt: skip
    return task_run(jd, make_inputs(tmp_path / "inputs"), vendor)


def approved_of(plan: dict[str, Any]) -> dict[str, Any]:
    """What the broker freezes from a list (``act_staff_move.payload_of``)."""
    return {"from_ids": plan["from_ids"], "to_id": plan["to_id"], "cases": [c["id"] for c in plan["cases"]],
            "events": plan["events"]["ids"], "seen": plan["seen"]}  # fmt: skip


def make_second(tmp_path: Path, vendor: Vendor, plan: dict[str, Any], **spec: Any) -> run_mod.ReassignRun:
    """The task a yes to ``plan`` queues."""
    jd = make_task(tmp_path / "job", report="reassign", scope={"all": True}, request_text="Yes, go ahead.",
                  reassign={**SPEC, **spec, "approved": approved_of(plan)})  # fmt: skip
    return task_run(jd, tmp_path / "inputs", vendor)


def make_run(tmp_path: Path, vendor: Vendor, **spec: Any) -> run_mod.ReassignRun:
    """The approved move: the first run's list, and a yes to all of it."""
    first = verdict(make_first(tmp_path, vendor, **spec))
    assert first["verdict"] == "held" and first["reason"].startswith("awaiting_go:") and vendor.writes == [], first
    return make_second(tmp_path, vendor, first["plan"], **spec)


def again(tmp_path: Path, r: run_mod.ReassignRun, vendor: Vendor) -> run_mod.ReassignRun:
    return task_run(r.task.task_dir, tmp_path / "inputs", vendor)


def verdict(r: run_mod.ReassignRun) -> dict[str, Any]:
    return json.loads(r.run().to_json())


def assignees(v: Vendor, t: str) -> list[str]:
    return [a["id"] for a in v.w["tasks"][t]["assignees"]]


def attendees(v: Vendor, e: str) -> list[str]:
    return [a["id"] for a in v.w["events"][e]["attendees"]]


def assisting(v: Vendor, m: str) -> str:
    return v.w["matters"][m][0]["personAssistingStaffId"]
