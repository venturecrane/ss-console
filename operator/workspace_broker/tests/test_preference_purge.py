"""preference_purge, SMD's removal of the rules the firm's staff stated and of what was learned; the roster's one reader;
and what the log shows of each. Every name, address and sentence here is invented."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from pathlib import Path

import pytest
from operator_connector_sdk.library import roster as attorney_roster

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_reply_binding as rb
import test_rule_record_by_smd as smd
import test_rule_retire_by_smd as rr
from test_rule_retire_by_smd import seat  # noqa: F401 - the real intake and applier, a fixture
from core.knowledge_base import preference_marker, preference_purge, rule_reach_said, rule_store_read
from workspace_broker import handed
from core.knowledge_base.rule_record_words import RecordRefused

ATTORNEY = rb.ADMIN
NAME = "Avery  Quill"
OTHER = "Morgan Vale"
PARALEGAL = "assist@firm.example"
KIND = "discovery_response"
SAYS = "Put the verification on its own page in every response we serve."
SAYS_TOO = "Number the general objections and refer to them by number afterwards."


def _html(*lines: str) -> str:
    return "<html><body>" + "".join(f"<p>{line}</p>" for line in lines) + "</body></html>"


@pytest.fixture(autouse=True)
def seat_files(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(handed, "switched_on", lambda: frozenset({"could_not_reply", "change_to_filed"}))
    roster = tmp_path / "attorneys"
    roster.mkdir()
    (roster / attorney_roster.FILE_NAME).write_text(
        json.dumps(
            {
                "schema_version": 1,
                "attorneys": [
                    {"name": "Avery Quill", "emails": [ATTORNEY]},
                    {"name": OTHER, "emails": ["other@firm.example"]},
                ],
                "staff_signers": [{"name": "Robin Ledger", "signs": {"letters": {"name": "Robin Ledger"}}}],
            }
        )
    )
    monkeypatch.setenv(attorney_roster.DIR_ENV, str(roster))
    specs = tmp_path / "specs"
    monkeypatch.setattr(rule_store_read, "spec_dir", lambda: specs)


def _seat(tmp_path: Path):
    said = {"contentType": "html", "content": _html("Hi,", SAYS, SAYS_TOO, "Thanks")}
    broker = rb._broker(tmp_path, rb.FakeMailbox(subject="RE: Responses", body=said, uniqueBody=said))
    smd._spool(broker, tmp_path)
    return broker


def _ask(broker, **over) -> dict:
    """The attorney's sentence, stated for their own documents of the kind."""
    ask = {"action": "rule_record_stated", "sender": ATTORNEY, "message_id": rb.GRAPH_ID, "rule": SAYS, "proof": [SAYS]}
    return smd._agent(
        broker, **{**ask, "about": "wording", "kinds": [KIND], "whose": "sender", "read": "right", **over}
    )


def _store(tmp_path: Path, rules: list[dict], ids: int = 0) -> None:
    """A vouched installed store: ``rules`` in wording.json, and ``ids`` rules in the voice property's spec."""
    specs = tmp_path / "specs"
    (specs / "classes" / "work_product").mkdir(parents=True, exist_ok=True)
    wording = json.dumps({"rules": rules}).encode()
    spec = "".join(f"- [rule {i:08x}] (x)\n" for i in range(ids)).encode()
    (specs / rule_store_read.WORDING_REL).write_bytes(wording)
    (specs / "voice.md").write_bytes(spec)
    manifest = {
        "wordings": {rule_store_read.WORDING_REL: {"sha256": hashlib.sha256(wording).hexdigest()}},
        "specs": {
            "voice.md": {"class": "work_product", "property": "voice", "sha256": hashlib.sha256(spec).hexdigest()}
        },
    }
    (specs / "manifest.json").write_text(json.dumps(manifest))


