"""The matter_documents kind on the real runner, the agent program played by a fake command (made-up matter).

The fake reads the task on stdin and writes what a split run or a find run would: items.json, or picks.json
from what the test sets for each find run. Code settles every item (records_contract.picks); these rows prove
the kind wires it: the request's own new words only, the files a run may open chosen by code, a third read
only where two differ, an unusable file run once more then the stop, and a record that carries ids, hashes
and outcome tokens, never a name, a sentence or a page range (the seat reads the pages from the words).
"""

from __future__ import annotations

import json
import os
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.matter_documents import job
from workrunner.core import declaration
from workrunner_adapters import records_rehearsal, rehearse_job

KIND = Path(__file__).resolve().parents[1] / "kinds" / "matter_documents"
CONTRACT = Path(__file__).resolve().parents[3] / "connectors" / "_contract" / "records_contract"


@pytest.fixture(autouse=True, scope="module")
def _the_contract_is_this_checkouts() -> None:
    """A step runs in a child that imports records_contract from this python's site-packages, never the checkout
    (workrunner/core/executor.py CHILD_ENV), so a copy installed from an older tree runs another version of the
    rules. CI installs the contract from the PR's own checkout (operator-substrate.yml, "Install the overlay's
    shared package": ``pip install --no-deps -e ./operator/hermes-smd-overlay ./operator/connectors/_contract``);
    a stale local copy is named here instead of failing as a wrong outcome."""
    import records_contract

    installed = Path(records_contract.__file__).resolve().parent
    stale = sorted(p.name for p in CONTRACT.glob("*.py") if not (installed / p.name).is_file()
                   or (installed / p.name).read_bytes() != p.read_bytes())  # fmt: skip
    if stale:
        pytest.fail(
            f"records_contract in this python ({installed}) is not this checkout's ({', '.join(stale)} differ): "
            f"reinstall it with `pip install --no-deps --force-reinstall {CONTRACT.parent}`"
        )


FAKE = """\
import json, os, re, sys
from pathlib import Path
task = sys.stdin.read()
out = Path(re.search(r"Your out folder \\(write only here\\): (.+)", task).group(1).strip())
inputs = Path(re.search(r"Your inputs folder: (.+)", task).group(1).strip())
state = Path(sys.argv[1])
if "items.json, and nothing else" in task:
    n = len(list(state.glob("split-*")))
    (state / f"split-{n}").write_text((inputs / "request.txt").read_text())
    plan = json.loads(os.environ["FAKE_SPLIT"])
    said = plan[min(n, len(plan) - 1)]
    if said is not None:
        (out / "items.json").write_text(json.dumps({"items": [{"asked": a} for a in said]}))
else:
    n = len(list(state.glob("find-*")))
    opened = sorted(str(p.relative_to(inputs / "files")) for p in (inputs / "files").rglob("*") if p.is_file()) if (inputs / "files").is_dir() else []
    (state / f"find-{n}").write_text(json.dumps(opened))
    plan = json.loads(os.environ["FAKE_FIND"])
    picks = plan[min(n, len(plan) - 1)]
    if picks is not None:
        (out / "picks.json").write_text(json.dumps({"items": [{"n": i + 1, "files": f} for i, f in enumerate(picks)]}))
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0.0}))
"""

BODY = (
    "Hi, please send the police report and pages 2-3 of the Example Clinic records for 24-0417.\n\n"
    "On Mon, Dec 7, 2026 at 9:00 AM Dana Example <dana@example.com> wrote:\n"
    "> also the attorney notes and the settlement memo for 24-0500"
)


def _pdf(pages: int) -> bytes:
    """A small valid PDF of ``pages`` blank pages, written by hand so no library is needed."""
    kids = " ".join(f"{3 + i} 0 R" for i in range(pages))
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Kids [{kids}] /Count {pages} >>"]
    objs += ["<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>"] * pages
    out, offsets = b"%PDF-1.4\n", []
    for n, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n{body}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    return out + f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()


def _matter(tmp: Path) -> Path:
    src = tmp / "src"
    for rel, data in {
        "Investigation/Police Report.pdf": _pdf(4),
        "Medical/Example Clinic records.pdf": _pdf(6),
        "Attorney Work/Attorney Notes re police report.pdf": _pdf(1),
        "Intake.pdf": _pdf(2),
    }.items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_bytes(data)
    return src


def _run(tmp: Path, split: list[Any], find: list[Any]) -> dict[str, Any]:
    src = _matter(tmp)
    (tmp / "fake.py").write_text(FAKE)
    (tmp / "ask.txt").write_text(BODY)
    (tmp / "fake-state").mkdir()
    os.environ["FAKE_SPLIT"], os.environ["FAKE_FIND"] = json.dumps(split), json.dumps(find)
    args = rehearse_job.build_parser().parse_args(
        ["--kind", "matter_documents", "--src", str(src), "--ask-file", str(tmp / "ask.txt"), "--matter", "24-0417",
         "--out", str(tmp / "out"), "--state", str(tmp / "state"),
         "--worker-cmd", f"{sys.executable} {tmp / 'fake.py'} {tmp / 'fake-state'}", "--timeout-s", "60"]
    )  # fmt: skip
    try:
        return records_rehearsal.run(args, rehearse_job.PACK_KINDS)
    finally:
        del os.environ["FAKE_SPLIT"], os.environ["FAKE_FIND"]


ITEMS = ["the police report", "pages 2-3 of the Example Clinic records"]
POLICE, CLINIC = "Investigation/Police Report.pdf", "Medical/Example Clinic records.pdf"


