"""The discovery groundwork is dark: the new optional sections of
``drafting-firm.yaml`` (``phrase_book``, ``discovery_counts``, the
``decl_2033_050`` attachment) are validated in the closed schema and change
nothing when absent, and the rules-stage hooks return what they were given.
Every value here is invented.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
import yaml
from drafting_testkit import make_inputs

from tasks.drafting import counts, firm as firm_mod

BOOK = [
    {
        "key": "privacy",
        "kind": "objection",
        "text": "Responding party objects to Request No. {item} as it seeks private information.",
        "names": ["privacy"],
        "sets": ["requests_for_production"],
        "source": "invented",
    }
]


def _inputs(tmp_path: Path, files: dict[str, str] | None = None, **sections) -> Path:
    root = make_inputs(tmp_path / "inputs")
    cfg = root / "drafting-firm.yaml"
    data = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    for rel, text in (files or {}).items():
        (root / rel).write_text(text, encoding="utf-8")
        data["inputs"][rel] = hashlib.sha256((root / rel).read_bytes()).hexdigest()
    for k, v in sections.items():
        if k == "attachments":
            data["attachments"].update(v)
        else:
            data[k] = v
    cfg.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return root


def _errors(root: Path) -> list[str]:
    data = yaml.safe_load((root / "drafting-firm.yaml").read_text(encoding="utf-8"))
    return firm_mod.validate(data)


def test_an_authored_phrase_book_is_validated_and_pinned(tmp_path):
    section = {"path": "phrase-book.json", "stages": ["revise"]}
    root = _inputs(tmp_path, {"phrase-book.json": json.dumps(BOOK)}, phrase_book=section)
    f = firm_mod.load(str(root))
    assert f.data["phrase_book"] == section


@pytest.mark.parametrize(
    ("section", "fragment"),
    [
        ({"path": "phrase-book.json"}, "expected exactly"),
        ({"path": "phrase-book.json", "stages": ["review"]}, "is not one of"),
        ({"path": "phrase-book.json", "stages": ["revise", "revise"]}, "named twice"),
        ({"path": "phrase-book.json", "stages": []}, "one or more"),
        ({"path": "phrase-book.json", "stages": ["revise"], "extra": 1}, "expected exactly"),
    ],
)
def test_a_malformed_phrase_book_section_is_refused(tmp_path, section, fragment):
    root = _inputs(tmp_path, {"phrase-book.json": "[]"}, phrase_book=section)
    assert any(fragment in e for e in _errors(root)), _errors(root)


def test_a_phrase_book_file_not_pinned_is_refused(tmp_path):
    root = _inputs(tmp_path, phrase_book={"path": "unpinned.json", "stages": ["first_draft"]})
    assert "phrase_book.path: unpinned.json is not pinned in inputs" in _errors(root)


def test_discovery_counts_is_a_closed_shape(tmp_path):
    good = {"special_interrogatories": {"min": 50, "max": 75}, "requests_for_admission": {"max": 50}}
    f = firm_mod.load(str(_inputs(tmp_path, discovery_counts=good)))
    assert f.data["discovery_counts"] == good
    assert counts.validate({"special_interrogatories": {"min": 80, "max": 75}}) == [
        "discovery_counts.special_interrogatories: min is above max"
    ]
    assert counts.validate({"depositions": {"max": 5}})[0].startswith("discovery_counts.depositions: unknown set")
    assert "expected {min?, max?}" in counts.validate({"requests_for_admission": {"most": 5}})[0]
    assert "whole number" in counts.validate({"requests_for_admission": {"max": 0}})[0]
    assert counts.validate({}) and counts.validate([1])


def test_the_2033_declaration_attachment_is_accepted_when_pinned_and_refused_when_not(tmp_path):
    ok = _inputs(
        tmp_path / "a",
        {"decl-2033-050.md": "DECLARATION (invented)"},
        attachments={"decl_2033_050": "decl-2033-050.md"},
    )
    assert _errors(ok) == []
    bad = _inputs(tmp_path / "b", attachments={"decl_2033_050": "decl-2033-050.md"})
    assert "attachments.decl_2033_050: decl-2033-050.md is not pinned in inputs" in _errors(bad)


def test_forty_requests_for_admission_need_their_declaration():
    assert counts.declaration("requests_for_admission", 40) == "decl_2033_050"
