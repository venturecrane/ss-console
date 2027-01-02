"""Tests for the hourly work-health email (work-health.py + lib/work_health*.py).

Every item class has a falsifier: a fixture where the thing went wrong (the item
must appear) beside the nearest fixture where it did not (it must not). The two
properties pinned hardest are the ones the email exists for: a request with no
reply is reported EVEN WHEN a task row exists (the seat's own NO REPLY card goes
quiet there, overlay request_cards.py, the no_reply rule in decide), and a seat that could not be read is
an item, so a failed read can never become an all-clear.
"""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from bin.lib import seat_names, seat_purpose, work_kind_takers
from bin.lib import work_health as wh
from bin.lib import work_health_auth as auth
from bin.lib import work_health_mail as mail
from bin.lib import work_health_proof as proof
from bin.lib import work_health_could_not as could_not
from bin.lib import work_health_sources as src

_BIN = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("work_health_cli", _BIN / "work-health.py")
cli = importlib.util.module_from_spec(_spec)
sys.modules["work_health_cli"] = cli
_spec.loader.exec_module(cli)

UTC = timezone.utc
NOW = datetime(2026, 10, 13, 16, 30, tzinfo=UTC)
CFG = wh.load_config()
SEAT = "ashton-price"
VID = "AAMkADEyOWU0MzEzLWZmMjctNGE1ZS1hZGFhLWNjTEST"


def _row(action: str, at: datetime, skill: str | None = None, **md) -> dict:
    return {
        "id": f"{action}-{at.isoformat()}-{len(md)}",
        "ts": at.isoformat().replace("+00:00", "Z"),
        "action_type": action,
        "skill_name": skill,
        "metadata": json.dumps(md),
    }


def _inbound(at: datetime, vid: str = VID, trust: str = "internal") -> dict:
    return _row("INBOUND_RECEIVED", at, vendor_message_id=vid, trust_class=trust)


def _kinds(items):
    return sorted(i.kind for i in items)


# ---------------------------------------------------------------------------
# requests
# ---------------------------------------------------------------------------


def test_a_request_with_no_reply_after_30_minutes_is_an_item():
    rows = [_inbound(NOW - timedelta(minutes=31))]
    items = wh.request_items(SEAT, rows, CFG, NOW)
    assert _kinds(items) == ["no_reply"]
    assert wh.card_id(VID) in items[0].what


def test_a_request_still_inside_30_minutes_is_not_yet_an_item():
    assert wh.request_items(SEAT, [_inbound(NOW - timedelta(minutes=29))], CFG, NOW) == []


def test_a_replied_request_is_not_an_item():
    rows = [_inbound(NOW - timedelta(hours=2)), _row("REPLY_SENT", NOW - timedelta(hours=2), in_reply_to=VID)]
    assert wh.request_items(SEAT, rows, CFG, NOW) == []


def _bound_reply(at: datetime, vid: str = VID, binding: str = "handed_task:W1:1:delivered", outcome: str = "sent"):
    """The broker's own row for a reply it sent itself (reply_binding.py): no REPLY_SENT goes with it."""
    return _row("CONFIRM_SEND_DISPATCHED", at, verb="msgraph_reply_bound", outcome=outcome, in_reply_to=vid,
                reply_binding=binding)  # fmt: skip


@pytest.mark.parametrize("binding", ["handed_task:W1:1:delivered", "note_task:N1:1:recorded"])
def test_a_request_the_broker_answered_itself_is_not_an_item(binding):
    """FALSIFIER: 17 finished requests of Dec 21-23 read as "NO reply": the workspace's reply, and a note SMD
    sends, go out through the broker, which writes no REPLY_SENT."""
    rows = [_inbound(NOW - timedelta(hours=2)), _bound_reply(NOW - timedelta(hours=1), binding=binding)]
    assert wh.request_items(SEAT, rows, CFG, NOW) == []
    held = _row("REPLY_HELD", NOW - timedelta(minutes=90), message_id=VID, reason="output_checklist")
    assert wh.request_items(SEAT, [*rows, held], CFG, NOW) == []
    assert src._held_then_sent([*rows, held], held["id"])


def test_a_request_the_broker_did_not_answer_stays_listed():
    """Its row still open, ended failed, or closed with nothing sent leaves no sent row at all; a send that
    failed, and a reply to another request of the same thread, are not its reply."""
    asked, later = _inbound(NOW - timedelta(hours=2)), NOW - timedelta(hours=1)
    handed = _row("DELIVERY_PROOF_FAILED", later, task_id="W1", code="smd_owed", kind="reply_not_fulfilled")
    other = _bound_reply(later, vid=OTHER_VID)
    for rows in (
        [asked],
        [asked, handed],
        [asked, _bound_reply(later, outcome="transport_error")],
        [asked, _inbound(NOW - timedelta(hours=2), vid=OTHER_VID), other],
    ):
        assert _kinds(wh.request_items(SEAT, rows, CFG, NOW)) == ["no_reply"], rows


def test_a_task_row_does_not_excuse_a_missing_reply():
    """The seat's NO REPLY card is suppressed once any task exists; that is the
    gap this email closes. A task ran, nobody acknowledged the request: item."""
    rows = [
        _inbound(NOW - timedelta(hours=1)),
        _row("DRAFTING_TASK_SUBMITTED", NOW - timedelta(minutes=59), task_id="J1", matter_number="967177"),
    ]
    assert "no_reply" in _kinds(wh.request_items(SEAT, rows, CFG, NOW))


def test_a_request_smd_closed_drops_off():
    rows = [_inbound(NOW - timedelta(minutes=31))]
    assert wh.request_items(SEAT, rows, CFG, NOW, {(SEAT, wh.card_id(VID))}) == []


def test_mail_from_outside_the_firm_is_not_a_request():
    assert wh.request_items(SEAT, [_inbound(NOW - timedelta(hours=1), trust="external")], CFG, NOW) == []


def test_a_held_reply_with_nothing_sent_is_its_own_item():
    rows = [
        _inbound(NOW - timedelta(hours=1)),
        _row("REPLY_HELD", NOW - timedelta(minutes=55), message_id=VID, reason="output_checklist: 2 blocks"),
    ]
    items = wh.request_items(SEAT, rows, CFG, NOW)
    assert _kinds(items) == ["reply_held"]
    assert "output_checklist" in items[0].what and "2 blocks" not in items[0].what


# ---------------------------------------------------------------------------
# tasks
# ---------------------------------------------------------------------------


def _task(work_kind: str, state: str, at: datetime, task_id: str = "01JOBAAAAAAAAAAA", **md) -> dict:
    return _row(f"{work_kind}_JOB_{state}", at, task_id=task_id, **md)


def test_a_task_running_past_its_work_kind_limit_is_stuck():
    rows = [
        _task("DRAFTING", "SUBMITTED", NOW - timedelta(hours=3), matter_number="967177"),
        _task("DRAFTING", "RUNNING", NOW - timedelta(hours=3) + timedelta(seconds=5)),
    ]
    items = wh.task_items(SEAT, rows, CFG, NOW)
    assert _kinds(items) == ["job_stuck"]
    assert "967177" in items[0].what and "running" in items[0].what


def test_a_task_running_inside_its_work_kind_limit_is_not_stuck():
    rows = [
        _task("DRAFTING", "SUBMITTED", NOW - timedelta(hours=1)),
        _task("DRAFTING", "RUNNING", NOW - timedelta(minutes=59)),
    ]
    assert wh.task_items(SEAT, rows, CFG, NOW) == []


def test_a_task_that_never_started_is_stuck_in_the_queue():
    rows = [_task("DEMAND", "SUBMITTED", NOW - timedelta(minutes=20))]
    items = wh.task_items(SEAT, rows, CFG, NOW)
    assert _kinds(items) == ["job_stuck"] and "queued" in items[0].what


def test_a_held_task_shows_only_its_reason_token_never_the_sentence():
    rows = [
        _task("DRAFTING", "SUBMITTED", NOW - timedelta(hours=2), matter_number="967177"),
        _task(
            "DRAFTING",
            "FAILED",
            NOW - timedelta(hours=1),
            reason="review_held: the Smith deposition.docx cites 2030.050",
        ),
    ]
    items = wh.task_items(SEAT, rows, CFG, NOW)
    assert _kinds(items) == ["job_failed"]
    assert "review_held" in items[0].what
    assert "Smith" not in items[0].what and "2030" not in items[0].what


def test_a_failed_drafting_task_gets_its_reason_codes_triage_line():
    """The next step comes from the drafting triage table by reason code
    (bin/lib/work_health_drafting.py); a code with no row keeps the generic line."""
    from bin.lib import work_health_drafting as triage

    def failed(reason: str) -> list:
        rows = [
            _task("DRAFTING", "SUBMITTED", NOW - timedelta(hours=2), matter_number="967177"),
            _task("DRAFTING", "FAILED", NOW - timedelta(hours=1), reason=reason),
        ]
        return wh.task_items(SEAT, rows, CFG, NOW)

    assert failed("served_amended: an invented sentence")[0].todo == triage.STEPS["smd_hand"]
    assert failed("not_a_drafting_code: an invented sentence")[0].todo.startswith("Decide: rerun")


def test_a_drafting_task_delivered_with_its_exhibits_held_is_listed_for_smd():
    """The responses filed, the exhibits held (``exhibit_hold``, an smd_noted
    ending): the delivery is listed with the triage line; a plain delivery is
    not. FALSIFIER: without the delivered branch no item is made."""
    from bin.lib import work_health_drafting as triage

    def delivered(reason: str | None) -> list:
        rows = [
            _task("DRAFTING", "SUBMITTED", NOW - timedelta(hours=2), matter_number="967177"),
            _task("DRAFTING", "DELIVERED", NOW - timedelta(hours=1), **({"reason": reason} if reason else {})),
        ]
        return [i for i in wh.task_items(SEAT, rows, CFG, NOW) if i.kind == "job_held"]

    (held,) = delivered("exhibit_hold: over the cap before spend (40.00 USD for the exhibits; per_job_cap_usd)")
    # Its own line (review r32 re-read): the hold is named in no note, so the class's
    # "named in the notes" was not true of it. FALSIFIER: the class line came back.
    assert held.todo == triage.CODE_STEPS["exhibit_hold"] != triage.STEPS["smd_noted"] and "exhibit_hold" in held.what
    assert "no exhibits and no Index of Exhibits" in held.todo and "notes" not in held.todo
    (other,) = delivered("phrase_missing: a phrase the firm requires")
    assert other.todo == triage.STEPS["smd_noted"]
    assert delivered(None) == []


def test_a_delivery_with_an_exhibit_hold_and_a_firm_rule_defect_names_both():
    """Rule keeper R1 review R1-3: the ledger kept only a reason's first word, so
    a firm rule's defect after an exhibit hold never reached the hourly mail.
    Every known code it carries is kept (never the free text) and each is named."""
    from bin.lib import work_health_drafting as triage

    reason = "exhibit_hold: invented text; rule_unmet_conflict: rule_unmet_conflict 1, shared_sentence 2"
    rows = [
        _task("DRAFTING", "SUBMITTED", NOW - timedelta(hours=2), matter_number="967177"),
        _task("DRAFTING", "DELIVERED", NOW - timedelta(hours=1), reason=reason),
    ]
    (held,) = [i for i in wh.task_items(SEAT, rows, CFG, NOW) if i.kind == "job_held"]
    assert "(exhibit_hold rule_unmet_conflict)" in held.what and "invented" not in held.what
    assert triage.CODE_STEPS["exhibit_hold"] in held.todo and triage.CODE_STEPS["rule_unmet_conflict"] in held.todo
    # a firm rule left and nothing worse never pages
    rows[1] = _task("DRAFTING", "DELIVERED", NOW - timedelta(hours=1), reason="rule_left: shared_sentence 1")
    assert [i for i in wh.task_items(SEAT, rows, CFG, NOW) if i.kind == "job_held"] == []


