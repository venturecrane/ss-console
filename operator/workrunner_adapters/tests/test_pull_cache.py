"""A matter pull resumes across readiness snapshot builds in its own cache, each cached file checked (pull_cache.py).

Run in the jobs venv (CI's runner half 1 extras), where the jobs runner's own resumable pull is importable. Invented
ids, names and bytes; the seat is stood in at the jobs runner's seat calls (list, mint, fetch).
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("jobs.matter.pull")

from jobs.matter import pull

from workrunner_adapters import pull_cache, readiness_disk, readiness_snapshot, seat_calls

REPO = Path(__file__).resolve().parents[3]
MATTER = "m-0001-invented"


class Cut(BaseException):
    """The build's limit reached mid-pull: the child is killed, whatever it was doing."""


class JobsSeat:
    """The seat as the jobs runner's pull reads it: a listing, minted links, and each file's bytes."""

    def __init__(self, files: dict[str, bytes], cut_after: int | None = None) -> None:
        self.files = dict(files)
        self.modified = {fid: "2026-12-01T00:00:00Z" for fid in files}
        self.cut_after, self.fetched = cut_after, []

    def list_files(self, matter_id: str) -> list[dict[str, Any]]:
        return [{"id": fid, "name": f"Doc {fid}", "size": len(data), "ext": ".pdf", "folderId": "fo-1",
                 "modified": self.modified[fid], "deleted": False} for fid, data in self.files.items()]  # fmt: skip

    #: After this many mints answered, every later one times out as a seat call capped at 300 s does.
    mint_ok: int | None = None

    def mint(self, matter_id: str, ids: list[str]) -> list[dict[str, Any]]:
        self.mints = getattr(self, "mints", 0) + 1
        if self.mint_ok is not None and self.mints > self.mint_ok:
            raise subprocess.TimeoutExpired("seat-probe.sh mint", 300)
        return [{"id": i, "url": f"https://files.invalid/{i}"} for i in ids]

    def fetch(self, url: str, dest: Path, size: Any) -> int:
        if self.cut_after is not None and len(self.fetched) >= self.cut_after:
            raise Cut()
        fid = url.rsplit("/", 1)[1]
        self.fetched.append(fid)
        dest.write_bytes(self.files[fid])
        return len(self.files[fid])


def _pull(tmp_path: Path, jobs_seat: JobsSeat, n: int, monkeypatch: pytest.MonkeyPatch,
          live: bool = False) -> dict[str, Any]:  # fmt: skip
    """One build's matter pull into its own scratch (``n``), handed the matter's cache under the snapshots root; a
    live sitting's (``live``) with none."""
    seat = seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None, scratch=tmp_path / "rb")
    monkeypatch.setattr(seat, "_ssh_seat", lambda: jobs_seat)
    monkeypatch.setattr(seat_calls, "READ_PAUSE_S", 0.0)
    monkeypatch.setattr(pull, "RETRY_PAUSE_SECONDS", 0.0)
    dest = tmp_path / f"build-{n}" / "inputs" / "matter"
    dest.mkdir(parents=True)
    args = {"matter_id": MATTER, "dest": str(dest)}
    if not live:
        args["cache"] = str(pull_cache.cache_dir(tmp_path / "snaps", MATTER))
    got = seat("pull_matter", args)
    return {**got, "laid": sorted(p.name for p in dest.iterdir() if not p.name.startswith("."))}


FILES = {f"f{n:02d}": f"%PDF invented file {n}".encode() for n in range(1, 21)}  # 20 files: three batches of 8


def test_a_build_cut_mid_pull_leaves_its_files_and_the_next_build_fetches_only_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = JobsSeat(FILES, cut_after=11)
    with pytest.raises(Cut):
        _pull(tmp_path, first, 1, monkeypatch)
    assert len(first.fetched) == 11
    second = JobsSeat(FILES)
    got = _pull(tmp_path, second, 2, monkeypatch)
    assert got["ok"] and got["files"] == 20 and len(got["laid"]) == 20
    assert sorted(second.fetched) == sorted(set(FILES) - set(first.fetched))  # only the rest
    third = JobsSeat(FILES)
    assert _pull(tmp_path, third, 3, monkeypatch)["files"] == 20 and third.fetched == []  # all held, none fetched
    cache = pull_cache.cache_dir(tmp_path / "snaps", MATTER)
    assert len(list((cache / "raw").iterdir())) == 20  # the cache keeps its own copies after laying them out


