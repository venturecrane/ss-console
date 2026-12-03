"""Code owns a discovery response's fixed regions; the model owns its responses
(``jobs/drafting/response_owned.py``, ``response_title.py``; the head itself:
``test_drafting_response_head.py``).

The 2026-11-30 stop: the guard refused a repair that printed the firm's
attorney block (its bar number read as a new fact), the audit read the firm's
own text as the model's, and the title was the served set's wording. Every
value here is invented.
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest

from jobs.demand import draft as d
from jobs.drafting import (
    compose,
    firm as drafting_firm,
    repair_guard,
    response_head,
    response_owned,
    response_title,
    served,
)
from jobs.llm import Doorway
from jobs.ledger import Ledger
from drafting_testkit import make_inputs
from test_drafting_audit_cache_once import CacheClient

#: The firm's title slot as the response skeleton words it (engagements #363).
SKELETON = (
    "| | **`{{FILL: the response title in the firm's filed form: <OUR PARTY ROLE>'S RESPONSES TO "
    "<PROPOUNDING PARTY ROLE>'S <ORDINAL> SET OF <SPECIAL INTERROGATORIES / FORM INTERROGATORIES / "
    "REQUESTS FOR ADMISSION / REQUESTS FOR PRODUCTION>, for example PLAINTIFF'S RESPONSES TO DEFENDANT'S "
    "FIRST SET OF REQUESTS FOR PRODUCTION (CLAIMANT and RESPONDENT in an arbitration); never the served "
    "set's own title wording | served set}}`** |\n"
)
SERVED_TEXT = "\n\n".join(
    f"REQUEST FOR PRODUCTION NO. {n}: All documents about the {w} shipment." for n, w in ((25, "first"), (26, "second"))
)
BLOCK = ["Jordan Sample (SBN 287654)", "Sample Law Group", "100 Example Way, Testville, CA 90000"]


def _served(first: int = 25, text: str = SERVED_TEXT) -> served.ServedSet:
    return served.ServedSet(
        set_type="requests_for_production",
        set_number=2,
        propounding_party="Respondent BETA EXAMPLE INC.",
        responding_party="Claimant ALPHA EXAMPLE",
        request_count=2,
        request_text=text,
        drafted_by="operator",
        first_number=first,
    )


def _draft(block: list[str] | None = None, r25: str = "All documents about the first shipment.",
           a25: str = "Responding party will produce the documents in its possession.") -> str:  # fmt: skip
    head = block if block is not None else ["`{{FILL: attorney name and State Bar number | THE ATTORNEY BLOCK}}`"]
    return "\n".join(
        [
            *head,
            "Attorneys for Claimant ALPHA EXAMPLE",
            "",
            "| | |",
            "| --- | --- |",
            "| ALPHA EXAMPLE, Claimant, v. BETA EXAMPLE INC., Respondent. | Case No. 01-26-0000-0001 |",
            "| | **CLAIMANT ALPHA EXAMPLE'S RESPONSES TO RESPONDENT'S REQUESTS FOR PRODUCTION, SET TWO** |",
            "",
            "| | |",
            "| --- | --- |",
            "| PROPOUNDING PARTY: | Respondent |",
            "| RESPONDING PARTY: | Claimant |",
            "| SET NO.: | 2 |",
            "",
            "# RESPONSES",
            "",
            "**REQUEST FOR PRODUCTION NO. 25:**",
            "",
            r25,
            "",
            "**RESPONSE TO REQUEST FOR PRODUCTION NO. 25:**",
            "",
            a25,
            "",
            "**REQUEST FOR PRODUCTION NO. 26:**",
            "",
            "All documents about the second shipment.",
            "",
            "**RESPONSE TO REQUEST FOR PRODUCTION NO. 26:**",
            "",
            "Responding party will produce the documents in its possession.",
            "",
            "Dated: {{ATTORNEY: date}}",
            "",
        ]
    )


# ---- the title --------------------------------------------------------------------------------


def test_the_title_is_the_firms_form_with_the_roles_as_served_and_the_set_number_as_an_ordinal():
    form = response_title.title_form(SKELETON)
    assert form is not None
    assert response_title.title(form, _served()) == (
        "CLAIMANT'S RESPONSES TO RESPONDENT'S SECOND SET OF REQUESTS FOR PRODUCTION"
    )


#: The same title slot inside an invented head form (``response_head``).
HEAD_SKELETON = "\n".join(
    [
        "{{FILL: HEAD attorney_block | CODE}}",
        "Attorneys for {{FILL: HEAD responding_party | CODE}}",
        "",
        "**{{FILL: HEAD court_name | CODE}}**",
        "",
        "| | |",
        "| --- | --- |",
        "| {{FILL: HEAD plaintiffs | CODE}}, {{FILL: HEAD plaintiff_role | CODE}}, v. {{FILL: HEAD defendants | CODE}}, "
        "{{FILL: HEAD defendant_role | CODE}}. | Case No. {{FILL: HEAD case_number | CODE}} |",
        SKELETON.rstrip("\n"),
        "",
        "| | |",
        "| --- | --- |",
        "| PROPOUNDING PARTY: | {{FILL: HEAD propounding_party | CODE}} |",
        "| RESPONDING PARTY: | {{FILL: HEAD responding_party | CODE}} |",
        "| SET NO.: | {{FILL: HEAD set_number | CODE}} |",
        "",
        "# RESPONSES",
        "",
    ]
)


def _owned_with_head(cap: dict[str, Any], s: Any = None) -> response_owned.Owned:
    s = s or _served()
    tpl = response_head.template(HEAD_SKELETON)
    assert tpl is not None
    vals = response_head.values(s, cap, BLOCK, response_title.title_form(HEAD_SKELETON))
    return response_owned.Owned(s, head=response_head.render(tpl, vals))


def test_an_arbitration_with_no_court_gets_its_title_caption_and_identification_with_no_court_field():
    cap = {"fields": {"case_number": {"value": "01-26-0000-0099"}, "plaintiffs": [{"value": "ALPHA EXAMPLE"}],
                      "defendants": [{"value": "BETA EXAMPLE INC."}]}}  # fmt: skip
    out, rec = _owned_with_head(cap).impose(_draft())
    assert "| | **CLAIMANT'S RESPONSES TO RESPONDENT'S SECOND SET OF REQUESTS FOR PRODUCTION** |" in out
    assert "| ALPHA EXAMPLE, Claimant, v. BETA EXAMPLE INC., Respondent. | Case No. 01-26-0000-0099 |" in out
    assert "| PROPOUNDING PARTY: | Respondent BETA EXAMPLE INC. |" in out
    assert "| RESPONDING PARTY: | Claimant ALPHA EXAMPLE |" in out
    assert "| SET NO.: | Two |" in out
    assert out.splitlines()[:4] == [*BLOCK, "Attorneys for Claimant ALPHA EXAMPLE"]
    assert "**{{" not in out and "SET TWO" not in out and rec["title"] == "set"


def test_a_firm_with_a_title_form_and_no_head_form_keeps_every_head_line_code_sets_today(tmp_path):
    """Review 2026-12-03: a firm whose response skeleton has a title form and no
    head slots (every firm on file today) lost the attorney block, the caption's
    values, the identification block and the title that code already sets. Its
    draft's head is edited in place, as before head forms existed."""
    from types import SimpleNamespace

    cap = {"fields": {"case_number": {"value": "01-26-0000-0099"}, "plaintiffs": [{"value": "ALPHA EXAMPLE"}],
                      "defendants": [{"value": "BETA EXAMPLE INC."}]}}  # fmt: skip
    (tmp_path / "caption.json").write_text(json.dumps(cap), encoding="utf-8")
    run = SimpleNamespace(cls="discovery_response", data=tmp_path, firm=SimpleNamespace(skeleton=lambda cls: SKELETON),
                          _block_lines=lambda: list(BLOCK))  # fmt: skip
    assert response_head.template(SKELETON) is None and response_owned.head_of(run, _served()) is None
    owned = response_owned.Owned(_served())
    assert response_owned.compose_skeleton(owned, SKELETON, cap) == SKELETON  # the drafter sees the skeleton whole
    unit = SimpleNamespace(data=tmp_path)
    out = response_owned.impose(run, unit, _draft(), owned)
    rec = json.loads((tmp_path / response_owned.RECORD).read_text(encoding="utf-8"))
    assert out.splitlines()[:3] == BLOCK and rec["attorney_block"] is True
    assert "| | **CLAIMANT'S RESPONSES TO RESPONDENT'S SECOND SET OF REQUESTS FOR PRODUCTION** |" in out
    assert "| ALPHA EXAMPLE, Claimant, v. BETA EXAMPLE INC., Respondent. | Case No. 01-26-0000-0099 |" in out
    assert rec["caption"] == ["case_number", "parties"]
    assert "| PROPOUNDING PARTY: | Respondent BETA EXAMPLE INC. |" in out
    assert "| RESPONDING PARTY: | Claimant ALPHA EXAMPLE |" in out and "| SET NO.: | Two |" in out
    assert rec["identification"] == ["propounding_party", "responding_party", "set_number"]
    assert rec["title"] == "set" and response_owned.notes(tmp_path) == []
    assert response_owned.impose(run, unit, out, owned) == out  # the gate's second pass changes nothing