def test_a_bad_ending_answered_by_a_later_delivery_on_the_matter_drops_off():
    rows = [
        _task("DRAFTING", "SUBMITTED", NOW - timedelta(hours=3), task_id="A", matter_number="967177"),
        _task("DRAFTING", "HELD", NOW - timedelta(hours=2, minutes=50), task_id="A", reason="request_incomplete"),
        _task("DRAFTING", "SUBMITTED", NOW - timedelta(hours=2), task_id="B", matter_number="967177"),
        _task("DRAFTING", "DELIVERED", NOW - timedelta(hours=1), task_id="B"),
    ]
    assert wh.task_items(SEAT, rows, CFG, NOW) == []


def test_a_bad_ending_older_than_the_window_drops_off():
    rows = [_task("MEDCHRON", "SUBMITTED", NOW - timedelta(days=5)), _task("MEDCHRON", "HELD", NOW - timedelta(days=4))]
    assert wh.task_items(SEAT, rows, CFG, NOW) == []


def test_a_medchron_update_held_for_smd_finishing_is_visible_as_held_and_unproven():
    """The update's review and finish loop holds with ``update_held:``
    (smd_finishing): the HELD task row is a job_held item, and its
    DELIVERY_PROOF_FAILED row (code update_held) is open work, never silence."""
    reason = "update_held: the independent review of the update left 1 must-fix finding(s); SMD finishes it"
    rows = [
        _task("MEDCHRON", "SUBMITTED", NOW - timedelta(hours=3), task_id="J5"),
        _task("MEDCHRON", "HELD", NOW - timedelta(hours=1), task_id="J5", reason=reason),
    ]
    assert _kinds(wh.task_items(SEAT, rows, CFG, NOW)) == ["job_held"]
    fail = _row(
        "DELIVERY_PROOF_FAILED",
        NOW - timedelta(hours=1),
        task_id="J5",
        work_kind="medchron",
        code="update_held",
        detail="x",
    )
    items = proof.delivery_proof_items(SEAT, [fail], CFG, NOW)
    assert _kinds(items) == ["job_failed"] and "update into the delivered chronology" in items[0].what


def test_a_delivered_task_is_not_an_item():
    rows = [
        _task("DEMAND", "SUBMITTED", NOW - timedelta(hours=2)),
        _task("DEMAND", "DELIVERED", NOW - timedelta(hours=1)),
    ]
    assert wh.task_items(SEAT, rows, CFG, NOW) == []


_HAND_FIXTURE = _BIN / "tests" / "fixtures" / "ap-2026-11-09-hand-step-jobs.json"
_HAND_TASK = "01M6S7PM1QV58BVAF27Y08K2AT"
_CLEAN_TASK = "01M70H1DAP3P80ZZHHARDMYE8G"


def _real_rows() -> list[dict]:
    """As they were stored, in the words of the day, read as the triage reads every row."""
    rows = json.loads(_HAND_FIXTURE.read_text(encoding="utf-8"))["rows"]
    return [r | {"metadata": seat_names.known_row(r["metadata"])} for r in rows]


def test_real_rows_a_task_delivered_only_after_hand_resumes_is_an_item():
    """A&P's demand task of 2026-11-06: held or failed four times, resumed by
    hand five times, then delivered. Its delivery is still work: the causes
    are in the code. The scheduled negotiation run beside it ran straight
    through and is not an item."""
    rows = _real_rows()
    now = datetime(2026, 11, 9, 17, 0, tzinfo=UTC)
    items = wh.task_items(SEAT, rows, CFG, now)
    assert [i.kind for i in items] == ["job_hand_helped"]
    hand = items[0]
    assert _HAND_TASK in hand.key and _CLEAN_TASK not in hand.key
    assert "only after a person stepped in 10 times" in hand.what
    assert hand.what.count("resumed by hand") == 5
    assert "review_held" in hand.what and "per_job_cap_usd" in hand.what
    assert hand.onset == datetime(2026, 11, 7, 6, 19, 41, 630000, tzinfo=UTC)


def test_real_rows_the_clean_task_alone_is_no_item_and_the_hand_task_is_by_its_resumes():
    rows = _real_rows()
    now = datetime(2026, 11, 9, 17, 0, tzinfo=UTC)
    clean = [r for r in rows if r["metadata"]["task_id"] == _CLEAN_TASK]
    assert clean and wh.task_items(SEAT, clean, CFG, now) == []
    # The resume rows alone make it a hand step: drop every FAILED row and it is still one.
    no_fail = [r for r in rows if not r["action_type"].endswith("_FAILED")]
    assert [i.kind for i in wh.task_items(SEAT, no_fail, CFG, now)] == ["job_hand_helped"]
    # And with no resume and no bad ending, the same delivery is clean.
    straight = [r for r in no_fail if not r["action_type"].endswith("_RESUME_REQUESTED")]
    assert wh.task_items(SEAT, straight, CFG, now) == []


def test_a_hand_stepped_delivery_older_than_the_window_drops_off():
    rows = _real_rows()
    late = datetime(2026, 11, 7, 6, 20, tzinfo=UTC) + timedelta(hours=CFG.ended_task_hours + 1)
    assert wh.task_items(SEAT, rows, CFG, late) == []


def test_a_hand_stepped_delivery_smd_closed_drops_off():
    rows = _real_rows()
    now = datetime(2026, 11, 9, 17, 0, tzinfo=UTC)
    assert wh.task_items(SEAT, rows, CFG, now, {(SEAT, _HAND_TASK)}) == []


def test_a_delivery_after_the_work_kind_gate_hold_counts_as_a_hand_step():
    rows = [
        _task("MEDCHRON", "SUBMITTED", NOW - timedelta(hours=3), task_id="M1"),
        _task("MEDCHRON", "SUBMITTED", NOW - timedelta(hours=3), task_id="M1", reason="lane_unproven: x"),
        _task("MEDCHRON", "RUNNING", NOW - timedelta(hours=2), task_id="M1"),
        _task("MEDCHRON", "DELIVERED", NOW - timedelta(hours=1), task_id="M1"),
    ]
    items = wh.task_items(SEAT, rows, CFG, NOW)
    assert [i.kind for i in items] == ["job_hand_helped"] and "kind proof" in items[0].what


def test_a_task_the_finisher_delivered_says_the_operator_finished_it():
    """The seat's old finish step (removed 2026-12-12) filed a held or failed
    task; its DELIVERED row carries ``finished_by``. MUTATION: drop the field's
    read in ``read_jobs`` and the line says a person stepped in."""
    rows = [
        _task("DRAFTING", "SUBMITTED", NOW - timedelta(hours=3), task_id="D1"),
        _task("DRAFTING", "RUNNING", NOW - timedelta(hours=3), task_id="D1"),
        _task("DRAFTING", "FAILED", NOW - timedelta(hours=2), task_id="D1", reason="revise_unchecked: x"),
        _task("DRAFTING", "RUNNING", NOW - timedelta(hours=1), task_id="D1"),
        _task("DRAFTING", "DELIVERED", NOW - timedelta(minutes=50), task_id="D1", finished_by="operator"),
    ]
    items = wh.task_items(SEAT, rows, CFG, NOW)
    assert [i.kind for i in items] == ["job_hand_helped"]
    assert "was finished by the Operator" in items[0].what and "person stepped in" not in items[0].what
    rows[-1] = _task("DRAFTING", "DELIVERED", NOW - timedelta(minutes=50), task_id="D1")
    assert "only after a person stepped in" in wh.task_items(SEAT, rows, CFG, NOW)[0].what


def test_a_resume_whose_task_rows_are_outside_the_window_is_ignored():
    rows = [_task("LITIGATION", "RESUME_REQUESTED", NOW - timedelta(hours=1), task_id="L1")]
    assert wh.task_items(SEAT, rows, CFG, NOW) == []


def test_a_task_smd_closed_with_a_reason_drops_off(tmp_path):
    rows = [
        _task("DRAFTING", "SUBMITTED", NOW - timedelta(hours=2), task_id="J9"),
        _task("DRAFTING", "FAILED", NOW - timedelta(hours=1), task_id="J9", reason="review_held"),
    ]
    assert _kinds(wh.task_items(SEAT, rows, CFG, NOW)) == ["job_failed"]
    assert wh.task_items(SEAT, rows, CFG, NOW, {(SEAT, "J9")}) == []
    bad = tmp_path / "closed.yaml"
    bad.write_text("closed:\n  - seat: x\n    job: J9\n")
    with pytest.raises(ValueError):
        wh.load_closed(bad)
    assert (SEAT, "01M4S9MQE7XZ3E67Q5TDCKJGC6") in wh.load_closed()


def test_config_work_kinds_must_match_the_broker_work_kinds(tmp_path):
    bad = tmp_path / "wh.yaml"
    raw = wh.CONTRACT_PATH.read_text().replace("  medchron:\n", "  medchronx:\n")
    bad.write_text(raw)
    with pytest.raises(ValueError):
        wh.load_config(bad)


# ---------------------------------------------------------------------------
# Smokeball sign-in
# ---------------------------------------------------------------------------

AP_DEPLOYED = {("statute-watch", "7 12 1 * *"), ("negotiation-watch", "7 8,12,16 * * 1-5")}


def _probe(at: datetime, outcome: str, detail: str = "") -> dict:
    basis = {
        "ok": "connector_auth_ok:smokeball",
        "refused": "connector_auth_refused:smokeball:http_400",
        "unchecked": "connector_auth_unchecked:smokeball:ModuleNotFoundError",
    }[outcome]
    return _row("SUPPRESSED_WAKE", at, skill=auth.AUTH_PROBE_SKILL, decision_basis=basis, error_detail=detail)


def _auth(rows, scheduled=True):
    return auth.smokeball_auth_items(SEAT, rows, CFG, NOW, probe_scheduled=scheduled)


def test_only_an_explicit_refusal_pages_dead():
    rows = [_probe(NOW - timedelta(minutes=70), "ok"), _probe(NOW - timedelta(minutes=10), "refused")]
    items = _auth(rows)
    assert _kinds(items) == ["auth_failed"]
    assert items[0].page.subject == f"[SMD Ops] {SEAT}: the Smokeball sign-in is dead"


def test_a_check_that_could_not_run_is_never_called_dead():
    """The 2026-10-13 review: a probe's own failure (venv, import, network) is
    not a dead token. It is an item with the error, and it never pages."""
    items = _auth([_probe(NOW - timedelta(minutes=10), "unchecked", "No module named smokeball_connector")])
    assert _kinds(items) == ["auth_unchecked"]
    assert items[0].page is None
    assert "could not run" in items[0].what and "No module named" in items[0].what
    assert "dead" not in items[0].what.lower().replace("not a dead token", "")


def test_the_first_builds_failed_basis_reads_as_could_not_run():
    row = _row(
        "SUPPRESSED_WAKE",
        NOW - timedelta(minutes=10),
        skill=auth.AUTH_PROBE_SKILL,
        decision_basis="connector_auth_failed:smokeball:SmokeballAuthError",
    )
    assert all(i.page is None for i in _auth([row]))


