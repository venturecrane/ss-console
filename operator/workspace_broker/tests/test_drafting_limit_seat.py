"""The drafting cost limit on the seat: the two emails, the hold, the yes and the answer. Every value is invented."""

from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace

import pytest

from document_deliverables.plumbing import ops
from workspace_broker import drafting_usage as du
from workspace_broker import drafting_usage_mail as mail
from workspace_broker import drafting_usage_seat as usage_seat
from workspace_broker import drafting_usage_store as store
from workspace_broker import handed, handed_return, smd_owed
from workspace_broker.tests import test_reply_binding as rb
from workspace_broker.tests.drafting_limit_kit import FIRST, SECOND, SMD, STAFF, Firm
from workspace_broker.tests.test_drafting_usage import NEXT, ONE, THREE, TWO, close, deliver, owe, payload, run


@pytest.fixture
def firm(tmp_path, monkeypatch) -> Firm:
    return Firm(tmp_path, monkeypatch)


# ---- the emails --------------------------------------------------------------------------------------------


def test_the_warning_goes_once_to_the_firms_administrators_and_smd_is_copied(firm):
    firm.spend(2800)
    firm.spend(2905)
    firm.spend(2905.1)
    assert firm.mails() == [
        {
            "to": [FIRST, SECOND],
            "cc": [SMD],
            "subject": "Drafting has reached $2,800 of this cycle's $3,500 cap",
            "text": "Drafting for this billing cycle has reached $2,800 of the $3,500 cap. The cycle ends February 14. "
            "Nothing has changed, and we are still drafting. If you expect to need more this cycle, tell us the amount "
            "you would like to approve.\n\nThanks,",
        }
    ]


def test_the_warning_says_the_total_reached_to_the_cent(firm):
    firm.spend(2816.4)
    assert "has reached $2,816.40 of the $3,500 cap" in firm.mails()[0]["text"]


def test_the_warning_still_goes_after_an_opening_amount(firm):
    window = du.cycle_of(firm.at, firm.broker.customer_path)
    store.record(firm.folder / "audit.db", window, store.OPENING, 1000.0, through="2027-01-19", at=firm.at)
    firm.spend(1799)
    assert firm.mails() == []
    firm.spend(1800)
    firm.spend(1900)
    assert [m["subject"] for m in firm.mails()] == ["Drafting has reached $2,800 of this cycle's $3,500 cap"]


def test_the_warning_still_goes_after_an_answered_question_and_an_early_yes(firm):
    firm.spend(100)
    ref = firm.writes("Where are we on drafting this month?")
    assert firm.call("drafting_usage_read", message_ref=ref)["sent"] is True
    assert firm.approve("Go up to $5,000 for this cycle", amount=5000, n=2)["outcome"] == "approved"
    before = len(firm.mails())
    firm.spend(2800)
    firm.spend(2900)
    assert [m["subject"] for m in firm.mails()[before:]] == ["Drafting has reached $2,800 of this cycle's $5,000 cap"]


def test_a_jump_past_both_amounts_sends_the_cap_email_alone(firm):
    firm.spend(2700)
    firm.spend(3600)
    (mail,) = firm.mails()
    assert mail["subject"] == "Drafting has reached this cycle's $3,500 cap"
    assert mail["text"] == (
        "Drafting for this billing cycle has reached the $3,500 cap. Anything already underway will be finished. New "
        "drafting will start by itself once Dana or Robin approves a higher amount for this cycle, or on February 15. "
        "Everything else continues as usual. We suggest approving up to $4,500.00 for this cycle. Is that all right, "
        "or would you like a different amount?\n\nThanks,"
    )


def test_with_no_names_authored_the_cap_email_says_you(firm):
    text = (firm.folder / "customer.yaml").read_text().replace("full_name", "note")
    (firm.folder / "customer.yaml").write_text(text)
    firm.spend(3600)
    assert "once you approve a higher amount" in firm.mails()[0]["text"]


def test_after_a_yes_the_cap_email_goes_again_only_at_the_new_amount(firm):
    firm.spend(3500)
    assert firm.approve("Yes, that's fine")["outcome"] == "approved"
    firm.spend(4000)
    assert len(firm.mails()) == 1
    firm.spend(4500)
    assert [m["subject"] for m in firm.mails()][1:] == ["Drafting has reached this cycle's $4,500 cap"]


