"""The planted-control proof (format_proof.py): the firm's own finals pass, every plant is flagged, and a check
that flags nothing fails the proof. Every Word file here is invented."""

from __future__ import annotations

from pathlib import Path

import pytest

from packs.law_ca.documents import format_strict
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
