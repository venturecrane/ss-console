"""Each paper that is not placed says why, under a closed code (unplaced.py).

THE DEFECT (2026-12-29). Sixteen papers of one emailed batch came back with one
shared reason, and a claim number that is not the one on the matter was reported
as "matched on the client name alone". Every name, number and id is invented.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from test_birth_date_fallback import BIRTH, C1, LOSS, M1, _person
from test_birth_date_fallback import Tenant as PeopleTenant
from test_matter_resolution import CONTACT, D_CLAIM, M101, M107, NAME, P_CLAIM, Tenant, _item, _laid, _resolve

from smokeball_connector import matter_resolution as mr
from smokeball_connector import outcome_ledger as ol
from smokeball_connector import post_outcomes, unplaced
from smokeball_connector import resolution_token as rt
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
    assert "the claim number on the paper is not the one any of them records" in _why(
        out, mr.VERDICT_AMBIGUOUS, unplaced.SEVERAL_FIT
    )


def test_several_fit_and_only_one_records_the_claim_number() -> None:
    out = _resolve(_laid({M101: [_item("p", **{P_CLAIM: "CLM-777888"})]}), client_name=NAME, claim_number="CLM-777888")
    assert "the claim number was found on only some of them" in _why(out, mr.VERDICT_AMBIGUOUS, unplaced.SEVERAL_FIT)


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
            "no matter was found for the matter number on the paper, though the client name was found",
        ),
    ],
)
def test_no_matter_fits(facts: dict[str, str], said: str) -> None:
    assert _why(_resolve(Tenant(), **facts), mr.VERDICT_NONE, unplaced.NONE_FIT) == said


def test_the_matter_number_and_the_name_are_on_different_matters() -> None:
    out = _resolve(Tenant(contact_matters={CONTACT: [M107]}), matter_number="2026-PI-101", client_name=NAME)
    reason = _why(out, mr.VERDICT_NONE, unplaced.CONTRADICT)
    assert reason == "the matter number and the client name on the paper are on different matters"
    assert "candidates" not in out


# ---- a search that did not read everything proves nothing is missing ----------


class Paged(Tenant):
    """The scripted tenant, answering no more rows than the ``Limit`` asked for,
    as the vendor does."""

    def handle(self, request: httpx.Request) -> httpx.Response:
        answer = super().handle(request)
        if request.url.path in ("/contacts", "/matters") and answer.status_code == 200:
            rows = answer.json()["value"][: int(request.url.params["Limit"])]
            return httpx.Response(200, json={"value": rows})
        return answer


def _crowd(name: str, count: int, on: str | None = None) -> tuple[dict[str, Any], dict[str, list[str]]]:
    """``count`` other contacts whose names hold ``name``, each on ``on``."""
    ids = [f"c1000000-0000-4000-8000-{i:012d}" for i in range(count)]
    return {i: {"id": i, "name": name} for i in ids}, {i: [on] if on else [] for i in ids}


def _not_a_contradiction(out: dict[str, Any], limit: bool = True) -> str:
    reason = _why(out, mr.VERDICT_NONE, unplaced.NONE_FIT)
    assert "different" not in reason and "does not" not in reason
    assert ("stopped at its limit, so more may be on file" in reason) is limit
    return reason


def test_a_name_that_was_not_found_does_not_contradict_the_number() -> None:
    out = _resolve(Tenant(), matter_number="2026-PI-101", client_name="Somebody Unknown")
    said = "a matter has the matter number on the paper, but no matter was found for the client name"
    assert _not_a_contradiction(out, limit=False) == said


def test_a_client_past_the_end_of_both_pages_is_not_called_missing() -> None:
    """The reported fault: the right number, the right name, and a name search
    that never reached the client."""
    others, on = _crowd("Jordan Valencia", 60)
    others[CONTACT], on[CONTACT] = {"id": CONTACT, "name": NAME}, [M101]
    out = _resolve(Paged(contacts=others, contact_matters=on), matter_number="2026-PI-101", client_name=NAME)
    assert "but no matter was found for the client name" in _not_a_contradiction(out)


def test_more_people_of_one_name_than_are_followed_is_not_a_contradiction() -> None:
    same, on = _crowd(NAME, mr.MAX_NAME_CONTACTS, M107)
    same[CONTACT], on[CONTACT] = {"id": CONTACT, "name": NAME}, [M101]
    out = _resolve(Paged(contacts=same, contact_matters=on), matter_number="2026-PI-101", client_name=NAME)
    assert "that matter was not among those found for the client name" in _not_a_contradiction(out)


def test_a_client_with_more_matters_than_one_page_is_not_a_contradiction() -> None:
    ids = [f"m-{i}" for i in range(mr._SEARCH_LIMIT)]
    matters = {**{i: {"id": i, "number": f"N-{i}"} for i in ids}, M101: {"id": M101, "number": "2026-PI-101"}}
    tenant = Paged(matters=matters, contact_matters={CONTACT: [*ids, M101]})
    _not_a_contradiction(_resolve(tenant, matter_number="2026-PI-101", client_name=NAME))


def test_a_matter_number_past_the_end_of_its_page_is_said_to_be_unread() -> None:
    longer = {f"m-{i}": {"id": f"m-{i}", "number": f"7{i:03d}"} for i in range(60)}
    out = _resolve(Paged(matters={**longer, "m-last": {"id": "m-last", "number": "7"}}), matter_number="7")
    assert "the search for the matter number stopped" in _not_a_contradiction(out)


def test_a_full_page_of_a_common_first_name_still_lets_two_read_facts_contradict() -> None:
    """The surname's page was read to its end, so every contact of that name was."""
    others, on = _crowd("Jordan Other", 60)
    others[CONTACT], on[CONTACT] = {"id": CONTACT, "name": NAME}, [M107]
    tenant = Paged(contacts=others, contact_matters=on)
    _why(_resolve(tenant, matter_number="2026-PI-101", client_name=NAME), mr.VERDICT_NONE, unplaced.CONTRADICT)


