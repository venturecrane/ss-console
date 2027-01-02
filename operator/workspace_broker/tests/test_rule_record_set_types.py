"""A recorded rule's set types, what it replaces, and a rule that cannot stand alone (2026-12-02).

The spec's examples, each a test, on the broker's half: a narrower
restatement of the same words replaces the wider rule (``replaces`` on the
adjustment, the old row stamped so it is never found again); a pointing rule
is given with the sentence it points at, before it; the property's count is net of what is replaced. Every value is invented.
"""

from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_reply_binding as rb
import test_rule_record_by_smd as rr
from test_rule_owed_close import _filler, _store, specs  # noqa: F401 - specs is a pytest fixture used by name

from core.knowledge_base.store_limits import MAX_ADJUSTMENTS
from core.knowledge_base import rule_record, rule_reach, rule_record_verbs
from workspace_broker.establishment import EstablishmentValidationError

RULE = "Never restate the request in full before answering it."
FORM = "form_interrogatories"
PROD = "requests_for_production"
WIDE = rr.SUBJECT
FORM_ONLY = {**rr.SUBJECT, "set_types": [FORM]}
OTHER = "paralegal@firm.example"
BARE = "This should stop at once and for good."
BEFORE = "We object too broadly in every response we serve."


def _seat(tmp_path: Path, *paras: str, **over):
    unique = "<html><body>" + "".join(f"<p>{p}</p>" for p in paras) + "</body></html>"
    return rr._seat(tmp_path, unique=unique, **over)


def _adjustment(broker, run_id: str) -> dict:
    sub = json.loads((broker.establishment.runs_dir / run_id / "submission.json").read_text())
    return sub["adjustment"]


def _installed_rule(broker, **over) -> dict:
    out = rr._record(broker, **over)
    assert out["accepted"] is True, out
    rr._installed(broker, out)
    return out


# -- 1: the set type is stored, and a narrower restatement replaces the wider rule ---


def test_a_form_only_restatement_replaces_the_rule_for_every_set(tmp_path: Path, specs: Path) -> None:
    broker, _ = _seat(tmp_path, f"{RULE} {rr.STOCK}", f"For the form interrogatories only: {RULE}")
    old = _installed_rule(broker)
    _store(specs, [old["proposal_id"]])
    dry = rr._dry(broker, subject=FORM_ONLY)
    assert dry["accepted"] is True, dry
    assert [r["proposal_id"] for r in dry["replaces"]] == [old["proposal_id"]]
    assert dry["replaces"][0]["subject"] == WIDE
    assert dry["adjustments"]["after"] == 1 and dry["adjustments"]["slots_left"] == dry["adjustments"]["cap"] - 1
    out = rr._root(broker, **rr._request(subject=FORM_ONLY, confirm=dry["digest"]))
    assert out["accepted"] is True and out["already_recorded"] is False, out
    adj = _adjustment(broker, out["run_id"])
    assert (
        adj["set_types"] == [FORM]
        and adj["replaces"] == [old["proposal_id"]]
        and adj["doc_kinds"] == ["discovery_response"]
    )
    # Recorded is not installed: the old rule stands until the new one is seen installed.
    assert broker.establishment.pending.get(old["proposal_id"])["replaced_by"] is None
    rr._installed(broker, out)
    row = broker.establishment.pending.get(old["proposal_id"])
    assert row["replaced_by"] == out["proposal_id"] and row["replaced_at"] is not None
    # The replaced row is never found as a duplicate again.
    found = broker.establishment.pending.find_committed_duplicate(
        instructed_by=rr.ATTORNEY, scope="firm_adjust", text=RULE
    )
    assert found["proposal_id"] == out["proposal_id"]


def test_a_root_rejection_leaves_the_old_rule_standing_and_found(tmp_path: Path, specs: Path) -> None:
    broker, _ = _seat(tmp_path, f"{RULE} {rr.STOCK}", f"For the form interrogatories only: {RULE}")
    old = _installed_rule(broker)
    _store(specs, [old["proposal_id"]])
    dry = rr._dry(broker, subject=FORM_ONLY)
    out = rr._root(broker, **rr._request(subject=FORM_ONLY, confirm=dry["digest"]))
    assert out["accepted"] is True, out
    probe = rr._installed(broker, out, status="rejected")
    assert probe["installed_at"] is None, probe
    row = broker.establishment.pending.get(old["proposal_id"])
    assert row["replaced_by"] is None and row["replaced_at"] is None
    found = broker.establishment.pending.find_committed_duplicate(
        instructed_by=rr.ATTORNEY, scope="firm_adjust", text=RULE, exclude=frozenset({out["proposal_id"]})
    )
    assert found["proposal_id"] == old["proposal_id"]


