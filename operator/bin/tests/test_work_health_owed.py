"""Work SMD owes a firm person, listed until SMD closes it (owner's ruling,
2026-11-19; ``bin/lib/work_health_owed.py``). Every value is invented."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from bin.lib import work_health as wh
from bin.lib import work_health_mail as mail
from bin.lib import work_health_could_not as could_not
from bin.lib import work_health_owed as owed_wh
from bin.lib import work_health_waiting
from bin.lib import work_health_proof as proof

UTC = timezone.utc
NOW = datetime(2026, 11, 19, 18, 0, tzinfo=UTC)
CFG = wh.load_config()
SEAT = "pilot-example"
OWED = "01JOWEDAAAAAAAAAAAAAAAAAAA"
REF = "<CAreq1@mail.firm.example>"


def _row(action: str, at: datetime, **md) -> dict:
    return {
        "id": f"{action}-{at.isoformat()}-{len(md)}",
        "ts": at.isoformat().replace("+00:00", "Z"),
        "action_type": action,
        "metadata": json.dumps(md),
    }


def _owed(at: datetime, kind: str = "drafting_refused") -> dict:
    return _row(
        "DELIVERY_PROOF_FAILED",
        at,
        work_kind="drafting",
        task_id=OWED,
        attempt=1,
        code="smd_owed",
        kind=kind,
        request_ref=REF,
        detail="memo for matter 4417 refused on our side: filing_target",
    )


def _all(rows: list[dict], closed=None) -> list[wh.Item]:
    """Every reader the hourly run applies that could see these rows."""
    return (
        wh.request_items(SEAT, rows, CFG, NOW, closed)
        + could_not.could_not_items(SEAT, rows, CFG, NOW, closed)
        + proof.delivery_proof_items(SEAT, rows, CFG, NOW, closed)
        + owed_wh.smd_owed_items(SEAT, rows, CFG, NOW, closed)
    )


def test_an_owed_item_survives_the_acknowledgment_a_later_reply_and_a_later_ok_call() -> None:
    """FALSIFIER: clear it on answered_after or a retried ok call and the
    attorney, told it is with us, waits on work nobody owns."""
    at = NOW - timedelta(days=3)
    rows = [
        _row("INBOUND_RECEIVED", at - timedelta(seconds=5), vendor_message_id="v-1", trust_class="internal"),
        _owed(at),
        _row("REPLY_SENT", at + timedelta(seconds=20), in_reply_to="v-1"),
        _row("INBOUND_RECEIVED", at + timedelta(hours=2), vendor_message_id="v-2", trust_class="internal"),
        _row("REPLY_SENT", at + timedelta(hours=2, seconds=30), in_reply_to="v-2"),
        _row("TOOL_CALL", at + timedelta(hours=3), tool="drafting_task_submit", status="ok"),
    ]
    items = _all(rows)
    (owed,) = [i for i in items if i.task == OWED]
    assert "refused on our side" in owed.what and REF in owed.what and "open-task" in owed.todo
    # No second line for the same row (the delivery-proof reader skips it).
    assert len([i for i in items if OWED in i.key]) == 1
    # Emailed once: listed again next hour, as still open, never new.
    previous = {mail.state_key(owed.key): (NOW - timedelta(hours=1)).isoformat()}
    plan = mail.decide(
        items=[owed],
        seats=[SEAT],
        gaps={},
        previous=previous,
        since=NOW - timedelta(hours=1),
        now=NOW,
        all_clear_hour_utc=15,
    )
    assert plan.new == [] and plan.still_open == [owed]


def test_smd_closing_it_or_a_hand_delivery_drops_it() -> None:
    rows = [_owed(NOW - timedelta(days=1))]
    assert owed_wh.smd_owed_items(SEAT, rows, CFG, NOW, {(SEAT, OWED)}) == []
    proven = _row("DELIVERY_PROVEN", NOW - timedelta(hours=1), work_kind="drafting", task_id=OWED)
    assert owed_wh.smd_owed_items(SEAT, [*rows, proven], CFG, NOW) == []


def test_a_help_question_is_listed_in_its_own_words() -> None:
    for kind, words in (
        ("help_question", "help guide does not answer"),
        ("rule_not_recorded", "not recorded"),
        ("rule_install_failed", "did not install"),
    ):
        (it,) = owed_wh.smd_owed_items(SEAT, [_owed(NOW - timedelta(hours=1), kind)], CFG, NOW)
        assert words in it.what and "SMD note" in it.todo


def test_an_addition_to_a_stopped_draft_tells_staff_to_make_it_by_hand() -> None:
    """Owner's ruling, 2026-11-20: the requester was given the revise
    acknowledgment, so the line names the ended task and how to deliver it."""
    task = "01JENDEDJOBAAAAAAAAAAAAAAA"
    row = {
        "id": OWED,
        "created_at": (NOW - timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
        "kind": "drafting_addition",
        "request_ref": REF,
        "document_class": "memo",
        "matter_number": "4417",
        "refusal_code": "",
        "detail": f"addition to the memo for matter 4417; job {task} had ended failed",
    }
    (it,) = owed_wh.smd_owed_items(SEAT, [], CFG, NOW, open_owed={"owed": [row], "owed_tasks": []})
    assert "added to a draft whose task had stopped" in it.what and REF in it.what
    assert f"tasks.drafting.deliver_by_smd {task}" in it.todo and "file the new version" in it.todo
    assert it.task == OWED


def test_a_waiting_change_nothing_will_run_is_named_as_one() -> None:
    """Review 2026-12-02, finding 1 (``drafting_waiting.stranded``). FALSIFIER:
    drop its wording and the line reads as an unanswered request, with no word
    that the firm was told the change would be made."""
    row = {
        "id": "waiting-7",
        "created_at": (NOW - timedelta(hours=13)).isoformat().replace("+00:00", "Z"),
        "kind": "drafting_waiting",
        "request_ref": REF,
        "document_class": "memo",
        "matter_number": "4417",
        "refusal_code": None,
        "detail": "a change waiting for task 01JENDEDJOBAAAAAAAAAAAAAAA (delivered) that nothing will run",
    }
    (it,) = owed_wh.smd_owed_items(SEAT, [], CFG, NOW, open_owed={"owed": [row], "owed_tasks": []})
    assert "kept waiting for a draft will not run" in it.what and "01JENDEDJOB" in it.what
    assert "resume the task" in it.todo and it.task == "waiting-7"


def test_with_nothing_recorded_the_unsent_request_is_listed_unanswered() -> None:
    """Broker down: the overlay sends nothing (say none), the relay holds any
    draft, and the request shows as held, or as no reply when nothing was drafted."""
    at = NOW - timedelta(hours=1)
    inbound = _row("INBOUND_RECEIVED", at, vendor_message_id="v-3", trust_class="internal")
    held = _row("REPLY_HELD", at + timedelta(seconds=30), message_id="v-3", reason="duplicate_reply")
    assert [i.kind for i in wh.request_items(SEAT, [inbound, held], CFG, NOW)] == ["reply_held"]
    assert [i.kind for i in wh.request_items(SEAT, [inbound], CFG, NOW)] == ["no_reply"]


class _Seam:
    """The seat's runtime read, answering one page for ``smd_owed``."""

    def __init__(self, page=None, error: Exception | None = None) -> None:
        self.page, self.error, self.kinds = page, error, []

    def read_page(self, kind, **_):
        self.kinds.append(kind)
        if self.error is not None:
            raise self.error
        return self.page


