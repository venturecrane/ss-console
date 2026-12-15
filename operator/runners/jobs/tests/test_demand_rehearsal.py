"""The $0 practice run of a demand (workrunner_adapters/demand_rehearsal.py) on a made-up matter folder, through
the real runner with stand-in agents: the lay-out in the jobs runner's own code, then the law pack's
demand_letter kind, filing into a folder. The demand path, the gap audit alone and the coverage report."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from demand_testkit import make_inputs
from jobs_testkit import make_pdf
from packs.law_ca.discovery import companion
from workrunner.ports.worker import WorkerReply, WorkTask
from workrunner_adapters import demand_rehearsal, rehearse_job

CARRIER = "Dear Counsel:\nRe: our insured Beta Driver.\nClaim number CLM-0001.\nWe have your letter."
BILL = "Exampletown ER itemized statement.\nDate of service 01/15/2026.\nTotal charges $1,200.00."
FACTS = {
    "matter_number": "100001", "client_name": "Alpha Example", "responsible_attorney": "Example Lawyer",
    "defense_counsel": [], "client_emails": ["client@mail.example"], "insurer": "Example Mutual",
    "date_of_loss": "01/15/2026", "signer": "Example Attorney", "medicals": [], "errors": [],
}  # fmt: skip
LETTER = "Demand.Alpha Example.docx"


class Agents:
    """Stand-in agents behind the worker port, each run answered by its call key."""

    def __init__(self, disputed: bool = False) -> None:
        self.keys: list[str] = []
        self.disputed = disputed

    def run(self, idem_key: str, task: WorkTask) -> WorkerReply:
        key = ":".join(idem_key.split(":")[3:-1])
        self.keys.append(key)
        inputs = Path(task["inputs_dir"])
        for name, data in self._made(key, inputs).items():
            (Path(task["out_dir"]) / name).write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())
        return WorkerReply(ok=True, usage_micros=1_000)

    def _made(self, key: str, inputs: Path) -> dict[str, Any]:
        if key.startswith("bills:"):
            index = json.loads((inputs / "docs.json").read_text())
            bill = next(d["file"] for d in index if d["name"] == "ER bill.pdf")
            rows = [
                {"provider": "Exampletown ER", "from": "01/15/2026", "amount": "$1,200.00", "file": bill, "page": 1}
            ]
            return {"bills.json": {"bills": rows, "providers": [{"name": "Exampletown ER", "file": bill}]}}
        if key in ("draft", "redraft", "holdfix"):
            paras = ["[ADDRESSEE]", "Re: [CLIENT]; Claim [CLAIM NUMBER]; Date of loss [DATE OF LOSS]; [CARRIER]",
                     "Exampletown ER | 01/15/2026 | $1,200.00", "Total: $1,200.00", "We demand [DEMAND FIGURE].",
                     "[SIGNER]"]  # fmt: skip
            return {
                LETTER: companion.plain([(p, False) for p in paras]),
                "result.json": {"documents": [{"file": LETTER}]},
            }
        if key in ("check", "recheck"):
            return {"check.json": {"documents": [{"file": LETTER, "document_findings": []}]}}
        if key == "coverage-check":
            return {"check.json": {"disputed": self.disputed, "lines": []}}
        raise KeyError(key)


def _args(tmp: Path, files: dict[str, bytes], *more: str) -> Any:
    src = tmp / "matter"
    for rel, data in files.items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_bytes(data)
    (tmp / "facts.json").write_text(json.dumps(FACTS))
    (tmp / "base.docx").write_bytes(companion.plain([("BASE", False)]))
    (tmp / "examples").mkdir()
    (tmp / "examples" / "Example demand.docx").write_bytes(companion.plain([("EXAMPLE", False)]))
    return rehearse_job.build_parser().parse_args(
        ["--kind", "demand_letter", "--src", str(src), "--firm", str(make_inputs(tmp / "inputs")),
         "--facts", str(tmp / "facts.json"), "--ask", "Please prepare the gap audit and the demand.",
         "--matter", "100001", "--base", str(tmp / "base.docx"), "--examples", str(tmp / "examples"),
         "--out", str(tmp / "out"), "--state", str(tmp / "state"), "--timeout-s", "120", *more]
    )  # fmt: skip


FILES = {"Medical/ER bill.pdf": make_pdf([BILL]), "Correspondence/Carrier letter.pdf": make_pdf([CARRIER])}


def test_a_demand_is_rehearsed_to_its_filing_at_no_cost(tmp_path: Path) -> None:
    agents = Agents()
    line = demand_rehearsal.run(_args(tmp_path, FILES), rehearse_job.PACK_KINDS, worker=agents)
    assert line["ending"] == {"state": "finished", "question": None, "help": None}, line
    assert line["path"] == "demand" and line["layout"]["variant"] == "pre_suit"
    roles = {role: name for role, name in line["filed"]}
    assert roles["demand"] == LETTER and roles["attorney_notes"] == "Demand.Alpha Example - attorney notes.docx"
    assert roles["gap_audit"].startswith("Gap Audit - 100001 - ") and len(roles) == 3
    assert line["bills"] == {"charges": 1, "admitted": 1, "total_cents": 120_000}
    assert line["blank_fields"] == ["claim_number"] and agents.keys == ["bills:1:1", "bills:1:2", "draft", "check"]


def test_the_gap_audit_alone_is_rehearsed_with_no_draft(tmp_path: Path) -> None:
    agents = Agents()
    line = demand_rehearsal.run(_args(tmp_path, FILES, "--wants", "gap_audit"), rehearse_job.PACK_KINDS, worker=agents)
    assert line["ending"]["state"] == "finished" and [r for r, _n in line["filed"]] == ["gap_audit"]
    assert "draft" not in agents.keys


def test_a_file_with_a_written_denial_files_the_coverage_report(tmp_path: Path) -> None:
    denial = {**FILES, "Correspondence/Carrier letter.pdf": make_pdf([CARRIER + "\nCoverage is denied."])}
    agents = Agents()
    line = demand_rehearsal.run(_args(tmp_path, denial), rehearse_job.PACK_KINDS, worker=agents)
    assert line["ending"]["state"] == "finished" and line["layout"]["coverage"]
    assert [r for r, _n in line["filed"]] == ["coverage_report"] and agents.keys == ["coverage-check"]
