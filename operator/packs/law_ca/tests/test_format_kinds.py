"""strict.py's rule and the writer that copies the firm's paragraphs are every document kind's, by kind data.

WHY (2026-12-10). The spacing and underline check (format_check.py) compares by role on a few properties and
let misformatted propounded sets through; sets moved to strict.py's rule and a writer that copies the firm's
own paragraphs (format_strict.py, #4515). Every kind builds its Word files the same way, so a kind is held to
the same rule when it names its example files (its format.toml): no kind is named in code.

THE GATE, per kind. Each example fixture the kind names, scored against the kind's other fixtures, has no
offender by strict.py's rule and no finding by the spacing and underline check, which runs beside it: the
rule never holds the firm's own format. A kind that names files the repo does not hold, or fewer than two,
fails. A synthetic draft of each such kind carries known offenders; the writer leaves none, words identical.
A kind with no example fixture in the repo names none and keeps the format check alone. Every Word file here
is invented (tests/fixtures/format/<kind>/).
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.documents import format_apply, format_check, format_strict, job, reference
from packs.law_ca.tests.test_document_job import Ctx
from packs.law_ca.tests.test_format_check import _docx
from workrunner.core.registry import load_plugin

# The test parses only Word files it built itself from invented parts; the code under test reads drafts
# through format_check.part(), which refuses DOCTYPE and ENTITY declarations.
from xml.etree import ElementTree  # nosemgrep: python.lang.security.use-defused-xml.use-defused-xml

HERE = Path(__file__).resolve().parent
KINDS = HERE.parent / "kinds"
FIXTURES = HERE / "fixtures" / "format"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _document_kinds() -> list[str]:
    """Every kind whose job is the law pack's document job (documents/job.py)."""
    out = []
    for plugin in sorted(KINDS.glob("*/plugin.py")):
        module = load_plugin(plugin, f"_format_kinds_{plugin.parent.name}")
        if isinstance(getattr(module, "JOB", None), job.Job):
            out.append(plugin.parent.name)
    return out


DOCUMENT_KINDS = _document_kinds()
HELD = [k for k in DOCUMENT_KINDS if format_strict.held(KINDS / k)]


def _word(folder: Path, name: str) -> bytes:
    """A fixture's paragraphs as an invented Word file, with the kind's styles where it has them."""
    styles = folder / "styles.xml"
    body = "".join((folder / name).read_text(encoding="utf-8").split("\n"))
    return _docx(body, styles.read_text(encoding="utf-8").strip() if styles.is_file() else "")


def _examples(kind_dir: Path, folder: Path) -> dict[str, bytes]:
    return {name: _word(folder, name) for name in format_strict.examples_named(kind_dir)}


def _left_out(examples: dict[str, bytes]) -> dict[str, tuple[dict[str, int], int]]:
    """Each example scored as a held-out document: strict.py's rule against the other examples of its own
    kind of set (reference.References), and the format check against all the others. An example with no
    sibling of its kind gets no strict score ({}), as a draft with none is the format check's alone."""
    out = {}
    for name, data in examples.items():
        others = [d for n, d in examples.items() if n != name]
        lib = reference.References(others, held=True).of(data).lib
        bad = dict(format_strict.offenders(data, lib.ref)[0]) if lib is not None else {}
        out[name] = (bad, len(format_check.findings(name, data, format_check.firm_uses(others))))
    return out


def _gate(kind_dir: Path, folder: Path) -> None:
    """Each named example of the kind, held out: no offender by either check."""
    names = format_strict.examples_named(kind_dir)
    assert len(names) >= 2, f"{kind_dir.name} names {len(names)} example fixtures; the gate needs two or more"
    missing = [n for n in names if not (folder / n).is_file()]
    assert not missing, f"{kind_dir.name} names example fixtures the repo does not hold: {missing}"
    examples = _examples(kind_dir, folder)
    pools = reference.References(examples.values(), held=True)
    assert any(len(group) >= 2 for group in pools.groups.values()), f"{kind_dir.name}: no two examples of one kind"
    for name, (bad, found) in _left_out(examples).items():
        assert not bad and not found, f"{kind_dir.name}/{name}: {bad}, {found} format findings"


def _texts(data: bytes) -> list[str]:
    doc = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml")
    return [t.text or "" for t in ElementTree.fromstring(doc).iter(f"{W}t")]


