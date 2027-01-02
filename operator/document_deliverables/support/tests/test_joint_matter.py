"""A joint matter: two clients, each one runner task, on a copy of the shared fictional matter.

The second client's records are some of the first's (the stand-in kind plans only the orthopedic notes for
a client named Lionel), so every page the second task plans is one the first plans too: the seat debits the
DISTINCT pages, and the allowance check and the delivery record count them once.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.tests import chron_support as kind
from document_deliverables.support import chron_inputs
from document_deliverables.coordinator import seat_task
from document_deliverables.seat.calls import seat_chron_task
from document_deliverables.support.tests.chron_fakes import TASK, ChronSeat, FakeTools, FakeWorker

STAND_IN = Path(__file__).parent / "chron_kind"
DANA = {"unit": "dana", "client_name": "Dana Whitcombe", "surname": "Whitcombe", "dob": "03/17/1984",
        "folder_prefix": "Dana"}  # fmt: skip
LIONEL = {"unit": "lionel", "client_name": "Lionel Whitcombe", "surname": "Whitcombe", "dob": "11/02/1951",
          "folder_prefix": "Lionel"}  # fmt: skip


class JointSeat(ChronSeat):
    """The fixture's matter, copied into the test's own folder, with two clients."""

    def __init__(self, root: Path, units: list[dict[str, Any]], **kw: Any) -> None:
        super().__init__(**kw)
        self.root, self.units = root, units
        self.more_clients = [{"name": "Lionel Whitcombe", "birth_date": "1951-11-02", "other_names": []}]

    def matter(self) -> dict[str, tuple[str, bytes]]:
        out = {}
        for n, f in enumerate(json.loads((self.root / "manifest.json").read_text())["files"], 1):
            texts = [
                (self.root / p["text"]).read_text() if p.get("text") and p["has_text_layer"] else "" for p in f["pages"]
            ]
            out[f"f{n}"] = (f["file"], json.dumps({"pages": texts}).encode())
        return out

    def op_matter_listing(self, matter_id: str) -> dict[str, Any]:
        rows = [
            {"id": k, "name": n, "ext": "", "size": len(d), "folderId": "fo"} for k, (n, d) in self.matter().items()
        ]
        return {"ok": True, "files": rows}


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(seat_task, "PACK_KINDS", STAND_IN)
    monkeypatch.setattr(seat_chron_task.chron_records, "Poppler", FakeTools)
    copy = tmp_path / "fixture"
    shutil.copytree(kind.FIXTURE, copy)
    return copy


def _run(tmp: Path, seat: ChronSeat) -> str:
    return seat_task.run_task(TASK, home_root=tmp / "workrunner", seat=seat, make_worker=FakeWorker, cap_usd=20.0)


def _inputs(tmp: Path, unit: str) -> dict[str, Any]:
    from document_deliverables.runs.core import store

    st = store.Store(tmp / "workrunner" / TASK / "state" / unit / "state.db")
    return json.loads(st.conn.execute("SELECT inputs_json FROM jobs").fetchone()[0])


def test_each_client_s_task_is_told_the_other_clients_with_their_birth_dates_and_other_names(
    tmp_path: Path, root: Path
) -> None:
    seat = JointSeat(root, [DANA, LIONEL], pages_left=100)
    seat.more_clients[0]["other_names"] = ["Leo Whitcombe"]
    assert _run(tmp_path, seat) == "delivered"
    assert _inputs(tmp_path, "dana")["co_clients"] == [
        {"name": "Lionel Whitcombe", "birth_date": "1951-11-02", "other_names": ["Leo Whitcombe"]}
    ]
    assert _inputs(tmp_path, "lionel")["co_clients"] == [
        {"name": "Dana Whitcombe", "birth_date": "1984-03-17", "other_names": []}
    ]


def test_a_single_client_matter_names_no_co_client_and_an_unmatched_client_never_names_itself() -> None:
    seat = ChronSeat()
    sitting = seat_chron_task.Sitting(TASK, Path("/nonexistent"), seat, seat.envelope(), {"limits": {}})
    sitting.facts["clients"] = [{"name": "Dana  Whitcombe", "birth_date": "1984-03-17", "other_names": []}]
    assert chron_inputs.co_clients(sitting, sitting.units[0]) == []
    sitting.facts["clients"] = [{"name": "Dana Q. Whitcombe", "birth_date": "1984-03-17", "other_names": []}]
    assert chron_inputs.co_clients(sitting, sitting.units[0]) == []  # not found by name: no contact is named


def test_the_allowance_check_counts_a_page_two_clients_read_once(tmp_path: Path, root: Path) -> None:
    # 12 distinct pages; the second client's 4 are among them. Counted per client it would be 16, past 12.
    seat = JointSeat(root, [DANA, LIONEL], pages_left=12)
    assert _run(tmp_path, seat) == "delivered"
    assert "chron_hold_allowance" not in seat.ops
    read = seat.delivered["record"]["read"]
    assert sum(len(r["pages"]) for r in read) == 12  # the record debits the same distinct pages


def test_each_client_s_task_is_checked_before_it_files_with_every_page_planned_so_far(
    tmp_path: Path, root: Path
) -> None:
    # The second client's own 4 pages fit 8; with the first client's they are 12, which does not.
    seat = JointSeat(root, [LIONEL, DANA], pages_left=8)
    assert _run(tmp_path, seat) == "waiting_allowance:12_pages,8_left,0_approved"
    assert seat.delivered is None and seat.ops.count("file") == 1  # the first client's alone was filed
    assert [a for op, a in seat.calls if op == "chron_hold_allowance"] == [
        {"task": TASK, "pages": 12, "left": 8, "over": 4}
    ]