def test_a_send_whose_outcome_is_unknown_is_never_repeated_and_smd_is_paged(firm):
    firm.box.post_status = 503
    assert firm.spend(3500)["kept"] == [ONE]
    firm.box.post_status = None
    firm.spend(3600)
    assert len(firm.mails()) == 1 and firm.pages() == ["drafting_email_failed"]


def test_a_send_graph_refused_is_tried_again(firm):
    firm.box.post_status = 403
    firm.spend(3500)
    firm.box.post_status = None
    firm.spend(3600)
    firm.spend(3601)
    assert len(firm.mails()) == 2 and firm.pages() == ["drafting_email_failed"]


@pytest.mark.parametrize("refused", [400, 403, 429])
def test_an_email_that_did_not_go_is_tried_on_the_seats_clock_once_an_hour(firm, monkeypatch, refused):
    """No report may come again once nothing is underway, and the waiting requests would never be explained. SMD is
    told at the first refusal, and once: an address that is refused for good would never go."""
    clock = [1000.0]
    monkeypatch.setattr(mail.time, "monotonic", lambda: clock[0])
    firm.box.post_status = refused
    firm.spend(3500)
    mail.tick(firm.broker)
    mail.tick(firm.broker)
    assert len(firm.mails()) == 2 and firm.pages() == ["drafting_email_failed"]
    firm.box.post_status, clock[0] = None, 4601.0
    mail.tick(firm.broker)
    mail.tick(firm.broker)
    assert len(firm.mails()) == 3


def test_the_workspace_takes_the_seats_own_answer_and_a_report_sent_again_changes_nothing(firm):
    """2026-12-31: the workspace asked for a list the seat never sends, so every report was sent whole again."""
    owe(firm.folder, ONE, "medchron")
    door = SimpleNamespace(call=lambda op, **args: firm.call(op, root=True, **args))
    report = [payload(ONE, run("worker-1", "worker", 2800)), payload(TWO, run("worker-1", "worker", 5))]
    window = du.cycle_of(firm.at, firm.broker.customer_path)
    billed = []
    for _ in range(2):
        assert ops.usage_report(door, requests=report) == {"ok": True, "kept": [ONE], "unknown": [TWO]}
        settings = du.settings_from_customer_yaml(firm.broker.customer_path)
        billed.append(store.cycle_totals(firm.folder / "audit.db", window, settings)[0].billed)
    assert billed == [2800, 2800] and len(firm.mails()) == 1


# ---- a firm without the block ------------------------------------------------------------------------------


def test_without_the_block_costs_are_kept_and_nothing_else_happens(tmp_path, monkeypatch):
    firm = Firm(tmp_path, monkeypatch, limit="")
    assert firm.spend(99999)["kept"] == [ONE]
    owe(firm.folder, TWO, "drafting", claimed="")
    row = firm.call("handed_row", root=True, owed_id=TWO)["row"]
    assert row["claimed_at"] and "seat_paused" not in row
    mail.tick(firm.broker)
    ref = firm.writes("Where are we on drafting this month?")
    assert firm.call("drafting_usage_read", message_ref=ref) == {"ok": True, "outcome": "no_limit", "sent": False}
    assert firm.approve("Yes")["outcome"] == "no_limit"
    assert firm.box.bodies == [] and firm.pages() == []
    from workspace_broker.participant_fence import LANE_DRAFTING_COST, seat_facts

    assert seat_facts(firm.broker.customer_path).lanes[LANE_DRAFTING_COST] == frozenset()


# ---- the hold ----------------------------------------------------------------------------------------------


def _read(firm: Firm, rid: str) -> str:
    """How the workspace's read of a row is answered: its word, "" for one it may begin."""
    got = firm.call("handed_row", root=True, owed_id=rid)
    assert got["ok"] is True
    assert bool(got["row"]["claimed_at"]) is ("seat_paused" not in got["row"])
    return got["row"].get("seat_paused", "")


def _owed(firm: Firm, rid: str) -> sqlite3.Row:
    conn = store.connect(firm.folder / "audit.db")
    try:
        return conn.execute("SELECT * FROM smd_owed WHERE id = ?", (rid,)).fetchone()
    finally:
        conn.close()


def test_new_drafting_waits_at_the_cap_and_starts_after_a_yes(firm):
    firm.spend(3500)
    owe(firm.folder, TWO, "drafting", claimed="", deadline_at="2020-01-01T00:00:00.000Z")
    assert _read(firm, TWO) == _read(firm, TWO) == "awaiting_approval"
    assert _owed(firm, TWO)["hold_at"]
    assert handed.sweep(str(firm.folder / "audit.db"), firm.broker.ledger.append) == []
    assert rb._rows(firm.broker, "TASK_STARTED") == []
    firm.approve("Yes, that's fine")
    assert _read(firm, TWO) == ""
    row = _owed(firm, TWO)
    assert row["hold_at"] == "" and row["deadline_at"] > "2026"