def test_every_document_kind_says_in_its_own_data_which_rule_holds_it() -> None:
    assert len(DOCUMENT_KINDS) >= 5
    for kind in DOCUMENT_KINDS:
        assert (KINDS / kind / format_strict.FORMAT).is_file(), kind
    assert format_strict.held(KINDS / "discovery_set")  # sets stay on the rule #4515 put them on


def test_a_kind_that_names_no_example_keeps_the_format_check_alone() -> None:
    """Briefs, outlines, pleadings charts and OSC responses have no example fixture; memos have, and name none by decision (their format.toml):
    the firm's own memos differ from each other under strict.py's rule (proof 3 of #4523)."""
    assert set(DOCUMENT_KINDS) - set(HELD) == {
        "depo_outline",
        "legal_memo",
        "mediation_brief",
        "osc_response",
        "pleadings_chart",
    }
    for kind in set(DOCUMENT_KINDS) - set(HELD):
        assert format_strict.examples_named(KINDS / kind) == ()


@pytest.mark.parametrize("kind", HELD)
def test_the_firms_own_examples_of_the_kind_pass_both_checks(kind: str) -> None:
    _gate(KINDS / kind, FIXTURES / kind)


@pytest.mark.parametrize("kind", HELD)
def test_a_draft_with_known_offenders_is_written_as_the_firms_own_words_identical(kind: str) -> None:
    folder = FIXTURES / kind
    examples = list(_examples(KINDS / kind, folder).values())
    draft = _word(folder, "draft.xml")
    lib = format_strict.library(examples)
    firm = format_check.firm_uses(examples)
    before, _first = format_strict.offenders(draft, lib.ref)
    assert sum(before.values()) >= 5
    assert format_check.findings("Draft.docx", draft, firm) != []
    out = format_apply.apply(draft, firm, lib)
    assert format_strict.offenders(out, lib.ref)[0] == {}
    assert format_check.findings("Draft.docx", out, firm) == []
    assert out != draft and _texts(out) == _texts(draft)


# -- the gate itself can fail -------------------------------------------------------------------------------


def _kind(tmp: Path, names: str) -> Path:
    (tmp / "format.toml").write_text(f"[format]\nexamples = [{names}]\n", encoding="utf-8")
    return tmp


def test_the_gate_fails_with_no_example_fixture(tmp_path: Path) -> None:
    for names in ("", '"example.xml"', '"example.xml", "gone.xml"'):
        with pytest.raises(AssertionError):
            _gate(_kind(tmp_path, names), FIXTURES / "legal_memo")


def test_the_gate_fails_on_an_example_formatted_unlike_the_others(tmp_path: Path) -> None:
    folder = tmp_path / "fixtures"
    folder.mkdir()
    (folder / "example.xml").write_text((FIXTURES / "legal_memo" / "example.xml").read_text(encoding="utf-8"))
    (folder / "odd.xml").write_text(
        (FIXTURES / "legal_memo" / "accepted.xml")
        .read_text(encoding="utf-8")
        .replace("<w:rPr>", "<w:rPr><w:strike/>", 1)
    )
    with pytest.raises(AssertionError, match="odd.xml"):
        _gate(_kind(tmp_path, '"example.xml", "odd.xml"'), folder)


def test_an_example_code_cannot_read_holds_nothing_and_writes_nothing() -> None:
    """No readable example is no reference: the page-break seed alone would hold every paragraph."""
    draft = _word(FIXTURES / "legal_memo", "draft.xml")
    assert not format_strict.readable([b"PK not a word file"])
    refs = reference.References([b"PK not a word file"], held=True)
    assert reference.findings([{"name": "D.docx"}], lambda _d: draft, refs) == []
    docs = [{"name": "D.docx"}]
    kept = format_apply.documents(docs, lambda _d: draft, lambda *_a: {}, refs, 10**7)
    assert kept == docs


# -- each document against the examples of its own kind of set (the proof of #4523, 2026-12-10) -------------

