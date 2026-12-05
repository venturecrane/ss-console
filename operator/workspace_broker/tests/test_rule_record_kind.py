"""A recorded rule's kind, on the broker's half (2026-12-03).

The caller may name the kind (SMD's ``--kind``, the agent's ``subject.kind``);
the broker checks only its shape and carries it to the adjustment; it is not
reach, so the duplicate check ignores it; the seat's intake sorts every rule
from its words; the recorder's dry run prints the kind it will store, and what
that makes a job do; an installed rule no code applies is listed for SMD.
Every value is invented.
"""

from __future__ import annotations

import ast
import hashlib
import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_reply_binding as rb
import test_rule_record_by_smd as rr
from test_rule_owed_close import _store, specs  # noqa: F401 - specs is a pytest fixture used by name

from workspace_broker import rule_owed_close, rule_reach, rule_record, rule_record_kind, smd_owed
from workspace_broker.establishment import EstablishmentValidationError

OPERATOR = Path(__file__).resolve().parents[2]
WRITTEN = {**rr.SUBJECT, "kind": "written"}
NONE = {**rr.SUBJECT, "kind": "none"}
MADE = "Serve an index of the documents with every response we send out."


def _adjustment(broker, run_id: str) -> dict:
    return json.loads((broker.establishment.runs_dir / run_id / "submission.json").read_text())["adjustment"]


def _tuple_in(path: Path, name: str) -> tuple[str, ...]:
    for node in ast.parse(path.read_text("utf-8")).body:
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") == name:
            return tuple(ast.literal_eval(node.value))
    raise AssertionError(f"{name} not found in {path}")


def test_the_broker_rule_kinds_are_the_stores() -> None:
    overlay = OPERATOR / "hermes-smd-overlay" / "shared" / "wording_rules_store.py"
    runner = OPERATOR / "runners" / "jobs" / "jobs" / "wording_rules_store.py"
    assert rule_reach.RULE_KINDS == _tuple_in(overlay, "RULE_KINDS") == _tuple_in(runner, "RULE_KINDS")
    assert rule_reach.RULE_KINDS == ("written", "word_search", "layout", "judgment", "exhibits", "none")


@pytest.mark.parametrize("kind", ["", "None", "WRITTEN", "rule", 3, ["none"], {"kind": "none"}, True])
def test_a_kind_outside_the_closed_list_is_refused(kind) -> None:
    with pytest.raises(EstablishmentValidationError, match="subject.kind"):
        rule_reach.reach_of({"doc_kinds": ["memo"], "kind": kind})


def test_a_kind_needs_doc_kinds_beside_it() -> None:
    with pytest.raises(EstablishmentValidationError, match="needs subject.doc_kinds"):
        rule_reach.reach_of({"kind": "none"})


def test_the_kind_rides_to_the_adjustment_and_is_not_reach() -> None:
    subject = rule_reach.firm_subject(WRITTEN)
    assert subject["kind"] == "written"
    row = {
        "proposal_id": "0badc0de",
        "text": "t",
        "text_sha256": "s",
        "instructed_by": "a@x.example",
        "subject": subject,
    }
    assert rule_reach.adjustment_for(row, "b@x.example", "2026-12-03T00:00:00Z")["kind"] == "written"
    assert rule_reach.canon_subject(WRITTEN) == rule_reach.canon_subject(NONE) == rule_reach.canon_subject(rr.SUBJECT)


def test_smds_record_carries_the_kind_to_the_adjustment(tmp_path: Path, specs: Path) -> None:
    broker, _ = rr._seat(tmp_path)
    out = rr._record(broker, subject=NONE)
    assert out["accepted"] is True, out
    assert _adjustment(broker, out["run_id"])["kind"] == "none"


def test_no_kind_carries_no_kind(tmp_path: Path, specs: Path) -> None:
    broker, _ = rr._seat(tmp_path)
    out = rr._record(broker)
    assert "kind" not in _adjustment(broker, out["run_id"])


def test_the_duplicate_check_ignores_the_kind(tmp_path: Path, specs: Path) -> None:
    broker, _ = rr._seat(tmp_path)
    old = rr._record(broker, subject=WRITTEN)
    rr._installed(broker, old)
    _store(specs, [old["proposal_id"]])
    dry = rr._dry(broker, subject=NONE)
    assert dry["accepted"] is True and dry["already_recorded"] is True, dry
    assert dry["existing_proposal_id"] == old["proposal_id"]


