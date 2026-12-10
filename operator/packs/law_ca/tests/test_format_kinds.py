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

import pytest

from packs.law_ca.documents import format_apply, format_check, format_strict, job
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


def _gate(kind_dir: Path, folder: Path) -> None:
    """Each named example of the kind, against the others: no offender by either check."""
    names = format_strict.examples_named(kind_dir)
    assert len(names) >= 2, f"{kind_dir.name} names {len(names)} example fixtures; the gate needs two or more"
    missing = [n for n in names if not (folder / n).is_file()]
    assert not missing, f"{kind_dir.name} names example fixtures the repo does not hold: {missing}"
    examples = _examples(kind_dir, folder)
    for name, data in examples.items():
        others = [d for n, d in examples.items() if n != name]
        bad, first = format_strict.offenders(data, format_strict.reference(others))
        assert not bad, f"{kind_dir.name}/{name}: {dict(bad)} at {first}"
        assert format_check.findings(name, data, format_check.firm_uses(others)) == [], f"{kind_dir.name}/{name}"


def _texts(data: bytes) -> list[str]:
    doc = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml")
    return [t.text or "" for t in ElementTree.fromstring(doc).iter(f"{W}t")]


def test_every_document_kind_says_in_its_own_data_which_rule_holds_it() -> None:
    assert len(DOCUMENT_KINDS) >= 5
    for kind in DOCUMENT_KINDS:
        assert (KINDS / kind / format_strict.FORMAT).is_file(), kind
    assert format_strict.held(KINDS / "discovery_set")  # sets stay on the rule #4515 put them on


def test_a_kind_with_no_example_fixture_keeps_the_format_check_alone() -> None:
    for kind in set(DOCUMENT_KINDS) - set(HELD):
        assert format_strict.examples_named(KINDS / kind) == ()
        assert not [p for p in (FIXTURES / kind).glob("*.xml") if p.name != "draft.xml"], kind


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
        .replace("<w:rPr>", '<w:rPr><w:highlight w:val="yellow"/>', 1)
    )
    with pytest.raises(AssertionError, match="odd.xml"):
        _gate(_kind(tmp_path, '"example.xml", "odd.xml"'), folder)


def test_an_example_code_cannot_read_holds_nothing_and_writes_nothing() -> None:
    """No readable example is no reference: the page-break seed alone would hold every paragraph."""
    draft = _word(FIXTURES / "legal_memo", "draft.xml")
    assert not format_strict.readable([b"PK not a word file"])
    assert format_strict.document_findings([{"name": "D.docx"}], lambda _d: draft, [b"PK not a word file"]) == []
    docs = [{"name": "D.docx"}]
    kept = format_apply.documents(docs, lambda _d: draft, lambda *_a: {}, [b"PK not a word file"], 10**7, True)
    assert kept == docs
