"""A rule's kind, recorded at intake and checked there by code (2026-12-03, the root half).

Code sorts every new rule into its kind from its own words
(:func:`shared.wording_rules.kind_checked`); a kind the caller names is kept
only where the words bear it, and is never required; the intake sorts a new
rule about the firm's documents (switched on); the applier re-checks a stored
kind and writes it to ``wording.json`` and never to the ``.md`` a chat turn
reads. Every rule here is invented.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from establish_intake.intake import STATUS_INSTALLED
from shared import rule_reach, wording_rules, wording_rules_store
from tests.test_establish_intake_firm_adjust import KEY, _result, adjustment, build_run, make_intake
from tests.test_wording_rules import _adj, _install, _seat

PLAIN = "Answer each request in plain words and never restate it."
INDEX = "Serve an index of the produced documents with every response."
QUOTED = 'Search each draft for "subject to and without waiving" and strike it.'
SHORT_QUOTE = 'Never write "as such" anywhere.'
EXHIBIT = "Attach each produced document as a numbered exhibit."
LAYOUT = "Discovery sets should be double spaced."


@pytest.mark.parametrize(
    ("kind", "text", "prop", "stored"),
    [
        ("written", PLAIN, "voice", "written"),
        ("written", INDEX, "voice", "none"),
        ("written", "Every response carries a verification page.", "voice", "none"),
        ("written", "Add a proof of service to each set.", "voice", "none"),
        ("written", "Proofs of Service go last.", "voice", "written"),  # a noun alone asks nothing
        ("written", "Put the totals in a table.", "voice", "written"),
        ("written", "Keep the signature block on its own page.", "voice", "written"),
        ("written", "Prepare a declaration for each one.", "voice", "none"),
        ("written", "Name every attachment in the text.", "voice", "written"),
        ("written", "The caption names every party.", "voice", "written"),
        ("judgment", PLAIN, "voice", "judgment"),
        ("judgment", EXHIBIT, "voice", "exhibits"),
        ("word_search", QUOTED, "voice", "word_search"),
        ("word_search", PLAIN, "voice", "none"),
        ("word_search", SHORT_QUOTE, "voice", "none"),  # under the drafting lane's twelve characters
        ("word_search", 'Strike "the attached exhibit list" wherever it appears.', "voice", "word_search"),
        (None, 'Strike "the attached exhibit list" wherever it appears.', "voice", "word_search"),
        ("written", 'Never write "see the index attached hereto" again.', "voice", "written"),
        ("layout", LAYOUT, "format", "layout"),
        ("layout", LAYOUT, "voice", "none"),
        ("layout", PLAIN, "format", "none"),
        ("layout", "One blank line before the caption.", "format", "layout"),  # code applies it
        ("exhibits", EXHIBIT, "voice", "exhibits"),
        ("exhibits", INDEX, "voice", "none"),
        ("exhibits", "Serve the exhibits with an index.", "voice", "none"),
        (None, PLAIN, "voice", "written"),
        (None, PLAIN, "format", "written"),
        (None, INDEX, "voice", "none"),
        (None, "Every response carries a verification page.", "voice", "none"),
        (None, QUOTED, "voice", "word_search"),
        (None, SHORT_QUOTE, "voice", "written"),
        (None, EXHIBIT, "voice", "exhibits"),
        (None, LAYOUT, "format", "layout"),
        (None, LAYOUT, "voice", "written"),
        (None, "One blank line before the caption.", "format", "layout"),
        ("none", PLAIN, "voice", "none"),
        ("none", INDEX, "format", "none"),
    ],
)  # fmt: skip
def test_each_kind_is_kept_or_demoted(kind, text, prop, stored):
    assert wording_rules.kind_checked(kind, text, prop) == stored


@pytest.mark.parametrize(
    ("kind", "text"),
    [
        ("Written", PLAIN),
        ("", PLAIN),
        (3, PLAIN),
        (["written"], PLAIN),
        ("written", None),
        ("exhibits", 42),
        ("word_search", {"text": QUOTED}),
    ],
)
def test_hostile_inputs_store_none_or_the_plain_kind(kind, text):
    got = wording_rules.kind_checked(kind, text, "voice")
    assert got in wording_rules_store.RULE_KINDS
    if kind != "written":
        assert got == "none"


@pytest.mark.parametrize(
    "text",
    [
        "Include a privilege log with every production response.",
        "Attach a chart of the treatment dates.",
        "Add a summary of the injuries at the top.",
        "Append an appendix of the authorities cited.",
        "Include a certificate of service.",
        "Enclose a cover letter to opposing counsel.",
        "Attach all attachments named in the response.",
        "Serve the exhibits with an index.",
        "Attach exhibits plus an index.",
    ],
)
@pytest.mark.parametrize("kind", [None, "written", "judgment", "exhibits"])
def test_a_rule_asking_for_any_made_thing_is_none(kind, text):
    """Review 2026-12-04: anything a rule asks a job to make or attach, named
    on no list, is a thing no drafter's words make."""
    assert wording_rules.kind_checked(kind, text, "voice") == "none"