def test_what_never_waits(firm):
    """Included work, a request holding any, work already begun, and a change to a delivered document."""
    firm.spend(3600)
    owe(firm.folder, TWO, "drafting", "records", claimed="")
    assert _read(firm, TWO) == ""
    owe(firm.folder, THREE, "drafting")
    assert _read(firm, THREE) == ""
    earlier, change = "01JZZZZZZZZZZZZZZZZZZZZZZ4", "01JZZZZZZZZZZZZZZZZZZZZZZ5"
    owe(firm.folder, earlier, "drafting", claimed="2026-12-19T00:00:00Z", thread="T-1")
    deliver(firm.folder, earlier, "2027-01-19T00:00:00Z")
    owe(firm.folder, change, "drafting", claimed="", thread="T-1")
    assert _read(firm, change) == ""


@pytest.mark.parametrize("kind, form, files", [("drafting", "answer", "[]"), ("records", "carried", "[]")])
def test_new_drafting_waits_in_a_thread_that_only_had_an_answer_or_papers(firm, kind, form, files):
    firm.spend(3600)
    owe(firm.folder, TWO, kind, claimed="2026-12-19T00:00:00Z", thread="T-1")
    deliver(firm.folder, TWO, "2027-01-19T00:00:00Z", form, files)
    owe(firm.folder, THREE, "demand", claimed="", thread="T-1")
    assert _read(firm, THREE) == "awaiting_approval"


def test_two_requests_read_just_under_the_cap_both_begin(firm):
    firm.spend(3499)
    for rid in (TWO, THREE):
        owe(firm.folder, rid, "drafting", claimed="")
    assert [_read(firm, TWO), _read(firm, THREE)] == ["", ""]


def test_the_next_cycle_starts_a_waiting_request_and_last_cycles_yes_does_not_carry(firm):
    firm.spend(3500)
    firm.approve("Yes")
    firm.spend(4500)
    owe(firm.folder, TWO, "drafting", claimed="")
    assert _read(firm, TWO) == "awaiting_approval"
    firm.at = NEXT.replace("Z", ".000Z")
    assert _read(firm, TWO) == ""
    assert firm.ask(n=9) == (
        "Drafting from February 15 to March 14: no costs have been recorded yet, so there is no figure to give. The "
        "cap is $3,500.00.\n\nThanks,"
    )
    assert firm.approve("Yes", n=10)["outcome"] == "not_a_yes"  # to last cycle's email


MORE = "To approve more, please reply with the total you would like for this cycle."
NOTHING_YET = f" Nothing has been approved yet. {MORE}\n\nThanks,"


@pytest.mark.parametrize("spent", [3500, 2800])  # the cap email's thread, and the warning's
@pytest.mark.parametrize("words, amount", [("Yes, go up to $5,000 for this cycle", 5000), ("Make it 6k", 6000)])
def test_an_amount_in_the_thread_of_last_cycles_email_raises_nothing(firm, spent, words, amount):
    """FALSIFIER: take the amount wherever it is written, and the new month's cap is last month's yes."""
    firm.spend(spent)
    firm.at = "2027-02-15T00:30:00.000Z"
    assert firm.approve(words, amount=amount)["outcome"] == "not_a_yes"
    assert _approvals(firm) == []
    assert firm.replies()[0].startswith("Drafting from February 15 to March 14: ")
    assert firm.replies()[0].endswith(NOTHING_YET)
    assert firm.approve(words, amount=amount, thread="CONV-NEW", n=2)["outcome"] == "approved"


@pytest.mark.parametrize("words, amount, usd", [("Yes", None, 4500.0), ("Go to $5,000", 5000, 5000.0)])
def test_a_yes_sent_before_the_turn_and_handled_after_it_is_for_the_cycle_it_was_sent_in(firm, words, amount, usd):
    firm.spend(3500)
    firm.at = "2027-02-14T23:59:00.000Z"
    ref = firm.writes(words)
    firm.at = "2027-02-15T00:10:00.000Z"
    ask = {"message_ref": ref, "said": "yes", "amount": amount, "words": words}
    assert firm.call("drafting_usage_approve", **ask)["outcome"] == "approved"
    got = firm.rows("SELECT cycle_start, usd FROM drafting_usage_events WHERE what = 'approval'")
    assert got == [("2027-01-15T00:00:00.000Z", usd)]
    assert "for the cycle ending February 14." in firm.replies()[0]


