"""A stored name is heard in both spellings by every program that reads a seat from outside it.

Each case says the same rows twice, in the names a seat wrote before and in the ones it writes, and wants the same
answer; ``HALF`` says every second row in the new names, as a seat's Record reads after its move. The new names are
written out here, never taken from ``seat_names``.

FALSIFIER of every case: take a pair out of ``seat_names`` (or the call to it out of the one reader named) and it fails.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sqlite3
import subprocess
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

OPERATOR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(OPERATOR))

from bin.lib import miss_derive, miss_signature, seat_names  # noqa: E402 - the path is set just above
from bin.lib import work_health as wh  # noqa: E402 - the path is set just above
from bin.lib import work_health_owed as owed_wh  # noqa: E402 - the path is set just above
from bin.lib import work_health_page_store as page_store  # noqa: E402 - the path is set just above
from bin.lib import work_health_proof as proof  # noqa: E402 - the path is set just above
from bin.lib import work_health_runs as runs  # noqa: E402 - the path is set just above

A, B, C, D = (f"01H{x * 23}" for x in "ABCD")
HERMES = "5b1f0c1e-2222-4c3d-8e4f-0123456789ab"
NOW = datetime(2031, 3, 4, 12, 0, tzinfo=UTC)
KEYS = {"job_id": "task_id", "lane": "work_kind", "wake_job_id": "wake_task_id"}
WORDS = {
    "job_stopped": "task_stopped",
    "drafting_job_stopped": "drafting_task_stopped",
    "medchron_job_stopped": "medchron_task_stopped",
    "demand_job_stopped": "demand_task_stopped",
    "workspace_job_stopped": "workspace_task_stopped",
}


def said_new(fields: dict[str, Any]) -> dict[str, Any]:
    out = {KEYS.get(k, k): WORDS.get(v, v) if isinstance(v, str) else v for k, v in fields.items()}
    if isinstance(out.get("detail"), str):
        out["detail"] = re.sub(r"\bjob (\S+) had ended", r"task \1 had ended", out["detail"])
    if isinstance(out.get("reason"), str):
        out["reason"] = out["reason"].replace("lane_unproven", "task_for_workspace")
    return out


def entry(minute: int, action: str, **md: Any) -> dict[str, Any]:
    return {"id": f"R{minute:02}", "ts": f"2031-03-04T10:{minute:02}:00Z", "action_type": action, "metadata": md}


def spelled(rows: list[dict[str, Any]], how: str) -> list[dict[str, Any]]:
    new = {"OLD": lambda n: False, "NEW": lambda n: True, "HALF": lambda n: n % 2 == 1}[how]
    return [r | {"metadata": json.dumps(said_new(r["metadata"]) if new(n) else r["metadata"])}
            for n, r in enumerate(rows)]  # fmt: skip


RECORD = [
    entry(1, "DRAFTING_TASK_SUBMITTED", job_id=A, request_ref="<a@firm.example>", document_class="memo"),
    entry(2, "DRAFTING_TASK_KIND_HELD", job_id=A, state="submitted", reason="lane_unproven: document-drafter.memo"),
    entry(3, "DRAFTING_TASK_FAILED", job_id=A, reason="audit: made-up words", matter_number="77"),
    entry(4, "MEDCHRON_TASK_SUBMITTED", job_id=B, request_ref="<b@firm.example>", matter_number="78"),
    entry(5, "MEDCHRON_TASK_RUNNING", job_id=B),
    entry(6, "MEDCHRON_TASK_HELD", job_id=B, reason="upload: made-up words", page_store={"store": "off"}),
    entry(7, "REPLY_HELD", wake_job_id=B, review_id="V1", session_id="s1", recipient="pat@firm.example", reason="x"),
    entry(8, "REPLY_HELD", review_id="V1", reason="matter_files_review_rejected"),
    entry(9, "REPLY_SENT", released_from_review=True, session_id="s1", recipient="pat@firm.example"),
    entry(10, "DELIVERY_PROOF_FAILED", job_id=C, lane="drafting", code="job_stopped", detail="made-up words"),
    entry(11, "DELIVERY_PROOF_FAILED", job_id=D, lane="medchron", code="smd_owed", kind="drafting_addition",
          detail=f"addition to the memo for matter 77; job {A} had ended failed", request_ref="<d@firm.example>"),
    entry(12, "TOOL_CALL_COMPLETED", task_id=HERMES, session_id="s1", tool_name="made_up"),
]  # fmt: skip


def _misses(rows: list[dict[str, Any]]) -> Any:
    return miss_derive.Deriver(miss_signature.load()).feed(rows).misses()


def _owed(rows: list[dict[str, Any]]) -> list[wh.Item]:
    """The lines of what is owed. A line quotes the seat's own words, so the one word they differ by is set level."""
    lines = owed_wh.smd_owed_items("acme", rows, CFG, NOW)
    return [replace(line, what=line.what.replace(f"task {A} had ended", f"job {A} had ended")) for line in lines]


