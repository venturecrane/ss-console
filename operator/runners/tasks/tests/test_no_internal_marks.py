"""No mark of ours inside any Word file a kind files (records_contract.file_marks).

A real brief carried "SMD Pleading Line Numbers" as the name of its line-number box (2026-12-09): invisible
on the page, inside the file the firm keeps and serves. Proven here, on files the renderers make in the test:

* the pleading renderer, on the starter base and on a firm's own base, leaves no mark of ours in any part;
* a document the renderer made before the rename (our old box and rules) is laid afresh, never read as the
  firm's own paper;
* the filing refuses a Word file that still carries a mark code cannot scrub, before any folder is made or
  any byte is sent, with its own exit.

Every fixture is made in the test; no client file is read.
"""

from __future__ import annotations

import copy
import io
import zipfile
from pathlib import Path

import docx
import pytest
from docx.shared import Pt

from drafting_testkit import firm_data
from tasks.drafting import base_lay, firm_rules, pleading
from records_contract import file_marks

CHECKER = Path(__file__).resolve().parents[3] / "templates" / "drafting" / "drafting_gate_check.py"


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))
    spec = tmp_path / "specs"
    spec.mkdir()
    monkeypatch.setenv(firm_rules.ENV_DIR, str(spec))


def _save(d) -> bytes:
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _firm_file() -> bytes:
    """A firm's own Word file: its Normal style and a letterhead header."""
    d = docx.Document()
    d.styles["Normal"].font.name, d.styles["Normal"].font.size = "Arial", Pt(10)
    d.sections[0].header.paragraphs[0].text = "EXAMPLE FIRM LLP"
    d.core_properties.author = "Example Paralegal"
    d.core_properties.comments = ""
    d.add_paragraph("A body paragraph of some matter.")
    return _save(d)


def _lay(tmp_path: Path, base: bytes | None, cls: str = "discovery_set") -> Path:
    fmt = copy.deepcopy(firm_data()["format"])
    path, _r, _laid, _checked = base_lay.lay_out(
        firm_rules.PROBE_MD, tmp_path / "p.docx", cls, fmt, "pleading", None, None, styles=base
    )
    return path


@pytest.mark.parametrize("base", ["starter", "firm"])
def test_a_pleading_paper_file_carries_no_mark_of_ours_in_any_part(tmp_path, base):
    path = _lay(tmp_path, None if base == "starter" else _firm_file())
    blob = path.read_bytes()
    assert pleading.BOX_NAME.encode() in zipfile.ZipFile(io.BytesIO(blob)).read("word/header1.xml")
    assert [m.line() for m in file_marks.marks_in(blob)] == []


def test_the_plain_paper_file_carries_no_mark_of_ours_either(tmp_path):
    fmt = copy.deepcopy(firm_data()["format"])
    path, _r, _laid, _checked = base_lay.lay_out(
        firm_rules.PROBE_MD, tmp_path / "plain.docx", "memo", fmt, "plain", None, None, styles=None
    )
    assert [m.line() for m in file_marks.marks_in(path.read_bytes())] == []


def test_a_file_laid_before_the_rename_is_laid_afresh_never_read_as_the_firms_paper(tmp_path):
    """A delivered document carries the old names; revised, it is our paper and gets the new one."""
    path = _lay(tmp_path, None)
    z = zipfile.ZipFile(path)
    old = {n: z.read(n) for n in z.namelist()}
    for new, was in zip((pleading.BOX_NAME, *pleading.RULE_NAMES), pleading.LEGACY_NAMES):
        old["word/header1.xml"] = old["word/header1.xml"].replace(f'"{new}"'.encode(), f'"{was}"'.encode())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        for n, b in old.items():
            out.writestr(n, b)
    path.write_bytes(buf.getvalue())
    assert pleading.drawn_numbers(path.read_bytes()) is not None  # it does draw numbers
    notes = pleading.apply(path, pleading.spec_for(firm_data()["format"]))
    assert not any("no second set" in n for n in notes)
    header = zipfile.ZipFile(path).read("word/header1.xml").decode()
    assert header.count('name="') >= 4 and "SMD" not in header
    fails = pleading.check(docx.Document(str(path)), path.read_bytes(), pleading.spec_for(firm_data()["format"]))
    assert not [f for f in fails if "box" in f or "rules" in f or "number" in f]


# ---- the filing ---------------------------------------------------------------------------------
