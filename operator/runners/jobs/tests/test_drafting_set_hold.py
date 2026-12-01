"""A shortened quotation of a response's own request, and one held set in a response job.

The 2026-11-30 job, as falsifiers (every value invented): set 2 of three
served sets ended ``audit_unrepaired`` and failed the whole job, so set 3 was
never composed. The audit asked for an overbroad objection on request No. 1;
the repair added it, quoting the request as "all documents ... relating to",
and the repair guard read the shortened quotation as a fact the file does not
hold and refused the repair.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from jobs import job_notes
from jobs.drafting import newfacts, repair_budget, repair_guard, served, set_hold
from jobs.drafting.finish import Finish
from jobs.drafting.outcome import DraftingFailed
from test_drafting_served import (  # noqa: F401 - pricing and _checker are pytest fixtures, used by name
    ResponsesClient,
    _checker,
    _response_doc,
    _response_run,
    _set,
    _write_served,
    pricing,
)

# ---- fix 1: an ellipsis quotation of the item's own served request ------------------------------

HEAD = "# RESPONSES\n\n"
REQ1 = "All documents and communications relating to the INCIDENT."
REQ2 = "All bills from Example Clinic for treatment."


def _item(n: int, req: str, resp: str) -> str:
    return f"REQUEST FOR PRODUCTION NO. {n}:\n\n{req}\n\nRESPONSE TO REQUEST FOR PRODUCTION NO. {n}:\n\n{resp}\n\n"


def _doc(resp1: str) -> str:
    return HEAD + _item(1, REQ1, resp1) + _item(2, REQ2, "Responding Party will comply with this Request.")


BEFORE = _doc("Responding Party will comply with this Request.")


def _vet(quote: str) -> list[repair_guard.Rejection]:
    after = _doc(f'Responding Party objects to this Request, which seeks "{quote}", as overbroad.')
    _doc_, rejected = repair_guard.vet(BEFORE, after, newfacts.known("The incident."), set())
    return rejected


def test_an_ellipsis_quote_of_the_items_own_request_is_kept():
    assert _vet("all documents ... relating to") == []
    assert _vet("all documents … relating to the INCIDENT") == []
    assert _vet("All documents . . . the incident") == []


def test_an_ellipsis_quote_whose_pieces_are_out_of_order_is_refused():
    assert [r.key for r in _vet("relating to ... all documents")] == [("RESPONSES", 1)]


def test_an_ellipsis_quote_with_a_piece_the_request_does_not_hold_is_refused():
    assert [r.key for r in _vet("all documents ... concerning")] == [("RESPONSES", 1)]


def test_an_ellipsis_quote_of_another_items_request_is_refused():
    assert [r.key for r in _vet("all bills ... for treatment")] == [("RESPONSES", 1)]


def test_an_exact_quote_still_passes():
    assert _vet("all documents and communications relating to the INCIDENT") == []


def test_the_served_request_is_the_items_text_before_its_response_heading():
    assert repair_guard.served_request(_item(1, REQ1, "x")).strip().endswith(REQ1)
    assert repair_guard.served_request("REQUEST FOR ADMISSION NO. 1\n\nAdmit it.") == ""


# ---- fix 2: one held set, the others deliver --------------------------------------------------

SROG_L, RFP_L = "Responses to Special Interrogatories, Set One", "Responses to Requests for Production, Set One"
SAID = "audit_unrepaired: 1 audit finding(s) (DRIFTS) in the Responses to Requests for Production, Set One after 2 repairs; see audit-v3.md"


def _client():
    return ResponsesClient(
        by_label={
            SROG_L: _response_doc("SPECIAL INTERROGATORY", "SPECIAL INTERROGATORIES", 3),
            RFP_L: _response_doc("REQUEST FOR PRODUCTION", "REQUESTS FOR PRODUCTION", 2),
        }
    )


def _failing(monkeypatch, labels: dict[str, str]):
    """``Finish._converge`` ends the named sets with the given reason; the rest run for real."""
    real = Finish._converge

    def converge(self, u, d, digest, corpus):
        if u.label in labels:
            raise DraftingFailed(labels[u.label])
        return real(self, u, d, digest, corpus)

    monkeypatch.setattr(Finish, "_converge", converge)


def _job(tmp_path, pricing, sets_):
    r = _response_run(tmp_path, pricing, _client())
    _write_served(r.job.job_dir, sets_)
    return r


TWO = [_set("special_interrogatories", 3, "operator"), _set("requests_for_production", 2, "operator")]
THREE = [
    _set("special_interrogatories", 3, "operator"),
    _set("form_interrogatories", 62, "smd"),
    _set("requests_for_production", 2, "operator"),
]


def test_a_held_set_drops_out_and_the_other_set_delivers_owed_by_smd(tmp_path, pricing, monkeypatch):
    _failing(monkeypatch, {RFP_L: SAID})
    r = _job(tmp_path, pricing, THREE)
    v = r.run()
    assert v.outcome == "delivered", (v.stage, v.reason)
    drafts = [f["name"] for f in v.files if f["role"] == "draft"]
    assert len(drafts) == 1 and "Special Interrogatories" in drafts[0] and "Production" not in drafts[0]
    built = [p.name for p in (r.data / "out").rglob("*") if p.is_file()]  # the manifest and every file it names
    assert built and not [n for n in built if "Production" in n or "Production" in (r.data / "out").joinpath(n).name]
    assert all("Production" not in p.read_text(errors="ignore") for p in (r.data / "out").rglob("*.json"))
    assert [u.label for u in r.units()] == [SROG_L]  # render, notes, review, papers read only this
    assert not (r.data / "set-2" / "rendered.json").exists() and not (r.data / "set-2" / "draft-final.md").exists()
    assert not (r.data / repair_budget.EXHAUSTED).exists()  # no second page: the served_owed page closes it
    notes = (r.data / "notes-final.md").read_text()
    assert f"{RFP_L}: this set is not in this delivery; we will send it separately" in notes
    doc = json.loads((r.data / served.OUTCOMES).read_text())
    rows = {x["set"]: x for x in doc["sets"]}
    assert rows[RFP_L]["drafted_by"] == "smd" and rows[RFP_L]["status"] == served.BEING_PREPARED
    assert rows[SROG_L]["status"] == served.FILED and rows[SROG_L]["drafted_by"] == "operator"
    assert f"{RFP_L}: being prepared by us." in doc["lines"]  # the existing served line, no new wording
    assert RFP_L in job_notes.owed_sets(doc["sets"])
    assert v.served_sets == doc["sets"]


def test_a_one_set_job_held_ends_audit_unrepaired_exactly_as_today(tmp_path, pricing, monkeypatch):
    _failing(monkeypatch, {RFP_L: SAID})
    r = _job(tmp_path, pricing, [_set("requests_for_production", 2, "operator")])
    v = r.run()
    assert v.outcome == "failed" and v.reason == SAID and v.files == []
    assert not (r.data / repair_budget.EXHAUSTED).exists() and not (r.data / served.OUTCOMES).exists()


def test_every_set_held_names_each_set_and_its_reason(tmp_path, pricing, monkeypatch):
    other = SAID.replace(RFP_L, SROG_L).replace(
        "after 2 repairs", "after 0 repair(s), with the job's $5.00 repair cap spent"
    )
    _failing(monkeypatch, {RFP_L: SAID, SROG_L: other})
    v = _job(tmp_path, pricing, TWO).run()
    assert v.outcome == "failed" and v.reason.startswith("audit_unrepaired: every set held: "), v.reason
    assert f"{SROG_L}: the job's repair budget was spent" in v.reason
    assert f"{RFP_L}: 1 audit finding(s) (DRIFTS)" in v.reason and v.files == []


def test_a_resumed_job_drafts_its_held_set_again(tmp_path, pricing, monkeypatch):
    failing = {RFP_L: SAID}
    _failing(monkeypatch, failing)
    r = _job(tmp_path, pricing, [_set("requests_for_production", 2, "operator")])
    assert r.run().outcome == "failed"
    assert set_hold.held(r.data)  # the hold is recorded on the failed job
    failing.clear()  # the set's audit now converges
    from test_drafting_served import _runner  # the same job dir, a fresh run

    r2 = _runner(tmp_path, pricing, r.job.request_text, "discovery_response", _client(), r._seat_factory())
    v = r2.run()
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert [f["name"] for f in v.files if f["role"] == "draft"] and not set_hold.held(r2.data)


@pytest.mark.parametrize("said", ["limit: the job's spend cap was reached", "gate_refused: the drafting gate refused"])
def test_any_other_ending_still_ends_the_job(tmp_path, pricing, monkeypatch, said):
    _failing(monkeypatch, {RFP_L: said})
    v = _job(tmp_path, pricing, TWO).run()
    assert v.outcome in ("failed", "held") and v.reason.startswith(said.split(":")[0]), v.reason
    assert v.files == []


def _plan_run(rows):
    return SimpleNamespace(_state=lambda: {"units": rows})


@pytest.mark.parametrize(
    "row, label, ok",
    [
        ({"key": "set-1", "served": 0}, SROG_L, True),
        ({"key": "set-1", "served": 0, "numbers": [3]}, SROG_L, False),  # an amended set's challenged numbers
        ({"key": "set-1", "variant": "requests_for_admission"}, "Requests for Admission", False),  # propounded
        ({"key": "", "served": 0}, SROG_L, False),  # a one-document job
    ],
)
def test_only_a_served_response_set_is_holdable(row, label, ok):
    u = SimpleNamespace(key=row["key"], label=label)
    assert set_hold.holdable(_plan_run([row]), u) is ok


def test_a_propounded_set_ends_audit_unrepaired_as_today(tmp_path):
    seen = []
    run = SimpleNamespace(data=tmp_path, _state=lambda: {"units": [{"key": "set-1", "variant": "x"}]}, log=seen.append)
    run._one = lambda u, digest: (_ for _ in ()).throw(DraftingFailed(SAID))
    with pytest.raises(DraftingFailed, match="^audit_unrepaired: 1 audit"):
        set_hold.one(run, SimpleNamespace(key="set-1", label="Requests for Admission"), "")
    assert set_hold.held(tmp_path) == {}