def test_the_set_types_ride_into_the_digest(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path, f"For the form interrogatories and the RFPs: {RULE}")
    one = rr._dry(broker, subject=FORM_ONLY)["digest"]
    two = rr._dry(broker, subject={**WIDE, "set_types": [FORM, PROD]})["digest"]
    assert one != two


def test_set_types_in_another_order_are_the_same_subject(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path, f"For the form interrogatories and the RFPs: {RULE}")
    first = _installed_rule(broker, subject={**WIDE, "set_types": [FORM, PROD]})
    again = rr._record(broker, subject={**WIDE, "set_types": [PROD, FORM]})
    assert again["already_recorded"] is True and again["proposal_id"] == first["proposal_id"]


def test_what_it_replaces_is_read_again_under_the_lock(tmp_path: Path, specs: Path, monkeypatch) -> None:
    """Between the checks and the record another record may replace the same
    rule: the live record refuses rather than replace a set SMD did not read."""
    broker, _ = _seat(tmp_path, f"{RULE} {rr.STOCK}", f"For the form interrogatories only: {RULE}")
    old = _installed_rule(broker)
    _store(specs, [old["proposal_id"]])
    dry = rr._dry(broker, subject=FORM_ONLY)
    real = rule_record_verbs._replacing
    calls = iter([real, lambda *_a: []])
    monkeypatch.setattr(rule_record_verbs, "_replacing", lambda b, p: next(calls)(b, p))
    out = rr._root(broker, **rr._request(subject=FORM_ONLY, confirm=dry["digest"]))
    assert out["accepted"] is False and "changed since the dry run" in out["reason"]
    assert broker.establishment.pending.get(old["proposal_id"])["replaced_by"] is None


# -- 2: the set types a rule may name -------------------------------------------------


def test_set_types_only_ride_with_discovery_responses() -> None:
    base = {"output_class": "work_product", "property": "voice"}
    with pytest.raises(EstablishmentValidationError, match="discovery_response"):
        rule_reach.firm_subject({**base, "doc_kinds": ["memo"], "set_types": [FORM]})
    # Contract (lead, 2026-12-02): propounded sets never take set_types.
    with pytest.raises(EstablishmentValidationError, match="discovery_response"):
        rule_reach.firm_subject({**base, "doc_kinds": ["discovery_set"], "set_types": [FORM]})
    with pytest.raises(EstablishmentValidationError, match="set_types"):
        rule_reach.firm_subject({**base, "doc_kinds": ["discovery_response"], "set_types": ["rogs"]})
    with pytest.raises(EstablishmentValidationError, match="set_types"):
        rule_reach.firm_subject({**base, "doc_kinds": ["discovery_response"], "set_types": []})
    mixed = {**base, "doc_kinds": ["memo", "discovery_response"], "set_types": [PROD, FORM]}
    assert rule_reach.firm_subject(mixed)["set_types"] == [PROD, FORM]


def test_the_same_sentence_for_every_set_is_not_the_narrowed_rule(tmp_path: Path) -> None:
    """Review 2026-12-02: after SMD narrowed a rule to form interrogatories, the
    attorney stating the same sentence for every set was told it was already in
    effect and nothing was recorded. A committed row is a duplicate only at the
    same reach."""
    broker, _ = _seat(tmp_path, f"For the form interrogatories only: {RULE}")
    narrowed = _installed_rule(broker, subject=FORM_ONLY)
    request = {"subject": WIDE, "text": RULE, "instructed_by": rr.ATTORNEY}
    # The same reach is still the duplicate it always was.
    again = broker.establishment.propose({**request, "subject": FORM_ONLY, "source_ref": "msg-3"})
    assert again["already_recorded"] is True and again["proposal_id"] == narrowed["proposal_id"], again
    out = broker.establishment.propose({**request, "source_ref": "msg-2"})
    assert not out.get("already_recorded") and out["proposal_id"] != narrowed["proposal_id"], out
    assert out.get("duplicate_of") is None, out


