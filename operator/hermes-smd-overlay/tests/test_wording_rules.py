"""A firm's confirmed wording rule takes effect where the document is made (2026-11-06).

The spec applier writes each ``work_product`` rule that carries
a reach, and only those, to ``wording.json`` under the root manifest; the
intake and the applier refuse a malformed reach.

Fixture names are made up.
"""

from __future__ import annotations

import hashlib
import io
import json

import pytest
from core.caretaker.firm_forms import SCHEMA_VERSION, apply
from core.knowledge_base import wording_rules_store

from establish_intake.intake import EstablishIntake

RULE = "5e1f00aa"
ADMIN = "admin@firm.example"
ATTORNEY = "Dana Whitlock"


def _seat(tmp_path, monkeypatch, on: bool):
    path = tmp_path / "customer.yaml"
    path.write_text(
        "logic_in_code:\n  wording_rules: enforce\n" if on else "customer_id: x\n", "utf-8"
    )
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(path))


def _install(tmp_path, monkeypatch, adjustments, prop="voice", output_class="work_product"):
    doc = {
        "schema_version": SCHEMA_VERSION,
        "classes": {output_class: {prop: {"adjustments": adjustments}}},
    }

    class S3:
        def get_object(self, **_k):
            return {"Body": io.BytesIO(json.dumps(doc).encode())}

    spec_dir = tmp_path / "specs"
    result = apply(s3_client=S3(), bucket="b", slug="s", spec_dir=spec_dir)
    monkeypatch.setenv("SMD_SPEC_DIR", str(spec_dir))
    return result, spec_dir


def _adj(text="Write persuasively, never conversationally.", **reach):
    return {"id": RULE, "text": text, "instructed_by": ADMIN, "at": "2026-12-01T00:00:00Z", **reach}


# ---- the record ----------------------------------------------------------------------------
def test_the_applier_writes_the_reach_under_the_manifest(tmp_path, monkeypatch):
    result, spec_dir = _install(
        tmp_path, monkeypatch, [_adj(doc_kinds=["mediation_brief"], attorney=ATTORNEY)]
    )
    assert result.applied
    store = wording_rules_store.read(spec_dir)
    assert store.status == wording_rules_store.OK
    (rule,) = store.rules
    assert rule["doc_kinds"] == ["mediation_brief"]
    assert rule["attorney"] == ATTORNEY
    assert rule["wording"] == ["Write persuasively, never conversationally."]
    manifest = json.loads((spec_dir / "manifest.json").read_text())
    assert wording_rules_store.WORDING_REL in manifest["wordings"]


def test_a_memo_rule_is_stored_byte_for_byte_as_before_any_kind_was_kept(tmp_path, monkeypatch):
    """The digest is of the file the applier wrote for this rule at 8235f9ab2."""
    adjustment = _adj(doc_kinds=["memo", "mediation_brief"], attorney=ATTORNEY)
    _, spec_dir = _install(tmp_path, monkeypatch, [adjustment])
    stored = (spec_dir / wording_rules_store.WORDING_REL).read_bytes()
    assert (
        hashlib.sha256(stored).hexdigest()
        == "9adb8477c3cca279e7ca520f48ae15303408b186f9b96b186f05b04229a8e18d"
    )


@pytest.mark.parametrize(
    ("reach", "said"),
    [
        ({"doc_kinds": ["memo"]}, ", for memos"),
        ({"doc_kinds": ["memo"], "reader": "adjuster"}, ", for memos, written to an adjuster only"),
        (
            {"doc_kinds": ["memo"], "attorney": ATTORNEY, "person": "avery@example.com"},
            f", for {ATTORNEY}'s own work only: memos",
        ),
        (
            {
                "doc_kinds": ["memo"],
                "person": "dana@example.com",
                "reader": "unit_owners",
                "subject": "U-12",
            },
            ", for dana@example.com's own work only: memos, written to unit owners only, for matter U-12 only",
        ),
    ],
)
def test_the_installed_file_says_what_each_rule_covers(tmp_path, monkeypatch, reach, said):
    """A chat turn reads the .md, so a rule for one person, reader or kind must not read there as everybody's."""
    _, with_reach = _install(tmp_path, monkeypatch, [_adj(**reach)])
    plain_dir = tmp_path / "plain"
    plain_dir.mkdir()
    _, without = _install(plain_dir, monkeypatch, [_adj()])
    rel = "classes/work_product/voice.md"
    told, plain = (with_reach / rel).read_text(), (without / rel).read_text()
    assert said in told and told.replace(said, "") == plain


