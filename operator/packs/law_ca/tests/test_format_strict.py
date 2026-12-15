"""The proof's strict rule (strict.py), ported, and the writer that copies the firm's own paragraphs to meet it.

WHY (2026-12-10). The $0 proof on the firm's propounded sets scored every drafted set with strict.py: each
paragraph's (pPr, word-run rPrs, page break) must occur somewhere in the firm's example. The firm's accepted
sets score 0; eight drafted sets did not, and a role-by-role version of the rule held the firm's own sets
(their closing block uses formatting the example shows under another role). So the rule is strict.py's own,
ported to the standard library, and a test runs strict.py itself (fixtures/strict_py.txt, verbatim) on the
same files for identical counts. Every Word file here is invented, but the forms of the connector's fixtures.
"""

from __future__ import annotations

import ast
import io
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.documents import format_apply, format_check, format_strict, job, reference
from packs.law_ca.tests import test_revise_flow as rf
from packs.law_ca.tests.test_document_job import Ctx
from packs.law_ca.tests.test_format_check import _docx, _unwritable

# The test parses only Word files it built itself from invented parts; the code under test reads drafts
# through format_check.part(), which refuses DOCTYPE and ENTITY declarations.
from xml.etree import ElementTree  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml

HERE = Path(__file__).resolve().parent
STRICT = HERE / "fixtures" / "strict_py.txt"
FORMS = sorted((HERE.parents[2] / "connectors" / "smokeball" / "tests" / "fixtures" / "forms").glob("*.docx"))
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
STYLES = (
    '<w:style w:type="paragraph" w:styleId="ReqHead"><w:name w:val="Request Heading"/>'
    '<w:pPr><w:keepNext/><w:spacing w:line="480" w:lineRule="auto"/></w:pPr><w:rPr><w:u w:val="single"/></w:rPr>'
    "</w:style>"
)
NONE = ""
HEAD = '<w:pPr><w:pStyle w:val="ReqHead"/></w:pPr>'
BODY = '<w:pPr><w:spacing w:line="480" w:lineRule="auto"/><w:ind w:firstLine="720"/></w:pPr>'
CAPTION = '<w:pPr><w:spacing w:line="240" w:lineRule="auto"/><w:ind w:left="4680"/></w:pPr>'
CENTRED = '<w:pPr><w:jc w:val="center"/></w:pPr>'
EXACT = '<w:spacing w:line="240" w:lineRule="exact"/>'
BREAK = '<w:r><w:br w:type="page"/></w:r>'


def run(text: str, r_pr: str = NONE) -> str:
    return f'<w:r>{r_pr}<w:t xml:space="preserve">{text}</w:t></w:r>'


def para(*runs: str, p_pr: str = NONE) -> str:
    return f"<w:p>{p_pr}{''.join(runs)}</w:p>"


def _set(n: int, **odd: str) -> bytes:
    """A propounded set: caption lines, title, definitions, requests, the closing block. ``odd`` puts what the
    drafts carried in a place, by the proof's codes."""
    g = odd.get
    body = para(run("Lee Park, Esq. (SBN 000001)"), p_pr=CAPTION)
    body += para(run("Park Law, 1 Main Street, Phoenix"), p_pr=g("caption", CAPTION))
    body += para(p_pr=g("blank", NONE))
    body += para(run("PLAINTIFF'S SPECIAL INTERROGATORIES, SET ONE", g("caps_run", NONE)), p_pr=g("title", CENTRED))
    body += para(run("DEFINITIONS"), p_pr=NONE)
    body += g("page", "")
    for i in range(1, n + 1):
        head = g("head_run", NONE)
        body += para(run("SPECIAL INTERROGATORY ", head), run(f"NO. {i}:", head), p_pr=g("head", HEAD))
        body += para(run(f"State every fact about item {i} of the incident."), p_pr=g("body", BODY))
    body += para(run("DATED: December 1, 2026"), p_pr=g("closing", NONE))
    body += para(p_pr=g("blank", NONE))
    body += para(run("By: "), run("Lee Park", g("signed", NONE)), p_pr=g("closing", NONE))
    body += para(run("Attorneys for Plaintiff "), run("in pro per", g("italic", NONE)), p_pr=g("closing", NONE))
    body += para(run("PARK LAW", g("caps_run", NONE)), p_pr=g("caps", NONE))
    return _docx(body, STYLES)


