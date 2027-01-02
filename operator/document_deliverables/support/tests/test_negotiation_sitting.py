"""The negotiation watch's slot through the real kind and the real runner, on a made-up matter: the seat stood in
(its take, plan and writer), the readers stood in (each answers its run from a script), and the seat's own
deciding code (tasks/negotiation/votes.py) deciding. Every fixture is made up.

What is held here: a row is planned only when both readers give the identical entry and code's checks pass on it;
an entry one gives alone, or code rejects, is surfaced, never entered; the planned outcomes are what the seat writer
is given (dry run, then the digest confirmed); a declared stop ends the slot failed with its code and the next
slot runs."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.runs.ports.worker import WorkerReply, WorkTask
from document_deliverables.runs.standins.clock import SystemClock
from document_deliverables.runs.standins.kit import standin_ports
from document_deliverables.support import direct_model, negotiation_sitting, sitting_work_kinds
from document_deliverables.worker import worker_cli

# The seat's deciding code reads the connector's layout of a Negotiation Details tab (pure modules).
_CONNECTOR = str(Path(__file__).resolve().parents[3] / "connectors" / "smokeball")
if _CONNECTOR not in sys.path:
    sys.path.append(_CONNECTOR)

TASK = "01HZZZZZZZZZZZZZZZZZZZNEGO"
NEXT = "01HZZZZZZZZZZZZZZZZZZZNEG2"
MATTER = "24-0007"
OFFER_15 = "After review, Sample Mutual offers $15,000.00 to resolve all claims of your client."
OFFER_TEXT = f"""From: Ann Adjuster <ann.adjuster@samplemutual.example>
To: Pat Lawyer <pat@firmlaw.example>
Date: Mon, 05 Oct 2026 15:12:00 -0700
Subject: Claim EX-0001

Pat,

{OFFER_15}

Ann Adjuster
Sample Mutual
"""
LIEN_LETTER = """Example Law Group
100 Main Street, Phoenix AZ

October 6, 2026

Sample Medical Liens
200 Side Street

Re: our client

Sample Mutual has offered $15,000.00 to resolve the claim; we ask that you reduce your lien.

Pat Lawyer
"""
DEMAND = {
    "row": 1,
    "demand_amount": "100000",
    "demand_date": "2026-09-01",
    "note": "Our demand, per 'Demand.pdf' letter",
}


def matter(matter_id: str, *rows: dict[str, Any]) -> dict[str, Any]:
    """A matter as the seat's plan gives it (plan_by_workspace): its tabs and their rows numbered from 1."""
    tab = {"tab": 1, "name": "Pat Client", "rows": list(rows)}
    return {"matter_id": matter_id, "number": matter_id, "title": "Client v. Example", "seed": False, "tabs": [tab],
            "known": {"other_parties": ["Sample Mutual"], "claim_numbers": ["EX-0001"]}}  # fmt: skip


#: The seat's plan of a slot (plan_by_workspace), in its shape.
PLAN = {
    "ok": True,
    "seen": "5e" * 16,
    "documents": [
        {"file_id": "f-offer", "matter_id": MATTER, "name": "Offer 10-05.eml", "ext": ".eml",
         "saved": "2026-10-05T23:00:00Z", "sha256": "a" * 64, "scan": False, "transcriptions": [], "text": OFFER_TEXT},
        {"file_id": "f-lien", "matter_id": MATTER, "name": "Lien letter.pdf", "ext": ".pdf",
         "saved": "2026-10-06T23:00:00Z", "sha256": "b" * 64, "scan": False, "transcriptions": [], "text": LIEN_LETTER},
    ],
    "matters": [matter(MATTER, DEMAND)],
    "asks": "v5",
    "readers": 2,
    "earlier": [],
    "firm": {"domains": ["firmlaw.example"], "names": ["Example Law Group", "Pat Lawyer"]},
    "not_found": [],
}  # fmt: skip
ENVELOPE = {"kind": "negotiation", "task_id": TASK, "per_job_cap_usd": 10, "monthly_budget_usd": 100}


def offer(doc: int = 1, **kw: Any) -> dict[str, Any]:
    return {"sources": [{"doc": doc, "message": 0}], "sentence": OFFER_15, "side": "theirs", "kind": "offer",
            "amount": 15000, "amount_words": OFFER_15, "limits": False, "date": "2026-10-05", "date_words": "2026-10-05",
            "sent": None, "payer": "Sample Mutual", "about_words": "Claim EX-0001", "tab": 1, "row": None,
            "row_why": "", "answers_row": 1, **kw}  # fmt: skip


#: The lien letter recites the carrier's offer: the firm's own letter to a lienholder, never the carrier's offer.
RECITED = {"sources": [{"doc": 2, "message": 0}], "sentence": "Sample Mutual has offered $15,000.00", "amount": 15000,
           "from_firm": True, "why": "not_between_sides"}  # fmt: skip


def lists(*events: dict[str, Any], aside: Any = (RECITED,)) -> dict[str, Any]:
    """One reader's lists of the plan's matter."""
    return {MATTER: {"events": list(events), "set_aside": list(aside)}}


#: Both readers find the offer and set the lien letter aside.
GOOD = {1: lists(offer()), 2: lists(offer())}


def answer(index: list[dict[str, Any]], said: dict[str, Any]) -> dict[str, Any]:
    """lists.json: every matter of the index, an empty entry for one ``said`` leaves out."""
    empty: dict[str, Any] = {"events": [], "set_aside": []}
    return {"matters": [{"matter": m, **said.get(m, empty)} for m in dict.fromkeys(d["matter"] for d in index)]}


