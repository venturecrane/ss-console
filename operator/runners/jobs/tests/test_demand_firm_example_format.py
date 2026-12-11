"""The demand's format is the firm's own finished demand's, from its Document
Library (2026-12-09), never our house template's.

The defect it closes: the old route's demand differed from the attorney's own
signed demand in ten places (tables 11 pt not 12, header cells right-aligned
not centered, the signature block spaced with blank lines, the typist initials
at the margin, the salutation's spacing, the exhibit list's heading). Every
fixture here is synthetic: a made-up firm demand reproducing those properties
(12 pt tables, centered header cells, signature spaced by paragraph spacing,
indented initials, an "EXHIBIT LIST" heading), and a house reference in our old
template's shape (11 pt tables, right-aligned header cells). Every name is
invented.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import docx
import pytest
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt

import library_testkit as lt
from demand_testkit import ScriptedClient, make_inputs, make_job, make_reference, seat_with, standard_docs
from jobs_testkit import PRICING
from operator_connector_sdk.library import MemoryLibrary
from jobs.demand import library_pick
from jobs.demand.run import DemandRun
from jobs.drafting import firm_rules
from jobs.firmbase import example_apply, example_format

CHECKER = Path(__file__).resolve().parents[3] / "templates" / "drafting" / "drafting_gate_check.py"
PRE_SUIT = "demand_letter.pre_suit"
LITIGATION = "demand_letter.litigation"

pytestmark = pytest.mark.real_demand_example


@pytest.fixture(autouse=True)
def _env(monkeypatch, tmp_path):
    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))
    (tmp_path / "specs").mkdir()
    monkeypatch.setenv(firm_rules.ENV_DIR, str(tmp_path / "specs"))


def firm_demand() -> bytes:
    """A made-up signed demand in the firm's own format."""
    d = docx.Document()
    d.add_paragraph("December 1, 2026")
    d.add_paragraph("Example Insurance Company")
    sal = d.add_paragraph("Dear Ms. Adjuster:")
    sal.paragraph_format.space_before = Pt(12)
    sal.paragraph_format.space_after = Pt(12)
    body = (
        "This firm represents our client in a claim arising from a collision on an invented road in Exampletown. " * 2
    )
    for _ in range(3):
        d.add_paragraph(body)
    t = d.add_table(rows=3, cols=2)
    for i, row in enumerate((("Provider", "Amount"), ("Example Clinic", "$1,000.00"), ("Total", "$1,000.00"))):
        for j, val in enumerate(row):
            p = t.cell(i, j).paragraphs[0]
            run = p.add_run(val)
            run.font.size = Pt(12)
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER if i == 0 else (WD_ALIGN_PARAGRAPH.RIGHT if j else None)
    t3 = d.add_table(rows=2, cols=3)
    for i, row in enumerate((("Category", "Description", "Amount"), ("Past", "Invented care", "$1,000.00"))):
        for j, val in enumerate(row):
            p = t3.cell(i, j).paragraphs[0]
            p.add_run(val).font.size = Pt(12)
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER if i == 0 else None
    d.add_paragraph(body)
    closing = d.add_paragraph("Cordially,")
    closing.paragraph_format.space_before = Pt(12)
    firm = d.add_paragraph()
    firm.add_run("EXAMPLE & EXAMPLE, LLP").bold = True
    signer = d.add_paragraph("Example A. Lawyer")
    signer.paragraph_format.space_before = Pt(48)  # the signature's room, as spacing, not blank lines
    d.add_paragraph("Attorney at Law")
    initials = d.add_paragraph("EAL/dm")
    initials.paragraph_format.left_indent = Pt(36)
    initials.paragraph_format.space_before = Pt(12)
    head = d.add_paragraph()
    head.add_run("EXHIBIT LIST").bold = True
    head.alignment = WD_ALIGN_PARAGRAPH.CENTER
    head.paragraph_format.space_before = Pt(24)
    d.add_paragraph("Exhibit 1: invented records")
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def old_template_reference(path: Path) -> None:
    """Our old house template's shape: 11 pt tables, header cells right-aligned."""
    make_reference(path)
    d = docx.Document(str(path))
    for t in d.tables:
        for i, row in enumerate(t.rows):
            for c in row.cells:
                for p in c.paragraphs:
                    if i == 0 and len(row.cells) > 1:
                        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                    for r in p.runs:
                        r.font.size = Pt(11)
    d.save(str(path))


