"""A signer's rule kept for a kind the drafting or demand job makes is frozen into that job (2026-12-23).

The kinds are taken from the firm's one list (``jobs.kinds_list``, generated from
``operator/contracts/document-kinds.yaml``), never typed: every kind the list says a drafting or demand job makes,
and whose rules ``rules_read_by`` says ``firm_wording.py`` reads. A store holding a rule of the matter's signer for
that kind and one for another kind is installed; ``firm_wording.freeze`` must select the first and never the second.
A reader that stops laying a kind's rules fails here. Every name and rule is invented.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from jobs import firm_wording, kinds_list, wording_rules_store

SIGNER = "Avery Quill"
READER = "runners/jobs/jobs/firm_wording.py"
JOB_KINDS = [
    k
    for k in kinds_list.KEYS
    if any(READER in kinds_list.RULES_READ_BY[p] for p in kinds_list.PRODUCED_BY[k])
    and {"drafting_job", "demand_job"} & set(kinds_list.PRODUCED_BY[k])
]


def _rule(rule_id: str, kind: str, words: str) -> dict[str, Any]:
    return {"rule_id": rule_id, "text": words, "wording": [words], "doc_kinds": [kind], "attorney": SIGNER}


def _install(spec_dir: Path, rules: list[dict[str, Any]]) -> None:
    path = spec_dir / wording_rules_store.WORDING_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    blob = json.dumps({"schema_version": wording_rules_store.SCHEMA_VERSION, "rules": rules}).encode()
    path.write_bytes(blob)
    entry = {wording_rules_store.WORDING_REL: {"sha256": hashlib.sha256(blob).hexdigest()}}
    (spec_dir / "manifest.json").write_text(json.dumps({wording_rules_store.MANIFEST_KEY: entry}), "utf-8")


@pytest.fixture
def _on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "customer.yaml"
    path.write_text("logic_in_code:\n  wording_rules: enforce\n", "utf-8")
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(path))


def test_the_job_kinds_come_from_the_list_and_are_not_empty() -> None:
    """FALSIFIER: an empty selection would make the test below pass by testing nothing."""
    assert JOB_KINDS
    assert firm_wording.DEMAND_KIND in JOB_KINDS


@pytest.mark.parametrize("kind", JOB_KINDS)
def test_a_signers_rule_for_the_kind_is_frozen_into_the_job_and_anothers_is_not(
    kind: str, _spec_store: Path, _on: None, tmp_path: Path
) -> None:
    other = next(k for k in kinds_list.KEYS if k != kind)
    mine, theirs = f"Number each {kind} paragraph twice.", f"Never shade the {other} caption."
    _install(_spec_store, [_rule("r1", kind, mine), _rule("r2", other, theirs)])
    data = tmp_path / "job"
    data.mkdir()
    rules = firm_wording.freeze(data, kind, SIGNER)
    assert [r["rule_id"] for r in rules] == ["r1"]
    block = firm_wording.block_for(data)
    assert mine in block and theirs not in block
