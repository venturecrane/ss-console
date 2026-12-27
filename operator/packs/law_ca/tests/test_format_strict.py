"""The proof's strict rule (strict.py), ported.

WHY (2026-12-10). The $0 proof on the firm's propounded sets scored every drafted set with strict.py: each
paragraph's (pPr, word-run rPrs, page break) must occur somewhere in the firm's example. The firm's accepted
sets score 0; eight drafted sets did not, and a role-by-role version of the rule held the firm's own sets
(their closing block uses formatting the example shows under another role). So the rule is strict.py's own,
ported to the standard library, and a test runs strict.py itself (fixtures/strict_py.txt, verbatim) on the
same files for identical counts. Every Word file here is invented, but the forms of the connector's fixtures.
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

import pytest

from packs.law_ca.documents import format_strict, reference
from packs.law_ca.tests.test_format_check import _docx

# The test parses only Word files it built itself from invented parts; the code under test reads drafts
# through format_check.part(), which refuses DOCTYPE and ENTITY declarations.

HERE = Path(__file__).resolve().parent
STRICT = HERE / "fixtures" / "strict_py.txt"
FORMS = sorted((HERE.parents[2] / "connectors" / "smokeball" / "tests" / "fixtures" / "forms").glob("*.docx"))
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


def _pairs() -> list[tuple[str, bytes, bytes]]:
    pairs = [("draft", DRAFT, EXAMPLE), ("chris", CHRIS, EXAMPLE)]
    forms = [p.read_bytes() for p in FORMS]
    pairs += [(f"form {i}", forms[i], forms[0]) for i in range(1, len(forms))]
    return pairs


@pytest.mark.parametrize("name", [name for name, _d, _e in _pairs()])
def test_the_port_counts_exactly_what_strict_py_counts(name: str, tmp_path: Path) -> None:
    _name, draft, example = next(p for p in _pairs() if p[0] == name)
    assert _port(draft, example) == _strict_py(tmp_path, draft, example)


def test_the_drafts_offenders_fail_strict_py_before(tmp_path: Path) -> None:
    bad, _first = _strict_py(tmp_path, DRAFT, EXAMPLE)
    assert set(bad) == {"blank", "label", "caps", "text"} and sum(bad.values()) >= 15


def test_no_example_or_an_unreadable_draft_finds_nothing() -> None:
    assert reference.findings([{"name": "X.docx"}], lambda _d: DRAFT, reference.References([], held=True)) == []
    assert format_strict.offenders(b"not a word file", format_strict.reference([EXAMPLE]))[0] == {}