CFG = wh.load_config()
READERS = {
    "the tasks": wh.tasks_from_rows,
    "the tasks' lines": lambda rows: wh.task_items("acme", rows, CFG, NOW),
    "the chronology's runs": runs.runs_from_rows,
    "the page store": lambda rows: page_store.page_store_items("acme", rows, CFG, NOW),
    "replies held for a task": proof.task_holds,
    "held replies let out": proof.released_reply_tasks,
    "deliveries not proven": lambda rows: proof.delivery_proof_items("acme", rows, CFG, NOW),
    "what is owed": lambda rows: _owed(rows),
    "the misses": _misses,
}


@pytest.mark.parametrize("how", ["NEW", "HALF"])
@pytest.mark.parametrize("reader", READERS)
def test_the_record_reads_the_same_in_either_spelling(reader: str, how: str) -> None:
    read = READERS[reader]
    before = read(spelled(RECORD, "OLD"))
    assert before, "the case holds nothing for this reader"
    assert read(spelled(RECORD, how)) == before


def test_an_owed_change_names_its_ended_task_and_its_kind_in_either_spelling() -> None:
    (line,) = owed_wh.smd_owed_items("acme", spelled(RECORD, "NEW"), CFG, NOW)
    assert A in line.todo and "added to a draft whose task had stopped" in line.what


@pytest.mark.parametrize("kind", [k for k in WORDS if k != "job_stopped"])
def test_the_open_items_page_reads_the_same_in_either_spelling(kind: str) -> None:
    row = {"id": A, "created_at": "2031-03-04T10:00:00Z", "kind": kind, "reason": "job_stopped", "taker": "workspace",
           "claimed_at": "2031-03-04T10:01:00Z", "detail": "made-up words"}  # fmt: skip

    def read(*rows: dict[str, Any]) -> Any:
        class Seam:
            def read_page(self, _name: str) -> dict[str, Any]:
                return {"entries": [*rows]}

        return owed_wh.smd_owed_items("acme", [], CFG, NOW, open_owed=owed_wh.read_open_owed("acme", Seam()))

    other = row | {"id": B}
    today = read(row, other)
    assert len(today) == 2 and "SMD owes a firm person an answer" not in today[0].what
    assert read(said_new(row), said_new(other)) == read(row, said_new(other)) == today


def test_an_unknown_spelling_is_reported_as_it_is_today() -> None:
    """A code nobody knows is shown by its own word, and a kind nobody knows keeps the general sentence."""
    odd = [entry(1, "DELIVERY_PROOF_FAILED", job_id=C, lane="drafting", code="work_ceased"),
           entry(2, "DELIVERY_PROOF_FAILED", job_id=D, lane="drafting", code="smd_owed", kind="made_up_work_ceased")]  # fmt: skip
    (failed,) = proof.delivery_proof_items("acme", spelled(odd, "NEW"), CFG, NOW)
    (owed,) = owed_wh.smd_owed_items("acme", spelled(odd, "NEW"), CFG, NOW)
    assert "work_ceased" in failed.what and "SMD owes a firm person an answer" in owed.what


@pytest.mark.parametrize("theirs", [HERMES, "20310304_100000_ab12cd", 7, None, ""])
def test_an_id_of_hermes_or_of_the_clients_system_is_not_a_task_of_ours(theirs: Any) -> None:
    said = {"task_id": theirs, "session_id": "s1"}
    assert wh.meta({"metadata": json.dumps(said)}) == said


def test_a_name_already_there_stands_and_what_is_not_known_is_left() -> None:
    said = {"task_id": A, "job_id": B, "lane": "demand", "undertaking_id": C, "words": "task_id",
            "revise": {"prior_job_id": D, "units": [{"prior_job": A}]}}  # fmt: skip
    assert seat_names.known_fields(said) == {
        "task_id": A, "work_kind": "demand", "undertaking_id": C, "words": "task_id",
        "revise": {"prior_task_id": D, "units": [{"prior_task": A}]},
    }  # fmt: skip
    assert "lane" in said, "what was read is never changed in place"