def test_a_title_beside_the_case_number_is_kept_on_its_own_row_and_set():
    title = "**CLAIMANT ALPHA EXAMPLE'S RESPONSES TO RESPONDENT'S REQUESTS FOR PRODUCTION, SET TWO**"
    two_rows = f"| Case No. 01-26-0000-0001 |\n| | {title} |"
    assert two_rows in _draft()
    one_cell = _draft().replace(two_rows, f"| Case No. 01-26-0000-0001 {title} |")
    cap = {"fields": {"case_number": {"value": "01-26-0000-0099"}}}
    out, rec = response_owned.Owned(_served()).impose(one_cell, cap, response_title.title_form(SKELETON), BLOCK)
    assert "| Case No. 01-26-0000-0099 |" in out
    assert "| | **CLAIMANT'S RESPONSES TO RESPONDENT'S SECOND SET OF REQUESTS FOR PRODUCTION** |" in out
    assert rec["title"] == "set" and "case_number" in rec["caption"]


def test_a_title_on_the_case_numbers_next_line_in_its_cell_is_kept():
    lines = [
        "| ALPHA EXAMPLE, Plaintiff, v. BETA EXAMPLE INC., Defendant. | Case No. EX-1<br>**PLAINTIFF'S RESPONSES TO SET ONE** |"
    ]
    assert response_title.put_caption(lines, 1, {"case_number": {"value": "EX-0000-0009"}}) == ["case_number"]
    assert lines[1:] == ["| | **PLAINTIFF'S RESPONSES TO SET ONE** |"] and "EX-0000-0009 |" in lines[0]


