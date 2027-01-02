"""``drafting_task_add_to_request``: the attorney's later email in a running
task's thread reaches the task, or he is told it did not (2026-11-05, A&P). The
broker cannot read a task dir, so a root-side daemon answers it: this drives the
real ``request_additions.take`` on a thread, as the seat does."""

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "runners" / "tasks"))

from tasks import request_additions as ra
from workspace_broker import delivered_matter, drafting_additions, drafting_waiting, smd_owed, verbs
from workspace_broker.audit_ledger import LedgerWriter
from workspace_broker.drafting_ledger import DraftingLedger
from workspace_broker.drafting_verbs import DraftingVerbs
from workspace_broker.server import Broker

GATEWAY_PID = 4242
AGENT_UID = 10000
ADMIN = "admin@firm.example"
ORIGINAL = "<asked-1@mail.firm.example>"
LATER = "<later-1@mail.firm.example>"
WORDS = "For No. 4, all appropriate topics, including those listed."
YAML = """
scope:
  admins:
    - admin@firm.example
personas:
  - slug: operator
    skills:
      - name: document-drafter
        enabled: true
        settings:
          drafting_allowance_per_cycle: 25
          enabled_classes: 'discovery_set'
"""


class _Daemon:
    """The kind of work surface ``take`` reads: a queue, task dirs, each task's state."""

    def __init__(self, queue: Path, root: Path) -> None:
        self.queue, self.root = queue, root
        self.states: dict[str, dict] = {}

    def task_dir(self, task_id: str) -> Path:
        return self.root / task_id

    def _daemon_state(self, task_id: str) -> dict:
        return self.states.get(task_id, {})


@pytest.fixture
def seat(tmp_path):
    db = str(tmp_path / "audit.db")
    writer = LedgerWriter(db)
    yaml_path = tmp_path / "customer.yaml"
    yaml_path.write_text(YAML)
    queue = tmp_path / "drafting-queue"
    broker = Broker.__new__(Broker)
    broker.gateway_pid = GATEWAY_PID
    broker.agent_uid = AGENT_UID
    broker.ledger = writer
    broker.drafting = DraftingVerbs(DraftingLedger(db, queue), customer_yaml=str(yaml_path), audit_append=writer.append)
    broker.drafting.add_wait_seconds = 10.0
    return broker, db, queue


@pytest.fixture
def daemon(seat, tmp_path):
    _broker, _db, queue = seat
    d = _Daemon(queue, tmp_path / "jobs")
    stop = threading.Event()

    def loop() -> None:
        while not stop.is_set():
            if queue.is_dir():
                ra.take(d)
            stop.wait(0.05)

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    yield d
    stop.set()
    t.join(5)


def call(broker, action, *, pid=GATEWAY_PID, uid=AGENT_UID, **req):
    return broker.handle({"action": action, **req}, peer_pid=pid, peer_uid=uid)


def _submit(broker, ref=ORIGINAL):
    return call(
        broker,
        "drafting_task_submit",
        envelope={
            "matter": {"id": "b041dd06-30a4-4c1f-912b-27724bd77a64", "number": "900201"},
            "file_to": None,
            "requested_by": ADMIN,
            "request_ref": ref,
            "request_text": "Please draft the special interrogatories.",
            "document_class": "discovery_set",
        },
    )


def _task(broker) -> str:
    answer = _submit(broker)
    assert answer["accepted"], answer
    return answer["task_id"]


def _add(broker, task_id, **over):
    req = {
        "task_id": task_id,
        "request_ref": LATER,
        "requested_by": ADMIN,
        "thread_refs": [ORIGINAL, LATER],
        "words": WORDS,
        **over,
    }
    return call(broker, "drafting_task_add_to_request", **req)


def _audit_types(db: str) -> list[str]:
    import sqlite3

    conn = sqlite3.connect(db)
    try:
        return [r[0] for r in conn.execute("SELECT action_type FROM audit_log")]
    finally:
        conn.close()


