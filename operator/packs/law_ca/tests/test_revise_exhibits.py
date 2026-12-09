"""A revision's exhibits (documents/revise/exhibits.py): untouched unless asked; weighed before any cut."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.chronology import exhibits as chron_exhibits
from packs.law_ca.documents.revise import exhibits

#: Invented sources: bytes and pages.
SOURCES = {"Ortho Records.pdf": (40_000, 40), "Exhibit 3 - PT Records.pdf": (9_000, 9)}


class Ctx:
    """The Doorway's two reads as a fake: a cut weighs its source's bytes per page times its pages."""

    def __init__(self, tmp: Path) -> None:
        self.tmp, self.reads, self.kept = tmp, [], {}
        (tmp / "scratch").mkdir()

    def read(self, target: str, query: dict[str, Any]) -> dict[str, Any]:
        self.reads.append((target, query))
        if target == "pdf_facts":
            size, pages = SOURCES[query["file"]]
            return {"bytes": size, "pages": pages}
        pieces = query.get("pieces") or [{"file": query["file"], "pages": query["pages"]}]
        weight = sum(SOURCES[p["file"]][0] // SOURCES[p["file"]][1] * len(p["pages"]) for p in pieces)
        out = self.tmp / f"cut-{len(self.reads)}.pdf"
        out.write_bytes(b"x" * weight)
        return {"path": str(out)}

    def scratch(self) -> str:
        return str(self.tmp / "scratch")

    def keep_file(self, name: str, file: str) -> dict[str, Any]:
        data = (self.tmp / "scratch" / file).read_bytes()
        self.kept[name] = data
        return {"name": name, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}


@pytest.fixture
def delivered(tmp_path: Path) -> Path:
    folder = tmp_path / "delivered"
    folder.mkdir()
    (folder / "Responses SI 1.docx").write_bytes(b"PK")
    (folder / "Exhibit 3 - PT Records.pdf").write_bytes(b"x" * 9_000)
    return folder


def _cuts(ctx: Ctx) -> list[dict[str, Any]]:
    return [q for t, q in ctx.reads if t == "cut_pages"]


def test_a_revision_that_asks_no_exhibit_change_touches_none(tmp_path: Path, delivered: Path) -> None:
    ctx = Ctx(tmp_path)
    changes = [{"kind": "shorten", "file": "Responses SI 1.docx", "target": "7", "part": "objections"}]
    assert exhibits.make_all(ctx, "M-1", changes, delivered) == {"exhibits": [], "stop": None, "touched": []}
    assert ctx.reads == []  # nothing read, nothing cut, nothing kept


def test_a_new_exhibit_is_cut_from_the_pages_named_and_numbered_on_from_the_delivered(
    tmp_path: Path, delivered: Path
) -> None:
    ctx = Ctx(tmp_path)
    changes = [
        {"kind": "exhibit_add", "source": {"file": "Ortho Records.pdf", "pages": [3, 1, 2]}},
        {"kind": "exhibit_add", "source": {"file": "Ortho Records.pdf", "pages": [9]}},
    ]
    got = exhibits.make_all(ctx, "M-1", changes, delivered)
    assert got["stop"] is None
    assert [(e["name"], e["pages"], e["size"]) for e in got["exhibits"]] == [
        ("Exhibit 4 - Ortho Records.pdf", [1, 2, 3], 3_000),
        ("Exhibit 5 - Ortho Records.pdf", [9], 1_000),
    ]


def test_a_new_exhibit_estimated_past_the_ceiling_is_cut_in_halves_before_any_cut_that_large(
    tmp_path: Path, delivered: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for module in (exhibits, chron_exhibits):
        monkeypatch.setattr(module, "MAX_KEPT_BYTES", 10_000)
    ctx = Ctx(tmp_path)
    change = {"kind": "exhibit_add", "source": {"file": "Ortho Records.pdf", "pages": list(range(1, 21))}}
    got = exhibits.make_all(ctx, "M-1", [change], delivered)
    assert got["stop"] is None and len(got["exhibits"]) == 2  # 20 pages at 1,000 bytes: two parts of 10
    assert all(len(q["pages"]) <= 10 for q in _cuts(ctx))  # no cut was ever asked past the estimate
    assert [e["name"] for e in got["exhibits"]][0] == "Exhibit 4 - Ortho Records (part 1 of 2).pdf"


def test_pages_added_to_a_delivered_exhibit_are_copied_after_its_own_and_file_as_its_new_version(
    tmp_path: Path, delivered: Path
) -> None:
    ctx = Ctx(tmp_path)
    change = {"kind": "exhibit_add", "exhibit": "Exhibit 3 - PT Records.pdf", "mode": "append",
              "source": {"file": "Ortho Records.pdf", "pages": [4, 5]}}  # fmt: skip
    got = exhibits.make_all(ctx, "M-1", [change], delivered)
    assert got["stop"] is None and got["touched"] == ["Exhibit 3 - PT Records.pdf"]
    (made,) = got["exhibits"]
    assert made["revises"] == "Exhibit 3 - PT Records.pdf" and made["size"] == 9_000 + 2_000
    assert _cuts(ctx)[0]["pieces"] == [
        {"file": "Exhibit 3 - PT Records.pdf", "pages": list(range(1, 10))},
        {"file": "Ortho Records.pdf", "pages": [4, 5]},
    ]


def test_an_append_estimated_past_the_ceiling_is_held_and_nothing_is_cut(
    tmp_path: Path, delivered: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(exhibits, "MAX_KEPT_BYTES", 10_000)
    ctx = Ctx(tmp_path)
    change = {"kind": "exhibit_add", "exhibit": "Exhibit 3 - PT Records.pdf", "mode": "append",
              "source": {"file": "Ortho Records.pdf", "pages": [1, 2]}}  # fmt: skip
    got = exhibits.make_all(ctx, "M-1", [change], delivered)
    assert got["stop"] == exhibits.STOP_TOO_LARGE and got["exhibits"] == []
    assert _cuts(ctx) == [] and ctx.kept == {}  # weighed only: nothing cut, nothing kept


def test_a_replaced_exhibit_is_the_pages_named_alone(tmp_path: Path, delivered: Path) -> None:
    ctx = Ctx(tmp_path)
    change = {"kind": "replace", "exhibit": "Exhibit 3 - PT Records.pdf", "mode": "replace",
              "source": {"file": "Ortho Records.pdf", "pages": [7]}}  # fmt: skip
    (made,) = exhibits.make_all(ctx, "M-1", [change], delivered)["exhibits"]
    assert made["revises"] == "Exhibit 3 - PT Records.pdf" and made["size"] == 1_000


def test_an_exhibit_change_with_no_pages_or_an_unknown_exhibit_is_held(tmp_path: Path, delivered: Path) -> None:
    ctx = Ctx(tmp_path)
    no_pages = {"kind": "exhibit_add", "source": {"file": "Ortho Records.pdf", "pages": []}}
    assert exhibits.make_all(ctx, "M-1", [no_pages], delivered)["stop"] == exhibits.STOP_NO_SOURCE
    unknown = {"kind": "exhibit_add", "exhibit": "Exhibit 9.pdf", "mode": "append",
               "source": {"file": "Ortho Records.pdf", "pages": [1]}}  # fmt: skip
    assert exhibits.make_all(ctx, "M-1", [unknown], delivered)["stop"] == exhibits.STOP_NO_SOURCE


def test_the_flat_change_form_source_and_pages_side_by_side_is_read_the_same(tmp_path: Path, delivered: Path) -> None:
    ctx = Ctx(tmp_path)
    change = {"kind": "exhibit_add", "exhibit": "Exhibit 3 - PT Records.pdf", "source": "Ortho Records.pdf",
              "pages": [4, 5]}  # fmt: skip
    (made,) = exhibits.make_all(ctx, "M-1", [change], delivered)["exhibits"]
    assert made["revises"] == "Exhibit 3 - PT Records.pdf" and made["size"] == 11_000  # appended: the default


# ---- review 2026-12-07 finding 11 and review 2's R2-4 (made-up sources) ----------------------------------


@pytest.mark.parametrize(
    "source",
    [
        {"file": "Bill.docx", "pages": ["3-5"]},  # not a PDF the Doorway can cut: pdf_facts refuses it
        {"file": "Ortho Records.pdf", "pages": [0]},
        {"file": "Ortho Records.pdf", "pages": [41]},  # past the source's 40 pages
        {"file": "Ortho Records.pdf", "pages": ["three"]},
        {"file": "Ortho Records.pdf", "pages": ["9-3"]},
    ],
)
def test_a_source_or_pages_code_cannot_cut_is_the_declared_stop_and_nothing_is_cut(
    tmp_path: Path, delivered: Path, source: dict[str, Any]
) -> None:
    ctx = Ctx(tmp_path)
    got = exhibits.make_all(ctx, "M-1", [{"kind": "exhibit_add", "source": source}], delivered)
    assert got["stop"] == exhibits.STOP_NO_SOURCE and got["exhibits"] == [] and _cuts(ctx) == []


def test_a_page_range_is_the_pages_it_spans_and_a_new_exhibit_follows_the_delivered_scheme(
    tmp_path: Path, delivered: Path
) -> None:
    (delivered / "Exhibit 3 - PT Records.pdf").rename(delivered / "Exhibit B - PT RECORDS.pdf")
    ctx = Ctx(tmp_path)
    change = {
        "kind": "exhibit_add",
        "title": "ORTHO RECORDS",
        "source": {"file": "Ortho Records.pdf", "pages": ["3-5", 9]},
    }
    (made,) = exhibits.make_all(ctx, "M-1", [change], delivered)["exhibits"]
    assert made["pages"] == [3, 4, 5, 9] and made["label"] == "C"
    assert made["name"] == "Exhibit C - ORTHO RECORDS.pdf"  # after the first draft's lettered A and B


def test_a_revision_that_changes_only_an_exhibit_files_it_once_as_its_new_version(tmp_path: Path) -> None:
    """Review of #4446 (2026-12-08): pages added to Exhibit 1 change no Word file. The revision files the
    exhibit alone, once, as a new version of the firm's own (``revises``, role exhibit); the delivery record
    then names no draft, which a revision's may (workrunner_adapters/tests/test_seat_documents.py, and the
    recorder's runners/jobs/tests/test_drafting_deliver_exhibit_revision.py)."""
    from packs.law_ca.tests.test_revise_flow import DOC, Ctx, _all_met, _change, _through, rs

    quote = "Add pages 1 to 2 of 101 Scene Photos to Exhibit 1"
    source = {"file": "101 Scene Photos.pdf", "pages": [1, 2]}
    change = _change(quote, "", "whole", "exhibit_add", exhibit="Exhibit 1 - Records.pdf", mode="append", source=source)
    runs = {"propose": {"changes": [change]}, "check": _all_met}
    ctx = Ctx(tmp_path, quote + ".", runs, {DOC: rs.responses(), "Exhibit 1 - Records.pdf": b"%PDF the firm's exhibit"})
    small = {"101 Scene Photos.pdf": (2_000, 2), "Exhibit 1 - Records.pdf": (2_000, 2)}
    ctx.pdfs = {**small, None: (0, 0)}  # type: ignore[dict-item]  # an append is cut by pieces (no "file")
    got = _through(ctx)
    assert type(got).__name__ == "Done", got
    assert ctx.calls == ["propose", "check"]
    assert [(p["name"], p.get("role"), p.get("revises")) for p in ctx.effects] == [
        ("Exhibit 1 - Records.pdf", "exhibit", "Exhibit 1 - Records.pdf")
    ]
