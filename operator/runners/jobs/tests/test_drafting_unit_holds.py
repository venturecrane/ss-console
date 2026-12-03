"""A served set whose audit ends unrepaired is held for SMD; the other sets
still compose and deliver (``jobs/drafting/unit_holds.py``).

2026-11-30: one set's audit ended ``audit_unrepaired`` (one DRIFTS finding,
the repair refused) and the whole job failed, so a later set was never
composed. Every value here is invented.
"""

from __future__ import annotations

import pytest

import json
import re

from jobs.drafting import repair_budget, served, unit_holds
from test_drafting_served import ResponsesClient, _response_doc, _response_run, _set, _write_served
from test_drafting_proof_findings import _checker, pricing  # noqa: F401 - pytest fixtures (the checker is autouse)


@pytest.fixture(autouse=True)
def _firm_told(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests read the lines a held set gives the firm: the switch on
    (``served_holds.TELL_FIRM``; off is ``test_drafting_hold_firm_switch.py``)."""
    from jobs.drafting import served_holds

    monkeypatch.setattr(served_holds, "TELL_FIRM", True)


SI = "Responses to Special Interrogatories, Set One"
RFP = "Responses to Requests for Production, Set One"
CLEAN = "- claim | SUPPORTED | cite\nSUPPORTED=1 DRIFTS=0 INVENTED=0 ARITHMETIC=0"


class HoldClient(ResponsesClient):
    """Every audit of a response carrying QUIRK reports a drift; every repair
    returns the flagged sections unchanged, so the drift is never repaired."""

    def _answer(self, params):
        system = json.dumps(params.get("system"))
        user = params["messages"][-1]["content"]
        if "AUDIT-PROMPT" in system:
            if "QUIRK" in user:
                return "- `SI 2: QUIRK` | DRIFTS | the file does not bear this out\nSUPPORTED=0 DRIFTS=1 INVENTED=0 ARITHMETIC=0"
            return CLEAN
        if "REPAIR-PROMPT" in system and user.startswith("SCOPED REPAIR"):
            return "\n\n".join(re.findall(r"## SECTION TO REPAIR: [^\n]*\n\n(.*?)\n\n### AUDIT FINDINGS", user, re.S))
        return super()._answer(params)


def _quirk(label: str, title: str, n: int) -> str:
    return _response_doc(label, title, n).replace(
        f"RESPONSE TO {label} NO. 2:\n\nResponding party responds.",
        f"RESPONSE TO {label} NO. 2:\n\nResponding party responds QUIRK.",
    )


def test_one_set_unrepaired_is_held_and_the_next_set_still_composes_and_delivers(tmp_path, pricing):
    client = HoldClient(
        by_label={
            SI: _quirk("SPECIAL INTERROGATORY", "SPECIAL INTERROGATORIES", 3),
            RFP: _response_doc("REQUEST FOR PRODUCTION", "REQUESTS FOR PRODUCTION", 2),
        }
    )
    r = _response_run(tmp_path, pricing, client)
    _write_served(
        r.job.job_dir, [_set("special_interrogatories", 3, "operator"), _set("requests_for_production", 2, "operator")]
    )
    v = r.run()
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert len([f for f in v.files if f["role"] == "draft"]) == 1
    held = unit_holds.load(r.data)
    assert list(held) == ["set-1"] and held["set-1"]["reason"].startswith("audit_unrepaired: ")
    rows = json.loads((r.data / served.OUTCOMES).read_text())["sets"]
    assert [(x["set"], x["drafted_by"], x["status"]) for x in rows] == [
        (SI, "smd", served.BEING_PREPARED),
        (RFP, "operator", served.FILED),
    ]
    notes = (r.data / "notes-final.md").read_text()
    assert f"{SI}: not in this delivery" in notes
    paged = json.loads((r.data / repair_budget.EXHAUSTED).read_text())
    assert [x["set"] for x in paged] == [SI] and "DRIFTS" in paged[0]["kinds"]


def test_every_set_unrepaired_ends_the_job_held_with_every_reason_named(tmp_path, pricing):
    client = HoldClient(
        by_label={
            SI: _quirk("SPECIAL INTERROGATORY", "SPECIAL INTERROGATORIES", 3),
            RFP: _quirk("REQUEST FOR PRODUCTION", "REQUESTS FOR PRODUCTION", 2),
        }
    )
    r = _response_run(tmp_path, pricing, client)
    _write_served(
        r.job.job_dir, [_set("special_interrogatories", 3, "operator"), _set("requests_for_production", 2, "operator")]
    )
    v = r.run()
    assert v.outcome == "failed", (v.stage, v.reason)
    assert v.reason.startswith("audit_unrepaired: every served set was held for SMD: "), v.reason
    assert SI in v.reason and RFP in v.reason and len(re.findall(r"audit finding\(s\) \(DRIFTS\b", v.reason)) == 2
    assert v.files == [] and not (r.data / served.OUTCOMES).exists()
    assert (
        not (r.data / repair_budget.EXHAUSTED).exists()
        or json.loads((r.data / repair_budget.EXHAUSTED).read_text()) == []
    )  # the failure pages SMD itself