def test_a_later_success_clears_the_refusal():
    rows = [_probe(NOW - timedelta(minutes=70), "refused"), _probe(NOW - timedelta(minutes=10), "ok")]
    assert _auth(rows) == []


def test_a_task_failing_on_auth_is_an_item_but_not_a_page():
    """The 2026-10-12 A&P shape: a scheduled task failed on SmokeballAuthError.
    Second-hand, so it cannot tell a refusal from a transport fault."""
    rows = [
        _task("NEGOTIATION", "SUBMITTED", NOW - timedelta(hours=2), trigger="scheduled"),
        _task("NEGOTIATION", "FAILED", NOW - timedelta(hours=2), reason="inventory_unreadable: SmokeballAuthError"),
    ]
    items = _auth(rows, scheduled=False)
    assert _kinds(items) == ["auth_unchecked"] and items[0].page is None


def test_a_silent_scheduled_check_is_an_action_item():
    items = _auth([_probe(NOW - timedelta(hours=4), "ok")])
    assert _kinds(items) == ["auth_unchecked"] and items[0].what.startswith("ACTION")


def test_a_smokeball_seat_whose_check_is_not_scheduled_is_an_action_item():
    def why(authored, deployed):
        return cli.probe_not_scheduled_why(True, authored, deployed)

    assert why(None, AP_DEPLOYED).startswith("no connector-auth-check")
    assert "not been rebuilt" in why("13 * * * *", AP_DEPLOYED)
    assert why("13 * * * *", AP_DEPLOYED | {("connector-auth-check", "13 * * * *")}) is None
    assert cli.probe_not_scheduled_why(False, None, None) is None
    items = auth.probe_not_scheduled_items(SEAT, NOW, why="x")
    assert _kinds(items) == ["auth_unchecked"] and items[0].what.startswith("ACTION")


def _console(deployed=AP_DEPLOYED):
    console = cli.Console(cli._NoD1())
    console.personas[SEAT] = json.dumps([{"cron": [{"skill": k, "schedule": v} for k, v in sorted(deployed)]}])
    return console


def test_a_seat_that_has_never_reported_is_not_live_yet():
    console = cli.Console(cli._NoD1())
    console.status["new-seat"] = {"customer_slug": "new-seat", "last_heartbeat_ts": None}
    items, gaps, _resolved = cli.evaluate_seat("new-seat", CFG, console, NOW, None)
    assert items == [] and "not live yet" in gaps[0]


def _seat_tree(root: Path, slug: str, seat_yaml: str) -> None:
    (root / slug).mkdir(parents=True)
    (root / slug / "customer.yaml").write_text(f"slug: {slug}\n", encoding="utf-8")
    (root / slug / "seat.yaml").write_text(seat_yaml, encoding="utf-8")


def test_a_paused_seat_is_named_and_never_read(monkeypatch, tmp_path):
    """A seat stopped on purpose (seat.yaml `paused:`) is a gap line naming why,
    with no item and NO seam read: a read fails on a stopped Machine, or wakes
    it (2026-12-02, four stopped seats woken within ten minutes).
    FALSIFIER: the running seat beside it IS read, and its unreadable ledger is
    an item; drop the paused check and the paused seat reads and alarms too."""
    _seat_tree(tmp_path, "stopped-seat", "fly_app: hermes-stopped-seat\npaused: 'Stopped to cut cost.'\n")
    _seat_tree(tmp_path, "running-seat", "fly_app: hermes-running-seat\n")
    monkeypatch.setattr(cli, "CUSTOMERS", tmp_path)
    reads: list[str] = []

    def client(slug):
        reads.append(slug)
        return _DeadClient()

    monkeypatch.setattr(cli.seam_pull, "seam_client_from_env", client)
    console = cli.Console(cli._NoD1())
    stale = {"last_heartbeat_ts": (NOW - timedelta(days=1)).isoformat()}
    console.status["stopped-seat"] = {"customer_slug": "stopped-seat", **stale}
    console.status["running-seat"] = {"customer_slug": "running-seat", **stale}

    items, gaps, _ = cli.evaluate_seat("stopped-seat", CFG, console, NOW, None)
    assert items == [] and gaps == ["paused: Stopped to cut cost."]
    assert reads == []

    items, gaps, _ = cli.evaluate_seat("running-seat", CFG, console, NOW, None)
    assert reads == ["running-seat"] and "unreadable" in _kinds(items) and gaps == []


def test_a_paused_seat_gets_no_machine_check(monkeypatch, tmp_path):
    """--machines would count a stopped seat's machines as zero running and page.
    FALSIFIER: the running seat goes on to the fly read (here, no fly CLI)."""
    customers = tmp_path / "operator" / "customers"
    _seat_tree(customers, "stopped-seat", "paused: Stopped to cut cost.\n")
    _seat_tree(customers, "running-seat", "fly_app: hermes-running-seat\n")
    monkeypatch.setattr(cli.machines_wh.shutil, "which", lambda name: None)
    assert cli.machines_wh.read_machines("stopped-seat", tmp_path) == (None, "the seat is paused")
    assert cli.machines_wh.read_machines("running-seat", tmp_path) == (None, "no fly CLI on this host")


# ---------------------------------------------------------------------------
# scheduled runs: graded against what the seat was PROVISIONED with
# ---------------------------------------------------------------------------

PILOT_GIT = {
    "business_hours": {"timezone": "America/Los_Angeles"},
    "personas": [
        {
            "cron": [
                {
                    "skill": "connector-auth-check",
                    "schedule": "13 * * * *",
                    "pre_run": "pre_run.py",
                    "wake_policy": "pre_run_decides",
                },
                {
                    "skill": "daily-thing",
                    "schedule": "47 5 * * *",
                    "pre_run": "pre_run.py",
                    "wake_policy": "pre_run_decides",
                },
            ]
        }
    ],
}


def _wake(skill: str, at: datetime) -> dict:
    return _row("SUPPRESSED_WAKE", at, skill=skill, decision_basis="x")


def test_a_daily_cron_that_ran_on_time_is_not_missed():
    """The falsifier for the 2026-10-13 false lines: a daily 05:47 Pacific row
    (12:47Z) that ran is not "never ran"; the authored-but-unadopted hourly row
    is ONE drift line, not 24 missed slots."""
    deployed = {("connector-auth-check", "47 5 * * *"), ("daily-thing", "47 5 * * *")}
    rows = [_wake("daily-thing", datetime(2026, 10, 13, 12, 48, tzinfo=UTC))]
    assert src.missed_slot_items("pilot", rows, CFG, NOW, None, PILOT_GIT, deployed, adoption_known=False) == []
    # Any other routine's drift is one line naming both schedules.
    deployed = {("connector-auth-check", "13 * * * *"), ("daily-thing", "7 9 * * *")}
    items = src.missed_slot_items("pilot", rows, CFG, NOW, None, PILOT_GIT, deployed, adoption_known=False)
    drift = [i for i in items if i.kind == "schedule_drift"]
    assert len(drift) == 1 and "47 5 * * *" in drift[0].what and "7 9 * * *" in drift[0].what


def test_a_daily_cron_that_did_not_run_is_one_line():
    deployed = {("connector-auth-check", "13 * * * *"), ("daily-thing", "47 5 * * *")}
    rows = [_wake("connector-auth-check", NOW - timedelta(minutes=m)) for m in range(17, 1440, 60)]
    items = src.missed_slot_items("pilot", rows, CFG, NOW, None, PILOT_GIT, deployed, adoption_known=False)
    assert _kinds(items) == ["missed_slot"] and "daily-thing" in items[0].what


def test_many_missed_slots_of_one_routine_are_one_line():
    deployed = {("connector-auth-check", "13 * * * *"), ("daily-thing", "47 5 * * *")}
    rows = [_wake("daily-thing", datetime(2026, 10, 13, 12, 48, tzinfo=UTC))]
    items = src.missed_slot_items("pilot", rows, CFG, NOW, None, PILOT_GIT, deployed, adoption_known=False)
    assert _kinds(items) == ["missed_slot"]
    assert "scheduled runs missed" in items[0].what


def test_an_unreadable_provisioned_schedule_is_an_item_not_a_guess():
    items = src.missed_slot_items("pilot", [], CFG, NOW, None, PILOT_GIT, None, adoption_known=False)
    assert _kinds(items) == ["unreadable"]


# ---------------------------------------------------------------------------
# console records, and open work only
# ---------------------------------------------------------------------------


def test_shortfalls_are_one_line_per_tool_and_only_while_unanswered():
    rows = [
        {"ts": "2026-10-13T10:00:00Z", "class": "failed", "tool": "mcp_smokeball_list_matters", "code": "http_400"},
        {"ts": "2026-10-13T11:00:00Z", "class": "failed", "tool": "mcp_smokeball_list_matters", "code": "http_500"},
        {
            "ts": "2026-10-13T11:00:00Z",
            "class": "failed",
            "tool": "drafting_task_status",
            "code": "drafting_job_failed",
        },
        {"ts": "2026-10-10T11:00:00Z", "class": "limit", "tool": "x", "code": "old"},
    ]
    items, resolved = src.shortfall_items(SEAT, rows, CFG, NOW, [])
    assert len(items) == 1 and "2 times" in items[0].what and resolved == 0
    later = [_row("REPLY_SENT", datetime(2026, 10, 13, 12, 0, tzinfo=UTC), in_reply_to="x")]
    items, resolved = src.shortfall_items(SEAT, rows, CFG, NOW, later)
    assert items == [] and resolved == 2


def test_a_stalled_check_is_not_called_a_refusal_or_a_tool_failure():
    row = {"ts": "2026-10-13T10:00:00Z", "class": "failed", "tool": "drafting_task_submit", "code": "callback_timeout"}
    (stalled,), _ = src.shortfall_items(SEAT, [row], CFG, NOW, [])
    assert "check before it stalled" in stalled.what and "safety rule" not in stalled.what
    (refused,), _ = src.shortfall_items(SEAT, [{**row, "class": "not_allowed", "code": "plugin_block"}], CFG, NOW, [])
    assert "refused by a safety rule" in refused.what


def _stalls_then_a_delivery(*tools: str) -> tuple[list[dict], list[dict]]:
    rows = [
        {"ts": f"2026-10-13T10:0{n}:00Z", "class": "failed", "tool": tool, "code": "callback_timeout"}
        for n, tool in enumerate(tools)
    ]
    return rows, [_row("REPLY_SENT", datetime(2026, 10, 13, 12, 0, tzinfo=UTC), in_reply_to="x")]


def test_a_stall_and_its_retry_are_settled_by_a_later_delivery():
    for tools in (["a"], ["a"] * (src.STALLS_KEPT - 1), ["a", "b"]):
        rows, later = _stalls_then_a_delivery(*tools)
        assert src.shortfall_items(SEAT, rows, CFG, NOW, later) == ([], len(tools))


def test_checks_that_kept_stalling_stay_listed_after_a_later_delivery():
    rows, later = _stalls_then_a_delivery(*["workspace_drive_list"] * src.STALLS_KEPT)
    other = {**rows[0], "code": "http_500"}
    (kept,), resolved = src.shortfall_items(SEAT, [*rows, other], CFG, NOW, later)
    assert resolved == 1, "the tool's own failure is still settled by the delivery"
    assert "check before it stalled" in kept.what and f"{src.STALLS_KEPT} times" in kept.what
    assert "nothing was delivered" not in kept.what and "http_500" not in kept.what