def test_a_firm_with_no_title_form_keeps_the_drafted_title_and_the_attorney_is_told(tmp_path):
    out, rec = response_owned.Owned(_served()).impose(_draft())
    assert "CLAIMANT ALPHA EXAMPLE'S RESPONSES TO RESPONDENT'S REQUESTS FOR PRODUCTION, SET TWO" in out
    assert rec["title"] == "no_form"
    (tmp_path / response_owned.RECORD).write_text(json.dumps(rec))
    assert response_owned.notes(tmp_path) == [response_title.NO_FORM_NOTE]


# ---- the restated requests --------------------------------------------------------------------


def test_a_set_numbered_from_25_keeps_its_printed_numbers_and_a_restatement_differing_in_case_or_punctuation_is_set_back():
    bad = _draft(r25="all documents about the first shipment")
    out, rec = response_owned.Owned(_served()).impose(bad)
    assert rec["requests_restated"] == [25]
    assert "**REQUEST FOR PRODUCTION NO. 25:**\n\nAll documents about the first shipment.\n" in out
    assert "**REQUEST FOR PRODUCTION NO. 26:**" in out and "NO. 1:" not in out
    again, rec2 = response_owned.Owned(_served()).impose(out)
    assert again == out and rec2["requests_restated"] == []  # idempotent


def test_a_restatement_with_a_word_added_is_left_as_drafted():
    added = _draft(r25="All documents about the first shipment, including emails.")
    out, rec = response_owned.Owned(_served()).impose(added)
    assert rec["requests_restated"] == [] and "including emails" in out


