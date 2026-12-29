"""What a run does with a real event it cannot enter, and with a record read under other instructions
(``jobs.negotiation.enter_outcomes``): who hears, how often, and what is read again. Every run goes through the
real take, plan, writer and broker ledger (``negotiation_ws_kit``). Made-up matters, files and words only."""

from __future__ import annotations

import io
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Any

import docx
import pytest
from negotiation_ws_kit import M1, Seat, carrier_email, eml, read, said, three

from jobs import arrivals
from jobs.negotiation import named as nm, state as state_mod
from jobs.workspace_write import DONE

M2 = "22222222-2222-4222-8222-222222222222"
OFFER = "We are authorized to offer $15,000 to resolve all claims."
ACCEPT = "We accept your policy limits demand and will issue payment on receipt of the release."
LIMITS = "Our client demands payment of the full policy limits within thirty days."
ELSEWHERE = {"about": {"matter": "another_matter", "words": "Dana Example"}}


def _seat(tmp_path, monkeypatch, *mids: str) -> Seat:
    seat = Seat(tmp_path, monkeypatch)
    for n, mid in enumerate(mids or (M1,)):
        seat.sb.matter(mid, number=f"20012{n}", title="Example v. Other")
        seat.sb.add_file(f"{mid[0]}-intake", "Intake", b"intake", "2026-09-01T00:00:00Z", mid=mid, ext=".pdf")
        arrivals.commit("negotiation", mid, seat.sb.list_files(mid), data=seat.state)
    return seat


def _run(seat: Seat, capsys: Any, reads: dict[str, Any], **changed: Any) -> tuple[str, dict[str, Any]]:
    job = seat.submit()
    seat.take(job)
    plan = seat.plan(job, capsys)
    code, out = seat.enter(job, {**seat.record(job, plan, reads), **changed}, capsys)
    assert code == DONE, out
    return job, out


def _held(seat: Seat) -> list[dict[str, Any]]:
    return state_mod.load(seat.state / state_mod.HELD, [])


def _alerts(seat: Seat) -> list[str]:
    return [a["code"] for a in seat.client.alerts]


# -- the wrong matter -----------------------------------------------------------------------


def test_a_package_copied_to_a_second_matter_enters_on_its_own_and_smd_hears_once_for_the_other(
    tmp_path, monkeypatch, capsys
):
    seat = _seat(tmp_path, monkeypatch, M1, M2)
    for n in range(5):
        for mid in (M1, M2):
            body = f"Letter {n}. {OFFER}" if n else ACCEPT
            seat.sb.add_file(
                f"{mid[0]}-{n}", f"Offer {n}", carrier_email(body, 5 + n), f"2026-10-1{n}T0:00:00Z", mid=mid
            )
    reads = {}
    for n in range(5):
        event = (OFFER, "offer", 15000) if n else (ACCEPT, "acceptance", None)
        reads[f"1-{n}"] = three(read(0, *event)) if n < 2 else [[], [], []]
        reads[f"2-{n}"] = three(read(0, *event, **ELSEWHERE))
    job, _out = _run(seat, capsys, reads)
    assert len(seat.sb.tabs[M1][0]["rows"]) == 2 and seat.sb.tabs[M2][0]["rows"] == {}
    notices = seat.notices(job)
    assert len(notices) == 2 and all("200120" in n["text"] for n in notices)
    (hold,) = _held(seat)
    assert (hold["matter_id"], hold["kind"], hold["files"]) == (M2, nm.ANOTHER, [f"2-{n}" for n in range(5)])
    assert _alerts(seat) == ["review_held"]
    # Settled: the next run reads none of them again.
    job = seat.submit()
    seat.take(job)
    assert seat.plan(job, capsys)["planned"] == []
    state_mod.purge_matter(seat.state, M2)
    assert _held(seat) == []


@pytest.mark.parametrize(
    "answer",
    [{"about": {"matter": "cannot_tell", "words": ""}}, {"accepts": False}],
    ids=["no_matter_shown", "conditional"],
)
def test_an_acceptance_that_cannot_be_entered_is_held_for_smd_and_the_firm_is_told_nothing(
    tmp_path, monkeypatch, capsys, answer
):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("a1", "Acceptance", carrier_email(ACCEPT, 5), "2026-10-05T17:00:00Z")
    job, _out = _run(seat, capsys, {"a1": three(read(0, ACCEPT, "acceptance", None, **answer))})
    assert seat.sb.writes == [] and seat.notices(job) == [] and _alerts(seat) == ["review_held"]
    assert [h["file_id"] for h in _held(seat)] == ["a1"]
    assert "a1" in arrivals.cursor("negotiation", M1, data=seat.state)