def test_a_request_is_split_found_twice_and_settled_by_code_and_staged_without_a_name(tmp_path: Path) -> None:
    line = _run(tmp_path, [ITEMS], [[[POLICE], [CLINIC]]])
    assert line["ending"]["state"] == "finished" and line["by_outcome"] == {"attached": 2}
    assert line["picked"] == {"1": [POLICE], "2": [CLINIC]} and line["agreement"] == {"1": "two", "2": "two"}
    staged = json.loads((tmp_path / "out" / "staged.json").read_text())["record"]
    assert [(i["n"], i["outcome"], len(i["files"])) for i in staged["items"]] == [
        (1, "attached", 1),
        (2, "attached", 1),
    ]
    assert all(len(f["sha256"]) == 64 for i in staged["items"] for f in i["files"])
    # Ids, hashes and tokens only (review item 2, 2026-12-09: no page range; the seat reads the pages from the
    # item's own words): the seat names files from the matter's own records.
    assert {k for i in staged["items"] for f in i["files"] for k in f} == {"id", "sha256"}
    assert {k for f in staged["attach"] for k in f} == {"id", "sha256"}
    assert not {"name", "folder", "text", "reply"} & {k for i in staged["items"] for k in i}
    assert len(list((tmp_path / "fake-state").glob("find-*"))) == 2  # the reads agreed: no third


def test_the_runs_see_only_the_requests_new_words_never_its_quoted_history(tmp_path: Path) -> None:
    _run(tmp_path, [ITEMS], [[[POLICE], [CLINIC]]])
    seen = (tmp_path / "fake-state" / "split-0").read_text()
    assert "police report" in seen and "24-0500" not in seen and "settlement memo" not in seen


def test_a_split_item_not_in_the_requests_own_words_is_run_once_more_then_stops(tmp_path: Path) -> None:
    line = _run(tmp_path, [["the crash report"]], [[[POLICE]]])
    assert line["ending"]["help"] == job.WORK_FAILED
    assert len(list((tmp_path / "fake-state").glob("split-*"))) == 2
    assert not (tmp_path / "out" / "staged.json").exists()


def test_a_split_item_is_dropped_then_the_second_run_is_used(tmp_path: Path) -> None:
    line = _run(tmp_path, [["the crash report"], ITEMS], [[[POLICE], [CLINIC]]])
    assert line["ending"]["state"] == "finished" and line["items"] == 2


def test_a_third_read_runs_only_where_two_differ(tmp_path: Path) -> None:
    line = _run(tmp_path, [ITEMS], [[[POLICE], [CLINIC]], [[POLICE], ["Intake.pdf"]], [[POLICE], [CLINIC]]])
    assert len(list((tmp_path / "fake-state").glob("find-*"))) == 3
    assert line["agreement"] == {"1": "two", "2": "third"} and line["picked"]["2"] == [CLINIC]


def test_a_find_run_without_an_entry_per_item_is_run_once_more(tmp_path: Path) -> None:
    line = _run(tmp_path, [ITEMS], [[[POLICE]], [[POLICE], [CLINIC]]])
    assert line["ending"]["state"] == "finished" and len(list((tmp_path / "fake-state").glob("find-*"))) == 3


def test_a_request_naming_no_document_is_the_whole_request_answer_with_no_find(tmp_path: Path) -> None:
    line = _run(tmp_path, [[]], [None])
    assert line["ending"]["state"] == "finished" and line["whole"] == "not_told"
    assert not list((tmp_path / "fake-state").glob("find-*"))


def test_a_run_may_open_only_files_code_chose_from_the_items_words(tmp_path: Path) -> None:
    _run(tmp_path, [ITEMS], [[[POLICE], [CLINIC]]])
    opened = json.loads((tmp_path / "fake-state" / "find-0").read_text())
    assert POLICE in opened and CLINIC in opened and "Intake.pdf" not in opened


def test_the_files_a_run_may_open_are_capped_by_code() -> None:
    """FALSIFIER: drop the ``[:MAX_OPEN]`` in ``opened`` and all twenty are laid out."""
    index = [{"id": f"f{n}", "name": f"Example Clinic note {n}.pdf", "folder": ""} for n in range(20)]
    assert len(job.opened([{"n": 1, "asked": "the Example Clinic notes"}], index)) == job.MAX_OPEN


def test_the_kind_declares_its_steps_cap_stops_and_one_staging_effect() -> None:
    decl = declaration.load(KIND / "kind.toml")
    assert [s.id for s in decl.steps] == ["index", "split", "find", "stage"]
    assert decl.cap_micros == 10_000_000 and {job.WORK_FAILED, "brief_version_unknown"} <= set(decl.stops)
    assert [(s.id, s.effects) for s in decl.steps if s.effects] == [("stage", (job.STAGE,))]
    for brief, out in (("split_v1.txt", "{out_dir}/items.json"), ("find_v1.txt", "{out_dir}/picks.json")):
        assert out in (job.BRIEF_DIR / brief).read_text()


@pytest.mark.parametrize(("step", "runs"), [("split", job.SPLIT_RUNS), ("find", job.FIND_RUNS)])
def test_each_agent_steps_time_limit_covers_its_most_runs(step: str, runs: tuple[str, ...]) -> None:
    steps = {s["id"]: s for s in tomllib.loads((KIND / "kind.toml").read_text())["step"]}
    assert steps[step]["timeout_s"] >= len(runs) * job.RUN_TIMEOUT_S + 600
