"""The litigation_status kind on the real runner, the agent program played by a fake command (made-up matters).

The fake reads the task on stdin and writes what a read run would: events.json, from what the test sets for
each run, naming each event's document by its name. Every date is admitted by the seat's own code
(jobs/litigation/decide.py, run by the rehearsal); these rows prove the kind wires it: every file of a matter
handed to each read, a third read only on the matters two differ on, a matter a run left out run once more,
a matter no read reached staged as not read, and a file no read was handed failing the every-file proof.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

from jobs.litigation import decide
from packs.law_ca.litigation import job, reads
from workrunner.core import declaration
from workrunner_adapters import litigation_rehearsal, rehearse_job

KIND = rehearse_job.PACK_KINDS / "litigation_status"

FAKE = """\
import json, os, re, sys
from pathlib import Path
task = sys.stdin.read()
out = Path(re.search(r"Your out folder \\(write only here\\): (.+)", task).group(1).strip())
inputs = Path(re.search(r"Your inputs folder: (.+)", task).group(1).strip())
state = Path(sys.argv[1])
n = len(list(state.glob("run-*")))
index = json.loads((inputs / "index.json").read_text())["matters"]
seen = {"matters": [m["matter"] for m in index], "inputs": sorted(p.name for p in inputs.iterdir())}
(state / f"run-{n}").write_text(json.dumps(seen))
plan = json.loads(os.environ["FAKE_READS"])
said = plan[min(n, len(plan) - 1)]
if said is not None:
    out_m = []
    for m in index:
        if m["matter"] not in said:
            continue
        docs = {d["name"]: d["doc"] for d in m["docs"]}
        events = [{**{k: v for k, v in e.items() if k != "in"}, "doc": docs[e["in"]]} for e in said[m["matter"]]]
        out_m.append({"matter": m["matter"], "events": events})
    (out / "events.json").write_text(json.dumps({"matters": out_m}))
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0.0}))
"""

COMPLAINT = "SUMMONS AND COMPLAINT. Complaint filed 03/04/2026 by Example Law Group.\f" + (
    "PROOF OF SERVICE. Sample Trucking LLC was personally served on 04/10/2026."
)
NOTICE = "NOTICE OF TRIAL. Jury trial is set for February 1, 2027 in Department 12."
FILED = {"what": "complaint_filed", "date": "2026-03-04", "in": "complaint.txt", "page": 1,
         "quote": "Complaint filed 03/04/2026"}  # fmt: skip
SERVED = {"what": "served", "date": "2026-04-10", "in": "complaint.txt", "page": 2, "party": "Sample Trucking LLC",
          "quote": "personally served on 04/10/2026"}  # fmt: skip
TRIAL = {"what": "trial", "date": "2027-02-01", "in": "notice.txt", "page": 1, "state": "set",
         "quote": "Jury trial is set for February 1, 2027"}  # fmt: skip
A, B = "26-0001", "26-0002"


def _matters(tmp: Path, unreadable: bool = False) -> Path:
    src = tmp / "src"
    for number in (A, B):
        (src / number).mkdir(parents=True)
        (src / number / "complaint.txt").write_text(COMPLAINT)
        (src / number / "notice.txt").write_text(NOTICE)
    if unreadable:
        (src / B / "answer.docx").write_bytes(b"not a document this rehearsal can read")
    return src


def _run(tmp: Path, runs: list[Any], unreadable: bool = False, extra: tuple[str, ...] = ()) -> dict[str, Any]:
    src = _matters(tmp, unreadable)
    (tmp / "fake.py").write_text(FAKE)
    (tmp / "fake-state").mkdir()
    os.environ["FAKE_READS"] = json.dumps(runs)
    argv = ["--kind", "litigation_status", "--src", str(src), "--today", "2026-12-09", "--out", str(tmp / "out"),
            "--state", str(tmp / "state"), "--worker-cmd", f"{sys.executable} {tmp / 'fake.py'} {tmp / 'fake-state'}",
            "--timeout-s", "60", *extra]  # fmt: skip
    try:
        return litigation_rehearsal.run(rehearse_job.build_parser().parse_args(argv), rehearse_job.PACK_KINDS)
    finally:
        del os.environ["FAKE_READS"]


def _seen(tmp: Path) -> list[dict[str, Any]]:
    runs = sorted((tmp / "fake-state").glob("run-*"), key=lambda p: int(p.name.split("-")[1]))
    return [json.loads(p.read_text()) for p in runs]


def _staged(tmp: Path) -> dict[str, Any]:
    return json.loads((tmp / "out" / "staged.json").read_text())["record"]


AGREED = {A: [FILED, SERVED, TRIAL], B: [FILED]}


def test_two_agreeing_reads_are_staged_with_every_file_handed_and_decided_by_the_seats_code(tmp_path: Path) -> None:
    line = _run(tmp_path, [AGREED, AGREED])
    assert line["ending"]["state"] == "finished" and (line["read"], line["not_reread"], line["third_read"]) == (2, 0, 0)
    assert len(_seen(tmp_path)) == 2  # the reads agreed: no third
    staged = _staged(tmp_path)
    for m in staged["matters"]:
        assert m["handed"] == [sorted(m["inventory"].values())] * 2  # each read was handed every file
        assert {k for e in m["reads"][0] for k in e} >= {"what", "date", "file_id", "page", "quote"}
    decided = line["decided"]
    # A: complaint, served and the trial admitted; B: its complaint, and no court date in its file.
    assert decided["cells"][decide.ADMITTED] == 4 and decided["matters_unclear"] == 0


def test_each_read_sees_every_file_of_its_matters_and_nothing_else(tmp_path: Path) -> None:
    _run(tmp_path, [AGREED, AGREED])
    first = _seen(tmp_path)[0]
    assert first["matters"] == [A, B]
    assert sorted(n for n in first["inputs"] if n.startswith("doc-")) == [f"doc-{i}.txt" for i in range(1, 5)]


def test_a_third_read_runs_only_on_the_matter_two_reads_differ_on(tmp_path: Path) -> None:
    other = {A: [FILED, SERVED], B: [FILED]}
    line = _run(tmp_path, [AGREED, other, {A: [FILED, SERVED, TRIAL]}])
    seen = _seen(tmp_path)
    assert len(seen) == 3 and seen[2]["matters"] == [A] and line["third_read"] == 1
    assert [len(m["reads"]) for m in _staged(tmp_path)["matters"]] == [3, 2]


def test_a_matter_a_run_left_out_is_run_once_more_on_its_own(tmp_path: Path) -> None:
    line = _run(tmp_path, [{A: AGREED[A]}, {B: AGREED[B]}, AGREED])
    seen = _seen(tmp_path)
    assert [s["matters"] for s in seen] == [[A, B], [B], [A, B]]
    assert line["read"] == 2 and line["ending"]["state"] == "finished"


def test_a_matter_neither_run_of_a_read_reached_is_staged_as_not_read(tmp_path: Path) -> None:
    line = _run(tmp_path, [{A: AGREED[A]}, {A: AGREED[A]}, AGREED])
    assert line["ending"]["state"] == "finished" and (line["read"], line["not_reread"]) == (1, 1)
    staged = {m["matter_id"]: m for m in _staged(tmp_path)["matters"]}
    assert staged[B]["read"] is False and staged[B]["reads"] == [] and staged[B]["inventory"]


def test_no_matter_read_at_all_is_the_stop(tmp_path: Path) -> None:
    line = _run(tmp_path, [None])
    assert line["ending"]["help"] == job.WORK_FAILED and not (tmp_path / "out" / "staged.json").exists()


def test_a_file_no_read_was_handed_fails_the_every_file_proof(tmp_path: Path) -> None:
    line = _run(tmp_path, [AGREED, AGREED], unreadable=True)
    staged = {m["matter_id"]: m for m in _staged(tmp_path)["matters"]}
    assert len(staged[B]["inventory"]) == 3 and all(len(h) == 2 for h in staged[B]["handed"])
    assert line["decided"]["matters_unclear"] == 1  # B's absences cannot stand: Unclear


def test_the_rehearsal_runs_under_the_kinds_own_cap_unless_one_is_given(monkeypatch: Any) -> None:
    """Every other rehearsal keeps its 20 dollars; the list's takes its kind's own cap unless --cap-usd says."""
    caps: list[float] = []
    monkeypatch.setattr(
        litigation_rehearsal, "run", lambda args, _kinds: caps.append(args.cap_usd) or {"ending": {"state": "finished"}}
    )
    base = ["--kind", "litigation_status", "--src", "s", "--out", "o", "--state", "t"]
    assert rehearse_job.main(base) == 0 and rehearse_job.main([*base, "--cap-usd", "5"]) == 0
    assert caps == [rehearse_job.LITIGATION_CAP_USD, 5.0]
    assert (
        rehearse_job.build_parser().parse_args(["--out", "o", "--state", "s"]).cap_usd == rehearse_job.DEFAULT_CAP_USD
    )
    decl = declaration.load(KIND / "kind.toml")
    assert rehearse_job.LITIGATION_CAP_USD * 1_000_000 == decl.cap_micros


def test_the_pack_names_the_same_events_the_seats_code_admits() -> None:
    assert reads.WHATS == frozenset(decide.WHATS) and reads.COURT == decide.COURT
    assert tuple(reads.STATES) == decide.STATES