# -- the workspace's offers -------------------------------------------------------------------------------------------


def _load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


candidates = _load("candidates_heard", OPERATOR / "document_deliverables" / "pickup" / "candidates.py")
WAITING = [
    entry(1, "DRAFTING_TASK_SUBMITTED", job_id=A, document_class="memo", mode="draft"),
    entry(2, "MEDCHRON_TASK_SUBMITTED", job_id=B, deliverables=["x"], request_ref="r", trigger="request"),
    entry(3, "MEDCHRON_TASK_KIND_HELD", job_id=B, reason="lane_unproven: x"),
]


@pytest.mark.parametrize("how", ["NEW", "HALF"])
def test_a_waiting_task_is_offered_in_either_spelling(how: str) -> None:
    today = spelled(WAITING, "OLD")
    said = spelled(WAITING, how)
    assert candidates.queued(today, frozenset({"memo"}), NOW) == [(A, "memo", candidates.WORKRUNNER_REASON)]
    assert candidates.queued(said, frozenset({"memo"}), NOW) == candidates.queued(today, frozenset({"memo"}), NOW)
    held = candidates.work_kind_tasks(today, candidates.CHRON)
    assert set(held) == {B} and candidates.work_kind_tasks(said, candidates.CHRON) == held


def test_a_request_handed_on_because_its_task_stopped_is_offered_once_in_either_spelling() -> None:
    def row(owed_id: str, reason: str, thread: str) -> dict[str, Any]:
        return {"id": owed_id, "created_at": "2031-03-04T10:00:00Z", "taker": "workspace", "reason": reason,
                "conversation_id": thread}  # fmt: skip

    listed = json.loads(candidates.DEFAULT_WORKSPACES.read_text())["workspaces"]
    reasons = next(r for ws in listed.values() if (r := candidates.handed_reasons(ws)))
    today = [row(A, "job_stopped", "T1"), row(B, "job_stopped", "T2")]
    offered = candidates.handed(today, reasons)
    assert [o[0] for o in offered] == [A, B]
    assert candidates.handed([today[0], row(B, "task_stopped", "T2")], reasons) == offered
    assert candidates.handed([row(C, "work_ceased", "T3")], reasons) == []  # a reason nobody lists, as today


# -- the two scripts that run alone on a seat, and the one that asks a seat by a folder's name -------------------------

replay = _load("participant_fence_replay_heard", OPERATOR / "bin" / "participant-fence-replay.py")
digest = _load("requests_digest_heard", OPERATOR / "ops-machine" / "laptop" / "requests_digest.py")


def test_the_scripts_that_cannot_import_the_pairs_hold_the_same_ones() -> None:
    assert replay.TASK_ID_KEYS == ("task_id", seat_names.FIELDS["task_id"]) == ("task_id", "job_id")
    assert digest.HANDED_TABLES == tuple(p for pair in seat_names.TABLES.items() for p in pair)
    assert set(replay.TASK_ID_KEYS) <= set(digest.TASK_FIELDS)


@pytest.mark.parametrize("how", ["NEW", "HALF"])
def test_the_replay_finds_each_tasks_entries_in_either_spelling(how: str) -> None:
    def events(rows: list[dict[str, Any]]) -> Any:
        db = sqlite3.connect(":memory:")
        db.execute("CREATE TABLE audit_log (ts TEXT, action_type TEXT, skill_name TEXT, metadata TEXT)")
        db.executemany("INSERT INTO audit_log VALUES (:ts, :action_type, NULL, :metadata)", rows)
        return replay.read_ledger(db, "2031-01-01").task_events

    today = events(spelled(RECORD, "OLD"))
    assert len(today) == 6 and events(spelled(RECORD, how)) == today


