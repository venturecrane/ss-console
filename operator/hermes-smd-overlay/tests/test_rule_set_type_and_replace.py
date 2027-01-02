"""A rule limited to set types, a restatement that replaces a rule, and the firm's own dates
(2026-12-02, the root half).

Each example is the spec's, with invented values:

* a discovery-response rule records the served set types it covers, from a
  closed list, and only on a kind whose units carry one (a memo rule is refused);
* a restatement replaces the rules it names, but only after ROOT re-checks each:
  the same person, the same words (or the same words after the sentence they
  point back to). The drop happens before the ceiling is counted, so a full
  property still takes a restatement and still refuses a fifty-first new rule;
* a rule stated at 02:10 UTC on December 1 reads "November 30, 2026" on a
  Pacific seat; a seat with no zone renders exactly the bytes it rendered before.
"""

from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from core.caretaker.firm_forms import MAX_ADJUSTMENTS, parse_and_verify, render_spec
from core.knowledge_base import wording_rules_store

from establish_intake.intake import EstablishIntake
from shared import wording_rules
from tests.test_establish_intake_firm_adjust import (
    KEY,
    FakeS3,
    _result,
    adjustment,
    build_run,
    make_intake,
)
from tests.test_wording_rules import _adj, _install

PACIFIC = ZoneInfo("America/Los_Angeles")
OLD = "a1b2c3d4"
NEW = "e5f6a7b8"
WHO = "partner@firm.example"
SAID = "Never restate the request."


def _zone_yaml(tmp_path, monkeypatch, zone: str | None) -> None:
    path = tmp_path / "customer.yaml"
    text = "customer_id: x\n"
    if zone is not None:
        text += f"business_hours:\n  timezone: {zone}\n"
    path.write_text(text, "utf-8")
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(path))


# ---- the set type, recorded ------------------------------------------------------------------
def test_the_set_types_are_the_drafting_work_kinds_keys():
    """The closed list is the kind's: read the runner's own file, not a copy."""
    work_kind = Path(__file__).resolve().parents[2] / "runners/tasks/tasks/drafting/set_types.py"
    tree = ast.parse(work_kind.read_text("utf-8"))
    (keys,) = [
        [k.value for k in node.value.keys]
        for node in tree.body
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") == "SET_TYPES"
    ]
    assert list(wording_rules_store.SET_TYPES) == keys
    assert set(wording_rules_store.SET_TYPE_WORDS) == set(keys)


def test_a_discovery_response_rule_records_its_set_types_in_the_lists_order():
    out, errors = wording_rules.reach_fields(
        {
            "doc_kinds": ["discovery_response"],
            "set_types": ["requests_for_admission", "form_interrogatories"],
        },
        "adj",
    )
    assert errors == []
    assert out["set_types"] == ["form_interrogatories", "requests_for_admission"]


@pytest.mark.parametrize(
    ("item", "needle"),
    [
        ({"doc_kinds": ["memo"], "set_types": ["form_interrogatories"]}, "covers none"),
        ({"set_types": ["form_interrogatories"]}, "must name its doc_kinds"),
        ({"doc_kinds": ["discovery_response"], "set_types": ["depositions"]}, "set types from"),
        ({"doc_kinds": ["discovery_response"], "set_types": []}, "set types from"),
        (
            {"doc_kinds": ["discovery_response"], "set_types": ["form_interrogatories"] * 2},
            "set types from",
        ),
    ],
)
def test_a_set_type_that_binds_nothing_is_refused(item, needle):
    out, errors = wording_rules.reach_fields(item, "adj")
    assert "set_types" not in out
    assert any(needle in e for e in errors), errors


def test_example_1_the_store_carries_the_set_type_and_the_replaced_id(tmp_path, monkeypatch):
    """Rule a1b2c3d4 re-recorded for form interrogatories: the new rule names
    the set type and carries the old id as an alias, through the reader the
    kinds use."""
    rule = _adj(
        text=SAID,
        doc_kinds=["discovery_response"],
        set_types=["form_interrogatories"],
        replaces=[OLD],
    )
    result, spec_dir = _install(tmp_path, monkeypatch, [rule])
    assert result.applied
    store = wording_rules_store.read(spec_dir)
    assert store.status == wording_rules_store.OK
    (got,) = store.rules
    assert got["set_types"] == ["form_interrogatories"]
    assert got["aliases"] == [OLD]


