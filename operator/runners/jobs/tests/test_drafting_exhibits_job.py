"""The exhibit build in a real response job, PR 2 (plan 2026-12-01, Examples 1, 7 and 8).

The whole drafting job runs here, as ``test_drafting_standalone_index`` runs
it, with the firm's switch on (``response_scope.exhibits.build: true``) and the
lane-proof key proven: the exhibit PDFs are read, built and filed beside the
responses before any response is drafted, or held with the responses still
filed. Every name and number is invented.
"""

from __future__ import annotations

import copy
import io
import json
from pathlib import Path
from typing import Any

import docx
import pytest

from drafting_testkit import make_inputs, make_job, seat_with, standard_docs
from jobs.drafting import exhibit_reads, exhibit_stage, exhibits as X
from jobs.drafting.run import DraftingRun
from jobs.stages import vision, whose_page
from test_drafting_served import ResponsesClient, _response_doc, _set, _write_served

INDEX = "INDEX OF EXHIBITS"
TABLE = {
    "letters": [
        {"letter": "A", "title": "Medical Records", "categories": ["medical_records"]},
        {"letter": "B", "title": "Medical Bills", "categories": ["billing"]},
    ],
    "build": True,
}
PROD = "Responses to Requests for Production, Set One"
LOOK = '{"subject": "client", "basis": "name"}'


@pytest.fixture(autouse=True)
def _checker(monkeypatch):
    from test_drafting_review import CHECKER

    monkeypatch.setenv("SMD_DRAFTING_GATE_CHECK", str(CHECKER))


@pytest.fixture(autouse=True)
def _proven(monkeypatch):
    """The seat's lane-proof key, proven (``exhibit_stage.KEY``)."""
    monkeypatch.setattr(exhibit_stage, "proven", lambda run_dir=None: True)


@pytest.fixture
def pricing(tmp_path):
    from jobs_testkit import PRICING

    p = tmp_path / "pricing.json"
    p.write_text(json.dumps(PRICING), encoding="utf-8")
    return p


class Client(ResponsesClient):
    """The drafts by set, and the whose-page look's answer: the client's page."""

    def _answer(self, params):
        if whose_page.system() in json.dumps(params.get("system")):
            return LOOK
        return super()._answer(params)

    def exhibit_calls(self) -> int:
        marks = (whose_page.system()[:60], vision.SYSTEM[:60])
        return sum(1 for c in self.calls if any(m in str(c.get("system")) for m in marks))


def _production(produces: bool) -> str:
    doc = _response_doc("REQUEST FOR PRODUCTION", "REQUESTS FOR PRODUCTION", 2)
    if not produces:
        return doc.replace("Responding party responds.", "Responding party objects to this request as overbroad.")
    for i, letter in ((1, "A"), (2, "B")):
        doc = doc.replace(
            f"RESPONSE TO REQUEST FOR PRODUCTION NO. {i}:\n\nResponding party responds.",
            f"RESPONSE TO REQUEST FOR PRODUCTION NO. {i}:\n\nResponding party will produce Exhibit {letter}.",
            1,
        )
    return doc


def _run(tmp_path: Path, pricing: Path, produces: bool = True, build: bool = True, job_cap: float | None = None):
    table = copy.deepcopy(TABLE)
    table["build"] = build
    if job_cap is not None:
        table["job_cap_usd"] = job_cap
    make_inputs(tmp_path / "inputs", response_scope={"exhibits": table})
    jd = make_job(tmp_path / "job", cls="discovery_response")
    doc = json.loads((jd / "job.json").read_text())
    (jd / "job.json").write_text(json.dumps({**doc, "request_text": "Please draft responses to the discovery."}))
    (jd / "envelope.json").write_text(json.dumps({"document_class": "discovery_response"}))
    seat = seat_with(standard_docs())
    client = Client(by_label={PROD: _production(produces)})
    r = DraftingRun(jd, inputs_dir=str(tmp_path / "inputs"), pricing=str(pricing), seat_factory=lambda: seat,
                    client=client, log=lambda _m: None, readback_pause=0.0)  # fmt: skip
    facts = {"client_name": "Gamma Example", "client_names": ["Gamma Example"], "matter_number": "100001"}
    (r.data / "facts.json").write_text(json.dumps(facts))
    _write_served(r.job.job_dir, [_set("requests_for_production", 2, "operator")])
    return r, seat, client


