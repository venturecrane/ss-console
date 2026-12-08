"""The exhibits keep nothing twice (2026-12-07): once an exhibit part is kept, its cut is removed; a cut too
large to keep is removed once its halves are asked for; a cut the Doorway refuses is halved, and a single
page it refuses is named as too large. Made-up cuts only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.chronology import exhibits

NAMES = {"exhibit": "Exhibit {number} - {file}.pdf", "exhibit_part": "Exhibit {number} - {file} (part {part}).pdf"}
ROWS = [{"cites": [{"file": "Ortho.pdf", "page": p} for p in (1, 2, 3, 4)]}]


class Ctx:
    """The Doorway's cut as a stand-in: each page weighs ``per_page`` bytes; ``refuse`` pages are refused."""

    def __init__(self, tmp: Path, per_page: int = 100, refuse: tuple[int, ...] = ()) -> None:
        self.tmp, self.per_page, self.refuse = tmp, per_page, refuse
        self.cuts: list[Path] = []
        self.kept: dict[str, bytes] = {}
        (tmp / "scratch").mkdir()
        (tmp / "cuts").mkdir()

    def read(self, target: str, query: dict[str, Any]) -> dict[str, Any]:
        assert target == "cut_pages"
        if any(p in self.refuse for p in query["pages"]):
            raise RuntimeError("ValueError: cut_oversize: 1 of 4 pages came out at 9 bytes, past 8")
        out = self.tmp / "cuts" / f"cut-{len(self.cuts)}.pdf"
        out.write_bytes(b"x" * self.per_page * len(query["pages"]))
        self.cuts.append(out)
        return {"path": str(out)}

    def scratch(self) -> str:
        return str(self.tmp / "scratch")

    def keep_file(self, name: str, file: str) -> dict[str, Any]:
        data = (self.tmp / "scratch" / file).read_bytes()
        self.kept[name] = data
        return {"name": name, "sha256": "0" * 64, "size": len(data)}


def test_a_kept_exhibits_cut_and_its_scratch_copy_are_removed(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path)
    got = exhibits.make(ctx, "M-1", ROWS, NAMES, 1)
    assert [e["name"] for e in got["exhibits"]] == ["Exhibit 1 - Ortho.pdf"]
    assert len(ctx.kept["Exhibit 1 - Ortho.pdf"]) == 400
    assert [p for p in ctx.cuts if p.exists()] == [] and list((tmp_path / "scratch").iterdir()) == []


def test_a_cut_too_large_to_keep_is_removed_once_its_halves_are_cut(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(exhibits, "MAX_KEPT_BYTES", 250)
    ctx = Ctx(tmp_path)
    got = exhibits.make(ctx, "M-1", ROWS, NAMES, 1)
    assert [e["pages"] for e in got["exhibits"]] == [[1, 2], [3, 4]]
    assert [p for p in ctx.cuts if p.exists()] == []  # the four-page cut and both halves: all gone


def test_a_cut_the_doorway_refuses_is_halved_and_a_refused_page_is_named(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path, refuse=(3,))
    got = exhibits.make(ctx, "M-1", ROWS, NAMES, 1)
    assert [e["pages"] for e in got["exhibits"]] == [[1, 2], [4]]
    assert got["too_large"] == [{"file": "Ortho.pdf", "page": 3}]


def test_any_other_refused_read_is_not_taken_for_a_large_cut(tmp_path: Path) -> None:
    class Broken(Ctx):
        def read(self, target: str, query: dict[str, Any]) -> dict[str, Any]:
            raise RuntimeError("KeyError: pages outside the file")

    with pytest.raises(RuntimeError, match="pages outside"):
        exhibits.make(Broken(tmp_path), "M-1", ROWS, NAMES, 1)
