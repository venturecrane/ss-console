"""Readers see the labels Word shows (rendered.py), the writer never moves a label, and every reader of a
document's reference takes it from one place (reference.py). Proof 4 of #4523, 2026-12-10.

Three propounded sets numbered their requests with Word's list numbering ("REQUEST FOR ADMISSION NO. %1:" in
numbering.xml, underlined in the level), so no label sat in the paragraph's words and every reader that
recognized a paragraph by its words missed them. Every Word file here is invented.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.documents import code_checks, format_apply, format_check, format_strict, job, propounded, reference
from packs.law_ca.tests import revise_support as rs
from packs.law_ca.tests.test_format_numbering import NS, _with

HERE = Path(__file__).resolve().parent
DOUBLE = '<w:pPr><w:spacing w:line="480" w:lineRule="auto"/></w:pPr>'
SINGLE = '<w:pPr><w:spacing w:line="240" w:lineRule="auto"/></w:pPr>'


def _numbering(label: str, underline: bool = True) -> str:
    u = '<w:rPr><w:b/><w:u w:val="single"/></w:rPr>' if underline else "<w:rPr><w:b/></w:rPr>"
    lvl = (
        f'<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="{label} NO. %1:"/>'
        f'<w:lvlJc w:val="left"/>{u}</w:lvl>'
    )
    return (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:numbering {NS}>'
        f'<w:abstractNum w:abstractNumId="0">{lvl}</w:abstractNum><w:num w:numId="7"><w:abstractNumId w:val="0"/></w:num>'
        "</w:numbering>"
    )


def _run(text: str) -> str:
    return f'<w:r><w:t xml:space="preserve">{text}</w:t></w:r>'


def numbered_set(label: str = "REQUEST FOR ADMISSION", n: int = 3, underline: bool = True) -> bytes:
    """A set whose requests Word numbers: each request paragraph justified, with its list number and its text."""
    body = f'<w:p><w:pPr><w:jc w:val="center"/></w:pPr>{_run("DEFINITIONS")}</w:p>'
    p_pr = '<w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="7"/></w:numPr><w:spacing w:line="480" w:lineRule="auto"/><w:jc w:val="both"/></w:pPr>'
    body += "".join(f"<w:p>{p_pr}{_run(f'Admit fact {i} of the incident.')}</w:p>" for i in range(1, n + 1))
    return _with(rs.docx(body), _numbering(label, underline))


def typed_set(label: str = "REQUEST FOR ADMISSION", n: int = 3, spacing: str = DOUBLE) -> bytes:
    """The same set with each label typed as a paragraph of its own, bold and underlined."""
    body = f'<w:p><w:pPr><w:jc w:val="center"/></w:pPr>{_run("DEFINITIONS")}</w:p>'
    for i in range(1, n + 1):
        body += f'<w:p>{spacing}<w:r><w:rPr><w:b/><w:u w:val="single"/></w:rPr><w:t>{label} NO. {i}:</w:t></w:r></w:p>'
        body += f"<w:p>{spacing}{_run(f'Admit fact {i} of the incident.')}</w:p>"
    return rs.docx(body)


# -- every reader sees the label Word shows -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("label", "kind"),
    [
        ("REQUEST FOR ADMISSION", "requests_for_admission"),
        ("REQUEST FOR PRODUCTION", "requests_for_production"),
        ("SPECIAL INTERROGATORY", "special_interrogatories"),
    ],
)
def test_a_set_numbered_by_word_is_read_as_its_kind_with_every_request_counted(label: str, kind: str) -> None:
    data = numbered_set(label, 4)
    assert format_strict.subkind(data) == kind
    made = propounded.made(code_checks.paragraphs(data) or [])
    assert made is not None and made.labels == (1, 2, 3, 4) and made.requests[2] == "Admit fact 2 of the incident."


def test_the_format_check_reads_a_numbered_label_as_a_request_heading_underlined_by_its_level() -> None:
    paras = format_check.paragraphs(numbered_set())
    heads = [p for p in paras or [] if p.role == format_check.REQUEST_HEADING]
    assert [p.item for p in heads] == [
        "REQUEST FOR ADMISSION NO. 1",
        "REQUEST FOR ADMISSION NO. 2",
        "REQUEST FOR ADMISSION NO. 3",
    ]
    assert all(p.underline for p in heads)
    plain = format_check.paragraphs(numbered_set(underline=False)) or []
    assert not any(p.underline for p in plain if p.role == format_check.REQUEST_HEADING)
    # and so a set numbered without the underline its example's level carries is found
    found = format_check.findings("RFA.docx", numbered_set(underline=False), format_check.firm_uses([numbered_set()]))
    assert found and "underline" in found[0]["say"]


# -- the writer never adds or removes a list number: the label is structure ----------------------------------


def test_a_numbered_draft_against_a_typed_example_keeps_its_labels_and_is_held_as_a_structure_difference() -> None:
    draft, example = numbered_set(), typed_set()
    lib = format_strict.library([example])
    out = format_apply.apply(draft, format_check.firm_uses([example]), lib)
    made = propounded.made(code_checks.paragraphs(out) or [])
    assert made is not None and made.labels == (1, 2, 3)  # every label still shows
    assert format_strict.offenders(out, lib.ref)[0]  # held: the drafter is sent back to the example's structure


def test_a_numbered_draft_against_a_numbered_example_passes_and_keeps_its_labels() -> None:
    draft, example = numbered_set(n=5), numbered_set()
    lib = format_strict.library([example])
    out = format_apply.apply(draft, format_check.firm_uses([example]), lib)
    assert format_strict.offenders(out, lib.ref)[0] == {}
    made = propounded.made(code_checks.paragraphs(out) or [])
    assert made is not None and made.labels == (1, 2, 3, 4, 5)


# -- one reference for the writer and both checks -------------------------------------------------------------

READERS = {
    "documents/format_apply.py": (),
    "documents/revise/flow.py": (),
    "documents/job.py": ("_library",),  # the hold before any draft exists reads the kinds the request names
}
PROOF = HERE.parents[2] / "workrunner_adapters" / "format_proof.py"
#: The calls that make a reference; only reference.py (and the modules that define them) may make one.
MAKERS = {"firm_uses", "library", "same_kind", "reference", "Examples"}


def _calls(path: Path, allowed: tuple[str, ...]) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out = []
    for fn in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)]:
        if fn.name in allowed:
            continue
        for call in [c for c in ast.walk(fn) if isinstance(c, ast.Call)]:
            name = call.func.attr if isinstance(call.func, ast.Attribute) else getattr(call.func, "id", "")
            base = (
                call.func.value.id
                if isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name)
                else ""
            )
            if name in MAKERS and base in {"fc", "format_check", "fs", "strict", "format_strict", "subkinds"}:
                out.append(f"{path.name}:{call.lineno} {fn.name} calls {base}.{name}")
    return out


def test_the_writer_and_both_checks_take_their_reference_only_from_reference_py() -> None:
    found = [c for rel, allowed in READERS.items() for c in _calls(HERE.parent / rel, allowed)]
    found += _calls(PROOF, ())
    assert found == []


def test_the_guard_finds_a_reference_made_another_way(tmp_path: Path) -> None:
    planted = tmp_path / "planted.py"
    planted.write_text("def write(examples):\n    return fc.firm_uses(examples)\n")
    assert _calls(planted, ()) == ["planted.py:2 write calls fc.firm_uses"]


def test_the_writer_writes_to_what_the_check_reads_where_kinds_differ() -> None:
    """Proof 4 of #4523: the writer wrote body paragraphs double while the check wanted single. With the
    examples of two kinds of set spaced differently, a draft is written to its own kind's, and its own kind's
    check, from the same reference, finds nothing."""
    rfa_single = typed_set(spacing=SINGLE)
    srog_double = typed_set("SPECIAL INTERROGATORY")
    refs = reference.References([rfa_single, srog_double], held=True)
    draft = typed_set(n=5)  # requests for admission, double spaced like the other kind
    assert refs.of(draft).examples == [rfa_single]
    assert reference.findings([{"name": "R.docx"}], lambda _d: draft, refs)  # held before the writer
    kept: dict[str, bytes] = {}
    keep = lambda n, b: kept.setdefault(n, b) and {}  # noqa: E731 - a one-line stand-in for the job's keep callback, read only by this test
    format_apply.documents([{"name": "R.docx"}], lambda _d: draft, keep, refs, 10**7)
    assert reference.findings([{"name": "R.docx"}], lambda _d: kept["R.docx"], refs) == []


# -- a copied paragraph renders through the firm's own styles (proof 5 of #4523) --------------------------------


def _with_styles(data: bytes, line: str, body_style_line: str | None = None) -> bytes:
    """``data`` with a styles part whose defaults space every paragraph ``line``, and a Normal style that
    spaces it ``body_style_line`` when given."""
    import io
    import zipfile

    normal = (
        f'<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
        f'<w:pPr><w:spacing w:line="{body_style_line}" w:lineRule="auto"/></w:pPr></w:style>'
        if body_style_line
        else '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
    )
    styles = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles {NS}><w:docDefaults><w:pPrDefault><w:pPr>'
        f'<w:spacing w:after="0" w:line="{line}" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>{normal}'
        "</w:styles>"
    )
    src, out = zipfile.ZipFile(io.BytesIO(data)), io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for info in src.infolist():
            z.writestr(info, styles if info.filename == "word/styles.xml" else src.read(info.filename))
    return out.getvalue()


def _plain_set(n: int) -> bytes:
    """Requests and their text with no spacing of their own: what spaces them is the file's styles."""
    body = f'<w:p><w:pPr><w:jc w:val="center"/></w:pPr>{_run("DEFINITIONS")}</w:p>'
    body += "".join(f"<w:p>{_run(f'This paragraph explains point {k}.')}</w:p>" for k in range(n))
    for i in range(1, 3):
        body += f'<w:p><w:r><w:rPr><w:u w:val="single"/></w:rPr><w:t>REQUEST FOR ADMISSION NO. {i}:</w:t></w:r></w:p>'
        body += f"<w:p>{_run(f'Admit fact {i}.')}</w:p>"
    return rs.docx(body)


