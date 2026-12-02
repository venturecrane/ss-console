"""Two review findings on the stop before spend for a rule with no code
(``drafting/rules_uncoded.py``; the answer key is test_drafting_uncoded_rule_stop.py).

1. A rule the store held twice is folded to its OLDEST row's id, the others kept
   as ``aliases`` (``firm_wording.fold``): a list naming the newer id still stops.
2. With no hand ``served.json`` the finder runs first and pays its capped reads:
   the stop still fires, and every model call before it is the finder's.

Every id, name and sentence is invented.
"""

from __future__ import annotations

import json

from drafting_testkit import make_pdf, seat_with, standard_docs
from jobs.drafting import served_find
from test_drafting_served import ResponsesClient, _set
from test_drafting_served_find import rfp, values
from test_drafting_uncoded_rule_stop import PROD, REASON, RULE, _checker, _frozen, _no_code, _run, _stopped, pricing

__all__ = ["_checker", "pricing"]  # the fixtures, used by name


def test_a_listed_id_the_fold_kept_as_an_alias_still_stops(tmp_path, pricing):
    """FALSIFIER: match on ``rule_id`` alone and the newer duplicate's id never
    matches; the production set is paid and delivered without the rule."""
    r, seat, client = _run(tmp_path, pricing, [_set(PROD, 2, "operator")], _no_code(RULE), [])
    folded = _frozen(["r-the-oldest-row"])
    folded["rules"][0]["aliases"] = [RULE]  # as firm_wording.fold leaves a rule stated twice
    (r.data / "wording-rules.json").write_text(json.dumps(folded))
    v = r.run()
    _stopped(v, client, seat)
    assert RULE in v.reason


#: The finder's system prompt as it reads inside a JSON-dumped request.
FIND_SYSTEM = json.dumps(served_find.SYSTEM)[1:-1]


class FinderClient(ResponsesClient):
    """Answers the finder's read with one served production set; anything else as the lane's client."""

    def _answer(self, params):
        if FIND_SYSTEM in json.dumps(params.get("system")):
            return json.dumps(values(PROD, 2))
        return super()._answer(params)


def test_with_no_hand_file_the_finder_reads_first_and_the_stop_still_fires(tmp_path, pricing):
    """The finder's capped calls may precede the stop; nothing else may. FALSIFIER:
    the stop placed after the transcription or compose shows those stages' calls."""
    served_rfp = ("d7", "Def RFPs Set One.pdf", make_pdf(rfp(2)), "f-plead")
    client = FinderClient(by_label={})
    r, _seat, client = _run(tmp_path, pricing, [], _no_code(), [RULE], client=client)
    (r.job.job_dir / "served.json").unlink()  # no hand file: the finder runs
    r._seat_factory = lambda: seat_with([*standard_docs(), served_rfp])
    v = r.run()
    assert v.outcome == "failed" and v.reason.startswith(f"{REASON}: "), (v.stage, v.reason)
    assert client.calls, "the finder made no call: this test would not see what precedes the stop"
    systems = {json.dumps(c.get("system")) for c in client.calls}
    assert all(FIND_SYSTEM in s for s in systems), [s[:60] for s in systems]
    assert set(r.budget.by_stage()) <= {served_find.STAGE}, r.budget.by_stage()