def test_an_open_twin_of_another_kind_is_not_taken(tmp_path: Path, specs: Path) -> None:
    broker, _ = rr._seat(tmp_path)
    request = {"scope": "firm_adjust", "subject": WRITTEN, "text": rr.RULE, "instructed_by": rr.ATTORNEY}
    twin = broker.establishment.propose({**request, "source_ref": "msg-1"})
    out = rr._record(broker, subject=NONE)
    assert out["accepted"] is False and twin["proposal_id"] in out["reason"] and "kind" in out["reason"], out


def _cli(broker, monkeypatch, *extra: str, text: str = rr.RULE) -> int:
    monkeypatch.setattr(rule_record, "_call", lambda req, _sock: rr._root(broker, **req))
    args = ["--sender", rr.ATTORNEY, "--message-id", rb.GRAPH_ID, "--text", text, "--doc-kinds", "discovery_response"]
    return rule_record.main([*args, "--by", rr.SMD, "--reason", rr.REASON, *extra])


def test_the_cli_sorts_a_rule_named_with_no_kind(tmp_path: Path, specs: Path, monkeypatch, capsys) -> None:
    broker, _ = rr._seat(tmp_path, unique=f"<html><body><p>{MADE} {rr.STOCK}</p></body></html>")
    assert _cli(broker, monkeypatch, "--dry-run", text=MADE) == 0
    assert "kind after the checks: none" in capsys.readouterr().err


def test_the_cli_sorts_a_plain_rule_named_with_no_kind_written(
    tmp_path: Path, specs: Path, monkeypatch, capsys
) -> None:
    broker, _ = rr._seat(tmp_path)
    assert _cli(broker, monkeypatch, "--dry-run") == 0
    assert "kind after the checks: written" in capsys.readouterr().err


def test_the_dry_run_prints_the_kind_after_the_checks(tmp_path: Path, specs: Path, monkeypatch, capsys) -> None:
    broker, _ = rr._seat(tmp_path, unique=f"<html><body><p>{MADE} {rr.STOCK}</p></body></html>")
    assert _cli(broker, monkeypatch, "--kind", "written", "--dry-run", text=MADE) == 0
    err = capsys.readouterr().err
    assert "kind after the checks: none" in err
    assert "consequence: a discovery response job planning special_interrogatories" in err


def test_the_dry_run_keeps_a_kind_the_checks_pass(tmp_path: Path, specs: Path, monkeypatch, capsys) -> None:
    broker, _ = rr._seat(tmp_path)
    assert _cli(broker, monkeypatch, "--kind", "written", "--dry-run") == 0
    err = capsys.readouterr().err
    assert "kind after the checks: written" in err and "consequence: nothing stops" in err


def test_the_kind_check_runs_the_overlays_function() -> None:
    assert rule_record_kind.stored_kind("written", MADE, "voice") == ("none", "")
    assert rule_record_kind.stored_kind("judgment", rr.RULE, "voice") == ("judgment", "")


def test_a_kind_check_that_cannot_run_says_so(monkeypatch) -> None:
    monkeypatch.setattr(rule_record_kind, "_interpreters", lambda: [("/nonexistent/python", [])])
    kind, why = rule_record_kind.stored_kind("written", rr.RULE, "voice")
    assert kind is None and why
    assert rule_record_kind.consequence(None, rr.SUBJECT) == "consequence: not known (the kind check did not run)"


@pytest.mark.parametrize(
    ("kind", "subject", "said"),
    [
        ("none", rr.SUBJECT, "planning special_interrogatories, requests_for_production, form_interrogatories, "
         "requests_for_admission stops before any spend"),
        ("none", {**rr.SUBJECT, "set_types": ["form_interrogatories"]}, "planning form_interrogatories stops"),
        ("exhibits", rr.SUBJECT, "requests_for_production drafts only while the firm's exhibit build is on"),
        ("written", rr.SUBJECT, "nothing stops (code applies a written rule)"),
        ("none", {**rr.SUBJECT, "doc_kinds": ["memo", "mediation_brief", "demand_letter"]}, "nothing stops"),
        ("none", {**rr.SUBJECT, "doc_kinds": ["discovery_response", "memo"]}, "; on memo nothing stops"),
    ],
)  # fmt: skip
def test_the_consequence_line(kind: str, subject: dict, said: str) -> None:
    assert said in rule_record_kind.consequence(kind, subject)