def test_an_owed_item_older_than_the_ledger_window_is_still_listed() -> None:
    """Review 2026-11-19: owed work fell off the list after the 192-hour
    lookback. FALSIFIER: read only the audit window."""
    old = (NOW - timedelta(days=30)).isoformat()
    page = {
        "entries": [{"id": OWED, "created_at": old, "kind": "help_question", "request_ref": REF, "detail": "q"}],
        "owed_tasks": [{"id": "01JJOB", "state": "delivered"}],
        "cursor": None,
    }
    seam = _Seam(page)
    open_owed = owed_wh.read_open_owed(SEAT, seam)
    assert seam.kinds == ["smd_owed"] and open_owed["owed_tasks"] == [{"id": "01JJOB", "state": "delivered"}]
    (it,) = owed_wh.smd_owed_items(SEAT, [], CFG, NOW, None, open_owed)
    assert it.task == OWED and "help guide does not answer" in it.what
    assert owed_wh.smd_owed_items(SEAT, [], CFG, NOW, {(SEAT, OWED)}, open_owed) == []


def test_a_failed_open_read_falls_back_to_the_window_never_to_nothing_owed() -> None:
    assert owed_wh.read_open_owed(SEAT, _Seam(error=RuntimeError("down"))) is None
    assert owed_wh.read_open_owed(SEAT, _Seam({"entries": [], "unavailable": True})) is None
    (it,) = owed_wh.smd_owed_items(SEAT, [_owed(NOW - timedelta(hours=2))], CFG, NOW, None, None)
    assert it.task == OWED
    assert owed_wh.owed_tasks_kwargs(None) == {}


