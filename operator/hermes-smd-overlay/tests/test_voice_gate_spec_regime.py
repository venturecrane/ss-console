"""Behavioral tests for the voice gate's spec regime (ss#2086 step 1).

The repointed gate resolves its binding per (seat × output class): a class
declared ``voice_spec: expected`` is governed by the authored-spec binding
(installed + hash-matches-root-manifest); every other
class is undeclared and downgrades (the sample-transform fallback's fail-closed
replacement, ss ADR 0083 decision 6). ``test_voice_live_gate.py`` covers the
undeclared regime; everything here is the spec regime and the seam between.

Matrix:
  - declared class, spec installed+verified, read or not         → passes
  - declared class, spec installed but bytes tampered            → draft(spec_hash_mismatch)
  - declared class, no voice spec installed at all               → draft(no_spec)
  - declared class, spec manifest explodes                       → draft(gate_error)
  - UNDECLARED class on a DECLARING seat                         → draft(no_voice_spec_declared)
  - output_classes unreadable                                    → draft(no_voice_spec_declared)
  - audit: spec-regime rows ride the unchanged VOICE_GATE_TRIGGERED shape
"""

from __future__ import annotations

import hashlib
import json

import pytest

from shared import customer_config
from tests.conftest import load_plugin

SESSION = "sess-spec"


def _load_trust(submodule: str = ""):
    plugin = load_plugin("hermes-smd-trust")
    if not submodule:
        return plugin
    if submodule == "voice_gate":
        return plugin.enforce.voice_gate
    return getattr(plugin, submodule)


@pytest.fixture
def voice_gate(monkeypatch):
    vg = _load_trust("voice_gate")
    monkeypatch.setattr(vg, "_AUDIT_WIRED", False)
    monkeypatch.setattr(vg, "_AUDIT_CLIENT", None)
    monkeypatch.setattr(vg, "_AUDIT_CUSTOMER_SLUG", None)
    return vg


def _capture_audit(monkeypatch, vg) -> list[dict]:
    calls: list[dict] = []

    def _rec(**kwargs):
        calls.append(kwargs)

    monkeypatch.setattr(vg, "_emit_voice_gate_audit", _rec)
    return calls


def _set_config(monkeypatch, *, output_classes=None):
    """Install a fake seat config behind ``CustomerConfig.from_volume``."""

    class _Cfg:
        # enforce._resolve_vertical reads this on the same path; empty ⇒ no
        # vertical floors, keeping the authored exposure in charge of the test.
        vertical = ""

    cfg = _Cfg()
    cfg.output_classes = output_classes if output_classes is not None else {}
    monkeypatch.setattr(customer_config.CustomerConfig, "from_volume", classmethod(lambda cls: cfg))
    return cfg


@pytest.fixture
def spec_tree(tmp_path, monkeypatch):
    """An installed, root-manifested voice spec for ``outbound_client``."""
    from core.knowledge_base import spec_manifest

    body = "Lead with the answer. One idea per sentence.\n"
    rel = "classes/outbound_client/voice.md"
    path = tmp_path / rel
    path.parent.mkdir(parents=True)
    path.write_text(body)
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "customer": "ashton-price",
                "source_digest": "deadbeef",
                "specs": {
                    rel: {
                        "class": "outbound_client",
                        "property": "voice",
                        "sha256": hashlib.sha256(body.encode()).hexdigest(),
                        "bytes": len(body),
                    }
                },
            }
        )
    )
    monkeypatch.setenv(spec_manifest.SPEC_DIR_ENV, str(tmp_path))
    return tmp_path


#: A seat that authors voice AND declares the client class — the overlap case
#: where the spec regime must govern the declared class.
_DECLARING = {"outbound_client": {"voice_spec": "expected"}}


def _gate(vg, *, action_class_value="external_send_client", session_id=SESSION):
    return vg.check_voice_gate(
        tool_name="agentmail:send_message",
        action_class_value=action_class_value,
        session_id=session_id,
    )


# ===========================================================================
# The spec regime — pass and each fail reason
# ===========================================================================


def test_declared_class_with_an_intact_unread_spec_passes(voice_gate, monkeypatch, spec_tree):
    """Declared + installed + verified ⇒ the autonomous send proceeds; nothing
    asks whether this turn opened the page (Captain)."""
    _set_config(monkeypatch, output_classes=_DECLARING)
    calls = _capture_audit(monkeypatch, voice_gate)
    assert _gate(voice_gate) is None
    assert calls == []


def test_declared_class_tampered_spec_downgrades_hash_mismatch(voice_gate, monkeypatch, spec_tree):
    """Bytes on disk no longer hash to what root recorded ⇒ draft(spec_hash_mismatch)."""
    _set_config(monkeypatch, output_classes=_DECLARING)
    calls = _capture_audit(monkeypatch, voice_gate)
    (spec_tree / "classes/outbound_client/voice.md").write_text("attacker rewrote this\n")
    result = _gate(voice_gate)
    assert isinstance(result, dict)
    assert result["action"] == "block"
    assert len(calls) == 1
    assert calls[0]["reason"] == "spec_hash_mismatch"