def test_a_file_changed_on_the_seat_or_damaged_in_the_cache_is_fetched_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _pull(tmp_path, JobsSeat(FILES), 1, monkeypatch)
    cache = pull_cache.cache_dir(tmp_path / "snaps", MATTER)
    (cache / "raw" / "f03.pdf").write_bytes(b"%PDF inv")  # a partial file left by a killed fetch
    changed = JobsSeat({**FILES, "f07": b"%PDF invented file 7, new version"})
    changed.modified["f07"] = "2026-12-10T00:00:00Z"
    got = _pull(tmp_path, changed, 2, monkeypatch)
    assert got["files"] == 20 and sorted(changed.fetched) == ["f03", "f07"]
    rows = {r["id"]: r for r in map(json.loads, (cache / "pulled.jsonl").read_text().splitlines())}
    assert rows["f07"]["sha256"] == hashlib.sha256(changed.files["f07"]).hexdigest()
    laid = tmp_path / "build-2" / "inputs" / "matter"
    assert any(p.read_bytes() == changed.files["f07"] for p in laid.iterdir() if p.is_file())


def test_a_pull_cache_is_evicted_with_snapshots_under_the_cap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _pull(tmp_path, JobsSeat(FILES), 1, monkeypatch)
    cache = pull_cache.cache_dir(tmp_path / "snaps", MATTER)
    assert readiness_disk.is_pull_cache(cache)
    got = readiness_disk.evict(tmp_path / "snaps", 0, in_use=[])
    assert got["evicted"] == 1 and not cache.exists() and got["skipped_not_snapshot"] == 0


@pytest.mark.parametrize("live", [False, True], ids=["snapshot-build", "live-sitting"])
def test_a_mint_that_times_out_stops_the_pull_at_once_and_never_lays_out_a_partial_matter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, live: bool
) -> None:
    """The 0d332fdd8 sweep: pulls sat 611 s and 1190 s with nothing fetched, each batch's link-mint timing out twice
    and the pull going on to the next batch, then trying them all twice more. Now the first mint that times out
    stops every later mint in that pull at once, and the pull ends a transport failure (asked again by the seat's
    read policy), live or in a build; the files fetched before it stay in the build's cache."""
    jobs_seat = JobsSeat(FILES)
    jobs_seat.mint_ok = 1  # the first batch's links come; the seat stops answering the second's
    got = _pull(tmp_path, jobs_seat, 1, monkeypatch, live=live)
    assert got["ok"] is False and got["error"] == "timeout_expired" and got["laid"] == []
    assert jobs_seat.mints == 1 + seat_calls.READ_TRIES  # one timed-out mint per try, never one per batch and pass
    assert sorted(jobs_seat.fetched) == sorted(FILES)[:8] or live  # the build fetched the first batch once only
    if not live:
        cache = pull_cache.cache_dir(tmp_path / "snaps", MATTER)
        facts = readiness_snapshot.pull_facts(cache)
        assert facts["files_ok"] == 8 and facts["files_tried"] == 8, facts  # the rest never tried, never "failed"


def test_a_failed_build_reads_its_pull_where_the_cache_holds_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review of the 0d332fdd8 sweep: ``snapshot.pull`` was missing because the facts read only the build's scratch,
    and the pull's log is in the matter's cache."""
    jobs_seat = JobsSeat(FILES)
    jobs_seat.mint_ok = 1
    _pull(tmp_path, jobs_seat, 1, monkeypatch)
    cache = pull_cache.cache_dir(tmp_path / "snaps", MATTER)
    snap, work = tmp_path / "snap", tmp_path / "work"
    snap.mkdir()
    work.mkdir()
    (snap / readiness_snapshot.PULL_CACHES).write_text(f"{cache}\n")
    facts = readiness_snapshot.build_facts({"seat_ops": {"pull_matter": {"open": 1}}}, work, snap)
    assert facts["pull"]["files_ok"] == 8 and facts["pull"]["bytes"] > 0
    assert readiness_snapshot.build_facts({}, work, None).get("pull") is None  # the scratch alone holds no log