def test_one_or_several_that_fit_say_when_more_may() -> None:
    same, on = _crowd(NAME, mr.MAX_NAME_CONTACTS + 1, M107)
    one = _resolve(Paged(contacts=same, contact_matters=on), client_name=NAME)
    assert "the search for the client name stopped at its limit" in _why(one, mr.VERDICT_NONE, unplaced.ONE_FACT)
    on[min(on)] = [M101]
    several = _resolve(Paged(contacts=same, contact_matters=on), client_name=NAME)
    assert "more may be on file" in _why(several, mr.VERDICT_AMBIGUOUS, unplaced.SEVERAL_FIT)


def _longest_in_the_middle(**more: Any) -> dict[str, Any]:
    """A name whose longest word is the middle one, so that word alone is looked up."""
    tenant = PeopleTenant([_person(C1, "Ines", "Roth", "1990-01-01", middle="Valentina")], {C1: [M1]}, {})
    out = mr.resolve_matter(tenant.client(), client_name="Ines Valentina Roth", **more)
    assert tenant.searches == ["valentina"], "the sentence costs no further request"
    return out


def test_a_name_looked_up_by_its_middle_word_does_not_claim_a_limit_was_hit() -> None:
    reason = _why(_longest_in_the_middle(), mr.VERDICT_NONE, unplaced.ONE_FACT)
    assert "not every word of the client name was looked up" in reason and "limit" not in reason


def test_a_birth_date_read_and_different_is_said_even_when_only_one_word_was_looked_up() -> None:
    reason = _why(_longest_in_the_middle(date_of_birth=BIRTH), mr.VERDICT_NONE, unplaced.CONTRADICT)
    assert "the date of birth on the paper is not the one on the contact found" in reason
    assert "could not be checked" not in reason and "limit" not in reason