EXAMPLE = _set(3)
#: The firm's own accepted set: more requests, and its closing block in formatting the example shows only on
#: other kinds of paragraph (the caption's left 4680 at single spacing; a caps line not centred).
CHRIS = _set(5, closing=CAPTION, caps=NONE)
#: What the drafts carried, by the proof's codes.
DRAFT = _set(
    5,
    caption="<w:pPr/>",
    blank=f'<w:pPr><w:spacing w:line="480" w:lineRule="exact"/><w:rPr><w:sz w:val="22"/></w:rPr></w:pPr>',
    head_run='<w:rPr><w:u w:val="single"/></w:rPr>',  # where the firm's underline is its style's
    title=f'<w:pPr><w:keepNext/>{EXACT}<w:ind w:left="5040"/><w:jc w:val="center"/></w:pPr>',
    caps_run='<w:rPr><w:b/><w:u w:val="none"/><w:highlight w:val="yellow"/></w:rPr>',
    body=f"<w:pPr>{EXACT}</w:pPr>",
    closing=f'<w:pPr><w:keepNext/>{EXACT}<w:ind w:left="4320"/><w:jc w:val="both"/></w:pPr>',
    signed='<w:rPr><w:highlight w:val="yellow"/><w:sz w:val="22"/></w:rPr>',
    italic="<w:rPr><w:i/></w:rPr>",
    caps=f'<w:pPr><w:keepNext/>{EXACT}<w:ind w:left="4680"/><w:jc w:val="center"/></w:pPr>',
    page=f"<w:p><w:pPr><w:keepNext/></w:pPr>{BREAK}</w:p>"
    + f"<w:p>{BREAK}{run('Plaintiff asks the following.')}</w:p>",
)


def _strict_py(tmp: Path, draft: bytes, example: bytes) -> tuple[dict[str, int], dict[str, list[int]]]:
    """strict.py itself, verbatim, on the two files."""
    pytest.importorskip("lxml", reason="strict.py reads with lxml; the substrate job installs it")
    (tmp / "draft.docx").write_bytes(draft)
    (tmp / "example.docx").write_bytes(example)
    args = [sys.executable, str(STRICT), str(tmp / "draft.docx"), str(tmp / "example.docx")]
    out = subprocess.run(args, capture_output=True, text=True, check=True).stdout  # noqa: S603 - runs the repo's own strict.py fixture, no shell, no outside input
    found = re.fullmatch(r"offenders: (\{.*?\}) (\{.*\})\s*", out, re.DOTALL)
    assert found, out
    return ast.literal_eval(found.group(1)), ast.literal_eval(found.group(2))


def _port(draft: bytes, example: bytes) -> tuple[dict[str, int], dict[str, list[int]]]:
    """The port as strict.py has it: no departure (format_strict.DEPARTURES are tested on their own below)."""
    bad, first = format_strict.offenders(draft, format_strict.reference([example], ()), ())
    return dict(bad), {k: v[:12] for k, v in first.items()}


def _texts(data: bytes) -> list[str]:
    doc = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml")
    return [t.text or "" for t in ElementTree.fromstring(doc).iter(f"{W}t")]


def _written(data: bytes, example: bytes) -> bytes:
    lib = format_strict.library([example])
    return format_apply.apply(data, format_check.firm_uses([example]), lib)


def _pairs() -> list[tuple[str, bytes, bytes]]:
    pairs = [("draft", DRAFT, EXAMPLE), ("chris", CHRIS, EXAMPLE), ("written", _written(DRAFT, EXAMPLE), EXAMPLE)]
    forms = [p.read_bytes() for p in FORMS]
    pairs += [(f"form {i}", forms[i], forms[0]) for i in range(1, len(forms))]
    return pairs + [("form 5 written", _written(forms[5], forms[0]), forms[0])] if len(forms) > 5 else pairs


@pytest.mark.parametrize("name", [name for name, _d, _e in _pairs()])
def test_the_port_counts_exactly_what_strict_py_counts(name: str, tmp_path: Path) -> None:
    _name, draft, example = next(p for p in _pairs() if p[0] == name)
    assert _port(draft, example) == _strict_py(tmp_path, draft, example)


def test_the_drafts_offenders_fail_strict_py_before(tmp_path: Path) -> None:
    bad, _first = _strict_py(tmp_path, DRAFT, EXAMPLE)
    assert set(bad) == {"blank", "label", "caps", "text"} and sum(bad.values()) >= 15