def test_stalls_older_than_the_window_do_not_add_to_the_count():
    rows, later = _stalls_then_a_delivery("a", "a", "a")
    rows[0]["ts"] = "2026-10-11T10:00:00Z"
    assert src.shortfall_items(SEAT, rows, CFG, NOW, later) == ([], 2)


def test_stalls_spread_over_two_sessions_are_counted_together():
    """From the seat's own audit rows, through the heartbeat's query, to the line."""
    could_not._is_smd_address("")  # puts this repo's overlay on the path, as the program does
    from core.caretaker import heartbeat

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE audit_log (id TEXT, ts TEXT, action_type TEXT, skill_name TEXT, metadata TEXT)")
    for n in range(src.STALLS_KEPT):
        told = {"tool": f"tool_{n}", "outcome": "error", "session_id": f"s-{n % 2}", "callback_timeout": True}
        row = (f"r-{n}", f"2026-10-13T10:0{n}:00+00:00", "TOOL_CALL_COMPLETED", None, json.dumps(told))
        conn.execute("INSERT INTO audit_log VALUES (?,?,?,?,?)", row)
    events = heartbeat.count_shortfalls(conn, NOW).events
    _, later = _stalls_then_a_delivery()
    items, resolved = src.shortfall_items(SEAT, events, CFG, NOW, later)
    assert len(items) == src.STALLS_KEPT and resolved == 0
    assert src.shortfall_items(SEAT, events[1:], CFG, NOW, later) == ([], src.STALLS_KEPT - 1)


def test_a_held_reply_whose_message_went_out_is_history():
    held = _row("REPLY_HELD", NOW - timedelta(hours=3), message_id=VID, reason="duplicate_reply")
    held["id"] = "HELD1"
    sent = _row("REPLY_SENT", NOW - timedelta(hours=4), in_reply_to=VID)
    assert src._held_then_sent([held, sent], "HELD1")
    assert not src._held_then_sent([held], "HELD1")


def test_a_stale_heartbeat_is_an_item_and_a_fresh_one_is_not():
    fresh = {"last_heartbeat_ts": (NOW - timedelta(minutes=2)).isoformat()}
    stale = {"last_heartbeat_ts": (NOW - timedelta(hours=1)).isoformat()}
    assert src.heartbeat_items(SEAT, fresh, CFG, NOW) == []
    assert _kinds(src.heartbeat_items(SEAT, stale, CFG, NOW)) == ["heartbeat_stale"]
    assert _kinds(src.heartbeat_items(SEAT, None, CFG, NOW)) == ["heartbeat_stale"]


def test_a_mailbox_poller_that_stopped_succeeding_is_an_item():
    ok = {"connectors_json": json.dumps({"msgraph_mail": {"consecutive_failures": 0, "last_ok_age_seconds": 40}})}
    dead = {"connectors_json": json.dumps({"msgraph_mail": {"consecutive_failures": 0, "last_ok_age_seconds": 7200}})}
    assert src.connector_items(SEAT, ok, NOW) == []
    assert _kinds(src.connector_items(SEAT, dead, NOW)) == ["auth_failed"]


def test_an_idle_smokeball_with_an_old_success_is_not_an_item():
    """Smokeball is called only when work needs it; an old last success is idleness."""
    idle = {"connectors_json": json.dumps({"smokeball": {"consecutive_failures": 0, "last_ok_age_seconds": 90000}})}
    assert src.connector_items(SEAT, idle, NOW) == []


# ---------------------------------------------------------------------------
# a seat that cannot be read
# ---------------------------------------------------------------------------


class _DeadClient:
    def read_page(self, kind, cursor=None, table=None):
        raise OSError("connection refused")


class _EmptyClient:
    def read_page(self, kind, cursor=None, table=None):
        return {"entries": [], "cursor": None}


def test_an_unreadable_ledger_is_an_item(monkeypatch):
    monkeypatch.setattr(cli.seam_pull, "seam_client_from_env", lambda slug: _DeadClient())
    console = cli.Console(cli._NoD1())
    items, _gaps, _resolved = cli.evaluate_seat(SEAT, CFG, console, NOW, None)
    assert "unreadable" in _kinds(items)


def test_a_ledger_that_reads_back_empty_is_unreadable_not_quiet():
    with pytest.raises(RuntimeError):
        cli.read_ledger(_EmptyClient(), NOW - timedelta(hours=1))


def test_an_unreadable_seat_can_never_produce_an_all_clear():
    unread = wh.item(SEAT, "unreadable", "ledger", NOW, "x", "y")
    plan = mail.decide(
        items=[unread],
        seats=[SEAT],
        gaps={},
        previous=None,
        since=NOW - timedelta(hours=2),
        now=NOW,
        all_clear_hour_utc=15,
    )
    assert plan.send and "all clear" not in plan.subject


def test_the_ulid_floor_sorts_at_its_instant():
    a = cli.ulid_floor(NOW)
    assert len(a) == 26 and cli.ulid_floor(NOW - timedelta(seconds=1)) < a < cli.ulid_floor(NOW + timedelta(seconds=1))


# ---------------------------------------------------------------------------
# new vs still open, and the all-clear
# ---------------------------------------------------------------------------


def test_an_item_seen_last_run_is_still_open_one_line():
    it = wh.item(SEAT, "no_reply", "abc", NOW - timedelta(hours=5), "A request ... NO reply", "do")
    previous = {mail.state_key(it.key): (NOW - timedelta(hours=5)).isoformat()}
    plan = mail.decide(
        items=[it],
        seats=[SEAT],
        gaps={},
        previous=previous,
        since=NOW - timedelta(hours=1),
        now=NOW,
        all_clear_hour_utc=15,
    )
    assert plan.new == [] and plan.still_open == [it]
    assert "(open 5h)" in plan.text and "To do" not in plan.text


def test_an_earlier_line_carries_the_id_it_is_closed_by_once():
    """Closing a line in work-health-closed.yaml needs its job id, which only the new line's To do named."""
    owed, said = "01" + "E" * 24, "01" + "F" * 24
    onset = NOW - timedelta(hours=5)
    items = [
        wh.item(SEAT, "job_hand_step", owed, onset, "Work is owed.", "do", task=owed),
        wh.item(SEAT, "job_hand_step", said, onset, f"Request {said} is owed.", "do", task=said),
    ]
    plan = mail.decide(
        items=items,
        seats=[SEAT],
        gaps={},
        previous={mail.state_key(it.key): onset.isoformat() for it in items},
        since=NOW - timedelta(hours=1),
        now=NOW,
        all_clear_hour_utc=15,
    )
    assert f"Work is owed. (open 5h; job {owed})" in plan.text and plan.text.count(said) == 1


def test_an_item_not_seen_last_run_is_new_full_text():
    it = wh.item(SEAT, "job_held", "j", NOW - timedelta(minutes=20), "held", "decide")
    plan = mail.decide(
        items=[it], seats=[SEAT], gaps={}, previous={}, since=NOW - timedelta(hours=1), now=NOW, all_clear_hour_utc=15
    )
    assert plan.new == [it] and "NEW  held" in plan.text and "To do: decide" in plan.text


def test_without_state_onset_decides_new():
    old = wh.item(SEAT, "job_held", "old", NOW - timedelta(hours=3), "old", "x")
    fresh = wh.item(SEAT, "job_held", "fresh", NOW - timedelta(minutes=10), "fresh", "x")
    plan = mail.decide(
        items=[old, fresh],
        seats=[SEAT],
        gaps={},
        previous=None,
        since=NOW - timedelta(hours=1),
        now=NOW,
        all_clear_hour_utc=15,
    )
    assert plan.new == [fresh] and plan.still_open == [old]


@pytest.mark.parametrize(
    ("now", "since", "sends"),
    [
        (NOW, NOW - timedelta(hours=1, minutes=40), True),  # first run after 15:00Z
        (NOW, NOW - timedelta(minutes=30), False),  # an earlier run today already passed 15:00Z
        (NOW.replace(hour=14), NOW.replace(hour=13), False),  # before the hour
    ],
)
def test_the_daily_all_clear(now, since, sends):
    plan = mail.decide(items=[], seats=[SEAT], gaps={}, previous=None, since=since, now=now, all_clear_hour_utc=15)
    assert plan.send is sends
    if sends:
        assert plan.subject.endswith("all clear")


def test_nothing_to_report_sends_nothing_off_the_hour():
    plan = mail.decide(
        items=[],
        seats=[SEAT],
        gaps={},
        previous=None,
        since=NOW - timedelta(minutes=30),
        now=NOW,
        all_clear_hour_utc=15,
    )
    assert not plan.send


# ---------------------------------------------------------------------------
# the hourly Smokeball check (connector-auth-check/pre_run.py)
# ---------------------------------------------------------------------------

_PRE_RUN = Path(__file__).resolve().parents[2] / "skills" / "connector-auth-check" / "pre_run.py"


def _pre_run():
    spec = importlib.util.spec_from_file_location("auth_pre_run", _PRE_RUN)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fake_python(tmp_path, line: str) -> str:
    script = tmp_path / "python"
    script.write_text(f"#!/bin/sh\necho '{line}'\n")
    script.chmod(0o755)
    return str(script)


def test_pre_run_tells_a_refusal_from_a_check_that_could_not_run(tmp_path, monkeypatch):
    module = _pre_run()
    monkeypatch.setenv("SMD_CONNECTOR_VENV_PYTHON", _fake_python(tmp_path, '{"ok": true}'))
    assert module.check()[0] == "ok"
    monkeypatch.setenv(
        "SMD_CONNECTOR_VENV_PYTHON",
        _fake_python(
            tmp_path, '{"ok": false, "refused": true, "error": "http_400", "detail": "rejected with HTTP 400"}'
        ),
    )
    assert module.check()[:2] == ("refused", "http_400")
    monkeypatch.setenv(
        "SMD_CONNECTOR_VENV_PYTHON",
        _fake_python(
            tmp_path, '{"ok": false, "refused": false, "error": "ModuleNotFoundError", "detail": "import failed"}'
        ),
    )
    assert module.check()[:2] == ("unchecked", "ModuleNotFoundError")
    monkeypatch.setenv("SMD_CONNECTOR_VENV_PYTHON", str(tmp_path / "absent"))
    assert module.check()[:2] == ("unchecked", "connector_python_missing")


def test_the_snippet_reads_a_4xx_refusal_as_refused(tmp_path):
    """Runs the real snippet against a stub connector whose token mint raises
    exactly what client._mint_token raises on invalid_grant."""
    pkg = tmp_path / "smokeball_connector"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "client.py").write_text(
        "class SmokeballAuthError(RuntimeError):\n    pass\n"
        "class _C:\n    def auth_status(self):\n"
        "        raise SmokeballAuthError('token mint (authorization_code) rejected with HTTP 400 at https://x/oauth2/token')\n"
        "def build_client_from_env():\n    return _C()\n"
    )
    import subprocess

    out = subprocess.run(  # noqa: S603 - sys.executable and a module-constant snippet from the pre_run under test; no shell
        [sys.executable, "-c", _pre_run()._CHECK_SNIPPET], capture_output=True, text=True, cwd=tmp_path, check=True
    ).stdout
    verdict = json.loads(out.strip().splitlines()[-1])
    assert verdict["refused"] is True and verdict["error"] == "http_400"