def _filed(seat: Any) -> dict[str, bytes]:
    return {str(row["name"]): seat.blobs[f"up-{i}"] for i, row in enumerate(seat.sent, start=1)}


def _response_text(filed: dict[str, bytes]) -> str:
    for name, blob in filed.items():
        if name.endswith(".docx") and not name.endswith(" - attorney notes.docx"):
            d = docx.Document(io.BytesIO(blob))
            text = "\n".join(p.text for p in d.paragraphs)
            if "RESPONSE TO REQUEST FOR PRODUCTION NO. 1" in text.upper():
                return text + "\n".join(c.text for t in d.tables for row in t.rows for c in row.cells)
    raise AssertionError(sorted(filed))


def _pages(blob: bytes) -> int:
    import pymupdf

    with pymupdf.open(stream=blob, filetype="pdf") as doc:
        return len(doc)


# ---- Example 1 --------------------------------------------------------------------------------------


def test_example_1_the_responses_the_exhibits_and_a_matching_index_are_filed_together(tmp_path, pricing):
    """The responses, Exhibits A and B as PDFs with role ``exhibit`` in the
    manifest, and an index whose lines name exactly the exhibits filed; the
    reply's block counts each exhibit. FALSIFIER: without the stage no PDF is
    filed and the manifest has no ``exhibit`` row."""
    r, seat, client = _run(tmp_path, pricing)
    v = r.run()
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert not v.reason or "exhibit_hold" not in str(v.reason)
    exhibits = [f for f in v.files if f.get("role") == "exhibit"]
    assert len(exhibits) == 2, v.files
    filed = _filed(seat)
    pdfs = {n: b for n, b in filed.items() if n.lower().endswith(".pdf")}
    assert len(pdfs) == 2, sorted(filed)
    rec = exhibit_stage.built_record(r.data)
    assert rec and rec["filed"] == ["A", "B"]
    for b in rec["built"]:
        # A cover, then each kept page.
        assert _pages(Path(b["path"]).read_bytes()) == 1 + sum(len(d["pages"]) for d in b["documents"])
    text = _response_text(filed).upper()
    assert INDEX in text and "EXHIBIT A: MEDICAL RECORDS" in text and "EXHIBIT B: MEDICAL BILLS" in text
    block = rec["delivery"]  # the job's record, SMD's: the firm's reply carries none of it
    assert block and [e["letter"] for e in block["exhibits"]] == ["A", "B"]
    assert all(e["documents"] == 1 and e["pages"] == 1 for e in block["exhibits"])
    price = json.loads((r.data / exhibit_stage.PRICE).read_text())
    est = json.loads((r.data / "response-estimate.json").read_text())
    assert est["parts"]["exhibits"] == price["usd"] and est["exhibit_readings"] == price["pages"]
    env = json.loads((r.job.job_dir / "envelope.json").read_text())
    assert env.get("exhibits") is True


# ---- Example 7 --------------------------------------------------------------------------------------


def test_example_7_over_the_cap_files_the_responses_with_no_exhibit_and_no_index(tmp_path, pricing, monkeypatch):
    """The readings would cost more than the job's cap: the responses are still
    filed, with no exhibit and no index claiming one; the job ends delivered,
    ``exhibit_hold``, SMD's; nothing is spent on exhibits. FALSIFIER: pricing
    the readings into the job's own estimate holds the whole job instead."""
    real = exhibit_reads.price

    def dear(*a, **kw):
        got = real(*a, **kw)
        return {**got, "usd": 100_000.0}

    monkeypatch.setattr(exhibit_reads, "price", dear)
    r, seat, client = _run(tmp_path, pricing)
    v = r.run()
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert str(v.reason).startswith("exhibit_hold: over the cap before spend"), v.reason
    assert not [f for f in v.files if f.get("role") == "exhibit"]
    filed = _filed(seat)
    assert not [n for n in filed if n.lower().endswith(".pdf")]
    assert INDEX not in _response_text(filed).upper()
    assert client.exhibit_calls() == 0
    assert not (exhibit_stage.built_record(r.data) or {}).get("filed")
    assert (r.data / exhibit_stage.HELD_PLAN).is_file()
    from jobs.drafting import endings

    assert endings.ending("exhibit_hold").owner == "smd"


