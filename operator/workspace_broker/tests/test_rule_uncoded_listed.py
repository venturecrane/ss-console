"""An installed rule the seat sorted as one no code applies is listed for SMD (2026-12-03).

The list of rules waiting on code was the firm file's ``rules_without_code``,
kept by hand. Now the install a broker observes reads the rule's stored kind,
and a rule of kind ``none`` or ``exhibits`` is owed to SMD once as ``rule_uncoded``, keyed on
the email that stated it, and shown by the hourly triage as ours to build.
Every value is invented.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_rule_record_by_smd as rr
from test_rule_owed_close import specs  # noqa: F401 - specs is a pytest fixture used by name

from workspace_broker import rule_owed_close, rule_store_read, smd_owed


def _wording(root: Path, rules: list[dict]) -> None:
    """``wording.json`` as the applier writes it, vouched by its manifest, and a
    voice body carrying each rule's adjustment line."""
    lines = ["Write plainly.", "", "## Adjustments", ""]
    lines += [f"- [rule {r['rule_id']}] (instructed by {rr.ATTORNEY}, 2026-12-01): words" for r in rules]
    body = ("\n".join(lines) + "\n").encode()
    rel = "classes/work_product/voice.md"
    (root / rel).parent.mkdir(parents=True, exist_ok=True)
    (root / rel).write_bytes(body)
    blob = json.dumps({"rules": rules}).encode()
    (root / rule_store_read.WORDING_REL).write_bytes(blob)
    manifest = {
        "specs": {rel: {"class": "work_product", "property": "voice", "sha256": hashlib.sha256(body).hexdigest()}},
        "wordings": {rule_store_read.WORDING_REL: {"sha256": hashlib.sha256(blob).hexdigest()}},
    }
    (root / "manifest.json").write_text(json.dumps(manifest))


def _uncoded(broker) -> list[dict]:
    return [r for r in smd_owed.open_items(broker.audit_db_path)["owed"] if r["kind"] == smd_owed.KIND_UNCODED]


def _rule(rule_id: str, **over) -> dict:
    return {"rule_id": rule_id, "text": "t", "wording": ["t"], "doc_kinds": ["discovery_response"], **over}


def test_an_install_of_a_kind_none_rule_lists_it_once_on_its_email(tmp_path: Path, specs: Path) -> None:
    broker, _ = rr._seat(tmp_path)
    out = rr._record(broker)
    _wording(specs, [_rule(out["proposal_id"], kind="none")])
    rr._installed(broker, out)  # the probe observes the install (rule_owed_close.on_installed)
    rr._installed(broker, out)  # observed again: listed once
    (item,) = _uncoded(broker)
    assert item["detail"] == (
        f"rule {out['proposal_id']} installed as kind none on discovery_response: no code applies it yet; "
        "a discovery response job it covers stops before any spend"
    )
    assert rule_owed_close.norm_ref(item["request_ref"]) == rule_owed_close.norm_ref(
        rule_owed_close.proposal_ref(broker.audit_db_path, out["proposal_id"])
    )
    assert item["request_ref"]


def test_an_exhibits_rule_is_listed_saying_where_it_stops(tmp_path: Path, specs: Path) -> None:
    """Review 2026-12-04: an ``exhibits`` rule stops a production-request job
    while the exhibit build is off; it is listed, its line saying so."""
    broker, _ = rr._seat(tmp_path)
    out = rr._record(broker)
    _wording(specs, [_rule(out["proposal_id"], kind="exhibits")])
    rr._installed(broker, out)
    (item,) = _uncoded(broker)
    assert item["detail"].endswith(
        "only the exhibit build applies it; a discovery response job it covers stops before any spend, "
        "except requests for production while the exhibit build is on"
    )


@pytest.mark.parametrize(
    ("kind", "doc_kinds", "stops"),
    [
        ("none", ["memo"], "no code applies it yet; no job stops for it"),
        (
            "none",
            ["discovery_response", "memo"],
            "a discovery response job it covers stops before any spend; a job on memo does not stop",
        ),
        ("exhibits", ["mediation_brief"], "only the exhibit build applies it; no job stops for it"),
    ],
)
def test_the_line_says_a_job_stops_only_where_one_does(kind, doc_kinds, stops) -> None:
    """Review 2026-12-04: the line named a discovery response stop for every rule."""
    detail = rule_owed_close.uncoded_detail("0badc0de", kind, doc_kinds)
    assert detail.endswith(stops) and detail.startswith(f"rule 0badc0de installed as kind {kind} on ")
    assert ("discovery" in detail) == ("discovery_response" in doc_kinds)


@pytest.mark.parametrize("kind", ["written", "word_search", "layout", "judgment", None])
def test_a_rule_code_applies_or_with_no_stored_kind_is_not_listed(tmp_path: Path, specs: Path, kind) -> None:
    broker, _ = rr._seat(tmp_path)
    out = rr._record(broker)
    _wording(specs, [_rule(out["proposal_id"], **({"kind": kind} if kind else {}))])
    rr._installed(broker, out)
    assert _uncoded(broker) == []


def test_another_rules_kind_never_lists_this_one(tmp_path: Path, specs: Path) -> None:
    broker, _ = rr._seat(tmp_path)
    out = rr._record(broker)
    _wording(specs, [_rule(out["proposal_id"], kind="written"), _rule("0badc0de", kind="none")])
    rr._installed(broker, out)
    assert _uncoded(broker) == []


def test_a_store_that_cannot_vouch_lists_nothing_and_never_raises(tmp_path: Path, specs: Path) -> None:
    broker, _ = rr._seat(tmp_path)
    out = rr._record(broker)
    _wording(specs, [_rule(out["proposal_id"], kind="none")])
    (specs / rule_store_read.WORDING_REL).write_text('{"rules": []}')  # its digest no longer matches
    assert rule_owed_close.owe_uncoded(broker, out["proposal_id"]) is False
    assert _uncoded(broker) == []


def test_the_item_is_smds_own_task_and_pages_nobody() -> None:
    assert smd_owed.KIND_UNCODED in smd_owed.INTERNAL_KINDS
    row = smd_owed.alert_row(smd_owed.KIND_UNCODED, "o1", "ref", "rule 0badc0de installed as kind none")
    assert json.loads(row["metadata"])["kind"] == "rule_uncoded"
