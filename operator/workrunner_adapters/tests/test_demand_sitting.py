"""A demand taken by the firm's workspace through the real lay-out, the real kind and the real runner, on a
made-up matter: the seat stood in (its take, its inputs, the lane's pull over a saved folder, the library, the
filing and the lane's recorder), the agent runs stood in (each answers its run from what it was given).
Every name, number and sentence is invented.

What is held here: a demand with TWO providers' bills (a variation the build was not made from: the kind's
own tests carry one) is filed with its gap audit on the matter and recorded by the lane's own recorder (dry
run, then its digest confirmed), its cap the firm's own setting; a demand whose variant has no example in the
firm's library asks the firm once in its thread before any paid run, asks again on no later sitting, and goes
on when the example arrives; a dry sitting drives a saved demand end to end and writes nothing to the seat.

Needs the jobs runner's demand code and its PDF reader: it runs in the jobs venv (the workflow's jobs-venv
list), and skips where they are not installed."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest

# The jobs runner's own test kit (a made-up firm's demand settings, a PDF with a text layer).
_KIT = str(Path(__file__).resolve().parents[2] / "runners" / "jobs" / "tests")
if _KIT not in sys.path:
    sys.path.append(_KIT)

pytest.importorskip("jobs.demand.workspace_layout", reason="the jobs runner's demand code is not installed here")
pytest.importorskip(
    "docx", reason="python-docx is the jobs venv's (the substrate venv may still see the runner on sys.path)"
)
demand_testkit = pytest.importorskip("demand_testkit", reason="the jobs runner's test kit is not on the path")

from jobs.demand import firm as firm_mod, workspace_layout  # noqa: E402 - imported after the skip above, which needs the jobs runner
from jobs_testkit import make_pdf  # noqa: E402 - imported after the skip above, which needs the jobs runner

from packs.law_ca.demand import fill  # noqa: E402 - imported after the skip above, which needs the jobs runner
from packs.law_ca.tests import demand_support as ds  # noqa: E402 - imported after the skip above, which needs the jobs runner
from workrunner.core import store  # noqa: E402 - imported after the skip above, which needs the jobs runner
from workrunner.ports.worker import WorkerReply, WorkTask  # noqa: E402 - imported after the skip above, which needs the jobs runner
from workrunner_adapters import demand_ask, dry_sitting, sitting_lanes  # noqa: E402 - imported after the skip above, which needs the jobs runner

JOB = "01HZZZZZZZZZZZZZZZZZZZDEMA"
MATTER_ID = "0f0e0d0c-0b0a-4909-8807-060504030201"
CARRIER = "Dear Counsel:\nRe: our insured Beta Driver.\nClaim number CLM-0001.\nWe have your letter."
BILLS = {
    "Medical/Example Imaging/Imaging bill.pdf": ("Example Imaging Center", "01/05/2026", "$1,200.00"),
    "Medical/Example Spine/Spine bill.pdf": ("Example Spine Group", "02/01/2026", "$800.00"),
}
ENVELOPE = {
    "matter": {"id": MATTER_ID, "number": "100001"}, "file_to": None, "requested_by": "pat@firm.example",
    "request_ref": "<req-0001@mail.firm.example>", "request_text": "Please prepare the gap audit and a demand.",
    "deliverables": ["gap_audit", "demand"], "job_id": JOB, "kind": "demand",
}  # fmt: skip
FACTS = {
    "matter_number": "100001", "client_name": "Alpha Example", "responsible_attorney": "Example Lawyer",
    "defense_counsel": [], "client_emails": ["client@mail.example"], "insurer": "Example Mutual",
    "date_of_loss": "01/15/2026", "signer": "Example Attorney", "medicals": [], "errors": [],
}  # fmt: skip
CAP_USD = 12.5  # the firm's own setting, as the seat's inputs give it: never a figure in the driver


def bill_text(provider: str, when: str, amount: str) -> str:
    return f"{provider} itemized statement.\nDate of service {when}\nAmount billed {amount}\n"


def saved_matter(tmp: Path) -> Path:
    src = tmp / "saved-matter"
    files = {rel: make_pdf([bill_text(*b)]) for rel, b in BILLS.items()}
    files["Correspondence/Carrier letter.pdf"] = make_pdf([CARRIER])
    for rel, data in files.items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_bytes(data)
    return src


class Seat:
    """The firm's seat, stood in: the lane's ops answered and kept in order; its library holds only the
    ``slots`` given; its filing keeps each document's bytes; its recorder reads the filings back."""

    def __init__(self, tmp: Path, slots: tuple[str, ...] = ("demand_letter.pre_suit",), facts: dict | None = None):
        self.tmp, self.slots, self.facts = tmp, set(slots), facts or FACTS
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.firm = demand_testkit.make_inputs(tmp / "firm-on-seat")
        self.matter = saved_matter(tmp)
        self.files: dict[str, dict[str, Any]] = {}
        self.recorded: list[list[str]] | None = None

    def ops(self) -> list[str]:
        return [op for op, _ in self.calls]

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((op, args))
        handler = getattr(self, f"op_{op}", None)
        if handler is None and op.endswith("envelope"):
            return {"ok": False, "error": "not_queued"}  # another lane's queue: not this job
        return handler(**args) if handler else {"ok": True}

    def op_demand_inputs(self, job: str, dry: bool = False) -> dict[str, Any]:
        firm = {
            p.relative_to(self.firm).as_posix(): base64.b64encode(p.read_bytes()).decode()
            for p in self.firm.rglob("*")
            if p.is_file()
        }
        limits = {"cap_usd": CAP_USD, "monthly_budget_usd": 500.0, "month_cents_used": 0, "allowance_remaining": 3}
        return {"ok": True, "job_id": job, "facts": self.facts, "firm": firm, "roster": None, "limits": limits}

    def op_demand_pull(self, matter_id: str, firm_dir: str, client_emails: list[str], dest: str) -> dict[str, Any]:
        assert matter_id == MATTER_ID
        workspace_layout.corpus_from_folder(self.matter, Path(dest), firm_mod.load(firm_dir), set(client_emails))
        return {"ok": True}

    def op_library(self, kind: str, base_dir: str, examples_dir: str) -> dict[str, Any]:
        if kind not in self.slots:
            return {"ok": True, "base": 0, "examples": 0}
        (Path(examples_dir) / "example - any set - firm - 1.docx").write_bytes(ds.letter("A demand we sent before."))
        return {"ok": True, "base": 0, "examples": 1}

    def op_matter_attorney(self, matter_id: str, request: str) -> dict[str, Any]:
        return {"ok": True, "whose": {"key": "pat asker", "name": "Pat Asker", "source": "matter"}}

    def op_rules(
        self, kind: str, dest: str, whose: dict[str, Any] | None = None, unread: bool = False
    ) -> dict[str, Any]:
        Path(dest).write_text("1. Write plainly.\n", encoding="utf-8")
        return {"ok": True, "rules": 1}

    def op_file(self, matter_id: str, folder_id: str, folder_name: str, name: str, path: str) -> dict[str, Any]:
        data = Path(path).read_bytes()
        file_id = f"file-{len(self.files) + 1}"
        self.files[file_id] = {"name": name, "folder": folder_id or "folder-1", "matter": matter_id, "data": data}
        sha = hashlib.sha256(data).hexdigest()
        return {
            "ok": True,
            "folder_id": "folder-1",
            "file_id": file_id,
            "name": name,
            "bytes": len(data),
            "sha256": sha,
        }

    def op_demand_deliver(self, job: str, filed: list[list[str]], confirm: str | None) -> dict[str, Any]:
        assert all(f in self.files for f, _role in filed)  # the recorder reads each filing back by its id
        if confirm is None:
            return {"ok": True, "digest": "d" * 16}
        assert confirm == "d" * 16
        self.recorded = [list(f) for f in filed]
        return {"ok": True}

    def op_ask(self, job: str, request_ref: str, text: str, approved_by: str, confirm: str | None) -> dict[str, Any]:
        return {"ok": True, "digest": "a" * 16} if confirm is None else {"ok": True, "asked": "recorded"}


