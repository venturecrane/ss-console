"""The shared check's parts as the general kind gets them (``packs/general/handover/checks.py``): the same
functions filing uses on main, in filing's order. Every Word file here is invented.

WHY (2026-12-10). The $0 proof on the workspace accepted 0 of 5 of the firm's own finished documents: the
check read our marks BEFORE the filing scrub (a mark the scrub cleans refused the file), and its format part
was not the one filing runs. A firm's own finished document must pass the check its own documents are
filed under.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

from packs.general.handover import checks as checks_mod
from packs.law_ca.tests import test_format_strict as sets
from records_contract import filing_check
from records_contract.filing_check import Document

FORMS = sorted(
    (Path(__file__).resolve().parents[3] / "connectors" / "smokeball" / "tests" / "fixtures" / "forms").glob("*.docx")
)
MARK = b"<!--SMD-->"


def _fake_marks(monkeypatch: pytest.MonkeyPatch) -> types.ModuleType:
    """records_contract.file_marks as #4508 ships it, by its three functions: the scrub removes what is ours
    to fix (here MARK), marks_in reads every mark, left_after_scrub is marks_in after the scrub."""
    mod = types.ModuleType("records_contract.file_marks")
    mod.scrub = lambda data: data.replace(MARK, b"")  # type: ignore[attr-defined]
    mod.marks_in = lambda data: ["SMD"] if MARK in data else []  # type: ignore[attr-defined]
    mod.left_after_scrub = lambda data: mod.marks_in(mod.scrub(data))  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "records_contract.file_marks", mod)
    import records_contract

    monkeypatch.setattr(records_contract, "file_marks", mod, raising=False)
    return mod


def _check(name: str, data: bytes, examples: list[bytes], kind: str = "") -> list[dict[str, str]]:
    checks = checks_mod.pack_checks("law_ca", examples, kind=kind)
    doc = Document(name=name, data=data, matter="M-1")
    return filing_check.check([doc], matter="M-1", handed_files=None, checks=checks)


def test_a_mark_the_filing_scrub_cleans_is_scrubbed_before_the_marks_part_reads(monkeypatch) -> None:
    """FALSIFIER: read marks_in on the raw file and a document filing would scrub clean is refused."""
    mod = _fake_marks(monkeypatch)
    checks = checks_mod.pack_checks("law_ca", [], kind="")
    assert checks.marks is mod.left_after_scrub and checks.ready is mod.scrub
    marked = FORMS[0].read_bytes() + MARK
    assert _check(FORMS[0].name, marked, []) == []


def test_a_mark_the_scrub_cannot_fix_is_still_refused(monkeypatch) -> None:
    mod = _fake_marks(monkeypatch)
    monkeypatch.setattr(mod, "left_after_scrub", lambda data: ["SMD in the text"])
    assert [f["code"] for f in _check(FORMS[0].name, FORMS[0].read_bytes(), [])] == ["internal_mark_in_file"]


def test_the_firms_own_finished_documents_pass_their_own_check(monkeypatch) -> None:
    """Every form the firm keeps, against all of them as its examples; and the firm's own accepted propounded
    set against its example, under the propounded sets' strict rule too."""
    _fake_marks(monkeypatch)
    forms = [p.read_bytes() for p in FORMS]
    assert forms, "the connector's form fixtures are the firm's examples here"
    for path, data in zip(FORMS, forms):
        assert _check(path.name, data, forms) == [], path.name
    assert _check("Set.docx", sets.CHRIS, [sets.EXAMPLE], kind="discovery_set") == []
    assert _check("Set.docx", sets.EXAMPLE, [sets.EXAMPLE], kind="discovery_set") == []


def test_the_strict_rule_is_the_propounded_sets_alone_as_on_main(monkeypatch) -> None:
    """documents/job.py runs format_strict only for format_strict.KINDS: a set whose closing block uses a
    formatting the example never shows is refused as a propounded set, and passes as any other kind."""
    _fake_marks(monkeypatch)
    odd = sets._set(3, signed='<w:rPr><w:highlight w:val="yellow"/></w:rPr>')
    assert [f["code"] for f in _check("Set.docx", odd, [sets.EXAMPLE], kind="discovery_set")] == ["format_differs"]
    assert _check("Set.docx", odd, [sets.EXAMPLE], kind="legal_memo") == []


def test_the_format_part_is_filings_own_check(monkeypatch) -> None:
    """The draft the firm's examples settle against is refused for format, by the check filing runs."""
    _fake_marks(monkeypatch)
    found = _check("Set.docx", sets.DRAFT, [sets.EXAMPLE], kind="discovery_set")
    assert {f["code"] for f in found} == {"format_differs"}


def test_without_the_marks_module_the_part_blocks(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "records_contract.file_marks", None)
    checks = checks_mod.pack_checks("law_ca", [], kind="")
    assert checks.marks is None and checks.ready is None
