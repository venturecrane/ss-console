"""The stop before spend for a set carrying a rule no code can apply (plan
2026-12-01, "The design", C; Example 5; Named risks 5 and 6).

Written BEFORE the feature, as its answer key: the builder makes these pass.
A short list in the firm file names rules nothing can apply yet (today: the
firm's "exhibits with every production response"). A response task whose served
set carries one stops before anything is paid: failed, the firm told nothing
new, SMD finishes it by hand, as those sets finish today. The WHOLE task stops,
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
from drafting_testkit import make_inputs
from tasks import task_notes
from tasks.drafting import endings, firm, outcome

from bin.lib import work_health_drafting as triage

#: The failed task's reason code. THE BUILDER MAY RENAME IT: change only this line.
REASON = "rule_uncoded"

RULE = "r-exhibits-every-production"  # the rule no code applies (invented id)
PROD, SPECIAL = "requests_for_production", "special_interrogatories"


def _no_code(rule_id: str = RULE, set_types: tuple[str, ...] = (PROD,)) -> dict[str, Any]:
    """The firm file's list of rules nothing can apply, and the set types each
    rides on, as drafting-firm.yaml carries it. THE BUILDER MAY MOVE OR RESHAPE
    IT: change only this function (and the firm file schema and the
    work-kind-inputs-accepted.yaml registry that accept it)."""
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


def _stopped(v: Any, client: Any, seat: Any) -> None:
    """Failed with the reason code, before anything was paid or filed."""
    assert v.outcome == "failed", (v.stage, v.reason)
    assert outcome.REASON.match(v.reason) and v.reason.startswith(f"{REASON}: "), v.reason
    assert client.calls == [], [json.dumps(c.get("system"))[:60] for c in client.calls]  # no model call
    assert v.dollars == 0
    assert not [s for s in seat.sent if str(s["name"]).endswith(".docx")]  # nothing filed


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
    """The stop-before-spend page line (``task_notes.DRAFTING_NEXT``), short and plain."""
    line = task_notes.DRAFTING_NEXT.get(REASON, "")
    assert line and len(line) <= 100


def _validate(root: Path, **over: Any) -> list[str]:
    """The problems ``firm.validate`` finds in the drafting-firm.yaml the kind would read."""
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
