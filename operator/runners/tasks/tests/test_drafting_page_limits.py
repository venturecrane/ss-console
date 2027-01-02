"""A section's page limit as the firm's settings name it, and the PDF conversion
(``page_limits.py``) every rendered page is measured on."""

from __future__ import annotations


import pytest
from drafting_testkit import SECTIONS
from tasks.drafting import firm, page_limits

LIAB = "V. LIABILITY"


def test_the_firm_config_names_an_authored_section_in_whole_pages():
    secs = list(SECTIONS)
    assert page_limits.validate({"mediation_brief": {LIAB: 3}}, firm.CLASSES, secs) == []
    assert page_limits.validate({"mediation_brief": {"LIABILITY": 3}}, firm.CLASSES, secs) == []
    for bad in ({"mediation_brief": {"V. LIABILTY": 3}}, {"mediation_brief": {LIAB: 0}}, {"brief": {LIAB: 3}}):
        assert page_limits.validate(bad, firm.CLASSES, secs), bad


def _converter(tmp_path: Path, body: str) -> str:
    exe = tmp_path / "soffice"
    exe.write_text(f"#!/bin/sh\n{body}\n")
    exe.chmod(0o755)
    return str(exe)


def test_the_conversion_hands_back_the_pdf_it_wrote(monkeypatch, tmp_path):
    exe = _converter(tmp_path, 'while [ "$1" != --outdir ]; do shift; done; echo pdf > "$2/draft.pdf"')
    monkeypatch.setattr(page_limits, "soffice", lambda: exe)
    assert page_limits.convert(tmp_path / "draft.docx", tmp_path) == tmp_path / "draft.pdf"


@pytest.mark.parametrize(
    ("body", "said"),
    [(None, "no PDF converter"), ("exit 3", "conversion failed"), ("exit 0", "wrote no file")],
)
def test_a_conversion_that_gives_no_pdf_is_unmeasured_never_passed(monkeypatch, tmp_path, body, said):
    exe = None if body is None else _converter(tmp_path, body)
    monkeypatch.setattr(page_limits, "soffice", lambda: exe)
    with pytest.raises(page_limits.Unmeasured, match=said):
        page_limits.convert(tmp_path / "draft.docx", tmp_path)