@pytest.mark.parametrize(
    "text",
    [
        "Add the privacy objection when a request asks for billing records.",
        "Include the compilation statement in every answer that refers to records.",
        "Add the standard reservation of rights at the end of each response.",
        "Never add documents the request does not ask for.",
        "Do not include a cover letter.",
        "Give only what is asked; don't attach anything else.",
    ],
)
def test_words_of_the_response_or_a_forbidden_verb_are_the_drafters(text):
    """Replay 2026-12-04: "add"/"include" alone read 13 of a firm's 51 rules as
    none, and a none rule stops every job it reaches. Words the response itself
    carries, and a verb the rule forbids, ask for nothing made."""
    assert wording_rules.kind_checked(None, text, "voice") == "written"


@pytest.mark.parametrize("kind", [None, "word_search", "written"])
def test_a_quote_after_a_made_thing_verb_is_not_words_to_find(kind):
    text = 'Include a page headed "Verification of Responses" signed by the client.'
    assert wording_rules.kind_checked(kind, text, "voice") == "none"


@pytest.mark.parametrize(
    ("text", "stored"),
    [
        ('Always say "subject to and without waiving" first.', "written"),
        ('Replace "pursuant to the statute" with "under the statute" everywhere.', "word_search"),
        ('Do not use "at this point in time" anywhere.', "word_search"),
        ('Include "Plaintiff reserves the right to supplement." at the end.', "written"),
    ],
)
def test_a_quote_is_words_to_find_only_beside_a_finding_verb(text, stored):
    assert wording_rules.kind_checked(None, text, "voice") == stored


@pytest.mark.parametrize(
    "text",
    [
        "Use 12-point Times New Roman and attach a proof of service.",
        "Discovery sets should be double spaced and attach a proof of service.",
        "Discovery sets should be double spaced. Attach a proof of service.",
    ],
)
@pytest.mark.parametrize("kind", [None, "layout"])
def test_a_format_rule_that_also_asks_for_a_made_thing_is_none(kind, text):
    assert wording_rules.kind_checked(kind, text, "format") == "none"


@pytest.mark.parametrize(
    "text",
    [
        "Signature block should read Attorneys for Plaintiff.",
        "Don't put responses in a table.",
        "Make sure each answer is complete.",
        "The reattached copy is fine.",
        "Captioned photos only.",
    ],
)
def test_a_made_thing_named_without_a_made_thing_verb_is_the_drafters(text):
    assert wording_rules.kind_checked(None, text, "voice") == "written"


def test_the_quoted_passage_is_the_drafting_lanes():
    lane = Path(__file__).resolve().parents[2] / "runners/jobs/jobs/drafting/rulebook/reading.py"
    (line,) = [x for x in lane.read_text("utf-8").splitlines() if x.startswith("_QUOTED = ")]
    pattern = re.search(r're\.compile\(r"(.*)"\)$', line).group(1)
    assert wording_rules._QUOTED.pattern == pattern.replace('\\"', '"').replace('"', '\\"')


# ---- the record --------------------------------------------------------------------------------
def test_reach_fields_stores_the_checked_kind():
    out, errors = wording_rules.reach_fields(
        {"doc_kinds": ["discovery_response"], "kind": "written", "text": INDEX}, "adj", "voice"
    )
    assert errors == [] and out["kind"] == "none"
    out, errors = wording_rules.reach_fields({"doc_kinds": ["memo"], "text": PLAIN}, "adj", "voice")
    assert errors == [] and "kind" not in out