@pytest.mark.parametrize("words, said", [("Another thousand is fine", "unclear"), ("Yes, go ahead", "yes")])
def test_who_wrote_about_spending_more_and_approved_nothing_is_told_what_to_write(firm, words, said):
    firm.spend(3500)
    assert firm.approve(words, said=said, thread="CONV-OTHER")["outcome"] == "not_a_yes"
    assert firm.replies()[0].endswith(NOTHING_YET)


def test_a_no_and_a_plain_question_are_not_told_how_to_approve(firm):
    firm.spend(3500)
    firm.approve("No, leave it there", said="no")
    firm.ask(n=2)
    assert len(firm.replies()) == 2 and not any(MORE in text for text in firm.replies())


def test_nothing_has_been_approved_is_never_said_where_an_earlier_yes_stands(firm):
    firm.spend(3500)
    firm.approve("Yes")
    firm.approve("Another thousand is fine", said="unclear", n=2)
    assert "Dana approved the $4,500.00" in firm.replies()[1] and firm.replies()[1].endswith(f" {MORE}\n\nThanks,")
    assert "Nothing has been approved" not in firm.replies()[1]


def test_a_day_the_opening_amount_does_not_cover_keeps_the_figure_at_least(firm):
    owe(firm.folder, ONE, "medchron")
    sent = payload(ONE, run("worker-1", "worker", 100), run("recipe-1", du.NOT_RECORDED, 900))
    firm.call("usage_report", root=True, requests=[sent])
    window, db = du.cycle_of(firm.at, firm.broker.customer_path), firm.folder / "audit.db"
    for n, (day, at_least) in enumerate(((17, True), (20, False)), 1):
        store.record(db, window, store.OPENING, 10, through=f"2027-01-{day}", at=firm.at)
        assert ("at least $110.00" in firm.ask(n=n)) is at_least


@pytest.mark.parametrize("broken", ["drafting_cost_limit: {per_cycle_usd: soon}", "drafting_cost_limit: 5"])
def test_a_setting_that_cannot_be_read_holds_nothing_and_smd_is_paged_once(firm, broken):
    firm.spend(3500)
    firm.settings(broken)
    owe(firm.folder, TWO, "drafting", claimed="")
    owe(firm.folder, THREE, "drafting", claimed="")
    assert [_read(firm, TWO), _read(firm, THREE)] == ["", ""]
    assert firm.spend(3600)["kept"] == [ONE]
    assert firm.pages() == ["drafting_limit_unread"]
    ref = firm.writes("Where are we?")
    assert firm.call("drafting_usage_read", message_ref=ref)["outcome"] == "limit_unread"


def test_costs_that_cannot_be_read_hold_nothing(firm):
    firm.spend(3500)
    conn = sqlite3.connect(firm.folder / "audit.db")
    with conn:
        conn.execute("UPDATE drafting_usage_runs SET models = 'not json'")
    conn.close()
    owe(firm.folder, TWO, "drafting", claimed="")
    assert _read(firm, TWO) == "" and firm.pages() == ["drafting_limit_unread"]


def test_an_alert_about_no_one_task_is_kept_once_in_either_spelling(firm):
    """What it is about is no task's id. One kept before 2026-12-31 says it under ``job_id`` and is never rewritten.
    FALSIFIER: hear the one spelling alone, and SMD is paged for the same thing again."""
    usage_seat.page_once(firm.broker, "drafting_limit_unread", "month", "why")
    conn = sqlite3.connect(firm.folder / "audit.db")
    [(raw,)] = conn.execute("SELECT metadata FROM audit_log WHERE action_type = 'DELIVERY_PROOF_FAILED'").fetchall()
    kept = json.loads(raw)
    assert (kept.pop("task_id"), "job_id" in kept) == ("month", False)
    usage_seat.page_once(firm.broker, "drafting_limit_unread", "month", "why")
    assert firm.pages() == ["drafting_limit_unread"]
    with conn:
        conn.execute(
            "UPDATE audit_log SET metadata = ? WHERE action_type = 'DELIVERY_PROOF_FAILED'",
            (json.dumps({**kept, "job_id": "month"}),),
        )
    conn.close()
    usage_seat.page_once(firm.broker, "drafting_limit_unread", "month", "why")
    assert firm.pages() == ["drafting_limit_unread"]


