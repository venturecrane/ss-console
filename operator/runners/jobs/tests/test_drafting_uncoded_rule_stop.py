"""The stop before spend for a set carrying a rule no code can apply (plan
2026-12-01, "The design", C; Example 5; Named risks 5 and 6).

Written BEFORE the feature, as its answer key: the builder makes these pass.
A short list in the firm file names rules nothing can apply yet (today: the
firm's "exhibits with every production response"). A response job whose served
set carries one stops before anything is paid: failed, the firm told nothing
new, SMD finishes it by hand, as those sets finish today. The WHOLE job stops,
never one set. A firm with no such list is untouched.

Two names the builder may rename (each in ONE place below): ``REASON``, the
reason code (named like ``rule_unchecked`` / ``rule_unplaced`` in
``outcome.REASON_CODES``), and ``_no_code``, where the list lives in
drafting-firm.yaml and its shape. Every id, name and sentence is invented.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from bin.lib import work_health_drafting as triage
from drafting_testkit import make_inputs, make_job, seat_with, standard_docs
from jobs import job_notes
from jobs.drafting import endings, firm, outcome, served
from jobs.drafting.run import DraftingRun
from test_drafting_served import ResponsesClient, _response_doc, _set, _write_served

#: The failed job's reason code. THE BUILDER MAY RENAME IT: change only this line.
REASON = "rule_uncoded"

RULE = "r-exhibits-every-production"  # the rule no code applies (invented id)
OTHER_RULE = "r-plain-objection-words"  # a rule code applies through the wording block
PROD, SPECIAL = "requests_for_production", "special_interrogatories"


def _no_code(rule_id: str = RULE, set_types: tuple[str, ...] = (PROD,)) -> dict[str, Any]:
    """The firm file's list of rules nothing can apply, and the set types each
    rides on, as drafting-firm.yaml carries it. THE BUILDER MAY MOVE OR RESHAPE
    IT: change only this function (and the firm file schema and the
    lane-inputs-accepted.yaml registry that accept it)."""
    return {"rules_without_code": [{"rule_id": rule_id, "set_types": list(set_types)}]}


@pytest.fixture(autouse=True)
def _checker(monkeypatch):
    from test_drafting_review import CHECKER

    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))


@pytest.fixture
def pricing(tmp_path):
    from jobs_testkit import PRICING

    p = tmp_path / "pricing.json"
    p.write_text(json.dumps(PRICING), encoding="utf-8")
    return p


def _frozen(rule_ids: list[str]) -> dict[str, Any]:
    """The job's frozen wording rules, as ``firm_wording.freeze`` leaves them when switched on."""
    rules = [
        {"rule_id": r, "text": f"invented rule {r}", "wording": [f"invented wording of {r}"],
         "doc_kinds": ["discovery_response"], "at": "2026-11-30T17:00:00Z"}
        for r in rule_ids
    ]  # fmt: skip
    return {"kind": "discovery_response", "attorney": None, "reader": None, "rules": rules}


def _run(tmp_path: Path, pricing: Path, sets: list, listed: dict | None, frozen: list[str], client: Any = None):
    make_inputs(tmp_path / "inputs", **(listed or {}))
    jd = make_job(tmp_path / "job", cls="discovery_response")
    doc = json.loads((jd / "job.json").read_text())
    (jd / "job.json").write_text(json.dumps({**doc, "request_text": "Please draft responses to the discovery."}))
    seat = seat_with(standard_docs())
    client = client or ResponsesClient(
        by_label={
            "Responses to Special Interrogatories, Set One": _response_doc(
                "SPECIAL INTERROGATORY", "SPECIAL INTERROGATORIES", 2
            ),
            "Responses to Requests for Production, Set One": _response_doc(
                "REQUEST FOR PRODUCTION", "REQUESTS FOR PRODUCTION", 2
            ),
        }
    )
    r = DraftingRun(jd, inputs_dir=str(tmp_path / "inputs"), pricing=str(pricing), seat_factory=lambda: seat,
                    client=client, log=lambda _m: None, readback_pause=0.0)  # fmt: skip
    (r.data / "facts.json").write_text(json.dumps({"client_names": ["Gamma Example"], "matter_number": "100001"}))
    if frozen:
        (r.data / "wording-rules.json").write_text(json.dumps(_frozen(frozen)))
    _write_served(r.job.job_dir, sets)
    return r, seat, client


def _stopped(v: Any, client: Any, seat: Any) -> None:
    """Failed with the reason code, before anything was paid or filed."""
    assert v.outcome == "failed", (v.stage, v.reason)
    assert outcome.REASON.match(v.reason) and v.reason.startswith(f"{REASON}: "), v.reason
    assert client.calls == [], [json.dumps(c.get("system"))[:60] for c in client.calls]  # no model call
    assert v.dollars == 0
    assert not [s for s in seat.sent if str(s["name"]).endswith(".docx")]  # nothing filed


# ---- Example 5: a production set while the exhibits rule is recorded ---------------------------


def test_a_production_set_carrying_a_rule_with_no_code_stops_before_any_spend(tmp_path, pricing):
    """Example 5. FALSIFIER today: the firm file refuses the list
    (``config_missing``), or, accepted and ignored, the job pays and delivers a
    production response without the rule."""
    r, seat, client = _run(tmp_path, pricing, [_set(PROD, 2, "operator")], _no_code(), [RULE, OTHER_RULE])
    v = r.run()
    _stopped(v, client, seat)
    assert RULE in v.reason  # SMD's card names the rule it must apply by hand
    note = json.loads((r.job.job_dir / served.STOP_NOTE).read_text())
    assert note["code"] == REASON and note["wording_rules"] == _frozen([RULE, OTHER_RULE])