def seat_decides(plan: dict[str, Any], record: dict[str, Any], state: Path) -> list[dict[str, Any]]:
    """What the seat writer's dry run decides on a staged record: its own parser and its own plan of each matter
    (tasks/negotiation/enter_record.py, enter_outcomes.py), on the plan's documents."""
    from tasks.negotiation import enter_outcomes as eo, enter_record, messages, quotes, scan, votes

    fields = enter_record.parse(record, record["job"], {})
    firm = quotes.Firm(frozenset(plan["firm"]["domains"]), tuple(plan["firm"]["names"]))
    reads = {m["matter"]: m["reads"] for m in fields["matters"]}
    sent = {d["file_id"]: d for d in fields["documents"]}
    out: list[dict[str, Any]] = []
    for m in plan["matters"]:
        mid = m["matter_id"]
        held = [d for d in plan["documents"] if d["matter_id"] == mid and d["file_id"] in sent]
        docs = {d["file_id"]: quotes.Doc(d["file_id"], d["name"], d["ext"], d["text"]) for d in held if "text" in d}
        split = {f: messages.split(d.text, d.ext) for f, d in docs.items()}
        tabs = [{"plaintiff_index": t["tab"] - 1, "name": t["name"], "details": "Entered from the letters.",
                 "rows": [{**r, "row": r["row"] - 1} for r in t["rows"]]} for t in m["tabs"]]  # fmt: skip
        seen = scan.Matter({"id": mid}, [{"id": d["file_id"], "name": d["name"], "ext": d["ext"]} for d in held], {})
        ctx = eo.Context(state=state, today="2026-10-07")
        papers = votes.Papers(docs, split, frozenset(docs), tabs, firm)
        got = eo.matter_plan(ctx, seen, [sent[d["file_id"]] for d in held], reads.get(mid) or [], papers)
        out += [{**o, "matter": mid} for o in got["outcomes"]]
    return out


class Seat:
    """The firm's seat, stood in: the kind's ops answered, every call kept in order; its writer decides on a
    dry run (``seat_decides``) and keeps what a confirm would enter."""

    def __init__(self, plan: dict[str, Any] | None = None) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.plan = plan or PLAN
        self.entered: list[dict[str, Any]] = []
        self.decided: list[dict[str, Any]] = []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((op, args))
        if op == "negotiation_plan":
            return json.loads(json.dumps(self.plan))
        if op == "negotiation_enter":
            if args["confirm"] is None:
                self.decided = seat_decides(self.plan, args["record"], Path("/nonexistent"))
                return {"ok": True, "digest": "d" * 64, "plan": "p" * 64, "outcomes": self.decided}
            assert (args["confirm"], args["plan"]) == ("d" * 64, "p" * 64)
            self.entered.append({"record": args["record"], "outcomes": self.decided})
            return {"ok": True}
        return {"ok": True}

    def ops(self) -> list[str]:
        return [op for op, _ in self.calls]


class Readers:
    """The readers behind the worker port: run ``r`` of batch ``b`` writes ``script[r]`` (matter -> its lists), or
    fails when ``script[r]`` is a string."""

    def __init__(self, script: dict[int, Any]) -> None:
        self.script = script
        self.keys: list[str] = []
        self.seen: list[dict[str, str]] = []

    def run(self, idem_key: str, task: WorkTask) -> WorkerReply:
        key = ":".join(idem_key.split(":")[3:-1])
        self.keys.append(key)
        r = int(key.split(":")[1])
        inputs = Path(task["inputs_dir"])
        self.seen.append({p.name: p.read_text() for p in inputs.rglob("*") if p.is_file()})
        said = self.script[r]
        if isinstance(said, str):
            return WorkerReply(ok=False, usage_micros=1_000, error_code=said)
        index = json.loads((inputs / "index.json").read_text())
        out = Path(task["out_dir"]) / "lists.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(answer(index, said)))
        return WorkerReply(ok=True, usage_micros=1_000)


def _work_kind() -> Any:
    return next(work_kind for work_kind in sitting_work_kinds.WORK_KIND_TASKS if work_kind.work_kind == "negotiation")


def _run(tmp: Path, seat: Seat, readers: Readers, task: str = TASK) -> str:
    return _work_kind().run(
        task,
        home=tmp / task,
        seat=seat,
        make_worker=lambda: readers,
        cap_usd=50.0,
        envelope={**ENVELOPE, "task_id": task},
    )


def _entered(seat: Seat) -> list[dict[str, Any]]:
    (record,) = seat.entered
    return record["outcomes"]