def test_the_open_read_the_health_checks_use_carries_the_hold(firm):
    firm.spend(3500)
    owe(firm.folder, TWO, "drafting", claimed="")
    _read(firm, TWO)
    assert [
        r["hold_at"] != "" for r in smd_owed.open_items(str(firm.folder / "audit.db"))["owed"] if r["id"] == TWO
    ] == [True]


# ---- the yes -----------------------------------------------------------------------------------------------


def _approvals(firm: Firm) -> list[tuple]:
    return firm.rows("SELECT usd, who, words FROM drafting_usage_events WHERE what = 'approval' ORDER BY n")


def test_a_plain_yes_approves_what_the_cap_email_named_and_the_seconds_changes_nothing(firm):
    firm.spend(3500)
    assert firm.approve("Yes, that's fine") == {"ok": True, "outcome": "approved", "sent": True}
    assert firm.approve("ok with me", sender=SECOND, n=2)["outcome"] == "nothing_changes"
    said = (
        "Drafting is approved up to $4,500.00 for the cycle ending February 14. Anything waiting will start by itself."
        "\n\nThanks,"
    )
    assert firm.replies() == [said, said]
    assert _approvals(firm) == [(4500.0, FIRST, "Yes, that's fine")]


def test_the_same_email_handled_twice_is_one_approval_and_one_reply(firm):
    firm.spend(3500)
    firm.approve("Go to $5,000", amount=5000)
    assert firm.approve("Go to $5,000", amount=5000)["sent"] is False
    assert len(_approvals(firm)) == len(firm.replies()) == 1


def test_a_reply_that_does_not_go_never_loses_the_yes(firm):
    firm.spend(3500)
    firm.box.post_status = 503
    assert firm.approve("Yes")["sent"] is False
    assert _approvals(firm) == [(4500.0, FIRST, "Yes")]


def test_yes_go_ahead_about_something_else_approves_nothing(firm):
    firm.spend(3500)
    assert firm.approve("Yes, go ahead", thread="CONV-OTHER")["outcome"] == "not_a_yes"
    assert _approvals(firm) == [] and firm.replies()[0].startswith("Drafting from January 15 to February 14: ")
    assert firm.approve("Yes, bump it to 5k", amount=5000, thread="CONV-OTHER", n=2)["outcome"] == "approved"


def test_a_plain_yes_to_the_warning_approves_nothing(firm):
    firm.spend(2800)
    assert firm.approve("Yes")["outcome"] == "not_a_yes" and _approvals(firm) == []


@pytest.mark.parametrize("sender", [STAFF, SMD])
def test_nobody_but_the_firms_administrators_approves_or_is_told_a_figure(firm, sender):
    firm.spend(3500)
    assert firm.approve("Yes, up to $9,000", amount=9000, sender=sender)["outcome"] == "not_an_administrator"
    assert _approvals(firm) == []
    line = "Drafting usage is shared with the firm's administrators. Dana or Robin can ask me for it at any time."
    assert firm.replies() == [line + "\n\nThanks,"] and firm.ask(sender, n=2) == line + "\n\nThanks,"


@pytest.mark.parametrize(
    "unique, body",
    [
        ("See below.\n\nFrom: Robin Birch\nSent: Monday\n\nYes, that's fine", ""),
        ("From: Robin Birch\nSent: Monday\n\nYes, that's fine", ""),
        ("", "From: Robin Birch\nSent: Monday\n\nYes, that's fine"),
        ("Thoughts?\n> Yes, that's fine", ""),
    ],
)
def test_a_forwarded_or_quoted_yes_is_refused_and_nothing_is_sent(firm, unique, body):
    firm.spend(3500)
    got = firm.approve(unique, given="Yes, that's fine", body=body)
    assert got["outcome"] == "not_their_words" and got["sent"] is False
    assert _approvals(firm) == [] and firm.replies() == []


def test_an_amount_below_the_spend_is_kept_and_the_reply_says_what_happens(firm):
    firm.spend(3700)
    assert firm.approve("Go to $3,600", amount=3600)["outcome"] == "approved"
    assert firm.replies()[0] == (
        "Drafting is approved up to $3,600.00 for the cycle ending February 14. Drafting has already reached "
        "$3,700.00, so new drafting will start once a higher amount is approved, or on February 15.\n\nThanks,"
    )
    owe(firm.folder, TWO, "drafting", claimed="")
    assert _read(firm, TWO) == "awaiting_approval"


