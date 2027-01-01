"""The workspace's candidates: a drafting task still waiting on the seat, of a kind switched on, and nothing else."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

CANDIDATES = Path(__file__).resolve().parents[2] / "document_deliverables" / "pickup" / "candidates.py"
TASK_Q = "01HQQQQQQQQQQQQQQQQQQQQQQQ"
TASK_NEW = "01HNNNNNNNNNNNNNNNNNNNNNNN"
TASK_DONE = "01HDDDDDDDDDDDDDDDDDDDDDDD"
NOW = "2031-03-04T12:00:00Z"


def _row(ts: str, state: str, **md: object) -> dict[str, object]:
    return {"ts": ts, "action_type": f"DRAFTING_TASK_{state}", "metadata": json.dumps(md)}


ROWS = [
    _row("2031-03-04T11:00:00Z", "SUBMITTED", task_id=TASK_Q, document_class="discovery_response", mode="draft"),
    _row("2031-03-04T11:00:01Z", "QUEUED", task_id=TASK_Q, reason="lane_unproven"),
    _row("2031-03-04T11:59:00Z", "SUBMITTED", task_id=TASK_NEW, document_class="discovery_response", mode="draft"),
    _row("2031-03-04T10:00:00Z", "SUBMITTED", task_id=TASK_DONE, document_class="discovery_response", mode="draft"),
    _row("2031-03-04T10:30:00Z", "DELIVERED", task_id=TASK_DONE),
]


def _candidates(tmp: Path, workrunner_kinds: list[str]) -> str:
    ws = {
        "workspaces": {
            "acme-law": {
                "app": "ops-acme-law",
                "seat_app": "hermes-acme-law",
                "finisher": {"enabled_kinds": []},
                "workrunner": {"enabled_kinds": workrunner_kinds},
            }
        }
    }
    (tmp / "ws.json").write_text(json.dumps(ws))
    (tmp / "rows").mkdir(exist_ok=True)
    (tmp / "rows" / "acme-law.json").write_text(json.dumps(ROWS))
    argv = [sys.executable, str(CANDIDATES), "--workspaces", str(tmp / "ws.json"), "--rows-dir", str(tmp / "rows")]
    return subprocess.run(  # noqa: S603 - argv is this interpreter, the script under test and temp paths; no shell
        [*argv, "--now", NOW], capture_output=True, text=True, check=True
    ).stdout


def test_a_task_waiting_on_the_seat_of_an_enabled_kind_is_the_work_runners(tmp_path: Path) -> None:
    out = _candidates(tmp_path, ["discovery_response"])
    # The task queued an hour ago; the one submitted a minute ago is not yet waiting long enough; the delivered one is
    # done.
    assert out.splitlines() == [f"CAND\tacme-law\tops-acme-law\t{TASK_Q}\tdiscovery_response\tworkrunner_queued"]


def test_nothing_when_no_kind_is_switched_on(tmp_path: Path) -> None:
    assert _candidates(tmp_path, []) == ""


# -- the handed request (docs/plans/document-deliverables/map.md) ---------------------------------------------

ROW_A = "01HAAAAAAAAAAAAAAAAAAAAAAA"
ROW_B = "01HBBBBBBBBBBBBBBBBBBBBBBB"
OWED = [
    {"id": ROW_B, "created_at": "2031-03-04T11:30:00.000Z", "taker": "workspace", "reason": "change_to_filed",
     "conversation_id": "CONV-B"},
    {"id": ROW_A, "created_at": "2031-03-04T11:00:00.000Z", "taker": "workspace", "reason": "could_not_reply",
     "conversation_id": "CONV-A"},
    {"id": "01HSSSSSSSSSSSSSSSSSSSSSSS", "created_at": "2031-03-04T10:00:00.000Z", "taker": "smd",
     "reason": "change_to_filed", "conversation_id": "CONV-B"},
    {"id": "01HTTTTTTTTTTTTTTTTTTTTTTT", "created_at": "2031-03-04T10:00:00.000Z", "taker": "", "reason": ""},
]  # fmt: skip


def _handed(
    tmp: Path, kinds: list[str], reasons: list[str] | None, finisher: list[str] | None = None, owed: list | None = None
) -> list[str]:
    _candidates(tmp, kinds)  # writes the workspaces file and the audit rows
    ws = json.loads((tmp / "ws.json").read_text())
    ws["workspaces"]["acme-law"]["finisher"] = {"enabled_kinds": finisher or []}
    if reasons is not None:
        ws["workspaces"]["acme-law"]["handover"] = {"reasons": reasons}
    (tmp / "ws.json").write_text(json.dumps(ws))
    (tmp / "rows" / "acme-law.owed.json").write_text(json.dumps(OWED if owed is None else owed))
    argv = [sys.executable, str(CANDIDATES), "--workspaces", str(tmp / "ws.json"), "--rows-dir", str(tmp / "rows")]
    out = subprocess.run([*argv, "--now", NOW], capture_output=True, text=True, check=True).stdout  # noqa: S603 - this interpreter and temp paths
    # The first six columns: the seventh, the row's keys, is tested by itself below.
    return ["\t".join(line.split("\t")[:6]) for line in out.splitlines() if "\tas_asked\thandover" in line]


def _handed_keys(tmp: Path, owed: list) -> dict[str, str]:
    """Row id -> the keys column of its candidate line ("" when none)."""
    _handed(tmp, ["memo"], ["change_to_filed"], owed=owed)
    argv = [sys.executable, str(CANDIDATES), "--workspaces", str(tmp / "ws.json"), "--rows-dir", str(tmp / "rows")]
    out = subprocess.run([*argv, "--now", NOW], capture_output=True, text=True, check=True).stdout  # noqa: S603 - this interpreter and temp paths
    cols = [line.split("\t") for line in out.splitlines() if "\tas_asked\thandover" in line]
    return {c[3]: (c[6] if len(c) > 6 else "") for c in cols}


def test_an_open_hand_over_row_of_a_listed_reason_is_the_workspaces_oldest_first(tmp_path: Path) -> None:
    got = _handed(tmp_path, ["memo"], ["change_to_filed", "could_not_reply"])
    assert got == [
        f"CAND\tacme-law\tops-acme-law\t{ROW_A}\tas_asked\thandover",
        f"CAND\tacme-law\tops-acme-law\t{ROW_B}\tas_asked\thandover",
    ]


def test_a_reason_the_workspace_does_not_list_or_a_row_back_with_smd_is_not_offered(tmp_path: Path) -> None:
    assert _handed(tmp_path, ["memo"], ["change_to_filed"]) == [
        f"CAND\tacme-law\tops-acme-law\t{ROW_B}\tas_asked\thandover"
    ]
    assert _handed(tmp_path, ["memo"], None) == []


def test_no_hand_over_is_offered_while_the_firms_runner_is_held(tmp_path: Path) -> None:
    """FALSIFIER: drop the held-runner check in handover_reasons and a handed request routes round #4500's hold."""
    assert _handed(tmp_path, [], ["change_to_filed", "could_not_reply"]) == []
    # The workspace still read for its other kinds: the hold alone keeps every handed request off.
    assert _handed(tmp_path, [], ["change_to_filed"], finisher=["revise_discovery_response"]) == []