def test_an_offer_both_readers_list_is_planned_and_entered_and_the_lien_letter_reciting_it_is_not(
    tmp_path: Path,
) -> None:
    seat, readers = Seat(), Readers(GOOD)
    assert _run(tmp_path, seat, readers) == "delivered"
    (o,) = _entered(seat)  # the lien letter is silent: both set it aside as a letter between other people
    assert (o["file_id"], o["matter"], o["status"]) == ("f-offer", MATTER, "enter")
    assert (o["row"], o["cents"], o["date"]) == (2, 1_500_000, "2026-10-05")
    # Independent runs, each saw the messages split and numbered by the seat's code.
    assert readers.keys == ["read:1:1", "read:2:1"]
    assert all("=== MESSAGE 0 |" in s["doc-1.txt"] for s in readers.seen)
    # The writer was given the staged record (what was read and each reader's lists, never a decision): a dry run,
    # then its digest confirmed.
    assert seat.ops()[:2] == ["negotiation_take", "negotiation_plan"]
    enters = [a["confirm"] for op, a in seat.calls if op == "negotiation_enter"]
    assert enters == [None, "d" * 64]
    record = seat.entered[0]["record"]
    assert set(record) == {"job", "asks", "seen", "cents", "documents", "matters"}
    assert (record["job"], record["asks"]) == (TASK, "v5")
    assert record["documents"] == [
        {"file_id": "f-offer", "sha256": "a" * 64},
        {"file_id": "f-lien", "sha256": "b" * 64},
    ]
    ((mid, reads),) = [(m["matter"], m["reads"]) for m in record["matters"]]
    assert mid == MATTER and len(reads) == 2
    assert reads[0]["events"] == [offer(sources=[{"file": "f-offer", "message": 0}])]
    assert not (tmp_path / TASK / "inputs").exists()  # what was laid out left the workspace


def test_a_document_the_seat_could_not_read_goes_back_failed_and_is_never_read(tmp_path: Path) -> None:
    lost = {
        "file_id": "f-lost",
        "matter_id": MATTER,
        "name": "Scan.pdf",
        "ext": ".pdf",
        "saved": "x",
        "unreadable": "no_text",
    }
    seat, readers = (
        Seat({**PLAN, "documents": [*PLAN["documents"], lost]}),
        Readers(GOOD),
    )
    assert _run(tmp_path, seat, readers) == "delivered"
    assert all("doc-3.txt" not in seen for seen in readers.seen)  # two documents read, the lost one not
    (staged,) = seat.entered
    assert staged["record"]["documents"][-1] == {"file_id": "f-lost", "failed": "no_text"}
    assert staged["record"]["seen"] == PLAN["seen"] and staged["record"]["cents"] >= 0


@pytest.mark.parametrize("plan, count", [({"not_read": 4}, 4), ({"not_read": 0}, 0), ({}, 0)])
def test_the_ending_line_says_how_many_papers_the_seat_could_not_read(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    plan: dict[str, int],
    count: int,
) -> None:
    """The whole driver as the workspace starts it; a seat on an earlier release gives no count."""
    from document_deliverables.support import memory_ceiling
    from document_deliverables.coordinator import seat_task
    from document_deliverables.worker import worker_cli
    from document_deliverables.seat.calls import seat_calls

    seat = Seat({**PLAN, **plan})
    monkeypatch.setattr(seat_calls, "RealSeat", lambda *_a, **_k: seat)
    monkeypatch.setattr(worker_cli, "walled", lambda **_k: Readers(GOOD))
    monkeypatch.setattr(memory_ceiling, "guard", lambda _task: None)
    (tmp_path / TASK).mkdir()
    (tmp_path / TASK / "negotiation-envelope.json").write_text(json.dumps(ENVELOPE))
    assert seat_task.main([TASK, "--seat-app", "hermes-example", "--repo", ".", "--home", str(tmp_path)]) == 0
    assert f"WORKRUNNER_END {TASK} delivered not_read={count} second=0" in capsys.readouterr().out


def test_a_matters_tabs_and_earlier_letters_reach_the_readers_and_only_new_ones_the_record(tmp_path: Path) -> None:
    two = {
        **PLAN["matters"][0],
        "tabs": [*matter(MATTER, DEMAND)["tabs"], {"tab": 2, "name": "Sam Client", "rows": []}],
    }
    old = {**PLAN["documents"][1], "file_id": "f-old", "name": "Old offer.pdf"}
    seat = Seat({**PLAN, "documents": PLAN["documents"][:1], "earlier": [old], "matters": [two]})
    readers = Readers({r: lists(offer(tab=2), aside=()) for r in (1, 2)})
    assert _run(tmp_path, seat, readers) == "delivered"
    for seen in readers.seen:
        index = json.loads(seen["index.json"])
        assert index == [
            {"doc": 1, "file": "doc-1.txt", "matter": MATTER},
            {"doc": 2, "file": "doc-2.txt", "matter": MATTER, "earlier": True},
        ]
        (told,) = json.loads(seen["about.json"])["matters"]
        assert told["tabs"] == two["tabs"] and told["clients"] == ["Pat Client", "Sam Client"]
    assert [d["file_id"] for d in seat.entered[0]["record"]["documents"]] == ["f-offer"]
    assert [(o["status"], o["tab"], o["row"]) for o in _entered(seat)] == [("enter", 2, 1)]


def test_both_readers_are_needed_and_one_alone_is_surfaced_never_entered(tmp_path: Path) -> None:
    seat = Seat()
    assert _run(tmp_path, seat, Readers({1: lists(offer()), 2: lists()})) == "delivered"
    assert [(o["file_id"], o["status"]) for o in _entered(seat)] == [("f-offer", "surfaced")]


def test_an_entry_code_rejects_is_surfaced_not_entered(tmp_path: Path) -> None:
    for n, (wrong, why) in enumerate(
        [({"sentence": "Sample Mutual offers fifteen thousand dollars today."}, "not in the message"),
         ({"sources": [{"doc": 1, "message": 7}]}, "names no message"),
         ({"sources": [{"doc": 9, "message": 0}]}, "names no message")]
    ):  # fmt: skip
        seat = Seat()
        assert _run(tmp_path / str(n), seat, Readers({r: lists(offer(**wrong)) for r in (1, 2)})) == "delivered"
        got = _entered(seat)
        assert got and all(o["status"] == "surfaced" for o in got) and why in got[0]["reason"] and len(got) == 1, got


