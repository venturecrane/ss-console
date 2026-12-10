"""The one check before a firm document is filed (``records_contract/filing_check.py``). Invented bytes only."""

from __future__ import annotations

from records_contract.filing_check import Checks, Document, check

DOC = Document(name="Brief.docx", data=b"PK-brief", matter="M-1")
CUT = Document(name="Exhibit A.pdf", data=b"%PDF-cut", matter="M-1", cut=True)
CLEAN = Checks(format=lambda n, d, e: [], marks=lambda d: [], cut=lambda n, d: [], examples=(b"PK-example",))


def _codes(found: list[dict[str, str]]) -> list[str]:
    return sorted(f["code"] for f in found)


def test_a_clean_document_on_the_handed_matter_passes() -> None:
    assert check([DOC, CUT], matter="M-1", handed_files=None, checks=CLEAN) == []


def test_a_missing_part_blocks_never_passes() -> None:
    """FALSIFIER: treat a None part as passing and a document is filed while #4496, #4508 or #4499 is unmerged."""
    for part in ("format", "marks", "cut"):
        missing = Checks(**{**CLEAN.__dict__, part: None})
        found = check([DOC, CUT], matter="M-1", handed_files=None, checks=missing)
        assert {"code": "check_unavailable", "file": "", "part": part} in found


def test_a_part_that_raises_blocks() -> None:
    def boom(*_a):
        raise RuntimeError("x")

    assert _codes(check([DOC], matter="M-1", handed_files=None, checks=Checks(format=boom, marks=boom))) == [
        "check_failed",
        "check_failed",
    ]


def test_each_part_finding_blocks() -> None:
    found = check(
        [DOC, CUT],
        matter="M-1",
        handed_files=None,
        checks=Checks(format=lambda n, d, e: ["format_differs"], marks=lambda d: ["mark"], cut=lambda n, d: [3]),
    )
    assert _codes(found) == ["cut_page_differs", "format_differs", "internal_mark_in_file", "internal_mark_in_file"]


def test_the_rows_own_wrong_matter_and_a_version_of_a_file_not_handed_over() -> None:
    other = Document(name="Brief.docx", data=b"x", matter="M-2", revises="F-9")
    assert _codes(check([other], matter="M-1", handed_files=frozenset({"F-1"}), checks=CLEAN)) == [
        "file_not_handed_over",
        "wrong_matter",
    ]
    mine = Document(name="Brief.docx", data=b"x", matter="M-1", revises="F-1")
    assert check([mine], matter="M-1", handed_files=frozenset({"F-1"}), checks=CLEAN) == []
    assert _codes(check([mine], matter="M-1", handed_files=None, checks=CLEAN)) == ["file_not_handed_over"]
