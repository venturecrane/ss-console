"""A chronology rehearsed on a saved case folder: the Doorway's shape, nothing filed anywhere, a scored result."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

from workrunner_adapters import case_folder, rehearse_job
from workrunner_adapters.tests.chron_fakes import MATTER, FakeTools

STAND_IN = Path(__file__).parent / "chron_kind"
AGENT = """\
import json, re, sys
from pathlib import Path
task = sys.stdin.read()
out = Path(re.search(r"Your out folder \\(write only here\\): (.+)", task).group(1).strip())
(out / "result.json").write_text(json.dumps({"read": True}))
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0.01}))
"""


def _case(tmp: Path, *, update: bool = False) -> Path:
    case = tmp / "case"
    (case / "matter").mkdir(parents=True)
    for fid, (name, data) in MATTER.items():
        (case / "matter" / f"{fid} {name}").write_bytes(data)
    (case / "request.txt").write_text("Please prepare a medical chronology.")
    for part in ("base", "examples"):
        (case / "library" / part).mkdir(parents=True)
        (case / "library" / part / f"{part}.docx").write_bytes(b"PK firm")
    client = {"matter": "FX-0412", "name": "Dana Whitcombe", "birth_date": "1984-03-17", "id_prefixed": True}
    (case / "client.json").write_text(json.dumps(client))
    if update:
        (case / "delivered").mkdir()
        (case / "delivered" / "Dana Whitcombe - Medical Chronology.docx").write_bytes(b"PK delivered")
        (case / "covered.json").write_text(json.dumps({"covered": ["f1"]}))
    (tmp / "agent.py").write_text(AGENT)
    return case


def _args(tmp: Path, case: Path) -> object:
    return rehearse_job.build_parser().parse_args(
        ["--kind", "medical_chronology", "--case", str(case), "--out", str(tmp / "out"), "--state", str(tmp / "state"),
         "--worker-cmd", f"{sys.executable} {tmp / 'agent.py'}", "--pages-left", "100"]
    )  # fmt: skip


@pytest.mark.parametrize("update", [False, True])
def test_a_case_runs_to_its_end_files_only_into_its_out_folder_and_is_scored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, update: bool
) -> None:
    monkeypatch.setattr(case_folder, "PACK_KINDS", STAND_IN)
    line = case_folder.run_case(_args(tmp_path, _case(tmp_path, update=update)), tools=FakeTools())
    assert line["ending"]["state"] == "finished"
    assert [p.name for p in (tmp_path / "out" / "filed").iterdir() if p.suffix == ".docx"]
    score = json.loads((tmp_path / "out" / "score.json").read_text())
    assert score == line
    assert score["pages"] == {
        "files": 2,
        "pages": 5,
        "image_pages": 1,
        "not_read": 0,
        "text_pages": 4,
        "duplicates": 0,
        "attachments": 0,
    }
    assert score["unread_by_code"] == {}
    assert score["pages_read"] == (2 if update else 5)
    assert score["usage_micros"] == (10_000 if update else 20_000)
    assert score["usage_micros_per_page"] == (5_000 if update else 4_000)
    assert score["wall_s_per_page"] is not None


def test_without_a_case_the_document_rehearsal_still_needs_its_arguments() -> None:
    with pytest.raises(SystemExit):
        rehearse_job.main(["--out", "o", "--state", "s"])


JOINT = {"matter": "FX-0412", "id_prefixed": True, "clients": [
    {"name": "Dana Whitcombe", "birth_date": "1984-03-17", "other_names": ["Dana Fictional"]},
    {"name": "Lionel Whitcombe", "birth_date": "1951-11-02"},
]}  # fmt: skip


def test_one_client_of_a_joint_case_runs_with_the_others_as_co_clients_and_the_method_it_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(case_folder, "PACK_KINDS", STAND_IN)
    case = _case(tmp_path)
    (case / "client.json").write_text(json.dumps(JOINT))
    args = rehearse_job.build_parser().parse_args(
        ["--kind", "medical_chronology", "--case", str(case), "--out", str(tmp_path / "out"), "--state",
         str(tmp_path / "state"), "--worker-cmd", f"{sys.executable} {tmp_path / 'agent.py'}", "--pages-left", "100",
         "--client", "dana  WHITCOMBE", "--method", "visit_facts"]
    )  # fmt: skip
    line = case_folder.run_case(args, tools=FakeTools())
    assert line["ending"]["state"] == "finished"
    raw = sqlite3.connect(tmp_path / "state" / "state.db").execute("SELECT inputs_json FROM jobs").fetchone()[0]
    inputs = json.loads(raw)
    assert (inputs["client_name"], inputs["client_birth_date"], inputs["method"]) == (
        "Dana Whitcombe", "1984-03-17", "visit_facts")  # fmt: skip
    assert inputs["client_other_names"] == ["Dana Fictional"]
    assert inputs["co_clients"] == [{"name": "Lionel Whitcombe", "birth_date": "1951-11-02"}]
    assert json.loads((tmp_path / "out" / "visits.json").read_text()) == [], "the stand-in kind cuts no visits"


def test_a_joint_case_without_one_of_its_clients_named_is_refused() -> None:
    with pytest.raises(case_folder.CaseError, match="Lionel Whitcombe"):
        case_folder.chosen(JOINT, None)
    with pytest.raises(case_folder.CaseError):
        case_folder.chosen({"matter": "FX-0412", "name": "Dana Whitcombe"}, "Lionel Whitcombe")
    assert case_folder.chosen({"matter": "FX-0412", "name": "Dana Whitcombe"}, None)[1] == []


def test_the_visits_record_gives_each_visit_its_pages_for_a_scorer_to_match_by() -> None:
    results = {
        "visits": {"visits": [{"vid": "v108", "date": "2025-03-04", "facility": "NORTHGATE", "key": "northgate",
                               "pages": [["a.pdf", 3], ["a.pdf", 4]], "cited": [["a.pdf", 3], ["a.pdf", 4], ["b.pdf", 1]],
                               "spans": [], "set_aside": []}]},
        "check": {"entry_texts": {"v108": "03/04/2025\nNORTHGATE | Findings\n\nNeck pain. (FILE: a.pdf, p. 3)"}},
    }  # fmt: skip
    (got,) = case_folder.visits_record(results)
    assert got["pages"] == [["a.pdf", 3], ["a.pdf", 4]] and got["cited"][-1] == ["b.pdf", 1]
    assert got["entry"].startswith("03/04/2025") and got["vid"] == "v108"
    assert case_folder.visits_record({}) == []