def test_a_declared_stop_ends_the_slot_failed_and_the_next_slot_runs(tmp_path: Path) -> None:
    seat = Seat()
    failing = Readers({1: "agent_failed", 2: lists(offer())})
    assert _run(tmp_path, seat, failing) == "could_not_work_failed"
    ends = [a for op, a in seat.calls if op == "negotiation_end"]
    assert [(a["task"], a["code"]) for a in ends] == [(TASK, "work_failed")]
    assert seat.entered == [] and "negotiation_enter" not in seat.ops()  # nothing entered on a stop
    assert "read:2:1" not in failing.keys  # the slot stopped at the failed read
    # The next slot is its own task: it runs, reads and delivers.
    nxt = Seat()
    assert _run(tmp_path, nxt, Readers(GOOD), task=NEXT) == "delivered"
    assert [o["status"] for o in _entered(nxt) if o["file_id"] == "f-offer"] == ["enter"]


class Walled(worker_cli.WalledWorker):
    """The walled worker, its runs the stand-in readers' (no wrapper here)."""

    def __init__(self) -> None:
        super().__init__()
        self.readers = Readers(GOOD)

    metered = True  # type: ignore[assignment]

    def run(self, idem_key: str, task: WorkTask) -> WorkerReply:
        return self.readers.run(idem_key, task)


@pytest.mark.parametrize("answer", [1, FileNotFoundError(), subprocess.TimeoutExpired("x", 60)])
def test_without_direct_calls_no_read_runs_on_a_wall_whose_canary_has_not_passed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answer: Any
) -> None:
    """Direct model calls are out, so the slot's reads would be walled agents: they run only on a proven wall."""
    asked: list[list[str]] = []
    says = [answer]

    def wrapper(argv: list[str], **_kw: Any) -> subprocess.CompletedProcess[bytes]:
        asked.append(argv)
        if isinstance(says[0], BaseException):
            raise says[0]
        return subprocess.CompletedProcess(argv, says[0])

    monkeypatch.setattr(worker_cli.subprocess, "run", wrapper)
    monkeypatch.setattr(direct_model, "for_workspace", lambda *_a, **_k: (None, direct_model.route(False, [])))
    seat, worker = Seat(), Walled()
    assert _run(tmp_path, seat, worker) == "could_not_canary_not_passed"
    assert [a["code"] for op, a in seat.calls if op == "negotiation_end"] == ["canary_not_passed"]
    assert worker.readers.keys == [] and seat.entered == []
    assert asked == [[*worker_cli.WALLED_AGENT, "--canary-passed"]]
    says[0] = 0  # the canary passed since: the next slot runs on the walled agents, as before
    nxt, worker = Seat(), Walled()
    assert _run(tmp_path, nxt, worker, task=NEXT) == "delivered" and worker.readers.keys


def test_with_direct_calls_the_canary_is_never_asked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Walled, "proven", lambda _self: pytest.fail("asked"))
    port = standin_ports(tmp_path / "s.db", clock=SystemClock()).model
    monkeypatch.setattr(direct_model, "for_workspace", lambda *_a, **_k: (port, direct_model.route(False, [])))
    assert _run(tmp_path, Seat(), Walled()) == "delivered"


def test_a_read_that_left_nothing_usable_is_run_once_more_under_its_own_key(tmp_path: Path) -> None:
    class Once(Readers):
        def run(self, idem_key: str, task: WorkTask) -> WorkerReply:
            key = ":".join(idem_key.split(":")[3:-1])
            if key == "read:2:1":
                self.keys.append(key)
                return WorkerReply(ok=True, usage_micros=1_000)  # finished, wrote nothing
            return super().run(idem_key, task)

    seat, readers = Seat(), Once(GOOD)
    assert _run(tmp_path, seat, readers) == "delivered"
    assert readers.keys == ["read:1:1", "read:2:1", "read:2:1:again"]


def test_a_slot_with_no_new_documents_still_delivers_so_the_seat_moves_on(tmp_path: Path) -> None:
    seat, readers = Seat({**PLAN, "documents": []}), Readers({})
    assert _run(tmp_path, seat, readers) == "delivered"
    assert readers.keys == [] and _entered(seat) == []


@pytest.mark.parametrize("at", ["dry_run", "confirm"])
def test_a_tab_that_moved_since_the_plan_ends_the_slot_failed_with_nothing_written(tmp_path: Path, at: str) -> None:
    class Moved(Seat):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            if op == "negotiation_enter" and (at == "dry_run" or args["confirm"] is not None):
                self.calls.append((op, args))
                return {"ok": False, "error": "tab_changed"}
            return super().__call__(op, args)

    seat = Moved()
    assert _run(tmp_path, seat, Readers(GOOD)) == "could_not_tab_changed"
    assert [a["code"] for op, a in seat.calls if op == "negotiation_end"] == ["tab_changed"]