def _past_compose(broker, daemon, queue, task_id) -> Path:
    jd = daemon.task_dir(task_id)
    jd.mkdir(parents=True)
    (queue / f"{task_id}.json").replace(jd / "envelope.json")
    (jd / ra.DOOR).touch()
    return jd


def test_a_widening_before_compose_lands_and_is_audited(seat, daemon) -> None:
    broker, db, queue = seat
    task_id = _task(broker)
    was = broker.drafting.ledger.read(task_id)["envelope_digest"]
    answer = _add(broker, task_id)
    assert answer["result"] == "applied"
    assert answer["matter_number"] == "900201" and answer["document_class"] == "discovery_set"
    doc = json.loads((queue / f"{task_id}.json").read_text())
    assert doc["request_text"].endswith(WORDS)
    assert broker.drafting.ledger.read(task_id)["envelope_digest"] != was
    assert "DRAFTING_TASK_REQUEST_ADDED" in _audit_types(db)


def test_the_audit_row_carries_no_words(seat, daemon) -> None:
    import sqlite3

    broker, db, _queue = seat
    _add(broker, _task(broker))
    conn = sqlite3.connect(db)
    try:
        rows = conn.execute("SELECT metadata FROM audit_log WHERE action_type='DRAFTING_TASK_REQUEST_ADDED'").fetchall()
    finally:
        conn.close()
    assert rows and all(WORDS not in r[0] for r in rows)


def _deliver(broker, task_id) -> None:
    call(broker, "drafting_task_record", uid=0, task_id=task_id, state="running", fields={})
    call(
        broker,
        "drafting_task_record",
        uid=0,
        task_id=task_id,
        state="delivered",
        fields={"delivery": {"files": [{"name": "Set.docx", "role": "draft"}]}, "folder_id": "f"},
    )


def _queued(queue: Path) -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(queue.glob("*.json")) if not p.name.startswith(".")]


def test_after_compose_the_words_wait_and_run_when_the_draft_delivers(seat, daemon, monkeypatch) -> None:
    """Cause 7 (2026-12-01, the closed-door drop): words that reach a task after
    it read its request are kept as a change waiting for it, and submitted as a
    revision of it the moment it delivers, with nobody at SMD involved.
    FALSIFIER: keep them only on the row and the delivery reply names them as
    not made, and nothing ever makes them."""
    broker, db, queue = seat
    revised = {}

    def route(_db, _lookup, envelope, revise_of, peer_uid):
        revised.update(revise_of=revise_of, peer_uid=peer_uid, text=envelope["request_text"])
        return {"prior_task_id": revise_of, "units": []}

    monkeypatch.setattr(broker.drafting, "_route", lambda env, rev, uid: route(None, None, env, rev, uid))
    task_id = _task(broker)
    jd = _past_compose(broker, daemon, queue, task_id)
    answer = _add(broker, task_id)
    assert answer["result"] == "compose_started" and answer["queued_task_id"]
    assert WORDS not in (jd / "envelope.json").read_text()
    assert "additions_not_covered" not in call(broker, "drafting_task_status", task_id=task_id)["job"]
    _deliver(broker, task_id)
    (task,) = _queued(queue)
    assert task["request_text"] == WORDS and task["message_ref"] == LATER and task["revise"]["prior_task_id"] == task_id
    assert revised == {"revise_of": task_id, "peer_uid": 0, "text": WORDS}
    assert WORDS not in delivered_matter.drafting(broker.drafting.ledger.read(task_id))
    assert _owed(db) == []


def test_after_compose_a_held_draft_owes_the_words_and_keeps_them_waiting(seat, daemon) -> None:
    """FALSIFIER: drop the waiting change on a hold and a resumed draft that
    delivers never makes them; skip the owed item and nobody is told of them."""
    broker, db, queue = seat
    task_id = _task(broker)
    _past_compose(broker, daemon, queue, task_id)
    assert _add(broker, task_id)["result"] == "compose_started"
    call(broker, "drafting_task_record", uid=0, task_id=task_id, state="held", fields={"reason": "gate_refused: x"})
    assert [o["request_ref"] for o in _owed(db)] == [LATER]
    assert [w["request_ref"] for w in drafting_waiting.waiting_on(broker.drafting.ledger, task_id)] == [LATER]