def test_owed_tasks_are_passed_only_to_a_reader_that_takes_them() -> None:
    open_owed = {"owed": [], "owed_tasks": [{"id": "j"}]}

    def takes(seat, rows, cfg, now, closed=None, owed_tasks=None):
        return []

    def older(seat, rows, cfg, now, closed=None):
        return []

    assert owed_wh.owed_tasks_kwargs(open_owed, takes) == {"owed_tasks": [{"id": "j"}]}
    assert owed_wh.owed_tasks_kwargs(open_owed, older) == {}


def _handed(taker: str, **over) -> dict:
    row = {
        "id": OWED,
        "created_at": (NOW - timedelta(minutes=5)).isoformat(),
        "kind": "drafting_refused",
        "request_ref": REF,
        "detail": "memo for matter 4417 refused on our side: prior_filed_by_smd",
        "taker": taker,
        "reason": "change_to_filed",
        "deadline_at": (NOW + timedelta(hours=3)).isoformat(),
    }
    return {**row, **over}


def test_a_hand_over_row_is_listed_from_the_minute_it_opens_as_with_the_workspace() -> None:
    """The design's section 2: the hourly triage lists a handed request from the minute it opens,
    labelled as with the workspace. FALSIFIER: list it as SMD's to do and a person steps in on
    work the workspace has."""
    open_owed = {"owed": [_handed("workspace")], "owed_tasks": []}
    (it,) = owed_wh.smd_owed_items(SEAT, [], CFG, NOW, None, open_owed)
    assert it.task == OWED
    assert "With the firm's workspace" in it.what and "change_to_filed" in it.what
    assert hhmm_due() in it.what and "pages SMD" in it.todo


def test_a_hand_over_the_workspace_could_not_finish_is_ours_again() -> None:
    row = _handed("smd", detail="handed to the firm's workspace and not finished: could_not:deadline; memo")
    (it,) = owed_wh.smd_owed_items(SEAT, [], CFG, NOW, None, {"owed": [row], "owed_tasks": []})
    assert "could not finish" in it.what and "With the firm's workspace" not in it.what


def test_a_stopped_task_handed_over_is_named_as_one() -> None:
    row = _handed("workspace", kind="drafting_task_stopped", detail="memo job J1 for matter 4417 stopped: rule_unmet")
    (it,) = owed_wh.smd_owed_items(SEAT, [], CFG, NOW, None, {"owed": [row], "owed_tasks": []})
    assert "drafting task stopped" in it.what


def hhmm_due() -> str:
    return wh.hhmm(NOW + timedelta(hours=3))


