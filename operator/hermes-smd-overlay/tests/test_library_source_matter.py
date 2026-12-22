"""An example's source matter (2026-12-21): the optional ``source_matter_id`` an
example entry carries, the matter its filed paper came from. Provenance only.
A ledger written before it existed reads and dumps byte for byte the same.
Every name, id and line of text is made up."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from establish_intake import library_accept as LA
from establish_intake import library_stock as S
from shared import library_ledger as L
from tests.library_fixtures import FakeVault, docx, p, sha
from tests.test_library_example import (  # noqa: F401 - examples_on is the autouse switch fixture
    NOW,
    _acc,
    _ledger,
    _made,
    _vault,
    examples_on,
)

FINISHED = docx(p("Responding party Lee Sample answers Request No. 4: Deny."))

#: A ledger as a release before source_matter_id wrote it: a base, two examples, a retired example.
OLD = {
    "schema_version": 1,
    "entries": [
        {
            "kind": "memo",
            "attorney": None,
            "file_id": "f-base",
            "version": "v3",
            "sha256": "1" * 64,
            "contract": "styles",
            "accepted_by": "admin@firm.example",
            "accepted_at": "2026-11-01T10:00:00Z",
            "replaces": None,
        },
        {
            "kind": "discovery_set",
            "attorney": "attorney-z",
            "file_id": "f-ex-1",
            "version": "filed",
            "sha256": "2" * 64,
            "contract": "example",
            "accepted_by": "smd:from-firm-filing:f-ex-1",
            "accepted_at": "2026-12-04T10:00:00Z",
            "replaces": None,
            "set_type": "requests_for_production",
        },
        {
            "kind": "memo",
            "attorney": None,
            "file_id": "f-ex-2",
            "version": "filed",
            "sha256": "3" * 64,
            "contract": "example",
            "accepted_by": "smd:from-firm-filing:f-ex-2",
            "accepted_at": "2026-12-05T10:00:00Z",
            "replaces": None,
        },
    ],
    "superseded": [
        {
            "kind": "memo",
            "attorney": None,
            "file_id": "f-ex-0",
            "version": "filed",
            "sha256": "4" * 64,
            "contract": "example",
            "accepted_by": "smd:from-firm-filing:f-ex-0",
            "accepted_at": "2026-12-02T10:00:00Z",
            "replaces": None,
            "retired": {"by": "smd", "at": "2026-12-08T10:00:00Z", "why": "not the firm's voice"},
        }
    ],
}


def test_an_older_ledger_reads_and_dumps_byte_for_byte_the_same() -> None:
    raw = json.dumps(OLD, indent=2, sort_keys=True).encode("utf-8") + b"\n"
    ledger = L.parse_ledger(raw)
    assert all(e.source_matter_id is None for e in ledger.entries + ledger.superseded)
    assert L.dump_ledger(ledger) == raw


def test_a_ledger_the_writer_wrote_before_round_trips(tmp_path: Path) -> None:
    fake = FakeVault()
    assert LA.accept_file(_acc(), _vault(tmp_path, fake)).status == "installed"
    from spec_applier import library as lib

    raw = fake.objects[lib.ledger_key("example-firm")]
    assert b"source_matter_id" not in raw
    assert L.dump_ledger(L.parse_ledger(raw)) == raw


def test_the_writer_records_an_examples_source_matter(tmp_path: Path) -> None:
    fake = FakeVault()
    out = LA.accept_file(
        _acc(data=FINISHED, source_matter_id="matter-5150"), _vault(tmp_path, fake)
    )
    assert out.status == "installed", out
    (e,) = _ledger(fake).examples_for("discovery_response", "requests_for_admission", None)
    assert e.source_matter_id == "matter-5150"
    raw = L.dump_ledger(_ledger(fake))
    assert L.parse_ledger(raw).entries[0].source_matter_id == "matter-5150"


@pytest.mark.parametrize(
    "entry, why",
    [
        ({**OLD["entries"][0], "source_matter_id": "matter-1"}, "an example's matter id only"),
        ({**OLD["entries"][2], "source_matter_id": ""}, "an example's matter id only"),
        ({**OLD["entries"][2], "source_matter_id": 42}, "an example's matter id only"),
    ],
)
def test_a_source_matter_is_an_examples_and_an_id(entry: dict, why: str) -> None:
    doc = {**OLD, "entries": [entry]}
    assert any(why in problem for problem in L.validate_ledger(doc))


def test_a_submission_carries_it_and_an_older_one_reads_as_none() -> None:
    acc = {
        "kind": "memo",
        "attorney": None,
        "file_id": "f-memo",
        "version": "v1",
        "contract": L.EXAMPLE,
        "accepted_by": "smd:from-firm-filing:f-memo",
        "accepted_at": NOW,
        "fixed_strings": [],
        "replaces": None,
        "chart_source": None,
        "set_type": None,
        "sha256": sha(FINISHED),
    }
    sub = {
        "scope": LA.SCOPE,
        "phase": "install",
        "run_id": "run-2",
        "created_at": NOW,
        "acceptance": acc,
    }
    old, problems = LA.parse_submission(sub, FINISHED)
    assert problems == [] and old is not None and old.source_matter_id is None
    sub["acceptance"] = {**acc, "source_matter_id": "matter-77"}
    new, problems = LA.parse_submission(sub, FINISHED)
    assert problems == [] and new is not None and new.source_matter_id == "matter-77"
    sub["acceptance"] = {**acc, "source_matter_id": 77}
    assert LA.parse_submission(sub, FINISHED)[0] is None


@pytest.mark.parametrize("matter", ["matter-8080", None])
def test_the_hand_tool_reads_a_sidecar_with_or_without_it(
    tmp_path: Path, matter: str | None
) -> None:
    d = _made(tmp_path, "file-31", FINISHED, "requests_for_admission")
    if matter:
        side = json.loads((d / S.SIDECAR).read_text())
        (d / S.SIDECAR).write_text(json.dumps({**side, "source_matter_id": matter}))
    fake = FakeVault()
    out = S.stock(d, _vault(tmp_path, fake), replace_current=False, check_only=False, now=NOW)
    assert out["status"] == "installed", out
    (e,) = _ledger(fake).examples_for("discovery_response", "requests_for_admission", None)
    assert e.source_matter_id == matter