@pytest.mark.parametrize(
    ("item", "needle"),
    [
        ({"doc_kinds": ["memo"], "kind": "sometimes"}, "kind: must be one of"),
        ({"doc_kinds": ["memo"], "kind": 1}, "kind: must be one of"),
        ({"kind": "written"}, "must name its doc_kinds"),
    ],
)
def test_a_kind_out_of_shape_is_refused(item, needle):
    out, errors = wording_rules.reach_fields(item, "adj", "voice")
    assert "kind" not in out and any(needle in e for e in errors), errors


def test_with_kind_sorts_only_a_firm_rule_with_doc_kinds_switched_on(tmp_path, monkeypatch):
    lane = {"text": INDEX, "doc_kinds": ["discovery_response"]}
    _seat(tmp_path, monkeypatch, on=False)
    assert wording_rules.with_kind("work_product", lane, "voice") == lane
    _seat(tmp_path, monkeypatch, on=True)
    assert wording_rules.with_kind("work_product", lane, "voice")["kind"] == "none"
    assert (
        wording_rules.with_kind("work_product", {**lane, "kind": "written"}, "voice")["kind"]
        == "none"
    )
    memo = {"text": PLAIN, "doc_kinds": ["memo"]}
    assert wording_rules.with_kind("work_product", memo, "voice")["kind"] == "written"
    assert wording_rules.with_kind("outbound_client", lane, "voice") == lane
    assert wording_rules.with_kind("work_product", {"text": INDEX}, "voice") == {"text": INDEX}


@pytest.mark.parametrize("kind", [None, *wording_rules_store.RULE_KINDS, "bogus"])
@pytest.mark.parametrize(
    ("text", "prop"),
    [(PLAIN, "voice"), (INDEX, "voice"), (QUOTED, "voice"), (EXHIBIT, "voice"), (LAYOUT, "format")],
)
def test_sorting_twice_is_sorting_once(kind, text, prop):
    """The applier re-checks the kind the intake stored: it must not move."""
    once = wording_rules.kind_checked(kind, text, prop)
    assert wording_rules.kind_checked(once, text, prop) == once


def _intake_run(tmp_path, adj: dict):
    intake, s3, spool = make_intake(tmp_path, classes=("work_product",))
    intake.process_run(build_run(spool, output_class="work_product", adjustment=adjustment(**adj)))
    return _result(spool), s3


@pytest.mark.parametrize(
    ("text", "stored"), [(PLAIN, "written"), (INDEX, "none"), (EXHIBIT, "exhibits")]
)
def test_the_intake_sorts_a_rule_named_with_no_kind_switched_on(
    tmp_path, monkeypatch, text, stored
):
    _seat(tmp_path, monkeypatch, on=True)
    result, s3 = _intake_run(tmp_path, {"text": text, "doc_kinds": ["discovery_response"]})
    assert result["status"] == STATUS_INSTALLED, result
    (got,) = json.loads(s3.objects[KEY])["classes"]["work_product"]["voice"]["adjustments"]
    assert got["kind"] == stored


def test_the_intake_stores_the_kind_code_leaves(tmp_path, monkeypatch):
    _seat(tmp_path, monkeypatch, on=True)
    result, s3 = _intake_run(
        tmp_path, {"text": INDEX, "doc_kinds": ["discovery_response"], "kind": "written"}
    )
    assert result["status"] == STATUS_INSTALLED, result
    (stored,) = json.loads(s3.objects[KEY])["classes"]["work_product"]["voice"]["adjustments"]
    assert stored["kind"] == "none"


def test_the_intake_off_installs_a_rule_with_no_kind_as_before(tmp_path, monkeypatch):
    _seat(tmp_path, monkeypatch, on=False)
    result, s3 = _intake_run(tmp_path, {"text": PLAIN, "doc_kinds": ["discovery_response"]})
    assert result["status"] == STATUS_INSTALLED, result
    (stored,) = json.loads(s3.objects[KEY])["classes"]["work_product"]["voice"]["adjustments"]
    assert "kind" not in stored