@pytest.mark.parametrize("by", ["defaults", "normal style"])
def test_a_draft_whose_styles_space_unlike_the_firms_renders_as_the_firms_after_the_writer(by: str) -> None:
    """The firm's body is single spaced by its styles, the drafter's template double spaces every paragraph:
    strict.py's rule passes the draft (no paragraph has spacing of its own), the format check holds it. The
    writer brings the firm's style definitions across, so every paragraph renders as the firm's does."""
    firm_line, ours = ("240", "480")
    example = (
        _with_styles(_plain_set(3), firm_line) if by == "defaults" else _with_styles(_plain_set(3), "480", firm_line)
    )
    draft = _with_styles(_plain_set(9), ours) if by == "defaults" else _with_styles(_plain_set(9), "240", ours)
    refs = reference.References([example], held=True)
    assert format_strict.offenders(draft, refs.of(draft).lib.ref)[0] == {}  # type: ignore[union-attr]
    assert reference.findings([{"name": "R.docx"}], lambda _d: draft, refs)  # the check holds the spacing
    kept: dict[str, bytes] = {}
    keep = lambda n, b: kept.setdefault(n, b) and {}  # noqa: E731 - a one-line stand-in for the job's keep callback, read only by this test
    format_apply.documents([{"name": "R.docx"}], lambda _d: draft, keep, refs, 10**7)
    assert reference.findings([{"name": "R.docx"}], lambda _d: kept["R.docx"], refs) == []
    assert code_checks.paragraphs(kept["R.docx"]) == code_checks.paragraphs(draft)  # every word as it was