def _handed_stop(minutes: int, claimed: str = "", **over) -> dict:
    return {
        "id": OWED,
        "created_at": (NOW - timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z"),
        "kind": "workspace_task_stopped",
        "request_ref": REF,
        "document_class": "revise_memo",
        "matter_number": "4417",
        "refusal_code": "revise_no_such_number",
        "detail": "revise_memo job 01JJOBAAAAAAAAAAAAAAAAAAAA for matter 4417 stopped on the workspace",
        "taker": "workspace",
        "reason": "task_stopped",
        "deadline_at": (NOW + timedelta(hours=2)).isoformat().replace("+00:00", "Z"),
        "claimed_at": claimed,
        **over,
    }


def test_a_hand_over_never_started_past_the_bound_is_flagged_as_a_miss() -> None:
    """Nothing sits unseen (the Captain, 12-14): a held task handed to the workspace that no run has read within
    the bound is a new MISS line, never "nothing to do". FALSIFIER: drop the claimed_at check and this row reads
    as with the workspace, nothing to do, until its deadline."""
    open_owed = {"owed": [_handed_stop(61)], "owed_tasks": []}
    (it,) = owed_wh.smd_owed_items(SEAT, [], CFG, NOW, open_owed=open_owed)
    assert it.kind == owed_wh.KIND_NOT_STARTED and it.key.endswith(":not_started")
    assert it.what.startswith("MISS: handed to the firm's workspace (task_stopped)") and "61 minutes" in it.what
    assert "finisher-tick.log" in it.todo


def test_a_hand_over_started_or_still_inside_the_bound_is_not_a_miss() -> None:
    for row in (_handed_stop(59), _handed_stop(200, claimed="2026-11-19T15:00:00.000Z")):
        (it,) = owed_wh.smd_owed_items(SEAT, [], CFG, NOW, open_owed={"owed": [row], "owed_tasks": []})
        assert it.kind == owed_wh.KIND and "Nothing to do while the workspace has it" in it.todo


def test_a_row_from_a_seat_that_serves_no_claim_column_is_never_flagged() -> None:
    """A seat on a release before the column: absence of the field is not "never started"."""
    row = _handed_stop(300)
    del row["claimed_at"]
    (it,) = owed_wh.smd_owed_items(SEAT, [], CFG, NOW, open_owed={"owed": [row], "owed_tasks": []})
    assert it.kind == owed_wh.KIND


def test_a_request_the_firm_has_not_approved_yet_is_nobodys_miss_and_nobodys_reminder() -> None:
    """Held five hours at the firm's drafting cost limit. FALSIFIER: drop the hold and it is a MISS saying nothing is
    working on it, with SMD sent to look at a workspace that has nothing to do."""
    row = _handed_stop(300, hold_at="2026-11-19T12:00:00.000Z")
    (it,) = owed_wh.smd_owed_items(SEAT, [], CFG, NOW, open_owed={"owed": [row], "owed_tasks": []})
    assert it.kind == owed_wh.KIND_AWAITING and it.page is None and it.todo.startswith("Nothing: ")
    assert "waits for the firm to approve" in it.what and "MISS" not in it.what
    assert it.kind not in work_health_waiting.WAITING_KINDS
    released = {**row, "hold_at": ""}
    (miss,) = owed_wh.smd_owed_items(SEAT, [], CFG, NOW, open_owed={"owed": [released], "owed_tasks": []})
    assert miss.kind == owed_wh.KIND_NOT_STARTED


def test_the_seats_finished_requests_reach_the_hourly_check() -> None:
    """An older seat names none: read as none, never as a failed read."""
    page = {"entries": [], "finished": {"m-done": "2026-12-30T23:00:00.000Z"}}
    assert owed_wh.read_open_owed(SEAT, _Seam(page))["finished"] == page["finished"]
    assert owed_wh.read_open_owed(SEAT, _Seam({"entries": []}))["finished"] == {}