@pytest.mark.parametrize(("own", "cap"), [(4, 4_000_000), (25, 10_000_000), (None, 10_000_000)])
def test_the_firms_own_cap_lowers_the_kinds_ten_dollars_and_never_raises_it(
    tmp_path: Path, own: float | None, cap: int
) -> None:
    from document_deliverables.support.work_kind_sitting import WorkKindSitting

    s = WorkKindSitting(_work_kind(), TASK, tmp_path, Seat(), {**ENVELOPE, "per_job_cap_usd": own}, {})
    s.cap_micros = 10_000_000  # the kind's (kind.toml [cost]), as the driver sets it before the check
    assert negotiation_sitting.before_take(s, s.cap_micros) is None and s.cap_micros == cap


# -- the hold-and-check: a dry sitting over the seat's held documents -------------------------------------------


def held_plan() -> dict[str, Any]:
    """The seat's held set: the offer and the lien letter on one matter, and 19 letters on another, saved later."""
    other = [
        {**PLAN["documents"][1], "file_id": f"g-{n:02d}", "matter_id": "24-0099", "saved": f"2026-10-07T{n:02d}:00:00Z"}
        for n in range(19)
    ]
    return {**PLAN, "documents": [*PLAN["documents"], *other], "matters": [*PLAN["matters"], matter("24-0099")]}


class HeldSeat(Seat):
    """A seat whose plan answers the held set as ids alone (``--held --ids-only``: no document fetched), and
    exactly the documents a slot names (``--files``)."""

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "negotiation_plan" and args.get("held"):
            self.calls.append((op, args))
            held = [
                {"file_id": d["file_id"], "matter_id": d["matter_id"], "held": True} for d in self.plan["documents"]
            ]
            return {"ok": True, "held": held, "max_docs": 20}
        if op == "negotiation_plan" and args.get("files") is not None:
            self.calls.append((op, args))
            docs = [d for f in args["files"] for d in self.plan["documents"] if d["file_id"] == f]
            return json.loads(json.dumps({**self.plan, "documents": docs}))
        return super().__call__(op, args)

    def plan_reads(self) -> list[dict[str, Any]]:
        return [a for op, a in self.calls if op == "negotiation_plan"]


def test_a_hold_and_check_reads_the_held_set_by_whole_matters_and_writes_nothing(tmp_path: Path) -> None:
    from document_deliverables.support import dry_sitting, negotiation_check

    seat = HeldSeat(held_plan())
    out = tmp_path / "out"
    dry = dry_sitting.DrySeat(seat, out, layout={"TASKS_PYTHON": "/py"})
    readers = Readers(GOOD)
    check = negotiation_check.hold_and_check(dry, out, lambda: readers, cap_usd=50.0)
    # 21 documents: the first matter's two, then the other matter's 19 in a slot of their own (never split).
    slots = json.loads((out / "slots.json").read_text())
    assert [len(s["files"]) for s in slots] == [2, 19] and slots[0]["files"] == ["f-offer", "f-lien"]
    assert [s["ending"] for s in slots] == ["delivered", "delivered"] and check["documents"] == 21
    # outcomes.json: every slot's dry-run outcomes as the seat's writer decided them, in slot order.
    outcomes = json.loads((out / "outcomes.json").read_text())
    assert [(o["file_id"], o["status"]) for o in outcomes if o["status"] == "enter"] == [("f-offer", "enter")]
    assert outcomes[0]["file_id"] == "f-offer" and {o["file_id"] for o in outcomes[2:]} <= {
        f"g-{n:02d}" for n in range(19)
    }
    # The held set was read as ids alone, then each slot planned only its own documents: no call read more.
    reads = seat.plan_reads()
    assert reads[0].get("held") is True and all(len(a["files"]) <= 20 for a in reads[1:]) and len(reads) == 3
    # The seat was read (the plan, the writer's dry run) and never written: every write logged as its command.
    assert {op for op, _ in seat.calls} == {"negotiation_plan", "negotiation_enter"}
    assert all(a["confirm"] is None for op, a in seat.calls if op == "negotiation_enter") and seat.entered == []
    writes = (out / "seat-writes.log").read_text().splitlines()
    assert writes[0] == "/py -m tasks.negotiation.workspace_task take dry-sitting-negotiation-1 --by workrunner"
    assert any("tasks.negotiation.enter_by_workspace" in w and "--confirm" in w for w in writes)


def test_whole_matters_fill_a_slot_to_twenty_and_a_larger_matter_is_never_split() -> None:
    from document_deliverables.support.negotiation_check import slots_of

    def docs(m: str, n: int, day: int) -> list[dict[str, Any]]:
        return [{"file_id": f"{m}-{i:02d}", "matter_id": m, "saved": f"2026-10-{day:02d}T{i:02d}"} for i in range(n)]

    got = slots_of([*docs("c", 3, 3), *docs("a", 12, 1), *docs("b", 9, 2), *docs("d", 25, 4)])
    assert [len(s) for s in got] == [12, 12, 25]  # a; b and c together; d alone, whole
    assert got[1][:9] == [f"b-{i:02d}" for i in range(9)] and got[1][9:] == [f"c-{i:02d}" for i in range(3)]


@pytest.mark.parametrize("stamp", [{}, {"limits": "proceed"}])
def test_past_the_firms_cap_the_slot_goes_on_only_under_the_seats_limits_proceed(tmp_path: Path, stamp: dict) -> None:
    """The Captain, 2026-12-08: "we are lifting all of the limits for now. track them so we can price/charge
    for them." Two reads of $0.001 against a $0.001 cap: the queue file's ``limits: proceed`` lets the slot
    go on to its delivery; without it the slot stops at the cap. Either way its cap goes on its row."""
    seat, readers = Seat(), Readers(GOOD)
    env = {**ENVELOPE, "per_job_cap_usd": 0.001, **stamp}
    end = _work_kind().run(
        TASK, home=tmp_path / TASK, seat=seat, make_worker=lambda: readers, cap_usd=50.0, envelope=env
    )
    measured = [(a["work_kind"], a["task"], a["limits"]) for op, a in seat.calls if op == "measures"]
    assert measured == [("negotiation", TASK, {"cap_cents": 0})]  # $0.001, in whole cents
    if stamp:
        assert end == "delivered" and len(readers.keys) == 2
    else:
        assert end != "delivered"


