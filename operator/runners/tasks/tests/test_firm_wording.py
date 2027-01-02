"""SMD is paged when the store of a firm's confirmed wording rules cannot be trusted, with the seat's switch on only."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from tasks import firm_wording, wording_rules_store


# ---- the seat --------------------------------------------------------------------------------
def _switch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, on: bool) -> None:
    path = tmp_path / "customer.yaml"
    path.write_text("logic_in_code:\n  wording_rules: enforce\n" if on else "customer_id: x\n", "utf-8")
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(path))


def _rule(rule_id: str, kinds: list[str], attorney: str | None = None, words: str = "") -> dict[str, Any]:
    return {
        "rule_id": rule_id,
        "text": words or f"Rule {rule_id} words.",
        "wording": [words or f"Rule {rule_id} words."],
        "doc_kinds": kinds,
        "attorney": attorney,
        "property": "voice",
        "at": "2026-12-01T00:00:00Z",
        "instructed_by": "admin@firm.example",
        "applied_by": "admin@firm.example",
    }


def _store(spec_dir: Path, rules: list[dict[str, Any]]) -> None:
    """An installed store as the root applier commits it: file, then manifest."""
    path = spec_dir / wording_rules_store.WORDING_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    blob = json.dumps({"schema_version": wording_rules_store.SCHEMA_VERSION, "rules": rules}).encode()
    path.write_bytes(blob)
    manifest = {
        wording_rules_store.MANIFEST_KEY: {
            wording_rules_store.WORDING_REL: {"sha256": hashlib.sha256(blob).hexdigest()}
        }
    }
    (spec_dir / "manifest.json").write_text(json.dumps(manifest), "utf-8")


def test_the_daemon_pages_an_untrustworthy_store_only_when_switched_on(tmp_path, monkeypatch, _spec_store):
    from tasks.proof import watch

    seen: list[tuple[str, str]] = []
    monkeypatch.setattr(watch, "alert", lambda d, task_id, code, detail="", **_k: seen.append((code, task_id)))
    _store(_spec_store, [_rule("aaaa0003", ["memo"])])
    (_spec_store / "manifest.json").write_text("{", "utf-8")
    _switch(tmp_path, monkeypatch, on=False)
    firm_wording.alert_unusable(object(), "J1")
    _switch(tmp_path, monkeypatch, on=True)
    firm_wording.alert_unusable(object(), "J2")
    assert seen == [("rule_store_unusable", "J2")]