def _run(root: Path, *, draft: str | None = None, inputs: Path | None = None):
    root.mkdir(parents=True, exist_ok=True)
    pricing = root / "pricing.json"
    pricing.write_text(json.dumps(PRICING), encoding="utf-8")
    if inputs is None:
        inputs = make_inputs(root / "inputs")
        old_template_reference(inputs / "house-reference.docx")
        _repin(inputs)
    r = DemandRun(
        make_job(root / "job"),
        inputs_dir=str(inputs),
        pricing=str(pricing),
        seat_factory=lambda: seat_with(standard_docs()),
        client=ScriptedClient(**({"draft": draft} if draft else {})),
        log=lambda _l: None,
        readback_pause=0.0,
        vendor_factory=lambda: None,
    )
    return r, r.run()


def _repin(inputs: Path) -> None:
    """The firm config's digest of the rewritten reference."""
    import hashlib

    import yaml

    cfg = inputs / "demand-firm.yaml"
    data = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    ref = inputs / data["inputs"]["house_reference_house"]["path"]
    data["inputs"]["house_reference_house"]["sha256"] = hashlib.sha256(ref.read_bytes()).hexdigest()
    cfg.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def _stock(monkeypatch, spec: Path, kind: str = PRE_SUIT) -> bytes:
    data = firm_demand()
    lib = MemoryLibrary()
    lt.install(spec, lt.entry(lib, "ex-1", kind, data, contract="example"))
    monkeypatch.setattr(library_pick, "open_store", lambda _seat: lib)
    return data


def _demand(r: DemandRun) -> bytes:
    manifest = json.loads((r.data / "out" / "demand" / "upload_manifest.json").read_text())
    return Path(next(m["local_path"] for m in manifest if m["role"] == "demand")).read_bytes()


# ---- the measure itself -----------------------------------------------------------------


def test_the_old_template_output_differs_from_the_firm_demand_in_each_measured_place(tmp_path, monkeypatch):
    """Our old template's demand (the template as its own format, as before
    2026-12-09), measured against the firm's: the table size, the header
    alignment, the signature's blank lines, the initials and the exhibit
    heading each show as a difference."""
    monkeypatch.setattr(library_pick, "pick_example", lambda run: run.firm.input_path("house_reference"))
    r, v = _run(tmp_path / "old")
    assert v.outcome == "delivered", v.reason
    ours = (tmp_path / "old" / "job" / "data" / "out" / "demand" / "Demand.Alpha Example.docx").read_bytes()
    found = example_format.differences(example_format.profile(firm_demand()), example_format.profile(ours))
    keys = {d.split(":", 1)[0] for d in found}
    assert "table.header.size" in keys and "table.body.size" in keys
    assert any(k.startswith("table.header.col.") and k.endswith(".align") for k in keys)
    assert "initials.indent" in keys
    assert "exhibits.text" in keys
    assert any(k.startswith("sign.") for k in keys)


def test_following_the_firm_demand_leaves_no_difference_and_a_matching_document_is_untouched():
    firm = firm_demand()
    made, left = example_apply.follow(firm, firm)
    assert left == []
    assert lt.members(made)["word/document.xml"] == lt.members(firm)["word/document.xml"] or (
        example_format.profile(made) == example_format.profile(firm)
    )


# ---- the job ------------------------------------------------------------------------------


def test_the_filed_demand_has_the_firm_demands_format_not_the_templates(tmp_path, monkeypatch):
    spec = tmp_path / "specs"
    firm = _stock(monkeypatch, spec)
    r, v = _run(tmp_path / "run")
    assert v.outcome == "delivered", v.reason
    filed = _demand(r)
    assert example_format.differences(example_format.profile(firm), example_format.profile(filed)) == []
    d = docx.Document(io.BytesIO(filed))
    texts = [p.text for p in d.paragraphs]
    i = texts.index("Cordially,")
    assert "" not in texts[i : texts.index("EAL/dm")], "the signature block is spaced by blank lines"
    rec = lt.record(r.data)
    assert rec["examples"][PRE_SUIT]["source"] == "library"
    assert rec["examples"][PRE_SUIT]["files"][0]["file_id"] == "ex-1"