def test_declared_class_with_no_installed_spec_downgrades_no_spec(
    voice_gate, monkeypatch, tmp_path
):
    """Declared ``expected`` and the manifest names no voice spec ⇒
    draft(no_spec). An outbound class refuses on a broken control either way,
    but the REASON has to be right: it is what tells an operator whether the
    firm has authoring left to do.

    The spec dir is a real, readable, empty tree — not an unset env var. Those
    were the same thing to this gate until ss-console #2234; now an unset
    ``SMD_SPEC_DIR`` reports ``spec_unprovable``, because a process that cannot
    look has not established that anything is absent.
    """
    from core.knowledge_base import spec_manifest

    (tmp_path / "manifest.json").write_text(
        json.dumps({"schema_version": 1, "customer": "t", "specs": {}})
    )
    monkeypatch.setenv(spec_manifest.SPEC_DIR_ENV, str(tmp_path))
    _set_config(monkeypatch, output_classes=_DECLARING)
    calls = _capture_audit(monkeypatch, voice_gate)
    result = _gate(voice_gate)
    assert isinstance(result, dict)
    assert result["action"] == "block"
    assert len(calls) == 1
    assert calls[0]["reason"] == "no_spec"


def test_an_unresolvable_spec_dir_downgrades_spec_unprovable_not_no_spec(voice_gate, monkeypatch):
    """The distinction #2234 introduced, pinned from the outbound side.

    Reporting ``no_spec`` here would blame the firm for our own blindness — and
    the two want opposite responses: one is authoring work, the other is an
    env-propagation bug on the seat.
    """
    from core.knowledge_base import spec_manifest

    monkeypatch.delenv(spec_manifest.SPEC_DIR_ENV, raising=False)
    _set_config(monkeypatch, output_classes=_DECLARING)
    calls = _capture_audit(monkeypatch, voice_gate)
    result = _gate(voice_gate)
    assert isinstance(result, dict)
    assert result["action"] == "block"
    assert calls[0]["reason"] == "spec_unprovable"


def test_declared_class_manifest_error_downgrades_gate_error(voice_gate, monkeypatch, spec_tree):
    """A bound spec-regime evaluation fault fails closed (ADR 0028 §4)."""
    _set_config(monkeypatch, output_classes=_DECLARING)
    calls = _capture_audit(monkeypatch, voice_gate)

    def _boom():
        raise RuntimeError("manifest exploded")

    monkeypatch.setattr(voice_gate.spec_manifest, "manifest_state", _boom)
    result = _gate(voice_gate)
    assert isinstance(result, dict)
    assert result["action"] == "block"
    assert len(calls) == 1
    assert calls[0]["reason"] == "gate_error"


# ===========================================================================
# Where the spec regime does not govern, the class is undeclared and downgrades
# (the sample-transform fallback's fail-closed replacement, ADR 0083 decision 6)
# ===========================================================================


def test_undeclared_class_on_declaring_seat_downgrades(voice_gate, monkeypatch):
    """A seat declaring ONLY work_product: its outbound_client sends are undeclared
    and downgrade."""
    _set_config(
        monkeypatch,
        output_classes={"work_product": {"voice_spec": "expected"}},
    )
    calls = _capture_audit(monkeypatch, voice_gate)
    result = _gate(voice_gate)
    assert isinstance(result, dict)
    assert result["action"] == "block"
    assert len(calls) == 1
    assert calls[0]["reason"] == "no_voice_spec_declared"


def test_voice_spec_none_downgrades(voice_gate, monkeypatch):
    """``voice_spec: none`` is an authored choice, not a spec declaration: the
    class is undeclared and its autonomous outside send downgrades."""
    _set_config(
        monkeypatch,
        output_classes={"outbound_client": {"voice_spec": "none"}},
    )
    calls = _capture_audit(monkeypatch, voice_gate)
    result = _gate(voice_gate)
    assert isinstance(result, dict)
    assert result["action"] == "block"
    assert calls[0]["reason"] == "no_voice_spec_declared"


def test_unresolvable_action_class_downgrades(voice_gate, monkeypatch):
    """No resolvable output class (empty action_class_value) reads as undeclared."""
    _set_config(monkeypatch, output_classes=_DECLARING)
    calls = _capture_audit(monkeypatch, voice_gate)
    result = _gate(voice_gate, action_class_value="")
    assert isinstance(result, dict)
    assert result["action"] == "block"
    assert calls[0]["reason"] == "no_voice_spec_declared"


def test_malformed_output_classes_reads_as_undeclared(voice_gate, monkeypatch):
    """``output_classes`` unreadable reads as undeclared and downgrades: never a
    silently unbound gate, and never a spec binding the config could not confirm."""

    class _Cfg:
        @property
        def output_classes(self):
            raise ValueError("customer.yaml: output_classes must be a mapping; got str")

    monkeypatch.setattr(
        customer_config.CustomerConfig, "from_volume", classmethod(lambda cls: _Cfg())
    )
    calls = _capture_audit(monkeypatch, voice_gate)
    result = _gate(voice_gate)
    assert isinstance(result, dict)
    assert result["action"] == "block"
    assert calls[0]["reason"] == "no_voice_spec_declared"


