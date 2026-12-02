"""rule_retire_by_smd: SMD retires an installed rule stored twice (2026-12-02).

End to end on the real parts: two rules installed through the real root intake
and the real spec applier into a store on disk, the broker's verb checking that
store, the intake removing the duplicate, the applier re-rendering, and the
broker's probe reading it back. Every rule text and address is invented.
"""

from __future__ import annotations

import hashlib
import io
import json
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_reply_binding as rb
import test_rule_record_by_smd as rr

from workspace_broker import rule_retire, rule_store_read
from workspace_broker.rule_retire_verbs import RULE_RETIRED_BY_SMD_ACTION_TYPE

SMD = "captain@smd.example"
REASON = "It only points back at the rule it repeats."
SURVIVOR, DUPLICATE, OTHER = "a1a1a1a1", "b2b2b2b2", "c3c3c3c3"
WORDS = {
    SURVIVOR: "Answer each request in one plain paragraph.",
    DUPLICATE: "This applies to every response we serve.",
    OTHER: "Use the client's full name the first time.",
}
RESPONSES = ["discovery_response"]


class _Vault:
    """The vault the intake writes, with the seat's applier installing each put."""

    def __init__(self, spec_dir: Path) -> None:
        self.objects: dict[str, bytes] = {}
        self.spec_dir = spec_dir

    def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        if Key not in self.objects:
            err = Exception(Key)
            err.response = {"Error": {"Code": "NoSuchKey"}}  # type: ignore[attr-defined]
            raise err
        return {"Body": io.BytesIO(self.objects[Key])}

    def put_object(self, *, Bucket: str, Key: str, Body: bytes, **_kw: Any) -> None:
        from spec_applier.applier import apply, spec_object_key

        self.objects[Key] = bytes(Body)
        if Key == spec_object_key("firm"):
            apply(s3_client=self, bucket=Bucket, slug="firm", spec_dir=self.spec_dir)


class _Config:
    output_classes = ["work_product"]


@pytest.fixture()
def seat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from establish_intake import gates
    from establish_intake.intake import EstablishIntake

    specs = tmp_path / "specs"
    monkeypatch.setattr(rule_store_read, "spec_dir", lambda: specs)
    monkeypatch.setattr(gates, "missing_compilers", lambda *a, **k: [])
    broker, _ = rr._seat(tmp_path)
    vault = _Vault(specs)
    intake = EstablishIntake(
        spool_dir=broker.establishment.root,
        s3_client=vault,
        bucket="b",
        slug="firm",
        spec_dir=specs,
        broker_uid=None,
        broker_gid=None,
        sleep_fn=lambda _s: None,
        converge_timeout=0.0,
        customer_config_fn=_Config,
    )
    return broker, intake, vault


def _install(intake, rule_id: str, *, doc_kinds=RESPONSES, prop: str = "voice", **reach: Any) -> None:
    """One rule installed the way every rule installs: the intake, then the applier."""
    text = WORDS[rule_id]
    adjustment = {
        "id": rule_id,
        "text": text,
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
        "instructed_by": rb.ADMIN,
        "applied_by": SMD,
        "at": "2026-12-01T17:00:00Z",
        "doc_kinds": list(doc_kinds),
        **reach,
    }
    sub = {"phase": "install", "scope": "firm_adjust", "output_class": "work_product", "property": prop}
    out = intake._install_firm_adjust(f"seed{rule_id}", {**sub, "adjustment": adjustment})
    assert out["status"] == "installed", out


def _retire(broker, **over) -> dict:
    req = {
        "action": "rule_retire_by_smd",
        "proposal_id": DUPLICATE,
        "duplicate_of": SURVIVOR,
        "retired_by": SMD,
        "reason": REASON,
        **over,
    }
    return rr._root(broker, **req)


def _wording_ids() -> list[str]:
    rules, why = rule_store_read.wording_rules(rule_store_read.spec_dir())
    assert rules is not None, why
    return [r["rule_id"] for r in rules]


def _body_ids() -> frozenset[str]:
    return rule_store_read.read_store().props["work_product.voice"] or frozenset()