def test_a_dropped_not_is_never_set_back_under_an_answer_to_the_opposite():
    """2026-12-02 review (the quality check's case): the served request reads
    "Admit that YOU were NOT wearing a seatbelt"; the draft restated it without
    NOT and answered "Admit". Set back, the filed paper admits the opposite and
    the finding that would hold the set is gone. FALSIFIER: the earlier rule
    (60% of the words kept) sets it back."""
    text = "REQUEST FOR PRODUCTION NO. 25:\nAdmit that YOU were NOT wearing a seatbelt.\n" \
           "REQUEST FOR PRODUCTION NO. 26:\nAll documents about the second shipment."  # fmt: skip
    owned = response_owned.Owned(_served(text=text))
    draft = _draft(r25="Admit that YOU were wearing a seatbelt.", a25="Admit.")
    out, rec = owned.impose(draft)
    assert rec["requests_restated"] == [] and "Admit that YOU were wearing a seatbelt." in out
    assert "NOT wearing" not in out
    assert "Admit that YOU were wearing a seatbelt." in owned.audit_view(out)  # the audit reads it as drafted


def test_a_restatement_that_reads_like_no_served_request_is_left_for_the_audit_to_hold():
    """2026-12-02 (the quality check's case): a response drafted under a different
    question is never filed under the served one. Code does not set it back, and
    the views keep it, so the audit flags it NOT_VERBATIM and the set holds.
    FALSIFIER: set back every restatement and strip it from the views, and the
    wrong question is silently replaced."""
    odd = _draft(r25="A different question altogether.")
    owned = response_owned.Owned(_served())
    out, rec = owned.impose(odd)
    assert rec["requests_restated"] == [] and "A different question altogether." in out
    assert "A different question altogether." in owned.model_only(out)
    assert "All documents about the first shipment." not in owned.model_only(out)  # an exact one is still code's


# ---- the views and the guard ------------------------------------------------------------------


def _data(tmp_path: Path) -> Path:
    p = tmp_path / "data" / "set-1"
    p.mkdir(parents=True)
    return p


SOURCE = "The record: ALPHA EXAMPLE shipped goods to BETA EXAMPLE INC."


def test_a_repair_that_prints_the_firms_attorney_block_draws_no_guard_finding(tmp_path):
    """The pre-#4268 path: no caption.json, so the block is no source. The
    block is code's, so the repair cannot change it and the guard never reads
    it. MUTATION: build the Guard without ``owned`` and the bar number and the
    name are refused as new facts."""
    before, after = _draft(), _draft(block=BLOCK)
    g = repair_guard.Guard(_data(tmp_path), SOURCE, response_owned.Owned(_served()))
    vetted, rejected = g.check(before, after, "", "v1")
    assert rejected == [] and g.rejected == []
    assert vetted.splitlines()[0].startswith("`{{FILL: attorney name")  # code's region, as code left it


def test_without_the_span_restriction_the_same_repair_is_refused(tmp_path):
    """The falsifier for the test above: the guard as it was."""
    g = repair_guard.Guard(_data(tmp_path), SOURCE)
    _vetted, rejected = g.check(_draft(), _draft(block=BLOCK), "", "v1")
    assert rejected and rejected[0].key[0] == "PREAMBLE"


def test_a_response_that_invents_a_fact_is_still_refused(tmp_path):
    invented = "Responding party met Officer Quill on March 3, 2026 and will produce nothing."
    g = repair_guard.Guard(_data(tmp_path), SOURCE, response_owned.Owned(_served()))
    vetted, rejected = g.check(_draft(), _draft(a25=invented), "", "v1")
    assert [r.key for r in rejected] == [("RESPONSES", 25)]
    assert "Officer Quill" not in vetted


def test_a_repair_that_drops_not_from_a_verbatim_request_and_flips_the_answer_is_refused_whole(tmp_path):
    """2026-12-02 review: No. 25 is restated verbatim and answered "Deny"; the
    repair drops NOT and answers "Admit". Writing the served words back over the
    repair would file the served request answered "Admit". The guard keeps the
    document as it was before the repair. FALSIFIER: transplant puts the
    restatement back with no check, and the filed text reads NOT ... "Admit"."""
    text = "REQUEST FOR PRODUCTION NO. 25:\nAdmit that YOU were NOT wearing a seatbelt.\n" \
           "REQUEST FOR PRODUCTION NO. 26:\nAll documents about the second shipment."  # fmt: skip
    owned = response_owned.Owned(_served(text=text))
    before = _draft(r25="Admit that YOU were NOT wearing a seatbelt.", a25="Deny.")
    after = _draft(r25="Admit that YOU were wearing a seatbelt.", a25="Admit.")
    assert owned.transplant(before, after) == before
    g = repair_guard.Guard(_data(tmp_path), SOURCE, owned)
    vetted, _rejected = g.check(before, after, "", "v1")
    assert "Deny." in vetted and "Admit.\n" not in vetted