def test_pre_run_never_wakes_and_records_the_basis(tmp_path, monkeypatch, capsys):
    module = _pre_run()
    monkeypatch.setenv(
        "SMD_CONNECTOR_VENV_PYTHON",
        _fake_python(
            tmp_path, '{"ok": false, "refused": true, "error": "http_400", "detail": "rejected with HTTP 400"}'
        ),
    )
    seen = []
    monkeypatch.setattr(module, "_broker", lambda req: seen.append(req) or {"ok": True})
    assert module.main() == 0
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["wakeAgent"] is False
    row_meta = json.loads(seen[0]["row"]["metadata"])
    assert seen[0]["action"] == "suppressed_wake_append"
    assert row_meta["decision_basis"] == "connector_auth_refused:smokeball:http_400"
    # And the email reads that very row as a dead sign-in that pages.
    row = {
        "ts": NOW.isoformat(),
        "action_type": "SUPPRESSED_WAKE",
        "skill_name": "connector-auth-check",
        "metadata": seen[0]["row"]["metadata"],
    }
    assert [i.page.subject for i in auth.smokeball_auth_items(SEAT, [row], CFG, NOW, probe_scheduled=True)] == [
        f"[SMD Ops] {SEAT}: the Smokeball sign-in is dead"
    ]


def test_an_unsaved_refresh_token_pages_the_same_day(tmp_path, monkeypatch, capsys):
    """DS1 (2026-10-17 review): ``refresh_token_persisted: false`` (the token
    works now, bricks at the next restart) fell through to ``unchecked``,
    which never pages, though the module says it must page the same day."""
    module = _pre_run()
    monkeypatch.setenv(
        "SMD_CONNECTOR_VENV_PYTHON",
        _fake_python(tmp_path, '{"ok": false, "refused": false, "error": "refresh_token_not_persisted", "detail": ""}'),
    )
    assert module.check() == ("unsaved", "refresh_token_not_persisted", "")
    seen = []
    monkeypatch.setattr(module, "_broker", lambda req: seen.append(req) or {"ok": True})
    assert module.main() == 0
    row_meta = json.loads(seen[0]["row"]["metadata"])
    assert row_meta["decision_basis"] == "connector_auth_unsaved:smokeball:refresh_token_not_persisted"
    row = {
        "ts": NOW.isoformat(),
        "action_type": "SUPPRESSED_WAKE",
        "skill_name": "connector-auth-check",
        "metadata": seen[0]["row"]["metadata"],
    }
    items = auth.smokeball_auth_items(SEAT, [row], CFG, NOW, probe_scheduled=True)
    assert _kinds(items) == ["auth_failed"]
    assert items[0].page.subject == f"[SMD Ops] {SEAT}: the Smokeball sign-in will die at the next restart"
    assert "next restart" in items[0].what and "could not run" not in items[0].what
    # A later ok clears it, like a refusal.
    ok = _probe(NOW + timedelta(minutes=5), "ok")
    assert auth.smokeball_auth_items(SEAT, [row, ok], CFG, NOW + timedelta(minutes=6), probe_scheduled=True) == []


def test_every_smokeball_seat_authors_the_hourly_check():
    import yaml

    customers = Path(__file__).resolve().parents[2] / "customers"
    for path in sorted(customers.glob("[!_]*/customer.yaml")):
        has_smokeball, schedule = cli.seat_shape(yaml.safe_load(path.read_text()))
        # Every Smokeball seat authors the hourly check: it is the only detector.
        assert schedule or not has_smokeball, f"{path.parent.name} has Smokeball but no hourly sign-in check"


def test_the_state_file_names_no_work():
    """It is an Actions artifact on a public repository."""
    it = wh.item(SEAT, "job_held", "drafting:J1", NOW, "The drafting task on matter 967177 held", "x")
    plan = mail.decide(items=[it], seats=[SEAT], gaps={}, previous=None, since=None, now=NOW, all_clear_hour_utc=15)
    blob = json.dumps(plan.state)
    assert "967177" not in blob and "drafting" not in blob and SEAT not in blob


def _offline(monkeypatch, tmp_path, rows):
    path = tmp_path / "rows.json"
    path.write_text(json.dumps(rows))
    monkeypatch.setattr(cli, "graph_check", lambda slug: (None, None, None))
    monkeypatch.setattr(cli, "_NoD1", _ApD1)
    return path


class _ApD1:
    def execute(self, sql: str) -> list[dict]:
        if "customer_configs" in sql:
            deployed = sorted(AP_DEPLOYED | {("connector-auth-check", "13 * * * *")})
            return [
                {
                    "customer_slug": SEAT,
                    "personas_json": json.dumps([{"cron": [{"skill": k, "schedule": v} for k, v in deployed]}]),
                }
            ]
        return []