def test_a_narrowed_record_is_not_handed_the_open_wider_proposal(tmp_path: Path) -> None:
    """Review 2026-12-02: an open proposal is a duplicate only at the same reach."""
    broker, _ = _seat(tmp_path, f"For the form interrogatories only: {RULE}")
    request = {"subject": WIDE, "text": RULE, "instructed_by": rr.ATTORNEY}
    wide = broker.establishment.propose({**request, "source_ref": "msg-1"})
    assert wide.get("duplicate_of") is None, wide
    out = rr._record(broker, subject=FORM_ONLY)
    assert out["accepted"] is True and out["already_recorded"] is False, out
    assert out["proposal_id"] != wide["proposal_id"]
    assert broker.establishment.pending.get(out["proposal_id"])["subject"]["set_types"] == [FORM]
    assert broker.establishment.pending.get(wide["proposal_id"])["consumed_at"] is None


def test_the_broker_set_types_are_the_runners() -> None:
    src = Path(__file__).resolve().parents[2] / "runners" / "tasks" / "tasks" / "drafting" / "set_types.py"
    tree = ast.parse(src.read_text("utf-8"))
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") == "SET_TYPES":
            keys = tuple(ast.literal_eval(k) for k in node.value.keys)  # type: ignore[union-attr]
            break
    else:
        raise AssertionError("SET_TYPES not found in the runner")
    assert rule_reach.SET_TYPES == keys


# -- what is and is not replaced ----------------------------------------------------


def test_the_same_sentence_for_another_attorney_replaces_nothing(tmp_path: Path, specs: Path) -> None:
    broker, _ = _seat(tmp_path, f"For the form interrogatories: {RULE}")
    old = _installed_rule(broker)
    _store(specs, [old["proposal_id"]])
    pending = broker.establishment.pending
    conn = pending._connect()
    with conn:
        conn.execute("UPDATE pending_rules SET instructed_by=? WHERE proposal_id=?", (OTHER, old["proposal_id"]))
    conn.close()
    dry = rr._dry(broker, subject=FORM_ONLY)
    assert dry["accepted"] is True and dry["replaces"] == []


def test_a_wider_restatement_does_not_replace_by_itself(tmp_path: Path, specs: Path) -> None:
    broker, _ = _seat(tmp_path, f"For the form interrogatories and RFPs: {RULE}")
    old = _installed_rule(broker, subject=FORM_ONLY)
    _store(specs, [old["proposal_id"]])
    out = rr._dry(broker, subject={**WIDE, "set_types": [FORM, PROD]})
    assert out["accepted"] is False and old["proposal_id"] in out["reason"]


def test_a_restatement_whose_old_rule_is_not_installed_is_refused(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path, f"For the form interrogatories: {RULE}")
    old = rr._record(broker)
    out = rr._dry(broker, subject=FORM_ONLY)
    assert out["accepted"] is False and old["proposal_id"] in out["reason"] and "not yet installed" in out["reason"]


def test_an_explicit_replace_must_name_an_installed_rule_of_the_property(tmp_path: Path, specs: Path) -> None:
    broker, _ = _seat(tmp_path, f"For the form interrogatories: {RULE}")
    _store(specs, ["0badc0de"])
    out = rr._dry(broker, replaces=["1a2b3c4d"])
    assert out["accepted"] is False and "1a2b3c4d" in out["reason"]
    ok = rr._dry(broker, replaces=["0badc0de"])
    assert ok["accepted"] is True and [r["proposal_id"] for r in ok["replaces"]] == ["0badc0de"]
    assert ok["adjustments"]["after"] == 1
    assert ok["digest"] != rr._dry(broker)["digest"]


def test_an_explicit_replace_of_another_attorneys_rule_is_refused(tmp_path: Path, specs: Path) -> None:
    broker, _ = _seat(tmp_path, f"For the form interrogatories: {RULE}")
    old = _installed_rule(broker)
    _store(specs, [old["proposal_id"]])
    conn = broker.establishment.pending._connect()
    with conn:
        conn.execute("UPDATE pending_rules SET instructed_by=? WHERE proposal_id=?", (OTHER, old["proposal_id"]))
    conn.close()
    out = rr._dry(broker, subject=FORM_ONLY, replaces=[old["proposal_id"]])
    assert out["accepted"] is False and old["proposal_id"] in out["reason"]


