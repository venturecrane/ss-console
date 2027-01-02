"""One downloader for every kind of work.

Two things this file holds:

* **The mint policies are declared, not merged.** The chronology retries once
  after five seconds and puts the second failure's reason on every row; the
  kinds of work pause two then four seconds. FALSIFIER: give ``STAGES`` the kinds'
  pauses and the first test sees ``[5.0]`` become ``[2.0, 4.0]``.
* **The chronology takes a file edited since the listing** (P1), as the demand
  pull already did, and still refuses the storage service's error document.
  FALSIFIER: drop ``refuse_error_body`` in ``fetch_one`` and the NoSuchKey body
  is returned as the file.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from document_deliverables.matter_file.papers import pull as matter_pull

NOSUCHKEY = b'<?xml version="1.0" encoding="UTF-8"?>\n<Error><Code>NoSuchKey</Code></Error>'


class _Seat:
    """A seat whose mint fails ``mint_fails`` times and whose fetch serves ``body``."""

    def __init__(self, body: bytes = b"x" * 10, mint_fails: int = 0) -> None:
        self.body, self.mint_fails = body, mint_fails
        self.fetches: list[Any] = []

    def mint(self, matter_id: str, ids: list[str]) -> list[dict[str, Any]]:
        if self.mint_fails:
            self.mint_fails -= 1
            raise RuntimeError("boom")
        return [{"id": i, "url": f"https://fake.invalid/{i}"} for i in ids]

    def fetch(self, url: str, dest: Path, expected: int | None) -> int:
        self.fetches.append(expected)
        dest.write_bytes(self.body)
        if expected is not None and expected != len(self.body):
            raise RuntimeError(f"size mismatch: got {len(self.body)}, expected {expected}; re-pull")
        return len(self.body)


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    out: list[float] = []
    monkeypatch.setattr(matter_pull.time, "sleep", out.append)
    return out


def test_each_work_kind_mints_by_its_own_declared_policy(sleeps: list[float]) -> None:
    said: list[str] = []
    got = matter_pull.mint(_Seat(mint_fails=2), "m", ["a"], said.append, matter_pull.STAGES)
    assert got == {"a": {"id": "a", "error": "mint failed twice: boom"}}
    assert sleeps == [5.0] and said == ["MINT FAIL (boom); retrying once"]
    sleeps.clear()
    said.clear()
    got = matter_pull.mint(_Seat(mint_fails=2), "m", ["a"], said.append, matter_pull.WORK_KINDS)
    assert got == {"a": {"id": "a", "error": "mint failed twice"}}
    assert sleeps == [2.0, 4.0] and len(said) == 2
    assert matter_pull.mint(_Seat(mint_fails=1), "m", ["a"], said.append)["a"]["url"]


def test_a_file_edited_since_listing_is_taken_and_an_error_body_is_not(tmp_path: Path) -> None:
    seat = _Seat(b"y" * 50)
    got, changed = matter_pull.fetch_one(seat, "u", tmp_path / "a.pdf", 40, refuse_error_body=True)
    assert (got, changed) == (50, {"size_changed": {"listed": 40, "fetched": 50}})
    assert seat.fetches == [40, None]
    seat = _Seat(NOSUCHKEY)
    with pytest.raises(RuntimeError, match="size mismatch"):
        matter_pull.fetch_one(seat, "u", tmp_path / "b.pdf", 40, refuse_error_body=True)
    # Litigation keeps the body: it records the file as missing in Smokeball.
    assert matter_pull.fetch_one(_Seat(NOSUCHKEY), "u", tmp_path / "c.pdf", 40)[1]["size_changed"]