def test_with_no_finished_demand_in_the_library_the_job_holds_example_needed_and_spends_nothing(tmp_path):
    r, v = _run(tmp_path / "run")
    assert v.outcome == "held", v.reason
    assert v.reason.startswith("example_needed:"), v.reason
    assert not (r.data / "out" / "demand" / "upload_manifest.json").exists()


def test_a_litigation_demand_never_borrows_the_pre_suit_example(tmp_path, monkeypatch):
    from test_demand_litigation import LIT_DRAFT, PLEADING, _litigation_inputs

    spec = tmp_path / "specs"
    _stock(monkeypatch, spec, PRE_SUIT)
    inputs = _litigation_inputs(tmp_path / "inputs")
    root = tmp_path / "run"
    root.mkdir()
    (root / "pricing.json").write_text(json.dumps(PRICING), encoding="utf-8")
    r = DemandRun(
        make_job(root / "job"),
        inputs_dir=str(inputs),
        pricing=str(root / "pricing.json"),
        seat_factory=lambda: seat_with(standard_docs() + [PLEADING]),
        client=ScriptedClient(draft=LIT_DRAFT),
        log=lambda _l: None,
        readback_pause=0.0,
        vendor_factory=lambda: None,
    )
    v = r.run()
    assert v.outcome == "held", v.reason
    assert v.reason.startswith("example_needed:") and "litigation" in v.reason, v.reason


def test_a_library_that_cannot_be_read_stops_the_job_rather_than_using_the_template(tmp_path):
    spec = tmp_path / "specs"
    lt.state(spec, "manifest_only")
    (spec / "library").mkdir(parents=True, exist_ok=True)
    (spec / "library" / "accepted.json").write_text("not a ledger")
    r, v = _run(tmp_path / "run")
    assert v.outcome != "delivered", v.reason
    assert not (r.data / "out" / "demand" / "upload_manifest.json").exists()


# ---- the $0 replay ---------------------------------------------------------------------------


def test_the_replay_renders_a_finished_job_again_in_the_firm_demands_format_at_no_cost(tmp_path, monkeypatch):
    from jobs.demand import replay

    monkeypatch.setattr(library_pick, "pick_example", lambda run: run.firm.input_path("house_reference"))
    r, v = _run(tmp_path / "run")
    assert v.outcome == "delivered", v.reason
    monkeypatch.undo()
    signed = tmp_path / "signed.docx"
    signed.write_bytes(firm_demand())
    before = sorted(p.name for p in (tmp_path / "run" / "job").rglob("*"))
    got = replay.replay(
        tmp_path / "run" / "job",
        str(tmp_path / "run" / "inputs"),
        tmp_path / "out",
        example=signed,
        pricing=str(tmp_path / "run" / "pricing.json"),
    )
    assert got["status"] == "rendered", got
    made = Path(got["path"]).read_bytes()
    assert example_format.differences(example_format.profile(firm_demand()), example_format.profile(made)) == []
    assert sorted(p.name for p in (tmp_path / "run" / "job").rglob("*")) == before, "the job folder was written"
    assert library_pick.pick_example.__name__ == "pick_example"


# ---- the library list ------------------------------------------------------------------------


def test_the_library_list_names_each_demand_slot_and_whether_a_finished_demand_is_there(tmp_path, monkeypatch):
    from jobs.library_setup.listing import listing
    from jobs.library_setup.stock import DEMAND_KINDS

    spec = tmp_path / "specs"
    assert listing(spec, "demand_letter", DEMAND_KINDS)["examples_by_slot"] == {PRE_SUIT: 0, LITIGATION: 0}
    _stock(monkeypatch, spec)
    got = listing(spec, "demand_letter", DEMAND_KINDS)
    assert got["examples_by_slot"] == {PRE_SUIT: 1, LITIGATION: 0}
    assert got["files"] == [
        {
            "slot": PRE_SUIT,
            "contract": "example",
            "attorney": "firm",
            "set_type": None,
            "file_id": "ex-1",
            "version": got["files"][0]["version"],
            "accepted_by": "firm",
        }
    ]
    assert "Template" not in json.dumps(got), "a file name is never listed"
