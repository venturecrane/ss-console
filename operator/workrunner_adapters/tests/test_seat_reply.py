"""A reply's own discovery job on the real runner: a reply that asks nothing new costs only its reply reads, and a
change is handed back to the revision once (routing amendment of #4611; workrunner_adapters/seat_reply.py).

Every name, matter and paper is invented.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from workrunner_adapters import seat_job
from workrunner_adapters.tests import test_seat_job_planned as planned
from workrunner_adapters.worker_cli import CliWorker

DELIVERED = "01HXXXXXXXXXXXXXXXXXXXXXXX"
FILES = {
    "special_interrogatories": "Plaintiff's Special Interrogatories, Set One - ALPHA EXAMPLE CORP (driver).docx",
    "requests_for_admission": "Plaintiff's Requests for Admission, Set One - ALPHA EXAMPLE CORP (driver).docx",
}
FACTS = {
    "delivered": [{"name": n, "set_type": st, "party": "p1"} for st, n in FILES.items()],
    "parties": [{"id": "p1", "name_as_printed": "ALPHA EXAMPLE CORP", "role": None, "roles": []}],
}
FAKE = planned.FAKE.replace(
    'if "second.json" in task:',
    'if "reply_read.json" in task:\n'
    '    with (state / "replies.txt").open("a") as r:\n'
    '        r.write("reply\\n")\n'
    '    (out / "reply_read.json").write_text(os.environ["FAKE_REPLY"])\n'
    'elif "second.json" in task:',
)


class ReplySeat(planned.PlannedSeat):
    """The planned seat, its queued job a reply's own: the delivery it replied to and code's facts."""

    def __init__(self, ask: str) -> None:
        super().__init__(ask)
        self.handed: list[dict[str, Any]] = []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "hand_back":
            self.ops.append(op)
            self.handed.append(args)
            return {"ok": True, "job_id": "01HZZZZZZZZZZZZZZZZZZZZZZZ"}
        got = super().__call__(op, args)
        if op == "envelope":
            got["job"] = {**got["job"], "reply_of": DELIVERED, "reply_facts": FACTS}
        return got


def _cells(made: dict[str, str] | None = None) -> list[dict[str, Any]]:
    made = made or {}
    return [
        {"party": "ALPHA EXAMPLE CORP", "set": st, "state": "made" if st in made else "not_made",
         "basis": "named" if st in made else "not_asked", "quotes": [made[st]] if st in made else [],
         "ref": 0 if st in made else None}
        for st in planned.SET_TYPES
    ]  # fmt: skip


def _run(tmp: Path, seat: ReplySeat, reply: dict[str, Any]) -> str:
    tmp.mkdir(parents=True, exist_ok=True)
    (tmp / "fake.py").write_text(FAKE)
    os.environ["FAKE_REPLY"] = json.dumps(reply)
    # The papers read of a reply job reads the reply as its request: its scope quote is the reply's own words.
    scope = {"parties": "all", "set_types": [], "quote": seat.ask, "stated_count": None}
    os.environ["FAKE_ORDER_READ"] = json.dumps(planned._read(scope=scope))
    for key in ("FAKE_SETS", "FAKE_SETS_ANSWER", "FAKE_DISMISSAL"):
        os.environ[key] = ""
    try:
        return seat_job.run_job(planned.JOB, home_root=tmp / "workrunner", seat=seat,
                                make_worker=lambda: CliWorker(f"{sys.executable} {tmp / 'fake.py'} {tmp}"), cap_usd=20.0)  # fmt: skip
    finally:
        for key in ("FAKE_REPLY", "FAKE_ORDER_READ", "FAKE_SETS", "FAKE_SETS_ANSWER", "FAKE_DISMISSAL"):
            del os.environ[key]


def _runs(tmp: Path, name: str) -> int:
    path = tmp / name
    return len(path.read_text().splitlines()) if path.exists() else 0


def test_a_misrouted_reply_costs_only_the_reply_step(tmp_path: Path) -> None:
    """ "Hold off on the RFPs for now." went through the first cut (it names a set); both reads say it asks for
    nothing. The job ends quietly: only the two reply reads ran, no library question, no pick, no papers read, no
    question, no hold, nothing filed or sent, no hand-back. FALSIFIERS: put the reply step after library or order
    and the pick runs; drop seat_reply.after and the job goes on to deliver nothing ("nothing_filed")."""
    ask = "Hold off on the RFPs for now."
    refused = _cells()
    refused[2] = {**refused[2], "basis": "refused", "quotes": [ask]}
    seat = ReplySeat(ask)
    end = _run(tmp_path, seat, {"refs": [], "cells": refused, "passing": [], "changes": [], "others": []})
    assert end == "reply_not_a_request", end
    assert _runs(tmp_path, "replies.txt") == 2 and _runs(tmp_path, "runs.txt") == 2
    assert not seat.asked and not seat.filed and not seat.delivered and not seat.handed
    assert "stop" in seat.ops and "deliver:dry" not in seat.ops


def test_a_change_only_reply_is_handed_back_once_with_its_own_words(tmp_path: Path) -> None:
    ask = "Please trim the special interrogatories to 35."
    change = {"quote": ask, "target": FILES["special_interrogatories"]}
    seat = ReplySeat(ask)
    read = {"refs": [], "cells": _cells(), "passing": [], "changes": [change], "others": []}
    assert _run(tmp_path, seat, read) == "reply_revision"
    assert [(h["job"], h["revise_of"], h["words"]) for h in seat.handed] == [(planned.JOB, DELIVERED, ask)]
    again = ReplySeat(ask)
    _run(tmp_path, again, read)
    assert again.handed == []  # a later sitting never hands the same reply back twice


def test_a_mixed_reply_hands_back_only_the_change_and_makes_only_the_new_set(tmp_path: Path) -> None:
    """R6: "Fix RFA 5. Also prepare FROGs for him." The revision gets "Fix RFA 5." alone; the job's own lines hold
    the FROGs only, never an RFA set."""
    ask = "Fix RFA 5. Also prepare FROGs for him."
    seat = ReplySeat(ask)
    read = {"refs": [{"quote": "for him", "parties": "all"}], "passing": [], "others": [],
            "cells": _cells({"form_interrogatories": "Also prepare FROGs for him."}),
            "changes": [{"quote": "Fix RFA 5.", "target": FILES["requests_for_admission"]}]}  # fmt: skip
    end = _run(tmp_path, seat, read)
    assert end == "asked_firm:form_example_needed", end
    assert [h["words"] for h in seat.handed] == ["Fix RFA 5."]
    assert not any("Admission" in f for f in seat.filed)
    # The order's one line: the FROGs, for the party the reply names (its facts id is not the order's: matched by
    # its printed name), and no other set for anyone. The library holds no served form, so the forms step asks.
    lines, parties = _order(tmp_path)
    assert [(ln["set_type"], parties[ln["to_party"]]) for ln in lines] == [
        ("form_interrogatories", "ALPHA EXAMPLE CORP")
    ]


def _order(tmp: Path) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """The order step's saved result: its lines, and each planned party's printed name by its order id."""
    import sqlite3

    (db,) = list((tmp / "workrunner").rglob("state.db"))
    conn = sqlite3.connect(db)
    (raw,) = conn.execute("SELECT result_json FROM step_results WHERE step = 'order'").fetchone()
    conn.close()
    made = json.loads(raw)
    return made["lines"], {p["id"]: p["name_as_printed"] for p in made["parties"]}
