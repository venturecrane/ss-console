"""No mark of ours inside any Word file a lane files (records_contract.file_marks).

A real brief carried "SMD Pleading Line Numbers" as the name of its line-number box (2026-12-09): invisible
on the page, inside the file the firm keeps and serves. Proven here, on files the renderers make in the test:

* the pleading renderer, on the starter base and on a firm's own base, leaves no mark of ours in any part;
* a document the renderer made before the rename (our old box and rules) is laid afresh, never read as the
  firm's own paper;
* the filing refuses a Word file that still carries a mark code cannot scrub, before any folder is made or
  any byte is sent, with its own exit;
* the manifest a lane writes holds the scrubbed bytes: python-docx's own name in the properties never
  reaches the matter.

Every fixture is made in the test; no client file is read.
"""

from __future__ import annotations

import copy
import io
import json
import zipfile
from pathlib import Path

import docx
import pytest
from docx.shared import Pt

from drafting_testkit import firm_data
from jobs import filing
from jobs.demand import deliver
from jobs.drafting import base_lay, firm_rules, pleading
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


class _Seat:
    def __init__(self) -> None:
        self.sent: list[str] = []
        self.folders: list[str] = []

    def list_files(self, matter_id):
        return []

    def folder_tree(self, matter_id):
        return []

    def create_folder(self, matter_id, name):
        self.folders.append(name)
        return {"id": "F1"}

    def add_file(self, matter_id, folder_id, name, data):
        self.sent.append(name)
        return {"fileId": "x"}


def _manifest(slug: Path, name: str, blob: bytes) -> None:
    out = slug / "out" / "u"
    out.mkdir(parents=True)
    (out / name).write_bytes(blob)
    deliver.write_manifest(out, "Folder", [(name, out / name)])


def _with_style(name: str) -> bytes:
    d = docx.Document()
    d.styles.add_style(name, 1)
    d.add_paragraph("Body.", style=name)
    return _save(d)


def test_the_filing_refuses_a_word_file_with_a_mark_it_cannot_scrub_before_anything_is_sent(tmp_path):
    _manifest(tmp_path, "Brief.docx", _with_style("SMD Exhibit Heading"))
    seat, said = _Seat(), []
    rc = filing.file_into_new_folder(lambda: seat, "M", tmp_path, "u", said.append, pause=0, tries=1)
    assert rc == filing.EXIT_MARKED
    assert seat.sent == [] and seat.folders == []
    assert any(line.startswith(f"{file_marks.CODE}: Brief.docx") and "styles.xml" in line for line in said)


def test_our_old_role_style_names_are_renamed_before_filing_never_held(tmp_path):
    """A document delivered on a template from the old starter carries "SMD Body": ours to fix, so fixed."""
    _manifest(tmp_path, "Brief.docx", _with_style("SMD Body"))
    row = json.loads((tmp_path / "out" / "u" / "upload_manifest.json").read_text())[0]
    filed = docx.Document(row["local_path"])
    assert [p.style.name for p in filed.paragraphs] == ["Document Body"]
    assert file_marks.marks_in(Path(row["local_path"]).read_bytes()) == []


def test_the_manifest_holds_the_scrubbed_bytes_so_the_tools_name_never_reaches_the_matter(tmp_path):
    raw = _firm_file()
    d = docx.Document(io.BytesIO(raw))
    d.core_properties.author, d.core_properties.comments = "python-docx", "generated by python-docx"
    _manifest(tmp_path, "Brief.docx", _save(d))
    row = json.loads((tmp_path / "out" / "u" / "upload_manifest.json").read_text())[0]
    filed = Path(row["local_path"]).read_bytes()
    assert file_marks.marks_in(filed) == []
    core = zipfile.ZipFile(io.BytesIO(filed)).read("docProps/core.xml").decode()
    assert "python-docx" not in core
