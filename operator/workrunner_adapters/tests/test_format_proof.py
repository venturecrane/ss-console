"""The planted-control proof (format_proof.py): the firm's own finals pass, every plant is flagged, and a check
that flags nothing fails the proof. Every Word file here is invented."""

from __future__ import annotations

from pathlib import Path

import pytest

from packs.law_ca.documents import format_strict
from packs.law_ca.tests.test_format_check import _docx
from packs.law_ca.tests.test_format_kinds import _RESP_DOUBLE, _RESP_SINGLE, _r, _responses, _typed
from workrunner_adapters import format_proof

UNDER, BOLD = '<w:rPr><w:u w:val="single"/></w:rPr>', "<w:rPr><w:b/></w:rPr>"


def _library(folder: Path) -> Path:
    folder.mkdir()
    files = {
        "example - special interrogatories - lee park - 1.docx": _typed("SPECIAL INTERROGATORY", 3, rpr=UNDER),
        "example - special interrogatories - firm - 2.docx": _typed("SPECIAL INTERROGATORY", 3, rpr=BOLD),
        "example - special interrogatories - ann roe - 3.docx": _responses(
            _RESP_DOUBLE, lambda k: [_r("Responding Party ", BOLD), _r(f"objects to point {k}.")], 3
        ),
    }
    for name, data in files.items():
        (folder / name).write_bytes(data)
    return folder


def test_the_finals_pass_and_every_plant_is_flagged(tmp_path: Path) -> None:
    said: list[str] = []
    drafts = tmp_path / "drafts"
    drafts.mkdir()
    (drafts / "d01.docx").write_bytes(_responses(_RESP_SINGLE, lambda k: [_r(f"Responding Party objects to {k}.")], 9))
    assert format_proof.run(_library(tmp_path / "ex"), drafts, "ann roe", said.append) == 0, "\n".join(said)
    assert sum("-> pass" in s for s in said) == 3
    assert sum("-> flagged" in s for s in said) >= 9 and not any("MISSED" in s for s in said)
    assert any(
        s.startswith("draft d01.docx (attorney): after the writer strict 0, format check 0, words same") for s in said
    )