_HEAD = {
    "SPECIAL INTERROGATORY": '<w:pPr><w:spacing w:line="480" w:lineRule="auto"/></w:pPr>',
    "REQUEST FOR ADMISSION": '<w:pPr><w:spacing w:line="480" w:lineRule="auto"/><w:jc w:val="center"/></w:pPr>',
}
_TEXT = {
    "SPECIAL INTERROGATORY": '<w:pPr><w:spacing w:line="480" w:lineRule="auto"/><w:ind w:firstLine="720"/></w:pPr>',
    "REQUEST FOR ADMISSION": '<w:pPr><w:spacing w:line="480" w:lineRule="auto"/><w:ind w:left="720"/></w:pPr>',
}
#: Both kinds underline their headings and double space (the format check reads only those); they differ in
#: alignment and indents, which only strict.py's rule reads. The format check pools every kind's examples too.
_U = '<w:rPr><w:u w:val="single"/></w:rPr>'
_B = '<w:rPr><w:b/><w:u w:val="single"/></w:rPr>'


def _typed(head: str, n: int, *, heading: str | None = None, rpr: str | None = None) -> bytes:
    """An invented set of one kind, formatted as that kind's examples are (a heading's own pPr and rPr)."""
    rpr = rpr if rpr is not None else (_U if head.startswith("SPECIAL") else _B)
    body = f'<w:p><w:pPr><w:jc w:val="center"/></w:pPr><w:r><w:t>PLAINTIFF\'S {head}S, SET ONE</w:t></w:r></w:p>'
    for i in range(1, n + 1):
        body += f"<w:p>{heading or _HEAD[head]}<w:r>{rpr}<w:t>{head} NO. {i}:</w:t></w:r></w:p>"
        body += f"<w:p>{_TEXT[head]}<w:r><w:t>Item {i} of the incident.</w:t></w:r></w:p>"
    return _docx(body + "<w:p><w:r><w:t>DATED: December 1, 2026</w:t></w:r></w:p>")


SROG_1, SROG_2 = _typed("SPECIAL INTERROGATORY", 3), _typed("SPECIAL INTERROGATORY", 5)
RFA_1, RFA_2 = _typed("REQUEST FOR ADMISSION", 3), _typed("REQUEST FOR ADMISSION", 4)


def test_each_document_is_read_as_its_kind_of_set_from_its_own_request_labels() -> None:
    assert [format_strict.subkind(d) for d in (SROG_1, RFA_1)] == ["special_interrogatories", "requests_for_admission"]
    assert format_strict.subkind(_word(FIXTURES / "legal_memo", "example.xml")) is None


def test_held_out_within_each_kind_of_set_scores_zero_and_pooled_across_kinds_does_not() -> None:
    both = {"srog 1": SROG_1, "srog 2": SROG_2, "rfa 1": RFA_1, "rfa 2": RFA_2}
    assert all(bad == {} and found == 0 for bad, found in _left_out(both).values())
    # Mixed: one example of each kind, each held out against the other kind's, as one pool scored it.
    for held, other in ((SROG_1, RFA_1), (RFA_1, SROG_1)):
        assert format_strict.offenders(held, format_strict.reference([other]))[0]


def test_a_set_formatted_as_another_kind_is_held_and_copied_from_its_own_kinds_example() -> None:
    """A pooled reference passes a set wearing the other kind's headings, and its writer leaves them; against
    its own kind's examples it is an offender, and the writer copies its own kind's heading."""
    draft = _typed("SPECIAL INTERROGATORY", 4, heading=_HEAD["REQUEST FOR ADMISSION"], rpr=_B)
    examples = [SROG_1, SROG_2, RFA_1, RFA_2]
    assert format_strict.offenders(draft, format_strict.reference(examples))[0] == {}  # pooled: passes
    refs = reference.References(examples, held=True)
    own = refs.of(draft).lib
    assert own is not None and format_strict.offenders(draft, own.ref)[0]
    found = reference.findings([{"name": "S.docx"}], lambda _d: draft, refs)
    assert len(found) == 1 and found[0]["code"] == format_check.CODE
    kept: dict[str, bytes] = {}
    out = format_apply.documents(
        [{"name": "S.docx"}], lambda _d: draft, lambda n, b: kept.setdefault(n, b) and {}, refs, 10**7
    )
    assert out and format_strict.offenders(kept["S.docx"], own.ref)[0] == {}
    assert _texts(kept["S.docx"]) == _texts(draft) and b'<w:jc w:val="center"/></w:pPr><w:r><w:rPr><w:b/>' not in (
        zipfile.ZipFile(io.BytesIO(kept["S.docx"])).read("word/document.xml")
    )