def test_after_the_writer_strict_py_finds_nothing_and_the_format_check_passes(tmp_path: Path) -> None:
    out = _written(DRAFT, EXAMPLE)
    assert _strict_py(tmp_path, out, EXAMPLE) == ({}, {})
    assert format_check.findings("SROG.docx", out, format_check.firm_uses([EXAMPLE])) == []
    doc = zipfile.ZipFile(io.BytesIO(out)).read("word/document.xml")
    for banned in (b"highlight", b"keepNext", b"4320", b"5040", b"w:sz", b"exact", b'w:val="none"', b"both"):
        assert banned not in doc, banned
    assert not re.search(rb"<w:(i|b|u)[ />]", doc)  # no italics, no bold, and the heading underline its style's


def test_every_word_is_the_same_in_the_same_order() -> None:
    out = _written(DRAFT, EXAMPLE)
    assert out != DRAFT and _texts(out) == _texts(DRAFT)


def test_the_firms_own_set_passes_strict_py_and_the_check_and_comes_out_unchanged(tmp_path: Path) -> None:
    assert _strict_py(tmp_path, CHRIS, EXAMPLE) == ({}, {})
    assert _port(CHRIS, EXAMPLE) == ({}, {})
    assert format_check.findings("SROG.docx", CHRIS, format_check.firm_uses([EXAMPLE])) == []
    assert _written(CHRIS, EXAMPLE) == CHRIS


def test_a_page_break_stands_alone_in_an_unformatted_paragraph() -> None:
    root = ElementTree.fromstring(zipfile.ZipFile(io.BytesIO(_written(DRAFT, EXAMPLE))).read("word/document.xml"))
    breaks = [p for p in root.iter(f"{W}p") if format_strict.page_break(p)]
    assert len(breaks) == 2 and all(p.find(f"{W}pPr") is None and not format_strict.words(p) for p in breaks)


def test_no_example_or_an_unreadable_draft_finds_nothing() -> None:
    assert reference.findings([{"name": "X.docx"}], lambda _d: DRAFT, reference.References([], held=True)) == []
    assert format_strict.offenders(b"not a word file", format_strict.reference([EXAMPLE]))[0] == {}


# -- in the job: propounded sets only ----------------------------------------------------------------------


def _set_job() -> job.Job:
    from workrunner.core.registry import load_plugin

    return load_plugin(HERE.parents[0] / "kinds" / "discovery_set" / "plugin.py", "_format_strict_set").JOB


def _set_ctx(tmp: Path, first: bytes) -> Ctx:
    (tmp / "examples").mkdir()
    (tmp / "examples" / "examples-1 SROG Set One.docx").write_bytes(EXAMPLE)
    listed = {"documents": [{"file": "S.docx", "set_type": "special_interrogatories", "requests": ["1"]}]}
    clean = {"check.json": {"documents": [{"file": "S.docx", "requests": [{"request": "1", "verdict": "ok"}]}]}}
    runs = {name: {"S.docx": first, "result.json": listed} for name in ("draft", "redraft", "holdfix")}
    runs |= {"check": clean, "recheck": clean}
    return Ctx(runs=runs, tmp=tmp)


def _through(ctx: Ctx) -> Any:
    j = _set_job()
    ctx.results["draft"] = j.run_step("draft", ctx).result
    return j.run_step("check", ctx)


def test_a_set_the_writer_copies_is_filed_and_passes_strict_py(tmp_path: Path) -> None:
    ctx = _set_ctx(tmp_path, DRAFT)
    checked = _through(ctx)
    assert isinstance(checked, job.Done), getattr(checked, "tried", "")
    said = [*checked.result["findings"], *checked.result["noted"]]
    assert format_check.CODE not in {f["code"] for f in said}  # the set's own ask findings aside
    filed = next(d for d in checked.result["documents"] if d["name"] == "S.docx")
    assert _port(ctx.kept(filed), EXAMPLE) == ({}, {})


def test_a_set_code_cannot_write_back_is_held_on_strict_py_rule(tmp_path: Path) -> None:
    ctx = _set_ctx(tmp_path, _unwritable(DRAFT))
    checked = _through(ctx)
    assert isinstance(checked, job.NeedHelp) and checked.stop_code == format_check.CODE and ctx.effects == []
    assert "occurs nowhere in the firm's example" in ctx.brief_of["holdfix"]


# -- a revision of a set: the same writer and the same gate, through the revision path ----------------------


class _ReviseCtx(rf.Ctx):
    """The revision path's Ctx, with the firm's example of the kind in its examples folder."""

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "examples":
            return {"path": str(self.tmp / "examples")}
        return super().read(target, query)