# ---- Example 8 --------------------------------------------------------------------------------------


def test_example_8_a_set_of_objections_only_is_delivered_as_with_the_switch_off(tmp_path, pricing):
    """A production set whose every response is an objection cites no exhibit:
    the same one response is filed with the switch on as with it off, and no
    exhibit is filed. FALSIFIER: filing every built exhibit regardless of the
    index files PDFs no response produces."""
    on, seat_on, _ = _run(tmp_path / "on", pricing, produces=False)
    off, seat_off, _ = _run(tmp_path / "off", pricing, produces=False, build=False)
    v_on, v_off = on.run(), off.run()
    assert (v_on.outcome, v_off.outcome) == ("delivered", "delivered"), (v_on.reason, v_off.reason)
    assert not [f for f in v_on.files if f.get("role") == "exhibit"]
    assert sorted(f.get("role") for f in v_on.files) == sorted(f.get("role") for f in v_off.files)
    assert not [n for n in _filed(seat_on) if n.lower().endswith(".pdf")]
    assert INDEX not in _response_text(_filed(seat_on)).upper()


def test_the_switch_on_and_the_key_unproven_the_job_is_as_today(tmp_path, pricing, monkeypatch):
    """Until the seat's lane-proof key is proven the switch builds nothing."""
    monkeypatch.setattr(exhibit_stage, "proven", lambda run_dir=None: False)
    r, seat, client = _run(tmp_path, pricing)
    v = r.run()
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert not [f for f in v.files if f.get("role") == "exhibit"] and client.exhibit_calls() == 0
    assert not (r.data / X.BUILT).exists()


# ---- the stop for the recorded rule, and the proof key ------------------------------------------


def _rule_run(tmp_path: Path, firm_data: dict[str, Any], frozen: list[str]) -> Any:
    from types import SimpleNamespace

    (tmp_path / "wording-rules.json").write_text(json.dumps({"rules": [{"rule_id": r} for r in frozen]}))
    return SimpleNamespace(firm=SimpleNamespace(data=firm_data), data=tmp_path,
                           units=lambda: [SimpleNamespace(variant="requests_for_production")])  # fmt: skip


def test_the_exhibits_rule_marked_coded_by_the_build_stops_nothing_while_the_build_is_on(tmp_path, monkeypatch):
    """``coded_by: exhibits_build`` lifts the stop only while the switch is on and
    the key proven; with either off, or the entry unmarked, the job stops before spend."""
    from jobs.drafting import outcome, rules_uncoded as ru

    rid = "r-invented-index-rule"
    entry = {"rule_id": rid, "set_types": ["requests_for_production"], "coded_by": "exhibits_build"}
    assert ru.validate([entry]) == [] and ru.validate([{**entry, "coded_by": "anything"}])
    on = {"rules_without_code": [entry], "response_scope": {"exhibits": copy.deepcopy(TABLE)}}
    ru.before_spend(_rule_run(tmp_path, on, [rid]))  # no stop
    off = copy.deepcopy(on)
    off["response_scope"]["exhibits"]["build"] = False
    plain = {**on, "rules_without_code": [{k: v for k, v in entry.items() if k != "coded_by"}]}
    for body in (off, plain):
        with pytest.raises(outcome.DraftingFailed, match="^rule_uncoded: "):
            ru.before_spend(_rule_run(tmp_path, body, [rid]))
    monkeypatch.setattr(exhibit_stage, "proven", lambda run_dir=None: False)
    with pytest.raises(outcome.DraftingFailed, match="^rule_uncoded: "):
        ru.before_spend(_rule_run(tmp_path, on, [rid]))


def test_coded_by_the_build_lifts_no_stop_for_a_set_the_build_does_not_cover(tmp_path):
    """Review 2026-12-02 finding 9: the build applies the rule to production
    sets only. FALSIFIER: an entry also listing interrogatories validated and
    lifted the stop for an interrogatory job where nothing applies the rule."""
    from jobs.drafting import outcome, rules_uncoded as ru

    rid = "r-invented-index-rule"
    wide = {"rule_id": rid, "set_types": ["requests_for_production", "interrogatories"], "coded_by": "exhibits_build"}
    assert ru.validate([wide])
    body = {"rules_without_code": [wide], "response_scope": {"exhibits": copy.deepcopy(TABLE)}}
    from types import SimpleNamespace

    run = _rule_run(tmp_path, body, [rid])
    run.units = lambda: [SimpleNamespace(variant="interrogatories")]
    with pytest.raises(outcome.DraftingFailed, match="^rule_uncoded: "):
        ru.before_spend(run)