# -- unsettled: SMD hears in the run that found it, the firm only at the last try ------------------


def test_an_event_two_reads_name_and_code_cannot_enter_pages_smd_at_once_and_the_firm_at_the_end(
    tmp_path, monkeypatch, capsys
):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("o1", "Offer", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    unquoted = read(0, OFFER, "offer", 15000, to=said("our_firm", "words that are not there"))
    for n in range(3):
        job, _out = _run(seat, capsys, {"o1": three(unquoted)})
        assert _alerts(seat) == ["review_held"] and seat.sb.writes == []  # one event, said once
        assert len(seat.notices(job)) == (1 if n == 2 else 0)
    assert "check the letter" in seat.notices(job)[0]["text"]


def test_the_firm_is_not_told_to_check_a_letter_two_reads_do_not_call_this_matters(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("o1", "Offer", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    here, there = read(0, OFFER, "offer", 15000), read(0, OFFER, "offer", 15000, **ELSEWHERE)
    for _n in range(3):
        job, _out = _run(seat, capsys, {"o1": [[here], [there], []]})
        assert seat.notices(job) == []
    assert [h["channel"] for h in _held(seat)] == ["triage"]


def test_an_unsettled_reading_of_an_event_already_entered_says_nothing(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("o1", "Offer", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    _run(seat, capsys, {"o1": three(read(0, OFFER, "offer", 15000))})
    seat.sb.add_file("o2", "Offer copy", carrier_email(OFFER, 5), "2026-10-06T17:00:00Z")
    unquoted = read(0, OFFER, "counter_offer", 15000, to=said("our_firm", "words that are not there"))
    job, _out = _run(seat, capsys, {"o2": three(unquoted)})
    assert seat.notices(job) == [] and _alerts(seat) == [] and _held(seat) == []


def test_an_event_read_again_from_the_document_that_entered_it_is_never_not_entered(tmp_path, monkeypatch, capsys):
    """The document stays new for its other event; its first, entered, is then read worse, its payer unsettled."""
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("o1", "Offer", carrier_email(f"{OFFER} {ACCEPT}", 5), "2026-10-05T17:00:00Z")
    good = read(0, OFFER, "offer", 15000)
    other = read(0, ACCEPT, "acceptance", None)
    first, _out = _run(seat, capsys, {"o1": [[good, other], [good], [good]]})
    assert len(seat.sb.writes) == 1 and len(seat.notices(first)) == 1
    for reads in (
        [[read(0, OFFER, "offer", 15000, by=who)] for who in ("Sample Mutual", "Dana Driver", "Elsewhere Co")],
        three(read(0, OFFER, "offer", 15000, to=said("our_firm", "words that are not there"))),
    ):
        job, _out = _run(seat, capsys, {"o1": [[*r, other] if n == 0 else r for n, r in enumerate(reads)]})
        assert len(seat.sb.writes) == 1 and not [x for x in seat.notices(job) if "15,000" in x["text"]]
        assert not [h for h in _held(seat) if h["kind"] != "acceptance"]  # nor is SMD told it was left off


TENDER = "Sample Mutual also tenders its bodily injury policy limits to your client."


@pytest.mark.parametrize("figure", ["policy_limits", "none"])
def test_a_second_event_with_no_figure_beside_an_entered_one_is_never_taken_for_it(
    tmp_path, monkeypatch, capsys, figure
):
    """One read names the tender on the first run, so the document stays new; on the second all three do."""
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("o1", "Offer", carrier_email(f"{OFFER} {TENDER}", 5), "2026-10-05T17:00:00Z")
    offer, tender = read(0, OFFER, "offer", 15000), read(0, TENDER, "policy_limits_tender", None, figure=figure)
    _run(seat, capsys, {"o1": [[offer, tender], [offer], [offer]]})
    assert _alerts(seat) == []
    job, _out = _run(seat, capsys, {"o1": three(offer, tender)})
    assert [(h["kind"], h["amount"]) for h in _held(seat)] == [("policy_limits_tender", None)]
    assert _alerts(seat) == ["review_held"] and seat.notices(job) == [] and len(seat.sb.writes) == 1


@pytest.mark.parametrize("whose", ["Dana Example", "Lee Sample", None, "Someone Else"])
def test_an_unsettled_copy_of_an_entered_offer_on_a_matter_with_two_tabs_never_reaches_the_firm(
    tmp_path, monkeypatch, capsys, whose
):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.tabs[M1][1] = {"name": "Lee Sample", "rows": {}, "details": None}
    first = whose if whose != "Someone Else" else "Lee Sample"
    seat.sb.add_file("o1", "Offer", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    _run(seat, capsys, {"o1": three(read(0, OFFER, "offer", 15000, plaintiff=first))})
    assert len(seat.sb.writes) == 1
    seat.sb.add_file("o2", "Offer copy", carrier_email(OFFER, 5), "2026-10-06T17:00:00Z")
    loose = {"plaintiff": whose, "to": said("our_firm", "words that are not there")}
    for _n in range(3):
        job, _out = _run(seat, capsys, {"o2": three(read(0, OFFER, "offer", 15000, **loose))})
        assert seat.notices(job) == [] and len(seat.sb.writes) == 1
    # Its tab not known, no one can tell it is a copy: SMD hears.
    assert _alerts(seat) == (["review_held"] if whose == "Someone Else" else [])


def test_an_unsettled_new_offer_on_a_matter_with_two_tabs_still_reaches_the_firm(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.tabs[M1][1] = {"name": "Lee Sample", "rows": {}, "details": None}
    seat.sb.add_file("o1", "Offer", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    _run(seat, capsys, {"o1": three(read(0, OFFER, "offer", 15000, plaintiff="Dana Example"))})
    seat.sb.add_file("o2", "Offer copy", carrier_email(OFFER, 5), "2026-10-06T17:00:00Z")
    loose = {"plaintiff": "Lee Sample", "to": said("our_firm", "words that are not there")}
    told = [len(seat.notices(_run(seat, capsys, {"o2": three(read(0, OFFER, "offer", 15000, **loose))})[0]))
            for _n in range(3)]  # fmt: skip
    assert told == [0, 0, 1]


def _mailed(sender: str, day: int, body: str, letter_says: str, dated: str = "October 5, 2026") -> bytes:
    """An email of October ``day`` that encloses a carrier's Word letter."""
    letter, blob, mail = docx.Document(), io.BytesIO(), EmailMessage()
    for line in (dated, "Pat Lawyer", letter_says, "Sample Mutual"):
        letter.add_paragraph(line)
    letter.save(blob)
    mail["From"], mail["To"], mail["Subject"] = sender, "Pat Lawyer <pat@firmlaw.example>", "Settlement, Dana Example"
    mail["Date"] = datetime(2026, 10, day, 17, 0, tzinfo=timezone.utc)
    mail.set_content(body)
    mail.add_attachment(blob.getvalue(), maintype="application", subtype="octet-stream", filename="L.docx")
    return mail.as_bytes()


def test_an_email_and_a_letter_about_two_claimants_are_one_hold_naming_both(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.tabs[M1][1] = {"name": "Lee Sample", "rows": {}, "details": None}
    body = "Sample Mutual accepts your policy limits demand for Dana Example."
    said_ = "Sample Mutual accepts the demand of Lee Sample and will pay $15,000."
    mail = _mailed("Casey Adjuster <casey@carrier.example>", 5, body, said_)
    seat.sb.add_file("o1", "Accept", mail, "2026-10-05T17:00:00Z")
    theirs = {"sender": said("paying_side", "Sample Mutual"), "to": said("our_firm", "Pat Lawyer")}
    events = (
        read(0, body, "acceptance", None, plaintiff="Dana Example"),
        read(1, said_, "acceptance", 15000, plaintiff="Lee Sample", **theirs),
    )
    job, _out = _run(seat, capsys, {"o1": three(*events)})
    (hold,) = _held(seat)
    assert "(letter: acceptance, $15,000.00; email: acceptance, no figure)" in hold["reason"]
    assert seat.sb.writes == [] and seat.notices(job) == [] and _alerts(seat) == ["review_held"]


def test_an_undated_letter_the_firm_forwards_after_its_offer_was_entered_is_no_second_email(
    tmp_path, monkeypatch, capsys
):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("o1", "Offer", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    _run(seat, capsys, {"o1": three(read(0, OFFER, "offer", 15000))})
    forward = _mailed("Pat Lawyer <pat@firmlaw.example>", 26, "Please save.", OFFER, dated="")
    seat.sb.add_file("o2", "FW Offer", forward, "2026-10-26T17:00:00Z")
    theirs = {"sender": said("paying_side", "Sample Mutual"), "to": said("our_firm", "Pat Lawyer"), "dated": ""}
    for _n in range(3):
        job, _out = _run(seat, capsys, {"o2": three(read(1, OFFER, "offer", 15000, **theirs))})
        assert seat.notices(job) == [] and len(seat.sb.writes) == 1
    assert _alerts(seat) == ["review_held"]


def test_one_file_saved_to_two_matters_that_would_enter_on_both_enters_on_neither(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch, M1, M2)
    for mid in (M1, M2):
        seat.sb.matters[mid]["client_ids"] = ["client-1"]
        seat.sb.add_file(f"{mid[0]}-o", "Offer", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z", mid=mid)
    offer = read(0, OFFER, "offer", 15000)
    job = seat.submit()
    seat.take(job)
    plan = seat.plan(job, capsys)
    assert [m["known"]["other_matters"][0]["number"] for m in plan["matters"]] == ["200121", "200120"]
    code, _out = seat.enter(job, seat.record(job, plan, {"1-o": three(offer), "2-o": three(offer)}), capsys)
    assert code == DONE and seat.sb.writes == [] and seat.notices(job) == []
    assert {h["matter_id"] for h in _held(seat)} == {M1, M2} and _alerts(seat) == ["review_held"]


def test_one_offer_in_two_files_each_saved_to_two_matters_enters_on_neither(tmp_path, monkeypatch, capsys):
    """Holding the email must not let the letter that carries the same offer enter in its place."""
    seat = _seat(tmp_path, monkeypatch, M1, M2)
    offer, reads = read(0, OFFER, "offer", 15000), {}
    for mid in (M1, M2):
        for n, name in enumerate(("Offer", "Offer again", "Offer once more")):
            body = carrier_email(f"{OFFER} {'Please call me. ' * n}".strip(), 5)
            seat.sb.add_file(f"{mid[0]}-{n}", name, body, f"2026-10-0{5 + n}T17:00:00Z", mid=mid)
            reads[f"{mid[0]}-{n}"] = three(offer)
    job, _out = _run(seat, capsys, reads)
    assert seat.sb.writes == [] and seat.notices(job) == [] and _alerts(seat) == ["review_held"]
    assert {h["file_id"] for h in _held(seat)} == set(reads)


def test_an_undated_offer_of_an_amount_already_on_the_tab_is_never_dropped_in_silence(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("o1", "Offer", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    _run(seat, capsys, {"o1": three(read(0, OFFER, "offer", 15000))})
    letter, blob = docx.Document(), io.BytesIO()
    for line in ("Pat Lawyer", "Your client: Dana Example", OFFER, "Casey Adjuster, Other Mutual"):
        letter.add_paragraph(line)
    letter.save(blob)
    seat.sb.add_file("o2", "Offer letter", blob.getvalue(), "2026-10-06T17:00:00Z", ext=".docx")
    undated = read(0, OFFER, "offer", 15000, by="Other Mutual", dated="", sender=said("paying_side", "Other Mutual"),
                   to=said("our_firm", "Pat Lawyer"))  # fmt: skip
    _run(seat, capsys, {"o2": three(undated)})
    assert _alerts(seat) == ["review_held"]


def test_a_document_no_try_could_read_is_told_to_the_firm_and_to_smd(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("o1", "Offer", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    state_mod.dump(seat.state / state_mod.ATTEMPTS, {"o1": 2})
    job = seat.submit()
    seat.take(job)
    plan = seat.plan(job, capsys)
    code, _out = seat.enter(job, seat.record(job, plan, {}, failed=("o1",)), capsys)
    assert code == DONE and len(seat.notices(job)) == 1 and _alerts(seat) == ["review_held"]
    assert [h["file_id"] for h in _held(seat)] == ["o1"]


# -- SMD hears: from the run to the line the hourly triage prints -----------------------------------


def _triage(seat: Seat, *, closed: set[tuple[str, str]] | None = None) -> list[Any]:
    """The run's alerts through the broker's own audit row, each beside a DELIVERY_PROVEN row of the same
    second, as the hourly triage reads them."""
    import types
    from datetime import timedelta

    from bin.lib import work_health, work_health_proof
    from workspace_broker import delivery_proof

    now = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
    rows: list[dict[str, Any]] = []
    broker: Any = types.SimpleNamespace(ledger=types.SimpleNamespace(append=lambda r: rows.append(r) or "id"))
    for req in seat.client.alerts:
        delivery_proof.alert_verb(broker, req["action"], req, 0, None)
        rows.append({"action_type": "DELIVERY_PROVEN", "metadata": rows[-1]["metadata"]})
    for r in rows:
        r["ts"] = (now - timedelta(hours=1)).isoformat()
    cfg = types.SimpleNamespace(ended_job_hours=72, lanes={})
    assert work_health.stamped(rows)
    return work_health_proof.delivery_proof_items("seat", rows, cfg, now, closed)  # type: ignore[arg-type]


def test_an_event_left_off_the_tab_reaches_the_triage_line_with_its_matter_and_no_client_text(
    tmp_path, monkeypatch, capsys
):
    from bin.lib import work_health_mail

    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("a1", "Acceptance", carrier_email(ACCEPT, 5), "2026-10-05T17:00:00Z")
    job, _out = _run(seat, capsys, {"a1": three(read(0, ACCEPT, "acceptance", None, accepts=False))})
    (line,) = _triage(seat)
    assert (line.kind, line.job) == ("job_hand_step", job)
    assert "delivered" in line.what and line.what.endswith("with 1 event left off; matter 200120.")
    assert "Example" not in line.what and "Mutual" not in line.what
    now = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
    _subject, text = work_health_mail.render(new=[line], still_open=[], seats=["seat"], gaps={}, now=now, state={})
    assert line.what in text
    assert _triage(seat, closed={("seat", job)}) == []


def test_a_row_the_tab_refused_reaches_smd_as_well_as_the_firm(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("o1", "Offer", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    monkeypatch.setattr(seat.sb, "add_negotiation_rows", lambda *a, **k: {"status": "refused", "reason": "locked"})
    job, _out = _run(seat, capsys, {"o1": three(read(0, OFFER, "offer", 15000))})
    assert "check" in seat.notices(job)[0]["text"]
    assert _triage(seat)[0].what.endswith("with 1 event left off; matter 200120.")


# -- the seat and the workspace updated minutes apart ----------------------------------------------


@pytest.mark.parametrize("asks", [None, "", "v2", "v4"])
def test_a_record_read_under_other_instructions_is_read_again_and_only_smd_hears(tmp_path, monkeypatch, capsys, asks):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("o1", "Offer", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    before = {state_mod.held_key("o1"): 2, "o1": 1}
    state_mod.dump(seat.state / state_mod.ATTEMPTS, before)
    old = {"message": 0, "sentence": OFFER, "kind": "offer", "amount": 15000, "by": "Sample Mutual"}
    job, out = _run(seat, capsys, {"o1": three(old)}, asks=asks)
    assert out["outcomes"] == [] and seat.sb.writes == [] and seat.notices(job) == []
    assert _alerts(seat) == ["review_held"]  # SMD hears, once however many slots pass
    _run(seat, capsys, {"o1": three(old)}, asks=asks)
    assert _alerts(seat) == ["review_held"]
    assert state_mod.load(seat.state / state_mod.ATTEMPTS, {}) == before and _held(seat) == []
    assert "o1" not in arrivals.cursor("negotiation", M1, data=seat.state)
    job, out = _run(seat, capsys, {"o1": three(read(0, OFFER, "offer", 15000))})
    assert [o["status"] for o in out["outcomes"]] == ["enter"] and len(seat.notices(job)) == 1


def test_a_document_already_tried_twice_under_the_old_rules_gets_its_three_tries_afresh(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("o1", "Offer", carrier_email(OFFER, 5), "2026-10-05T17:00:00Z")
    state_mod.dump(seat.state / state_mod.ATTEMPTS, {"held:o1": 2})
    unquoted = read(0, OFFER, "offer", 15000, to=said("our_firm", "words that are not there"))
    job, _out = _run(seat, capsys, {"o1": three(unquoted)})
    assert seat.notices(job) == [] and _held(seat) == []
    assert state_mod.load(seat.state / state_mod.ATTEMPTS, {}) == {state_mod.held_key("o1"): 1}


# -- the state this change was built for ---------------------------------------------------------------


def _limits_email(to: str, when: datetime) -> bytes:
    return eml("Pat Lawyer <pat@firmlaw.example>", to, when, LIMITS)


def test_an_empty_tab_two_carriers_a_limits_demand_with_no_figure_and_an_acceptance_on_logo_letterhead(
    tmp_path, monkeypatch, capsys
):
    """The third party's carrier and the client's own (underinsured motorist) are both in play. The demand to the
    client's own insurer states no figure. The acceptance is a Word letter whose letterhead is a picture and
    whose carrier name is only in the signature."""
    import io

    import docx

    seat = _seat(tmp_path, monkeypatch)
    seat.sb.own_insurer[M1], seat.sb.claims[M1] = "Own Policy Insurance", ["EX-0001"]
    seat.sb.losses[M1] = "2026-03-03"
    sent = datetime(2026, 9, 10, 17, 0, tzinfo=timezone.utc)
    seat.sb.add_file(
        "d1", "UIM demand", _limits_email("Kim Claims <kim@ownpolicy.example>", sent), "2026-09-10T18:00:00Z"
    )
    letter = docx.Document()
    for line in ("October 9, 2026", "Pat Lawyer", "Your Client: Dana Example", "Claim: EX-0001", "Dear Pat Lawyer:",
                 ACCEPT, "Kim Claims", "Own Policy Insurance"):  # fmt: skip
        letter.add_paragraph(line)
    kept = io.BytesIO()
    letter.save(kept)
    seat.sb.add_file("a1", "Letter from carrier re settlement", kept.getvalue(), "2026-10-09T17:00:00Z", ext=".docx")

    job = seat.submit()
    seat.take(job)
    plan = seat.plan(job, capsys)
    assert plan["planned"] == ["d1", "a1"]
    assert plan["matters"][0]["known"] == {
        "parties": ["Sample Mutual (other side)", "Own Policy Insurance (our client's, Insurer)"],
        "claims": ["EX-0001"],
        "losses": ["2026-03-03"],
        "other_matters": [],
    }
    uim = said("paying_side", "ownpolicy.example")
    demand = read(
        0,
        LIMITS,
        "demand",
        None,
        by="Own Policy Insurance",
        to=uim,
        sent={"by": "email", "message": 0, "words": "kim@ownpolicy.example"},
    )
    accept = read(0, ACCEPT, "acceptance", None, by="Own Policy Insurance", to=said("our_firm", "Pat Lawyer"),
                  sender=said("paying_side", "Kim Claims Own Policy Insurance"),
                  about={"matter": "this_matter", "words": "Your Client: Dana Example"})  # fmt: skip
    rec = seat.record(job, plan, {"d1": three(demand), "a1": three(accept)})
    code, out = seat.enter(job, rec, capsys)
    assert code == DONE, out
    assert seat.sb.tabs[M1][0]["rows"] == {
        0: {
            "demand_date": "2026-09-10",
            "note": "Our demand for the policy limits, no figure stated, per 'UIM demand.eml' email",
        },
        1: {
            "offer_date": "2026-10-09",
            "note": "Own Policy acceptance; answers our demand of 9/10/26; "
            "from 'Letter from carrier re settlement.docx' letter",
        },
    }
    (notice,) = seat.notices(job)
    assert notice["text"].splitlines()[1:] == [
        'Own Policy accepted our demand dated 9/10/26, per "Letter from carrier re settlement.docx" letter.',
        "Entered in Negotiation Details, row 2.",
    ]
    assert _alerts(seat) == []


def test_an_acceptance_whose_demand_was_never_entered_says_so_to_the_firm_and_asks_nothing(
    tmp_path, monkeypatch, capsys
):
    seat = _seat(tmp_path, monkeypatch)
    seat.sb.add_file("a1", "Acceptance", carrier_email(ACCEPT, 5), "2026-10-05T17:00:00Z")
    job, _out = _run(seat, capsys, {"a1": three(read(0, ACCEPT, "acceptance", None))})
    (notice,) = seat.notices(job)
    assert notice["text"].splitlines()[1:] == [
        'Sample Mutual accepted our demand, per "Acceptance.eml" email.',
        "Entered in Negotiation Details, row 1. That demand is not on the tab.",
    ]


def test_a_tender_with_no_figure_is_emailed_with_no_amount(tmp_path, monkeypatch, capsys):
    seat = _seat(tmp_path, monkeypatch)
    tender = "Sample Mutual hereby tenders its policy limits to resolve all claims."
    seat.sb.add_file("t1", "Tender of limits", carrier_email(tender, 5), "2026-10-05T17:00:00Z")
    job, _out = _run(seat, capsys, {"t1": three(read(0, tender, "policy_limits_tender", None))})
    (row,) = seat.sb.tabs[M1][0]["rows"].values()
    assert "offer_amount" not in row and row["offer_date"] == "2026-10-05"
    (notice,) = seat.notices(job)
    assert "(amount not stated)" in notice["text"] and "$0" not in notice["text"]