# -- a label-structure difference goes back to the drafter once within the job, then holds (proof 6) -----------


def _structure_ctx(tmp: Path, first: bytes, fixed: bytes) -> Any:
    from packs.law_ca.tests.test_document_job import Ctx

    (tmp / "examples").mkdir()
    (tmp / "examples" / "examples-1 RFA Set One.docx").write_bytes(typed_set())
    listed = {"documents": [{"file": "A.docx", "set_type": "requests_for_admission", "requests": ["1", "2", "3"]}]}
    verdicts = [{"request": str(i), "verdict": "ok"} for i in (1, 2, 3)]
    clean = {"check.json": {"documents": [{"file": "A.docx", "requests": verdicts}]}}
    runs = {"draft": {"A.docx": first, "result.json": listed}, "redraft": {"A.docx": first, "result.json": listed}}
    runs |= {"holdfix": {"A.docx": fixed, "result.json": listed}, "check": clean, "recheck": clean}
    return Ctx(runs=runs, tmp=tmp)


def _through(ctx: Any) -> Any:
    from workrunner.core.registry import load_plugin

    j = load_plugin(HERE.parent / "kinds" / "discovery_set" / "plugin.py", "_format_rendered_set").JOB
    ctx.results["draft"] = j.run_step("draft", ctx).result
    return j.run_step("check", ctx)


def test_a_numbered_draft_of_a_typed_example_goes_back_once_with_the_reason_and_is_filed_typed(tmp_path: Path) -> None:
    ctx = _structure_ctx(tmp_path, numbered_set(), typed_set())
    checked = _through(ctx)
    assert "as a paragraph of its own" in ctx.brief_of["holdfix"]  # the one revision, with the reason
    assert isinstance(checked, job.Done), getattr(checked, "tried", "")


def test_a_draft_still_numbered_after_the_revision_is_held_and_nothing_is_filed(tmp_path: Path) -> None:
    ctx = _structure_ctx(tmp_path, numbered_set(), numbered_set())
    checked = _through(ctx)
    assert isinstance(checked, job.NeedHelp) and checked.stop_code == format_check.CODE and ctx.effects == []