def test_after_compose_a_change_that_cannot_wait_is_owed_and_never_bounced_to_the_firm(
    seat, daemon, monkeypatch
) -> None:
    """A change the running task cannot take and that cannot wait for it (a task
    filed to another matter) is work SMD owes, recorded in the same step, and
    stays owed after that task delivers. FALSIFIER: keep the words on the row
    and the delivery reply tells the firm to reply again to have them added."""
    broker, db, queue = seat
    monkeypatch.setattr(drafting_additions, "keep_waiting", lambda *a, **k: "")
    task_id = _task(broker)
    _past_compose(broker, daemon, queue, task_id)
    answer = _add(broker, task_id)
    assert answer["result"] == "compose_started" and answer["smd_told"] is True and "queued_task_id" not in answer
    (row,) = _owed(db)
    assert row["kind"] == smd_owed.KIND_DRAFTING and row["request_ref"] == LATER
    assert row["detail"].endswith(f"refused on our side: addition_not_kept")
    assert "additions_not_covered" not in call(broker, "drafting_task_status", task_id=task_id)["job"]
    _deliver(broker, task_id)
    reply = delivered_matter.drafting(broker.drafting.ledger.read(task_id))
    assert WORDS not in reply and "Reply here if you want it added" not in reply
    assert [o["request_ref"] for o in _owed(db)] == [LATER]


def test_new_documents_asked_after_compose_are_a_new_request_never_a_queued_change(seat, daemon) -> None:
    """Review 2026-12-02, finding 2. FALSIFIER: keep it waiting and the new set
    is run as a paid revision of the running draft, and never drafted."""
    broker, db, queue = seat
    task_id = _task(broker)
    _past_compose(broker, daemon, queue, task_id)
    answer = _add(broker, task_id, words="Please also draft requests for admission to the defendant.")
    assert answer["result"] == "new_ask" and "queued_task_id" not in answer and "smd_told" not in answer
    assert drafting_waiting.waiting_on(broker.drafting.ledger, task_id) == []
    assert _owed(db) == []


def test_an_email_also_submitted_for_its_filed_documents_is_never_also_queued(seat, daemon, monkeypatch) -> None:
    """Review finding 3: the thread holds filed documents of the class, so the
    overlay submits this email as their revision. FALSIFIER: queue it too and one
    email is made twice."""
    broker, _db, queue = seat
    monkeypatch.setattr(drafting_additions, "filed_task", lambda *_a, **_k: "01JFILED")
    task_id = _task(broker)
    _past_compose(broker, daemon, queue, task_id)
    answer = _add(broker, task_id)
    assert answer["result"] == "compose_started" and answer["filed_in_thread"] is True
    assert "queued_task_id" not in answer and "smd_told" not in answer  # the overlay's submit owns it
    assert drafting_waiting.waiting_on(broker.drafting.ledger, task_id) == []
    assert _owed(broker.drafting.ledger._db_path) == []  # owed too, and a waiting submit makes it twice


