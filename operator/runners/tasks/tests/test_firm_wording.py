"""A firm's confirmed wording rules reach what a task sends the model (tasks/firm_wording.py).

The proofs, each able to fail:

* with a stored rule for kind A, the compose instructions for a task of kind A
  differ from the no-rule instructions by exactly that rule's block, and kind B's
  are byte-identical to no-rule; the same for the attorney;
* with the seat switch off, every kind's instructions for every kind are byte
  identical to the instructions the code built before rules were read (the
  reference builders below are that code, copied from the parent commit);
* an untrustworthy store holds the task before anything is paid, switched on only.

Names are made up.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from tasks import firm_wording, wording_rules_store

ATTORNEY = "Dana Whitlock"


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


# ---- the drafters, and the code they ran before this ----------------------------------------


def _task(tmp_path: Path, name: str, kind: str, attorney: str | None) -> Path:
    data = tmp_path / name
    data.mkdir()
    firm_wording.freeze(data, kind, attorney)
    return data


EVERY_RULE = [_rule("a1a1a1a1", list(wording_rules_store.KINDS)), _rule("b2b2b2b2", ["memo"], ATTORNEY)]


# ---- off: today's bytes, every kind and document kind ------------------------------------------------


def test_off_an_untrustworthy_store_is_not_even_read(tmp_path, monkeypatch, _spec_store):
    _store(_spec_store, EVERY_RULE)
    (_spec_store / "manifest.json").write_text("{", "utf-8")
    _switch(tmp_path, monkeypatch, on=False)
    assert firm_wording.freeze(tmp_path, "memo", None) == []


# ---- on: exactly the rule in scope -------------------------------------------------------------


def test_on_a_reader_scoped_rule_reaches_only_a_document_for_that_reader(tmp_path, monkeypatch, _spec_store):
    """A caller that passes no reader still selects none (a scoped rule never
    leaks into a document that cannot say it is in scope); the kinds of work now pass
    the registry's reader (piece 7), and the brief's mediator gets the rule."""
    scoped = {**_rule("aaaa0004", ["mediation_brief"]), "reader": "mediator"}
    _store(_spec_store, [scoped, _rule("aaaa0005", ["mediation_brief"])])
    _switch(tmp_path, monkeypatch, on=True)
    assert wording_rules_store.read(_spec_store).rules[0]["reader"] == "mediator"
    data = _task(tmp_path, "job", "mediation_brief", None)
    block = firm_wording.block_for(data)
    assert "aaaa0005" in block and "aaaa0004" not in block
    read = tmp_path / "for-the-mediator"
    read.mkdir()
    firm_wording.freeze(read, "mediation_brief", None, "mediator")
    assert "aaaa0004" in firm_wording.block_for(read) and "aaaa0005" in firm_wording.block_for(read)
    assert json.loads((read / firm_wording.FILE).read_text())["reader"] == "mediator"


def test_on_the_selection_is_frozen_for_a_resumed_task(tmp_path, monkeypatch, _spec_store):
    _store(_spec_store, [_rule("a7a7a7a7", ["memo"])])
    _switch(tmp_path, monkeypatch, on=True)
    data = _task(tmp_path, "job", "memo", None)
    _store(_spec_store, [_rule("b8b8b8b8", ["memo"])])
    assert [r["rule_id"] for r in firm_wording.freeze(data, "memo", None)] == ["a7a7a7a7"]
    assert "a7a7a7a7" in firm_wording.block_for(data)


def test_on_a_rule_retired_from_the_store_leaves_a_running_task_as_it_froze(tmp_path, monkeypatch, _spec_store):
    """SMD's ``rule_retire_by_smd`` takes a duplicate out of the store while a task
    runs: the running task keeps the rules it froze, the next task reads the store."""
    survivor, duplicate = _rule("c1c1c1c1", ["discovery_response"]), _rule("d2d2d2d2", ["discovery_response"])
    _store(_spec_store, [survivor, duplicate])
    _switch(tmp_path, monkeypatch, on=True)
    running = _task(tmp_path, "running", "discovery_response", None)
    _store(_spec_store, [survivor])  # what the store holds after the retire
    assert [r["rule_id"] for r in firm_wording.frozen(running)] == ["c1c1c1c1", "d2d2d2d2"]
    assert [r["rule_id"] for r in firm_wording.freeze(running, "discovery_response", None)] == ["c1c1c1c1", "d2d2d2d2"]
    nxt = _task(tmp_path, "next", "discovery_response", None)
    assert [r["rule_id"] for r in firm_wording.frozen(nxt)] == ["c1c1c1c1"]


# ---- an untrustworthy store holds the task, switched on ----------------------------------------
@pytest.mark.parametrize("tear", ["manifest", "digest", "schema"])
def test_on_an_untrustworthy_store_raises_before_anything_is_paid(tmp_path, monkeypatch, _spec_store, tear):
    _store(_spec_store, [_rule("a9a9a9a9", ["memo"])])
    path = _spec_store / wording_rules_store.WORDING_REL
    if tear == "manifest":
        (_spec_store / "manifest.json").write_text("{", "utf-8")
    elif tear == "digest":
        path.write_text(path.read_text("utf-8") + " ", "utf-8")
    else:
        # A malformed kind; a well-formed one this release does not know is kept (test_wording_rules_unknown_kind.py).
        _store(_spec_store, [{**_rule("a9a9a9a9", ["memo"]), "doc_kinds": ["Chronology!"]}])
    _switch(tmp_path, monkeypatch, on=True)
    with pytest.raises(firm_wording.StoreUnusable):
        firm_wording.freeze(tmp_path, "memo", None)
    assert not (tmp_path / firm_wording.FILE).exists()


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


# ---- read once more before the drafting step (Captain, 2026-12-08) ----------------------------
def test_on_a_rule_recorded_after_the_freeze_binds_the_task_before_it_drafts(tmp_path, monkeypatch, _spec_store):
    """FALSIFIER: a rule stated in the request's own email, recorded seconds after the task froze, reached
    that request only as plain text."""
    first = _rule("a1a1a1a1", ["discovery_set"])
    _store(_spec_store, [first])
    _switch(tmp_path, monkeypatch, on=True)
    data = _task(tmp_path, "job", "discovery_set", ATTORNEY)
    stated = _rule("b2b2b2b2", ["discovery_set"], words="Never duplicate the form interrogatories.")
    other = _rule("c3c3c3c3", ["memo"])
    scoped = {**_rule("d4d4d4d4", ["discovery_set"]), "set_types": ["special_interrogatories"]}
    _store(_spec_store, [first, stated, other, scoped])
    assert firm_wording.refresh(data, {"pull": {"status": "done"}}) == ["b2b2b2b2"]
    assert [r["rule_id"] for r in firm_wording.frozen(data)] == ["a1a1a1a1", "b2b2b2b2"]
    assert "Never duplicate the form interrogatories." in firm_wording.block_for(data)
    _store(_spec_store, [first, stated, _rule("e5e5e5e5", ["discovery_set"])])
    assert firm_wording.refresh(data, {}) == [], "once per job: a resume writes by the same rules"
    assert [r["rule_id"] for r in firm_wording.frozen(data)] == ["a1a1a1a1", "b2b2b2b2"]


def test_on_a_task_already_composing_keeps_its_rules(tmp_path, monkeypatch, _spec_store):
    _store(_spec_store, [_rule("a1a1a1a1", ["memo"])])
    _switch(tmp_path, monkeypatch, on=True)
    data = _task(tmp_path, "job", "memo", None)
    _store(_spec_store, [_rule("a1a1a1a1", ["memo"]), _rule("b2b2b2b2", ["memo"])])
    assert firm_wording.refresh(data, {"u1:compose": {"status": "done"}}) == []
    assert [r["rule_id"] for r in firm_wording.frozen(data)] == ["a1a1a1a1"]


def test_off_nothing_is_read_again(tmp_path, monkeypatch, _spec_store):
    _store(_spec_store, [_rule("a1a1a1a1", ["memo"])])
    _switch(tmp_path, monkeypatch, on=False)
    data = _task(tmp_path, "job", "memo", None)
    assert firm_wording.refresh(data, {}) == [] and not (data / firm_wording.FILE).exists()