def test_a_repair_that_only_recases_a_verbatim_request_keeps_its_answer_and_the_served_words(tmp_path):
    text = "REQUEST FOR PRODUCTION NO. 25:\nAdmit that YOU were NOT wearing a seatbelt.\n" \
           "REQUEST FOR PRODUCTION NO. 26:\nAll documents about the second shipment."  # fmt: skip
    owned = response_owned.Owned(_served(text=text))
    before = _draft(r25="Admit that YOU were NOT wearing a seatbelt.", a25="Deny.")
    after = _draft(r25="admit that you were not wearing a seatbelt", a25="Denied.")
    out = owned.transplant(before, after)
    assert "Admit that YOU were NOT wearing a seatbelt." in out and "Denied." in out


def test_a_repair_that_renumbers_or_deletes_a_verbatim_request_is_refused_whole() -> None:
    """2026-12-02 review: code cannot set back a restatement that is gone from
    under its number, so the answer would sit under no request or the wrong one."""
    owned = response_owned.Owned(_served())
    before = _draft()
    renumbered = before.replace("**REQUEST FOR PRODUCTION NO. 25:**", "**REQUEST FOR PRODUCTION NO. 27:**")
    deleted = before.replace("**REQUEST FOR PRODUCTION NO. 25:**\n\nAll documents about the first shipment.\n", "")
    assert renumbered != before and deleted != before
    assert owned.transplant(before, renumbered) == before
    assert owned.transplant(before, deleted) == before


class _Recording(CacheClient):
    def __init__(self) -> None:
        super().__init__(latency=0.0)
        self.users: list[str] = []

    def _answer(self, params: dict[str, Any]) -> Any:
        self.users.append(json.dumps(params.get("messages")))
        return super()._answer(params)


def test_the_audit_reads_the_responses_not_the_firms_head_and_a_bad_phrase_in_a_response_is_read(tmp_path):
    firm = drafting_firm.load(make_inputs(tmp_path / "inputs"))
    data = _data(tmp_path)
    bad = "Responding party guarantees the shipment was never late, as everyone knows."
    (data / "draft-v1.md").write_text(_draft(block=BLOCK, a25=bad), encoding="utf-8")
    client = _Recording()
    door = Doorway(ledger=Ledger(data / "usage-ledger.jsonl"), client=client, log=lambda _m: None)
    dr = compose.Drafter(data, door, firm, "discovery_response", "the request", [], 2, lambda _m: None)
    dr.owned = response_owned.Owned(_served())
    dr.audit(1, "## DIGEST\n\nThe digest.", SOURCE)
    sent = "\n".join(client.users)
    assert "guarantees the shipment was never late" in sent  # the model's span is audited
    assert "SBN 287654" not in sent and "RESPONSES TO RESPONDENT" not in sent  # the head is not
    assert "context, not under audit" in sent  # the served request rides along as context
    assert [h for h, _ in d.sections(dr._audited(dr._read("draft-v1.md")))] == ["RESPONSES"]


# ---- a served set's parties made whole (2026-12-02: a bare name, and a set with no party) ----

COURT_CAP = {"fields": {"plaintiffs": [{"value": "ALPHA EXAMPLE"}], "defendants": [{"value": "BETA EXAMPLE INC."}],
                        "court_name": {"value": "Superior Court of the State of Example"}},
             "parties": [{"side": "client", "name": "Alpha Example"}, {"side": "other", "name": "Beta Example Inc."}]}  # fmt: skip


def _bare(responding: str = "ALPHA EXAMPLE", propounding: str = "BETA EXAMPLE INC.", text: str = SERVED_TEXT):
    import dataclasses

    return dataclasses.replace(_served(text=text), responding_party=responding, propounding_party=propounding)


