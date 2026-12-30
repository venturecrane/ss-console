"""Each paper that is not placed says why, under a closed code (unplaced.py).

THE DEFECT (2026-12-29). Sixteen papers of one emailed batch came back with one
shared reason, and a claim number that is not the one on the matter was reported
as "matched on the client name alone". Every name, number and id is invented.
"""

from __future__ import annotations

from typing import Any

import pytest
from test_birth_date_fallback import BIRTH, C1, LOSS, M1, _person
from test_birth_date_fallback import Tenant as PeopleTenant
from test_matter_resolution import CONTACT, D_CLAIM, M101, M107, NAME, P_CLAIM, Tenant, _item, _laid, _resolve

from smokeball_connector import matter_resolution as mr
from smokeball_connector import resolution_token as rt
from smokeball_connector import unplaced
from smokeball_connector import vendor_invoice_tools as vit

ONE = {CONTACT: [M101]}


@pytest.fixture(autouse=True)
def _nothing_minted_and_no_value_printed() -> Any:
    rt._reset_for_tests()
    yield
    assert not rt._LIVE, "no paper here is placed, so nothing may open a write"


def _why(out: dict[str, Any], verdict: str, code: str) -> str:
    assert (out["verdict"], out["reason_code"]) == (verdict, code), out
    assert code in unplaced.CODES
    reason = out["reason"]
    assert "?" not in reason and "\u2014" not in reason and "None" not in reason
    return reason


def test_several_matters_fit_the_name() -> None:
    out = _resolve(Tenant(), client_name=NAME)
    assert _why(out, mr.VERDICT_AMBIGUOUS, unplaced.SEVERAL_FIT) == "2 matters fit the client name"


def test_several_fit_and_the_claim_number_is_on_none_of_them() -> None:
    out = _resolve(_laid({}), client_name=NAME, claim_number="CLM-777888")
    reason = _why(out, mr.VERDICT_AMBIGUOUS, unplaced.SEVERAL_FIT)
    assert reason == "2 matters fit the client name; the claim number was not found on any of them"


def test_several_fit_and_each_records_another_claim_number() -> None:
    layouts = {M101: [_item("p", **{P_CLAIM: "CLM-111111"})], M107: [_item("p", **{D_CLAIM: "CLM-222222"})]}
    out = _resolve(_laid(layouts), client_name=NAME, claim_number="CLM-777888")
    assert "each of them records a different value for the claim number" in _why(
        out, mr.VERDICT_AMBIGUOUS, unplaced.SEVERAL_FIT
    )


def test_several_fit_and_only_one_records_the_claim_number() -> None:
    out = _resolve(_laid({M101: [_item("p", **{P_CLAIM: "CLM-777888"})]}), client_name=NAME, claim_number="CLM-777888")
    assert "the claim number is recorded on only some of them" in _why(out, mr.VERDICT_AMBIGUOUS, unplaced.SEVERAL_FIT)


def test_more_matters_than_the_layouts_are_read_for_says_the_fact_was_not_checked() -> None:
    ids = [f"m-{i}" for i in range(mr.MAX_LAYOUT_SURVIVORS + 1)]
    matters = {i: {"id": i, "number": f"N-{i}"} for i in ids}
    out = _resolve(Tenant(matters=matters, contact_matters={CONTACT: ids}), client_name=NAME, claim_number="CLM-777888")
    assert "the claim number could not be checked against them" in _why(out, mr.VERDICT_AMBIGUOUS, unplaced.SEVERAL_FIT)


@pytest.mark.parametrize(
    ("facts", "said"),
    [
        ({"client_name": "Nobody Here"}, "no matter was found for the client name on the paper"),
        ({"matter_number": "2031-XX-9"}, "no matter was found for the matter number on the paper"),
        (
            {"matter_number": "2031-XX-9", "client_name": "Nobody Here"},
            "no matter was found for the matter number and the client name on the paper",
        ),
        (
            {"matter_number": "2031-XX-9", "client_name": NAME},
            "no matter has the matter number on the paper, though the client name was found",
        ),
    ],
)
def test_no_matter_fits(facts: dict[str, str], said: str) -> None:
    assert _why(_resolve(Tenant(), **facts), mr.VERDICT_NONE, unplaced.NONE_FIT) == said


@pytest.mark.parametrize("name", [NAME, "Somebody Unknown"])
def test_the_matter_number_names_a_matter_the_name_is_not_on(name: str) -> None:
    out = _resolve(Tenant(contact_matters={CONTACT: [M107]}), matter_number="2026-PI-101", client_name=name)
    reason = _why(out, mr.VERDICT_NONE, unplaced.CONTRADICT)
    assert reason == "the matter number on the paper is a matter that does not carry the client name"
    assert "candidates" not in out


