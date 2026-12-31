"""The seat scripts that lay out a firm's library read only the contracts they know (document_deliverables/plumbing/scripts.py
``LEDGER_HEAD``).

Each script runs here as it runs on the seat (``python3 -I -c``), on an invented ledger. An entry whose
contract no script knows (an invented "court_form", whose file is not even a Word file on disk) is skipped:
never laid out as a Word base or an example, and the script does not fail. Before 2026-12-13 the library
script laid out every entry that was not an example as a base.
"""

from __future__ import annotations

import ast
import base64
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import seat_scripts, voice_inputs

KIND = "discovery_set"
#: The ledger module by its path: stdlib only, while its package's __init__ needs pydantic, which this
#: suite's bare venv does not install.
LEDGER = Path(__file__).resolve().parents[3] / "connectors/_sdk/operator_connector_sdk/library/ledger.py"


def _ledger() -> object:
    spec = importlib.util.spec_from_file_location("_ledger_contracts_probe", LEDGER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve the module by name
    spec.loader.exec_module(module)
    return module


def _named() -> dict[str, Any]:
    """The contracts the library script names, as it is sent."""
    said = {a.targets[0].id: a.value for a in ast.parse(seat_scripts.LIBRARY_SCRIPT).body if isinstance(a, ast.Assign)}  # type: ignore[attr-defined]
    return {n: ast.literal_eval(said[n]) for n in ("BASES", "EXAMPLE", "COURT_FORM")}


def _store(tmp: Path, entries: list[dict[str, str]]) -> Path:
    lib = tmp / "library"
    (lib / "files").mkdir(parents=True)
    for e in entries:
        if e.get("contract") in (*_named()["BASES"], _named()["EXAMPLE"]):
            (lib / "files" / f"{e['sha256']}.docx").write_bytes(f"word {e['sha256']}".encode())
    (lib / "accepted.json").write_text(json.dumps({"entries": entries}), encoding="utf-8")
    return tmp


def _run(script: str, store: Path) -> dict[str, list[dict[str, object]]]:
    out = subprocess.run(  # noqa: S603 - this interpreter, the script under test and made-up files
        [sys.executable, "-I", "-c", script, str(store), KIND], capture_output=True, text=True, check=True
    ).stdout
    return json.loads(out.split("@@SEAT@@", 1)[1])


ENTRIES = [
    {"kind": KIND, "contract": "styles", "sha256": "a1"},
    {"kind": KIND, "contract": "marked", "sha256": "a2"},
    {"kind": KIND, "contract": "example", "sha256": "e1", "set_type": "special_interrogatories"},
    {"kind": KIND, "contract": "court_form", "sha256": "c1"},  # invented: no script knows it
    {"kind": KIND, "sha256": "n1"},  # no contract at all
    {"kind": "demand", "contract": "styles", "sha256": "d1"},  # another kind's
]


def _words(rows: list[dict[str, object]]) -> list[str]:
    return [base64.b64decode(str(r["data"])).decode() for r in rows]


def test_the_library_script_lays_out_only_known_bases_and_examples(tmp_path: Path) -> None:
    got = _run(seat_scripts.LIBRARY_SCRIPT, _store(tmp_path, ENTRIES))
    assert _words(got["base"]) == ["word a1", "word a2"]
    assert _words(got["examples"]) == ["word e1"]
    assert got["kinds"] == sorted([KIND, "demand"])  # every name it holds one under, whatever was asked for


def test_the_voice_script_reads_only_known_examples(tmp_path: Path) -> None:
    got = _run(voice_inputs.VOICE_SCRIPT, _store(tmp_path, ENTRIES))
    assert _words(got["examples"]) == ["word e1"]


@pytest.mark.parametrize("script", [seat_scripts.LIBRARY_SCRIPT, voice_inputs.VOICE_SCRIPT])
def test_a_library_holding_only_an_unknown_contract_or_no_ledger_lays_out_nothing(script: str, tmp_path: Path) -> None:
    got = _run(script, _store(tmp_path / "a", [{"kind": KIND, "contract": "court_form", "sha256": "c1"}]))
    assert all(v == [] for k, v in got.items() if k != "ok")
    (tmp_path / "b").mkdir()
    assert all(v == [] for k, v in _run(script, tmp_path / "b").items() if k != "ok")


def test_the_known_contracts_are_the_ledgers_own() -> None:
    """One home: the scripts know exactly the contracts the ledger writes (a new contract must be placed)."""
    ledger = _ledger()
    said = _named()
    assert {*said["BASES"], said["EXAMPLE"], said["COURT_FORM"]} == set(ledger.CONTRACTS)  # type: ignore[attr-defined]
    assert said["EXAMPLE"] == ledger.EXAMPLE  # type: ignore[attr-defined]
    assert said["COURT_FORM"] == ledger.COURT_FORM  # type: ignore[attr-defined]


def test_the_library_script_lists_court_forms_apart_and_skips_one_whose_copy_is_not_laid_down(tmp_path: Path) -> None:
    """A court form is listed for the discovery set's form interrogatories only (form_sets.py), with its
    description, never as a base or an example; one whose copy the seat has not laid down is left out."""
    desc = {"form": "DISC-001", "revision": "2024-01-01", "case_class": "other", "answering_kind": None,
            "source_file_id": "m-1"}  # fmt: skip
    entries = [*ENTRIES, {"kind": KIND, "contract": "court_form", "sha256": "c2", "attorney": "lee park",
                          "court_form": desc}]  # fmt: skip
    store = _store(tmp_path, entries)
    (store / "library" / "files" / "c2.docx").write_bytes(b"%PDF-1.7 a served form")
    got = _run(seat_scripts.LIBRARY_SCRIPT, store)
    assert _words(got["base"]) == ["word a1", "word a2"] and _words(got["examples"]) == ["word e1"]
    assert [(base64.b64decode(str(f["data"])), f["court_form"], f["attorney"]) for f in got["forms"]] == [
        (b"%PDF-1.7 a served form", desc, "lee park")
    ]  # c1 names no copy on disk: left out, the script does not fail