class Agents:
    """The kind's agent runs behind the worker port: each reads what it was given and writes its answer."""

    def __init__(self) -> None:
        self.keys: list[str] = []

    def run(self, idem_key: str, task: WorkTask) -> WorkerReply:
        key = ":".join(idem_key.split(":")[3:-1])
        self.keys.append(key)
        inputs, out = Path(task["inputs_dir"]), Path(task["out_dir"])
        out.mkdir(parents=True, exist_ok=True)
        if key.startswith("bills:"):
            (out / "bills.json").write_text(json.dumps(self.bills(inputs)))
        elif key in ("draft", "redraft", "holdfix"):
            name = json.loads((inputs / "matter.json").read_text())["letter_file"]
            (out / name).write_bytes(self.letter())
            (out / "result.json").write_text(json.dumps({"documents": [{"file": name}]}))
        elif key in ("check", "recheck"):
            name = json.loads((inputs / "matter.json").read_text())["letter_file"]
            (out / "check.json").write_text(json.dumps({"documents": [{"file": name, "document_findings": []}]}))
        return WorkerReply(ok=True, usage_micros=1_000)

    @staticmethod
    def bills(inputs: Path) -> dict[str, Any]:
        rows, providers = [], []
        for doc in sorted((inputs / "docs").glob("*.txt")):
            text = doc.read_text()
            found = re.search(r"^(.+?) itemized statement\.\s+Date of service (\S+)\s+Amount billed (\S+)", text, re.M)
            if found:
                provider, when, amount = found.groups()
                rows.append({"provider": provider, "from": when, "amount": amount, "file": doc.name, "page": 1})
                providers.append({"name": provider, "file": doc.name})
        return {"bills": rows, "providers": providers}

    @staticmethod
    def letter() -> bytes:
        t = fill.TOKENS
        lines = [f"{p} | {w} | {a}" for p, w, a in BILLS.values()]
        return ds.letter(
            t["addressee"], f"Re: {t['client']}; Claim number {t['claim_number']}; Date of loss {t['date_of_loss']}; {t['carrier']}",
            *lines, "Total medical specials: $2,000.00", f"We demand {t['figure']}.", f"Very truly yours, {t['signer']}",
        )  # fmt: skip


