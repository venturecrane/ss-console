"""Which papers the request planner opens (packs/law_ca/work_order/papers.py). Every name invented."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from packs.law_ca.work_order import papers


def _rows(names: list[str]) -> list[dict[str, str]]:
    return [{"id": f"f{i}", "name": n, "folder": "Pleadings"} for i, n in enumerate(names, 1)]


@pytest.mark.parametrize(
    ("name", "want"),
    [
        ("Complaint for Damages.pdf", papers.COMPLAINT),
        ("First Amended Complaint.pdf", papers.COMPLAINT),
        ("2nd_Amended_Complaint (conformed).pdf", papers.COMPLAINT),
        ("SAC.pdf", papers.COMPLAINT),
        ("Amendment to Complaint - Doe 1.pdf", papers.AMENDMENT),
        ("Doe Amendment (true name).pdf", papers.AMENDMENT),
        ("Request for Dismissal CIV-110.pdf", papers.DISMISSAL),
        ("CIV110 signed.pdf", papers.DISMISSAL),
        ("Cross-Complaint for Indemnity.pdf", papers.CROSS),
        ("Answer to Complaint.pdf", None),
        ("Proof of Service of Summons and Complaint.pdf", None),
        ("Motion to Dismiss.pdf", None),
        ("Civil Case Cover Sheet.pdf", None),
        ("Re dismissal of defendant.msg", None),
        ("Scan_0041.pdf", None),
    ],
)
def test_a_paper_is_classed_by_the_laws_name_for_it(name: str, want: str | None) -> None:
    assert papers.klass(name) == want


def test_thirteen_picks_are_cut_by_rank_never_refused() -> None:
    rows = _rows([f"Letter {i}.pdf" for i in range(13)])
    got = papers.chosen(rows, {"files": [r["id"] for r in rows]})
    assert got.ids == [f"f{i}" for i in range(1, 13)] and got.not_opened == 1
    # Ids not in the listing, repeats and a non-list are skipped, never Unusable.
    got = papers.chosen(rows, ["nope", "f3", "f3", "f1"])
    assert got.ids == ["f3", "f1"] and got.not_opened == 0
    assert papers.chosen(rows, None).ids == []


def test_pleadings_and_dismissals_are_never_cut() -> None:
    names = ["Complaint.pdf", "First Amended Complaint.pdf", "Amendment to Complaint Doe 2.pdf"]
    names += [f"Request for Dismissal {i}.pdf" for i in range(11)] + ["Cross-Complaint.pdf", "Letter.pdf"]
    rows = _rows(names)
    got = papers.chosen(rows, ["f16", "f15"], email_hits=["f16"])
    never = [r["id"] for r in rows if papers.klass(r["name"]) in papers.NEVER_CUT]
    assert set(never) <= set(got.ids) and len(never) == 14
    assert "f15" not in got.ids  # the cross-complaint: no room left past the never-cut papers
    assert got.not_opened == 2 and got.ids[-1] == "f16" and got.emails == ["f16"]  # an email beside, outside the cap


def test_a_complaint_with_an_unhelpful_name_is_still_opened() -> None:
    rows = _rows(["Scan_0041.pdf", "Notes.txt"])
    assert papers.chosen(rows, ["f1"]).ids == ["f1"]


def _store(tmp_path: Path, files: dict[str, tuple[str, list[int]]]):
    paths = {}
    for fid, (text, blank) in files.items():
        p = tmp_path / f"{fid}.txt"
        p.write_text(text, encoding="utf-8")
        paths[fid] = {"path": str(p), "no_layer": blank}

    def read(fid: str) -> dict[str, object]:
        if fid not in paths:
            raise KeyError(fid)
        return paths[fid]

    return read


CAPTION = "PAT QUILL, Plaintiff, v. DANA ROE; LEE PARK, Defendants. COMPLAINT FOR DAMAGES case no 24EX0001"


def test_same_bytes_open_once_and_either_id_cites(tmp_path: Path) -> None:
    read = _store(tmp_path, {"a": (CAPTION, []), "b": (CAPTION, []), "c": ("other paper", [])})
    got = papers.open_distinct(["a", "b", "c", "gone"], read)
    assert list(got.pages) == ["a", "c"] and got.aliases == {"b": "a"} and got.unreadable == ["gone"]
    assert papers.resolve("b", got) == "a" and papers.resolve("c", got) == "c"


def test_a_near_copy_keeps_the_filed_one(tmp_path: Path) -> None:
    filed = "ENDORSED FILED " + CAPTION + "\f page two of the complaint"
    read = _store(tmp_path, {"draft": (CAPTION + "\f page two of the complaint", []), "filed": (filed, [])})
    got = papers.open_distinct(["draft", "filed"], read)
    assert list(got.pages) == ["filed"] and got.aliases == {"draft": "filed"}


def test_a_scan_is_never_dropped_as_a_copy(tmp_path: Path) -> None:
    read = _store(tmp_path, {"text": (CAPTION, []), "scan": (CAPTION + " ", [1])})
    got = papers.open_distinct(["text", "scan"], read)
    assert set(got.pages) == {"text", "scan"} and not got.aliases


def test_a_thin_first_page_is_read_as_a_scan() -> None:
    assert papers.thin_caption(["COMPLAINT FOR DAMAGES\nCase No. 24EX0001", "body"])
    assert not papers.thin_caption([CAPTION])
    assert not papers.thin_caption([""])  # blank: a scan already


def test_names_seen_after_defendant() -> None:
    pages = ["4. Defendant DANA ROE was the driver. 5. Defendant ROE HAULING, INC., a California corporation, owned "
             "it. 6. Defendants LEE PARK and KIT VALE were present. Defendants, and each of them, DOES 1 through 50."]  # fmt: skip
    assert papers.seen(pages) == ["DANA ROE", "ROE HAULING, INC.", "LEE PARK", "KIT VALE"]


def test_a_long_file_is_served_by_its_caption_and_party_pages() -> None:
    pages = ["caption"] * 2 + ["nothing here"] * 20 + ["LEE PARK signed"] + ["the dismissal"] + ["x"] * 3
    got = papers.served(pages, None, ["LEE PARK"])
    assert len(got) == len(pages) and got[:2] == ["caption"] * 2
    assert [n for n, p in enumerate(got) if p] == [0, 1, 22, 23]
    assert papers.served(pages, papers.COMPLAINT, []) == pages  # 27 pages, under the complaint's 30
    assert papers.served(pages[:10], None, []) == pages[:10]


def test_no_rule_depends_on_a_typed_in_name() -> None:
    """Renaming every party and file keeps every choice (structure test)."""
    names = ["Complaint.pdf", "Request for Dismissal.pdf", "Letter.pdf"]
    a = papers.chosen(_rows(names), ["f3"])
    b = papers.chosen(_rows([n.replace("Letter", "Note") for n in names]), ["f3"])
    assert a.ids == b.ids
    text = Path(papers.__file__).read_text(encoding="utf-8")
    assert not any(json.dumps(n)[1:-1] in text for n in ("DANA ROE", "LEE PARK", "QUILL"))