def test_wholly_unreadable_config_downgrades(voice_gate, monkeypatch):
    """A config that cannot be read at all reads as undeclared: the send downgrades.
    Before the removal the gate stayed silent here; that was the one weaker state."""

    def _boom(cls):
        raise customer_config.CustomerConfigMissingError("no volume")

    monkeypatch.setattr(customer_config.CustomerConfig, "from_volume", classmethod(_boom))
    calls = _capture_audit(monkeypatch, voice_gate)
    result = _gate(voice_gate)
    assert isinstance(result, dict) and result["action"] == "block"
    assert calls[0]["reason"] == "no_voice_spec_declared"


# ===========================================================================
# Audit shape — unchanged action_type, unchanged row, new reasons ride along
# ===========================================================================


def test_spec_regime_audit_row_shape_is_unchanged(voice_gate, monkeypatch, tmp_path):
    """A spec-regime downgrade emits through the SAME emitter: action_type
    VOICE_GATE_TRIGGERED and the same metadata keys the undeclared regime emits — the
    new reason strings ride the existing ``reason`` field."""
    from core.knowledge_base import spec_manifest

    # A real, readable, empty spec tree so the reason under test is `no_spec`.
    # Leaving SMD_SPEC_DIR to the ambient environment made this assert on
    # whatever the machine happened to have; since #2234 an unset var reports
    # `spec_unprovable`, which is a different claim about a different fault.
    (tmp_path / "manifest.json").write_text(
        json.dumps({"schema_version": 1, "customer": "t", "specs": {}})
    )
    monkeypatch.setenv(spec_manifest.SPEC_DIR_ENV, str(tmp_path))
    _set_config(monkeypatch, output_classes=_DECLARING)

    executed: list[tuple] = []

    class _Client:
        def execute(self, sql, *params):
            executed.append((sql, params))

    monkeypatch.setattr(voice_gate, "_AUDIT_WIRED", True)
    monkeypatch.setattr(voice_gate, "_AUDIT_CLIENT", _Client())
    monkeypatch.setattr(voice_gate, "_AUDIT_CUSTOMER_SLUG", "ashton-price")

    result = voice_gate.check_voice_gate(
        tool_name="agentmail:send_message",
        action_class_value="external_send_client",
        session_id=SESSION,
        tool_call_id="tc-1",
    )
    assert isinstance(result, dict)
    assert len(executed) == 1
    _sql, params = executed[0]
    from core.recorder.table import COLUMNS

    row = dict(zip(COLUMNS, params, strict=True))
    assert row["action_type"] == "VOICE_GATE_TRIGGERED"
    metadata = json.loads(row["metadata"])
    assert set(metadata) == {
        "voice_gate",
        "customer",
        "tool",
        "reason",
        "session_id",
        "tool_call_id",
    }
    assert metadata["reason"] == "no_spec"


# ===========================================================================
# Integration through enforce.evaluate_tool_call
# ===========================================================================


def _set_exposure(monkeypatch, enforce, mapping, *, persona="marcus"):
    monkeypatch.setattr(enforce, "_resolve_persona_exposure", lambda slug="": dict(mapping))
    monkeypatch.setenv("HERMES_ACTIVE_PROFILE", persona)


def test_enforce_passes_the_resolved_class_and_the_send_goes_out(monkeypatch, spec_tree):
    """End-to-end: an autonomous CLIENT send on a seat declaring outbound_client
    passes on the installed spec, unread."""
    enforce = _load_trust("enforce")
    _set_exposure(
        monkeypatch,
        enforce,
        {enforce.ActionClass.EXTERNAL_SEND_CLIENT: enforce.Ceiling.AUTONOMOUS},
    )
    monkeypatch.setattr(
        enforce, "_reclassify_send", lambda *a, **k: enforce.ActionClass.EXTERNAL_SEND_CLIENT
    )
    _set_config(monkeypatch, output_classes=_DECLARING)
    _capture_audit(monkeypatch, enforce.voice_gate)
    args = {"subject": "Saw your note", "text": "Got it, that works on my end. Talk soon."}
    assert (
        enforce.evaluate_tool_call("agentmail:send_message", args, "smd", session_id="sess-x")
        is None
    )


def test_enforce_undeclared_outside_send_downgrades(monkeypatch):
    """An autonomous OUTSIDE send on a seat declaring only work_product downgrades
    through the enforce seam."""
    enforce = _load_trust("enforce")
    _set_exposure(
        monkeypatch, enforce, {enforce.ActionClass.EXTERNAL_SEND: enforce.Ceiling.AUTONOMOUS}
    )
    _set_config(
        monkeypatch,
        output_classes={"work_product": {"voice_spec": "expected"}},
    )
    calls = _capture_audit(monkeypatch, enforce.voice_gate)
    args = {"subject": "Saw your note", "text": "Got it, that works on my end. Talk soon."}
    result = enforce.evaluate_tool_call("agentmail:send_message", args, "smd", session_id="sess-x")
    assert isinstance(result, dict)
    assert result["action"] == "block"
    assert calls[0]["reason"] == "no_voice_spec_declared"
