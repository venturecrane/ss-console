"""A stored rule naming a kind this release does not know never refuses the firm's rules (2026-12-23).

A newer release can store a rule for a kind an older one does not know. The applier checks every rule already in
the vault's output-classes document on every install and refused the whole document on one failure, so a rollback to
the older release refused every rule install on the seat. Now, on the stored (read) path:

* a well-formed kind this release does not know (``wording_rules_store.KIND_SLUG``) is kept, with the rule's kinds
  exactly as stored, and the rule applies to no document this release makes;
* a kind shaped like no kind still refuses the whole document, and the seat keeps its last good install;
* a new rule (the intake) must still name a kind this release knows.

``site_survey_report`` is invented and appears in no production code. Every value is made up.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import re
from pathlib import Path
from typing import Any

import pytest

from establish_intake.intake import EstablishIntake
from shared import layout_reach, wording_rules, wording_rules_store
from spec_applier import stored_kinds
from spec_applier.applier import SCHEMA_VERSION, apply, parse_and_verify, render_spec
from tests.test_establish_intake_firm_adjust import (
    KEY,
    FakeS3,
    _result,
    adjustment,
    build_run,
    make_intake,
)

UNKNOWN = "site_survey_report"
WHO = "admin@firm.example"


def _adj(rid: str, text: str, kinds: Any = None) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": rid,
        "text": text,
        "instructed_by": WHO,
        "at": "2026-12-01T00:00:00Z",
    }
    return row | ({"doc_kinds": kinds} if kinds is not None else {})


KNOWN_A = _adj("0000000a", "Number every paragraph.", ["memo", "mediation_brief"])
KNOWN_B = _adj("0000000b", "Say plaintiff, never claimant.", ["discovery_response"])
UNSCOPED = _adj("0000000c", "Write plainly.")
ONLY_UNKNOWN = _adj("0000000d", "Shade the survey table.", [UNKNOWN])
MIXED = _adj("0000000e", "Bold each heading.", [UNKNOWN, "memo"])


def _doc(adjustments: list[dict[str, Any]], output_class: str = wording_rules.RULE_CLASS) -> bytes:
    classes = {output_class: {"voice": {"adjustments": adjustments}}}
    return json.dumps({"schema_version": SCHEMA_VERSION, "classes": classes}).encode()


def _install(tmp_path: Path, name: str, adjustments: list[dict[str, Any]]):  # type: ignore[no-untyped-def]
    blob = _doc(adjustments)

    class S3:
        def get_object(self, **_k: Any) -> dict[str, Any]:
            return {"Body": io.BytesIO(blob)}

    spec_dir = tmp_path / name
    return apply(s3_client=S3(), bucket="b", slug="s", spec_dir=spec_dir), spec_dir


def _voice(spec_dir: Path) -> bytes:
    (path,) = list(spec_dir.rglob("voice.md"))
    return path.read_bytes()


def _stored_rules(spec_dir: Path) -> list[dict[str, Any]]:
    return json.loads((spec_dir / wording_rules_store.WORDING_REL).read_text("utf-8"))["rules"]


def _known_rules(spec_dir: Path) -> list[dict[str, Any]]:
    return [r for r in _stored_rules(spec_dir) if not wording_rules.unknown_kinds(r["doc_kinds"])]


def test_the_test_kind_is_one_this_release_does_not_know_and_is_well_formed() -> None:
    assert UNKNOWN not in wording_rules_store.KINDS
    assert wording_rules_store.KIND_SLUG.match(UNKNOWN)


def test_a_document_with_an_unknown_kind_rule_beside_known_ones_installs_and_the_known_ones_are_unchanged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """FALSIFIER: on main this document is REJECTED, and the seat installs no rule of the firm's from then on."""
    today, today_dir = _install(tmp_path, "today", [KNOWN_A, UNSCOPED, KNOWN_B])
    with caplog.at_level(logging.WARNING):
        got, got_dir = _install(tmp_path, "got", [KNOWN_A, ONLY_UNKNOWN, UNSCOPED, KNOWN_B])
    assert today.applied and got.applied, got.reasons
    assert _voice(got_dir) == _voice(
        today_dir
    )  # the chat's file, byte for byte: the unknown-only rule not said
    assert _known_rules(got_dir) == _known_rules(today_dir)
    assert got.metadata["unknown_kind_rules"] == 1 and today.metadata["unknown_kind_rules"] == 0
    assert "0000000d" in caplog.text and "kind this release does not know" in caplog.text