def test_a_job_that_builds_its_exhibits_reads_its_own_proof_key():
    from jobs import lane_proof

    env = {"document_class": "discovery_response"}
    assert lane_proof.lane_key("drafting", {**env, "exhibits": True}) == exhibit_stage.KEY
    assert lane_proof.lane_key("drafting", env) == "document-drafter.discovery_response"


def test_a_job_that_builds_exhibits_runs_under_the_exhibit_cap_in_every_process(tmp_path, pricing):
    """The firm's exhibit job cap (the kit's ordinary cap is 100) is the cap of
    every check once the exhibits are priced in: the estimate's, every paid
    call's, and a later process's of the same job (a restart or a release
    pause, ``DraftingRun.__init__``). FALSIFIER: without ``resume_cap`` in the
    constructor the second process runs at 100."""
    r, _seat, _client = _run(tmp_path, pricing, job_cap=150)
    v = r.run()
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert r.limits.cap_usd == 150 and r.budget.cap_usd == 150
    again = DraftingRun(r.job.job_dir, inputs_dir=str(tmp_path / "inputs"), pricing=str(pricing),
                        log=lambda _m: None)  # fmt: skip
    assert again.limits.cap_usd == 150 and again.budget.cap_usd == 150


def test_a_job_with_no_exhibits_keeps_the_ordinary_cap_with_the_exhibit_cap_authored(tmp_path, pricing):
    r, _seat, _client = _run(tmp_path, pricing, build=False, job_cap=150)
    v = r.run()
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert r.limits.cap_usd == 100


# ---- an exhibit named and not delivered --------------------------------------------------------------


def _naming_c(tmp_path: Path, pricing: Path) -> tuple[Any, Any]:
    """Request 2's response names Exhibit C, which holds no document."""
    r, seat, client = _run(tmp_path, pricing)
    client.by_label[PROD] = _production(True).replace("will produce Exhibit B.", "will produce Exhibit C.")
    return r.run(), seat


def test_a_response_naming_an_exhibit_that_is_not_delivered_is_held_by_its_repairs(tmp_path, pricing):
    """Rehearsal 6 (2026-12-02): an exhibit is delivered or never cited. The
    audit's exhibit finding (``exhibit_index.watch``) holds the set when no
    repair clears it; nothing is filed."""
    v, seat = _naming_c(tmp_path, pricing)
    assert v.outcome != "delivered" and str(v.reason).startswith("audit_unrepaired: "), (v.outcome, v.reason)
    assert seat.sent == []


def test_a_cite_to_an_undelivered_exhibit_that_reaches_the_gate_files_nothing(tmp_path, pricing, monkeypatch):
    """The gate's own backstop, for a draft that reaches it with the finding
    unseen (here the audit's exhibit rows are switched off). FALSIFIER: the
    gate filed the set as drafted with a notes line ("left as drafted"), so
    the firm read "Exhibit C" with no Exhibit C attached."""
    from jobs.drafting import exhibit_index

    monkeypatch.setattr(exhibit_index, "watch", lambda drafter, data: None)
    v, seat = _naming_c(tmp_path, pricing)
    assert v.outcome != "delivered", (v.outcome, v.stage, v.reason)
    assert str(v.reason).startswith("exhibit_missing: ") and "No(s). 2 " in str(v.reason), v.reason
    assert seat.sent == []


@pytest.mark.parametrize("cite", ["EXHIBIT C", "exhibit c", "Exhibits a and C"])
def test_a_cite_in_any_case_to_an_undelivered_exhibit_files_nothing(tmp_path, pricing, monkeypatch, cite):
    """Review r32 (2026-12-02): the reader of exhibit letters took capitals
    only, so "EXHIBIT C" in a heading-cased response passed the audit and the
    gate unseen. FALSIFIER: the set was filed with Exhibit C cited."""
    from jobs.drafting import exhibit_index

    monkeypatch.setattr(exhibit_index, "watch", lambda drafter, data: None)
    r, seat, client = _run(tmp_path, pricing)
    client.by_label[PROD] = _production(True).replace("will produce Exhibit B.", f"will produce {cite}.")
    v = r.run()
    assert str(v.reason).startswith("exhibit_missing: ") and "No(s). 2 " in str(v.reason), v.reason
    assert seat.sent == []