@pytest.mark.parametrize(
    "words, kind",
    [
        ("Thanks, looks good.", "thanks"),
        ("Thank you!", "thanks"),
        ("Great, thanks!", "thanks"),
        ("Looks good to me. Thanks!", "thanks"),
        ("Thanks - looks good", "thanks"),
        ("Thanks, see you Tuesday", "other"),
        ("I will move the hearing.", "other"),
        ("Re: Matter No. 2024-11 fine", "other"),
        ("Response 3 looks good, thanks", "other"),
        ("the 8 series is fine, thanks", "other"),
        ("Our File No. 482913, please add relevance to No. 4", "ask"),
        ("Please make it less formal", "other"),
        ("Thanks for the responses, looks good.", "other"),
        ("Thank you. I have additional questions for the client", "other"),
        ("Got it, I will move the hearing.", "other"),
        ("Looks good, please include it in the file.", "other"),
        ("Thanks?", "other"),
        ("Please add a relevance objection to No. 4.", "ask"),
        ("Response 7 should be shorter.", "ask"),
        ("The 8 series needs privacy too.", "ask"),
        ("Fix 8.x please", "ask"),
    ],
)
def test_an_email_about_a_delivered_draft_is_an_ask_a_thank_you_or_the_models(seat, words, kind) -> None:
    """Review 2026-12-02, finding 6, three ways. FALSIFIER: a word list as the
    gate drops "Please make it less formal" and submits "Thanks for the
    responses, looks good" by code as a paid change."""
    broker, _db, _queue = seat
    task_id = _task(broker)
    call(broker, "drafting_task_record", uid=0, task_id=task_id, state="running", fields={})
    call(broker, "drafting_task_record", uid=0, task_id=task_id, state="delivered", fields={"folder_id": "f"})
    assert _add(broker, task_id, words=words)["email_kind"] == kind


def test_a_thank_you_after_compose_is_neither_kept_nor_owed(seat, daemon) -> None:
    """FALSIFIER: keep "Thanks, looks good" waiting and it runs as a paid
    revision, and the firm hears "We'll make those changes"."""
    broker, db, queue = seat
    task_id = _task(broker)
    _past_compose(broker, daemon, queue, task_id)
    answer = _add(broker, task_id, words="Thanks, looks good.")
    assert answer["result"] == "compose_started" and "queued_task_id" not in answer and "smd_told" not in answer
    assert answer["email_kind"] == "thanks"  # the overlay's also-submit reads it
    assert drafting_waiting.waiting_on(broker.drafting.ledger, task_id) == []
    assert _owed(db) == []


@pytest.mark.parametrize(
    "words", ["Please make it less formal", "I will move the hearing.", "Thanks for the responses, looks good."]
)
def test_an_email_naming_no_response_after_compose_is_smds_quietly_never_code_run(seat, daemon, words) -> None:
    """Re-reads 2 and 3. FALSIFIER: keep it waiting and code runs "I will move the
    hearing." as a paid revision and the firm hears "We'll make those changes";
    gate it on a word list and "Please make it less formal" vanishes."""
    broker, db, queue = seat
    task_id = _task(broker)
    _past_compose(broker, daemon, queue, task_id)
    answer = _add(broker, task_id, words=words)
    assert "queued_task_id" not in answer and "smd_told" not in answer and answer["smd_noted"] is True
    assert drafting_waiting.waiting_on(broker.drafting.ledger, task_id) == []
    assert [o["request_ref"] for o in _owed(db)] == [LATER]


@pytest.mark.parametrize(
    "words, kind, owed",
    [("Thanks, looks good.", "thanks", []), ("Please make it less formal", "other", [LATER]), (WORDS, "ask", [])],
)
def test_in_a_thread_with_filed_documents_only_a_named_response_is_left_to_the_overlays_submit(
    seat, daemon, monkeypatch, words, kind, owed
) -> None:
    """Re-read 4. The overlay submits only an ASK as the filed documents'
    revision; an OTHER is SMD's, quietly. FALSIFIER: owe nothing for "Please make
    it less formal" and, with the overlay no longer submitting it, it vanishes."""
    broker, db, queue = seat
    monkeypatch.setattr(drafting_additions, "filed_task", lambda *_a, **_k: "01JFILED")
    task_id = _task(broker)
    _past_compose(broker, daemon, queue, task_id)
    answer = _add(broker, task_id, words=words)
    assert answer["email_kind"] == kind and "queued_task_id" not in answer and "smd_told" not in answer
    assert [o["request_ref"] for o in _owed(db)] == owed


