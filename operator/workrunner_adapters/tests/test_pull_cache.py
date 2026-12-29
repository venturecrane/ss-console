"""A matter pull resumes across readiness snapshot builds in its own cache, each cached file checked (pull_cache.py).

Run in the jobs venv (CI's runner half 1 extras), where the task runner's own resumable pull is importable. Invented
ids, names and bytes; the seat is stood in at the task runner's seat calls (list, mint, fetch).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("tasks.matter.pull")

from workrunner_adapters import pull_cache, readiness_disk, seat_calls

REPO = Path(__file__).resolve().parents[3]
MATTER = "m-0001-invented"


class Cut(BaseException):
    """The build's limit reached mid-pull: the child is killed, whatever it was doing."""


class JobsSeat:
    """The seat as the task runner's pull reads it: a listing, minted links, and each file's bytes."""

    def __init__(self, files: dict[str, bytes], cut_after: int | None = None) -> None:
        self.files = dict(files)
        self.modified = {fid: "2026-12-01T00:00:00Z" for fid in files}
        self.cut_after, self.fetched = cut_after, []

    def list_files(self, matter_id: str) -> list[dict[str, Any]]:
        return [{"id": fid, "name": f"Doc {fid}", "size": len(data), "ext": ".pdf", "folderId": "fo-1",
                 "modified": self.modified[fid], "deleted": False} for fid, data in self.files.items()]  # fmt: skip

    def mint(self, matter_id: str, ids: list[str]) -> list[dict[str, Any]]:
        return [{"id": i, "url": f"https://files.invalid/{i}"} for i in ids]

    def fetch(self, url: str, dest: Path, size: Any) -> int:
        if self.cut_after is not None and len(self.fetched) >= self.cut_after:
            raise Cut()
        fid = url.rsplit("/", 1)[1]
        self.fetched.append(fid)
        dest.write_bytes(self.files[fid])
        return len(self.files[fid])


def _pull(tmp_path: Path, jobs_seat: JobsSeat, n: int, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """One build's matter pull into its own scratch (``n``), handed the matter's cache under the snapshots root."""
    seat = seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None, scratch=tmp_path / "rb")
    monkeypatch.setattr(seat, "_ssh_seat", lambda: jobs_seat)
    dest = tmp_path / f"build-{n}" / "inputs" / "matter"
    dest.mkdir(parents=True)
    cache = pull_cache.cache_dir(tmp_path / "snaps", MATTER)
    got = seat("pull_matter", {"matter_id": MATTER, "dest": str(dest), "cache": str(cache)})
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


def test_the_matter_listing_gives_each_files_last_change_from_the_vendors_own_rows(tmp_path: Path, monkeypatch) -> None:
    """The real op over vendor-shaped rows, through the task runner's own listing (tasks/seat.py ``normalize_file``).
    FALSIFIER: keep a key the rows do not have and every file's date is empty, as on a real matter of 46,011 files."""
    from tasks.seat import ClientSeat  # pyright: ignore[reportMissingImports] - the task runner, this venv's

    rows = [
        {"id": "d-1", "fileName": "Intake.pdf", "sizeBytes": 10, "fileExtension": ".pdf", "folder": {"id": "fo-1"},
         "dateCreated": "2026-11-01T09:00:00Z", "dateModified": "2026-12-02T10:00:00Z", "isDeleted": False},
        {"id": "d-2", "name": "Bill.pdf", "size": 20, "fileExtension": ".pdf", "folder": {"id": "fo-1"},
         "dateCreated": "2026-11-03T09:00:00Z", "isDeleted": False},
        {"id": "d-3", "name": "Gone.pdf", "dateModified": "2026-12-03T00:00:00Z", "isDeleted": True},
    ]  # fmt: skip

    class Client:
        def get(self, path: str, **_kw: Any) -> dict[str, Any]:
            if path.endswith("/documents/folders"):  # the folder tree: one folder, the bill rule reads its path
                return {"value": [{"folders": [{"id": "fo-1", "name": "Medical Bills"}]}]}
            if "/documents/folders/" in path:
                return {"value": [{"folders": []}]}
            return {"value": rows}

    seat = seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None, scratch=tmp_path / "rb")
    monkeypatch.setattr(seat, "_ssh_seat", lambda: ClientSeat(Client()))
    got = seat("matter_listing", {"matter_id": MATTER})
    assert got == {"ok": True, "files": [
        {"id": "d-1", "name": "Intake.pdf", "ext": ".pdf", "size": 10, "folderId": "fo-1", "updated": "2026-12-02T10:00:00Z",
         "modified": "2026-12-02T10:00:00Z", "created": "2026-11-01T09:00:00Z", "folder": "Medical Bills"},
        {"id": "d-2", "name": "Bill.pdf", "ext": ".pdf", "size": 20, "folderId": "fo-1", "updated": "2026-11-03T09:00:00Z",
         "modified": None, "created": "2026-11-03T09:00:00Z", "folder": "Medical Bills"},  # no change time given
    ]}  # fmt: skip