def test_the_letter_reader_reads_any_case_and_never_the_article():
    from jobs.drafting.exhibit_index import letters_in

    assert letters_in("will produce EXHIBITS A THROUGH C AND E") == ["A", "B", "C", "E"]
    assert letters_in("will produce exhibit b and exhibits d-f") == ["B", "D", "E", "F"]
    assert letters_in("the records exhibit a pattern of care; I exhibit i think") == []


def _blank_bills(tmp_path: Path, pricing: Path) -> tuple[Any, Any, Any]:
    """Exhibit B's only document is five blank scanned backs (rehearsal 6's m4
    shape: "Exhibit D would lose 5 of the 5 pages"); request 2 produces B."""
    import exhibits_build_kit as K

    r, seat, client = _run(tmp_path, pricing)
    seat.blobs["d2"] = K.pdf([K.BLANK_SCAN] * 5)
    return r, seat, client


def test_an_exhibit_left_with_no_page_by_trusted_ink_is_never_cited_in_a_filed_set(tmp_path, pricing):
    """Rehearsal 7 (2026-12-02), ink trusted: the five blanks are left out at
    no cost and count toward no hold, so Exhibit B leaves the plan with no
    document and is not built. Request 2's response still names it: the audit
    holds the set and nothing is filed. (A document that names no client
    counts toward no hold either way; the gate's backstop is the next test.)"""
    from jobs.drafting import exhibit_plan

    r, seat, _client = _blank_bills(tmp_path, pricing)
    v = r.run()
    assert not exhibit_stage.held(r.data), exhibit_stage.held(r.data)
    plan = exhibit_plan.load(r.data) or {}
    assert [e["letter"] for e in plan["exhibits"] if e["files"]] == ["A"], plan
    assert v.outcome != "delivered" and str(v.reason).startswith("audit_unrepaired: "), (v.outcome, v.reason)
    assert seat.sent == []


def test_an_exhibit_left_with_no_page_that_reaches_the_gate_files_nothing(tmp_path, pricing, monkeypatch):
    """The same job with the audit's exhibit rows off: the gate's
    ``exhibit_missing`` stops it before filing. FALSIFIER: the old gate filed
    the set "as drafted" with Exhibit B cited and not attached."""
    from jobs.drafting import exhibit_index

    monkeypatch.setattr(exhibit_index, "watch", lambda drafter, data: None)
    r, seat, _client = _blank_bills(tmp_path, pricing)
    v = r.run()
    assert str(v.reason).startswith("exhibit_missing: ") and "No(s). 2 " in str(v.reason), v.reason
    assert seat.sent == []


def _named_letters(client: Any) -> set[str]:
    """Every exhibit letter any model call was shown (system and messages)."""
    import re

    return {m for c in client.calls for m in re.findall(r"\bExhibit ([A-Z])\b", json.dumps(c, ensure_ascii=False))}


def test_with_the_exhibits_held_the_drafter_is_shown_no_exhibit_letter(tmp_path, pricing, monkeypatch):
    """The held path files the responses with no exhibit, for SMD to finish
    (``exhibit_hold``), so no response may produce from a lettered exhibit:
    the plan is set aside before drafting and no call is shown a letter. The
    fake drafter writes no letter itself, so any letter a call shows came from
    code. FALSIFIER: the same job with the exhibits built shows the drafter A
    and B (the inventory's exhibit column)."""
    built, _seat, client = _run(tmp_path / "built", pricing, produces=False)
    assert built.run().outcome == "delivered"
    assert _named_letters(client) >= {"A", "B"}

    real = exhibit_reads.price
    monkeypatch.setattr(exhibit_reads, "price", lambda *a, **kw: {**real(*a, **kw), "usd": 100_000.0})
    r, _seat, client = _run(tmp_path / "held", pricing, produces=False)
    v = r.run()
    assert str(v.reason).startswith("exhibit_hold: "), v.reason
    assert client.calls and _named_letters(client) == set()