def test_a_bare_served_name_takes_the_role_of_the_caption_side_that_prints_it_and_the_title_is_set():
    whole = response_title.with_parties(_bare(), COURT_CAP, {})
    assert (whole.responding_party, whole.propounding_party) == (
        "Plaintiff ALPHA EXAMPLE",
        "Defendant BETA EXAMPLE INC.",
    )
    form = response_title.title_form(SKELETON)
    assert form is not None and response_title.title(form, _bare()) is None
    assert (
        response_title.title(form, whole)
        == "PLAINTIFF'S RESPONSES TO DEFENDANT'S SECOND SET OF REQUESTS FOR PRODUCTION"
    )


def test_an_arbitrations_bare_names_are_claimant_and_respondent():
    cap = {**COURT_CAP, "fields": {**COURT_CAP["fields"], "court_name": {"value": "Example Arbitration Forum"}}}
    whole = response_title.with_parties(_bare(), cap, {})
    assert (whole.responding_party, whole.propounding_party) == (
        "Claimant ALPHA EXAMPLE",
        "Respondent BETA EXAMPLE INC.",
    )


def test_a_set_with_no_parties_takes_them_from_its_own_identification_block_then_the_caption():
    text = "PROPOUNDING PARTY: Respondent BETA EXAMPLE INC.\nRESPONDING PARTY: Claimant ALPHA EXAMPLE\n\n" + SERVED_TEXT
    whole = response_title.with_parties(_bare("", "", text), None, None)
    assert (whole.responding_party, whole.propounding_party) == (
        "Claimant ALPHA EXAMPLE",
        "Respondent BETA EXAMPLE INC.",
    )
    whole = response_title.with_parties(_bare("", ""), COURT_CAP, {})
    assert (whole.responding_party, whole.propounding_party) == (
        "Plaintiff ALPHA EXAMPLE",
        "Defendant BETA EXAMPLE INC.",
    )


def test_a_set_whose_parties_nothing_names_stops_before_anything_is_paid(tmp_path):
    import pytest
    from jobs.drafting.outcome import DraftingFailed

    run = _run(tmp_path, [])
    with pytest.raises(DraftingFailed, match=r"^served_invalid: .*names no responding party and no propounding party"):
        response_owned.parties_of(run, _bare("", ""))
    (tmp_path / "caption.json").write_text(json.dumps(COURT_CAP), encoding="utf-8")
    assert response_owned.parties_of(run, _bare("", "")).responding_party == "Plaintiff ALPHA EXAMPLE"


def test_a_served_set_with_whole_party_lines_is_kept_as_it_is():
    s = _served()
    assert response_title.with_parties(s, COURT_CAP, {}) is s


def test_a_party_line_that_names_its_role_anywhere_gets_no_second_role():
    whole = response_title.with_parties(_bare("ALPHA EXAMPLE, Plaintiff"), COURT_CAP, {})
    assert whole.responding_party == "ALPHA EXAMPLE, Plaintiff"
    assert whole.propounding_party == "Defendant BETA EXAMPLE INC."


def test_papers_that_name_a_claimant_make_it_an_arbitration_with_no_court_line():
    cap = {**COURT_CAP, "fields": {k: v for k, v in COURT_CAP["fields"].items() if k != "court_name"}}
    text = "Claimant's counsel served these requests.\n\n" + SERVED_TEXT
    whole = response_title.with_parties(_bare(text=text), cap, {})
    assert (whole.responding_party, whole.propounding_party) == (
        "Claimant ALPHA EXAMPLE",
        "Respondent BETA EXAMPLE INC.",
    )


def test_a_bare_name_stays_bare_when_neither_the_court_nor_the_papers_say_which_forum():
    cap = {**COURT_CAP, "fields": {k: v for k, v in COURT_CAP["fields"].items() if k != "court_name"}}
    s = _bare()
    assert response_title.with_parties(s, cap, {}) is s


def test_a_name_the_caption_does_not_place_stays_bare():
    s = _bare("GAMMA EXAMPLE", "BETA EXAMPLE INC.")
    assert response_title.with_parties(s, COURT_CAP, {}).responding_party == "GAMMA EXAMPLE"