def _lane() -> Any:
    return next(lane for lane in sitting_lanes.LANE_JOBS if lane.lane == "demand")


def _run(tmp: Path, seat: Any, agents: Agents) -> str:
    return _lane().run(
        JOB, home=tmp / JOB, seat=seat, make_worker=lambda: agents, cap_usd=999.0, envelope=dict(ENVELOPE)
    )


def _cap_micros(tmp: Path) -> int:
    st = store.Store(demand_ask.state_dir(tmp / JOB) / "state.db")
    try:
        return int(st.conn.execute("SELECT cost_cap FROM runs ORDER BY rowid LIMIT 1").fetchone()[0])
    finally:
        st.conn.close()


def test_a_demand_with_two_providers_bills_is_filed_with_its_gap_audit_and_recorded_by_the_lanes_recorder(
    tmp_path: Path,
) -> None:
    seat, agents = Seat(tmp_path), Agents()
    assert _run(tmp_path, seat, agents) == "delivered"
    # The take before anything is laid out; the inputs read before the take, nothing taken until they are.
    ops = seat.ops()
    assert ops.index("demand_inputs") < ops.index("demand_take") < ops.index("demand_pull")
    # Two independent reads of the one batch the two bills share, then the draft and its check: no transcribing
    # run (each bill has its text layer).
    assert agents.keys[:2] == ["bills:1:1", "bills:1:2"] and "draft" in agents.keys and "check" in agents.keys
    names = {f["name"] for f in seat.files.values()}
    roles = dict(seat.recorded or [])
    assert set(roles.values()) >= {"demand", "gap_audit"} and set(roles) == set(seat.files)
    assert any(n.startswith("Gap Audit - 100001") for n in names)
    # The letter filed carries code's fill and both providers' charges.
    (data,) = [seat.files[f]["data"] for f, role in roles.items() if role == "demand"]
    letter = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode("utf-8")
    assert "Example Spine Group" in letter and "Example Mutual" in letter and "[CARRIER]" not in letter
    # Dry run, then its digest confirmed; the cap is the firm's own setting, not the workspace's.
    assert [a["confirm"] for op, a in seat.calls if op == "demand_deliver"] == [None, "d" * 16]
    assert _cap_micros(tmp_path) == int(CAP_USD * 1_000_000)
    assert not (tmp_path / JOB / "inputs").exists()  # the matter's files left the workspace
    assert "demand_end" not in ops and "demand_release" not in ops


