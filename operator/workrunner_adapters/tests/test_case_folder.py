"""A chronology rehearsed on a saved case folder: the Doorway's shape, nothing filed anywhere, a scored result."""

from __future__ import annotations

import json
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