def _load_store_copy(path: Path):
    import importlib.util

    spec = importlib.util.spec_from_file_location(f"store_copy_{path.parent.name}", path)
    module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    sys.modules[spec.name] = module  # type: ignore[union-attr]
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


class _S3:
    """The vault, as the root intake writes it and the applier pulls it."""

    def __init__(self, spec_dir: Path) -> None:
        self.objects: dict[str, bytes] = {}
        self.spec_dir = spec_dir

    def get_object(self, *, Bucket, Key):
        if Key not in self.objects:
            err = Exception(Key)
            err.response = {"Error": {"Code": "NoSuchKey"}}  # type: ignore[attr-defined]
            raise err
        return {"Body": io.BytesIO(self.objects[Key])}

    def put_object(self, *, Bucket, Key, Body, **_kw):
        from establish_intake.intake import spec_object_key

        self.objects[Key] = bytes(Body)
        if Key == spec_object_key("firm"):
            self.spec_dir.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256(self.objects[Key]).hexdigest()
            (self.spec_dir / "manifest.json").write_text(json.dumps({"source_digest": digest}))


class _Config:
    output_classes = ["work_product"]


@pytest.mark.parametrize("named", [WRITTEN, rr.SUBJECT], ids=["named_written", "named_nothing"])
def test_the_kind_reaches_the_jobs_store_through_the_real_intake_and_applier(
    tmp_path: Path, specs: Path, monkeypatch, named: dict
) -> None:
    """SMD names ``written``, or no kind, for a rule that asks for an index: the
    real root intake stores ``none`` (code sorts it), the real applier writes it
    to ``wording.json`` and not to the ``.md``, both copies of the store
    reader, the gateway's and the job runner's, select it with its kind for a
    discovery response, and the install lists it for SMD once."""
    from establish_intake import gates
    from establish_intake.intake import EstablishIntake, spec_object_key
    from spec_applier.applier import apply

    yaml = tmp_path / "switch.yaml"  # the seat writes its own customer.yaml
    yaml.write_text("logic_in_code:\n  wording_rules: enforce\n", "utf-8")
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(yaml))
    broker, _ = rr._seat(tmp_path, unique=f"<html><body><p>{MADE} {rr.STOCK}</p></body></html>")
    out = rr._record(broker, text=MADE, subject=named)
    assert _adjustment(broker, out["run_id"]).get("kind") == named.get("kind")  # what SMD named, or none
    s3 = _S3(tmp_path / "converge")
    intake = EstablishIntake(
        spool_dir=broker.establishment.root,
        s3_client=s3,
        bucket="b",
        slug="firm",
        spec_dir=tmp_path / "converge",
        broker_uid=None,
        broker_gid=None,
        sleep_fn=lambda _s: None,
        converge_timeout=0.0,
        customer_config_fn=_Config,
    )
    monkeypatch.setattr(gates, "missing_compilers", lambda *a, **k: [])
    intake.process_run(broker.establishment.runs_dir / out["run_id"])
    (stored,) = json.loads(s3.objects[spec_object_key("firm")])["classes"]["work_product"]["voice"]["adjustments"]
    assert stored["kind"] == "none"
    installed = tmp_path / "installed"
    assert apply(s3_client=s3, bucket="b", slug="firm", spec_dir=installed).applied
    assert b'"kind": "none"' in (installed / "classes/work_product/wording.json").read_bytes()
    assert b"kind" not in (installed / "classes/work_product/voice.md").read_bytes()
    for copy in ("hermes-smd-overlay/shared", "runners/jobs/jobs"):
        store = _load_store_copy(OPERATOR / copy / "wording_rules_store.py")
        got = store.read(installed)
        assert got.status == store.OK, got
        (rule,) = store.applicable(got.rules, "discovery_response")
        assert (rule["rule_id"], rule["kind"]) == (out["proposal_id"], "none")
    assert rule_owed_close.owe_uncoded(broker, out["proposal_id"], installed) is True
    assert rule_owed_close.owe_uncoded(broker, out["proposal_id"], installed) is False
    (item,) = [r for r in smd_owed.open_items(broker.audit_db_path)["owed"] if r["kind"] == smd_owed.KIND_UNCODED]
    assert item["detail"].startswith(f"rule {out['proposal_id']} installed as kind none")