def test_a_response_unit_whose_set_names_no_party_stops_in_for_unit(tmp_path, monkeypatch):
    import pytest
    from types import SimpleNamespace

    from jobs.drafting.outcome import DraftingFailed

    monkeypatch.setattr(response_owned, "served_of", lambda run, unit: _bare("", ""))
    run = SimpleNamespace(cls="discovery_response", data=tmp_path)
    with pytest.raises(DraftingFailed, match=r"^served_invalid: "):
        response_owned.for_unit(run, SimpleNamespace(key="set-1", variant="requests_for_production"))


def _run(tmp_path, units):
    from types import SimpleNamespace

    return SimpleNamespace(cls="discovery_response", data=tmp_path, units=lambda: units,
                           firm=SimpleNamespace(skeleton=lambda cls: SKELETON))  # fmt: skip


@pytest.mark.parametrize("variant", ["requests_for_production", "form_interrogatories"])
def test_a_set_no_paper_names_a_party_for_stops_before_anything_is_drafted(tmp_path, monkeypatch, variant):
    from types import SimpleNamespace

    from jobs.drafting.outcome import DraftingFailed

    run = _run(tmp_path, [SimpleNamespace(key="set-1", label="set-1", variant=variant)])
    s = dataclasses.replace(_bare("", ""), set_type=variant)  # the set as the unit names it
    monkeypatch.setattr(response_owned, "served_of", lambda run, u: s)
    with pytest.raises(DraftingFailed, match=r"^served_invalid: .*names no responding party"):
        response_owned.before_spend(run)
    (tmp_path / "caption.json").write_text(json.dumps(COURT_CAP), encoding="utf-8")
    response_owned.before_spend(run)  # the caption names both sides: their roles word the title


@pytest.mark.parametrize(
    ("responding", "propounding", "lacks"),
    [
        ("GAMMA EXAMPLE", "Defendant BETA EXAMPLE INC.", "the responding party's role"),
        ("Plaintiff ALPHA EXAMPLE", "DELTA EXAMPLE LLC", "the propounding party's role"),
    ],
)
def test_a_set_whose_title_the_firm_form_cannot_word_stops_before_anything_is_drafted(
    tmp_path, monkeypatch, responding, propounding, lacks
):
    from types import SimpleNamespace

    from jobs.drafting.outcome import DraftingFailed

    run = _run(tmp_path, [SimpleNamespace(key="set-1", label="set-1", variant="requests_for_production")])
    monkeypatch.setattr(response_owned, "served_of", lambda run, u: _bare(responding, propounding))
    with pytest.raises(DraftingFailed, match=rf"^served_invalid: .*gives no {lacks} for the firm's title"):
        response_owned.before_spend(run)


def test_our_side_is_never_taken_from_a_caption_that_does_not_name_it(tmp_path):
    import pytest
    from types import SimpleNamespace

    from jobs.drafting.outcome import DraftingFailed

    cap = {"fields": {"plaintiffs": [{"value": "JANE DOE"}], "defendants": [{"value": "ACME CORP"}],
                      "court_name": {"value": "Superior Court of the State of Example"}}}  # fmt: skip
    (tmp_path / "caption.json").write_text(json.dumps(cap), encoding="utf-8")
    with pytest.raises(DraftingFailed, match=r"^served_invalid: .*names no responding party and no propounding party"):
        response_owned.parties_of(SimpleNamespace(data=tmp_path), _bare("", ""))


@pytest.mark.parametrize(
    ("client", "plaintiff", "defendant"),
    [
        ("JOHN SMITH", "JANE DOE", "ACME CORP"),
        ("MARIA LOPEZ", "MARK LOPER", "DELTA FREIGHT LLC"),
        ("ROBERT KING", "ROBERTA KINGSLEY", "PACIFIC BUS LINES"),
        ("JOHN SMITH", "JOHN SMITH", "JOHN SMITH, an individual"),  # printed on both sides: no side is ours
    ],
)
def test_a_client_the_caption_does_not_print_never_picks_a_side_and_the_set_stops(
    tmp_path, client, plaintiff, defendant
):
    from types import SimpleNamespace

    from jobs.drafting.outcome import DraftingFailed

    cap = {"fields": {"plaintiffs": [{"value": plaintiff}], "defendants": [{"value": defendant}],
                      "court_name": {"value": "Superior Court of the State of Example"}}}  # fmt: skip
    (tmp_path / "caption.json").write_text(json.dumps(cap), encoding="utf-8")
    (tmp_path / "facts.json").write_text(json.dumps({"client_names": [client]}), encoding="utf-8")
    with pytest.raises(DraftingFailed, match=r"^served_invalid: "):
        response_owned.parties_of(SimpleNamespace(data=tmp_path), _bare("", ""))


