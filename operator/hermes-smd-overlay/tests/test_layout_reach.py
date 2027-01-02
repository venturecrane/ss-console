"""A layout rule covers the kinds the firm said, never every kind (shared/layout_reach.py).

Each proof can fail on the pre-change code: there, a rule that names no kind
compiled with ``doc_classes == []`` and the drafting kind applied it to every
kind. Names are made up.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from core.caretaker.firm_forms import SCHEMA_VERSION, SpecApplyOutcome, apply

from shared import layout_reach, layout_rules, wording_rules

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "layout_reach"
CASES = json.loads((FIXTURES / "cases.json").read_text("utf-8"))["adjustments"]
MAIN = json.loads((FIXTURES / "main_compiled.json").read_text("utf-8"))


def _seat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, on: bool) -> None:
    path = tmp_path / "customer.yaml"
    path.write_text(
        "logic_in_code:\n  wording_rules: enforce\n" if on else "customer_id: x\n", "utf-8"
    )
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(path))


def _adj(text: str, **reach) -> dict:
    return {"id": "b0000001", "text": text, "at": "2026-12-01T00:00:00Z", **reach}


# ---- off: main's bytes, but for a rule whose recorded kinds are none the kind lays out --------
NOT_LAID_OUT = "a0000009"  # recorded for a demand letter; main compiled it for every kind


def _off_as_main_but_one(rules: list[dict]) -> None:
    assert [r for r in rules if r["rule_id"] != NOT_LAID_OUT] == [
        r for r in MAIN["rules"] if r["rule_id"] != NOT_LAID_OUT
    ]
    (rule,) = [r for r in rules if r["rule_id"] == NOT_LAID_OUT]
    assert rule["doc_classes"] == ["demand_letter"] and rule["compiled"] == []


def test_off_every_other_case_compiles_exactly_as_main_did():
    _off_as_main_but_one(layout_reach.compile_adjustments(CASES, reach_on=False)["rules"])


def test_off_the_applier_installs_the_same(tmp_path, monkeypatch):
    _seat(tmp_path, monkeypatch, on=False)
    spec_dir = _install(tmp_path, CASES)
    doc = json.loads((spec_dir / "classes/work_product/layout.json").read_text())
    _off_as_main_but_one(doc["rules"])


def test_the_unchanged_compile_rule_still_reads_kinds_from_words():
    """No caller-supplied kinds: the function main shipped, unchanged."""
    for adj in CASES:
        got = layout_rules.compile_rule(adj["text"], adj["at"])
        (want,) = [r for r in MAIN["rules"] if r["rule_id"] == adj["id"]]
        assert got["doc_classes"] == want["doc_classes"]


# ---- on: the recorded kinds, and only them ------------------------------------------------
TEXT = "Two blank lines before the court name."


def test_on_a_rule_naming_one_kind_compiles_for_that_kind_only():
    (rule,) = layout_reach.compile_adjustments([_adj(TEXT, doc_kinds=["memo"])], True)["rules"]
    assert rule["doc_classes"] == ["memo"]
    assert rule["compiled"][0]["layout"] == {"front_court_gap_lines": 2}


def test_on_a_rule_naming_two_kinds_compiles_for_those_two():
    adj = _adj(TEXT, doc_kinds=["discovery_set", "memo"])
    (rule,) = layout_reach.compile_adjustments([adj], True)["rules"]
    assert rule["doc_classes"] == ["discovery_set", "memo"]


def test_on_a_rule_for_no_laid_out_kind_compiles_nothing_and_never_an_empty_list():
    adj = _adj(TEXT, doc_kinds=["demand_letter"])
    (rule,) = layout_reach.compile_adjustments([adj], True)["rules"]
    assert rule["compiled"] == []
    assert rule["doc_classes"] == ["demand_letter"]
    assert rule["prose"][0]["reason"] == layout_reach.NO_LAID_OUT_KIND


@pytest.mark.parametrize("on", [True, False])
@pytest.mark.parametrize("kind", ["complaint", "gadget_waiver"])
def test_a_layout_rule_for_a_kind_in_no_list_reaches_no_other_kind_on_or_off(kind, on):
    (rule,) = layout_reach.compile_adjustments([_adj(TEXT, doc_kinds=[kind])], on)["rules"]
    assert rule["doc_classes"] == [kind] and rule["compiled"] == []
    assert [c["text"] for c in rule["prose"]] == [TEXT]


@pytest.mark.parametrize("on", [False, True])
def test_a_rule_for_the_documents_its_words_name_lays_out_only_the_kinds_beside_it(on):
    """FALSIFIER: beside a laid-out kind and with the switch off, it compiled for every kind."""
    for kinds in (["named_in_the_rule"], ["memo", "named_in_the_rule"]):
        (rule,) = layout_reach.compile_adjustments([_adj(TEXT, doc_kinds=kinds)], on)["rules"]
        assert rule["doc_classes"] == kinds[:1] and bool(rule["compiled"]) == ("memo" in kinds)


def test_on_an_old_rule_with_no_recorded_kinds_keeps_what_it_compiled_to():
    """Existing rules are not rewritten: no recorded kinds, main's compile."""
    adj = _adj(TEXT)
    on = layout_reach.compile_adjustments([adj], True)
    want = layout_rules.compile_rule(adj["text"], adj["at"])
    assert {k: on["rules"][0][k] for k in want} == want
    assert on["rules"][0]["doc_classes"] == []