def _revised(tmp: Path, delivered: bytes) -> tuple[_ReviseCtx, Any]:
    quote = "Change SROG 2 to ask about the second car"
    change = rf._change(quote, "item:2", "whole", "replace", "State every fact about the second car.", file="S.docx")
    ctx = _ReviseCtx(tmp, f"{quote}.", {"propose": {"changes": [change]}, "check": rf._all_met}, {"S.docx": delivered})
    (tmp / "examples").mkdir()
    (tmp / "examples" / "examples-1 SROG Set One.docx").write_bytes(EXAMPLE)
    return ctx, rf._through(ctx, rf.SPEC, "discovery_set")


def test_a_revised_set_is_written_as_the_firms_and_passes_strict_py(tmp_path: Path) -> None:
    ctx, checked = _revised(tmp_path, DRAFT)
    assert isinstance(checked, job.Done), ctx.saved
    filed = rf._filed(ctx, "S.docx")
    assert _port(filed, EXAMPLE) == ({}, {})
    assert _strict_py(tmp_path, filed, EXAMPLE) == ({}, {})
    before, after = _texts(DRAFT), _texts(filed)
    assert (
        "State every fact about the second car." in after and "State every fact about item 2 of the incident." in before
    )
    assert [t for t in after if "second car" not in t] == [t for t in before if "item 2 " not in t]


def test_a_revised_set_code_cannot_write_back_is_held_and_nothing_is_filed(tmp_path: Path) -> None:
    ctx, checked = _revised(tmp_path, _unwritable(DRAFT))
    assert isinstance(checked, job.NeedHelp) and checked.stop_code == format_check.CODE and ctx.effects == []
    assert "propose" in ctx.calls and "check" not in ctx.calls  # held before any check is paid for


def test_a_revised_set_whose_firm_example_cannot_be_read_is_held_never_filed_unchecked(tmp_path: Path) -> None:
    """FALSIFIER: drop ``blind`` from revise/flow.py ``build`` and the set is filed with its formatting unchecked
    (format_apply.revised with no reference passes it as it was)."""
    tmp2 = tmp_path
    quote = "Change SROG 2 to ask about the second car"
    change = rf._change(quote, "item:2", "whole", "replace", "State every fact about the second car.", file="S.docx")
    ctx = _ReviseCtx(tmp2, f"{quote}.", {"propose": {"changes": [change]}, "check": rf._all_met}, {"S.docx": DRAFT})
    (tmp2 / "examples").mkdir()
    (tmp2 / "examples" / "examples-1 SROG Set One.docx").write_bytes(b"not a word file")
    checked = rf._through(ctx, rf.SPEC, "discovery_set")
    assert isinstance(checked, job.NeedHelp) and checked.stop_code == format_check.CODE and ctx.effects == []
    assert "could not be read" in str(checked.tried)


def _list_numbers(data: bytes) -> int:
    return zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").count(b"numPr>") // 2


def test_a_word_numbered_set_keeps_every_label_the_writer_never_removes_a_list_number() -> None:
    """FALSIFIER: drop the list-number guard in ``format_apply.apply`` and this fails. A set whose labels are
    Word's own list numbering ("REQUEST FOR ADMISSION NO. %1:" lives in numbering.xml), against a firm example
    that types its labels: copying the typed request's pPr deletes every numPr, so every label, and the words
    check cannot see it. The draft comes back with every list number, and strict's rule holds it."""
    from packs.law_ca.tests import revise_support as rs

    num = '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="7"/></w:numPr>'
    typed = rs.docx(
        rs.para(rs.run("REQUEST FOR ADMISSION NO. 1:", '<w:rPr><w:b/><w:u w:val="single"/></w:rPr>'))
        + rs.para(rs.run("Admit the light was red."), p_pr='<w:pPr><w:jc w:val="both"/></w:pPr>')
    )
    drafted = rs.docx(
        "".join(
            rs.para(rs.run(f"Admit fact {i}."), p_pr=f'<w:pPr>{num}<w:jc w:val="left"/></w:pPr>') for i in (1, 2, 3)
        )
    )
    out = format_apply.apply(drafted, format_check.firm_uses([typed]), format_strict.library([typed]))
    assert _list_numbers(drafted) == 3
    assert _list_numbers(out) == 3
    bad, _first = format_strict.offenders(out, format_strict.reference([typed]))
    assert bad, "a numbered draft against a typed example is held by strict's rule, not filed"