def test_an_amount_misread_never_approves_more_than_was_asked(firm):
    firm.spend(3500)
    firm.approve("Cap it at four thousand", amount=40000)
    assert _approvals(firm)[0][0] == 4500.0


# ---- the answer --------------------------------------------------------------------------------------------


def test_the_answer_an_administrator_gets(firm):
    firm.spend(1204.10)
    owe(firm.folder, TWO, "drafting", klass="discovery_response")
    owe(firm.folder, THREE, "drafting", klass="mediation_brief")
    sent = [
        payload(TWO, run("worker-1", "worker", 388.20), delivered=False),
        payload(THREE, run("worker-1", "worker", 320.10)),
    ]
    firm.call("usage_report", root=True, requests=sent)
    assert firm.ask() == (
        "Drafting from January 15 to February 14: $1,912.40 so far of the $3,500.00 cap, $1,587.60 left. $1,524.20 is "
        "for finished documents and $388.20 is for work underway. Medical chronologies $1,204.10; discovery responses "
        "$388.20; mediation briefs $320.10. Work underway now is added as each step finishes. Current as of 3:00 am "
        "today.\n\nThanks,"
    )


def test_the_answer_names_the_estimate_the_yes_and_what_waits(firm):
    firm.spend(3500)
    window = du.cycle_of(firm.at, firm.broker.customer_path)
    db = firm.folder / "audit.db"
    store.record(db, window, store.OPENING, 640, through="2027-01-31", at=firm.at)
    owe(firm.folder, TWO, "drafting", claimed="")
    _read(firm, TWO)
    firm.approve("Yes")
    firm.at = "2027-01-22T10:00:00.000Z"
    said = firm.ask(n=2)
    assert "$4,140.00 so far of the $4,500.00 cap, $360.00 left. $3,500.00 is for finished documents" in said
    assert "Dana approved the $4,500.00 for this cycle. 1 request is waiting" in said
    assert "Current as of 3:00 am on January 20. This includes an estimate of $640.00 for January 15 to 31." in said


def test_a_figure_known_to_miss_something_is_never_a_clean_total(firm):
    assert firm.ask() == (
        "Drafting from January 15 to February 14: no costs have been recorded yet, so there is no figure to give. The "
        "cap is $3,500.00.\n\nThanks,"
    )
    owe(firm.folder, ONE, "medchron")
    sent = payload(ONE, run("worker-1", "worker", 100), run("recipe-1", du.NOT_RECORDED, 900, minute=1))
    firm.call("usage_report", root=True, requests=[json.loads(json.dumps(sent))])
    said = firm.ask(n=2)
    assert "at least $100.00 so far of the $3,500.00 cap." in said and " left" not in said
    assert "Some drafting done before we began recording costs by step is not in this figure yet." in said


def test_an_undelivered_request_leaves_the_total(firm):
    firm.spend(3500, delivered=False)
    owe(firm.folder, TWO, "drafting", claimed="")
    assert _read(firm, TWO) == "awaiting_approval"
    close(firm.folder, ONE)
    assert _read(firm, TWO) == ""


@pytest.mark.parametrize("day", ["", "chronology_package_cycle_anchor_day: '15'"])
def test_with_no_cycle_day_nothing_waits_no_figure_is_given_and_smd_is_told_once(firm, day):
    """FALSIFIER: fall back to the calendar month, and the cycle and the bill are wrong."""
    path = firm.folder / "customer.yaml"
    path.write_text(path.read_text().replace("chronology_package_cycle_anchor_day: 15", day))
    assert firm.spend(9000)["kept"] == [ONE]
    owe(firm.folder, TWO, "drafting", claimed="")
    assert _read(firm, TWO) == ""
    ref = firm.writes("Where are we on drafting this month?")
    assert firm.call("drafting_usage_read", message_ref=ref) == {"ok": True, "outcome": "limit_unread", "sent": False}
    assert firm.mails() == firm.replies() == [] and firm.pages() == ["drafting_limit_unread"]


def test_read_row_alone_holds_nothing(tmp_path):
    """Its other callers pass no hold, and a row is claimed as before."""
    rb.ledger_at(tmp_path)
    owe(tmp_path, ONE, "drafting", claimed="")
    assert handed_return.read_row(str(tmp_path / "audit.db"), ONE)["claimed_at"]