@pytest.mark.parametrize("moved", ["old", "new", "new with a view", "neither"])
def test_the_days_digest_finds_a_handed_requests_answer_under_either_table(moved: str) -> None:
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("CREATE TABLE smd_owed (id, created_at, taker, closed_at, closed_why, reason, request_ref, "
               "request_graph_id, envelope_json)")  # fmt: skip
    db.execute("INSERT INTO smd_owed VALUES ('O', '2031-03-04T10:00:00Z', 'workspace', '2031-03-04T11:00:00Z', "
               "'delivered', 'request', '<a@firm.example>', 'g', '{}')")  # fmt: skip
    name = "handover_deliveries" if moved == "old" else "handed_deliveries"
    if moved != "neither":
        db.execute(f"CREATE TABLE {name} (owed_id, delivered_at, reply_sent_at, text)")
        db.execute(f"INSERT INTO {name} VALUES ('O', '2031-03-04T11:00:00Z', '2031-03-04T11:01:00Z', 'Saved.')")  # noqa: S608 - one of the two names above
    if moved == "new with a view":
        db.execute("CREATE VIEW handover_deliveries AS SELECT * FROM handed_deliveries")
    said = digest.handed_for(db, {"internet_message_id": "<a@firm.example>", "vendor_message_id": "g"})
    if moved == "neither":  # said as it is today, never passed over
        assert said == ["Reply:   could not look at the handed requests (no such table: handover_deliveries)"]
    else:
        assert said == ["Reply 4:01 AM: Saved."]


@pytest.mark.parametrize(
    ("there", "found"),
    [(["lane-proofs"], "lane-proofs"), (["kind-proofs"], "kind-proofs"), (["lane-proofs", "kind-proofs"], "kind-proofs")],
)  # fmt: skip
def test_a_proof_run_is_pulled_from_either_folder(tmp_path: Path, there: list[str], found: str) -> None:
    """``fly`` is a stand-in that runs the seat's command here, on a run directory of our own."""
    seat, stand_in, dest = tmp_path / "seat", tmp_path / "bin", tmp_path / "out"
    for folder in there:
        twin = seat / folder / "drafting" / "a1" / A
        twin.mkdir(parents=True)
        (twin / "proof.json").write_text(folder)
        (twin.parent / "proof.json").write_text(folder)
    run_dir = re.search(r"tasks_run:\n\s+path: (\S+)", (OPERATOR / "contracts" / "seat-layout.yaml").read_text())
    assert run_dir
    stand_in.mkdir()
    # The last argument is the seat's command, split into words as fly splits it; its run directory is ours.
    said = f"shlex.split(sys.argv[-1].replace({run_dir.group(1)!r}, {str(seat)!r}))"
    (stand_in / "fly").write_text(
        f"#!{sys.executable}\nimport os, shlex, sys\nargv = {said}\nos.execvp(argv[0], argv)\n"
    )
    (stand_in / "fly").chmod(0o755)
    done = subprocess.run(  # noqa: S603 - our own script, on temp folders, with a stand-in for fly
        ["/bin/bash", str(OPERATOR / "bin" / "work-kind-proof.sh"), "acme", "pull", A, str(dest)],
        env=os.environ | {"PATH": f"{stand_in}:{os.environ['PATH']}"}, capture_output=True, text=True, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    assert (dest / A / "proof.json").read_text() == found


def test_the_seats_list_of_names_agrees_with_this_one() -> None:
    """The seat keeps its own pairs (``records_contract.both_names``), which this program cannot import on every
    machine it runs on. FALSIFIER: give one name another meaning in either."""
    sys.path.insert(0, str(OPERATOR / "connectors" / "_contract"))
    from records_contract import both_names

    outside = seat_names.FIELDS
    assert {name: both_names.FIELDS.get(name) for name in outside} == outside
    assert {name: both_names.WORDS.get(name) for name in seat_names.CODES} == seat_names.CODES


@pytest.mark.parametrize("theirs", [HERMES, None, "", 7])
def test_an_id_of_ours_stands_beside_another_or_an_empty_one(theirs: Any) -> None:
    """MUTATION: ask only whether the name is there, and the row loses its task, so nothing it ended is counted."""
    said = {"task_id": theirs, "job_id": A, "work_kind": None, "lane": "drafting"}
    for order in (said, dict(reversed(said.items()))):
        heard = seat_names.known_row(order)
        assert (heard["task_id"], heard["work_kind"]) == (A, "drafting")
    assert seat_names.said_before({"job_id": None, "task_id": A})["job_id"] == A


def test_a_seat_is_told_the_names_before_only_where_it_reads_them() -> None:
    """MUTATION: every verb in the names before, and a report of what drafting cost is refused whole."""
    stopped, cost = {"task_id": A, "kind": "drafting"}, {"requests": [{"runs": [{"work_kind": "drafting"}]}]}
    assert seat_names.said_to("stop-open", stopped) == {"job_id": A, "kind": "drafting"}
    assert seat_names.said_to("usage-report", cost) == cost
