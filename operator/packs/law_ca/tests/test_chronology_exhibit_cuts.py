"""The exhibits keep nothing twice (2026-12-07): once an exhibit part is kept, its cut is removed; a cut too
large to keep is removed once its halves are asked for; a cut the Doorway refuses is halved, and a single
page it refuses is named as too large. Made-up cuts only. The exhibits' shape (one per provider) is
test_chronology_provider_exhibits.py's."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.chronology import exhibits

ROWS = [{"entries": ["v1"], "date": "2025-03-04", "cites": [{"file": "Ortho.pdf", "page": p} for p in (1, 2, 3, 4)]}]
ENTRIES = [
    {"id": "v1", "provider": "Ortho Clinic", "date": "2025-03-04"},
    {"id": "v2", "provider": "Bill Co", "date": "2025-04-01"},
]
ORTHO = "Exhibit 1 - Ortho Clinic - 03-04-2025 - 03-04-2025 (Medical Records)"


def _make(ctx: Any, rows: list[dict[str, Any]] = ROWS, start: int = 1) -> dict[str, Any]:
    return exhibits.make(ctx, "M-1", rows, ENTRIES, {}, start)


def _pages(made: dict[str, Any]) -> list[list[int]]:
    return [[p for _f, p in e["pages"]] for e in made["exhibits"]]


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
        pages = [p for piece in query.get("pieces") or [query] for p in piece["pages"]]
        if any(p in self.refuse for p in pages):
            raise RuntimeError("ValueError: cut_oversize: 1 of 4 pages came out at 9 bytes, past 8")
        out = self.tmp / "cuts" / f"cut-{len(self.cuts)}.pdf"
        out.write_bytes(b"x" * self.per_page * len(pages))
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
    got = _make(ctx)
    assert [e["name"] for e in got["exhibits"]] == [f"{ORTHO}.pdf"]
    assert len(ctx.kept[f"{ORTHO}.pdf"]) == 400
    assert [p for p in ctx.cuts if p.exists()] == [] and list((tmp_path / "scratch").iterdir()) == []


def test_a_cut_too_large_to_keep_is_removed_once_its_halves_are_cut(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(exhibits, "MAX_KEPT_BYTES", 250)
    ctx = Ctx(tmp_path)
    got = _make(ctx)
    assert _pages(got) == [[1, 2], [3, 4]]
    assert [p for p in ctx.cuts if p.exists()] == []  # the four-page cut and both halves: all gone


def test_a_cut_the_doorway_refuses_is_halved_and_a_refused_page_is_named(tmp_path: Path) -> None:
    ctx = Ctx(tmp_path, refuse=(3,))
    got = _make(ctx)
    assert _pages(got) == [[1, 2], [4]]
    assert got["too_large"] == [{"file": "Ortho.pdf", "page": 3, "reason": "too_large"}]


def test_any_other_refused_read_is_not_taken_for_a_large_cut(tmp_path: Path) -> None:
    class Broken(Ctx):
        def read(self, target: str, query: dict[str, Any]) -> dict[str, Any]:
            raise RuntimeError("KeyError: pages outside the file")

    with pytest.raises(RuntimeError, match="pages outside"):
        _make(Broken(tmp_path))


def test_parts_are_numbered_over_the_cuts_made_and_a_provider_with_none_takes_no_exhibit_number(
    tmp_path: Path,
) -> None:
    # Review 2026-12-07: a refusal inside a split left "(part 1)" and "(part 3)" with no part 2, and a file
    # whose only cited page was refused still used a number, so the firm saw Exhibit 2 then Exhibit 4.
    entries = [*ENTRIES, {"id": "v3", "provider": "Photo Lab", "date": "2025-03-10"}]
    rows = [
        {"entries": ["v1"], "date": "2025-03-04", "cites": [{"file": "Ortho.pdf", "page": p} for p in (6, 7, 8)]},
        {"entries": ["v3"], "date": "2025-03-10", "cites": [{"file": "Photo.pdf", "page": 9}]},
        {"entries": ["v2"], "date": "2025-04-01", "cites": [{"file": "Bill.pdf", "page": 1}]},
    ]

    class Refusing(Ctx):
        def read(self, target: str, query: dict[str, Any]) -> dict[str, Any]:
            if query["file"] in ("Ortho.pdf", "Photo.pdf") and {7, 9} & set(query["pages"]):
                raise RuntimeError("ValueError: cut_oversize: came out past its pages")
            return super().read(target, query)

    got = exhibits.make(Refusing(tmp_path), "M-1", rows, entries, {}, 1)
    assert [e["name"] for e in got["exhibits"]] == [
        f"{ORTHO} (part 1).pdf",
        f"{ORTHO} (part 2).pdf",
        "Exhibit 2 - Bill Co - 04-01-2025 - 04-01-2025 (Medical Records & Bills).pdf",
    ]
    assert [(e["file"], [p for _f, p in e["pages"]]) for e in got["exhibits"]] == [
        ("Ortho.pdf", [6]),
        ("Ortho.pdf", [8]),
        ("Bill.pdf", [1]),
    ]
    assert got["too_large"] == [
        {"file": "Ortho.pdf", "page": 7, "reason": "too_large"},
        {"file": "Photo.pdf", "page": 9, "reason": "too_large"},
    ]


def test_a_split_with_one_part_made_is_named_as_a_whole_exhibit(tmp_path: Path) -> None:
    rows = [{"entries": ["v1"], "date": "2025-03-04", "cites": [{"file": "Ortho.pdf", "page": p} for p in (6, 7)]}]

    class Refusing(Ctx):
        def read(self, target: str, query: dict[str, Any]) -> dict[str, Any]:
            if 7 in query["pages"]:
                raise RuntimeError("ValueError: cut_oversize: came out past its pages")
            return super().read(target, query)

    assert [e["name"] for e in _make(Refusing(tmp_path), rows, 3)["exhibits"]] == [
        "Exhibit 3 - Ortho Clinic - 03-04-2025 - 03-04-2025 (Medical Records).pdf"
    ]


def test_the_notes_say_why_each_page_was_not_made_into_an_exhibit() -> None:
    from packs.law_ca.chronology import paper
    from packs.law_ca.tests import chron_support

    found = {
        "exhibits_too_large": [
            {"file": "Ortho.pdf", "page": 7, "reason": "too_large"},
            {"file": "Scan.pdf", "page": 2, "reason": "unreadable"},
            {"file": "Old.pdf", "page": 4},  # a step saved before reasons were given
        ]
    }
    text = chron_support.text_of(paper.review_notes(chron_support.load_words(), found))
    assert "Ortho.pdf p. 7 is too large a page to make into an exhibit" in text
    assert "Scan.pdf p. 2 could not be cut from its file to make into an exhibit" in text
    assert "Old.pdf p. 4 is too large a page to make into an exhibit" in text