def test_a_rule_with_no_recorded_reach_writes_no_wording_file(tmp_path, monkeypatch):
    _, spec_dir = _install(tmp_path, monkeypatch, [_adj()])
    assert not (spec_dir / wording_rules_store.WORDING_REL).exists()
    assert wording_rules_store.read(spec_dir).status == wording_rules_store.NONE


def test_a_layout_clause_is_not_said_to_the_model_twice(tmp_path, monkeypatch):
    text = "Never use the word plainly; two blank lines before the court name."
    _, spec_dir = _install(
        tmp_path, monkeypatch, [_adj(text=text, doc_kinds=["memo"])], prop="format"
    )
    (rule,) = wording_rules_store.read(spec_dir).rules
    assert rule["wording"] == ["Never use the word plainly"]


@pytest.mark.parametrize(
    "reach",
    [
        {"doc_kinds": []},
        {"doc_kinds": ["Complaint!"]},
        {"doc_kinds": [""]},
        {"doc_kinds": ["memo", "x" * 60]},
        {"doc_kinds": ["memo", 7]},
        {"doc_kinds": ["gadget_waiver", "gadget_waiver"]},
        {"doc_kinds": ["memo", "memo"]},
        {"attorney": ATTORNEY},
        {"doc_kinds": ["memo"], "attorney": " "},
        {"doc_kinds": ["memo"], "reader": "The Jury"},
        {"reader": "mediator"},
    ],
)
def test_a_malformed_reach_refuses_the_whole_document(tmp_path, monkeypatch, reach):
    result, _ = _install(tmp_path, monkeypatch, [_adj(**reach)])
    assert not result.applied
    record, problems = EstablishIntake._verify_adjustment(
        {**_adj(**reach), "sha256": "x", "applied_by": ADMIN}
    )
    assert record is None and any(
        "doc_kinds" in p or "attorney" in p or "reader" in p for p in problems
    )


def test_a_reader_the_seat_does_not_list_is_refused_new_and_left_out_alone_when_stored(
    tmp_path, monkeypatch
):
    """At the door it is refused. Kept already, by a list since changed, it takes no other rule down with it."""
    _seat(tmp_path, monkeypatch, on=False)
    unknown = _adj(doc_kinds=["memo"], reader="jury")
    record, problems = EstablishIntake._verify_adjustment(
        {**unknown, "sha256": "x", "applied_by": ADMIN}
    )
    assert record is None and any("reader" in p for p in problems)
    other = {**_adj(text="Number the pages.", doc_kinds=["memo"]), "id": "5e1f00bb"}
    result, spec_dir = _install(tmp_path, monkeypatch, [unknown, other])
    store = wording_rules_store.read(spec_dir)
    assert result.applied and store.status == wording_rules_store.OK
    assert [r["rule_id"] for r in store.rules] == ["5e1f00bb"] and RULE in store.reason


def test_a_store_installed_before_rules_showed_what_they_cover_is_written_again_once(
    tmp_path, monkeypatch
):
    first, spec_dir = _install(tmp_path, monkeypatch, [_adj(doc_kinds=["memo"])])
    again, _ = _install(tmp_path, monkeypatch, [_adj(doc_kinds=["memo"])])
    path = spec_dir / "manifest.json"
    old = {k: v for k, v in json.loads(path.read_text()).items() if k != "rendering"}
    path.write_text(json.dumps(old))
    outcomes = [
        _install(tmp_path, monkeypatch, [_adj(doc_kinds=["memo"])])[0].outcome.value for _ in "ab"
    ]
    assert (first.outcome.value, again.outcome.value) == ("applied", "unchanged")
    assert outcomes == ["applied", "unchanged"]


def test_a_changed_list_of_readers_reaches_the_installed_store(tmp_path, monkeypatch):
    seat = tmp_path / "seat.yaml"
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(seat))
    rule = _adj(doc_kinds=["memo"], reader="tenants")
    counts = []
    for listed in ("[owners]", "[owners, tenants]"):
        seat.write_text(f"document_readers: {listed}\n")
        _, spec_dir = _install(tmp_path, monkeypatch, [rule])
        counts.append(len(wording_rules_store.read(spec_dir).rules))
    seat.unlink()  # settings that cannot be read now change nothing
    kept, spec_dir = _install(tmp_path, monkeypatch, [rule])
    assert counts == [0, 1] and kept.outcome.value == "unchanged"


