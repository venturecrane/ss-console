"""The one check before a firm document is filed (``records_contract/filing_check.py``). Invented bytes only."""

from __future__ import annotations

import io
import zipfile

from records_contract.filing_check import Checks, Document, check, ready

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


def test_the_filing_scrub_runs_before_every_part_reads_the_file() -> None:
    """FALSIFIER: read the parts before the scrub and a document the scrub would clean is refused, as a firm's
    own final was on the workspace's $0 proof. Filing scrubs first (``tasks/filing.py`` ``ready_bytes``), so the
    check reads what is filed."""
    seen: list[bytes] = []
    marked = Document(name="Brief.docx", data=b"PK-brief SMD", matter="M-1")
    checks = Checks(
        format=lambda n, d, e: seen.append(d) or [],
        marks=lambda d: ["SMD"] if b"SMD" in d else [],
        ready=lambda d: d.replace(b" SMD", b""),
    )
    assert check([marked], matter="M-1", handed_files=None, checks=checks) == []
    assert seen == [b"PK-brief"]


def test_the_scrub_is_for_office_files_and_a_scrub_that_raises_blocks() -> None:
    def boom(_d: bytes) -> bytes:
        raise RuntimeError("x")

    pdf = Document(name="Exhibit A.pdf", data=b"%PDF SMD", matter="M-1")
    assert ready(pdf, Checks(ready=boom)) == pdf
    found = check([DOC], matter="M-1", handed_files=None, checks=Checks(**{**CLEAN.__dict__, "ready": boom}))
    assert {"code": "check_failed", "file": "Brief.docx", "part": "ready"} in found


def test_a_version_that_says_it_is_another_matters_is_checked_and_filed_with_nothing_hidden() -> None:
    """The check reads the bytes that are filed: a version keeps what it hides only while it names this matter."""

    def paper(matter: str) -> bytes:
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("docProps/custom.xml", f'<p><property name="MatterId"><v>{matter}</v></property></p>')
            z.writestr("docProps/core.xml", "<c><dc:title>Kept</dc:title></c>")
        return out.getvalue()

    seen: list[bytes] = []
    checks = Checks(format=lambda n, d, e: [], marks=lambda d: seen.append(d) or [])  # type: ignore[func-returns-value]
    for named, same in (("m-1", True), ("m-2", False)):
        doc = Document(name="Brief.docx", data=paper(named), matter="M-1", revises="F-1")
        check([doc], matter="M-1", handed_files=frozenset({"F-1"}), checks=checks)
        filed = ready(doc, checks).data
        assert filed == seen.pop()
        assert (filed == doc.data) is same and (
            b"Kept" in zipfile.ZipFile(io.BytesIO(filed)).read("docProps/core.xml")
        ) is same
