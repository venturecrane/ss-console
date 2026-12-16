"""A firm request's copy of its matter (handover_job ``to_monitor``, pull_cache ``matter_copy``): one copy per
matter, resumed sitting after sitting and row after row, fetched several files at once, and a copy the sitting's
deadline cut short ends ``continue`` with its count instead of being stopped at the wall.

Run in the jobs venv (CI's runner half 1 extras), where the jobs runner's own pull is importable. The seat is
stood in at the jobs runner's seat calls (list, mint, fetch); the prepare after the copy is a stand-in. Every id,
name and byte is invented.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import types
from pathlib import Path
from typing import Any

import pytest

pull = pytest.importorskip("jobs.matter.pull")

from workrunner_adapters import handover_job, pull_cache, seat_calls  # noqa: E402 - after the importorskip

REPO = Path(__file__).resolve().parents[3]
BIN = REPO / "operator" / "ops-machine" / "bin"
MATTER = "m-0001-invented"
ROW_A = "01JCPYA0000000000000000000"
ROW_B = "01JCPYB0000000000000000000"
FILES = {f"f{n:02d}": f"%PDF invented file {n}".encode() for n in range(1, 21)}  # 20 files: batches of 8, 8, 4


class Clock:
    """The pull's clock: a tick per fetch, so a deadline falls at a known file."""

    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, _s: float) -> None:
        pass


class Store:
    """The firm's files as the jobs runner's pull reads them: a listing, minted links, each file's bytes."""

    def __init__(self, files: dict[str, bytes], clock: Clock | None = None, latency: float = 0.0,
                 mint_latency: float = 0.0) -> None:  # fmt: skip
        self.files = dict(files)
        self.modified = {fid: "2026-12-01T00:00:00Z" for fid in files}
        self.clock, self.latency, self.mint_latency = clock, latency, mint_latency
        self.fetched: list[str] = []
        self.lock = threading.Lock()

    def list_files(self, matter_id: str) -> list[dict[str, Any]]:
        return [{"id": fid, "name": f"Doc {fid}", "size": len(data), "ext": ".pdf", "folderId": "fo-1",
                 "modified": self.modified[fid], "deleted": False} for fid, data in self.files.items()]  # fmt: skip

    def mint(self, matter_id: str, ids: list[str]) -> list[dict[str, Any]]:
        if self.mint_latency:
            time.sleep(self.mint_latency)
        return [{"id": i, "url": f"https://files.invalid/{i}"} for i in ids]

    def fetch(self, url: str, dest: Path, size: Any) -> int:
        if self.latency:
            time.sleep(self.latency)
        fid = url.rsplit("/", 1)[1]
        dest.write_bytes(self.files[fid])
        with self.lock:
            self.fetched.append(fid)
            if self.clock is not None:
                self.clock.now += 1.0
        return len(self.files[fid])


class Flaky(Store):
    """A store whose ``bad`` file fails once for a reason a retry fixes (the storage answering 503)."""

    def __init__(self, files: dict[str, bytes], clock: Clock, bad: str) -> None:
        super().__init__(files, clock)
        self.bad, self.failed = bad, 0

    def fetch(self, url: str, dest: Path, size: Any) -> int:
        if url.endswith("/" + self.bad) and not self.failed:
            self.failed = 1
            self.clock.now += 1.0  # type: ignore[union-attr]
            raise RuntimeError("HTTP 503 from the invented storage")
        return super().fetch(url, dest, size)


class Seat:
    """The seat call a request's route makes: the matter's pull is the real one, every other read stood in."""

    def __init__(self, tmp_path: Path, store: Store, monkeypatch: pytest.MonkeyPatch) -> None:
        self.real = seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None, scratch=tmp_path / "rb")
        monkeypatch.setattr(self.real, "_ssh_seat", lambda: store)
        self.ops: list[str] = []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.ops.append(op)
        if op == "pull_matter":
            return self.real(op, args)
        if op == "handover_mail":
            return {"ok": True, "request": {"text": "Please draft the brief."}, "thread": []}
        if op == "rules":
            Path(args["dest"]).write_text("1. The firm's caption.\n")
        return {"ok": True}


@pytest.fixture
def prepared(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """The stand-in prepare: READY at once, recording the matter folder it was handed."""
    calls: list[Path] = []

    def run(row_home: Path, matter_dir: Path, seat: Any, row: dict[str, Any], cap_usd: float,
            deadline: float | None = None) -> dict[str, Any]:  # fmt: skip
        calls.append(matter_dir)
        (row_home / "prepared").mkdir(parents=True, exist_ok=True)
        (row_home / "prepared" / "READY").write_text("")
        return {"state": "ready", "marker": "", "spent_usd": 0.0, "code": None}

    module = types.ModuleType("workrunner_adapters.prepare_matter")
    module.prepare = run  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "workrunner_adapters.prepare_matter", module)
    import workrunner_adapters

    monkeypatch.setattr(workrunner_adapters, "prepare_matter", module, raising=False)
    return calls