def test_a_document_with_no_example_of_its_kind_falls_to_another_kinds_and_with_none_is_recorded() -> None:
    """Proof 5 of #4523: a firm's one example of a kind no draft shared held every draft. The firm's own of one
    other kind of set is the last tier (library/pick.py, other_set_type): the checks compare formatting, never
    a label's words. With no example at all, the format check alone, recorded."""
    body = "".join(
        f"<w:p><w:r><w:t>REQUEST FOR PRODUCTION NO. {i}:</w:t></w:r></w:p><w:p><w:r><w:t>All papers {i}.</w:t></w:r></w:p>"
        for i in range(1, 4)
    )
    rfp = _docx(body)
    assert format_strict.subkind(rfp) == "requests_for_production"
    refs = reference.References([SROG_1, RFA_1], held=True)
    ref = refs.of(rfp)
    assert ref.tier == "other_set_type" and ref.examples == [RFA_1] and ref.lib is not None
    assert reference.fallbacks([{"name": "P.docx"}], lambda _d: rfp, refs) == []
    none = reference.References([b"PK not a word file"], held=True)
    assert not none.of(rfp).found and none.of(rfp).lib is None


# -- the spacing and underline check, per kind of set too -----------------------------------------------------

#: Admissions whose headings are bold and not underlined, beside interrogatories whose headings are underlined.
RFA_BOLD_1 = _typed("REQUEST FOR ADMISSION", 3, rpr="<w:rPr><w:b/></w:rPr>")
RFA_BOLD_2 = _typed("REQUEST FOR ADMISSION", 4, rpr="<w:rPr><w:b/></w:rPr>")


def test_the_format_check_compares_each_set_with_its_own_kinds_examples() -> None:
    examples = [SROG_1, RFA_BOLD_1, RFA_BOLD_2]
    pooled = format_check.findings("S.docx", SROG_2, format_check.firm_uses(examples))
    assert pooled and "underlined" in pooled[0]["say"]  # the admissions' majority held the interrogatories
    for draft in (SROG_2, _typed("REQUEST FOR ADMISSION", 5, rpr="<w:rPr><w:b/></w:rPr>")):
        assert (
            reference.findings([{"name": "D.docx"}], lambda _d, x=draft: x, reference.References(examples, held=False))
            == []
        )
    wrong = _typed("SPECIAL INTERROGATORY", 4, rpr="<w:rPr><w:b/></w:rPr>")  # an admission's heading look
    assert reference.findings([{"name": "D.docx"}], lambda _d: wrong, reference.References(examples, held=False))


class _LibraryCtx(Ctx):
    def __init__(self, tmp: Path, ask: str, examples: list[bytes]) -> None:
        super().__init__(runs={}, tmp=tmp)
        self.ask = ask
        (tmp / "examples").mkdir()
        for i, data in enumerate(examples):
            (tmp / "examples" / f"example {i}.docx").write_bytes(data)

    def inputs(self) -> dict[str, Any]:
        return {"matter": "M-1", "ask": self.ask}

    def read(self, target: str, query: dict[str, Any]) -> Any:
        return {"base": 1, "examples": 2} if target == "library" else super().read(target, query)


def _library(tmp: Path, ask: str, examples: list[bytes]) -> Any:
    j = load_plugin(KINDS / "discovery_set" / "plugin.py", "_format_kinds_library").JOB
    return j.run_step("library", _LibraryCtx(tmp, ask, examples))


@pytest.mark.parametrize(
    "ask",
    [
        "Please draft special interrogatories to the defendant.",
        "Please draft discovery to the defendant.",  # no kind named: each kind on its own
        "Please draft requests for admission and special interrogatories.",
    ],
)
def test_kinds_that_differ_from_each_other_hold_no_job(tmp_path: Path, ask: str) -> None:
    # One interrogatories example underlined, one admissions example not: pooled, an even split.
    examples = [SROG_1, RFA_BOLD_1]
    assert format_check.firm_uses(examples).decided  # pooled, an even split, settled by the rule
    assert isinstance(_library(tmp_path, ask, examples), job.Done)


def test_a_split_within_the_kind_asked_for_is_settled_and_recorded_before_any_spend(tmp_path: Path) -> None:
    split = [SROG_1, _typed("SPECIAL INTERROGATORY", 4, rpr="<w:rPr><w:b/></w:rPr>"), RFA_BOLD_1]
    found = _library(tmp_path, "Please draft special interrogatories.", split)
    assert isinstance(found, job.Done) and found.result["format_decided"]