# ---- the file ----------------------------------------------------------------------------------
def test_the_applier_writes_the_kind_to_wording_json_and_not_the_md(tmp_path, monkeypatch):
    rule = _adj(text=PLAIN, doc_kinds=["discovery_response"], kind="judgment")
    result, spec_dir = _install(tmp_path, monkeypatch, [rule])
    assert result.applied
    store = wording_rules_store.read(spec_dir)
    assert store.status == wording_rules_store.OK
    (got,) = store.rules
    assert got["kind"] == "judgment"
    plain = tmp_path / "plain"
    plain.mkdir()
    _install(plain, monkeypatch, [_adj(text=PLAIN, doc_kinds=["discovery_response"])])
    md = "classes/work_product/voice.md"
    assert (spec_dir / md).read_bytes() == (plain / "specs" / md).read_bytes()
    assert b"judgment" not in (spec_dir / md).read_bytes()


def test_the_applier_demotes_an_installed_kind_its_words_do_not_bear(tmp_path, monkeypatch):
    rule = _adj(text=INDEX, doc_kinds=["discovery_response"], kind="written")
    _result_, spec_dir = _install(tmp_path, monkeypatch, [rule])
    (got,) = wording_rules_store.read(spec_dir).rules
    assert got["kind"] == "none"


def test_a_rule_with_no_kind_writes_no_kind(tmp_path, monkeypatch):
    _install_result, spec_dir = _install(
        tmp_path, monkeypatch, [_adj(text=PLAIN, doc_kinds=["memo"])]
    )
    (got,) = wording_rules_store.read(spec_dir).rules
    assert "kind" not in got


@pytest.mark.parametrize("kind", [*wording_rules_store.RULE_KINDS])
def test_the_store_reads_every_kind(kind):
    rule = {"rule_id": "r1", "text": "t", "wording": ["t"], "doc_kinds": ["memo"], "kind": kind}
    assert wording_rules_store._rule_problems(rule) == []


@pytest.mark.parametrize("kind", ["", "None", "sometimes", 0, None, ["none"]])
def test_the_store_refuses_a_kind_outside_the_list(kind):
    rule = {"rule_id": "r1", "text": "t", "wording": ["t"], "doc_kinds": ["memo"], "kind": kind}
    assert wording_rules_store._rule_problems(rule) == ["rule r1 names no known kind of rule"]


# ---- the agent's path --------------------------------------------------------------------------
def _args(**subject):
    base = {"output_class": "work_product", "property": "voice"}
    return {"scope": "firm_adjust", "subject": {**base, **subject}}


def test_the_propose_tool_offers_the_closed_list():
    from tests.conftest import load_plugin

    plugin = load_plugin("hermes-smd-establishment")
    kind = plugin._PROPOSE_SCHEMA["properties"]["subject"]["properties"]["kind"]
    assert kind["enum"] == [*wording_rules_store.RULE_KINDS, None]


def test_the_broker_gets_the_kind_only_with_a_reach():
    entry = {"own_text": "For discovery responses: answer plainly.", "sender": "a@firm.example"}
    on = rule_reach.subject_for_broker(
        _args(doc_kinds=["discovery_response"], kind="written"), entry, None, True
    )
    assert on["kind"] == "written"
    off = rule_reach.subject_for_broker(
        _args(doc_kinds=["discovery_response"], kind="written"), entry, None, False
    )
    assert off["kind"] == "written"
    assert "kind" not in rule_reach.subject_for_broker(_args(kind="written"), entry, None, True)
    bogus = rule_reach.subject_for_broker(
        _args(doc_kinds=["discovery_response"], kind="sometimes"), entry, None, True
    )
    assert "kind" not in bogus
    other = {"scope": "firm_adjust", "subject": {"output_class": "outbound_client", "kind": "none"}}
    assert "kind" not in rule_reach.subject_for_broker(other, entry, None, True)


def test_the_gate_never_asks_the_model_for_a_kind():
    entry = {"own_text": "For discovery responses: answer plainly.", "sender": "a@firm.example"}
    for on in (True, False):
        assert rule_reach.gate(_args(doc_kinds=["discovery_response"]), entry, None, on) is None