def _row(owed: str) -> dict[str, Any]:
    return {"id": owed, "reason": "request", "matter_id": MATTER, "matter_number": "2026-0001",
            "document_class": "memo", "envelope": {"lane": "drafting"}}  # fmt: skip


def _sitting(tmp_path: Path, owed: str, seat: Seat, until: float | None) -> str:
    home = tmp_path / "workrunner" / owed
    home.mkdir(parents=True, exist_ok=True)
    # ``until``: when the copy stops, the sitting's deadline less the copy's margin
    deadline = until + handover_job.COPY_MARGIN_S if until is not None else float("inf")
    return handover_job.to_monitor(seat, home, _row(owed), deadline=deadline)


def _laid(tmp_path: Path, owed: str) -> list[Path]:
    folder = tmp_path / "workrunner" / owed / "inputs" / "matter"
    return sorted(p for p in folder.iterdir() if p.is_file() and not p.name.startswith(".")) if folder.is_dir() else []


def _copy(tmp_path: Path) -> Path:
    return pull_cache.matter_copy(tmp_path / "workrunner", MATTER)


def test_a_copy_cut_by_its_deadline_continues_with_its_count_and_resumes_fetching_nothing_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prepared: list[Path]
) -> None:
    """FALSIFIER: start the copy over each sitting, or run it to the wall, and an 1,800-file matter never finishes."""
    clock = Clock()
    monkeypatch.setattr(pull, "time", clock)
    first = Store(FILES, clock)
    end = _sitting(tmp_path, ROW_A, Seat(tmp_path, first, monkeypatch), until=8.0)  # the deadline at file 8
    assert end == "continue:prepare.0.8" and len(first.fetched) == 8
    assert _laid(tmp_path, ROW_A) == [] and prepared == []  # nothing laid out or prepared from a part copy
    second = Store(FILES, clock)
    assert _sitting(tmp_path, ROW_A, Seat(tmp_path, second, monkeypatch), until=None) == "to_monitor"
    assert sorted(second.fetched) == sorted(set(FILES) - set(first.fetched))  # only the rest
    assert len(_laid(tmp_path, ROW_A)) == 20 and len(prepared) == 1


def test_a_file_changed_at_the_firm_or_damaged_in_the_copy_is_fetched_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prepared: list[Path]
) -> None:
    _sitting(tmp_path, ROW_A, Seat(tmp_path, Store(FILES), monkeypatch), until=None)
    (_copy(tmp_path) / "raw" / "f03.pdf").write_bytes(b"%PDF inv")  # a damaged copy: its sha256 no longer matches
    changed = Store({**FILES, "f07": b"%PDF invented file 7, a new and longer version"})
    changed.modified["f07"] = "2026-12-10T00:00:00Z"  # edited at the firm: a new size and modified time
    assert _sitting(tmp_path, ROW_B, Seat(tmp_path, changed, monkeypatch), until=None) == "to_monitor"
    assert sorted(changed.fetched) == ["f03", "f07"]
    assert any(p.read_bytes() == changed.files["f07"] for p in _laid(tmp_path, ROW_B))


def test_a_second_row_on_the_matter_carries_on_the_first_rows_copy_and_links_its_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prepared: list[Path]
) -> None:
    """A row cut mid-copy, then a second request on the same matter: the second fetches only the rest, and its
    matter folder is the copy's own files (hard links), never a second full copy on the disk."""
    clock = Clock()
    monkeypatch.setattr(pull, "time", clock)
    first = Store(FILES, clock)
    assert _sitting(tmp_path, ROW_A, Seat(tmp_path, first, monkeypatch), until=16.0) == "continue:prepare.0.16"
    second = Store(FILES, clock)
    assert _sitting(tmp_path, ROW_B, Seat(tmp_path, second, monkeypatch), until=None) == "to_monitor"
    assert len(second.fetched) == 4 and not set(second.fetched) & set(first.fetched)
    raw = {p.stat().st_ino for p in (_copy(tmp_path) / "raw").iterdir()}
    laid = _laid(tmp_path, ROW_B)
    assert len(laid) == 20 and {p.stat().st_ino for p in laid} == raw


def test_a_matter_another_row_is_copying_continues_with_the_copys_count_and_pulls_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prepared: list[Path]
) -> None:
    clock = Clock()
    monkeypatch.setattr(pull, "time", clock)
    _sitting(tmp_path, ROW_A, Seat(tmp_path, Store(FILES, clock), monkeypatch), until=8.0)
    store = Store(FILES)
    seat = Seat(tmp_path, store, monkeypatch)
    with pull_cache.matter_lock(_copy(tmp_path).parent) as held:
        assert held
        assert _sitting(tmp_path, ROW_B, seat, until=None) == "continue:prepare.0.8"
    assert store.fetched == [] and "library" not in seat.ops