def test_a_middle_word_whose_page_is_full_did_hit_the_limit() -> None:
    crowd = [_person(f"c{i}", f"Other{i}", "Person", middle="Valentina") for i in range(mr._SEARCH_LIMIT)]
    rest = [_person(f"d{i}", "Ines", "Roth", middle="Quill") for i in range(mr._SEARCH_LIMIT)]
    out = mr.resolve_matter(PeopleTenant(crowd + rest, {}, {}).client(), client_name="Ines Valentina Roth")
    assert "the search for the client name stopped at its limit" in _why(out, mr.VERDICT_NONE, unplaced.NONE_FIT)


def test_a_birth_date_that_differs_on_every_contact_read_is_said_for_a_common_name() -> None:
    people = [_person(f"c{i}", "Tamsin", "Okafor", "1990-01-01") for i in range(mr.MAX_NAME_CONTACTS + 1)]
    tenant = PeopleTenant(people, {p["id"]: [M1] for p in people}, {})
    out = mr.resolve_matter(tenant.client(), client_name="Tamsin Okafor", date_of_birth=BIRTH)
    reason = _why(out, mr.VERDICT_NONE, unplaced.CONTRADICT)
    assert "the date of birth on the paper is not the one on any contact found" in reason
    assert "the search for the client name stopped at its limit" in reason and "could not be checked" not in reason


def test_a_name_no_search_can_be_built_from_is_said_to_be_unsearched() -> None:
    tenant = Tenant()
    out = _resolve(tenant, matter_number="2026-PI-101", client_name="\u738b\u5c0f\u660e")
    assert "the search for the client name could not be run" in _not_a_contradiction(out, limit=False)
    assert tenant.queries("/contacts") == []


def test_the_birth_date_search_that_could_not_run_does_not_say_nobody_has_it() -> None:
    out = mr.resolve_matter(
        PeopleTenant([], {}, {}).client(),
        client_name="Okafor",
        date_of_birth=BIRTH,
        date_of_loss=LOSS,
        fallback_ok=True,
    )
    reason = _why(out, mr.VERDICT_NONE, unplaced.NONE_FIT)
    assert "the name gives no first name that can be searched for" in reason and "no contact" not in reason
    assert "searched again" not in reason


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
    assert "the date of birth on the paper is not the one on the contact found" in _why(
        out, mr.VERDICT_NONE, unplaced.CONTRADICT
    )


def test_the_birth_date_search_that_also_finds_nobody_keeps_what_the_name_found() -> None:
    tenant = PeopleTenant([_person(C1, "Tamsin", "Okafor", "1990-01-01")], {C1: [M1]}, {M1: LOSS})
    out = mr.resolve_matter(
        tenant.client(), client_name="Tamsin Okafor", date_of_birth=BIRTH, date_of_loss="2020-02-02", fallback_ok=True
    )
    reason = _why(out, mr.VERDICT_NONE, unplaced.CONTRADICT)
    assert (
        "the date of loss on the paper is not the one it records and the date of birth on the paper is not the one on the"
        in reason
    )
    assert "by first name and date of birth, no contact was found with both" in reason and "candidates" not in out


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


def test_the_days_record_keeps_the_kind_of_lookup_that_failed(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    monkeypatch.setenv("SMD_POST_JOURNAL_DIR", str(tmp_path))
    client = Tenant(fail="/contacts").client()
    monkeypatch.setattr(vit, "_client", lambda: client)
    sha = "a" * 64
    out = vit.resolve_invoice_matter(client_name=NAME, sha256=sha, message_id="msg-1", first_page=2, last_page=3)
    held = post_outcomes.derive("letter", 2, 3, ol.outcomes(sha, "msg-1"))
    assert held["issue"] == "search_failed" and held["detail"] == out["lookup_error"] and "Error" in held["detail"]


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