def test_a_variant_with_no_example_asks_the_firm_once_before_any_paid_run_and_goes_on_when_it_arrives(
    tmp_path: Path,
) -> None:
    """The library holds only pre-suit examples; this matter is in litigation (defense counsel of record). The
    Captain's call (2026-12-05): the job asks the firm its one fixed question, worded by code, once, through the
    document job's own ask path (seat_job.ask_firm), and goes on by itself when an example is added."""
    from workrunner.core import responses
    from workrunner.core.declaration import load
    from workrunner_adapters import seat_job

    litigation = {**FACTS, "defense_counsel": ["Example Defense Attorney"]}
    seat, agents = Seat(tmp_path, facts=litigation), Agents()
    assert _run(tmp_path, seat, agents) == "asked_firm:example_needed"
    assert agents.keys == []  # nothing paid: the question comes before any run
    assert [a["kind"] for op, a in seat.calls if op == "library"] == ["demand_letter.litigation"]
    (asked,) = [a for op, a in seat.calls if op == "ask" and a["confirm"] is not None]
    decl = load(seat_job.PACK_KINDS / "demand_letter" / "kind.toml")
    assert asked["text"] == responses.NEED_PREFIX + responses.question_text(decl, "example_needed")
    assert asked["request_ref"] == ENVELOPE["request_ref"]
    # A later sitting reads the slot again, alone, and asks nothing more while it is still empty.
    seat.calls.clear()
    assert _run(tmp_path, seat, agents) == "asked_firm:example_needed"
    assert seat.ops() == ["library"] and agents.keys == []
    assert [a for op, a in seat.calls if op == "ask"] == []  # exactly one question across the two sittings
    # The firm adds a litigation example: the next sitting answers the question and the demand goes on.
    seat.slots.add("demand_letter.litigation")
    assert _run(tmp_path, seat, agents) == "delivered"
    assert "draft" in agents.keys and seat.recorded


def test_a_dry_sitting_drives_a_saved_demand_end_to_end_and_writes_nothing_to_the_seat(tmp_path: Path) -> None:
    """The real driver against the stood-in seat for its reads; every write logged and answered as done."""
    inner = Seat(tmp_path)
    inner.op_demand_envelope = lambda job: {"ok": True, "job": dict(ENVELOPE)}  # type: ignore[attr-defined]
    inner.op_envelope = lambda job: {"ok": False, "error": "not_queued"}  # type: ignore[attr-defined]
    dry = dry_sitting.DrySeat(inner, tmp_path / "out", layout={"JOBS_PYTHON": "py"})
    from workrunner_adapters import seat_job

    agents = Agents()
    end = seat_job.run_job(JOB, home_root=tmp_path / "home", seat=dry, make_worker=lambda: agents, cap_usd=1.0)
    assert end == "delivered"
    writes = (tmp_path / "out" / "seat-writes.log").read_text()
    assert "jobs.demand.workspace_job take" in writes and "jobs.demand.deliver_by_smd" in writes
    assert not inner.files and inner.recorded is None  # nothing filed, nothing recorded on the seat
    record = json.loads((tmp_path / "out" / "record.json").read_text())
    assert {role for _f, role in record["filed"]} >= {"demand", "gap_audit"}
    assert len(list((tmp_path / "out" / "filed").iterdir())) == len(record["filed"])
    shutil.rmtree(tmp_path / "home", ignore_errors=True)
