"""Every drafted document is written in the firm's baseline voice, varied for the attorney it is for, and the
seat's drafting lane and the client workspace's route choose that voice the same way (2026-12-10).

The attorney is the matter's responsible attorney unless the request names another of the firm's
attorneys; who sent the request never decides it. The voice is the SDK's one selection
(operator_connector_sdk.library.voice): the firm's own finished documents, the attorney's own, the wording
rules by whom they name, and the attorney's recorded preferences. Every firm, attorney, file, rule and
preference here is invented.
"""

from __future__ import annotations

import base64
import hashlib
import json
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import library_testkit as lt
from operator_connector_sdk.library import EXAMPLE, MemoryLibrary, voice
from operator_connector_sdk.library.caller import VOICE, record_problems
from tasks import wording_rules_store
from tasks.drafting import firm_rules, library_pick
from test_drafting_library_examples import _paper

OPERATOR = Path(__file__).resolve().parents[3]
if str(OPERATOR) not in sys.path:
    sys.path.insert(0, str(OPERATOR))

RESPONSE, SROG = "discovery_response", "special_interrogatories"
ANN, BO, CY = "Ann Field", "Bo Grant", "Cy Hale"
ROSTER = {
    "schema_version": 1,
    "attorneys": [
        {"name": ANN, "emails": ["ann@firm.example"]},
        {"name": BO, "emails": ["bo@firm.example"]},
        {"name": CY, "emails": ["cy@firm.example"]},
    ],
}
#: A paralegal: sends requests, is no attorney, has no voice of their own.


def _rule(rule_id: str, attorney: str | None) -> dict[str, Any]:
    return {
        "rule_id": rule_id,
        "text": f"Rule {rule_id}.",
        "wording": [f"Rule {rule_id} words."],
        "doc_kinds": [RESPONSE],
        "attorney": attorney,
        "property": "voice",
        "at": "2026-12-01T00:00:00Z",
        "instructed_by": "admin@firm.example",
        "applied_by": "admin@firm.example",
    }


RULES = [_rule("f1f1f1f1", None), _rule("a1a1a1a1", ANN), _rule("b1b1b1b1", BO)]


@pytest.fixture
def seat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """A seat with a roster, a library holding the firm's and two attorneys' finished responses, wording
    rules for the firm and each attorney, and Ann's recorded preferences."""
    spec = tmp_path / "specs"
    spec.mkdir()
    monkeypatch.setenv(firm_rules.ENV_DIR, str(spec))
    roster_dir = tmp_path / "roster"
    roster_dir.mkdir()
    (roster_dir / "attorneys.json").write_text(json.dumps(ROSTER))
    monkeypatch.setenv("SMD_ATTORNEY_ROSTER_DIR", str(roster_dir))
    yaml = tmp_path / "customer.yaml"
    yaml.write_text("logic_in_code:\n  wording_rules: enforce\n", "utf-8")
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(yaml))
    lib = MemoryLibrary()
    monkeypatch.setattr(library_pick, "open_store", lambda _seat: lib)
    entries = []
    for fid, who in (("firm-srog", None), ("ann-srog", "ann field"), ("bo-srog", "bo grant")):
        e = lt.entry(lib, fid, RESPONSE, _paper(fid), attorney=who)
        entries.append(replace(e, contract=EXAMPLE, set_type=SROG, accepted_by=f"smd:from-firm-filing:{fid}"))
    lt.install(spec, *entries)
    blob = json.dumps({"schema_version": wording_rules_store.SCHEMA_VERSION, "rules": RULES}).encode()
    (spec / wording_rules_store.WORDING_REL).parent.mkdir(parents=True, exist_ok=True)
    (spec / wording_rules_store.WORDING_REL).write_bytes(blob)
    manifest = json.loads((spec / "manifest.json").read_text())  # the library's, as root commits both
    manifest[wording_rules_store.MANIFEST_KEY] = {
        wording_rules_store.WORDING_REL: {"sha256": hashlib.sha256(blob).hexdigest()}
    }
    (spec / "manifest.json").write_text(json.dumps(manifest))
    pref = json.dumps({"schema_version": 1, "person": "ann@firm.example", "body": "Never use Latin phrases."}).encode()
    (spec / "preferences").mkdir()
    (spec / "preferences" / "ann.json").write_bytes(pref)
    prefs = {
        "preferences": {
            "ann": {
                "person": "ann@firm.example",
                "rel_path": "preferences/ann.json",
                "sha256": hashlib.sha256(pref).hexdigest(),
            }
        }
    }
    (spec / voice.PREFS_MANIFEST).write_text(json.dumps(prefs))
    return SimpleNamespace(spec=spec, roster=roster_dir, lib=lib, entries=entries, tmp=tmp_path)