def test_a_repeat_after_compose_is_kept_once(seat, daemon) -> None:
    broker, _db, queue = seat
    task_id = _task(broker)
    _past_compose(broker, daemon, queue, task_id)
    assert _add(broker, task_id)["result"] == "compose_started"
    assert _add(broker, task_id)["result"] == "compose_started"
    assert len(drafting_waiting.waiting_on(broker.drafting.ledger, task_id)) == 1


def test_a_different_sender_is_refused_and_nothing_is_written(seat, daemon) -> None:
    broker, _db, queue = seat
    task_id = _task(broker)
    assert _add(broker, task_id, requested_by="other@firm.example")["result"] == "not_requester"
    assert WORDS not in (queue / f"{task_id}.json").read_text()


def test_a_different_thread_is_refused_and_nothing_is_written(seat, daemon) -> None:
    broker, _db, queue = seat
    task_id = _task(broker)
    answer = _add(broker, task_id, thread_refs=[LATER, "<elsewhere@mail.firm.example>"])
    assert answer["result"] == "other_thread"
    assert WORDS not in (queue / f"{task_id}.json").read_text()


def test_the_asking_email_itself_adds_nothing(seat, daemon) -> None:
    broker, _db, queue = seat
    task_id = _task(broker)
    assert _add(broker, task_id, request_ref=ORIGINAL)["result"] == "same_email"
    assert WORDS not in (queue / f"{task_id}.json").read_text()


def test_a_repeat_is_idempotent(seat, daemon) -> None:
    broker, _db, queue = seat
    task_id = _task(broker)
    assert _add(broker, task_id)["result"] == "applied"
    assert _add(broker, task_id)["result"] == "applied"
    assert json.loads((queue / f"{task_id}.json").read_text())["request_text"].count(WORDS) == 1


def test_a_delivered_task_is_ended_with_no_marker_written(seat) -> None:
    broker, _db, queue = seat
    task_id = _task(broker)
    call(broker, "drafting_task_record", uid=0, task_id=task_id, state="running", fields={})
    call(broker, "drafting_task_record", uid=0, task_id=task_id, state="delivered", fields={"folder_id": "f"})
    answer = _add(broker, task_id)
    assert answer["result"] == "job_ended" and answer["state"] == "delivered"
    assert not list(queue.glob(".add*"))


def test_a_runner_that_does_not_answer_takes_nothing_and_says_so(seat) -> None:
    """FALSIFIER: leave the marker and the words land after the attorney was told they did not."""
    broker, _db, queue = seat
    broker.drafting.add_wait_seconds = 0.1
    task_id = _task(broker)
    assert _add(broker, task_id)["result"] == "not_confirmed"
    assert not list(queue.glob(f"{ra.MARKER_PREFIX}*"))


def test_too_many_words_are_refused_at_the_broker(seat) -> None:
    broker, _db, _queue = seat
    task_id = _task(broker)
    assert _add(broker, task_id, words="x" * (drafting_additions.MAX_WORDS + 1))["result"] == "too_long"


def test_an_unknown_task_refuses(seat) -> None:
    broker, _db, _queue = seat
    assert _add(broker, "01DRAFTJ0B000000000000000Z")["result"] == "no_such_job"


def test_the_verb_has_the_gate_submit_has() -> None:
    gates = {v.name: v.auth for v in verbs.VERBS}
    assert gates["drafting_task_add_to_request"] == gates["drafting_task_submit"]


def test_an_agent_uid_child_is_refused(seat) -> None:
    broker, _db, _queue = seat
    with pytest.raises(PermissionError):
        call(broker, "drafting_task_add_to_request", pid=GATEWAY_PID + 1, task_id="x")


def test_a_second_submit_says_it_collided_with_a_running_draft(seat) -> None:
    broker, _db, _queue = seat
    task_id = _task(broker)
    answer = _submit(broker, ref=LATER)
    assert answer["accepted"] is False and answer["task_id"] == task_id and answer["underway"] is True


def test_the_same_email_again_is_not_a_collision_with_a_running_draft(seat) -> None:
    broker, _db, _queue = seat
    _task(broker)
    answer = _submit(broker)
    assert answer["accepted"] is False and not answer.get("underway")