def test_the_unknown_kind_rule_is_kept_as_stored_and_selected_by_nobody(tmp_path: Path) -> None:
    result, spec_dir = _install(tmp_path, "s", [KNOWN_A, ONLY_UNKNOWN])
    assert result.applied
    store = wording_rules_store.read(spec_dir)
    assert store.status == wording_rules_store.OK
    (kept,) = [r for r in store.rules if r["rule_id"] == "0000000d"]
    assert kept["doc_kinds"] == [UNKNOWN] and kept["wording"] == ["Shade the survey table."]
    for kind in wording_rules_store.KINDS:
        assert "0000000d" not in [
            r["rule_id"] for r in wording_rules_store.applicable(store.rules, kind)
        ]


def test_moving_forward_again_loses_nothing(tmp_path: Path) -> None:
    """The vault document is the applier's input only: an intake appending a new rule on this release writes the
    stored unknown-kind rules back byte for byte, kinds and their order included."""
    stored = [MIXED, ONLY_UNKNOWN]
    before = json.loads(_doc(stored))["classes"][wording_rules.RULE_CLASS]["voice"]["adjustments"]
    vault = json.dumps({"schema_version": SCHEMA_VERSION, "classes": {"outbound_client": {"voice": {
        "adjustments": before}}}}).encode()  # fmt: skip
    intake, s3, spool = make_intake(tmp_path, s3=FakeS3({KEY: vault}))
    intake.process_run(build_run(spool, adjustment=adjustment(id="0000000f")))
    assert _result(spool)["status"] == "installed", _result(spool)
    after = json.loads(s3.objects[KEY])["classes"]["outbound_client"]["voice"]["adjustments"]
    assert [json.dumps(a, sort_keys=True) for a in after[:2]] == [
        json.dumps(a, sort_keys=True) for a in before
    ]
    out, errors = wording_rules.reach_fields(MIXED, "adj", stored=True)
    assert errors == [] and out["doc_kinds"] == [UNKNOWN, "memo"]  # as stored, not reordered


def test_known_kinds_are_put_in_the_registrys_order_as_before() -> None:
    out, errors = wording_rules.reach_fields(
        {"doc_kinds": ["memo", "mediation_brief"]}, "adj", stored=True
    )
    assert errors == [] and out["doc_kinds"] == ["mediation_brief", "memo"]
    new, new_errors = wording_rules.reach_fields({"doc_kinds": ["memo", "mediation_brief"]}, "adj")
    assert new_errors == [] and new == out


def test_a_rule_naming_an_unknown_kind_and_a_known_one_still_applies_to_the_known_one(
    tmp_path: Path,
) -> None:
    """A variation the fix was not built from: one rule, both kinds. The known kind still applies (the chat's file
    says it, the store selects it for memos); the unknown kind is kept and applies to nothing."""
    result, spec_dir = _install(tmp_path, "s", [MIXED])
    assert result.applied and result.metadata["unknown_kind_rules"] == 1
    assert "Bold each heading." in _voice(spec_dir).decode()
    store = wording_rules_store.read(spec_dir)
    (rule,) = store.rules
    assert rule["doc_kinds"] == [UNKNOWN, "memo"]
    assert [r["rule_id"] for r in wording_rules_store.applicable(store.rules, "memo")] == [
        "0000000e"
    ]
    assert wording_rules_store.applicable(store.rules, "mediation_brief") == []


MALFORMED = ["Site Survey", "9report", "", "x" * 41, 7, None]


@pytest.mark.parametrize("bad", MALFORMED)
def test_a_malformed_kind_still_refuses_the_whole_document(bad: Any) -> None:
    """No release's intake writes a kind shaped like no kind, so one means the document is damaged: refused, as on
    main, never one rule left out (that would drop a rule the firm was told is in effect, with nobody told)."""
    specs, errors = parse_and_verify(_doc([KNOWN_A, _adj("0000000f", "Anything.", [bad]), KNOWN_B]))
    assert not specs and errors


def test_a_refused_document_never_prunes_or_deletes_an_installed_file(tmp_path: Path) -> None:
    """The seat keeps its last good install. FALSIFIER: a malformed rule dropped on its own left the property empty,
    and the install pruned its file, so a rule in effect stopped applying."""
    good, spec_dir = _install(tmp_path, "s", [KNOWN_A])
    assert good.applied
    before = {p.relative_to(spec_dir): p.read_bytes() for p in spec_dir.rglob("*") if p.is_file()}
    blob = _doc([_adj("0000000a", KNOWN_A["text"], ["Site Survey"])])

    class S3:
        def get_object(self, **_k: Any) -> dict[str, Any]:
            return {"Body": io.BytesIO(blob)}

    refused = apply(s3_client=S3(), bucket="b", slug="s", spec_dir=spec_dir)
    assert not refused.applied and refused.reasons and not refused.pruned
    after = {p.relative_to(spec_dir): p.read_bytes() for p in spec_dir.rglob("*") if p.is_file()}
    assert after == before