# ---- Named risk 5: a two-set request where only one set carries the rule ------------------------


def test_a_two_set_request_where_one_set_carries_the_rule_stops_the_whole_job(tmp_path, pricing):
    """Named risk 5: no per-set ending is built, so no new sentence reaches the
    firm; the special interrogatory set goes to SMD with the production set.
    FALSIFIER: stop only the production set and the special set is paid and filed."""
    sets_ = [_set(SPECIAL, 2, "operator"), _set(PROD, 2, "operator")]
    r, seat, client = _run(tmp_path, pricing, sets_, _no_code(), [RULE])
    v = r.run()
    _stopped(v, client, seat)
    assert not (r.data / served.OUTCOMES).is_file()  # no set reported filed or being prepared


# ---- a job no listed rule rides on: unaffected ---------------------------------------------------


def test_a_set_the_listed_rule_does_not_ride_on_delivers_as_today(tmp_path, pricing):
    """Example 2's shape: special interrogatories alone, the exhibits rule
    recorded. The rule rides on production sets only, so nothing stops.
    Fails today only because the firm file refuses the list."""
    r, _seat, _client = _run(tmp_path, pricing, [_set(SPECIAL, 2, "operator")], _no_code(), [RULE])
    v = r.run()
    assert v.outcome == "delivered", (v.stage, v.reason)


def test_a_listed_rule_not_in_force_for_this_job_stops_nothing(tmp_path, pricing):
    """A listed rule the job did not freeze (another attorney's, or switched
    off) is not carried by any set here: the production set delivers.
    Fails today only because the firm file refuses the list."""
    r, _seat, _client = _run(tmp_path, pricing, [_set(PROD, 2, "operator")], _no_code(), [OTHER_RULE])
    v = r.run()
    assert v.outcome == "delivered", (v.stage, v.reason)


# ---- Named risk 6: a firm with no rules on file sends the model what it sends today --------------


def _requests(client: Any, root: Path) -> list[str]:
    """Every model request's system and messages, the run's temp dir scrubbed."""
    return [json.dumps([c.get("system"), c.get("messages")], sort_keys=True).replace(str(root), "<tmp>")
            for c in client.calls]  # fmt: skip


def test_a_firm_with_no_list_sends_the_model_the_same_bytes_as_a_firm_whose_list_nothing_carries(tmp_path, pricing):
    """Named risk 6: the hook adds nothing to what a model is asked. Run A has
    no list (every other seat today); run B lists a rule that rides on no set
    it serves. Both deliver and every request is byte-identical. The cross-
    version check is ``test_paid_call_goldens.py`` (drafting), which must stay
    green with no new allowed change. Fails today only because B's list is refused."""
    sets_ = [_set(SPECIAL, 2, "operator"), _set(PROD, 2, "operator")]
    a, _sa, ca = _run(tmp_path / "a", pricing, sets_, None, [OTHER_RULE])
    b, _sb, cb = _run(tmp_path / "b", pricing, sets_, _no_code(RULE, (PROD,)), [OTHER_RULE])
    va, vb = a.run(), b.run()
    assert (va.outcome, vb.outcome) == ("delivered", "delivered"), (va.reason, vb.reason)
    assert ca.calls, "the instrument recorded no request: the stop tests' empty client.calls would be vacuous"
    assert _requests(ca, tmp_path / "a") == _requests(cb, tmp_path / "b")


# ---- the tables the new code must join -----------------------------------------------------------


def test_the_reason_is_a_failed_smd_ending_the_firm_is_told_nothing_about():
    """The endings table: SMD's, failed, and the firm's message for it is empty."""
    assert REASON in outcome.REASON_CODES
    e = endings.ending(REASON)
    assert e.owner == "smd" and e.ends == ("failed",)
    assert endings.FIRM_MESSAGES[e.message] == ""
    assert endings.problems() == []


def test_work_health_puts_it_in_smds_hands_by_hand():
    """Work health's hourly triage: SMD drafts the request by hand, as those sets finish today."""
    assert triage.TRIAGE.get(REASON) == "smd_hand"


def test_smds_page_says_what_to_do_next():
    """The stop-before-spend page line (``job_notes.DRAFTING_NEXT``), short and plain."""
    line = job_notes.DRAFTING_NEXT.get(REASON, "")
    assert line and len(line) <= 100


def _validate(root: Path, **over: Any) -> list[str]:
    """The problems ``firm.validate`` finds in the drafting-firm.yaml the lane would read."""
    import yaml

    make_inputs(root, **over)
    return firm.validate(yaml.safe_load((root / "drafting-firm.yaml").read_text(encoding="utf-8")))


def test_the_firm_file_accepts_the_list_and_refuses_a_malformed_one(tmp_path):
    """The list validates, and a set type outside ``served.SET_TYPES`` is refused."""
    assert _validate(tmp_path / "ok", **_no_code()) == []
    bad = _no_code()
    key = next(iter(bad))
    bad[key][0]["set_types"] = ["not_a_set_type"]
    assert _validate(tmp_path / "bad", **bad), "an unknown set type must be refused"