def test_a_claim_number_that_is_not_the_matters_is_a_contradiction() -> None:
    """The reproduced defect: this said "matched on client_name alone"."""
    tenant = _laid({M101: [_item("p", **{P_CLAIM: "CLM-111111"})]}, contact_matters=ONE)
    out = _resolve(tenant, client_name=NAME, claim_number="CLM-777888")
    reason = _why(out, mr.VERDICT_NONE, unplaced.CONTRADICT)
    assert reason == "one matter fits the client name, but the claim number on the paper is not the one it records"
    assert "777888" not in reason and "111111" not in reason, "no claim number reaches a reply from here"
    assert [c["matter_number"] for c in out["candidates"]] == ["2026-PI-101"]


def test_a_birth_date_that_is_not_the_clients_is_a_contradiction() -> None:
    tenant = PeopleTenant([_person(C1, "Tamsin", "Okafor", "1990-01-01")], {C1: [M1]}, {})
    out = mr.resolve_matter(tenant.client(), client_name="Tamsin Okafor", date_of_birth=BIRTH)
    assert "the date of birth on the paper is not the one it records" in _why(out, mr.VERDICT_NONE, unplaced.CONTRADICT)


def test_the_birth_date_search_that_also_finds_nobody_keeps_what_the_name_found() -> None:
    tenant = PeopleTenant([_person(C1, "Tamsin", "Okafor", "1990-01-01")], {C1: [M1]}, {M1: LOSS})
    out = mr.resolve_matter(
        tenant.client(), client_name="Tamsin Okafor", date_of_birth=BIRTH, date_of_loss="2020-02-02", fallback_ok=True
    )
    reason = _why(out, mr.VERDICT_NONE, unplaced.CONTRADICT)
    assert "date of loss and the date of birth on the paper are not the one it records" in reason
    assert "no contact has that first name and date of birth" in reason and "candidates" not in out


def test_one_fact_alone_names_the_fact_that_was_not_found() -> None:
    out = _resolve(_laid({}, contact_matters=ONE), client_name=NAME, case_number="24CV-008812")
    reason = _why(out, mr.VERDICT_NONE, unplaced.ONE_FACT)
    assert "on the client name alone" in reason and "the case number was not found on it" in reason


def test_a_number_that_cannot_be_searched_for_is_named() -> None:
    out = _resolve(Tenant(), claim_number="ABC-99-771")
    assert "the claim number alone cannot be searched for" in _why(out, mr.VERDICT_NONE, unplaced.NOTHING_TO_SEARCH)


def test_a_fact_that_could_not_be_read_is_in_the_reason_not_only_in_ignored() -> None:
    out = _resolve(Tenant(), client_name=NAME, claim_number="A1", date_of_loss="last spring")
    assert out["ignored"] == [mr.FACT_CLAIM, mr.FACT_LOSS]
    assert "the claim number and the date of loss on the paper could not be read as one and are not used" in _why(
        out, mr.VERDICT_AMBIGUOUS, unplaced.SEVERAL_FIT
    )


def test_a_printed_birth_date_the_tool_could_not_read_is_in_the_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    client = Tenant().client()
    monkeypatch.setattr(vit, "_client", lambda: client)
    out = vit.resolve_invoice_matter(client_name=NAME, date_of_birth_as_printed="04/12/88")
    assert out["ignored"] == ["date_of_birth"]
    assert "the date of birth on the paper could not be read" in _why(out, mr.VERDICT_AMBIGUOUS, unplaced.SEVERAL_FIT)


@pytest.mark.parametrize("path", ["/contacts", "/matters", "/layouts"])
def test_a_lookup_that_failed_says_so_and_keeps_the_error_for_smd(path: str) -> None:
    out = _resolve(Tenant(fail=path), client_name=NAME, claim_number="CLM-777888")
    reason = _why(out, mr.VERDICT_SEARCH_FAILED, unplaced.LOOKUP_FAILED)
    assert reason == "the firm's matters could not be searched, so where the paper belongs is not known"
    assert "Error" in out["lookup_error"]


def test_papers_of_one_batch_each_carry_their_own_reason() -> None:
    tenant = _laid({M107: [_item("p", **{P_CLAIM: "CLM-111111"})]}, contact_matters={CONTACT: [M107]})
    batch: list[dict[str, Any]] = [
        {"client_name": NAME, "claim_number": "CLM-777888"},
        {"client_name": NAME, "matter_number": "2026-PI-101"},
        {"client_name": NAME},
        {"client_name": "Nobody Here"},
        {"claim_number": "CLM-777888"},
    ]
    assert len({_resolve(tenant, **facts)["reason"] for facts in batch}) == len(batch)


def test_a_placed_paper_carries_no_reason() -> None:
    out = _resolve(Tenant(), client_name=NAME, matter_number="2026-PI-101")
    rt._reset_for_tests()
    assert out["verdict"] == mr.VERDICT_UNIQUE
    assert set(out) == {
        "searched", "ignored", "verdict", "matter_id", "matter_number", "matched_on", "matter_resolution",
    }  # fmt: skip