def test_a_rule_with_none_of_the_new_keys_writes_todays_fields(tmp_path, monkeypatch):
    """Example 7's half here: a rule recorded before these keys, on a seat with
    no zone, compiles to exactly the fields it compiled to before."""
    _zone_yaml(tmp_path, monkeypatch, None)
    doc = wording_rules.compile_adjustments(
        {"voice": [_adj(doc_kinds=["memo"])]}, wording_rules.firm_zone()
    )
    assert doc is not None
    assert set(doc["rules"][0]) == {
        "rule_id", "text", "wording", "doc_kinds", "attorney", "reader",
        "property", "at", "instructed_by", "applied_by",
    }  # fmt: skip


@pytest.mark.parametrize(
    ("extra", "needle"),
    [
        ({"set_types": ["depositions"]}, "set type"),
        ({"aliases": [""]}, "aliases"),
        ({"replaces": "a1b2c3d4"}, "replaces"),
        ({"stated_on": ""}, "stated_on"),
    ],
)
def test_the_reader_refuses_a_malformed_new_key(tmp_path, extra, needle):
    rule = {
        "rule_id": NEW,
        "text": SAID,
        "wording": [SAID],
        "doc_kinds": ["discovery_response"],
        **extra,
    }
    blob = json.dumps({"schema_version": 1, "rules": [rule]}).encode()
    rel = tmp_path / wording_rules_store.WORDING_REL
    rel.parent.mkdir(parents=True)
    rel.write_bytes(blob)
    manifest = {
        "wordings": {wording_rules_store.WORDING_REL: {"sha256": hashlib.sha256(blob).hexdigest()}}
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    store = wording_rules_store.read(tmp_path)
    assert store.status == wording_rules_store.UNUSABLE
    assert needle in store.reason


def test_the_chat_turns_file_names_the_set_types():
    """A chat turn reads the .md: a scoped rule must not read as unscoped there."""
    scoped = {**_adj(text=SAID), "set_types": ["form_interrogatories", "requests_for_admission"]}
    line = render_spec("", [scoped]).splitlines()[-1]
    assert "for responses to form interrogatories and requests for admission only" in line


# ---- a restatement replaces ------------------------------------------------------------------
def _stored(rid=OLD, text=SAID, who=WHO, **over) -> dict:
    return {"id": rid, "text": text, "instructed_by": who, "at": "2026-11-01T17:00:00Z", **over}


def _append(rows: list[dict], new: dict) -> tuple[list[dict] | None, list[str]]:
    return wording_rules.append_rule(rows, new, MAX_ADJUSTMENTS)


def test_a_restatement_drops_what_it_replaces_and_carries_the_older_ids():
    older = _stored(replaces=["0c0c0c0c"])
    other = _stored(rid="99999999", text="Something else entirely.")
    new = _stored(rid=NEW, replaces=[OLD])
    added, problems = _append([older, other], new)
    assert problems == []
    assert added is not None and [a["id"] for a in added] == ["99999999", NEW]
    assert new["replaces"] == [OLD, "0c0c0c0c"]


EARLIER = "We object too broadly in every response."


def test_example_3_the_stand_alone_twin_replaces_the_bare_pointing_rule():
    bare = _stored(text="This should stop.")
    twin = _stored(rid=NEW, text=f"{EARLIER} This should stop.", refers_to=EARLIER, replaces=[OLD])
    assert _append([bare], twin) == ([twin], [])


def test_a_trailing_match_without_refers_to_replaces_nothing():
    """Only the recorded earlier sentence is taken off: a longer rule that
    merely ends with an old one does not replace it."""
    bare = _stored(text="This should stop.")
    longer = _stored(rid=NEW, text=f"{EARLIER} This should stop.", replaces=[OLD])
    added, problems = _append([bare], longer)
    assert added is None and any("says something else" in p for p in problems)


@pytest.mark.parametrize(
    "item",
    [
        {"text": f"{EARLIER} This should stop.", "refers_to": "Something not said first."},
        {"text": f"{EARLIER}This should stop.", "refers_to": EARLIER},
        {"text": f"{EARLIER} ", "refers_to": EARLIER},
        {"text": f"{EARLIER} This should stop.", "refers_to": f"{EARLIER}\n"},
    ],
)
def test_a_refers_to_the_text_does_not_open_with_is_refused(item):
    out, errors = wording_rules.reach_fields(item, "adj")
    assert "refers_to" not in out
    assert any(".refers_to:" in e for e in errors), errors


def test_the_intake_and_applier_carry_refers_to(tmp_path):
    text = f"{EARLIER} This should stop."
    intake, s3, spool = make_intake(tmp_path)
    intake.process_run(build_run(spool, adjustment=adjustment(text=text, refers_to=EARLIER)))
    assert _result(spool)["status"] == "installed", _result(spool)
    specs, errors = parse_and_verify(s3.objects[KEY])
    assert errors == [] and specs[0].adjustments[0]["refers_to"] == EARLIER


def test_a_received_time_with_milliseconds_reads_the_firms_date():
    assert wording_rules.stated_on("2026-12-01T02:10:00.123Z", PACIFIC) == "November 30, 2026"


@pytest.mark.parametrize(
    ("old", "needle"),
    [
        (_stored(who="associate@firm.example"), "stated by someone else"),
        (_stored(text="Always restate the request."), "says something else"),
    ],
)
def test_root_will_not_drop_a_rule_the_broker_misjudged(old, needle):
    """Same sentence for a different attorney: nothing is replaced."""
    added, problems = _append([old], _stored(rid=NEW, replaces=[OLD]))
    assert added is None
    assert any(needle in p for p in problems), problems


def test_a_rule_already_gone_is_not_an_error():
    new = _stored(rid=NEW, replaces=[OLD])
    assert _append([], new) == ([new], [])


@pytest.mark.parametrize("replaces", [[NEW], [OLD, OLD], ["NOTHEX01"], []])
def test_a_malformed_replaces_list_is_refused(replaces):
    out, errors = wording_rules.reach_fields({"id": NEW, "replaces": replaces}, "adj")
    assert "replaces" not in out
    assert any(".replaces:" in e for e in errors), errors


def _vault(adjustments: list[dict]) -> bytes:
    return json.dumps(
        {
            "schema_version": 1,
            "classes": {"outbound_client": {"voice": {"adjustments": adjustments}}},
        }
    ).encode()


def _full(n: int) -> list[dict]:
    return [_stored(rid=f"{i:08x}", text=f"Rule number {i}.") for i in range(n)]


def test_example_6_a_full_property_takes_a_restatement(tmp_path):
    rows = _full(MAX_ADJUSTMENTS)
    target = rows[3]["id"]
    intake, s3, spool = make_intake(tmp_path, s3=FakeS3({KEY: _vault(rows)}))
    restated = adjustment(id=NEW, text="Rule number 3.", instructed_by=WHO, replaces=[target])
    intake.process_run(build_run(spool, adjustment=restated))
    assert _result(spool)["status"] == "installed", _result(spool)
    ids = [
        a["id"]
        for a in json.loads(s3.objects[KEY])["classes"]["outbound_client"]["voice"]["adjustments"]
    ]
    assert len(ids) == MAX_ADJUSTMENTS and target not in ids and ids[-1] == NEW


def test_example_6_a_fifty_first_new_rule_is_refused_naming_the_count(tmp_path):
    intake, s3, spool = make_intake(tmp_path, s3=FakeS3({KEY: _vault(_full(MAX_ADJUSTMENTS))}))
    before = s3.objects[KEY]
    intake.process_run(build_run(spool, adjustment=adjustment(id=NEW, instructed_by=WHO)))
    result = _result(spool)
    assert result["status"] == "rejected"
    assert any(f"already carries {MAX_ADJUSTMENTS}" in r for r in result["reasons"])
    assert s3.objects[KEY] == before


def test_the_intake_refuses_a_restatement_root_cannot_confirm(tmp_path):
    intake, s3, spool = make_intake(tmp_path, s3=FakeS3({KEY: _vault([_stored()])}))
    before = s3.objects[KEY]
    other = adjustment(id=NEW, text="Something else.", instructed_by=WHO, replaces=[OLD])
    intake.process_run(build_run(spool, adjustment=other))
    result = _result(spool)
    assert result["status"] == "rejected"
    assert any("says something else" in r for r in result["reasons"])
    assert s3.objects[KEY] == before


def test_the_applier_carries_replaces_and_refuses_a_self_replace():
    specs, errors = parse_and_verify(_vault([_stored(rid=NEW, replaces=[OLD])]))
    assert errors == [] and specs[0].adjustments[0]["replaces"] == [OLD]
    _specs, errors = parse_and_verify(_vault([_stored(rid=NEW, replaces=[NEW])]))
    assert any("cannot replace itself" in e for e in errors)


# ---- the firm's own date ---------------------------------------------------------------------
def test_example_5_a_late_evening_rule_reads_the_pacific_date():
    assert wording_rules.stated_on("2026-12-01T02:10:00Z", PACIFIC) == "November 30, 2026"
    line = render_spec("", [_stored(at="2026-12-01T02:10:00Z")], PACIFIC).splitlines()[-1]
    assert f"(instructed by {WHO}, November 30, 2026): {SAID}" in line


def test_the_store_carries_the_firms_date(tmp_path, monkeypatch):
    rule = _adj(doc_kinds=["memo"])
    rule["at"] = "2026-12-01T02:10:00Z"
    doc = wording_rules.compile_adjustments({"voice": [rule]}, PACIFIC)
    assert doc is not None and doc["rules"][0]["stated_on"] == "November 30, 2026"


@pytest.mark.parametrize("zone", [None, "Not/AZone"])
def test_no_readable_zone_renders_todays_bytes(tmp_path, monkeypatch, zone):
    _zone_yaml(tmp_path, monkeypatch, zone)
    assert wording_rules.firm_zone() is None
    rows = [_stored()]
    assert render_spec("", rows, wording_rules.firm_zone()) == render_spec("", rows)


def test_the_zone_is_read_from_the_seat_file(tmp_path, monkeypatch):
    _zone_yaml(tmp_path, monkeypatch, "America/Los_Angeles")
    assert wording_rules.firm_zone() == PACIFIC


def test_the_intake_ceiling_measures_the_applier_bytes(tmp_path, monkeypatch):
    """Same zone, same function: a rule the intake accepts installs byte for byte."""
    _zone_yaml(tmp_path, monkeypatch, "America/Los_Angeles")
    intake, s3, spool = make_intake(tmp_path)
    intake.process_run(build_run(spool, adjustment=adjustment(at="2026-12-01T02:10:00Z")))
    specs, errors = parse_and_verify(s3.objects[KEY], wording_rules.firm_zone())
    assert errors == []
    assert "November 30, 2026" in specs[0].body.decode()


def test_an_empty_at_never_reaches_the_document(tmp_path):
    intake, s3, spool = make_intake(tmp_path)
    intake.process_run(build_run(spool, adjustment=adjustment(at="")))
    assert _result(spool)["status"] == "rejected"
    assert KEY not in s3.objects


def test_all_three_new_keys_install_through_the_intake_and_the_applier(tmp_path):
    """Builder A's adjustment as it arrives: refers_to, replaces and set_types
    together are accepted and carried, never refused as unknown or dropped."""
    full = adjustment(
        id=NEW,
        text=f"{EARLIER} This should stop.",
        refers_to=EARLIER,
        replaces=[OLD],
        doc_kinds=["discovery_response"],
        set_types=["form_interrogatories"],
        at="2026-12-01T02:10:00.123Z",
    )
    want = (EARLIER, [OLD], ["form_interrogatories"])
    record, problems = EstablishIntake._verify_adjustment(full)
    assert problems == [] and record is not None
    assert (record["refers_to"], record["replaces"], record["set_types"]) == want
    intake, s3, spool = make_intake(tmp_path)
    intake.process_run(build_run(spool, adjustment=full))
    assert _result(spool)["status"] == "installed", _result(spool)
    specs, errors = parse_and_verify(s3.objects[KEY])
    assert errors == []
    (got,) = specs[0].adjustments
    assert (got["refers_to"], got["replaces"], got["set_types"]) == want


@pytest.mark.parametrize(
    ("said", "folded"),
    [
        ("  Never   restate\tthe\nrequest. ", "never restate the request."),
        ("Don’t say “plainly”", 'don\'t say "plainly"'),
        ("Use the ‘form’", "use the 'form'"),
    ],
)
def test_the_root_fold_is_the_brokers(said, folded):
    """Whitespace collapsed, case folded, curly quotes and nbsp straightened:
    the broker's ``_fold`` (``core/knowledge_base/rule_record_verbs.py``)."""
    assert wording_rules.fold_text(said) == folded