def test_the_run_log_carries_counts_never_the_email_text(tmp_path, capsys, monkeypatch):
    """The CI log of this public repository must never carry a matter number."""
    rows = _offline(
        monkeypatch,
        tmp_path,
        [
            _task("DRAFTING", "SUBMITTED", NOW - timedelta(hours=2), matter_number="967177"),
            _task("DRAFTING", "FAILED", NOW - timedelta(hours=1), reason="review_held: x"),
        ],
    )
    assert cli.main(["--rows", f"{SEAT}={rows}", "--now", NOW.isoformat(), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "job_failed" in out and "967177" not in out


def test_a_dead_sign_in_pages_every_run_on_its_own(monkeypatch, tmp_path):
    """A refused check produces its own email (not only a digest line), on this
    run and the next, and it reads like the other ops mail."""
    rows = _offline(monkeypatch, tmp_path, [_probe(NOW - timedelta(minutes=10), "refused")])
    sent = []
    monkeypatch.setattr(cli, "send", lambda subject, text, key: sent.append((subject, key, text)) or None)
    for now in (NOW, NOW + timedelta(minutes=40)):
        assert cli.main(["--rows", f"{SEAT}={rows}", "--now", now.isoformat()]) == 0
    pages = [s for s in sent if "sign-in is dead" in s[0]]
    assert [p[0] for p in pages] == [f"[SMD Ops] {SEAT}: the Smokeball sign-in is dead"] * 2
    assert pages[0][1] != pages[1][1]  # a fresh idempotency key each hour, so the repeat is not deduped away
    body = pages[0][2]
    above, below = body.split("---", 1)
    assert "WHAT HAPPENED: Smokeball is refusing" in above
    assert "WHAT YOU NEED TO DO: Email the client" in above
    assert "every hour" in above
    assert "re-consent" not in above and "token" not in above  # the machine's words stay below the fold
    assert "re-consent" in below
    assert "\u2014" not in body


def test_a_test_seats_dead_sign_in_is_listed_but_not_emailed(monkeypatch, tmp_path):
    rows = _offline(monkeypatch, tmp_path, [_probe(NOW - timedelta(minutes=10), "refused")])
    monkeypatch.setattr(cli, "footnoted_seats", lambda seats: frozenset(seats))
    sent = []
    monkeypatch.setattr(cli, "send", lambda subject, text, key: sent.append(subject) or None)
    assert cli.main(["--rows", f"{SEAT}={rows}", "--now", NOW.isoformat()]) == 0
    assert not [s for s in sent if "sign-in" in s]


def test_a_check_that_could_not_run_never_pages(monkeypatch, tmp_path):
    rows = _offline(monkeypatch, tmp_path, [_probe(NOW - timedelta(minutes=10), "unchecked", "boom")])
    sent = []
    monkeypatch.setattr(cli, "send", lambda subject, text, key: sent.append(subject) or None)
    assert cli.main(["--rows", f"{SEAT}={rows}", "--now", NOW.isoformat()]) == 0
    assert not [s for s in sent if "sign-in" in s]


def test_a_mailbox_sign_in_failure_pages():
    items = src.graph_probe_item(SEAT, "ops@example.test", "msgraph token mint rejected with HTTP 401", NOW)
    assert items[0].page.subject == f"[SMD Ops] {SEAT}: the mailbox sign-in check is failing"


def test_a_self_serve_seat_gets_the_same_checks_as_any_seat(monkeypatch):
    """ADR 0100 W6: one product. smd-office was set up the way an Operator
    bought online is, and is checked like every seat: the rows that are
    findings on any seat are findings there too.
    FALSIFIER: give such a seat machine checks only and its items come back empty."""
    hosted = ["smd-office"]
    # smd-office is paused (seat.yaml); this test is about the checks it gets.
    for var in (
        "OPERATOR_RUNTIME_READ_URL",
        "OPERATOR_RUNTIME_READ_SECRET",
    ):  # a shell that holds them reads the live seat
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(cli.seat_dirs, "paused_slugs", lambda root: {})
    rows = [_inbound(NOW - timedelta(hours=1)), _task("DRAFTING", "SUBMITTED", NOW - timedelta(hours=5))]
    for seat in hosted:
        console = _console()
        console.status[seat] = {"last_heartbeat_ts": (NOW - timedelta(minutes=1)).isoformat()}
        items, gaps, _ = cli.evaluate_seat(seat, CFG, console, NOW, rows)
        assert {"no_reply", "job_stuck"} <= set(_kinds(items)), seat
        assert not any("machine checks only" in g for g in gaps)


def test_a_task_held_for_an_unproven_work_kind_is_waiting_not_stuck():
    rows = [
        _task("LITIGATION", "SUBMITTED", NOW - timedelta(hours=5), reason="lane_unproven: litigation-status"),
    ]
    items = wh.task_items(SEAT, rows, CFG, NOW, revoked=set())
    assert _kinds(items) == ["job_held"]
    assert "proof run" in items[0].what and "work-kind-proof.sh" in items[0].todo


def test_the_no_reply_threshold_is_per_purpose():
    """A release twin answers within 5 minutes; every other seat within 30 (ADR 0107).
    The twin is found by its authored purpose, never by its slug."""
    twin = seat_purpose.release_twins()[0]
    assert CFG.no_reply_for(twin) == 5 and CFG.no_reply_for(SEAT) == 30
    rows = [_inbound(NOW - timedelta(minutes=6))]
    assert _kinds(wh.request_items(twin, rows, CFG, NOW)) == ["no_reply"]
    assert wh.request_items(SEAT, rows, CFG, NOW) == []


def test_a_renamed_twin_takes_the_purpose_threshold_with_no_contract_edit():
    seats = {"ap-staging": {"purpose": "release-twin", "twin_of": "x", "provisioned": True}}
    cfg = wh.load_config(seats=seats)
    assert cfg.no_reply_for("ap-staging") == 5 and cfg.no_reply_for("another-seat") == 30


def test_a_purpose_override_must_name_a_purpose(tmp_path):
    bad = tmp_path / "wh.yaml"
    bad.write_text(wh.CONTRACT_PATH.read_text().replace("  release-twin: 5", "  staging: 5"))
    with pytest.raises(ValueError):
        wh.load_config(bad)


def test_a_drafting_task_held_by_the_work_kind_gate_is_waiting_not_stuck_in_queue():
    """For drafting the hold writes no audit row; the seat's lane_unproven card is
    the signal. Without the card the same row IS stuck (the falsifier)."""
    rows = [_task("DRAFTING", "SUBMITTED", NOW - timedelta(hours=3))]
    assert _kinds(wh.task_items(SEAT, rows, CFG, NOW)) == ["job_stuck"]
    card = {
        "work_kind": "drafting",
        "task_kind": "document-drafter.discovery_set",
        "event_at": (NOW - timedelta(hours=3) + timedelta(seconds=40)).isoformat(),
    }
    items = wh.task_items(SEAT, rows, CFG, NOW, None, [card])
    assert _kinds(items) == ["job_held"] and "document-drafter.discovery_set" in items[0].what
    other_work_kind = {**card, "work_kind": "demand"}
    assert _kinds(wh.task_items(SEAT, rows, CFG, NOW, None, [other_work_kind])) == ["job_stuck"]


def test_a_failed_delivery_proof_is_open_until_proven():
    fail = _row(
        "DELIVERY_PROOF_FAILED",
        NOW - timedelta(hours=1),
        task_id="J7",
        work_kind="drafting",
        code="readback_mismatch",
        detail="x",
    )
    items = proof.delivery_proof_items(SEAT, [fail], CFG, NOW)
    assert _kinds(items) == ["job_failed"] and "the files on the matter differ" in items[0].what
    proven = _row("DELIVERY_PROVEN", NOW - timedelta(minutes=30), task_id="J7", work_kind="drafting")
    assert proof.delivery_proof_items(SEAT, [fail, proven], CFG, NOW) == []


def test_a_reply_found_after_the_deadline_closes_reply_unproven():
    """Triage 10-20 and 11-02: the reply went at minute 21 and the alarm stayed."""
    fail = _row(
        "DELIVERY_PROOF_FAILED", NOW - timedelta(hours=1), task_id="J9", work_kind="negotiation", code="reply_unproven"
    )
    assert _kinds(proof.delivery_proof_items(SEAT, [fail], CFG, NOW)) == ["job_failed"]

    def sent(at, task="J9", **md):
        fields = {"outcome": "sent", "lookup": "ok", "reply_binding": f"negotiation_task:{task}:1:delivered", **md}
        return _row("CONFIRM_SEND_DISPATCHED", at, **fields)

    later = NOW - timedelta(minutes=58)
    assert proof.delivery_proof_items(SEAT, [fail, sent(later)], CFG, NOW) == []
    # Each of these leaves the alarm open: the reply is not proven to have gone.
    for row in (
        sent(later, task="OTHER"),
        sent(later, outcome="failed"),
        sent(later, lookup="failed: not found"),
        sent(NOW - timedelta(hours=2)),
    ):
        assert _kinds(proof.delivery_proof_items(SEAT, [fail, row], CFG, NOW)) == ["job_failed"]
    # A different proof failure is not answered by a reply.
    other = _row(
        "DELIVERY_PROOF_FAILED",
        NOW - timedelta(hours=1),
        task_id="J9",
        work_kind="negotiation",
        code="readback_mismatch",
    )
    assert _kinds(proof.delivery_proof_items(SEAT, [other, sent(later)], CFG, NOW)) == ["job_failed"]


def test_a_proof_failure_after_a_released_hold_is_reported():
    """DB1 (2026-10-17 review): any earlier HELD row dropped the task's proof
    failure, so held -> released -> delivered -> proof failed reached nobody
    (job_items sees it delivered). Only a HELD/FAILED landing at or after the
    proof failure already reports it."""
    rows = [
        _task("MEDCHRON", "SUBMITTED", NOW - timedelta(hours=10), task_id="J9"),
        _task("MEDCHRON", "HELD", NOW - timedelta(hours=9), task_id="J9", reason="review_held"),
        _task("MEDCHRON", "DELIVERED", NOW - timedelta(hours=8), task_id="J9"),
        _row("DELIVERY_PROOF_FAILED", NOW - timedelta(hours=8) + timedelta(minutes=5), task_id="J9",
             work_kind="medchron", code="readback_mismatch"),
    ]  # fmt: skip
    # job_items sees a delivery that needed a hand (the release): that is its own
    # fact, the hand step, and never stands in for the proof failure below.
    assert _kinds(wh.task_items(SEAT, rows, CFG, NOW)) == ["job_hand_helped"]
    assert _kinds(proof.delivery_proof_items(SEAT, rows, CFG, NOW)) == ["job_failed"]
    # A hold AFTER the proof failure is the task's own line already: one line, not two.
    later = [*rows, _task("MEDCHRON", "HELD", NOW - timedelta(hours=7), task_id="J9", reason="update_held: x")]
    assert proof.delivery_proof_items(SEAT, later, CFG, NOW) == []


def test_a_missed_hourly_run_is_an_item_and_breaks_the_all_clear():
    """A dropped schedule slot must never read as silence."""
    assert wh.missed_run_items(NOW - timedelta(minutes=60), CFG, NOW) == []
    gap = wh.missed_run_items(NOW - timedelta(hours=3), CFG, NOW)
    assert _kinds(gap) == ["monitor_gap"] and "Previous run missing" in gap[0].what
    plan = mail.decide(
        items=gap, seats=[SEAT], gaps={}, previous=None, since=NOW - timedelta(hours=3), now=NOW, all_clear_hour_utc=15
    )
    assert plan.send and "all clear" not in plan.subject and "\nwork-health\n" in plan.text


def test_slots_before_the_machine_adopted_the_schedule_are_not_owed():
    """The 2026-10-13 21:21Z A&P false line: published 20:35Z, booted 21:12Z,
    and 23 hourly slots before the boot were reported missed."""
    deployed = {("connector-auth-check", "13 * * * *"), ("daily-thing", "47 5 * * *")}
    rows = [_wake("daily-thing", datetime(2026, 10, 13, 12, 48, tzinfo=UTC))]
    booted = NOW - timedelta(minutes=40)  # 15:50Z boot; the 16:13Z slot is not yet gradable at 16:30Z
    boot = {"last_heartbeat_ts": NOW.isoformat(), "process_uptime_seconds": 40 * 60}
    assert src.schedule_adopted_at((booted - timedelta(minutes=37)).isoformat(), boot) == booted
    assert src.schedule_adopted_at((booted + timedelta(minutes=5)).isoformat(), boot) is None
    items = src.missed_slot_items("pilot", rows, CFG, NOW, boot, PILOT_GIT, deployed, booted)
    assert items == []
    # Not yet booted into the published schedule: one line, no grading.
    items = src.missed_slot_items("pilot", rows, CFG, NOW, boot, PILOT_GIT, deployed, None)
    assert _kinds(items) == ["schedule_drift"] and "not been rebuilt" in items[0].what


class _PublishD1:
    """customer_configs as the console holds it: one row, two timestamps."""

    def __init__(self, synced_at, schedule_changed_at):
        self.row = {
            "customer_slug": "pilot",
            "personas_json": json.dumps([{"cron": [{"skill": "connector-auth-check", "schedule": "13 * * * *"},
                                                    {"skill": "daily-thing", "schedule": "47 5 * * *"}]}]),
            "synced_at": synced_at.isoformat() if synced_at else None,
            "schedule_changed_at": schedule_changed_at.isoformat() if schedule_changed_at else None,
        }  # fmt: skip

    def execute(self, sql: str) -> list[dict]:
        return [self.row] if "customer_configs" in sql else []


def _graded_after_publish(synced_at, schedule_changed_at):
    """Machine booted two days ago; daily-thing's 12:47Z slot today did not run;
    the hourly check ran every hour. The console row decides whether that miss
    is graded."""
    boot = {"last_heartbeat_ts": NOW.isoformat(), "process_uptime_seconds": 2 * 86400}
    console = cli.Console(_PublishD1(synced_at, schedule_changed_at))
    assert console.error is None
    rows = [_wake("connector-auth-check", NOW - timedelta(minutes=m)) for m in range(17, 1440, 60)]
    adopted = src.schedule_adopted_at(console.schedule_changed_at.get("pilot"), boot)
    deployed = src.deployed_cron(console.personas.get("pilot"))
    return src.missed_slot_items("pilot", rows, CFG, NOW, boot, PILOT_GIT, deployed, adopted)


def test_a_republish_that_did_not_change_the_schedule_leaves_grading_on():
    """FALSIFIER for 2026-10-19: #3332 only removed hermes_ref from A&P's
    customer.yaml, its publish moved synced_at past the Machine's boot, and
    every scheduled run went ungraded until the next rebuild. Grading follows
    when the SCHEDULE changed, so the missed daily run is still reported."""
    republished = NOW - timedelta(hours=3)  # after the boot
    items = _graded_after_publish(synced_at=republished, schedule_changed_at=NOW - timedelta(days=6))
    assert _kinds(items) == ["missed_slot"] and "daily-thing" in items[0].what
    # Grading against synced_at, the defect, would have said nothing was owed.
    boot = {"last_heartbeat_ts": NOW.isoformat(), "process_uptime_seconds": 2 * 86400}
    assert src.schedule_adopted_at(republished.isoformat(), boot) is None


def test_a_real_schedule_change_still_waits_for_the_rebuild():
    """The 2026-10-13 guard stays: a schedule published after the boot is not
    graded (one drift line, no misses) until the Machine boots into it."""
    changed = NOW - timedelta(hours=3)
    items = _graded_after_publish(synced_at=changed, schedule_changed_at=changed)
    assert _kinds(items) == ["schedule_drift"] and "not been rebuilt" in items[0].what


def test_a_row_without_schedule_changed_at_falls_back_to_synced_at():
    """A row not re-projected since migration 0130 keeps the old, conservative
    answer: suspended, never graded against a schedule the seat may not run."""
    items = _graded_after_publish(synced_at=NOW - timedelta(hours=3), schedule_changed_at=None)
    assert _kinds(items) == ["schedule_drift"]
    items = _graded_after_publish(synced_at=NOW - timedelta(days=6), schedule_changed_at=None)
    assert _kinds(items) == ["missed_slot"]


def test_a_task_a_person_ended_as_superseded_is_not_open_work():
    rows = [
        _task("MEDCHRON", "SUBMITTED", NOW - timedelta(minutes=10)),
        _task("MEDCHRON", "FAILED", NOW - timedelta(minutes=9), reason="superseded: relaunched"),
    ]
    assert wh.task_items(SEAT, rows, CFG, NOW) == []


# ---------------------------------------------------------------------------
# the 2026-10-16 redesign: one line per problem, plain words, clients first
# ---------------------------------------------------------------------------


def _refused_stream(start: datetime, minutes: int) -> list[dict]:
    """An out-of-turn send refused by the outbound scan every 30 seconds: the
    A&P lapse-letter loop of 2026-10-15/16."""
    return [
        _row(
            "FABRICATION_FILTER_TRIGGERED",
            start + timedelta(seconds=30 * i),
            tool="smd_send_message",
            marker_hits="['specific-dollar-amount']",
        )
        for i in range(minutes * 2)
    ]


def test_a_repeating_refused_send_is_one_line_not_one_per_half_hour():
    """FALSIFIER: before the redesign the reconciler's half-hour slices each
    became an item; three hours of refusals was six lines."""
    rows = _refused_stream(NOW - timedelta(hours=3), 170)
    items, _ = src.silent_run_items(SEAT, rows, CFG, NOW)
    assert _kinds(items) == ["silent_run"]
    assert "blocked by the safety check" in items[0].what
    assert "times since" in items[0].what
    later, _ = src.silent_run_items(SEAT, rows + _refused_stream(NOW, 30), CFG, NOW + timedelta(hours=1))
    assert [i.key for i in later] == [items[0].key]


def test_a_refused_letter_whose_request_was_closed_is_not_open_work():
    """FALSIFIER: on 2026-10-16 the A&P lapse letter was refused 5,246 times,
    then SMD closed its request by hand (RULE_LAPSED 13 s after the last
    refusal), yet the email still said "Whoever it was for has not been told".
    A closing row long after the last refusal, or refusals that keep coming
    after it, stay open."""
    start = NOW - timedelta(hours=3)
    rows = _refused_stream(start, 170)
    last = start + timedelta(seconds=30 * (len(rows) - 1))
    told = _row("RULE_LAPSED", last + timedelta(seconds=13), proposal_id="7fbf43bb")
    items, resolved = src.silent_run_items(SEAT, rows + [told], CFG, NOW)
    assert items == [] and resolved == 1
    stale = _row("RULE_LAPSED", last + timedelta(minutes=10), proposal_id="7fbf43bb")
    assert _kinds(src.silent_run_items(SEAT, rows + [stale], CFG, NOW)[0]) == ["silent_run"]
    more = _refused_stream(last + timedelta(seconds=30), 5)
    assert _kinds(src.silent_run_items(SEAT, rows + [told] + more, CFG, NOW)[0]) == ["silent_run"]


def test_a_delivered_task_with_a_work_kind_alert_is_not_called_undelivered():
    """Six of the 33 lines on 2026-10-16: negotiation runs that delivered, whose
    kind of work carried a held offer as an alert in the same second."""
    at = NOW - timedelta(hours=2)
    proven = _row("DELIVERY_PROVEN", at, task_id="N1", work_kind="negotiation")
    alert = _row(
        "DELIVERY_PROOF_FAILED",
        at,
        task_id="N1",
        work_kind="negotiation",
        code="review_held",
        detail="job: delivered, and its lane raised review_held",
    )
    assert proof.delivery_proof_items(SEAT, [proven, alert], CFG, NOW) == []
    # A run that says what it left off is a line of its own, whatever else lands on the task.
    left = "job: delivered, and its lane raised review_held: 2 events left off; matters 1001, 1002"
    said = _row("DELIVERY_PROOF_FAILED", at, task_id="N1", work_kind="negotiation", code="review_held", detail=left)
    late = _row("DELIVERY_PROVEN", at + timedelta(minutes=5), task_id="N1", work_kind="negotiation")
    (line,) = proof.delivery_proof_items(SEAT, [said, proven, alert, late], CFG, NOW)
    assert line.kind == "job_hand_step" and line.what.endswith("with 2 events left off; matters 1001, 1002.")
    odd = said | {"metadata": json.dumps(proof.meta(said) | {"detail": left.replace("1001", "26-#1 (Doe & Roe)")})}
    (line,) = proof.delivery_proof_items(SEAT, [odd], CFG, NOW)  # a firm numbers its matters as it likes
    assert line.what.endswith("with 2 events left off; matters 26-#1 (Doe & Roe), 1002.")
    unread = left.replace("2 events", "0 events") + "; 1 paper could not be read in full"
    papers = _row("DELIVERY_PROOF_FAILED", at, task_id="N1", work_kind="negotiation", code="review_held", detail=unread)
    (line,) = proof.delivery_proof_items(SEAT, [papers, proven], CFG, NOW)
    assert line.what.endswith("with 0 events left off; matters 1001, 1002; 1 paper could not be read in full.")
    mismatch = _row(
        "DELIVERY_PROOF_FAILED", at, task_id="N1", work_kind="negotiation", code="readback_mismatch", detail="x"
    )
    assert _kinds(proof.delivery_proof_items(SEAT, [said, mismatch], CFG, NOW)) == ["job_failed", "job_hand_step"]
    held = _row("DELIVERY_PROOF_FAILED", at, task_id="N2", work_kind="negotiation", code="review_held", detail="held")
    assert _kinds(proof.delivery_proof_items(SEAT, [held], CFG, NOW)) == ["job_failed"]


def test_test_seats_are_a_footnote_but_a_failed_read_is_always_listed():
    client = wh.item(SEAT, "no_reply", "a", NOW - timedelta(hours=1), "A request has had NO reply", "answer it")
    pilot = wh.item("pilot-smokeball", "connector_alert", "b", NOW - timedelta(days=60), "Open alert x", "work it")
    broken = wh.item("smd-staging", "unreadable", "c", NOW, "Could not read this seat's work ledger", "fix it")
    plan = mail.decide(
        items=[client, pilot, broken],
        seats=[SEAT, "pilot-smokeball", "smd-staging"],
        gaps={},
        previous=None,
        since=NOW - timedelta(hours=1),
        now=NOW,
        all_clear_hour_utc=15,
        test_seats=frozenset({"pilot-smokeball", "smd-staging"}),
    )
    assert plan.subject == "[SMD Ops] Work health: 2 need attention (2 new)"
    assert plan.text.startswith("2 things need attention, 2 new since the last email.")
    assert "Open alert x" not in plan.text
    assert "Test seats, not listed: pilot-smokeball 1." in plan.text
    assert "Could not read this seat's work ledger" in plan.text
    assert plan.text.index(SEAT) < plan.text.index("smd-staging")


def test_only_test_seat_items_send_nothing_until_the_daily_all_clear():
    pilot = wh.item("pilot-smokeball", "connector_alert", "b", NOW - timedelta(days=60), "Open alert x", "work it")
    kwargs = dict(
        items=[pilot],
        seats=[SEAT, "pilot-smokeball"],
        gaps={},
        previous=None,
        now=NOW,
        all_clear_hour_utc=15,
        test_seats=frozenset({"pilot-smokeball"}),
    )
    assert not mail.decide(since=NOW - timedelta(minutes=30), **kwargs).send
    daily = mail.decide(since=NOW - timedelta(hours=2), **kwargs)
    assert daily.subject.endswith("all clear")
    assert "Test seats, not listed: pilot-smokeball 1." in daily.text


def test_times_read_in_phoenix():
    assert wh.hhmm(datetime(2026, 10, 16, 14, 51, tzinfo=UTC)) == "Oct 16 7:51am MST"
    assert wh.hhmm(datetime(2026, 1, 5, 23, 5, tzinfo=UTC)) == "Jan 5 4:05pm MST"


def test_a_seat_is_hidden_only_when_its_own_yaml_says_it_is_not_a_client():
    assert cli.footnoted_seats(["ashton-price", "brokery", "pilot-smokeball", "ap-staging", "no-such-seat"]) == {
        "pilot-smokeball",
        "ap-staging",
    }


# ---------------------------------------------------------------------------
# a reply that said it could not be done: SMD owes the answer (2026-11-19)
# ---------------------------------------------------------------------------

OTHER_VID = "AAMkOTHERREQUEST"


def _declined(code: str = "cannot_complete") -> list[dict]:
    """A request, the fixed could-not reply to it, then later replies: a second
    reply in the same thread and the seat's next answer to someone else."""
    at = NOW - timedelta(hours=3)
    return [
        _inbound(at),
        _row("REPLY_SENT", at + timedelta(minutes=1), in_reply_to=VID, could_not=code),
        _row("REPLY_SENT", at + timedelta(minutes=30), in_reply_to=VID),
        _inbound(at + timedelta(minutes=40), vid=OTHER_VID),
        _row("REPLY_SENT", at + timedelta(minutes=41), in_reply_to=OTHER_VID),
        _row("DRAFTING_TASK_DELIVERED", at + timedelta(minutes=50), task_id="J9"),
    ]


def test_a_could_not_reply_stays_listed_after_later_replies():
    """FALSIFIER: clear it on a later REPLY_SENT (the shortfall line's
    ``answered_after``) and the acknowledgment-shaped reply, or the next answer
    to anyone, would drop the request SMD owes."""
    items = could_not.could_not_items(SEAT, _declined(), CFG, NOW)
    assert _kinds(items) == ["could_not"]
    assert wh.card_id(VID) in items[0].what and "cannot_complete" in items[0].what
    # The request itself is answered, so it is not also a no-reply line.
    assert wh.request_items(SEAT, _declined(), CFG, NOW) == []


def test_a_could_not_request_stays_listed_after_a_workspace_delivery():
    """A delivery can leave part of the request not made, and its record does not say which."""
    rows = [*_declined(), _bound_reply(NOW - timedelta(minutes=5))]
    assert _kinds(could_not.could_not_items(SEAT, rows, CFG, NOW)) == ["could_not"]


@pytest.mark.parametrize("minutes, kinds", [(2, []), (0, ["could_not"])])
def test_a_request_the_seat_names_finished_after_the_last_could_not_drops_off(minutes, kinds):
    """FALSIFIER: hide it whenever finished, and "I can't" said again after the finish is told to nobody."""
    (said,) = [ts for ts, r in src.stamped(_declined()) if src.meta(r).get("could_not")]
    again = _row("REPLY_SENT", said + timedelta(minutes=1), in_reply_to=VID, could_not="cannot_complete")
    ended = {VID: (said + timedelta(minutes=minutes)).isoformat()}
    assert _kinds(could_not.could_not_items(SEAT, [*_declined(), again], CFG, NOW, finished=ended)) == kinds


def test_a_could_not_request_is_emailed_new_once_then_carried():
    items = could_not.could_not_items(SEAT, _declined(), CFG, NOW)
    new, still, state = mail.split_new(items, None, NOW - timedelta(hours=4), NOW)
    assert [i.kind for i in new] == ["could_not"] and still == []
    later = NOW + timedelta(hours=1)
    again = could_not.could_not_items(SEAT, _declined(), CFG, later)
    new2, still2, _ = mail.split_new(again, mail.dump_state(state), NOW, later)
    assert new2 == [] and [i.kind for i in still2] == ["could_not"]


def test_a_could_not_request_smd_closed_drops_off():
    closed = {(SEAT, wh.card_id(VID))}
    assert could_not.could_not_items(SEAT, _declined(), CFG, NOW, closed) == []


def test_a_could_not_reply_to_smds_own_address_is_not_listed():
    """SMD writing in (a probe, a desk test) is not a firm person owed an
    answer: the heartbeat skips such replies, and so does this line now."""
    at = NOW - timedelta(hours=3)
    rows = [
        _inbound(at),
        _row(
            "REPLY_SENT",
            at + timedelta(minutes=1),
            in_reply_to=VID,
            could_not="cannot_complete",
            recipient="team@smd.services",
        ),
    ]
    assert could_not.could_not_items(SEAT, rows, CFG, NOW) == []
    rows[1] = _row(
        "REPLY_SENT",
        at + timedelta(minutes=1),
        in_reply_to=VID,
        could_not="cannot_complete",
        recipient="pat@firm.example",
    )
    assert _kinds(could_not.could_not_items(SEAT, rows, CFG, NOW)) == ["could_not"]


def test_a_reply_that_did_answer_is_not_listed():
    rows = [_inbound(NOW - timedelta(hours=1)), _row("REPLY_SENT", NOW - timedelta(minutes=59), in_reply_to=VID)]
    assert could_not.could_not_items(SEAT, rows, CFG, NOW) == []


def test_the_could_not_shortfall_is_not_listed_twice():
    """The heartbeat's ``reply_could_not:`` shortfall is the same reply; the
    request line above says it, with the person and the card."""
    row = {
        "ts": (NOW - timedelta(hours=1)).isoformat(),
        "class": "failed",
        "tool": "reply_relay",
        "code": "reply_could_not:cannot_complete",
    }
    items, _ = src.shortfall_items(SEAT, [row], CFG, NOW, [])
    assert items == []


# -- a kind of work SMD closed on purpose: the workspace takes it (2026-12-07) ---------------

CHRON = "medical-chronology-maintainer"


def test_a_task_waiting_on_a_revoked_work_kind_is_the_work_runners_not_a_proof_to_run():
    """The firm's seat, 12:23 MST: a chronology waited on a kind of work revoked because the work
    runner in the firm's workspace takes that kind, and the reading said "waiting on SMD's
    proof run" with the proof command, the one act that would send it down the closed
    route. FALSIFIER: drop the revoked check in ``job_items`` and this reads proof run."""
    note = f"lane_unproven: {CHRON}"
    fresh = [_task("MEDCHRON", "SUBMITTED", NOW - timedelta(minutes=20), task_id="M1", reason=note)]
    assert wh.task_items(SEAT, fresh, CFG, NOW, revoked={CHRON}) == []  # the pickup has not had its hour yet
    late = [_task("MEDCHRON", "SUBMITTED", NOW - timedelta(hours=2), task_id="M1", reason=note)]
    items = wh.task_items(SEAT, late, CFG, NOW, revoked={CHRON})
    assert _kinds(items) == ["job_held"]
    assert (
        "waiting for the Document Deliverables System in the firm's workspace: medical-chronology-maintainer"
        in items[0].what
    )
    assert "ops-machine.md" in items[0].todo
    assert "proof" not in items[0].what + items[0].todo and "work-kind-proof.sh" not in items[0].todo


def test_a_drafting_task_on_a_revoked_work_kind_reads_from_the_seats_card():
    rows = [_task("DRAFTING", "SUBMITTED", NOW - timedelta(hours=3))]
    card = {
        "work_kind": "drafting",
        "task_kind": "document-drafter.memo",
        "event_at": (NOW - timedelta(hours=3) + timedelta(seconds=40)).isoformat(),
    }
    items = wh.task_items(SEAT, rows, CFG, NOW, None, [card], revoked={"document-drafter.memo"})
    assert _kinds(items) == ["job_held"] and "document-drafter.memo" in items[0].what


@pytest.mark.parametrize("revoked", [True, False], ids=["closed_on_the_seat", "file_unreadable"])
@pytest.mark.parametrize(
    "work_kind,key",
    [
        ("DRAFTING", "document-drafter.memo"),
        ("DRAFTING", "document-drafter.a_class_added_later"),
        ("DEMAND", "demand-letter-drafter"),
    ],
)
def test_a_queued_task_nothing_takes_reads_at_once_as_a_hand_finish(work_kind, key, revoked):
    """No pickup is coming, so there is no hour to wait out and no workspace or proof run to name. FALSIFIER:
    drop the ``work_kind_takers`` check and the first reads as the workspace's, the second as SMD's proof run."""
    assert work_kind_takers.nothing_takes(key)
    rows = [_task(work_kind, "SUBMITTED", NOW - timedelta(minutes=5), task_id="N1", reason=f"lane_unproven: {key}")]
    items = wh.task_items(SEAT, rows, CFG, NOW, revoked={key} if revoked else set())
    assert _kinds(items) == ["job_held"]
    assert f"needs a hand finish: {key}" in items[0].what and "does not release it" in items[0].what
    assert f"withdraw {work_kind.lower()} N1" in items[0].todo
    said = items[0].what + items[0].todo
    assert "work runner" not in said and "proof run" not in said and "dry-run" not in said


@pytest.mark.parametrize("key", work_kind_takers.WORKSPACE_KEYS)
def test_a_work_kind_a_workspace_takes_never_reads_as_a_hand_finish(key):
    rows = [_task("MEDCHRON", "SUBMITTED", NOW - timedelta(hours=2), task_id="N2", reason=f"lane_unproven: {key}")]
    for revoked in ({key}, set()):
        [item] = wh.task_items(SEAT, rows, CFG, NOW, revoked=revoked)
        assert "hand finish" not in item.what


def test_a_task_the_workspace_took_is_not_waiting_on_a_proof():
    """After the take the newest row is RUNNING with a ``workrunner`` reason: the task
    runs in the firm's workspace. FALSIFIER: read any kind note in the task's history and
    this running task reads "waiting on SMD's proof run"."""
    rows = [
        _task("MEDCHRON", "SUBMITTED", NOW - timedelta(minutes=50), task_id="M2"),
        _task("MEDCHRON", "SUBMITTED", NOW - timedelta(minutes=49), task_id="M2", reason=f"lane_unproven: {CHRON}"),
        _task("MEDCHRON", "RUNNING", NOW - timedelta(minutes=30), task_id="M2",
             reason=f"workrunner: taken by the firm's workspace ({CHRON})"),
    ]  # fmt: skip
    for revoked in (set(), {CHRON}):
        assert wh.task_items(SEAT, rows, CFG, NOW, revoked=revoked) == []


@pytest.mark.parametrize("work_kind,key", [("MEDCHRON", CHRON)])
def test_a_task_the_workspace_handed_back_waits_again(work_kind, key):
    """The release writes ``*_JOB_RELEASED`` (never a second SUBMITTED). FALSIFIER: skip
    that row and the task reads as the workspace's, running, long after it was handed back."""
    took = f"workrunner: taken by the firm's workspace ({key})"
    rows = [
        _task(work_kind, "SUBMITTED", NOW - timedelta(hours=4), task_id="M3"),
        _task(work_kind, "RUNNING", NOW - timedelta(hours=3), task_id="M3", reason=took),
        _row(f"{work_kind}_JOB_RELEASED", NOW - timedelta(hours=2), task_id="M3", state="submitted", prev_state="running",
             reason=f"lane_unproven: {key}"),
    ]  # fmt: skip
    items = wh.task_items(SEAT, rows, CFG, NOW, revoked={key})
    assert _kinds(items) == ["job_held"]
    assert f"waiting for the Document Deliverables System in the firm's workspace: {key}" in items[0].what


@pytest.mark.parametrize("note", ["MEDCHRON_TASK_KIND_HELD", "MEDCHRON_TASK_SUBMITTED"])
def test_the_chronologys_work_kind_note_is_read_in_either_shape(note):
    """The kind gate's note is MEDCHRON_TASK_KIND_HELD since 2026-12-07; a task already waiting on the seat
    carries the SUBMITTED note written before. FALSIFIER: skip the new row and a waiting chronology reads as
    a queued task past its limit, never as the workspace's or a proof to run."""
    rows = [
        _task("MEDCHRON", "SUBMITTED", NOW - timedelta(hours=2, minutes=1), task_id="M4"),
        _row(note, NOW - timedelta(hours=2), task_id="M4", state="submitted", reason=f"lane_unproven: {CHRON}"),
    ]
    items = wh.task_items(SEAT, rows, CFG, NOW, revoked={CHRON})
    assert _kinds(items) == ["job_held"]
    assert f"waiting for the Document Deliverables System in the firm's workspace: {CHRON}" in items[0].what
    items = wh.task_items(SEAT, rows, CFG, NOW, revoked=set())
    assert _kinds(items) == ["job_held"] and "waiting on SMD's proof run" in items[0].what


def _retaken(at_take: datetime, delivered: bool) -> list[dict]:
    """Submitted, the kind note, the take, a release, the take again (a PROGRESS row from submitted,
    workspace_broker/medchron_take.py), and the delivery when ``delivered``."""
    took = f"workrunner: taken by the firm's workspace ({CHRON})"
    note = f"lane_unproven: {CHRON}"
    rows = [
        _task("MEDCHRON", "SUBMITTED", at_take - timedelta(hours=1), task_id="M5"),
        _row("MEDCHRON_TASK_KIND_HELD", at_take - timedelta(minutes=50), task_id="M5", state="submitted", reason=note),
        _row("MEDCHRON_TASK_RUNNING", at_take - timedelta(minutes=40), task_id="M5", state="running", reason=took),
        _row("MEDCHRON_TASK_RELEASED", at_take - timedelta(minutes=30), task_id="M5", state="submitted",
             prev_state="running", reason=note),
        _row("MEDCHRON_TASK_PROGRESS", at_take, task_id="M5", state="running", prev_state="submitted", reason=took),
    ]  # fmt: skip
    if delivered:
        rows.append(_row("MEDCHRON_TASK_DELIVERED", at_take + timedelta(minutes=30), task_id="M5", state="delivered"))
    return rows


def test_a_chronology_taken_again_after_a_release_reads_as_running():
    """FALSIFIER: read the re-take's PROGRESS row as a moment only and the task reads as waiting for the
    workspace while it runs, and is never flagged when it runs past its kind's limit."""
    assert wh.task_items(SEAT, _retaken(NOW - timedelta(minutes=10), False), CFG, NOW, revoked={CHRON}) == []
    late = wh.task_items(SEAT, _retaken(NOW - timedelta(hours=13), False), CFG, NOW, revoked={CHRON})
    assert _kinds(late) == ["job_stuck"]


def test_a_chronology_the_workspace_delivered_is_not_a_hand_step():
    """The wait at a kind the seat closed FOR the workspace is the route, not a person stepping in. FALSIFIER:
    count it and every chronology the workspace delivers reads "only after a person stepped in"."""
    rows = _retaken(NOW - timedelta(hours=1), True)
    assert wh.task_items(SEAT, rows, CFG, NOW, revoked={CHRON}) == []
    open_work_kind = wh.task_items(SEAT, rows, CFG, NOW, revoked=set())  # a kind waiting on SMD's proof: a step
    assert _kinds(open_work_kind) == [wh.HAND_HELPED] and "held for SMD's kind proof" in open_work_kind[0].what


@pytest.mark.parametrize("note", ["MEDCHRON_TASK_KIND_HELD", "MEDCHRON_TASK_SUBMITTED"])
def test_a_cleared_work_kind_note_ends_the_hold(note):
    """Sequence D: an old-route chronology noted at its kind gate, the note cleared (reason "", the kind
    proven again), then run. FALSIFIER: look past the clearing and the running task reads as held at the
    kind gate, never as running or stuck."""

    def rows(started: datetime) -> list[dict]:
        return [
            _task("MEDCHRON", "SUBMITTED", started - timedelta(minutes=20), task_id="M6"),
            _row(note, started - timedelta(minutes=15), task_id="M6", state="submitted",
                 reason=f"lane_unproven: {CHRON}"),
            _row(note, started - timedelta(minutes=10), task_id="M6", state="submitted", reason=""),
            _row("MEDCHRON_TASK_RUNNING", started, task_id="M6", state="running", reason=None),
        ]  # fmt: skip

    assert wh.task_items(SEAT, rows(NOW - timedelta(minutes=30)), CFG, NOW, revoked=set()) == []
    assert _kinds(wh.task_items(SEAT, rows(NOW - timedelta(hours=13)), CFG, NOW, revoked=set())) == ["job_stuck"]


def test_the_seats_authored_revocations_are_read_from_the_checkout(tmp_path):
    from bin.lib import work_health_revoked as rv

    (tmp_path / "seat-a").mkdir()
    (tmp_path / "seat-a" / "kind-proofs.yaml").write_text(
        "schema: 1\nlanes: {}\nrevoked:\n  - key: document-drafter.memo\n    why: closed\n    taken_by: workrunner\n"
        "  - key: demand-letter-drafter\n    why: a defect, fix first\n"
    )
    # Only the workspace's: a kind of work closed for a defect reads as it always did.
    assert rv.revoked_keys("seat-a", tmp_path) == {"document-drafter.memo"}
    assert rv.revoked_keys("no-such-seat", tmp_path) == set()
    firm = rv.revoked_keys(SEAT)  # the firm's own file, this checkout
    assert {"document-drafter.memo", CHRON, f"{CHRON}.update_delivered"} <= firm