def _kept(
    rule_id: str, attorney: str = "Avery Quill", kind: str = KIND, by: str = preference_marker.APPLIED_AS
) -> dict:
    return {
        "rule_id": rule_id,
        "text": "x",
        "doc_kinds": [kind],
        "attorney": attorney,
        "applied_by": by,
        "property": "voice",
    }


def test_the_roster_is_read_by_its_one_reader_by_email_and_staff_carry_none(tmp_path: Path) -> None:
    assert rule_reach_said.attorney_by_email(ATTORNEY.upper()) == "Avery Quill"
    assert rule_reach_said.attorney_by_email(PARALEGAL) is None
    path = attorney_roster.roster_dir() / attorney_roster.FILE_NAME
    path.write_text(
        json.dumps({"attorneys": [{"name": "A", "emails": [ATTORNEY]}, {"name": "B", "emails": [ATTORNEY]}]})
    )
    assert rule_reach_said.attorney_by_email(ATTORNEY) is None, "a roster that does not validate names nobody"
    assert rule_reach_said.attorney_by_email(ATTORNEY, tmp_path / "none") is None, "no roster installed"


# -- the removal ----------------------------------------------------------------------------------------------


def test_the_purge_removes_only_their_kept_rules_and_says_when_they_are_gone(tmp_path: Path) -> None:
    broker = _seat(tmp_path)
    out = _ask(broker)
    assert out["accepted"] is True, out
    smd._installed(broker, out)
    rid = out["proposal_id"]
    keep = [_kept(rid), _kept("0000000e", by="team@smd.services"), _kept("0000000d", kind="discovery_set")]
    _store(tmp_path, keep, ids=0)
    ask = {"action": "preference_purge", "attorney": NAME, "kind": KIND}
    dry = smd._root(broker, **ask)
    assert dry["dry_run"] is True and dry["ids"] == {"voice": [rid]}
    assert len(smd._runs(broker)) == 1, "a dry run spools nothing"
    live = smd._root(broker, **ask, confirm=True)
    withdraw = [r for r in smd._runs(broker) if r.get("withdraw")]
    assert [w["withdraw"]["ids"] for w in withdraw] == [[rid]] and withdraw[0]["scope"] == "firm_retire"
    probe = {"action": "preference_purge_probe", "attorney": NAME, "kind": KIND}
    assert smd._root(broker, **probe)["remaining"] == [rid]
    _store(tmp_path, keep[1:])
    after = smd._root(broker, **probe)
    assert after["remaining"] == [] and after["settled"] == live["run_ids"]
    assert broker.establishment.pending.get(rid) is None, "the sentence's row is gone with it"
    [row] = rb._rows(broker, preference_purge.ACTION_TYPE)
    assert row["ids"] == [rid] and SAYS not in json.dumps(row)


def test_end_to_end_the_real_intake_withdraws_only_the_stated_rule_and_refuses_any_other(seat) -> None:
    """The broker's purge, the root intake's withdraw and the real applier; the store read back."""
    broker, intake, _ = seat
    rr._install(intake, rr.SURVIVOR, attorney="Avery Quill", applied_by=preference_marker.APPLIED_AS)
    rr._install(intake, rr.OTHER, attorney="Avery Quill")  # one SMD recorded by hand: never withdrawn
    ask = {"action": "preference_purge", "attorney": NAME, "kind": KIND}
    live = smd._root(broker, **ask, confirm=True)
    assert live["ids"] == {"voice": [rr.SURVIVOR]}, live
    [run] = live["run_ids"]
    assert intake.process_run(broker.establishment.runs_dir / run)["status"] == "installed"
    assert rr._wording_ids() == [rr.OTHER] and rr._body_ids() == {rr.OTHER}
    probe = smd._root(broker, action="preference_purge_probe", attorney=NAME, kind=KIND)
    assert probe["remaining"] == [] and probe["settled"] == [run]
    assert len(rb._rows(broker, preference_purge.ACTION_TYPE)) == 1

    # A run naming a rule nobody stated in a revision is refused whole by root, whatever the broker said.
    rr._install(intake, rr.DUPLICATE, text="Close every letter with the attorney's direct line.")
    forged = preference_purge._spool(broker.establishment, "voice", [rr.OTHER], KIND)
    out = intake.process_run(broker.establishment.runs_dir / forged)
    assert out["status"] == "rejected" and "not stated in a revision" in out["reasons"][0], out
    assert rr._wording_ids() == [rr.OTHER, rr.DUPLICATE]