ROW_C = "01HCCCCCCCCCCCCCCCCCCCCCCC"


def test_a_later_emails_row_in_the_same_thread_waits_behind_the_open_row(tmp_path: Path) -> None:
    """FALSIFIER: offer every row and two sittings work one thread at once, answering the same email twice."""
    later = {"id": ROW_C, "created_at": "2031-03-04T11:45:00.000Z", "taker": "workspace",
             "reason": "change_to_filed", "conversation_id": "CONV-B"}  # fmt: skip
    got = _handed(tmp_path, ["memo"], ["change_to_filed"], owed=[*OWED, later])
    assert got == [f"CAND\tacme-law\tops-acme-law\t{ROW_B}\tas_asked\thandover"]
    # The row ahead ended (delivered: no longer in the open read): the later one is next.
    rest = [r for r in OWED if r["id"] != ROW_B] + [later]
    got = _handed(tmp_path, ["memo"], ["change_to_filed"], owed=rest)
    assert got == [f"CAND\tacme-law\tops-acme-law\t{ROW_C}\tas_asked\thandover"]


def test_a_row_whose_thread_is_not_resolved_yet_is_not_offered(tmp_path: Path) -> None:
    bare = {"id": ROW_C, "created_at": "2031-03-04T11:45:00.000Z", "taker": "workspace", "reason": "change_to_filed"}
    assert _handed(tmp_path, ["memo"], ["change_to_filed"], owed=[bare]) == []