def test_the_seat_prints_a_coded_line_when_it_keeps_such_rules(tmp_path: Path) -> None:
    result, _dir = _install(tmp_path, "s", [KNOWN_A, ONLY_UNKNOWN, MIXED])
    assert stored_kinds.coded_line(result.metadata) == "spec_applier_unknown_kind_rules count=2"
    plain, _dir2 = _install(tmp_path, "p", [KNOWN_A])
    assert stored_kinds.coded_line(plain.metadata) is None


@pytest.mark.parametrize("reach_on", [False, True])
def test_a_layout_rule_only_for_unknown_kinds_is_laid_on_nothing_on_or_off(reach_on: bool) -> None:
    """FALSIFIER: with the seat's wording-rules switch off, layout compiles every rule for every document, so an
    unknown-kind format rule would have been laid on all of them."""
    words = "Two blank lines before the court name."
    unscoped = layout_reach.compile_adjustments([_adj("0000000d", words)], reach_on)
    assert unscoped["rules"] and unscoped["rules"][0].get("compiled")  # the words do compile
    only = layout_reach.compile_adjustments([_adj("0000000d", words, [UNKNOWN])], reach_on)
    assert only["rules"] == []


def test_every_other_fault_still_refuses_the_whole_document() -> None:
    """No partial adoption stays for every other fault: an empty or repeated kinds list, a bad id, a broken text."""
    for bad in (
        _adj("0000000f", "Anything.", []),
        _adj("0000000f", "Anything.", ["memo", "memo"]),
        _adj("0000000f", "Anything.", "memo"),
        _adj("NOTHEX", "Anything.", ["memo"]),
        _adj("0000000f", "Two\nlines.", ["memo"]),
    ):
        specs, errors = parse_and_verify(_doc([KNOWN_A, bad]))
        assert not specs and errors, bad


def test_a_new_rule_must_still_name_a_known_kind() -> None:
    """The write path is unchanged: the intake refuses a kind this release does not know."""
    _out, errors = wording_rules.reach_fields({"doc_kinds": [UNKNOWN]}, "adjustment")
    assert errors and "doc_kinds" in errors[0]
    text = ONLY_UNKNOWN["text"]
    record, problems = EstablishIntake._verify_adjustment(
        {**ONLY_UNKNOWN, "sha256": hashlib.sha256(text.encode()).hexdigest()}
    )
    assert record is None and any("doc_kinds" in p for p in problems)


def test_the_intake_measures_what_the_applier_renders() -> None:
    """The intake's byte ceiling renders stored rows with the applier's function: an unknown-only rule is left out of
    both, so the two never disagree."""
    assert render_spec("", [KNOWN_A, ONLY_UNKNOWN]) == render_spec("", [KNOWN_A])
    assert render_spec("", [ONLY_UNKNOWN]) == ""


def test_the_seat_process_prints_the_coded_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from spec_applier import __main__ as seat

    result, _dir = _install(tmp_path, "s", [ONLY_UNKNOWN])
    seat._say_kinds(result)
    assert capsys.readouterr().out == "spec_applier_unknown_kind_rules count=1\n"


# ---- byte identity: a document of known kinds installs exactly as before ------------------
GOLDEN = Path(__file__).parent / "fixtures" / "known_kinds_install_golden"


def test_a_known_kinds_only_document_installs_byte_identical_to_the_code_before(
    tmp_path, monkeypatch
) -> None:
    """The golden was captured from main's code at 9855a8aa1, before this change, from this same document
    (``fixtures/known_kinds_install_source.json``: memo, mediation brief, discovery response, unscoped and layout rules)
    (``installed_at`` is the clock and is the one value set aside). FALSIFIER: any change to how a known-kind rule
    is rendered, stored, compiled or listed changes a byte of one of these files."""
    seat = tmp_path / "customer.yaml"
    seat.write_text("logic_in_code:\n  wording_rules: enforce\n  layout_rules: enforce\n", "utf-8")
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(seat))
    blob = (GOLDEN.parent / "known_kinds_install_source.json").read_bytes()

    class S3:
        def get_object(self, **_k: Any) -> dict[str, Any]:
            return {"Body": io.BytesIO(blob)}

    out = tmp_path / "specs"
    result = apply(s3_client=S3(), bucket="b", slug="s", spec_dir=out)
    assert result.metadata["unknown_kind_rules"] == 0
    want = sorted(p.relative_to(GOLDEN) for p in GOLDEN.rglob("*") if p.is_file())
    assert sorted(p.relative_to(out) for p in out.rglob("*") if p.is_file()) == want
    for rel in want:
        got = (out / rel).read_bytes()
        if rel.name == "manifest.json":
            got = re.sub(rb'"installed_at": "[^"]*"', b'"installed_at": "INSTALLED_AT"', got)
        assert got == (GOLDEN / rel).read_bytes(), rel