def _nothing_spooled(broker) -> None:
    assert list(broker.establishment.runs_dir.iterdir()) == []
    assert rb._rows(broker, RULE_RETIRED_BY_SMD_ACTION_TYPE) == []


# -- the path that works ---------------------------------------------------------


def test_a_duplicate_is_retired_from_both_stores_and_the_survivor_stays(seat) -> None:
    broker, intake, _ = seat
    for rule_id in (SURVIVOR, DUPLICATE, OTHER):
        _install(intake, rule_id)
    survivor_before = [
        r for r in rule_store_read.wording_rules(rule_store_read.spec_dir())[0] if r["rule_id"] == SURVIVOR
    ]

    dry = _retire(broker)
    assert dry["accepted"] is True and dry["dry_run"] is True, dry
    _nothing_spooled(broker)

    out = _retire(broker, confirm=True)
    assert out["accepted"] is True and out["dry_run"] is False, out
    row = rb._rows(broker, RULE_RETIRED_BY_SMD_ACTION_TYPE)[0]
    assert row == {
        "proposal_id": DUPLICATE,
        "duplicate_of": SURVIVOR,
        "output_class": "work_product",
        "property": "voice",
        "run_id": out["run_id"],
        "retired_by": SMD,
        "reason": REASON,
    }
    probe = rr._root(broker, action="rule_retire_probe", proposal_id=DUPLICATE, duplicate_of=SURVIVOR)
    assert probe["retired"] is False, probe  # spooled is not retired

    result = intake.process_run(broker.establishment.runs_dir / out["run_id"])
    assert result["status"] == "installed", result
    assert _wording_ids() == [SURVIVOR, OTHER]
    assert _body_ids() == {SURVIVOR, OTHER}
    survivor_after = [
        r for r in rule_store_read.wording_rules(rule_store_read.spec_dir())[0] if r["rule_id"] == SURVIVOR
    ]
    assert survivor_after == survivor_before

    probe = rr._root(broker, action="rule_retire_probe", proposal_id=DUPLICATE, duplicate_of=SURVIVOR)
    assert probe["retired"] is True and probe["in_store"] == rule_store_read.ABSENT, probe
    # Gone means gone: asked again, the broker no longer knows it.
    again = _retire(broker)
    assert again["accepted"] is False and "not an installed rule" in again["reason"], again


def test_a_recorded_duplicate_is_stamped_so_no_duplicate_check_finds_it(seat) -> None:
    broker, intake, _ = seat
    _install(intake, SURVIVOR)
    recorded = rr._record(broker)
    assert intake.process_run(broker.establishment.runs_dir / recorded["run_id"])["status"] == "installed"
    out = _retire(broker, proposal_id=recorded["proposal_id"], confirm=True)
    assert out["accepted"] is True, out
    intake.process_run(broker.establishment.runs_dir / out["run_id"])
    probe = rr._root(broker, action="rule_retire_probe", proposal_id=recorded["proposal_id"], duplicate_of=SURVIVOR)
    assert probe["retired"] is True and probe["row_stamped"] is True, probe
    assert broker.establishment.pending.get(recorded["proposal_id"])["replaced_by"] == SURVIVOR
    pending = broker.establishment.pending
    assert pending.find_committed_duplicate(instructed_by=rr.ATTORNEY, scope="firm_adjust", text=rr.RULE) is None


def test_a_wider_survivor_takes_a_set_scoped_duplicate(seat) -> None:
    broker, intake, _ = seat
    _install(intake, SURVIVOR, doc_kinds=["discovery_response", "memo"])
    _install(intake, DUPLICATE, set_types=["form_interrogatories"])
    assert _retire(broker)["accepted"] is True


# -- each refusal writes nothing ----------------------------------------------------