def test_a_hand_over_line_carries_its_matter_and_thread_as_hashes_never_the_number(tmp_path: Path) -> None:
    """FALSIFIER: print no keys and the claim cannot tell two rows' matters apart, so every request queues
    behind the one before (2026-12-15); print the number and a matter number reaches the tick's log."""
    import hashlib

    def h(tag: str, value: str) -> str:
        return tag + hashlib.sha256(f"{tag}:{value}".encode()).hexdigest()[:16]

    one = {"id": ROW_A, "created_at": "2031-03-04T11:00:00.000Z", "taker": "workspace", "reason": "change_to_filed",
           "conversation_id": "CONV-Q", "matter_number": "INV-0042"}  # fmt: skip
    two = {"id": ROW_B, "created_at": "2031-03-04T11:05:00.000Z", "taker": "workspace", "reason": "change_to_filed",
           "conversation_id": "CONV-R", "matter_number": " INV-0042 "}  # fmt: skip
    bare = {"id": ROW_C, "created_at": "2031-03-04T11:10:00.000Z", "taker": "workspace", "reason": "change_to_filed",
            "conversation_id": "CONV-S", "matter_number": ""}  # fmt: skip
    got = _handed_keys(tmp_path, [one, two, bare])
    assert got[ROW_A] == f"{h('m', 'INV-0042')},{h('t', 'CONV-Q')}"
    assert got[ROW_B].split(",")[0] == got[ROW_A].split(",")[0]  # the same matter, written with spaces round it
    assert got[ROW_C] == h("t", "CONV-S")  # no matter named yet: its thread alone
    assert all("INV" not in v for v in got.values())


HELD = {"id": ROW_A, "created_at": "2031-03-04T11:00:00.000Z", "taker": "workspace", "reason": "change_to_filed",
        "conversation_id": "CONV-H", "hold_at": "2031-03-04T11:05:00.000Z"}  # fmt: skip
BEHIND = {**HELD, "id": ROW_B, "created_at": "2031-03-04T11:30:00.000Z", "hold_at": ""}


def _ids(tmp: Path, *owed: dict) -> list[str]:
    return [line.split("\t")[3] for line in _handed(tmp, ["memo"], ["change_to_filed"], owed=list(owed))]


def test_a_row_held_for_the_firms_yes_blocks_no_other_and_is_still_offered(tmp_path: Path) -> None:
    """FALSIFIER: let it be first in its thread and a chronology asked for later in that thread waits for the yes;
    leave it out altogether and nobody reads it again, so the yes never starts it."""
    assert _ids(tmp_path, HELD, BEHIND) == [ROW_A, ROW_B]
    assert _ids(tmp_path, HELD, {**BEHIND, "hold_at": HELD["hold_at"]}) == [ROW_A, ROW_B]


def test_a_released_row_waits_behind_the_one_already_worked_in_its_thread(tmp_path: Path) -> None:
    released = {**HELD, "hold_at": ""}
    assert _ids(tmp_path, released, {**BEHIND, "claimed_at": "2031-03-04T11:31:00.000Z"}) == [ROW_B]
    assert _ids(tmp_path, released, BEHIND) == [ROW_A]
