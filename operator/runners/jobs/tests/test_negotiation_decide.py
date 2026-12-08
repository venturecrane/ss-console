"""``jobs.negotiation.decide`` and ``place``: entry decided by code from the
message that makes the event, on a message two of three reads name.

Fixtures are made up (``fixtures/negotiation_decide/README.md``). The measured
miss classes each have a test here: a carrier's acceptance of our demand (by
email, by letter, quoted under a reply), an offer quoted inside a chain the
firm wrote, firm counters held on direction, the same amount on a new date
(ours and theirs), two files of one event, a scanned letter, a short form, a
998, a forwarded offer inside the firm, and a matter that leaves Open. The
tricky shapes around them (a disputed amount, one read only, a firm letter
reciting an offer, a draft, a client's own email, an undated quote, a recited
figure) are each surfaced, never entered.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from jobs.negotiation import decide as d, place

FIX = Path(__file__).parent / "fixtures" / "negotiation_decide"
FIRM = d.Firm(
    domains=frozenset({"firmlaw.example"}),
    names=("Example Law Group", "Pat Lawyer"),
    consumer_domains=frozenset({"mailbox.example"}),
)
#: The matter's known other side, as the seat reads it from the contacts.
OTHER = d.Other(names=("Sample Mutual", "Defense Counsel LLP"), domains=frozenset({"samplemutual.example"}))
DEMAND = {
    "row": 0,
    "demand_amount": "100000",
    "demand_date": "2026-09-01",
    "note": "Our demand, per 'Demand 9-1.pdf' letter",
}
OFFER = {
    "row": 1,
    "offer_amount": "15000",
    "offer_date": "2026-10-05",
    "note": "Sample Mutual offer; answers our demand of 9/1/26; from 'Offer.eml' email",
}
KEPT = "Entered 9/2/26 from the offer letters and emails saved in this file."


def tab(*rows: dict[str, Any], details: str = KEPT) -> dict[str, Any]:
    return {"plaintiff_index": 0, "rows": [dict(r) for r in rows], "details": details if rows else ""}


def doc(fixture: str, name: str = "", saved: str = "", file_id: str = "", scans: tuple[str, ...] = ()) -> d.Doc:
    ext = ".msg" if ".msg." in fixture else ".eml" if ".eml." in fixture else ".pdf"
    text = (FIX / fixture).read_text(encoding="utf-8")
    trans = tuple((FIX / s).read_text(encoding="utf-8") for s in scans)
    return d.Doc(
        file_id or fixture, name or fixture.replace(".txt", ""), ext, trans[0] if trans else text, saved, trans
    )


def n(message: int, sentence: str, kind: str, amount: float | None = None, by: str = "Sample Mutual") -> d.Named:
    return d.Named(message, sentence, kind, amount, by)


def three(*named: d.Named) -> list[list[d.Named]]:
    return [list(named), list(named), list(named)]


def run(dc: d.Doc, reads: list[list[d.Named]], t: dict[str, Any], other: d.Other = OTHER) -> list[place.Outcome]:
    return d.decide_document(dc, reads, place.Plan(t), FIRM, other)


def one(dc: d.Doc, reads: list[list[d.Named]], t: dict[str, Any], other: d.Other = OTHER) -> place.Outcome:
    (o,) = run(dc, reads, t, other)
    return o


OFFER_15 = "After review, Sample Mutual offers $15,000.00 to resolve all claims of your client."


# -- the two-of-three rule ----------------------------------------------------------------


def test_an_offer_two_reads_name_and_code_admits_is_entered() -> None:
    o = one(doc("carrier_offer.eml.txt", "Offer 10-05.eml"), three(n(0, OFFER_15, "offer", 15000)), tab(DEMAND))
    assert (o.status, o.side, o.kind, o.row, o.votes) == ("enter", "theirs", "offer", 1, 3)
    assert o.fields == {
        "offer_amount": "15000",
        "offer_date": "2026-10-05",
        "note": "Sample Mutual offer; answers our demand of 9/1/26; from 'Offer 10-05.eml' email",
    }


def test_one_read_alone_never_enters() -> None:
    o = one(doc("carrier_offer.eml.txt"), [[n(0, OFFER_15, "offer", 15000)], [], []], tab(DEMAND))
    assert (o.status, o.channel, o.votes) == ("surfaced", "triage", 1)


def test_two_reads_naming_it_but_one_failing_code_is_surfaced_to_the_firm() -> None:
    bad = n(0, "Sample Mutual offers nothing like that.", "offer", 15000)
    o = one(doc("carrier_offer.eml.txt"), [[n(0, OFFER_15, "offer", 15000)], [bad], []], tab(DEMAND))
    assert (o.status, o.channel, o.votes) == ("surfaced", "firm_email", 2)
    assert "not in the message" in o.reason


def test_a_carriers_counter_offer_two_reads_call_real_is_surfaced_to_the_firm() -> None:
    bad = n(0, "Sample Mutual offers nothing like that.", "counter_offer", 15000)
    o = one(doc("carrier_offer.eml.txt"), [[n(0, OFFER_15, "counter_offer", 15000)], [bad], []], tab(DEMAND))
    assert (o.status, o.channel) == ("surfaced", "firm_email")


def test_a_firm_figure_two_reads_cannot_get_past_code_is_a_triage_line() -> None:
    bad = n(0, "Ann, our client will resolve this for less.", "counter_offer", 85000)
    o = one(doc("firm_counter.eml.txt"), [[bad], [bad], []], tab(DEMAND, OFFER))
    assert (o.status, o.channel) == ("surfaced", "triage")


def test_reads_disputing_the_amount_enter_nothing() -> None:
    reads = [[n(0, OFFER_15, "offer", 15000)], [n(0, OFFER_15, "offer", 1500)], [n(0, OFFER_15, "offer", 150000)]]
    out = run(doc("carrier_offer.eml.txt"), reads, tab(DEMAND))
    assert [o.status for o in out] == ["surfaced"] * 3


def test_a_read_naming_no_message_the_document_holds_counts_for_nothing() -> None:
    o = one(doc("carrier_offer.eml.txt"), three(n(4, OFFER_15, "offer", 15000)), tab(DEMAND))
    assert o.status == "surfaced" and "no message" in o.reason


def test_a_quote_too_short_to_be_a_sentence_counts_for_nothing() -> None:
    o = one(doc("carrier_offer.eml.txt"), three(n(0, "$15,000.00", "offer", 15000)), tab(DEMAND))
    assert o.status == "surfaced" and "no sentence" in o.reason


# -- rule 1: whose it is ------------------------------------------------------------------


def test_an_offer_quoted_inside_a_chain_the_firm_wrote_is_admitted_by_its_own_sender_and_date() -> None:
    s = "Pat, Sample Mutual increases its offer to $22,500 to settle all claims."
    o = one(doc("firm_chain_quotes_offer.eml.txt", "RE Claim.eml"), three(n(1, s, "offer", 22500)), tab(DEMAND))
    assert (o.status, o.date, o.fields["offer_amount"]) == ("enter", "2026-10-13", "22500")


def test_the_firms_sentence_describing_that_offer_is_not() -> None:
    s = "We have your offer of $22,500 and will discuss it with our client."
    o = one(doc("firm_chain_quotes_offer.eml.txt"), three(n(0, s, "offer", 22500)), tab(DEMAND))
    assert o.status == "surfaced" and "the message is not" in o.reason


def test_the_firms_letter_to_a_lienholder_reciting_an_offer_is_not_an_offer() -> None:
    s = "Our client has received a settlement offer of $15,000 from the carrier."
    o = one(doc("firm_lien_letter.txt"), three(n(0, s, "offer", 15000)), tab(DEMAND))
    assert o.status == "surfaced"


def test_an_offer_forwarded_inside_the_firm_is_entered_from_the_carriers_message() -> None:
    s = "Pat, Sample Mutual now offers 30k, which is our final authority."
    o = one(doc("internal_forward.msg.txt", "FW Claim.msg"), three(n(1, s, "offer", 30000)), tab(DEMAND))
    assert (o.status, o.date, o.fields["offer_amount"]) == ("enter", "2026-10-26", "30000")


def test_the_firms_internal_note_of_that_offer_is_not() -> None:
    o = one(
        doc("internal_forward.msg.txt"), three(n(0, "Lee, please log this. They offered 30k.", "offer", 30000)), tab()
    )
    assert o.status == "surfaced"  # a firm sender: never the other side's offer


def test_a_firm_figure_addressed_only_within_the_firm_is_not_made() -> None:
    o = one(
        doc("internal_forward.msg.txt"),
        three(n(0, "Lee, please log this. They offered 30k.", "counter_offer", 30000)),
        tab(),
    )
    assert o.status == "surfaced" and "not addressed outside the firm" in o.reason


def test_a_clients_own_email_is_not_the_paying_side() -> None:
    s = "The adjuster called me and said they offer $20,000 for everything."
    o = one(doc("client_email.eml.txt"), three(n(0, s, "offer", 20000)), tab(DEMAND))
    assert o.status == "surfaced" and "personal mailbox" in o.reason


def test_an_other_side_letter_not_addressed_to_the_firm_is_not_admitted() -> None:
    text = (
        (FIX / "offer_998.txt").read_text(encoding="utf-8").replace("Pat Lawyer\nExample Law Group", "Other Firm LLP")
    )
    dc = d.Doc("x", "998.pdf", ".pdf", text)
    s = "defendant offers to allow judgment to be taken against it in the amount of $40,000."
    assert one(dc, three(n(0, s, "998_offer_to_us", 40000)), tab(DEMAND)).status == "surfaced"


# -- rule 2: said there -------------------------------------------------------------------


def test_a_short_form_counts_only_inside_the_quoted_sentence() -> None:
    s = "Pat, Sample Mutual now offers 30k, which is our final authority."
    ok = one(doc("internal_forward.msg.txt"), three(n(1, s, "offer", 30000)), tab(DEMAND))
    cut = one(
        doc("internal_forward.msg.txt"), three(n(1, "Pat, Sample Mutual now offers", "offer", 30000)), tab(DEMAND)
    )
    assert ok.status == "enter" and cut.status == "surfaced" and "not in the quoted sentence" in cut.reason


def test_a_sentence_reciting_the_other_sides_figure_is_not_a_new_figure() -> None:
    s = "Ann, in response to your offer of $15,000, our client will resolve this claim for $85,000."
    o = one(doc("firm_counter.eml.txt"), three(n(0, s, "counter_offer", 15000)), tab(DEMAND, OFFER))
    assert (o.status, o.row) == ("surfaced", 1) and "recites" in o.reason


def test_a_draft_with_placeholders_is_never_entered() -> None:
    s = "Our client demands $250,000 to settle all claims arising from this collision."
    o = one(doc("draft_demand.txt"), three(n(0, s, "demand", 250000)), tab())
    assert o.status == "surfaced" and "draft" in o.reason


# -- scanned letters ----------------------------------------------------------------------

SCAN = "Sample Mutual offers $18,000 to settle all claims of your client."


def test_a_scan_whose_two_transcriptions_agree_is_entered() -> None:
    dc = doc("carrier_offer_scan_a.txt", "Scan.pdf", scans=("carrier_offer_scan_a.txt", "carrier_offer_scan_b.txt"))
    o = one(dc, three(n(0, SCAN, "offer", 18000)), tab(DEMAND))
    assert (o.status, o.date) == ("enter", "2026-10-12")


def test_a_scan_whose_transcriptions_disagree_on_the_sentence_is_surfaced() -> None:
    dc = doc("carrier_offer_scan_a.txt", scans=("carrier_offer_scan_a.txt", "carrier_offer_scan_bad.txt"))
    o = one(dc, three(n(0, SCAN, "offer", 18000)), tab(DEMAND))
    assert o.status == "surfaced" and "disagree" in o.reason


def test_a_scan_with_one_transcription_is_surfaced() -> None:
    dc = doc("carrier_offer_scan_a.txt", scans=("carrier_offer_scan_a.txt",))
    o = one(dc, three(n(0, SCAN, "offer", 18000)), tab(DEMAND))
    assert o.status == "surfaced" and "one transcription" in o.reason


# -- rule 3: its date ---------------------------------------------------------------------


def test_a_message_with_no_date_of_its_own_is_never_dated_from_a_read() -> None:
    s = "Sample Mutual offers $27,000 to settle all claims of your client."
    o = one(doc("undated_quote.eml.txt"), three(n(1, s, "offer", 27000)), tab(DEMAND))
    assert o.status == "surfaced" and "no date" in o.reason


def test_the_date_is_the_making_messages_not_the_chains() -> None:
    s = "Pat, Sample Mutual increases its offer to $22,500 to settle all claims."
    o = one(doc("firm_chain_quotes_offer.eml.txt"), three(n(1, s, "offer", 22500)), tab(DEMAND))
    assert o.date == "2026-10-13"  # the chain itself is dated 10/14


# -- rule 4: its kind ---------------------------------------------------------------------

COUNTER = "Ann, in response to your offer of $15,000, our client will resolve this claim for $85,000."


def test_a_firm_counter_is_a_counter_when_the_tab_holds_their_earlier_offer() -> None:
    o = one(
        doc("firm_counter.eml.txt", "Counter.eml"), three(n(0, COUNTER, "counter_offer", 85000)), tab(DEMAND, OFFER)
    )
    assert (o.status, o.side, o.kind, o.row) == ("enter", "ours", "counter_offer", 2)
    assert o.fields == {
        "demand_amount": "85000",
        "demand_date": "2026-10-19",
        "note": "Our counter, per 'Counter.eml' email",
    }


def test_a_firm_figure_with_no_earlier_offer_on_the_tab_is_a_demand() -> None:
    o = one(doc("firm_counter.eml.txt"), three(n(0, COUNTER, "counter_offer", 85000)), tab())
    assert (o.status, o.kind, o.row) == ("enter", "demand", 0)


def test_a_998_is_a_998_whatever_the_reads_call_it() -> None:
    s = "defendant offers to allow judgment to be taken against it in the amount of $40,000."
    o = one(doc("offer_998.txt", "998.pdf"), three(n(0, s, "offer", 40000, by="Example Insured")), tab(DEMAND))
    assert (o.status, o.kind) == ("enter", "998_offer_to_us")
    assert o.fields["note"].startswith("Example Insured 998 offer")


def test_the_other_sides_first_offer_after_our_demand_is_an_offer_and_its_next_a_counter_offer() -> None:
    first = one(doc("carrier_offer.eml.txt"), three(n(0, OFFER_15, "offer", 15000)), tab(DEMAND))
    ours = {"row": 2, "demand_amount": "85000", "demand_date": "2026-10-19", "note": "Our counter, per 'C.eml' email"}
    text = (FIX / "carrier_offer_again.eml.txt").read_text(encoding="utf-8").replace("$15,000.00", "$25,000.00")
    s = "Pat, Sample Mutual offers $25,000.00 to resolve all claims of your client."
    nxt = one(d.Doc("y", "Offer 11-09.eml", ".eml", text), three(n(0, s, "offer", 25000)), tab(DEMAND, OFFER, ours))
    assert (first.kind, nxt.kind) == ("offer", "counter_offer")


# -- the tab: same amount, two files, kept tabs, full tabs --------------------------------


def test_the_other_sides_same_amount_on_a_new_date_is_not_entered_and_the_firm_is_asked() -> None:
    s = "Pat, Sample Mutual offers $15,000.00 to resolve all claims of your client."
    o = one(doc("carrier_offer_again.eml.txt"), three(n(0, s, "offer", 15000)), tab(DEMAND, OFFER))
    assert (o.status, o.channel, o.row) == ("surfaced", "firm_email", 1)


RESENT = "Ann, our client again demands $100,000 to settle all claims; this demand is open for fourteen days."


def test_our_same_amount_on_a_new_date_from_another_file_is_a_new_row() -> None:
    o = one(doc("firm_demand_resent.eml.txt", "Demand again.eml"), three(n(0, RESENT, "demand", 100000)), tab(DEMAND))
    assert (o.status, o.row, o.fields["demand_date"]) == ("enter", 1, "2026-11-06")


def test_our_same_amount_on_a_new_date_from_the_same_file_or_an_unnamed_one_is_surfaced() -> None:
    same = one(doc("firm_demand_resent.eml.txt", "Demand 9-1.pdf"), three(n(0, RESENT, "demand", 100000)), tab(DEMAND))
    bare = one(
        doc("firm_demand_resent.eml.txt", "Demand again.eml"),
        three(n(0, RESENT, "demand", 100000)),
        tab({**DEMAND, "note": ""}),
    )
    assert (same.status, bare.status) == ("surfaced", "surfaced")


def test_an_event_already_on_the_tab_adds_nothing() -> None:
    o = one(doc("carrier_offer.eml.txt"), three(n(0, OFFER_15, "offer", 15000)), tab(DEMAND, OFFER))
    assert (o.status, o.row) == ("already_present", 1)


def test_a_date_only_row_is_the_same_offer() -> None:
    dated = {
        "row": 1,
        "offer_date": "2026-10-05",
        "note": "Sample Mutual offer (amount to be checked against the letter)",
    }
    o = one(doc("carrier_offer.eml.txt"), three(n(0, OFFER_15, "offer", 15000)), tab(DEMAND, dated))
    assert (o.status, o.row) == ("already_present", 1)


DEMAND_LETTER = "Our client demands $100,000 to settle all claims arising from this collision."


def test_two_files_of_one_event_make_one_row_from_the_oldest_file() -> None:
    old = doc("firm_demand_letter.txt", "Demand.pdf", saved="2026-09-01", file_id="a")
    copy = doc("firm_demand_letter.txt", "Demand copy.pdf", saved="2026-09-03", file_id="b")
    reads = {"a": three(n(0, DEMAND_LETTER, "demand", 100000)), "b": three(n(0, DEMAND_LETTER, "demand", 100000))}
    plan, out = d.decide_batch([copy, old], reads, tab(), FIRM, OTHER)
    assert [(o.file_id, o.status, o.row) for o in out] == [("a", "enter", 0), ("b", "already_present", 0)]
    assert plan.args == [{"row": 0, **out[0].fields}] and "'Demand.pdf'" in out[0].fields["note"]


def test_a_duplicate_file_of_one_offer_same_bytes_another_id_makes_one_row() -> None:
    first = doc("carrier_offer.eml.txt", "Offer.eml", saved="2026-10-05", file_id="f1")
    dup = doc("carrier_offer_duplicate.eml.txt", "Offer (2).eml", saved="2026-10-06", file_id="f2")
    assert first.text == dup.text
    reads = {"f1": three(n(0, OFFER_15, "offer", 15000)), "f2": three(n(0, OFFER_15, "offer", 15000))}
    plan, out = d.decide_batch([dup, first], reads, tab(DEMAND), FIRM, OTHER)
    assert [(o.file_id, o.status, o.row) for o in out] == [("f1", "enter", 1), ("f2", "already_present", 1)]
    assert len(plan.args) == 1 and "'Offer.eml'" in plan.args[0]["note"]


def test_reads_arrive_as_a_records_json_and_outcomes_leave_as_json() -> None:
    raw = [
        [{"message": 0, "sentence": OFFER_15, "kind": "offer", "amount": 15000, "by": "Sample Mutual"}],
        [{"message": 0, "sentence": OFFER_15, "kind": "offer", "amount": 15000}, {"message": "0"}, "junk"],
        "not a read",
    ]
    reads = d.named_from_json(raw)
    assert [len(r) for r in reads] == [1, 1, 0] and reads[0][0] == n(0, OFFER_15, "offer", 15000.0)
    assert d.named_from_json({"message": 0}) == [] and d.named_from_json(
        [[{"message": True, "sentence": "x", "kind": "offer"}]]
    ) == [[]]
    o = one(doc("carrier_offer.eml.txt", "Offer.eml"), reads, tab(DEMAND))
    assert o.status == "enter" and o.to_json()["fields"]["offer_amount"] == "15000"


def test_our_demand_and_their_offer_in_one_run_share_a_row() -> None:
    a = doc("firm_demand_letter.txt", "Demand.pdf", saved="2026-09-01", file_id="a")
    b = doc("carrier_offer.eml.txt", "Offer.eml", saved="2026-10-05", file_id="b")
    reads = {"a": three(n(0, DEMAND_LETTER, "demand", 100000)), "b": three(n(0, OFFER_15, "offer", 15000))}
    plan, out = d.decide_batch([b, a], reads, tab(), FIRM, OTHER)
    assert [(o.status, o.row) for o in out] == [("enter", 0), ("enter", 0)]
    assert "note" not in out[1].fields  # the paired row keeps the demand's note


def test_a_tab_the_firm_keeps_is_never_written() -> None:
    o = one(doc("carrier_offer.eml.txt"), three(n(0, OFFER_15, "offer", 15000)), tab(DEMAND, details="Firm notes"))
    assert (o.status, o.channel) == ("surfaced", "firm_email") and "kept by the firm" in o.reason


def test_a_full_tab_is_never_written_past_ten_rows() -> None:
    rows = [
        {"row": i, "demand_amount": str(1000 + i), "demand_date": "2026-01-01", "note": "Our demand"} for i in range(10)
    ]
    o = one(doc("carrier_offer.eml.txt"), three(n(0, OFFER_15, "offer", 15000)), tab(*rows))
    assert o.status == "surfaced" and "ten rows" in o.reason


# -- a carrier's acceptance ---------------------------------------------------------------

ACCEPTS = "Sample Mutual accepts your demand of $100,000 and will tender the policy limits."


def test_a_carriers_acceptance_by_email_is_its_own_row_naming_the_demand_it_answers() -> None:
    o = one(
        doc("carrier_acceptance.eml.txt", "RE Policy limits.eml"),
        three(n(0, ACCEPTS, "acceptance", 100000)),
        tab(DEMAND, OFFER),
    )
    assert (o.status, o.kind, o.row, o.answers_date) == ("enter", "acceptance", 2, "2026-09-01")
    assert o.fields == {
        "offer_date": "2026-10-22",
        "offer_amount": "100000",
        "note": "Sample Mutual acceptance; answers our demand of 9/1/26; from 'RE Policy limits.eml' email",
    }
    assert (o.party, o.date) == ("Sample Mutual", "2026-10-22")  # notice.py's words are built from these


def test_an_acceptance_letter_carries_its_amount_only_when_the_message_prints_it() -> None:
    s = "This confirms that Sample Mutual accepts your client's demand and agrees to pay $100,000 in exchange for a full release."
    printed = one(doc("acceptance_letter.txt", "Acceptance.pdf"), three(n(0, s, "acceptance", 100000)), tab(DEMAND))
    unprinted = one(doc("acceptance_letter.txt"), three(n(0, s, "acceptance", 250000)), tab(DEMAND))
    assert (printed.status, printed.fields.get("offer_amount"), printed.date) == ("enter", "100000", "2026-10-23")
    assert (unprinted.status, "offer_amount" in unprinted.fields) == ("enter", False)


def test_an_acceptance_with_no_dated_demand_of_ours_to_answer_is_surfaced() -> None:
    o = one(doc("carrier_acceptance.eml.txt"), three(n(0, ACCEPTS, "acceptance", 100000)), tab(OFFER))
    assert (o.status, o.channel) == ("surfaced", "triage") and "no dated demand" in o.reason


def test_an_acceptance_answers_the_demand_of_its_amount() -> None:
    later = {"row": 2, "demand_amount": "90000", "demand_date": "2026-10-10", "note": "Our counter, per 'C.eml' email"}
    o = one(doc("carrier_acceptance.eml.txt"), three(n(0, ACCEPTS, "acceptance", 100000)), tab(DEMAND, OFFER, later))
    assert o.answers_date == "2026-09-01"


def test_the_firm_saying_accept_is_not_a_carriers_acceptance() -> None:
    s = "Ann, our client demands the policy limits of $100,000 to settle this claim."
    o = one(doc("carrier_acceptance.eml.txt"), three(n(1, s, "acceptance")), tab(DEMAND))
    assert o.status == "surfaced" and "firm made" in o.reason


def test_an_acceptance_without_accepting_words_is_not_one() -> None:
    o = one(doc("carrier_acceptance.eml.txt"), three(n(0, "A release will follow.", "acceptance")), tab(DEMAND))
    assert o.status == "surfaced" and "plainly accept" in o.reason


def test_an_acceptance_already_entered_adds_nothing() -> None:
    entered = {
        "row": 2,
        "offer_amount": "100000",
        "offer_date": "2026-10-22",
        "note": "Sample Mutual acceptance; answers our demand of 9/1/26",
    }
    o = one(doc("carrier_acceptance.eml.txt"), three(n(0, ACCEPTS, "acceptance", 100000)), tab(DEMAND, OFFER, entered))
    assert o.status == "already_present"


def test_an_acceptance_answers_a_date_only_demand_row() -> None:
    date_only = {"row": 0, "demand_date": "2026-09-01", "note": "Our demand (amount to be checked against the letter)"}
    o = one(doc("carrier_acceptance.eml.txt"), three(n(0, ACCEPTS, "acceptance", 100000)), tab(date_only))
    assert (o.status, o.answers_date) == ("enter", "2026-09-01")


# -- a matter leaving Open ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "holds", "retries", "planned"),
    [
        ("Open", 0, 0, True),
        ("Closed", 1, 0, True),
        ("Closed", 0, 2, True),
        ("Closed", 0, 0, False),
        ("Pending", 0, 0, False),
    ],
)
def test_a_matter_leaving_open_stays_planned_while_it_has_an_open_hold_or_retry(
    status: str, holds: int, retries: int, planned: bool
) -> None:
    assert d.still_planned(status, holds, retries) is planned


def test_short_forms_are_read_in_cents() -> None:
    assert {1_500_000, 150_000_000, 125_000_000} <= d.sentence_cents("15k, or $1.5 million, or 1.25M")


# -- who it is with: the matter's known other side ---------------------------------------


def test_a_demand_to_the_known_adjuster_is_entered_and_with_nothing_known_is_surfaced() -> None:
    known = one(doc("firm_demand_letter.txt", "Demand.pdf"), three(n(0, DEMAND_LETTER, "demand", 100000)), tab())
    unknown = one(doc("firm_demand_letter.txt"), three(n(0, DEMAND_LETTER, "demand", 100000)), tab(), d.Other())
    assert known.status == "enter"
    assert (unknown.status, unknown.channel) == ("surfaced", "triage") and "known other side" in unknown.reason


def test_the_tabs_own_parties_are_known_other_side() -> None:
    s = "Ann, in response to your offer of $15,000, our client will resolve this claim for $85,000."
    text = (
        (FIX / "firm_counter.eml.txt")
        .read_text(encoding="utf-8")
        .replace("Ann Adjuster <ann.adjuster@samplemutual.example>", "Sample Mutual Claims")
    )
    dc = d.Doc("c", "Counter.eml", ".eml", text)
    plan, out = d.decide_batch([dc], {"c": three(n(0, s, "counter_offer", 85000))}, tab(DEMAND, OFFER), FIRM, d.Other())
    assert [o.status for o in out] == ["enter"]
    assert d.Other().with_tab(tab(DEMAND, OFFER)).names == ("Sample Mutual",)


def test_the_firms_lien_reduction_letter_is_never_a_demand() -> None:
    s = "Our client offers $5,000 to resolve your lien in full."
    o = one(doc("firm_lien_reduction.txt"), three(n(0, s, "demand", 5000), n(0, s, "counter_offer", 5000)), tab(DEMAND))
    assert (o.status, o.channel) == ("surfaced", "triage") and "known other side" in o.reason


def test_an_acceptance_from_a_sender_not_the_known_other_side_is_surfaced() -> None:
    s = "We accept your demand of $100,000 and will pay on receipt of a release."
    o = one(doc("acceptance_unknown_sender.eml.txt"), three(n(0, s, "acceptance", 100000)), tab(DEMAND))
    assert (o.status, o.channel) == ("surfaced", "triage") and "sender" in o.reason


def test_a_firm_name_matches_only_as_the_whole_phrase() -> None:
    firm = d.Firm(frozenset(), ("Pat Lawyer",))
    assert firm.holds("Pat Lawyer <p@x.example>") and firm.holds("pat  lawyer")
    assert not firm.holds("Patricia Lawyerly <p@x.example>") and not firm.holds("Ann Lawyer <a@x.example>")


def test_a_single_word_is_never_a_firm_name() -> None:
    with pytest.raises(ValueError, match="whole phrase"):
        d.Firm(frozenset({"firmlaw.example"}), ("Example Law Group", "Lawyer"))


def test_an_adjuster_whose_surname_is_a_firm_word_is_the_other_side() -> None:
    s = "Sample Mutual offers $16,500 to resolve all claims of your client."
    o = one(doc("adjuster_firm_surname.eml.txt", "Offer.eml"), three(n(0, s, "offer", 16500)), tab(DEMAND))
    assert (o.status, o.side, o.kind) == ("enter", "theirs", "offer")


# -- an acceptance accepts -----------------------------------------------------------------

REFUSALS = [
    "Sample Mutual will not accept your demand of $100,000.",
    "Sample Mutual cannot accept your demand of $100,000 at this time.",
    "Sample Mutual can\u2019t accept your demand of $100,000 at this time.",
    "Sample Mutual is unable to accept your demand of $100,000 at this time.",
    "Sample Mutual declines to accept your demand of $100,000 at this time.",
    "Sample Mutual rejects your figure and does not accept your demand of $100,000.",
    "Sample Mutual will accept your demand of $100,000 only if a full release is signed.",
    "Sample Mutual accepts your demand of $100,000, subject to a lien review.",
    "Sample Mutual would accept your demand of $100,000 if the medical liens are waived.",
    "Sample Mutual accepts your demand of $100,000 but will pay it over two years.",
    "Sample Mutual never accepts a demand of $100,000 on these facts.",
    "Rather than accept your demand of $100,000, Sample Mutual counters at $60,000.",
]


@pytest.mark.parametrize("sentence", REFUSALS)
def test_a_negated_or_conditional_acceptance_is_surfaced(sentence: str) -> None:
    text = (FIX / "carrier_acceptance.eml.txt").read_text(encoding="utf-8").replace(ACCEPTS, sentence)
    dc = d.Doc("r", "RE.eml", ".eml", text)
    o = one(dc, three(n(0, sentence, "acceptance", 100000)), tab(DEMAND))
    assert o.status == "surfaced" and "plainly accept" in o.reason


def test_a_plain_acceptance_still_enters() -> None:
    s = "Sample Mutual accepts your policy limits demand of $100,000.00."
    text = (FIX / "carrier_acceptance.eml.txt").read_text(encoding="utf-8").replace(ACCEPTS, s)
    o = one(d.Doc("p", "RE.eml", ".eml", text), three(n(0, s, "acceptance", 100000)), tab(DEMAND))
    assert (o.status, o.fields.get("offer_amount")) == ("enter", "100000")
    assert d.accepts("We accept. We will pay $100,000.00 on the release.")