@pytest.mark.parametrize(
    ("survivor_reach", "duplicate_reach", "why"),
    [
        ({"doc_kinds": ["memo"]}, {}, "document kinds"),
        ({"set_types": ["form_interrogatories"]}, {}, "kinds of set"),
        ({"set_types": ["form_interrogatories"]}, {"set_types": ["requests_for_production"]}, "kinds of set"),
        ({"attorney": "Dana Whitlock"}, {}, "attorney"),
    ],
)
def test_a_narrower_survivor_is_refused(seat, survivor_reach, duplicate_reach, why) -> None:
    broker, intake, _ = seat
    _install(intake, SURVIVOR, **{"doc_kinds": RESPONSES, **survivor_reach})
    _install(intake, DUPLICATE, **duplicate_reach)
    out = _retire(broker, confirm=True)
    assert out["accepted"] is False and why in out["reason"], out
    _nothing_spooled(broker)


def test_an_unknown_rule_is_refused(seat) -> None:
    broker, intake, _ = seat
    _install(intake, SURVIVOR)
    out = _retire(broker, confirm=True)
    assert out["accepted"] is False and f"rule {DUPLICATE} is not an installed rule" in out["reason"], out
    _nothing_spooled(broker)


def test_a_missing_survivor_is_refused(seat) -> None:
    broker, intake, _ = seat
    _install(intake, DUPLICATE)
    out = _retire(broker, confirm=True)
    assert out["accepted"] is False and f"rule {SURVIVOR} is not an installed rule" in out["reason"], out
    _nothing_spooled(broker)


def test_a_survivor_of_another_property_is_refused(seat) -> None:
    broker, intake, _ = seat
    _install(intake, SURVIVOR, prop="format")
    _install(intake, DUPLICATE)
    out = _retire(broker, confirm=True)
    assert out["accepted"] is False and "work_product.voice" in out["reason"], out
    _nothing_spooled(broker)


def test_a_rule_is_not_its_own_duplicate(seat) -> None:
    broker, intake, _ = seat
    _install(intake, SURVIVOR)
    out = _retire(broker, proposal_id=SURVIVOR, confirm=True)
    assert out["accepted"] is False and "duplicate of itself" in out["reason"], out
    _nothing_spooled(broker)


def test_the_agent_uid_is_refused(seat) -> None:
    broker, intake, _ = seat
    _install(intake, SURVIVOR)
    _install(intake, DUPLICATE)
    with pytest.raises(PermissionError):
        rr._agent(broker, action="rule_retire_by_smd", proposal_id=DUPLICATE, duplicate_of=SURVIVOR, confirm=True)
    _nothing_spooled(broker)


def test_root_refuses_a_retire_the_store_no_longer_allows(seat) -> None:
    """The broker's word alone deletes nothing: the vault is re-checked at the write."""
    broker, intake, _ = seat
    _install(intake, SURVIVOR)
    _install(intake, DUPLICATE)
    out = _retire(broker, confirm=True)
    sub_path = broker.establishment.runs_dir / out["run_id"] / "submission.json"
    sub = json.loads(sub_path.read_text())
    sub["retire"]["duplicate_of"] = OTHER  # a survivor the vault does not hold
    sub_path.write_text(json.dumps(sub))
    result = intake.process_run(broker.establishment.runs_dir / out["run_id"])
    assert result["status"] == "rejected" and f"rule {OTHER}" in result["reasons"][0], result
    assert _wording_ids() == [SURVIVOR, DUPLICATE]


def test_the_command_is_a_dry_run_unless_confirmed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[dict] = []
    monkeypatch.setattr(rule_retire.ops_close, "call_broker", lambda req, _s: sent.append(req) or {"ok": True})
    base = [DUPLICATE, "--duplicate-of", SURVIVOR, "--by", SMD, "--reason", REASON]
    assert rule_retire.main(base) == 0
    assert rule_retire.main([*base, "--confirm"]) == 0
    assert [r["confirm"] for r in sent] == [False, True]
    assert rule_retire.main([DUPLICATE, "--duplicate-of", SURVIVOR, "--probe", "--run", "r1"]) == 0
    assert sent[-1] == {
        "action": "rule_retire_probe",
        "proposal_id": DUPLICATE,
        "duplicate_of": SURVIVOR,
        "run_id": "r1",
    }