def test_the_record_carries_the_voice_by_ids_and_codes() -> None:
    v = voice.select([], SROG, "ann field").to_json()
    base = {
        "schema_version": 1,
        "path": "drafting_task",
        "kind": RESPONSE,
        "resolution": {},
        "base": {},
        "overridden": None,
    }
    assert voice.record_problems({"u1": v}) == []
    assert any("voice.u1" in p for p in record_problems({**base, VOICE: {"u1": {**v, "code": "made_up"}}}))


def _workspace_examples(seat: SimpleNamespace) -> list[dict[str, Any]]:
    """The library's examples as the workspace's seat script returns them (voice_inputs.VOICE_SCRIPT)."""
    return [
        {
            "file_id": e.file_id,
            "sha256": e.sha256,
            "attorney": e.attorney,
            "set_type": e.set_type,
            "data": base64.b64encode(_paper(e.file_id)).decode(),
        }
        for e in seat.entries
    ]


def test_the_proof_names_each_attorneys_voice_by_counts_and_ids_only(seat) -> None:
    from document_deliverables.support import voice_inputs

    def stores(kind: str) -> dict[str, Any]:
        return {
            "examples": _workspace_examples(seat) if kind == RESPONSE else [],
            "roster": (seat.roster / "attorneys.json").read_bytes(),
            "wording": (seat.spec / wording_rules_store.WORDING_REL).read_bytes(),
            "read": lambda rel: (seat.spec / rel).read_bytes() if (seat.spec / rel).is_file() else None,
        }

    rows = {(r["kind"], r["attorney"]): r for r in voice_inputs.proof(stores, (RESPONSE, "memo"))}
    assert rows[(RESPONSE, ANN)]["own"] == {
        "finals": 1,
        "final_ids": ["ann-srog"],
        "rules": 1,
        "rule_ids": ["a1a1a1a1"],
        "preferences": 1,
    }
    assert rows[(RESPONSE, CY)]["code"] == voice.BASELINE_ONLY and rows[(RESPONSE, CY)]["firm"]["final_ids"] == [
        "firm-srog"
    ]
    assert rows[(RESPONSE, None)]["code"] == voice.NO_ATTORNEY
    assert rows[("memo", ANN)]["code"] == voice.NO_FINALS
    said = json.dumps(list(rows.values()))
    assert "Latin" not in said and "LIBRARY EXAMPLE" not in said and "words" not in said  # no text


def test_the_workspaces_seat_op_lays_out_the_voice_from_the_seats_stores(seat, monkeypatch) -> None:
    """RealSeat's ``voice`` op, its script run here on the fixture's spec store: only the ssh hop is replaced."""
    import subprocess

    from operator_connector_sdk.library import roster as roster_mod
    from document_deliverables.support import seat_calls, voice_inputs

    real = seat_calls.RealSeat("hermes-example", OPERATOR.parent, log=lambda _line: None)

    def root(argv: list[str], stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
        assert argv[:4] == ["python3", "-I", "-c", voice_inputs.VOICE_SCRIPT] and argv[5] == RESPONSE
        here = [sys.executable, "-I", "-c", argv[3], str(seat.spec), argv[5]]
        return subprocess.run(here, capture_output=True, check=True)  # noqa: S603 - this interpreter, a fixed script

    def read_file(path: str) -> bytes | None:
        local = {seat_calls.SPECS: seat.spec, roster_mod.DEFAULT_DIR: seat.roster}
        for prefix, there in local.items():
            if path.startswith(prefix + "/"):
                p = there / path[len(prefix) + 1 :]
                return p.read_bytes() if p.is_file() else None
        return None

    monkeypatch.setattr(real, "_root", root)
    monkeypatch.setattr(real, "_read_file", read_file)
    examples = seat.tmp / "inputs" / "examples"
    examples.mkdir(parents=True)
    got = real("voice", {"kind": RESPONSE, "whose": {"key": "ann field", "name": ANN}, "dest": str(examples)})
    assert got == {"ok": True, "finals": 2, "codes": [voice.OWN]}
    assert sorted(p.name for p in (examples / voice_inputs.FOLDER).iterdir()) == [
        "special interrogatories - ann field - 1.docx",
        "special interrogatories - firm - 1.docx",
    ]
    told = (examples / voice_inputs.TEXT).read_text()
    assert "This document is Ann Field's" in told and "> Never use Latin phrases." in told
    assert "examples/voice/special interrogatories - firm - 1.docx" in told
    assert [p.name for p in examples.iterdir() if p.suffix == ".docx"] == []  # the format checks' folder is untouched