# -- 3 and 4: a rule that cannot stand alone ------------------------------------------


def test_a_pointing_rule_with_the_sentence_it_points_at_replaces_the_bare_one(tmp_path: Path, specs: Path) -> None:
    broker, _ = _seat(tmp_path, f"{BEFORE} {BARE} {rr.STOCK}")
    old = _installed_rule(broker, text=BARE)
    _store(specs, [old["proposal_id"]])
    dry = rr._dry(broker, text=[BEFORE, BARE])
    assert dry["accepted"] is True, dry
    assert dry["text"] == f"{BEFORE} {BARE}"
    assert [r["proposal_id"] for r in dry["replaces"]] == [old["proposal_id"]]
    out = rr._root(broker, **rr._request(text=[BEFORE, BARE], confirm=dry["digest"]))
    assert out["accepted"] is True, out
    adj = _adjustment(broker, out["run_id"])
    assert adj["text"] == f"{BEFORE} {BARE}" and adj["refers_to"] == BEFORE
    assert adj["replaces"] == [old["proposal_id"]]
    rr._installed(broker, out)
    assert broker.establishment.pending.get(old["proposal_id"])["replaced_by"] == out["proposal_id"]


def test_the_cli_carries_set_types_pieces_and_replaces(tmp_path: Path, specs: Path, monkeypatch, capsys) -> None:
    broker, _ = _seat(tmp_path, f"{BEFORE} Responses to the RFPs: {BARE}")
    _store(specs, ["0badc0de"])
    monkeypatch.setattr(rule_record, "_call", lambda req, _sock: rr._root(broker, **req))
    args = ["--sender", rr.ATTORNEY, "--message-id", rb.GRAPH_ID, "--text", BEFORE, "--text", BARE]
    args += ["--doc-kinds", "discovery_response", "--set-types", PROD, "--replaces", "0badc0de"]
    args += ["--by", rr.SMD, "--reason", rr.REASON, "--dry-run"]
    assert rule_record.main(args) == 0
    cap = MAX_ADJUSTMENTS
    captured = capsys.readouterr()
    reply = json.loads(captured.out)
    assert reply["subject"]["set_types"] == [PROD] and reply["text"] == f"{BEFORE} {BARE}"
    assert "replaces rule 0badc0de" in captured.err
    assert f"slots left on work_product.voice after this record: {cap - 1} of {cap}" in captured.err


# -- 5: the stored time is the email's ------------------------------------------------


def test_the_adjustment_is_dated_when_the_email_arrived(tmp_path: Path) -> None:
    broker, _ = _seat(tmp_path, RULE, receivedDateTime="2026-12-01T02:10:00Z")
    out = rr._record(broker)
    assert _adjustment(broker, out["run_id"])["at"] == "2026-12-01T02:10:00.000Z"


def test_an_unreadable_received_time_falls_back_to_now(tmp_path: Path) -> None:
    assert rule_record_verbs.stated_at("") == ""
    assert rule_record_verbs.stated_at("yesterday") == ""
    assert rule_record_verbs.stated_at("2026-12-01T02:10:00.1234567Z") == "2026-12-01T02:10:00.123Z"
    assert rule_record_verbs.stated_at("2026-11-30T18:10:00-08:00") == "2026-12-01T02:10:00.000Z"


# -- 6: the limit is net of what is replaced -------------------------------------------


def test_a_full_property_takes_a_restatement_and_refuses_a_new_rule(tmp_path: Path, specs: Path) -> None:
    broker, _ = _seat(tmp_path, f"{RULE} {rr.STOCK}", f"For the form interrogatories only: {RULE}")
    old = _installed_rule(broker)
    cap = MAX_ADJUSTMENTS
    _store(specs, [*_filler(cap - 1), old["proposal_id"]])
    dry = rr._dry(broker, subject=FORM_ONLY)
    assert dry["accepted"] is True and dry["adjustments"]["after"] == cap and dry["adjustments"]["slots_left"] == 0
    assert rr._root(broker, **rr._request(subject=FORM_ONLY, confirm=dry["digest"]))["accepted"] is True
    (tmp_path / "n").mkdir()
    fresh, _ = _seat(tmp_path / "n", f"Number every response in bold type. {rr.STOCK}")
    out = rr._dry(fresh, text="Number every response in bold type.")
    assert out["accepted"] is False and f"{cap + 1} standing rules" in out["reason"]