def test_a_check_that_flags_nothing_fails_the_proof(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(format_strict, "offenders", lambda *_a, **_k: ({}, {}))
    said: list[str] = []
    assert format_proof.run(_library(tmp_path / "ex"), None, None, said.append) > 0
    assert any("MISSED" in s for s in said)


def _rfp(n: int) -> bytes:
    body = "".join(
        f"<w:p>{_RESP_DOUBLE}{_r(f'REQUEST FOR PRODUCTION NO. {i}:', UNDER)}</w:p><w:p>{_RESP_DOUBLE}{_r(f'All papers {i}.')}</w:p>"
        for i in range(1, n + 1)
    )
    return _docx(body)


def test_a_draft_the_proof_cannot_score_fails_it(tmp_path: Path) -> None:
    drafts = tmp_path / "drafts"
    drafts.mkdir()
    (drafts / "p.docx").write_bytes(_rfp(3))  # requests for production, for the firm: it has no example at all
    ex = _library(tmp_path / "ex")
    for f in ex.glob("* - firm - *.docx"):
        f.unlink()  # only attorneys' examples left: nothing in the firm's falling order
    said: list[str] = []
    assert format_proof.run(ex, drafts, None, said.append) > 0
    assert any("UNSCORED" in s for s in said)


def test_with_only_an_example_naming_no_set_type_the_drafts_fall_to_it_and_are_scored(tmp_path: Path) -> None:
    """A4's shape: the firm's one response example names no set type; every typed draft is held to it."""
    ex = tmp_path / "ex"
    ex.mkdir()
    body = f"<w:p>{_RESP_SINGLE}{_r('Lee Park, Esq. (SBN 000001)')}</w:p>"
    body += "".join(
        f"<w:p>{_RESP_DOUBLE}{_r('Responding Party ', BOLD)}{_r(f'objects to {k}.')}</w:p>" for k in range(3)
    )
    untyped = _docx(body)  # a response whose words name no kind of set
    (ex / "example - any set - firm - 1.docx").write_bytes(untyped)
    assert format_strict.subkind(untyped) is None
    drafts = tmp_path / "drafts"
    drafts.mkdir()
    (drafts / "d02.docx").write_bytes(_responses(_RESP_SINGLE, lambda k: [_r(f"Responding Party objects to {k}.")], 5))
    said: list[str] = []
    format_proof.run(ex, drafts, None, said.append)
    assert any(s.startswith("draft d02.docx (firm_any_set):") for s in said), "\n".join(said)


def test_a_plant_goes_into_a_role_the_tier_settles_and_the_format_check_flags_it(tmp_path: Path) -> None:
    """Proof 4 of #4523: three plants went into the headings in capitals, which a final with one underlined and
    one plain leaves unsettled, so the format check, which reads only what is settled, could not flag them."""
    body = f"<w:p>{_RESP_SINGLE}{_r('PLAINTIFF S SPECIAL INTERROGATORIES, SET ONE')}</w:p>"
    body += f"<w:p>{_RESP_DOUBLE}{_r('DEFINITIONS', UNDER)}</w:p>"
    for i in (1, 2, 3):
        body += f"<w:p>{_RESP_DOUBLE}{_r(f'SPECIAL INTERROGATORY NO. {i}:', UNDER)}</w:p>"
        body += f"<w:p>{_RESP_DOUBLE}{_r(f'State item {i}.')}</w:p>"
    ex = tmp_path / "ex"
    ex.mkdir()
    (ex / "example - special interrogatories - firm - 1.docx").write_bytes(_docx(body))
    said: list[str] = []
    assert format_proof.run(ex, None, None, said.append) == 0, "\n".join(said)
    assert any(s.startswith("  plant heading underline turned:") and "flagged" in s for s in said)
    assert any(s.startswith("  plant body line spacing changed:") and "flagged" in s for s in said)


def test_what_the_writer_left_is_named_by_role_and_formatting_never_by_words() -> None:
    from packs.law_ca.documents import format_check

    example = _responses(_RESP_DOUBLE, lambda k: [_r("Responding Party ", BOLD), _r(f"objects to {k}.")], 3)
    draft = _responses(_RESP_SINGLE, lambda k: [_r(f"Secret words {k}.")], 6)
    (line,) = format_proof.why_left(draft, format_strict.library([example]), format_check.firm_uses([example]))
    assert line.startswith("body paragraphs spacing: 7 paragraphs carry ['1.0'], the tier settles 2.0")
    assert "Secret" not in line


def test_a_numbered_draft_of_a_typed_example_is_held_structure_and_the_notes_file_is_never_scored(
    tmp_path: Path,
) -> None:
    """Proof 6 of #4523: d16 to d18 are held by strict.py's rule with every label kept, the right outcome
    (the writer never converts label structure); d15, the attorney's notes, is not a filed document."""
    from packs.law_ca.discovery import companion
    from packs.law_ca.tests.test_format_rendered import numbered_set, typed_set

    ex = tmp_path / "ex"
    ex.mkdir()
    (ex / "example - requests for admission - firm - 1.docx").write_bytes(typed_set())
    drafts = tmp_path / "drafts"
    drafts.mkdir()
    (drafts / "d16.docx").write_bytes(numbered_set(n=4))
    (drafts / companion.NAME).write_bytes(b"PK not scored")
    older = "Special Interrogatories - M-1 - 2026-11-30 - attorney notes.docx"  # an older job's notes
    (drafts / older).write_bytes(b"PK not scored either")
    said: list[str] = []
    assert format_proof.run(ex, drafts, None, said.append) == 0, "\n".join(said)
    assert any(s.startswith("draft d16.docx (firm):") and s.endswith("labels kept -> HELD-STRUCTURE") for s in said)
    assert not any(companion.NAME in s or older in s for s in said)