# -- d01's shape (proof 3 of #4523): body paragraphs no firm paragraph matches run for run --------------------

_RESP_SINGLE = '<w:pPr><w:spacing w:line="240" w:lineRule="auto"/></w:pPr>'
_RESP_DOUBLE = '<w:pPr><w:spacing w:line="480" w:lineRule="auto"/><w:ind w:firstLine="720"/></w:pPr>'
_RESP_HEAD = '<w:pPr><w:spacing w:line="480" w:lineRule="auto"/></w:pPr>'


def _r(text: str, r_pr: str = "") -> str:
    return f'<w:r>{r_pr}<w:t xml:space="preserve">{text}</w:t></w:r>'


def _responses(body_p_pr: str, body_runs: Any, n: int) -> bytes:
    """Responses: a single spaced caption line, a preliminary statement of ``n`` body paragraphs, two items."""
    body = f"<w:p>{_RESP_SINGLE}{_r('Lee Park, Esq. (SBN 000001)')}</w:p>"
    body += f"<w:p>{_RESP_HEAD}{_r('PRELIMINARY STATEMENT', _U)}</w:p>"
    body += "".join(f"<w:p>{body_p_pr}{''.join(body_runs(k))}</w:p>" for k in range(n))
    for i in (1, 2):
        body += f"<w:p>{_RESP_HEAD}{_r(f'SPECIAL INTERROGATORY NO. {i}:', _U)}</w:p><w:p>{_RESP_DOUBLE}{_r(f'State item {i}.')}</w:p>"
        body += f"<w:p>{_RESP_HEAD}{_r(f'RESPONSE TO SPECIAL INTERROGATORY NO. {i}:', _U)}</w:p>"
        body += f"<w:p>{_RESP_DOUBLE}{_r('Responding Party answers.')}</w:p>"
    return _docx(body + f"<w:p>{_RESP_SINGLE}{_r('DATED: December 1, 2026')}</w:p>")


def test_body_paragraphs_with_a_run_split_unlike_the_firms_meet_both_checks_after_the_writer() -> None:
    """The firm's body paragraphs carry a bold lead-in and a plain run; the draft's carry one plain run, single
    spaced like the caption, so strict.py's rule passes them and the format check holds them. The writer
    copied nothing before (no firm body paragraph matches run for run): now the role's settled paragraph
    formatting, each run keeping a format the firm uses with it."""
    example = _responses(
        _RESP_DOUBLE, lambda k: [_r("Responding Party ", "<w:rPr><w:b/></w:rPr>"), _r(f"objects to point {k}.")], 3
    )
    draft = _responses(_RESP_SINGLE, lambda k: [_r(f"Responding Party objects to point {k}.")], 10)
    lib, firm = format_strict.library([example]), format_check.firm_uses([example])
    assert format_strict.offenders(draft, lib.ref)[0] == {}
    assert [f["say"].split(" under ")[0] for f in format_check.findings("R.docx", draft, firm)] == [
        "The body paragraphs"
    ]
    out = format_apply.apply(draft, firm, lib)
    assert format_strict.offenders(out, lib.ref)[0] == {}
    assert format_check.findings("R.docx", out, firm) == []
    assert _texts(out) == _texts(draft)


def test_a_set_whose_labels_name_no_kind_is_read_by_its_title() -> None:
    """Proof 4 of #4523: requests labelled "REQUEST NO. 1:" name no kind of set; the title does."""
    for title, kind in (
        ("PLAINTIFF'S REQUESTS FOR ADMISSION TO DEFENDANT, SET ONE", "requests_for_admission"),
        ("PLAINTIFF'S REQUESTS FOR PRODUCTION OF DOCUMENTS, SET ONE", "requests_for_production"),
        ("PLAINTIFF'S SPECIAL INTERROGATORIES TO DEFENDANT, SET ONE", "special_interrogatories"),
    ):
        body = f'<w:p><w:pPr><w:jc w:val="center"/></w:pPr>{_r(title)}</w:p>'
        body += "".join(f"<w:p>{_r(f'REQUEST NO. {i}:', _U)}</w:p><w:p>{_r(f'Item {i}.')}</w:p>" for i in (1, 2))
        assert format_strict.subkind(_docx(body)) == kind, title