def test_a_revision_carries_the_words_the_first_draft_did_not_cover(seat, daemon) -> None:
    broker, _db, queue = seat
    task_id = _task(broker)
    _past_compose(broker, daemon, queue, task_id)
    row = broker.drafting.ledger.read(task_id)
    drafting_additions.note_addition(
        broker.drafting.ledger, task_id, key="k", digest="", at="t", by=ADMIN, words=WORDS
    )  # a task filed to another matter keeps them here (``keep_waiting`` cannot)
    row = broker.drafting.ledger.read(task_id)
    out = drafting_additions.with_carried_words({"request_text": "Please add them."}, row)
    assert out["request_text"].startswith("Please add them.") and out["request_text"].endswith(WORDS)


def test_a_revision_carries_nothing_when_nothing_was_left_out(seat) -> None:
    broker, _db, _queue = seat
    row = broker.drafting.ledger.read(_task(broker))
    env = {"request_text": "Please add them."}
    assert drafting_additions.with_carried_words(env, row) == env


def _fail(broker, task_id) -> None:
    call(broker, "drafting_task_record", uid=0, task_id=task_id, state="running", fields={})
    call(
        broker, "drafting_task_record", uid=0, task_id=task_id, state="failed", fields={"reason": "audit_unfinished: x"}
    )


def _owed(db: str) -> list[dict]:
    return smd_owed.open_items(db)["owed"]


def test_an_addition_to_a_failed_task_is_owed_to_smd_in_the_same_step(seat) -> None:
    """Owner's ruling, 2026-11-20: the addition cannot reach a failed draft, so
    the broker records it as work SMD owes before answering, naming the task.
    FALSIFIER: answer smd_told without the row and the attorney is promised a
    change nobody is told to make."""
    broker, db, queue = seat
    task_id = _task(broker)
    _fail(broker, task_id)
    answer = _add(broker, task_id)
    assert answer["result"] == "job_ended" and answer["state"] == "failed" and answer["smd_told"] is True
    assert not list(queue.glob(".add*"))
    (row,) = _owed(db)
    assert row["kind"] == smd_owed.KIND_ADDITION and row["request_ref"] == LATER
    assert (row["document_class"], row["matter_number"]) == ("discovery_set", "900201")
    assert f"task {task_id} had ended failed" in row["detail"]
    # The same email again is the same item.
    assert _add(broker, task_id)["smd_told"] is True and len(_owed(db)) == 1


def test_an_addition_smd_could_not_be_told_of_answers_smd_told_false(seat, monkeypatch) -> None:
    broker, _db, _queue = seat
    task_id = _task(broker)
    _fail(broker, task_id)
    monkeypatch.setattr(smd_owed, "record", lambda *a, **k: False)
    assert _add(broker, task_id)["smd_told"] is False


def test_delivering_the_failed_task_by_hand_closes_the_addition(seat) -> None:
    """The triage's action line: make the change, file it, record it with
    deliver_by_smd. FALSIFIER: keep listing it after the delivery and staff
    are told to draft it twice."""
    broker, db, _queue = seat
    task_id = _task(broker)
    _fail(broker, task_id)
    _add(broker, task_id)
    assert len(_owed(db)) == 1
    call(broker, "drafting_task_record", uid=0, task_id=task_id, state="running", fields={})
    call(broker, "drafting_task_record", uid=0, task_id=task_id, state="delivered", fields={"folder_id": "f"})
    assert _owed(db) == []


def test_a_held_task_still_owes_nothing(seat) -> None:
    broker, db, _queue = seat
    task_id = _task(broker)
    call(broker, "drafting_task_record", uid=0, task_id=task_id, state="running", fields={})
    call(
        broker, "drafting_task_record", uid=0, task_id=task_id, state="held", fields={"reason": "request_incomplete: x"}
    )
    answer = _add(broker, task_id)
    assert answer["state"] == "held" and "smd_told" not in answer and _owed(db) == []