def test_a_held_set_past_one_slot_is_paged_from_ids_alone_never_fetched_whole() -> None:
    """25 held documents on 25 matters: the ids read once, then two slots of at most the seat's max_docs, each
    planning only its own documents (2026-12-13: the held set fetched whole ran past the 900 s seat call)."""
    from document_deliverables.support import negotiation_check

    held = [{"file_id": f"h-{n:02d}", "matter_id": f"m-{n:02d}", "held": True} for n in range(25)]

    class Dry:
        def __init__(self) -> None:
            self.asked: list[tuple[str, dict[str, Any]]] = []

        def inner(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            self.asked.append((op, args))
            return {"ok": True, "held": held, "max_docs": 20}

    dry = Dry()
    slots = negotiation_check.held_slots(dry, None)
    assert [len(s) for s in slots] == [20, 5] and sum(slots, []) == [h["file_id"] for h in held]
    assert dry.asked == [("negotiation_plan", {"task": negotiation_check.SYNTHETIC, "held": True})]


def test_held_ids_page_by_whole_matters_by_the_seats_own_max_docs_and_unknown_matters_go_together() -> None:
    from document_deliverables.support.negotiation_check import slots_of

    rows = [{"file_id": f"a{n}", "matter_id": "ma"} for n in range(7)]
    rows += [{"file_id": f"b{n}", "matter_id": "mb"} for n in range(8)]
    rows += [{"file_id": f"u{n}", "matter_id": ""} for n in range(4)]
    rows += [{"file_id": f"c{n}", "matter_id": "mc"} for n in range(10)]
    got = slots_of(rows, 15)
    assert [len(s) for s in got] == [15, 14]  # a+b; the four no matter is known for, with c
    assert got[0] == [f"a{n}" for n in range(7)] + [f"b{n}" for n in range(8)]  # the state's order kept
    assert slots_of(rows, 10) == [[f"a{n}" for n in range(7)], [f"b{n}" for n in range(8)],
                                  [f"u{n}" for n in range(4)], [f"c{n}" for n in range(10)]]  # fmt: skip


def test_the_capped_rehearsal_plans_exactly_the_files_named_and_runs_the_kind_on_the_stub(tmp_path: Path) -> None:
    """``--dry --negotiation --files``: no held set read, no task home needed; the slot plans exactly the files
    named and the real kind runs on the stub worker, with no paid path open."""
    from document_deliverables.support import dry_sitting

    seat = HeldSeat()
    out = tmp_path / "out"
    a = dry_sitting.build_parser().parse_args(
        ["--dry", "--seat-app", "hermes-example", "--repo", str(tmp_path), "--out", str(out),
         "--negotiation", "--files", "f-lien,f-offer"]
    )  # fmt: skip
    assert a.worker == "stub"
    line = dry_sitting.run_with_worker(a, seat)
    assert seat.plan_reads() == [{"task": "dry-sitting-negotiation-1", "files": ["f-lien", "f-offer"]}]
    (slot,) = line["check"]["slots"]
    assert slot["files"] == ["f-lien", "f-offer"] and "stub" in line and seat.entered == []
    assert (out / "home" / "slot-1").is_dir() and (out / "slots.json").is_file()


@pytest.mark.parametrize("files", ["", ",".join(f"x{n}" for n in range(21))])
def test_the_capped_rehearsal_refuses_no_files_and_more_than_one_slot(files: str) -> None:
    from document_deliverables.support import negotiation_check

    with pytest.raises(SystemExit):
        negotiation_check.given_slots(files.split(","))


# -- a plan read that fails: the slot never stays waiting (it would refuse every later slot) ---------------------


class PlanFails(Seat):
    """A seat whose plan read answers ``error`` (as seat_negotiation ``op_negotiation_plan`` does)."""

    def __init__(self, error: str) -> None:
        super().__init__()
        self.error = error

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "negotiation_plan":
            self.calls.append((op, args))
            return {"ok": False, "error": self.error}
        return super().__call__(op, args)


def test_a_plan_read_that_timed_out_ends_the_slot_failed_and_the_next_slot_reads_again(tmp_path: Path) -> None:
    """2026-12-13: the plan read past the 900 s seat-call wait gave the slot back to wait and held its claim
    for SMD; a waiting slot refuses every later slot ("already underway"), so the watch stopped until a
    person stepped in. Now the slot's row ends failed with the read's code, nothing read or entered, and the
    claim ends ``next_slot:``: the slot is over, and the next one reads again."""
    seat = PlanFails("timeout_expired")
    end = _run(tmp_path, seat, Readers({1: {}, 2: {}}))
    assert end == "next_slot:plan_timeout_expired"
    assert [(a["task"], a["code"]) for op, a in seat.calls if op == "negotiation_end"] == [
        (TASK, "plan_timeout_expired")
    ]
    assert "negotiation_release" not in seat.ops() and "negotiation_enter" not in seat.ops()


@pytest.mark.parametrize("code", ["no_envelope", "not_waiting", "no_job", "no_lane", "bad_by", "refused"])
def test_a_refused_plan_read_ends_the_slot_failed_with_its_fixed_code_and_is_held(tmp_path: Path, code: str) -> None:
    """A refusal is the seat saying no, not a wait: the claim is held for SMD with the refusal's fixed code
    (never ``plan_plan_exit_2``), and the slot's row ends failed so the kind's next slot is not refused."""
    seat = PlanFails(f"refused:{code}")
    end = _run(tmp_path, seat, Readers({1: {}, 2: {}}))
    assert end == f"could_not_plan_refused:{code}" and "exit" not in end
    assert [a["code"] for op, a in seat.calls if op == "negotiation_end"] == [f"plan_refused_{code}"]
    assert "negotiation_release" not in seat.ops()


def test_a_read_that_only_timed_out_is_a_wait_and_any_other_failure_keeps_its_code() -> None:
    from document_deliverables.support import sitting

    assert sitting.read_ending("envelope", "timeout_expired") == "continue:envelope_timeout_expired"
    assert sitting.read_ending("facts", "timeout_expired") == "continue:facts_timeout_expired"
    assert sitting.read_ending("plan", "refused:no_envelope") == "plan_refused:no_envelope"
    # a read that never reached the seat is the same wait (seat_errors ``unreachable``, 2026-12-14)
    assert sitting.read_ending("listing", "seat_unreachable:no_answer") == "continue:listing_seat_unreachable_no_answer"
    assert sitting.read_ending("listing", "refused:no_job") == "listing_refused:no_job"


class PlanAndEndFail(PlanFails):
    """The plan read times out, and so does the slot's end write (the review's probe, 2026-12-13)."""

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "negotiation_end":
            self.calls.append((op, args))
            return {"ok": False, "error": "timeout_expired"}
        return super().__call__(op, args)


def test_a_slot_whose_end_write_failed_after_a_timed_out_plan_is_held_not_next_slot(tmp_path: Path) -> None:
    """The row the end write did not reach stays running: every later slot is refused and no claim follows to
    reach the three-in-a-row hold, so a quiet next_slot would stop the watch with nobody told."""
    seat = PlanAndEndFail("timeout_expired")
    end = _run(tmp_path, seat, Readers({1: {}, 2: {}}))
    assert end == "could_not_end:plan_timeout_expired"
    assert "negotiation_release" not in seat.ops() and "negotiation_enter" not in seat.ops()


class SeatRestarting(PlanFails):
    """The seat restarting for a release through the slot's whole restart wait (2026-12-14): the plan read and
    the end write each answer as seat_calls does once its wait is spent, a code ``seat_errors.unreachable``
    names. ``end_error`` None is the seat back by the end write; a refusal is the seat back and saying no."""

    UNREACHED = "seat_unreachable:no_negotiation_plan_from_the_seat_now"

    def __init__(self, end_error: str | None = "seat_unreachable:no_end_answer_from_the_seat") -> None:
        super().__init__(self.UNREACHED)
        self.end_error = end_error

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "negotiation_end" and self.end_error:
            self.calls.append((op, args))
            return {"ok": False, "error": self.end_error}
        return super().__call__(op, args)


def test_a_slot_whose_seat_stayed_out_of_reach_ends_seat_unreachable_and_its_attempt_two_delivers(
    tmp_path: Path,
) -> None:
    """Before: ``could_not_end:plan_seat_unreachable_...``, held and mailed, the work to a person. Now the ending
    names the seat out of reach (bin/ops-coordinator-take's RERUN makes it attempt 2, nothing filed), nothing was
    entered or released, and attempt 2 on the same home, the seat back, delivers the slot."""
    down = SeatRestarting()
    end = _run(tmp_path, down, Readers({1: {}, 2: {}}))
    assert end.startswith("seat_unreachable:plan_seat_unreachable_no_negotiation_plan")
    assert "negotiation_enter" not in down.ops() and "negotiation_release" not in down.ops()
    back = Seat()
    assert _run(tmp_path, back, Readers(GOOD)) == "delivered"
    assert [o["status"] for o in _entered(back) if o["file_id"] == "f-offer"] == ["enter"]


def test_a_slot_whose_plan_read_missed_the_seat_but_whose_end_landed_goes_to_the_next_slot(tmp_path: Path) -> None:
    """The seat back by the end write: the row ended failed, the claim done, the next slot reads the same
    documents again, as a timed-out read already ended."""
    seat = SeatRestarting(end_error=None)
    end = _run(tmp_path, seat, Readers({1: {}, 2: {}}))
    assert end == "next_slot:plan_seat_unreachable_no_negotiation_plan_from_the_seat_now"


def test_a_slot_whose_end_write_the_seat_refused_is_held_as_before(tmp_path: Path) -> None:
    """The seat reached and saying no to the end write is not a restart: ``could_not_end:``, held and mailed."""
    seat = SeatRestarting(end_error="end_refused")
    end = _run(tmp_path, seat, Readers({1: {}, 2: {}}))
    assert end.startswith("could_not_end:plan_seat_unreachable")


# -- what the seat knows reaches the readers, and a seat on an earlier release --------------------------------


def test_the_readers_are_shown_only_the_matters_they_read_a_document_of() -> None:
    other = {**PLAN["matters"][0], "matter_id": "m-none"}
    unread = {**PLAN["matters"][0], "matter_id": "m-unread"}
    failed = {"file_id": "x", "matter_id": "m-unread", "unreadable": "fetch_failed"}
    plan = {**PLAN, "matters": [*PLAN["matters"], other, unread], "documents": [*PLAN["documents"], failed]}
    assert [m["matter"] for m in negotiation_sitting.about_of(plan)["matters"]] == [MATTER]


def test_the_readers_are_shown_the_firm_and_what_is_known_of_each_matter(tmp_path: Path) -> None:
    readers = Readers(GOOD)
    assert _run(tmp_path, Seat(), readers) == "delivered"
    for seen in readers.seen:
        assert json.loads(seen["about.json"]) == {
            "firm": PLAN["firm"],
            "matters": [
                {
                    "matter": MATTER, "number": MATTER, "title": "Client v. Example", "clients": ["Pat Client"],
                    "other_parties": ["Sample Mutual"], "claim_numbers": ["EX-0001"],
                    "tabs": PLAN["matters"][0]["tabs"],
                }
            ],
        }  # fmt: skip


@pytest.mark.parametrize("asks", [None, "v4", "v6"])
def test_a_seat_on_another_release_is_never_read_for_and_the_next_slot_reads(tmp_path: Path, asks: Any) -> None:
    """The workspace and the seat updated minutes apart: nothing is paid for a record the seat would not decide on."""
    seat, readers = Seat({**PLAN, "asks": asks}), Readers(GOOD)
    assert _run(tmp_path, seat, readers) == "could_not_work_failed"
    assert readers.keys == [] and seat.entered == []


# -- saved answers through the seat's own code -------------------------------------------------------------------


def _saved_case(tmp_path: Path, *answers: dict[str, Any]) -> Path:
    from packs.law_ca.negotiation import batches, task

    laid = negotiation_sitting.laid_out(PLAN)
    (only,) = batches.matters_of(laid["documents"])
    (batch,) = batches.calls_of(only, 1_000_000)
    index, case = [e for e, _t in batch], tmp_path / "case-1"
    (case / "inputs").mkdir(parents=True)
    for name, text in (
        ("index.json", json.dumps(task._shown(index))), ("about.json", json.dumps(laid["about"])), *((e["file"], t) for e, t in batch)
    ):  # fmt: skip
        (case / "inputs" / name).write_text(text)
    for n, said in enumerate(answers, start=1):
        (case / f"reader-{n}").mkdir()
        (case / f"reader-{n}" / "lists.json").write_text(json.dumps(answer(index, said)))
    return tmp_path


def test_saved_answers_are_held_to_the_seats_code_and_the_keys_and_nothing_is_written(
    tmp_path: Path, capsys: Any
) -> None:
    from document_deliverables.support import negotiation_check

    folder = _saved_case(tmp_path, lists(offer()), lists(offer()))
    keys = {
        MATTER: {"events": [{"side": "theirs", "amount": 15000, "date": "2026-10-05", "row": None}], "question": False}
    }
    (tmp_path / "keys.json").write_text(json.dumps(keys))
    before = sorted(folder.rglob("*"))
    assert negotiation_check.main([str(folder), "--keys", str(tmp_path / "keys.json"), "--text"]) == 0
    one, total = (json.loads(x) for x in capsys.readouterr().out.splitlines())
    assert [(o["tab"], o["row"], o["cents"]) for o in one["enter"]] == [(1, 2, 1_500_000)] and one["questions"] == []
    assert "$15,000" in one["emails"][0] and one["score"]["right"] == 1
    assert (total["total"]["right"], total["total"]["question_right"]) == (1, 1) and not total["total"].get("wrong")
    assert sorted(folder.rglob("*")) == before


def test_three_saved_answers_are_checked_two_at_a_time_and_a_miss_is_counted(tmp_path: Path) -> None:
    from document_deliverables.support import negotiation_check

    folder = _saved_case(tmp_path, lists(offer()), lists(offer()), lists())
    keys = {"case-1": {"events": [{"amount": 15000, "row": None}]}}
    *lines, total = negotiation_check.check(folder, keys)
    assert [len(x["enter"]) for x in lines] == [1, 0, 0] and [x["score"].get("missed", 0) for x in lines] == [0, 1, 1]
    assert total["total"]["matters_asked"] == 2
    with pytest.raises(SystemExit):
        negotiation_check.check(_saved_case(tmp_path / "one", lists()), {})


def test_a_saved_answer_the_task_would_not_take_is_said_and_left_out(tmp_path: Path) -> None:
    from document_deliverables.support import negotiation_check

    case = _saved_case(tmp_path, lists(offer()), lists(offer()), lists()) / "case-1"
    (case / "reader-3" / "lists.json").write_text("not lists")
    bad, one, total = negotiation_check.check(tmp_path, {})
    assert bad["unusable"] == "reader-3/lists.json" and total["total"]["unusable"] == 1
    assert [(o["row"], o["files"]) for o in one["enter"]] == [(2, ["doc-1"])]


def test_a_saved_scan_with_no_text_is_held_by_the_check_as_the_seat_holds_it(tmp_path: Path) -> None:
    from document_deliverables.support import negotiation_check

    case = _saved_case(tmp_path, lists(), lists()) / "case-1"
    (case / "inputs" / "doc-1.txt").write_text("")
    one, _total = negotiation_check.check(tmp_path, {})
    assert ["a page or attachment has no readable text"] == [q["reason"] for q in one["questions"]]