def test_the_plan_runs_the_response_sets_party_and_title_stop_before_anything_is_drafted(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from jobs.drafting import served_plan
    from jobs.drafting.outcome import DraftingFailed

    run = _run(tmp_path, [SimpleNamespace(key="set-1", label="set-1", variant="requests_for_production")])
    run.job = SimpleNamespace(job_dir=tmp_path)
    run._stage, run._find_served = (lambda name, fn: None), None
    monkeypatch.setattr(response_owned, "served_of", lambda run, u: _bare("GAMMA EXAMPLE", "DELTA EXAMPLE LLC"))
    with pytest.raises(DraftingFailed, match=r"^served_invalid: .*for the firm's title"):
        served_plan.DiscoveryPlan._plan_before_spend(run)  # type: ignore[arg-type]
    assert json.loads((tmp_path / "smd-needs.json").read_text(encoding="utf-8"))["code"] == "served_invalid"


_SECTION_HEAD = "**RESPONSES TO REQUESTS FOR PRODUCTION**"


def test_a_repeated_identification_block_is_discarded_with_the_head_and_one_block_is_rendered():
    """A draft that wrote the propounding row three times (2026-12-02, three
    units): with the firm's head form the whole model head goes and the head
    code renders carries one row per key. A bold all-capitals line the model
    wrote as a section heading below the head is the body's and stays."""
    rows = "| PROPOUNDING PARTY: | Respondent |\n| PROPOUNDING PARTY: | Respondent BETA |\n"
    md = (
        _draft(BLOCK)
        .replace("| | **CLAIMANT ALPHA EXAMPLE'S RESPONSES TO RESPONDENT'S REQUESTS FOR PRODUCTION, SET TWO** |\n", "")
        .replace("| PROPOUNDING PARTY: | Respondent |\n", rows + rows)
        .replace("# RESPONSES\n", _SECTION_HEAD + "\n")
    )
    assert md.count("PROPOUNDING PARTY:") == 4 and _SECTION_HEAD in md
    out, rec = _owned_with_head({"fields": {"plaintiffs": [{"value": "ALPHA EXAMPLE"}],
                                            "defendants": [{"value": "BETA EXAMPLE INC."}]}}).impose(md)  # fmt: skip
    assert out.count("PROPOUNDING PARTY:") == 1 and "| PROPOUNDING PARTY: | Respondent BETA EXAMPLE INC. |" in out
    assert out.count(_SECTION_HEAD) == 1 and rec["head_discarded"] > 0  # the body's own heading is the body's
    assert out.split(f"\n\n{_SECTION_HEAD}\n\n**REQUEST FOR PRODUCTION NO. 25:**", 1)[0].endswith("| SET NO.: | Two |")


def test_a_repeated_identification_block_without_a_head_form_keeps_one_row_per_key():
    """The same draft for a firm with no head form: one row per key stays, set
    by code, and the body's own heading just below the rows is never the title."""
    rows = "| PROPOUNDING PARTY: | Respondent |\n| PROPOUNDING PARTY: | Respondent BETA |\n"
    md = (
        _draft(BLOCK)
        .replace("| | **CLAIMANT ALPHA EXAMPLE'S RESPONSES TO RESPONDENT'S REQUESTS FOR PRODUCTION, SET TWO** |\n", "")
        .replace("| PROPOUNDING PARTY: | Respondent |\n", rows + rows)
        .replace("# RESPONSES\n", _SECTION_HEAD + "\n")
    )
    out, rec = response_owned.Owned(_served()).impose(md, None, response_title.title_form(SKELETON), BLOCK)
    assert out.count("PROPOUNDING PARTY:") == 1 and "| PROPOUNDING PARTY: | Respondent BETA EXAMPLE INC. |" in out
    assert rec["identification"] == ["propounding_party", "responding_party", "set_number"]
    assert out.count(_SECTION_HEAD) == 1 and rec["title"] == "left"