def test_the_intake_carries_the_reach_it_verified():
    from core.recorder.ids import sha256

    raw = _adj(doc_kinds=["demand_letter"], attorney=ATTORNEY)
    raw["sha256"] = sha256(raw["text"].encode("utf-8"))
    record, problems = EstablishIntake._verify_adjustment(raw)
    assert problems == []
    assert record["doc_kinds"] == ["demand_letter"] and record["attorney"] == ATTORNEY


def test_a_torn_store_is_unusable_never_empty(tmp_path, monkeypatch):
    _, spec_dir = _install(tmp_path, monkeypatch, [_adj(doc_kinds=["memo"])])
    (spec_dir / wording_rules_store.WORDING_REL).write_text('{"schema_version": 1, "rules": []}')
    assert wording_rules_store.read(spec_dir).status == wording_rules_store.UNUSABLE


# ---- the selection, in code ----------------------------------------------------------------
def test_the_reader_is_recorded_and_round_trips_through_the_installed_file(tmp_path, monkeypatch):
    _, spec_dir = _install(
        tmp_path, monkeypatch, [_adj(doc_kinds=["mediation_brief"], reader="mediator")]
    )
    (rule,) = wording_rules_store.read(spec_dir).rules
    assert rule["reader"] == "mediator"
    plain_dir = tmp_path / "plain"
    plain_dir.mkdir()
    _, spec_dir = _install(plain_dir, monkeypatch, [_adj(doc_kinds=["memo"])])
    (rule,) = wording_rules_store.read(spec_dir).rules
    assert rule["reader"] is None


def test_a_reader_scoped_rule_never_reaches_a_document_whose_reader_is_unknown():
    """No kind of work knows its document's reader yet: callers pass none, and a rule
    limited to one reader must then never be selected."""
    rules = [
        {"rule_id": "a", "wording": ["x"], "doc_kinds": ["mediation_brief"], "attorney": None},
        {
            "rule_id": "m",
            "wording": ["y"],
            "doc_kinds": ["mediation_brief"],
            "attorney": None,
            "reader": "mediator",
        },
    ]
    pick = wording_rules_store.applicable
    assert [r["rule_id"] for r in pick(rules, "mediation_brief", None)] == ["a"]
    assert [r["rule_id"] for r in pick(rules, "mediation_brief", None, None)] == ["a"]
    assert [r["rule_id"] for r in pick(rules, "mediation_brief", None, "court")] == ["a"]
    assert [r["rule_id"] for r in pick(rules, "mediation_brief", None, "mediator")] == ["a", "m"]


def test_a_rule_is_selected_only_for_its_kind_and_its_attorney():
    rules = [
        {"rule_id": "a", "wording": ["x"], "doc_kinds": ["memo"], "attorney": None},
        {"rule_id": "b", "wording": ["y"], "doc_kinds": ["memo"], "attorney": ATTORNEY},
    ]
    pick = wording_rules_store.applicable
    assert [r["rule_id"] for r in pick(rules, "memo", "dana  WHITLOCK")] == ["a", "b"]
    assert [r["rule_id"] for r in pick(rules, "memo", "Rae Ostrander")] == ["a"]
    assert [r["rule_id"] for r in pick(rules, "memo", None)] == ["a"]
    assert pick(rules, "mediation_brief", ATTORNEY) == []


# ---- the reach -----------------------------------------------------------------------------


def test_a_discovery_response_rule_is_recorded_for_the_kind_the_work_kind_reads(
    tmp_path, monkeypatch
):
    """The applier writes it to wording.json, and the store the drafting kind
    reads selects it for a discovery response."""
    words = "In our responses to the requests for production, object to the definitions first."
    _, spec_dir = _install(
        tmp_path, monkeypatch, [_adj(text=words, doc_kinds=["discovery_response"])]
    )
    rules = wording_rules_store.read(spec_dir).rules
    assert [
        r["rule_id"] for r in wording_rules_store.applicable(rules, "discovery_response", None)
    ] == [RULE]


def test_the_ap_seats_switch_puts_wording_rules_into_its_drafts():
    """The A&P seat's own customer.yaml: the kinds read wording.json only with
    ``wording_rules`` enforced. FALSIFIER: remove the line and this fails."""
    from pathlib import Path

    from shared import logic_in_code

    for slug in ("ashton-price", "ap-staging"):
        path = Path(__file__).resolve().parents[2] / "customers" / slug / "customer.yaml"
        assert logic_in_code.load_switch(logic_in_code.WORDING_RULES, str(path)).enforcing, slug