def test_files_fetched_at_once_keep_one_copy_of_a_byte_duplicate(tmp_path: Path) -> None:
    same = b"%PDF the same invented bytes"
    store = Store({f"d{n}": same for n in range(8)}, latency=0.01)
    targets = [pull.target(f) for f in store.list_files(MATTER)]
    rows = pull.fetch_all(store, MATTER, targets, tmp_path, lambda _l: None, at_once=pull.AT_ONCE, until=1e18)
    assert all(r["ok"] for r in rows) and sum(1 for r in rows if r.get("path")) == 1
    assert sum(1 for r in rows if r.get("duplicate_of")) == 7 and len(list((tmp_path / "raw").iterdir())) == 1


def test_a_matter_copy_fetches_several_files_at_once_and_mints_ahead(tmp_path: Path) -> None:
    """Timed against a store with a per-file and a per-mint latency (an invented 48-file matter): the serial pull
    against the copy's. FALSIFIER: fetch one file after another and the copy runs at the serial rate."""
    files = {f"t{n:02d}": f"%PDF timed {n}".encode() for n in range(48)}
    rates = {}
    for at_once in (1, pull.AT_ONCE):
        store = Store(files, latency=0.04, mint_latency=0.08)
        targets = [pull.target(f) for f in store.list_files(MATTER)]
        began = time.monotonic()
        rows = pull.fetch_all(store, MATTER, targets, tmp_path / f"at-{at_once}", lambda _l: None, at_once=at_once)
        took = time.monotonic() - began
        assert all(r["ok"] for r in rows) and len(store.fetched) == 48
        rates[at_once] = 48 / took
    print(f"files per second: serial {rates[1]:.1f}, {pull.AT_ONCE} at once {rates[pull.AT_ONCE]:.1f}")
    assert rates[pull.AT_ONCE] >= 2.5 * rates[1]


def _claim(home: Path, *args: str, now: int) -> str:
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "OPS_FINISHER_NOW": str(now),
           "OPS_FINISHER_FREE_MB": "99999", "OPS_FINISHER_BOOT_ID": "boot-a", "OPS_FINISHER_LAUNCH": "true"}  # fmt: skip
    argv = [str(BIN / "ops-finisher-claim"), *args]
    return subprocess.run(argv, env=env, capture_output=True, text=True, check=True).stdout  # noqa: S603 - the script under test


def test_a_moving_copy_is_offered_again_by_the_claim_and_only_a_copy_that_stops_is_held(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prepared: list[Path]
) -> None:
    """The copy's ending is inside both patterns the marker passes: handover_job ``_PREPARE_MARK``, and the real
    claim's continue (``end`` refuses any other reason, exit 2); every sitting that copies more is offered again, and
    three sittings that copy nothing are held."""
    clock = Clock()
    monkeypatch.setattr(pull, "time", clock)
    ends = []
    for k in (1, 2):  # two sittings, each cut after a batch
        ends.append(_sitting(tmp_path, ROW_A, Seat(tmp_path, Store(FILES, clock), monkeypatch), until=clock.now + 8.0))
        assert ends[-1] == f"continue:prepare.0.{8 * k}"
        assert handover_job._PREPARE_MARK.fullmatch(ends[-1].removeprefix("continue:"))
    claims, t = tmp_path / "claims-home", 1_000_000
    claims.mkdir()
    assert _claim(claims, "start", ROW_A, "as_asked", "workrunner", now=t).split()[0] == "STARTED"
    for i, end in enumerate(ends):
        out = _claim(claims, "end", ROW_A, "1", "continue", end, now=t + 10 + 10 * i)
        assert out.split()[2] == "continue"
        _claim(claims, "start", ROW_A, "as_asked", "workrunner", now=t + 15 + 10 * i)
    at = t + 100  # a copy that moves no further: the same count again, and held on its third
    assert _claim(claims, "end", ROW_A, "1", "continue", ends[-1], now=at).split()[2] == "continue"
    _claim(claims, "start", ROW_A, "as_asked", "workrunner", now=at + 5)
    at += 10
    assert _claim(claims, "end", ROW_A, "1", "continue", ends[-1], now=at).split() == [
        "ENDED", ROW_A, "held", "workrunner_no_progress"
    ]  # fmt: skip


def test_a_file_failing_for_a_passing_reason_too_late_to_retry_is_fetched_next_sitting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prepared: list[Path]
) -> None:
    """The first pass ends 10 s before the copy's stop with one file answered 503: there is no time for the
    retry's pause, so the file is owed, not given up on. FALSIFIER: owe a retry only once the stop itself has
    passed and the file is laid out as not read, and the request goes on without it."""
    clock = Clock()
    monkeypatch.setattr(pull, "time", clock)
    first = Flaky(FILES, clock, "f05")
    assert _sitting(tmp_path, ROW_A, Seat(tmp_path, first, monkeypatch), until=30.0) == "continue:prepare.0.19"
    assert clock.now == 20.0 and prepared == []  # 10 s before the stop, under the 20 s retry pause
    second = Store(FILES, clock)
    assert _sitting(tmp_path, ROW_A, Seat(tmp_path, second, monkeypatch), until=None) == "to_monitor"
    assert second.fetched == ["f05"] and len(_laid(tmp_path, ROW_A)) == 20