# ---- on: a rule naming no kind is sent back to ask, at install ------------


def test_on_a_confirmed_rule_with_no_kinds_cannot_install(tmp_path, monkeypatch):
    _seat(tmp_path, monkeypatch, on=True)
    problems = wording_rules.reach_required("work_product", _adj(TEXT))
    assert problems and "which documents" in problems[0]
    assert wording_rules.reach_required("work_product", _adj(TEXT, doc_kinds=["memo"])) == []
    assert wording_rules.reach_required("staff", _adj(TEXT)) == []
    _seat(tmp_path, monkeypatch, on=False)
    assert wording_rules.reach_required("work_product", _adj(TEXT)) == []


@pytest.mark.parametrize(
    "on, kinds, refused", [(True, None, True), (True, ["memo"], False), (False, None, False)]
)
def test_the_intake_refuses_a_rule_that_records_no_kinds_only_when_on(
    tmp_path, monkeypatch, on, kinds, refused
):
    from establish_intake.intake import STATUS_REJECTED
    from tests.test_establish_intake_firm_adjust import _result, adjustment, build_run, make_intake

    _seat(tmp_path, monkeypatch, on=on)
    intake, _s3, spool = make_intake(tmp_path, classes=("work_product",))
    reach = {"doc_kinds": kinds} if kinds else {}
    build_run(spool, output_class="work_product", property="format", adjustment=adjustment(**reach))
    intake.process_run(spool / "runs" / "run-a1")
    result = _result(spool)
    assert (result["status"] == STATUS_REJECTED) is refused
    if refused:
        assert any("which documents" in r for r in result["reasons"])


# ---- the applier: recorded kinds installed, and a switch flip recompiles ------------------
def _install(tmp_path: Path, adjustments: list[dict]) -> Path:
    doc = {
        "schema_version": SCHEMA_VERSION,
        "classes": {
            "work_product": {
                "format": {
                    "adjustments": [
                        {"instructed_by": "admin@firm.example", **a} for a in adjustments
                    ]
                }
            }
        },
    }

    class S3:
        def get_object(self, **_k):
            return {"Body": io.BytesIO(json.dumps(doc).encode())}

    spec_dir = tmp_path / "specs"
    result = apply(s3_client=S3(), bucket="b", slug="s", spec_dir=spec_dir)
    assert result.outcome in (SpecApplyOutcome.APPLIED, SpecApplyOutcome.UNCHANGED)
    return spec_dir


def test_on_the_applier_installs_the_recorded_kinds(tmp_path, monkeypatch):
    _seat(tmp_path, monkeypatch, on=True)
    spec_dir = _install(tmp_path, [_adj(TEXT, doc_kinds=["memo"])])
    (rule,) = json.loads((spec_dir / "classes/work_product/layout.json").read_text())["rules"]
    assert rule["doc_classes"] == ["memo"]


def test_switching_on_recompiles_an_unchanged_vault(tmp_path, monkeypatch):
    _seat(tmp_path, monkeypatch, on=False)
    spec_dir = _install(tmp_path, [_adj(TEXT, doc_kinds=["memo"])])
    path = spec_dir / "classes/work_product/layout.json"
    assert json.loads(path.read_text())["rules"][0]["doc_classes"] == []
    _seat(tmp_path, monkeypatch, on=True)
    _install(tmp_path, [_adj(TEXT, doc_kinds=["memo"])])
    assert json.loads(path.read_text())["rules"][0]["doc_classes"] == ["memo"]
