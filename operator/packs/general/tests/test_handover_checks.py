"""The shared check's parts as the general kind gets them (``packs/general/handover/checks.py``): the same
functions filing uses on main, in filing's order. Every Word file here is invented.

WHY (2026-12-10). The $0 proof on the workspace accepted 0 of 5 of the firm's own finished documents: the
check read our marks BEFORE the filing scrub (a mark the scrub cleans refused the file), and its format part
was not the one filing runs. A firm's own finished document must pass the check its own documents are
filed under.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from packs.general.handover import checks as checks_mod
from packs.law_ca.documents import reference
from packs.law_ca.tests import test_format_strict as sets
from records_contract import file_marks, filing_check
from records_contract.filing_check import Document

FORMS = sorted(
    (Path(__file__).resolve().parents[3] / "connectors" / "smokeball" / "tests" / "fixtures" / "forms").glob("*.docx")
)


def _with_part(data: bytes, part: str, edit) -> bytes:
    """``data`` with one part rewritten by ``edit`` (bytes -> bytes); every other part copied as it is."""
    src = zipfile.ZipFile(io.BytesIO(data))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        for info in src.infolist():
            body = src.read(info.filename)
            out.writestr(info, edit(body) if info.filename == part else body, compress_type=info.compress_type)
    return buf.getvalue()


def _check(name: str, data: bytes, examples: list[bytes], kind: str = "") -> list[dict[str, str]]:
    checks = checks_mod.pack_checks("law_ca", examples, kind=kind)
    doc = Document(name=name, data=data, matter="M-1")
    return filing_check.check([doc], matter="M-1", handed_files=None, checks=checks)


def test_the_parts_are_filings_own_functions() -> None:
    checks = checks_mod.pack_checks("law_ca", [], kind="")
    assert checks.marks is file_marks.left_after_scrub and checks.ready is file_marks.scrub_ours
    # The shared check resets a Word file's hidden data after it (filing_check ``ready``), which with this is
    # file_marks.scrub, the function filing runs.
    assert checks.format is not None and checks.cut is None


def test_a_mark_the_filing_scrub_cleans_is_scrubbed_before_the_marks_part_reads() -> None:
    """FALSIFIER: read marks_in on the raw file and a document filing would scrub clean is refused."""
    raw = FORMS[0].read_bytes()
    marked = _with_part(
        raw,
        "docProps/core.xml",
        lambda b: b.replace(b"<dc:creator></dc:creator>", b"<dc:creator>python-docx</dc:creator>"),
    )
    assert file_marks.marks_in(marked), "the invented document carries a mark the scrub fixes"
    assert not file_marks.left_after_scrub(marked)
    assert _check(FORMS[0].name, marked, []) == []


def test_a_mark_the_scrub_cannot_fix_is_still_refused() -> None:
    raw = FORMS[0].read_bytes()
    marked = _with_part(
        raw,
        "word/document.xml",
        lambda b: b.replace(b"</w:body>", b"<w:p><w:r><w:t>smd.services</w:t></w:r></w:p></w:body>", 1),
    )
    assert file_marks.left_after_scrub(marked)
    assert [f["code"] for f in _check(FORMS[0].name, marked, [])] == ["internal_mark_in_file"]


def test_the_firms_own_finished_documents_pass_their_own_check() -> None:
    """Every form the firm keeps, against all of them as its examples; and the firm's own accepted propounded
    set against its example, under the propounded sets' strict rule too."""
    forms = [p.read_bytes() for p in FORMS]
    assert forms, "the connector's form fixtures are the firm's examples here"
    for path, data in zip(FORMS, forms):
        assert _check(path.name, data, forms) == [], path.name
    assert _check("Set.docx", sets.CHRIS, [sets.EXAMPLE], kind="discovery_set") == []
    assert _check("Set.docx", sets.EXAMPLE, [sets.EXAMPLE], kind="discovery_set") == []


def test_the_strict_rule_is_the_held_kinds_alone_as_on_main() -> None:
    """documents/job.py holds a kind to strict.py's rule only when its format.toml names its examples: a set
    whose closing block uses a formatting the example never shows is refused as a propounded set, and passes
    as a kind the pack does not hold to it, or does not know."""
    odd = sets._set(3, signed="<w:rPr><w:b/></w:rPr>")  # an attorney's highlight is allowed on main (MARKER)
    assert [f["code"] for f in _check("Set.docx", odd, [sets.EXAMPLE], kind="discovery_set")] == ["format_differs"]
    assert _check("Set.docx", odd, [sets.EXAMPLE], kind="legal_memo") == []
    assert _check("Set.docx", odd, [sets.EXAMPLE], kind="../law_ca/kinds/discovery_set") == []


def test_the_format_part_is_filings_own_check() -> None:
    """The draft the firm's examples settle against is refused for format, by the check filing runs, and the
    part's codes are documents/reference.py's own findings on it."""
    found = _check("Set.docx", sets.DRAFT, [sets.EXAMPLE], kind="discovery_set")
    assert {f["code"] for f in found} == {"format_differs"}
    refs = reference.References([sets.EXAMPLE], True)
    assert reference.findings([{"name": "Set.docx"}], lambda _d: sets.DRAFT, refs)


def test_a_pack_with_no_format_check_blocks() -> None:
    checks = checks_mod.pack_checks("no_such_pack", [], kind="")
    assert checks.format is None
    codes = [
        f["code"]
        for f in filing_check.check(
            [Document(name="a.docx", data=FORMS[0].read_bytes(), matter="M-1")],
            matter="M-1",
            handed_files=None,
            checks=checks,
        )
    ]
    assert "check_unavailable" in codes
