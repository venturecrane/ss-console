"""A recorded rule's install run is watched until it says installed (``own_rule_verbs``)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import own_rule_verbs, smd_owed
from workspace_broker.tests.broker_kit import _broker, _call, _rule


def test_the_install_watch_survives_a_restart_and_reports_a_failed_install(tmp_path, monkeypatch):
    a = _rule(broker := _broker(tmp_path))
    _call(broker, action="establish_install_watch", proposal_id=a, run_id="run-0001")
    restarted = _broker(tmp_path)
    monkeypatch.setattr(own_rule_verbs, "INSTALL_CHECK_AFTER_S", 0)
    monkeypatch.setattr(
        type(restarted.establishment), "status", lambda self, req: {"ok": True, "result": {"status": "refused"}}
    )
    out = _call(restarted, action="establish_install_check")
    assert out["failed"] == [{"proposal_id": a, "run_id": "run-0001", "why": "its install ended refused"}]
    # Review 2026-11-19: only an ERROR log before; now it is owed work, listed
    # by the triage until closed (FALSIFIER: drop the record and nothing lists it).
    (owed,) = smd_owed.open_items(restarted.audit_db_path)["owed"]
    assert owed["kind"] == "rule_install_failed" and a in owed["detail"]
    assert _call(restarted, action="establish_install_check")["failed"] == []


def test_the_install_watch_reads_a_result_another_reader_collected_as_installed(tmp_path, monkeypatch):
    """A run's result is a one-shot read; when another reader collected it, the
    proposal carries ``installed_at`` and the watch must not page "its run can no
    longer be read". FALSIFIER: the watch reads only the run, and SMD is owed a
    failed install of a rule that is in force."""
    a = _rule(broker := _broker(tmp_path))
    pending = broker.establishment._require_pending()
    assert pending.consume(a, f"run-{a}")
    _call(broker, action="establish_install_watch", proposal_id=a, run_id=f"run-{a}")
    # Another reader saw it install (``status`` stamps the proposal), then the
    # result file was gone.
    assert pending.mark_installed(f"run-{a}") == a
    restarted = _broker(tmp_path)
    monkeypatch.setattr(own_rule_verbs, "INSTALL_CHECK_AFTER_S", 0)
    assert _call(restarted, action="establish_install_check")["failed"] == []
    assert smd_owed.open_items(restarted.audit_db_path)["owed"] == []