def _failed_one(tmp_path: Path):
    broker = _seat(tmp_path)
    out = _ask(broker)
    probe = smd._installed(broker, out, status="rejected")
    assert probe["installed_at"] is None and probe["install_failed"], probe
    return broker, out["proposal_id"]


def test_the_purge_removes_a_failed_install_and_the_probe_then_finds_nothing(tmp_path: Path) -> None:
    """FALSIFIER: a failed install was in no store the purge read, so the probe exited 1 for good."""
    broker, rid = _failed_one(tmp_path)
    _store(tmp_path, [])
    probe = {"action": "preference_purge_probe", "attorney": NAME, "kind": KIND}
    assert smd._root(broker, **probe)["remaining"] == [rid]
    ask = {"action": "preference_purge", "attorney": NAME, "kind": KIND}
    assert smd._root(broker, **ask)["failed"] == [rid]
    assert broker.establishment.pending.get(rid) is not None, "a dry run deletes nothing"
    live = smd._root(broker, **ask, confirm=True)
    assert live["failed"] == [rid] and live["run_ids"] == []
    assert broker.establishment.pending.get(rid) is None
    assert smd._root(broker, **probe)["remaining"] == []
    [row] = rb._rows(broker, preference_purge.ACTION_TYPE)
    assert row["ids"] == [rid] and SAYS not in json.dumps(row)
    assert _ask(broker)["accepted"] is True, "once purged, the sentence may be kept again"


def test_an_audit_log_that_cannot_be_read_shows_no_second_line_and_counts_nothing(tmp_path: Path) -> None:
    """FALSIFIER: an unread log read as "not marked", and the install's row showed a second line; read as marked,
    a firm-confirmed rule's own line was hidden (rev-4)."""
    gone = str(tmp_path / "no-such.db")
    assert preference_marker.mark_of(gone, run_id="r1") is None
    with pytest.raises(preference_marker.LogUnread):  # no row rather than a guessed one, either way
        preference_marker.result_row(gone, "r1", {"status": "installed"})
    real = tmp_path / "audit.db"
    sqlite3.connect(real).close()  # a file with no audit table: the query fails
    assert preference_marker.mark_of(str(real), run_id="r1") is None
    assert preference_marker.mark_of(None, run_id="r1") is False
    (tmp_path / "s").mkdir()
    broker, rid = _failed_one(tmp_path / "s")
    broker.audit_db_path = gone
    with pytest.raises(RecordRefused, match="audit log"):
        preference_purge.waiting(broker, "Avery Quill", KIND)


def test_a_result_read_while_the_log_is_unread_writes_no_row_and_is_read_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Neither a second line for a stated rule nor a hidden line for a confirmed one: the result waits."""
    other, _ = smd._seat(tmp_path)
    out = smd._record(other)
    result = other.establishment.results_dir / f"{out['run_id']}.json"
    result.write_text(json.dumps({"status": "installed", "phase": "install", "scope": "firm_adjust"}))
    real = preference_marker.mark_of
    monkeypatch.setattr(preference_marker, "mark_of", lambda *_a, **_k: None)
    with pytest.raises(OSError):
        other.establishment.status({"run_id": out["run_id"]})
    assert result.is_file() and smd._actors(other, "ESTABLISHMENT_RESULT") == []
    monkeypatch.setattr(preference_marker, "mark_of", real)
    other.establishment.status({"run_id": out["run_id"]})
    assert smd._actors(other, "ESTABLISHMENT_RESULT") == [("operator", "agent")], "the confirmed rule's line"
